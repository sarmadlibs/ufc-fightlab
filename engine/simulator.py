"""Monte Carlo bankroll simulator + live card replay.

Monte Carlo: given picks with calibrated probabilities, decimal odds and
stakes, simulate each pick as an independent Bernoulli(prob) trial and
track the bankroll path. >= 10,000 sims by default. This answers "if our
probabilities are right, what does the bankroll distribution look like —
including how often do we go broke?" It does NOT prove the probabilities
are right; scoring.py and the gate exist for that.

Live card replay: steps through the bundled FIXTURE card tick by tick —
odds drift in, picks lock per lane, results settle — emitting a
timestamped JSONL event stream the dashboard reads in real time. All
fixture data is invented and labeled FIXTURE; nothing here is a real
DraftKings line.
"""
from __future__ import annotations

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from confidence import confidence_score, segment_key
from ledger import Ledger, STARTING_BANKROLL
from money import american_to_decimal, devig_two_way, kelly_stake
from scoring import gate_status, score_all

EDGE_THRESHOLD = 0.04
MARKET_FLAT_STAKE = 10.00


# ---------------------------------------------------------------------------
# Monte Carlo
# ---------------------------------------------------------------------------

def _percentile(sorted_vals, q):
    if not sorted_vals:
        return None
    idx = min(len(sorted_vals) - 1, max(0, int(q * len(sorted_vals))))
    return sorted_vals[idx]


def monte_carlo(picks, bankroll=STARTING_BANKROLL, sims=10000, seed=42):
    """picks: [{'prob', 'odds' (decimal), 'stake'}]. Returns distribution
    summary of the ending bankroll across `sims` simulated runs."""
    if sims < 10000:
        raise ValueError("Monte Carlo requires >= 10,000 sims")
    rng = random.Random(seed)
    endings = []
    ruins = 0
    for _ in range(sims):
        bank = float(bankroll)
        ruined = False
        for pick in picks:
            if rng.random() < pick["prob"]:
                bank += pick["stake"] * (pick["odds"] - 1.0)
            else:
                bank -= pick["stake"]
            if bank <= 0:
                ruined = True
                bank = 0.0
                break
        endings.append(bank)
        ruins += 1 if ruined else 0
    endings.sort()
    mid = len(endings) // 2
    median = (endings[mid] if len(endings) % 2
              else (endings[mid - 1] + endings[mid]) / 2)
    return {
        "sims": sims,
        "n_picks": len(picks),
        "starting_bankroll": bankroll,
        "mean_ending": round(sum(endings) / len(endings), 2),
        "median_ending": round(median, 2),
        "p5_ending": round(_percentile(endings, 0.05), 2),
        "p95_ending": round(_percentile(endings, 0.95), 2),
        "min_ending": round(endings[0], 2),
        "max_ending": round(endings[-1], 2),
        "p_ruin": round(ruins / sims, 4),
        "p_profit": round(
            sum(1 for e in endings if e > bankroll) / sims, 4),
    }


# ---------------------------------------------------------------------------
# Live card replay (fixture)
# ---------------------------------------------------------------------------

def _ts(base, offset_min):
    return (base + timedelta(minutes=offset_min)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _lane_decision(lane, fight, tick, segment_history):
    """Decide one lane's pick for one fight at the final pre-lock tick.

    Returns a pick dict or a pass dict. fightlab uses the fixture's model
    probabilities, chip uses its own, market takes the de-vigged favourite
    at a flat stake (the baseline every other lane must beat).
    """
    odds_a = american_to_decimal(tick["odds_a"])
    odds_b = american_to_decimal(tick["odds_b"])
    mkt_a, mkt_b = devig_two_way(odds_a, odds_b)
    if lane == "market":
        if mkt_a >= mkt_b:
            sel, prob, odds = fight["side_a"], mkt_a, odds_a
        else:
            sel, prob, odds = fight["side_b"], mkt_b, odds_b
        return {"selection": sel, "prob": prob, "raw_prob": prob,
                "market_prob": prob, "odds": odds,
                "stake": MARKET_FLAT_STAKE, "closing_prob": prob}
    prob_a = fight["model_prob_a"] if lane == "fightlab" else fight["chip_prob_a"]
    cands = [
        (fight["side_a"], prob_a, mkt_a, odds_a),
        (fight["side_b"], 1.0 - prob_a, mkt_b, odds_b),
    ]
    sel, prob, mkt, odds = max(cands, key=lambda c: c[1] - c[2])
    edge = prob - mkt
    if edge < EDGE_THRESHOLD:
        return {"pass": True, "reason": f"edge {edge:+.1%} < {EDGE_THRESHOLD:.0%}",
                "closing_prob": mkt_a if sel == fight["side_a"] else mkt_b}
    stake = kelly_stake(prob, odds, STARTING_BANKROLL)
    if stake <= 0:
        return {"pass": True, "reason": "Kelly stake is 0",
                "closing_prob": mkt}
    seg = segment_key(prob, mkt, fight.get("weight_class"))
    conf = confidence_score(
        calibrated_prob=prob, edge=edge,
        segment_cal_error=segment_history.get("cal_error"),
        segment_n=segment_history.get("n", 0),
        lane_recent_clv=0.0, data_completeness=1.0, freshness_minutes=2.0)
    return {"selection": sel, "prob": prob, "raw_prob": prob,
            "market_prob": mkt, "odds": odds, "stake": stake,
            "segment": seg, "confidence": conf, "closing_prob": mkt}


def run_replay(fixture_path, db_path, stream_path):
    """Step through the fixture card, writing ledger rows + a JSONL stream.

    Returns a summary dict (also the final stream event)."""
    data = json.loads(Path(fixture_path).read_text())
    assert data.get("FIXTURE") is True, "replay only runs on labeled fixtures"
    base = datetime.strptime(data["base_time"], "%Y-%m-%dT%H:%M:%SZ") \
        .replace(tzinfo=timezone.utc)
    if Path(db_path).exists():
        Path(db_path).unlink()  # replay is reproducible: start clean
    ledger = Ledger(db_path)
    stream = open(stream_path, "w")

    def emit(offset_min, type_, **fields):
        rec = {"ts": _ts(base, offset_min), "type": type_, **fields}
        stream.write(json.dumps(rec) + "\n")
        stream.flush()
        return rec

    emit(0, "card_open", event=data["event_name"], fixture=True,
         label=data["label"])
    card_history = data.get("segment_history", {"n": 0, "cal_error": None})
    locked = []  # (pick_id, lane, fight, decision)
    # Timeline: all ticks across fights, in offset order; a fight's pick
    # locks immediately after its final tick.
    timeline = []
    for fi, fight in enumerate(data["fights"]):
        for ti, tick in enumerate(fight["ticks"]):
            timeline.append((tick["offset_min"], fi, ti))
    timeline.sort()
    decided = set()
    for offset, fi, ti in timeline:
        fight = data["fights"][fi]
        tick = fight["ticks"][ti]
        ledger.add_event(fight["fight_id"], data["sport"],
                         f"{fight['side_a']} vs {fight['side_b']}",
                         _ts(base, 120), venue=data.get("venue"),
                         created_at=_ts(base, 0))
        odds_a = american_to_decimal(tick["odds_a"])
        odds_b = american_to_decimal(tick["odds_b"])
        is_last = ti == len(fight["ticks"]) - 1
        ledger.add_snapshot(fight["fight_id"], "FIXTURE", _ts(base, offset),
                            fight["side_a"], fight["side_b"], odds_a, odds_b,
                            is_closing=is_last)
        emit(offset, "odds_snapshot", fight=fight["fight_id"],
             side_a=fight["side_a"], side_b=fight["side_b"],
             odds_a=tick["odds_a"], odds_b=tick["odds_b"],
             closing=is_last)
        if not is_last or fi in decided:
            continue
        decided.add(fi)
        seg_hist = fight.get("segment_history", card_history)
        for lane in ("fightlab", "market", "chip"):
            d = _lane_decision(lane, fight, tick, seg_hist)
            if d.get("pass"):
                emit(offset, "pass", lane=lane, fight=fight["fight_id"],
                     reason=d["reason"])
                continue
            conf = d.get("confidence", {})
            pick_id = ledger.lock_pick(
                lane=lane,
                model_version=("fightlab-v17" if lane == "fightlab" else
                               "market-devig-v1" if lane == "market" else
                               "chip-shadow-v1"),
                event_id=fight["fight_id"], sport=data["sport"],
                selection=d["selection"],
                segment=d.get("segment") or segment_key(
                    d["prob"], d["market_prob"], fight.get("weight_class")),
                raw_prob=d["raw_prob"], prob=d["prob"],
                market_prob=d["market_prob"], odds_taken=d["odds"],
                stake=d["stake"],
                confidence=conf.get("score") if conf else None,
                reason=("fixture replay" if lane != "chip" else
                        "fixture replay (shadow lane)"),
                locked_at=_ts(base, offset))
            locked.append((pick_id, lane, fight, d))
            emit(offset, "pick_locked", lane=lane, fight=fight["fight_id"],
                 selection=d["selection"], prob=round(d["prob"], 4),
                 market_prob=round(d["market_prob"], 4),
                 edge=round(d["prob"] - d["market_prob"], 4),
                 odds_taken=round(d["odds"], 4), stake=d["stake"],
                 confidence=conf.get("score") if conf else None,
                 confidence_capped=conf.get("capped") if conf else None)
    # Settlement: results are part of the fixture, in card order.
    for i, (pick_id, lane, fight, d) in enumerate(locked):
        winner = (fight["side_a"] if fight["winner"] == "A"
                  else fight["side_b"])
        res = ledger.settle_pick(pick_id, winner, d["closing_prob"],
                                 _ts(base, 180 + i * 5))
        emit(180 + i * 5, "settled", lane=lane, fight=fight["fight_id"],
             selection=d["selection"], winner=winner, **res)
    scores = score_all(ledger)
    mc_picks = [{"prob": d["prob"], "odds": d["odds"], "stake": d["stake"]}
                for _, lane, _, d in locked if lane == "fightlab"]
    mc = monte_carlo(mc_picks) if mc_picks else None
    if mc:
        emit(300, "monte_carlo", lane="fightlab", **mc)
    gates = {}
    market_metrics = (scores.get(("market", data["sport"]), {})
                      .get("all"))
    for lane in ("fightlab", "market", "chip"):
        m = scores.get((lane, data["sport"]), {}).get("all")
        gates[lane] = gate_status(m, market_metrics)
        emit(301, "gate", lane=lane, **gates[lane])
    summary = {
        "fixture": True,
        "event": data["event_name"],
        "picks_per_lane": {
            lane: sum(1 for _, ln, _, _ in locked if ln == lane)
            for lane in ("fightlab", "market", "chip")},
        "scores": {f"{lane}:{sport}": windows["all"]
                   for (lane, sport), windows in scores.items()},
        "monte_carlo_fightlab": mc,
        "gates": gates,
    }
    emit(302, "card_complete", summary=summary)
    stream.close()
    ledger.close()
    return summary


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Fixture card replay")
    ap.add_argument("--fixture", default="fixture_card.json")
    ap.add_argument("--db", default="engine.db")
    ap.add_argument("--stream", default="stream.jsonl")
    args = ap.parse_args()
    here = Path(__file__).parent
    result = run_replay(here / args.fixture if not Path(args.fixture).is_absolute()
                        else args.fixture,
                        args.db, args.stream)
    print(json.dumps(result, indent=2, default=str))
