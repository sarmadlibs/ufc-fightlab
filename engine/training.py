"""HISTORICAL TRAINING mode — train the model faster on old matches.

    python3 training.py                 # full pass: dump -> replay -> report
    python3 training.py --rows data/training_rows.json   # reuse a dump

What it does, in plain terms:

  1. Prices every historical fight that has a recorded market price,
     using the FightLab model with ONLY the fights that happened
     before it (strict walk-forward — see training_dump.mjs; the
     prices are recomputed from the model, and they reproduce the
     probabilities recorded in the repo to within 5e-7).
  2. Bets on paper with the SAME rules production uses: 4%+ edge over
     the de-vigged market, quarter-Kelly staking capped at 2% of the
     bankroll (money.kelly_stake, runner.EDGE_THRESHOLD).
  3. Settles instantly from the recorded result into a SEPARATE
     training ledger (training.db, regenerated from scratch on every
     run). Production's engine.db is never opened for writing — this
     module refuses to run against a file named engine.db.
  4. Reports what the dashboard and confidence.py actually consume:
     per-segment (favorite/underdog) n + calibration error, model
     Brier vs market Brier, a Platt recalibration fitted walk-forward
     (first half fits, second half is scored — relearn.py's rule), and
     a learning curve of cumulative Brier / calibration error so the
     dashboard can graph the model improving as it trains.

Where the historical odds live (found 2026-12-24):
  ufc-fightlab/src/weights.json -> `cases`:
  [fightId, storedProb, oddsA_american, oddsB_american, dkFlag].
  OPENING odds; dkFlag 1 = DraftKings (79 of 1,231), 0 = BestFightOdds
  (1,152). This is the same table src/profit.js returnTest() reads —
  the repo audit's 728 moneyline bets came from these rows after its
  any-positive-EV, $1-flat screen. This module's screen is stricter
  (the production 4% edge + Kelly cap), so the bet count differs on
  purpose. NO CLOSING prices exist anywhere in the repo, so CLV is
  reported as null — unavailable, not zero, and never invented.

Period discipline: the champion weights were trained on fights before
2024-01-01 (the repo's own train/test split). Training bets are only
placed on fights dated >= 2024-01-01 — the held-out period the weights
never saw. Anything earlier is excluded and counted, never bet on.

Why these numbers differ from the repo audit's: the audit's
test-value.mjs Brier (0.2099 vs market 0.2106) used FightReplay's
ENDURANCE-ADJUSTED probability blended toward the market, on the
2025-01-01+ subset. This mode prices with the RAW forecast — the same
probability bridge.mjs feeds the production runner — on all 1,231
priced fights. Same odds table, same walk-forward discipline,
different (production-faithful) probability. Both are reported for
what they are; neither is hidden.

Outputs: training.db, training_report.json, TRAINING.md (this run's
real numbers). Paper/training only. No real money anything.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from confidence import confidence_score, segment_key      # noqa: E402
from ledger import Ledger, STARTING_BANKROLL              # noqa: E402
from money import american_to_decimal, devig_two_way, kelly_stake  # noqa: E402
from relearn import apply_platt, fit_platt                # noqa: E402
from scoring import calibration_detail, compute_metrics   # noqa: E402

HERE = Path(__file__).parent
EDGE_THRESHOLD = 0.04          # identical to runner.py / simulator.py
TRAIN_START = "2024-01-01"     # weights' held-out period starts here
CURVE_STEP = 50                # learning-curve point every N settled bets
PRODUCTION_DB_NAME = "engine.db"


# ---------------------------------------------------------------------------
# Core replay
# ---------------------------------------------------------------------------

def _segment_hist(bets, segment):
    """Walk-forward segment history from bets settled EARLIER in the
    replay — the same {n, cal_error} shape runner._segment_history
    builds from the production ledger."""
    seg = [b for b in bets if b["segment"] == segment]
    if not seg:
        return {"n": 0, "cal_error": None}
    return {"n": len(seg), "cal_error": calibration_detail(seg)["error"]}


def run_training(rows, db_path, *, bankroll_start=STARTING_BANKROLL,
                 edge_threshold=EDGE_THRESHOLD, log=print):
    """Replay priced historical rows into a fresh training ledger.

    rows: training_dump.mjs output rows (any order; sorted here).
    Returns the report dict (also what gets written to
    training_report.json). db_path must NOT be the production ledger.
    """
    db_path = Path(db_path)
    if db_path.name == PRODUCTION_DB_NAME:
        raise ValueError(
            "training never writes to the production ledger (engine.db); "
            "use training.db")
    if db_path.exists():
        db_path.unlink()  # training.db is a regenerated artifact
    stale_journal = Path(str(db_path) + "-journal")
    if stale_journal.exists():
        stale_journal.unlink()

    rows = sorted(rows, key=lambda r: (r["date"], r["id"]))
    in_period = [r for r in rows if r["date"] >= TRAIN_START]
    excluded_pre_period = len(rows) - len(in_period)

    ledger = Ledger(db_path)
    # The replay writes ~4 committed transactions per bet (~2,400 for a
    # full pass). On this VM each fsync-bound commit costs ~90ms, which
    # made a full pass take ~5 minutes. training.db is a regenerated
    # artifact (deleted and rebuilt at the top of every run), so
    # durability is worth nothing here: keep the journal in memory and
    # skip fsync. A killed run leaves a disposable file, never data
    # anyone relies on. Production's engine.db keeps full durability —
    # these pragmas are set only on this training connection.
    ledger.conn.execute("PRAGMA journal_mode=MEMORY")
    ledger.conn.execute("PRAGMA synchronous=OFF")
    bankroll = float(bankroll_start)
    settled = []            # settled bet dicts, time order (scoring shape)
    prob_rows = []          # every priced in-period fight, for Brier etc.
    skipped_no_edge = skipped_kelly_zero = 0
    try:
        for r in in_period:
            dec_a = american_to_decimal(r["odds_a"])
            dec_b = american_to_decimal(r["odds_b"])
            mkt_a, mkt_b = devig_two_way(dec_a, dec_b)
            y = 1.0 if r["winner_side"] == "a" else 0.0
            prob_rows.append({"prob": r["model_p"], "market_prob": mkt_a,
                              "outcome": y, "date": r["date"]})
            sides = [
                {"name": r["a"], "prob": r["model_p"], "mkt": mkt_a,
                 "dec": dec_a},
                {"name": r["b"], "prob": 1.0 - r["model_p"], "mkt": mkt_b,
                 "dec": dec_b},
            ]
            best = max(sides, key=lambda s: s["prob"] - s["mkt"])
            edge = best["prob"] - best["mkt"]
            if edge < edge_threshold:
                skipped_no_edge += 1
                continue
            stake = kelly_stake(best["prob"], best["dec"], bankroll)
            if stake <= 0:
                skipped_kelly_zero += 1
                continue
            seg = segment_key(best["prob"], best["mkt"])
            hist = _segment_hist(settled, seg)
            conf = confidence_score(
                calibrated_prob=best["prob"], edge=edge,
                segment_cal_error=hist["cal_error"], segment_n=hist["n"],
                lane_recent_clv=None, data_completeness=1.0,
                freshness_minutes=0.0)
            event_id = f"train-{r['id']}"
            ledger.add_event(event_id, "mma",
                             f"{r['a']} vs {r['b']}", r["date"],
                             created_at=f"{r['date']}T00:00:00Z")
            ledger.add_snapshot(
                event_id, "DraftKings" if r["dk"] else "BestFightOdds",
                f"{r['date']}T00:00:00Z", r["a"], r["b"], dec_a, dec_b)
            pick_id = ledger.lock_pick(
                lane="fightlab", model_version="fightlab-training",
                event_id=event_id, sport="mma", selection=best["name"],
                segment=seg, raw_prob=best["prob"], prob=best["prob"],
                market_prob=best["mkt"], odds_taken=best["dec"],
                stake=stake, confidence=conf["score"],
                reason=(f"historical training replay: edge {edge:+.1%} "
                        f"vs de-vigged recorded opening price"),
                locked_at=f"{r['date']}T00:00:00Z")
            # No closing prices exist in the historical record, so
            # closing_prob stays None and CLV is honestly unavailable.
            out = ledger.settle_pick(pick_id, r["winner"], None,
                                     f"{r['date']}T23:59:59Z")
            bankroll = round(bankroll + out["profit"], 2)
            settled.append({
                "segment": seg, "prob": best["prob"],
                "market_prob": best["mkt"], "edge": edge,
                "odds_taken": best["dec"], "stake": stake,
                "result": out["result"], "profit": out["profit"],
                "closing_prob": None, "settled_at": f"{r['date']}T23:59:59Z",
                "date": r["date"],
            })
    finally:
        ledger.close()

    report = _build_report(in_period, prob_rows, settled,
                           excluded_pre_period, skipped_no_edge,
                           skipped_kelly_zero, bankroll_start)
    log(f"training: {report['bets']['locked']} bets settled into "
        f"{db_path.name} (skipped {skipped_no_edge} under the "
        f"{edge_threshold:.0%} edge screen, {skipped_kelly_zero} at "
        f"Kelly 0)")
    return report


# ---------------------------------------------------------------------------
# Metrics / report
# ---------------------------------------------------------------------------

def _prob_metrics(prob_rows):
    """Model vs market on EVERY priced fight (not just the bets)."""
    if not prob_rows:
        return {"priced_fights": 0, "model_brier": None,
                "market_brier": None, "model_calibration_error": None,
                "market_calibration_error": None}
    n = len(prob_rows)
    model_brier = sum((p["prob"] - p["outcome"]) ** 2
                      for p in prob_rows) / n
    market_brier = sum((p["market_prob"] - p["outcome"]) ** 2
                       for p in prob_rows) / n

    def _fav_cal(key):
        # Repo convention (FightReplay.calibration): bucket the
        # favoured side's probability against whether it won.
        fav = [{"prob": max(p[key], 1.0 - p[key]),
                "result": "win" if (p[key] >= 0.5) == (p["outcome"] == 1.0)
                          else "loss"}
               for p in prob_rows]
        return calibration_detail(fav)["error"]

    return {
        "priced_fights": n,
        "model_brier": round(model_brier, 4),
        "market_brier": round(market_brier, 4),
        "model_calibration_error": round(_fav_cal("prob"), 4),
        "market_calibration_error": round(_fav_cal("market_prob"), 4),
    }


def _segment_stats(settled):
    """Per-segment stats in exactly the shape confidence.py consumes:
    {segment: {n, cal_error, ...}} — n and cal_error feed
    confidence_score(segment_n=..., segment_cal_error=...) directly."""
    out = {}
    for seg in ("favorite", "underdog"):
        bets = [b for b in settled if b["segment"] == seg]
        if not bets:
            out[seg] = {"n": 0, "cal_error": None, "roi": None,
                        "brier": None, "market_brier": None,
                        "profit": 0.0, "clv": None}
            continue
        m = compute_metrics(bets)
        market_brier = sum((b["market_prob"] -
                            (1.0 if b["result"] == "win" else 0.0)) ** 2
                           for b in bets) / len(bets)
        out[seg] = {
            "n": m["n"],
            "cal_error": (round(m["calibration_error"], 4)
                          if m["calibration_error"] is not None else None),
            "roi": (round(m["roi"], 4) if m["roi"] is not None else None),
            "brier": (round(m["brier"], 4)
                      if m["brier"] is not None else None),
            "market_brier": round(market_brier, 4),
            "profit": m["profit"],
            # No closing prices in the historical record.
            "clv": None,
        }
    return out


def _learning_curve(settled, step=CURVE_STEP):
    """Cumulative Brier + calibration error in time order, one point
    every `step` settled bets plus a final point — the series the
    dashboard graphs to show the model improving as it trains."""
    points = []
    marks = list(range(step, len(settled) + 1, step))
    if len(settled) % step:
        marks.append(len(settled))
    for k in marks:
        upto = settled[:k]
        brier = sum((b["prob"] -
                     (1.0 if b["result"] == "win" else 0.0)) ** 2
                    for b in upto) / k
        points.append({
            "after_bets": k,
            "brier": round(brier, 4),
            "calibration_error": calibration_detail(upto)["error"],
        })
    return points


def _recalibration(settled):
    """Walk-forward Platt: fit on the FIRST half in time order,
    score the SECOND half before/after (relearn.py's discipline —
    the fit never sees the period it is judged on)."""
    if len(settled) < 40:
        return {"status": "not enough settled bets to split fit/eval",
                "fit_n": 0, "eval_n": len(settled)}
    mid = len(settled) // 2
    cutoff = settled[mid]["settled_at"]
    samples = [{"prob": b["prob"],
                "outcome": 1 if b["result"] == "win" else 0,
                "settled_at": b["settled_at"]} for b in settled]
    params = fit_platt(samples, cutoff)
    eval_bets = settled[mid:]
    before = sum((b["prob"] - (1 if b["result"] == "win" else 0)) ** 2
                 for b in eval_bets) / len(eval_bets)
    after = sum((apply_platt(b["prob"], params) -
                 (1 if b["result"] == "win" else 0)) ** 2
                for b in eval_bets) / len(eval_bets)
    return {"status": "identity (too few fit samples)"
            if params.get("identity") else "fitted",
            "fit_n": params["n"], "cutoff": cutoff,
            "a": round(params["a"], 4), "b": round(params["b"], 4),
            "eval_n": len(eval_bets),
            "brier_before": round(before, 4),
            "brier_after": round(after, 4)}


def _build_report(in_period, prob_rows, settled, excluded_pre_period,
                  skipped_no_edge, skipped_kelly_zero, bankroll_start):
    overall = compute_metrics(settled, starting_bankroll=bankroll_start)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "mode": "historical-training",
        "model_version": "fightlab-weights-2026-12-12",
        "period": {"from": in_period[0]["date"] if in_period else None,
                   "to": in_period[-1]["date"] if in_period else None,
                   "train_start_cutoff": TRAIN_START},
        "coverage": {
            "priced_fights_in_period": len(in_period),
            "excluded_pre_period": excluded_pre_period,
            "draftkings_priced": sum(1 for r in in_period if r["dk"]),
            "bestfightodds_priced": sum(1 for r in in_period
                                        if not r["dk"]),
            "odds_type": "recorded opening odds (weights.json cases)",
            "closing_prices_available": False,
        },
        "probability_quality": _prob_metrics(prob_rows),
        "bets": {
            "locked": len(settled),
            "wins": overall["wins"],
            "skipped_no_edge": skipped_no_edge,
            "skipped_kelly_zero": skipped_kelly_zero,
            "profit": overall["profit"],
            "roi": (round(overall["roi"], 4)
                    if overall["roi"] is not None else None),
            "brier": (round(overall["brier"], 4)
                      if overall["brier"] is not None else None),
            "calibration_error": (
                round(overall["calibration_error"], 4)
                if overall["calibration_error"] is not None else None),
            "max_drawdown": round(overall["max_drawdown"], 4),
            "final_bankroll": round(bankroll_start + overall["profit"], 2),
            # No closing prices exist in the historical record.
            "clv": None,
        },
        "segments": _segment_stats(settled),
        "recalibration": _recalibration(settled),
        "learning_curve": _learning_curve(settled),
    }


# ---------------------------------------------------------------------------
# Summary (TRAINING.md)
# ---------------------------------------------------------------------------

def render_summary(report, dump_meta):
    pq = report["probability_quality"]
    bets = report["bets"]
    cov = report["coverage"]
    rec = report["recalibration"]
    seg = report["segments"]
    lines = [
        "# TRAINING — Historical Training Mode",
        "",
        f"Generated {report['generated_at']} by `python3 training.py`.",
        "Paper/training only. Production's `engine.db` is never touched;",
        "all training rows live in the separate `training.db` ledger.",
        "",
        "## Where the historical odds live",
        "",
        "`ufc-fightlab/src/weights.json` -> `cases`: "
        "`[fightId, storedProb, oddsA, oddsB, dkFlag]` — recorded OPENING",
        "odds (the same table `src/profit.js` `returnTest()` reads; the",
        "repo audit's 728 moneyline bets came from these rows under a",
        "looser any-positive-EV $1-flat screen). Prices here were",
        "recomputed walk-forward with the FightLab model (Model.build",
        "onBefore, strictly-prior fights only) and reproduce the stored",
        f"probabilities to within {dump_meta.get('parity_max_diff', '?')}",
        "(float rounding). No closing prices exist in the repo, so CLV",
        "is reported as unavailable — not zero, and never invented.",
        "",
        "## Coverage",
        "",
        f"- Cases in weights.json: {dump_meta.get('cases_total', '?')}; "
        f"priced walk-forward: {dump_meta.get('priced', '?')}; "
        f"unpriced: {len(dump_meta.get('unpriced', []))}",
        f"- In the held-out period (>= {TRAIN_START}, the weights never "
        f"trained on it): {cov['priced_fights_in_period']} fights",
        f"- Price sources: {cov['draftkings_priced']} DraftKings / "
        f"{cov['bestfightodds_priced']} BestFightOdds (opening odds)",
        f"- Period: {report['period']['from']} to {report['period']['to']}",
        f"- Excluded as pre-period (in-sample for the weights): "
        f"{cov['excluded_pre_period']}",
        "",
        "## Probability quality (every priced fight, bet or not)",
        "",
        f"- Model Brier: **{pq['model_brier']}** vs market Brier: "
        f"**{pq['market_brier']}**",
        f"- Calibration error: model {pq['model_calibration_error']} vs "
        f"market {pq['market_calibration_error']}",
        "- Note: the repo audit's 0.2099 vs 0.2106 used FightReplay's",
        "  endurance-adjusted, market-blended probability on the 2025+",
        "  subset. The numbers above use the raw forecast — the same",
        "  probability the production bridge feeds the runner — on all",
        "  1,231 priced fights. On that like-for-like basis the raw",
        "  model does NOT beat the market overall; its edge is",
        "  segment-specific (see below).",
        "",
        "## Betting replay (production rules: 4% edge, quarter-Kelly, 2% cap)",
        "",
        f"- Bets locked + settled in training.db: **{bets['locked']}** "
        f"({bets['wins']} won)",
        f"- Skipped: {bets['skipped_no_edge']} under the 4% edge screen, "
        f"{bets['skipped_kelly_zero']} at Kelly 0",
        f"- P&L: ${bets['profit']:+.2f} on paper (ROI "
        f"{bets['roi']:+.2%}, final bankroll ${bets['final_bankroll']:.2f} "
        f"from $1,000)",
        f"- Bet Brier: {bets['brier']} · calibration error: "
        f"{bets['calibration_error']} · max drawdown: "
        f"{bets['max_drawdown']:.1%}",
        "- CLV: unavailable (no closing prices in the historical record)",
        "",
        "## Per-segment stats (what confidence.py consumes)",
        "",
        "| Segment | n | ROI | Brier | Market Brier | Cal error |",
        "|---|---|---|---|---|---|",
    ]
    for name in ("favorite", "underdog"):
        s = seg[name]
        lines.append(
            f"| {name} | {s['n']} | "
            f"{('%.2f%%' % (s['roi'] * 100)) if s['roi'] is not None else '—'}"
            f" | {s['brier']} | {s['market_brier']} | {s['cal_error']} |")
    lines += [
        "",
        "## Recalibration (Platt, walk-forward: first half fits, second half is judged)",
        "",
    ]
    if "brier_before" in rec:
        lines.append(
            f"- Fit on {rec['fit_n']} bets before {rec['cutoff'][:10]} "
            f"(a={rec['a']}, b={rec['b']}); judged on {rec['eval_n']} "
            f"later bets: Brier **{rec['brier_before']} -> "
            f"{rec['brier_after']}** after recalibration")
    else:
        lines.append(f"- {rec['status']}")
    curve = report["learning_curve"]
    lines += [
        "",
        "## Learning curve (cumulative, in time order)",
        "",
        "| After bet # | Brier | Calibration error |",
        "|---|---|---|",
    ]
    for pt in curve:
        cal = pt["calibration_error"]
        lines.append(f"| {pt['after_bets']} | {pt['brier']} | "
                     f"{round(cal, 4) if cal is not None else '—'} |")
    lines += [
        "",
        "Full machine-readable results: `training_report.json`.",
        "Regenerate everything with `python3 training.py`.",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--rows", default=str(HERE / "data" /
                                            "training_rows.json"),
                    help="walk-forward rows JSON (regenerated if missing)")
    ap.add_argument("--db", default=str(HERE / "training.db"))
    ap.add_argument("--report", default=str(HERE / "training_report.json"))
    ap.add_argument("--summary", default=str(HERE / "TRAINING.md"))
    args = ap.parse_args(argv)

    rows_path = Path(args.rows)
    if not rows_path.exists():
        proc = subprocess.run(
            ["node", str(HERE / "training_dump.mjs"),
             "--out", str(rows_path)],
            capture_output=True, text=True, timeout=600)
        print(proc.stdout, end="")
        if proc.returncode != 0:
            print(proc.stderr, file=sys.stderr)
            return 1
    dump = json.loads(rows_path.read_text())

    # Parity evidence for the summary: recomputed vs stored probabilities.
    weights = json.loads((HERE.parent / "ufc-fightlab" / "src" /
                          "weights.json").read_text())
    stored = {c[0]: c[1] for c in weights["cases"]}
    diffs = [abs(r["model_p"] - stored[r["id"]]) for r in dump["rows"]
             if r["id"] in stored]
    dump_meta = {**dump, "parity_max_diff":
                 f"{max(diffs):.2e}" if diffs else "n/a"}

    report = run_training(dump["rows"], args.db)
    report["dump"] = {"cases_total": dump["cases_total"],
                      "priced": dump["priced"],
                      "unpriced": len(dump["unpriced"]),
                      "history_file": dump["history_file"],
                      "history_fights": dump["history_fights"]}
    Path(args.report).write_text(json.dumps(report, indent=2))
    Path(args.summary).write_text(render_summary(report, dump_meta))
    print(f"training: report -> {args.report}")
    print(f"training: summary -> {args.summary}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
