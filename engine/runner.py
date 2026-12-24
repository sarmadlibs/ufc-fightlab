"""Live odds runner — the loop that feeds the paper ledger real lines.

    python3 runner.py --once --sport mma_mixed_martial_arts
    python3 runner.py --sport mma_mixed_martial_arts --interval 900
    python3 runner.py --settle scores.json

What one pass does:
  1. Pull DraftKings h2h odds from The Odds API. Live when ODDS_API_KEY
     is set (env or local .env); otherwise it loads the recorded
     sample_odds_mma.json and labels EVERYTHING it writes "SAMPLE".
  2. Write events + odds_snapshots into the ledger.
  3. Run the edge screen (4%+ edge, quarter-Kelly capped at 2%) for the
     fightlab lane — but ONLY where a model probability exists (see
     --probs below). No probability, no pick: the snapshot is kept and
     a "no model price" note is recorded instead. Probabilities are
     never invented here.

Model probabilities / the FightLab JS bridge (TODO):
  The FightLab model lives in JavaScript (src/model.js in the repo).
  Until a bridge exists, probabilities enter through a JSON file:

      python3 runner.py --once --probs probs.json

      probs.json = {"model_version": "fightlab-v17-bridge",
                    "probabilities": {"<event_id>":
                        {"<fighter name>": 0.62, ...}}}

  The bridge (TODO) is a small Node script that loads the FightLab
  model, prices each upcoming event, and writes exactly that file.
  The runner's side of the interface is done and tested.

Settlement:
  --settle takes a scores payload in The Odds API scores shape (a list,
  or {"data": [...]}) of {"id", "completed", "scores": [{"name",
  "score"}]}. For MMA the winner is the fighter with the higher score
  (1 vs 0). Open paper bets on completed events settle through the
  ledger's existing settle_pick path. Nothing else is touched.

Credit guard (free plan = 500 credits/month):
  Every response's credit counters (headers live, "usage" in recorded
  payloads) are tracked in a state file next to the database. Polling
  stops at 450 credits used in the month — a hard stop with a plain
  log line, so a stuck loop can never burn the month's budget.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from adapters import OddsApiAdapter          # noqa: E402
from confidence import confidence_score, segment_key  # noqa: E402
from ledger import Ledger                     # noqa: E402
from money import devig_two_way, kelly_stake  # noqa: E402
from scoring import calibration_detail        # noqa: E402

HERE = Path(__file__).parent
EDGE_THRESHOLD = 0.04
CREDIT_LIMIT = 450          # stop polling at 450 of the free 500/month
DEFAULT_INTERVAL = 900      # seconds between polls in loop mode


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _log(msg):
    print(f"[{_now()}] {msg}", flush=True)


# ---------------------------------------------------------------------------
# Credit guard
# ---------------------------------------------------------------------------

class CreditGuard:
    """Monthly Odds API credit budget, persisted as JSON.

    `record(usage)` accepts the adapter's usage dict; the API's own
    requests_used counter (cumulative for the month) is authoritative
    when present, otherwise deltas of requests_last accumulate.
    """

    def __init__(self, state_path, limit=CREDIT_LIMIT):
        self.path = Path(state_path)
        self.limit = limit
        self.state = {"month": _now()[:7], "used": 0}
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text())
                if saved.get("month") == self.state["month"]:
                    self.state = saved
            except (ValueError, OSError):
                pass

    def record(self, usage):
        if not usage:
            return self.state["used"]
        if "requests_used" in usage:
            self.state["used"] = max(self.state["used"],
                                     int(usage["requests_used"]))
        elif "requests_last" in usage:
            self.state["used"] += int(usage["requests_last"])
        self.path.write_text(json.dumps(self.state))
        return self.state["used"]

    @property
    def used(self):
        return self.state["used"]

    @property
    def exhausted(self):
        return self.state["used"] >= self.limit


# ---------------------------------------------------------------------------
# Probability source (FightLab bridge interface — see module docstring)
# ---------------------------------------------------------------------------

def _segment_history(ledger, lane, segment):
    """Settled history for one lane x segment: sample size + cal error.

    Feeds the confidence score so a runner-locked pick is stamped with
    the same confidence the simulator path computes. Segments with no
    settled bets return n=0 / cal_error=None, which caps confidence
    at 49 by design (see confidence.py).
    """
    settled = ledger.settled_bets(lane=lane)
    seg_bets = [b for b in settled if b.get("segment") == segment]
    if not seg_bets:
        return {"n": 0, "cal_error": None}
    return {"n": len(seg_bets),
            "cal_error": calibration_detail(seg_bets)["error"]}


def load_probabilities(path):
    """Load a bridge probabilities file. Returns (probs, model_version)
    where probs maps event_id -> {fighter_name: probability}."""
    if not path:
        return {}, None
    data = json.loads(Path(path).read_text())
    return data.get("probabilities", {}), data.get("model_version")


# ---------------------------------------------------------------------------
# One pass
# ---------------------------------------------------------------------------

def _lane_bankroll(ledger, lane="fightlab"):
    curve = ledger.equity_curve(lane)
    return curve[-1][1] if curve else 1000.0


def _note(notes_path, record):
    with open(notes_path, "a") as fh:
        fh.write(json.dumps(record) + "\n")


def run_once(db_path, sport, probs=None, model_version=None,
             sample_path=None, adapter=None, guard=None,
             notes_path=None):
    """One odds pass. Returns a summary dict. Never invents a price."""
    probs = probs or {}
    ledger = Ledger(db_path)
    notes_path = Path(notes_path) if notes_path else \
        Path(db_path).with_name("runner_notes.jsonl")
    live = adapter is not None and adapter.api_key
    source = "LIVE" if live else "SAMPLE"
    if adapter is None:
        adapter = OddsApiAdapter()
    try:
        if live:
            events = adapter.fetch(sport)
        else:
            raw = json.loads(Path(sample_path).read_text())
            events = adapter.load_payload(raw)
        if guard is not None:
            used = guard.record(adapter.usage)
            _log(f"{source}: credits used this month: {used}"
                 f" / {guard.limit} guard limit")
        stamp = _now()
        snapshots = picks = notes = 0
        bankroll = _lane_bankroll(ledger)
        for ev in events:
            ledger.add_event(ev["id"], ev["sport"], ev["name"],
                             ev["starts_at"], venue=ev["venue"],
                             created_at=stamp)
            a, b = ev["sides"]
            book = ev["book"] if live else f"{ev['book']}-sample"
            ledger.add_snapshot(ev["id"], book, ev["taken_at"] or stamp,
                                a["name"], b["name"],
                                a["decimal"], b["decimal"])
            snapshots += 1
            ev_probs = probs.get(ev["id"])
            if not ev_probs:
                _note(notes_path, {
                    "ts": stamp, "type": "no_model_price",
                    "source": source, "event_id": ev["id"],
                    "event": ev["name"],
                    "note": "snapshot recorded; no model probability "
                            "available, no pick locked"})
                notes += 1
                continue
            mkt_a, mkt_b = devig_two_way(a["decimal"], b["decimal"])
            market = {a["name"]: mkt_a, b["name"]: mkt_b}
            # Best-edge side only: one pick per lane per event.
            best = None
            for side in (a, b):
                p = ev_probs.get(side["name"])
                if p is None:
                    continue
                edge = p - market[side["name"]]
                if best is None or edge > best[2]:
                    best = (side, p, edge)
            if best is None:
                _note(notes_path, {
                    "ts": stamp, "type": "no_model_price",
                    "source": source, "event_id": ev["id"],
                    "event": ev["name"],
                    "note": "probability file had no price for either "
                            "side; no pick locked"})
                notes += 1
                continue
            side, prob, edge = best
            if edge < EDGE_THRESHOLD:
                _log(f"{source}: pass {ev['name']} — best edge "
                     f"{edge:+.1%} < {EDGE_THRESHOLD:.0%}")
                continue
            stake = kelly_stake(prob, side["decimal"], bankroll)
            if stake <= 0:
                _log(f"{source}: pass {ev['name']} — Kelly stake is 0")
                continue
            seg = segment_key(prob, market[side["name"]])
            hist = _segment_history(ledger, "fightlab", seg)
            conf = confidence_score(
                calibrated_prob=prob, edge=edge,
                segment_cal_error=hist["cal_error"],
                segment_n=hist["n"],
                lane_recent_clv=None, data_completeness=1.0,
                freshness_minutes=0.0)
            reason = (f"{source} odds runner: edge {edge:+.1%} "
                      f"vs de-vigged DraftKings; confidence "
                      f"{conf['score']:.0f}/100")
            if conf["capped"]:
                reason += " (capped: " + "; ".join(conf["cap_reasons"]) + ")"
            try:
                ledger.lock_pick(
                    lane="fightlab",
                    model_version=model_version or "fightlab-bridge",
                    event_id=ev["id"], sport=ev["sport"],
                    selection=side["name"], segment=seg,
                    raw_prob=prob, prob=prob,
                    market_prob=market[side["name"]],
                    odds_taken=side["decimal"], stake=stake,
                    confidence=conf["score"],
                    reason=reason,
                    locked_at=stamp)
                picks += 1
                _log(f"{source}: LOCKED {side['name']} in {ev['name']} "
                     f"@ {side['decimal']:.2f}, stake ${stake:.2f}, "
                     f"edge {edge:+.1%}")
            except sqlite3.IntegrityError:
                _log(f"{source}: already locked, skipping {ev['name']}")
        summary = {"source": source, "sport": sport,
                   "events_priced": len(events), "snapshots": snapshots,
                   "picks_locked": picks, "no_model_price": notes,
                   "credits_used": guard.used if guard else None}
        _log(f"{source}: pass complete — {snapshots} snapshots, "
             f"{picks} picks locked, {notes} without a model price")
        return summary
    finally:
        ledger.close()


# ---------------------------------------------------------------------------
# Settlement
# ---------------------------------------------------------------------------

def _closing_prob(ledger, event_id, selection):
    row = ledger.conn.execute(
        "SELECT side_a, side_b, odds_a, odds_b FROM odds_snapshots"
        " WHERE event_id = ? ORDER BY id DESC LIMIT 1",
        (event_id,)).fetchone()
    if row is None:
        return None
    pa, _ = devig_two_way(row["odds_a"], row["odds_b"])
    return pa if selection == row["side_a"] else 1.0 - pa


def settle_scores(db_path, scores_path):
    """Settle open paper bets from an Odds API scores payload."""
    payload = json.loads(Path(scores_path).read_text())
    games = payload.get("data") if isinstance(payload, dict) else payload
    ledger = Ledger(db_path)
    settled = skipped = 0
    try:
        for game in games or []:
            if not game.get("completed"):
                skipped += 1
                continue
            scores = {s["name"]: float(s["score"])
                      for s in game.get("scores") or []
                      if str(s.get("score", "")).replace(".", "", 1)
                      .lstrip("-").isdigit()}
            if len(scores) != 2 or len(set(scores.values())) != 2:
                _log(f"settle: no clear winner for {game.get('id')}, "
                     "skipping")
                skipped += 1
                continue
            winner = max(scores, key=scores.get)
            open_picks = [p for p in ledger.all_picks()
                          if p["event_id"] == game["id"]
                          and p["bet_status"] == "open"]
            if not open_picks:
                skipped += 1
                continue
            for pick in open_picks:
                res = ledger.settle_pick(
                    pick["id"], winner,
                    _closing_prob(ledger, game["id"], pick["selection"]),
                    _now())
                settled += 1
                _log(f"settle: {pick['selection']} ({pick['lane']}) — "
                     f"{res['result']}, profit ${res['profit']:+.2f} "
                     f"(winner: {winner})")
            ledger.conn.execute(
                "UPDATE events SET status = 'final', winner = ?"
                " WHERE id = ?", (winner, game["id"]))
            ledger.conn.commit()
        _log(f"settle: {settled} bets settled, {skipped} games skipped")
        return {"settled": settled, "skipped": skipped}
    finally:
        ledger.close()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(description="FightLab live odds runner")
    ap.add_argument("--once", action="store_true",
                    help="one odds pass, then exit")
    ap.add_argument("--sport", default="mma_mixed_martial_arts")
    ap.add_argument("--db", default=str(HERE / "engine.db"))
    ap.add_argument("--sample", default=str(HERE / "sample_odds_mma.json"),
                    help="recorded odds payload used when no key is set")
    ap.add_argument("--probs", default=None,
                    help="model probabilities JSON (FightLab bridge)")
    ap.add_argument("--interval", type=int, default=DEFAULT_INTERVAL,
                    help="seconds between polls in loop mode")
    ap.add_argument("--settle", default=None,
                    help="scores JSON payload to settle from, then exit")
    args = ap.parse_args(argv)

    if args.settle:
        settle_scores(args.db, args.settle)
        return 0

    probs, model_version = load_probabilities(args.probs)
    guard = CreditGuard(Path(args.db).with_name("odds_credits.json"))
    if guard.exhausted:
        _log(f"credit guard: {guard.used} credits already used this "
             f"month (limit {guard.limit}). Not polling.")
        return 0
    while True:
        run_once(args.db, args.sport, probs=probs,
                 model_version=model_version,
                 sample_path=args.sample, guard=guard)
        if args.once:
            return 0
        if guard.exhausted:
            _log(f"credit guard: hit {guard.limit} credits this month. "
                 "Polling stopped — the free plan is 500/month.")
            return 0
        _log(f"sleeping {args.interval}s until the next poll")
        time.sleep(args.interval)


if __name__ == "__main__":
    sys.exit(main())
