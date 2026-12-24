"""Per-pick confidence score, 0-100.

Confidence is NOT the win probability. It answers a different question:
"how much should we trust this pick, given everything we know about the
pick, the segment it sits in, and the lane that made it?"

Formula (weights sum to 100):

  edge_strength      30 pts  min(edge / 0.10, 1) * 30
                       A 10-point edge over the de-vigged market earns
                       full marks; edges beyond that are not trusted more.
  prob_strength      20 pts  clamp((calibrated_prob - 0.50) / 0.40) * 20
                       A coin flip earns 0; a 90% shot earns the full 20.
  segment_cal        20 pts  (1 - min(segment_cal_error / 0.15, 1)) * 20
                       How honest this lane has historically been in this
                       segment (favourite/underdog x weight class).
                       Unknown segment history earns a neutral 10.
  clv_trend          15 pts  clamp((lane_recent_clv + 0.05) / 0.10) * 15
                       Is this lane currently beating the closing line?
                       -5% CLV earns 0, +5% earns the full 15.
  segment_sample     10 pts  min(segment_n / 200, 1) * 10
                       200 settled bets in the segment earns full marks.
  data_quality        5 pts  completeness * freshness_factor * 5
                       freshness_factor is 1.0 at <=5 min old, decaying
                       linearly to 0 at 60 min (stale odds = no trust).

HARD CAPS (applied after the sum, they override everything):
  - segment_n < 30                       -> capped at 49
  - segment calibration error > 10 pts   -> capped at 49
A capped pick can still be paper-bet, but it can never be presented as
high-confidence, and it can never carry a lane through the gate.
"""
from __future__ import annotations

CAP = 49
CAP_MIN_SEGMENT_N = 30
CAP_MAX_SEGMENT_CAL_ERROR = 0.10


def _clamp01(x):
    return max(0.0, min(1.0, x))


def segment_key(prob, market_prob, weight_class=None):
    """Segment a pick: favourite/underdog (by market price) x weight class."""
    side = "favorite" if market_prob >= 0.5 else "underdog"
    return f"{side}:{weight_class}" if weight_class else side


def confidence_score(*, calibrated_prob, edge, segment_cal_error=None,
                     segment_n=0, lane_recent_clv=None, data_completeness=1.0,
                     freshness_minutes=0.0):
    """Return {'score', 'components', 'capped', 'cap_reasons'}."""
    freshness_factor = _clamp01(1.0 - max(0.0, freshness_minutes - 5.0) / 55.0)
    components = {
        "edge_strength": round(min(max(edge, 0.0) / 0.10, 1.0) * 30, 2),
        "prob_strength": round(_clamp01((calibrated_prob - 0.50) / 0.40) * 20, 2),
        "segment_cal": (
            10.0 if segment_cal_error is None else
            round((1.0 - min(segment_cal_error / 0.15, 1.0)) * 20, 2)
        ),
        "clv_trend": (
            7.5 if lane_recent_clv is None else
            round(_clamp01((lane_recent_clv + 0.05) / 0.10) * 15, 2)
        ),
        "segment_sample": round(min(segment_n / 200.0, 1.0) * 10, 2),
        "data_quality": round(_clamp01(data_completeness) * freshness_factor * 5, 2),
    }
    score = sum(components.values())
    cap_reasons = []
    if segment_n < CAP_MIN_SEGMENT_N:
        cap_reasons.append(
            f"segment sample {segment_n} < {CAP_MIN_SEGMENT_N}")
    if (segment_cal_error is not None
            and segment_cal_error > CAP_MAX_SEGMENT_CAL_ERROR):
        cap_reasons.append(
            f"segment calibration error {segment_cal_error:.1%} > 10pts")
    capped = bool(cap_reasons)
    if capped:
        score = min(score, CAP)
    return {
        "score": round(score, 1),
        "components": components,
        "capped": capped,
        "cap_reasons": cap_reasons,
        "crosscheck_disagreement": False,
    }


def disagreement_penalty(result, primary_prob, crosscheck_prob):
    """Optional cross-check penalty (qwen cross-check is OFF by default;
    this applies only when a caller enabled it and got a probability).

    If the cross-check model strongly disagrees with the primary
    probability for the same selection, trust drops:
      |diff| >= 0.15  ->  -15 points
      |diff| >= 0.25  ->  -25 points
    The result is marked with crosscheck_disagreement=True so the feed
    can show it. The hard caps above still apply afterwards. Returns a
    new dict; the input is not mutated.
    """
    out = dict(result)
    if crosscheck_prob is None:
        return out
    diff = abs(primary_prob - crosscheck_prob)
    penalty = (25 if diff >= 0.25 - 1e-9
               else 15 if diff >= 0.15 - 1e-9 else 0)
    if penalty:
        out["score"] = round(max(0.0, out["score"] - penalty), 1)
        if out.get("capped"):
            out["score"] = min(out["score"], CAP)
        out["crosscheck_disagreement"] = True
        out["components"] = {**out["components"],
                             "crosscheck_penalty": -penalty}
    return out
