"""Safe self-reinforcement: recalibration + champion/challenger retrains.

Two mechanisms, both WALK-FORWARD ONLY. The cardinal rule of this module:

    Nothing dated on or after time T may influence a probability,
    calibration, or model used at time T.

(a) Recalibration — Platt scaling fitted ONLY on settled picks with
    settled_at strictly before the prediction date. Raw model
    probabilities go in, calibrated probabilities come out.

(b) Candidate retrains — a weekly retrain produces a CHALLENGER version
    in the registry (JSON). It runs in shadow. It is promoted to champion
    ONLY if, on the NEXT period after its training window (data it has
    never seen), it beats the champion on BOTH Brier and CLV. Beating the
    champion on its own training data proves nothing and is never used.

The registry file records every version, its training window, its
next-period metrics, and every promotion decision with its reason.
"""
from __future__ import annotations

import json
import math
from pathlib import Path


def _logit(p):
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))


def _sigmoid(x):
    return 1.0 / (1.0 + math.exp(-x))


def fit_platt(samples, cutoff_date):
    """Fit Platt scaling on samples settled STRICTLY BEFORE cutoff_date.

    samples: [{'prob': float, 'outcome': 0|1, 'settled_at': 'YYYY-MM-DD...'}]
    cutoff_date: ISO date/datetime string; only settled_at < cutoff counts.
    Returns {'a', 'b', 'n', 'cutoff'} — calibrated p = sigmoid(a*logit(p)+b).
    With < 20 usable samples, returns the identity (a=1, b=0): not enough
    evidence to recalibrate is itself a finding, not a licence to guess.
    """
    usable = [s for s in samples if s["settled_at"] < cutoff_date]
    if len(usable) < 20:
        return {"a": 1.0, "b": 0.0, "n": len(usable), "cutoff": cutoff_date,
                "identity": True}
    a, b = 1.0, 0.0
    lr, iters = 0.05, 800
    xs = [_logit(s["prob"]) for s in usable]
    ys = [float(s["outcome"]) for s in usable]
    n = len(usable)
    for _ in range(iters):
        ga = gb = 0.0
        for x, y in zip(xs, ys):
            err = _sigmoid(a * x + b) - y
            ga += err * x
            gb += err
        a -= lr * ga / n
        b -= lr * gb / n
    return {"a": a, "b": b, "n": n, "cutoff": cutoff_date, "identity": False}


def apply_platt(prob, params):
    return _sigmoid(params["a"] * _logit(prob) + params["b"])


# --------------------------------------------------------------------------
# Champion / challenger registry
# --------------------------------------------------------------------------

def _load_registry(path):
    p = Path(path)
    if p.exists():
        return json.loads(p.read_text())
    return {"champion": None, "challenger": None, "history": [],
            "promotions": []}


def _save_registry(path, reg):
    Path(path).write_text(json.dumps(reg, indent=2))


def register_champion(path, version, trained_through, metrics=None):
    reg = _load_registry(path)
    entry = {"version": version, "trained_through": trained_through,
             "metrics": metrics or {}, "status": "champion"}
    reg["champion"] = entry
    reg["history"].append(entry)
    _save_registry(path, reg)
    return entry


def register_challenger(path, version, trained_through, metrics=None):
    """Register a candidate retrain. It starts in shadow, always."""
    reg = _load_registry(path)
    entry = {"version": version, "trained_through": trained_through,
             "metrics": metrics or {}, "status": "shadow"}
    reg["challenger"] = entry
    reg["history"].append(entry)
    _save_registry(path, reg)
    return entry


def evaluate_promotion(path, *, period_start, period_end,
                       champion_next, challenger_next):
    """Decide promotion on NEXT-PERIOD metrics only.

    champion_next / challenger_next: {'brier': float, 'clv': float}
    scored on the SAME settled bets in [period_start, period_end).

    Promotion requires ALL of:
      - the evaluation period starts strictly after the challenger's
        training window ends (period_start > trained_through) — this is
        the no-leakage guard, enforced here, not by convention;
      - challenger Brier < champion Brier on that period;
      - challenger CLV  > champion CLV on that period.
    The decision (either way) is appended to the promotion log.
    """
    reg = _load_registry(path)
    challenger = reg.get("challenger")
    if challenger is None:
        decision = {"promoted": False, "reason": "no challenger registered",
                    "period": [period_start, period_end]}
        reg["promotions"].append(decision)
        _save_registry(path, reg)
        return decision
    if not period_start > challenger["trained_through"]:
        reason = ("evaluation period does not start strictly after the "
                  "challenger's training window — would leak")
        decision = {"promoted": False, "reason": reason,
                    "period": [period_start, period_end],
                    "challenger": challenger["version"]}
    elif not (challenger_next["brier"] < champion_next["brier"]
              and challenger_next["clv"] > champion_next["clv"]):
        reason = ("challenger did not beat champion on both Brier and CLV "
                  "in the next period")
        decision = {"promoted": False, "reason": reason,
                    "period": [period_start, period_end],
                    "challenger": challenger["version"],
                    "champion_next": champion_next,
                    "challenger_next": challenger_next}
    else:
        reason = "challenger beat champion on Brier and CLV in next period"
        old = reg["champion"]
        if old:
            old = dict(old, status="retired")
            reg["history"].append(old)
        reg["champion"] = dict(challenger, status="champion")
        reg["challenger"] = None
        decision = {"promoted": True, "reason": reason,
                    "period": [period_start, period_end],
                    "challenger": challenger["version"],
                    "champion_next": champion_next,
                    "challenger_next": challenger_next}
    reg["promotions"].append(decision)
    _save_registry(path, reg)
    return decision
