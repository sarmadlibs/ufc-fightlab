"""Scoring: honest, identical metrics for every lane (market included).

Definitions (all computed on SETTLED paper bets only):
  ROI          total profit / total staked. "After vig" is automatic: the
               odds we bet at already contain the book's margin.
  CLV          per bet: odds_taken * closing_de-vigged_prob - 1.
               Positive CLV means the price we took beat the market's
               final (closing) opinion. This is the earliest reliable
               signal of edge — it stabilises long before ROI does.
  Brier        mean (prob - outcome)^2 over win/loss bets (pushes excluded
               from all probability metrics). Lower is better. A lane only
               adds value if its Brier beats the market lane's Brier.
  Log loss     mean -log(prob of the actual outcome). Punishes confident
               wrongness much harder than Brier does.
  Calibration  bets are bucketed by predicted probability; calibration
               error is the count-weighted |avg predicted - win rate|
               across buckets, in probability points (0.05 = 5 points).
  Max drawdown largest peak-to-trough fall of the equity curve, as a
               fraction of the peak.
"""
from __future__ import annotations

import math

WINDOWS = (100, 300)  # plus 'all'
CAL_BUCKETS = [(0.0, 0.5), (0.5, 0.6), (0.6, 0.7), (0.7, 0.8), (0.8, 1.01)]


def _prob_bets(bets):
    """Bets usable for probability metrics (pushes excluded)."""
    return [b for b in bets if b["result"] in ("win", "loss")]


def _outcome(bet):
    return 1.0 if bet["result"] == "win" else 0.0


def calibration_detail(bets):
    """Per-bucket calibration table + weighted calibration error."""
    pb = _prob_bets(bets)
    detail = []
    weighted_err, total = 0.0, 0
    for lo, hi in CAL_BUCKETS:
        in_bucket = [b for b in pb if lo <= b["prob"] < hi]
        if not in_bucket:
            detail.append({"bucket": f"{lo:.1f}-{min(hi, 1.0):.1f}",
                           "n": 0, "avg_prob": None, "win_rate": None,
                           "error": None})
            continue
        avg_p = sum(b["prob"] for b in in_bucket) / len(in_bucket)
        win_rate = sum(_outcome(b) for b in in_bucket) / len(in_bucket)
        err = abs(avg_p - win_rate)
        weighted_err += err * len(in_bucket)
        total += len(in_bucket)
        detail.append({"bucket": f"{lo:.1f}-{min(hi, 1.0):.1f}",
                       "n": len(in_bucket),
                       "avg_prob": round(avg_p, 4),
                       "win_rate": round(win_rate, 4),
                       "error": round(err, 4)})
    return {
        "buckets": detail,
        "error": (weighted_err / total) if total else None,
    }


def max_drawdown(bets, starting_bankroll=1000.0):
    """Largest peak-to-trough equity fall, as a fraction of the peak."""
    bank = peak = starting_bankroll
    worst = 0.0
    for bet in bets:  # bets must be chronological
        bank += bet["profit"]
        peak = max(peak, bank)
        if peak > 0:
            worst = max(worst, (peak - bank) / peak)
    return worst


def compute_metrics(bets, starting_bankroll=1000.0):
    """All headline metrics for one list of settled bets (chronological)."""
    bets = list(bets)
    pb = _prob_bets(bets)
    staked = sum(b["stake"] for b in bets)
    profit = sum(b["profit"] for b in bets)
    clv_vals = [b["odds_taken"] * b["closing_prob"] - 1.0
                for b in pb if b.get("closing_prob") is not None]
    cal = calibration_detail(bets)
    return {
        "n": len(bets),
        "n_prob": len(pb),
        "wins": sum(1 for b in bets if b["result"] == "win"),
        "roi": (profit / staked) if staked else None,
        "profit": round(profit, 2),
        "clv": (sum(clv_vals) / len(clv_vals)) if clv_vals else None,
        "brier": (sum((b["prob"] - _outcome(b)) ** 2 for b in pb) / len(pb))
                 if pb else None,
        "log_loss": (
            sum(-math.log(min(max(
                b["prob"] if _outcome(b) == 1.0 else 1.0 - b["prob"],
                1e-12), 1.0)) for b in pb) / len(pb)
        ) if pb else None,
        "calibration_error": cal["error"],
        "calibration": cal["buckets"],
        "max_drawdown": max_drawdown(bets, starting_bankroll),
        "avg_edge": (sum(b["edge"] for b in bets) / len(bets))
                    if bets else None,
    }


def rolling_scores(bets):
    """{window_label: metrics} for windows 100 / 300 / all."""
    out = {}
    for w in WINDOWS:
        out[str(w)] = compute_metrics(bets[-w:])
    out["all"] = compute_metrics(bets)
    return out


def score_all(ledger):
    """{(lane, sport): rolling_scores} for every lane x sport in the DB."""
    grouped = {}
    for bet in ledger.settled_bets():
        grouped.setdefault((bet["lane"], bet["sport"]), []).append(bet)
    return {key: rolling_scores(rows) for key, rows in grouped.items()}


def gate_status(metrics, market_metrics, starting_bankroll=1000.0):
    """The BUILDOUT confidence gate. No manual override in v1.

    READY requires ALL of (on the lane's last-300 window):
      300+ settled bets, positive CLV, positive ROI, Brier better than
      the market lane's Brier on the same window, calibration error
      < 5 points, max drawdown < 25%.
    WATCH = 100+ bets and at least half the criteria met.
    Otherwise RED. Returns the failing criteria by name.
    """
    criteria = {}
    if metrics is None:
        return {"status": "RED", "criteria": {}, "failing": ["no bets"]}
    criteria["300+ bets"] = metrics["n"] >= 300
    criteria["positive CLV"] = (metrics["clv"] is not None
                                and metrics["clv"] > 0)
    criteria["positive ROI"] = (metrics["roi"] is not None
                                and metrics["roi"] > 0)
    criteria["Brier beats market"] = (
        metrics["brier"] is not None
        and market_metrics is not None
        and market_metrics.get("brier") is not None
        and metrics["brier"] < market_metrics["brier"]
    )
    criteria["calibration < 5pts"] = (
        metrics["calibration_error"] is not None
        and metrics["calibration_error"] < 0.05
    )
    criteria["drawdown < 25%"] = metrics["max_drawdown"] < 0.25
    failing = [k for k, ok in criteria.items() if not ok]
    if not failing:
        status = "READY"
    elif metrics["n"] >= 100 and len(failing) <= len(criteria) // 2:
        status = "WATCH"
    else:
        status = "RED"
    return {"status": status, "criteria": criteria, "failing": failing}
