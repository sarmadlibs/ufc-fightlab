#!/usr/bin/env python3
"""Retraining, challenger only: we own the model lifecycle now.

Sarosh's scripts/train.mjs fit the champion weights with sklearn
(LogisticRegression, C=.04 for the win model, C=.08 for the method
model, no intercept) and overwrote src/weights.json in place. That
script is his, the sklearn dependency is not guaranteed on the
group's machines, and overwriting the champion is exactly what this
engine's rules forbid.

retrain.py therefore:
  1. dumps train/test feature rows with dump_features.mjs (the repo's
     own Model, collection logic identical to train.mjs, split at
     2024-01-01);
  2. fits the same two models with plain full-batch gradient descent
     in pure Python stdlib (no numpy, no sklearn), same objective
     shape: sum of log losses + ||w||^2 / (2C), no intercept;
  3. writes data/weights_challenger.json in the weights.json shape
     ({win, method, stats}) and registers the version as a CHALLENGER
     in the champion/challenger registry (relearn.py). It runs in
     shadow. Promotion still requires beating the champion on
     next-period Brier AND CLV via relearn.evaluate_promotion.

It NEVER writes src/weights.json or any repo file, and never touches
the registry's champion entry (except seeding it once, from the
champion weights' own recorded stats, if the registry is empty).

If the challenger's test Brier is wildly worse than the champion's
recorded test Brier (> 1.5x), it is still saved and registered, but
flagged loudly in the output and in its registry metrics: a bad
challenger is information, not an emergency.

Usage:
  python3 retrain.py [--history data/history_merged.json]
                     [--max-iter 1200] [--out data/weights_challenger.json]
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import time
from datetime import date
from operator import mul
from pathlib import Path

HERE = Path(__file__).parent
DEFAULT_REPO = HERE.parent / "ufc-fightlab"
DEFAULT_OUT = HERE / "data" / "weights_challenger.json"
DEFAULT_REGISTRY = HERE / "data" / "model_registry.json"
DEFAULT_DUMP = HERE / "data" / "features_dump.json"

WIN_C = 0.04      # same as train.mjs
METHOD_C = 0.08   # same as train.mjs
WILD_FACTOR = 1.5


def _sigmoid(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def fit_logistic(rows_x, rows_y, C, max_iter=1200, tol=1e-7):
    """Full-batch GD for no-intercept L2 logistic regression.

    Objective (sklearn's, rescaled): mean log loss + ||w||^2/(2*C*N).
    Step size 1/L with L the standard logistic smoothness bound.
    Returns (weights, iters_run, final_loss).
    """
    n = len(rows_x)
    dim = len(rows_x[0])
    cols = list(zip(*rows_x))
    lam = 1.0 / (C * n)
    mean_sq = sum(sum(map(mul, r, r)) for r in rows_x) / n
    lr = 1.0 / (0.25 * mean_sq + lam)
    w = [0.0] * dim
    prev_loss = None
    stall = 0
    iters = 0
    for iters in range(1, max_iter + 1):
        scores = [0.0] * n
        for wj, col in zip(w, cols):
            if wj != 0.0:
                scores = [s + wj * c for s, c in zip(scores, col)]
        errs = []
        loss = 0.0
        for s, y in zip(scores, rows_y):
            p = _sigmoid(s)
            errs.append(p - y)
            pc = min(max(p, 1e-15), 1 - 1e-15)
            loss -= math.log(pc if y else 1.0 - pc)
        loss = loss / n + 0.5 * lam * sum(map(mul, w, w))
        if prev_loss is not None:
            if prev_loss - loss < tol * max(1.0, abs(prev_loss)):
                stall += 1
                if stall >= 25:
                    break
            else:
                stall = 0
        prev_loss = loss
        grad_scale = lr / n
        w = [wj - grad_scale * sum(map(mul, errs, col)) - lr * lam * wj
             for wj, col in zip(w, cols)]
    return w, iters, prev_loss


def summarize(rows, win, method):
    """Same summary train.mjs computed on the test split."""
    n = len(rows)
    correct = brier = log = conf = elo = 0.0
    right = cm = 0
    for r in rows:
        p = _sigmoid(sum(map(mul, r["x"], win)))
        y = r["y"]
        correct += (p >= 0.5) == (y == 1)
        brier += (p - y) ** 2
        pc = min(max(p, 1e-15), 1 - 1e-15)
        log -= math.log(pc if y else 1.0 - pc)
        conf += max(p, 1 - p)
        elo += (r["x"][0] >= 0) == (y == 1)
        if r["m"] >= 0:
            u = [sum(map(mul, r["mx"], c)) for c in method]
            right += u.index(max(u)) == r["m"]
            cm += 1
    return {"n": n, "correct": int(correct), "acc": correct / n,
            "brier": brier / n, "log": log / n, "conf": conf / n,
            "methodAcc": (right / cm) if cm else None, "elo": elo / n}


def dump_features(repo, history, dump_path):
    cmd = ["node", str(HERE / "dump_features.mjs"),
           "--history", str(history), "--out", str(dump_path),
           "--repo", str(repo)]
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=600)
    if proc.returncode != 0:
        raise RuntimeError(f"dump_features failed: {proc.stderr.strip()}")
    return json.loads(Path(dump_path).read_text())


def run_retrain(repo=DEFAULT_REPO, history=None, out=DEFAULT_OUT,
                registry=DEFAULT_REGISTRY, dump_path=DEFAULT_DUMP,
                max_iter=1200, log=print):
    repo = Path(repo)
    history = Path(history) if history else repo / "src" / "history.json"
    started = time.time()
    data = dump_features(repo, history, dump_path)
    train, test = data["train"], data["test"]
    if not train or not test:
        raise RuntimeError(
            f"not enough rows to retrain (train={len(train)}, "
            f"test={len(test)})")
    log(f"rows: {len(train)} train, {len(test)} test "
        f"(split at 2024-01-01)")

    win, win_iters, win_loss = fit_logistic(
        [r["x"] for r in train], [r["y"] for r in train],
        C=WIN_C, max_iter=max_iter)
    log(f"win model: {win_iters} GD iterations, "
        f"train loss {win_loss:.4f}")

    mrows = [r for r in train if r["m"] >= 0]
    method = []
    for klass in range(3):
        wk, it_k, _ = fit_logistic(
            [r["mx"] for r in mrows],
            [1 if r["m"] == klass else 0 for r in mrows],
            C=METHOD_C, max_iter=max_iter)
        method.append(wk)
        log(f"method class {klass}: {it_k} GD iterations "
            f"on {len(mrows)} rows")

    stats_total = summarize(test, win, method)
    trained_through = max(r["date"] for r in train)
    stats = {"total": stats_total, "trained": len(train),
             "through": test[-1]["date"]}

    champion = json.loads((repo / "src" / "weights.json").read_text())
    champ_stats = (champion.get("stats") or {}).get("total") or {}
    champ_brier = champ_stats.get("brier")
    wild = (champ_brier is not None
            and stats_total["brier"] > WILD_FACTOR * champ_brier)

    payload = {
        "win": win, "method": method, "stats": stats,
        "source": "retrain.py (pure Python GD, no sklearn)",
        "trained_on": str(history),
        "note": ("CHALLENGER ONLY. Never replaces src/weights.json. "
                 "Promotion requires beating the champion on "
                 "next-period Brier and CLV (relearn.py)."),
    }
    if wild:
        payload["flag"] = (
            f"test Brier {stats_total['brier']:.4f} is more than "
            f"{WILD_FACTOR}x the champion's {champ_brier:.4f}: treat "
            "this challenger as suspect")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload) + "\n")

    # Registry: seed the champion once from its own recorded stats if
    # the registry has none, then register this run as challenger.
    sys.path.insert(0, str(HERE))
    from relearn import register_challenger, register_champion, \
        _load_registry
    reg = _load_registry(str(registry))
    if reg.get("champion") is None and champ_stats:
        champ_version = ("fightlab-weights-"
                         + str((champion.get("stats") or {})
                               .get("through", "unknown")))
        register_champion(str(registry), champ_version,
                          str((champion.get("stats") or {})
                              .get("through", "")),
                          metrics=champ_stats)
        log(f"registry: seeded champion {champ_version} from "
            "src/weights.json stats")
    version = f"challenger-pure-python-{date.today().isoformat()}"
    metrics = {"test": stats_total, "trained": len(train),
               "history": str(history)}
    if wild:
        metrics["flag"] = payload["flag"]
    register_challenger(str(registry), version, trained_through,
                        metrics=metrics)
    log(f"registry: registered {version} as challenger (shadow only)")

    summary = {"version": version, "out": str(out),
               "registry": str(registry), "trained": len(train),
               "trained_through": trained_through,
               "test": stats_total, "champion_test": champ_stats,
               "wild": wild, "flag": payload.get("flag"),
               "seconds": round(time.time() - started, 1)}
    if wild:
        log("!! FLAG: " + payload["flag"])
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", default=str(DEFAULT_REPO))
    ap.add_argument("--history", default=None,
                    help="default: the repo's src/history.json; pass "
                         "data/history_merged.json to train on the "
                         "group's refreshed history")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--registry", default=str(DEFAULT_REGISTRY))
    ap.add_argument("--dump", default=str(DEFAULT_DUMP))
    ap.add_argument("--max-iter", type=int, default=1200)
    args = ap.parse_args(argv)
    s = run_retrain(repo=args.repo, history=args.history, out=args.out,
                    registry=args.registry, dump_path=args.dump,
                    max_iter=args.max_iter)
    t, c = s["test"], s["champion_test"]
    print(f"challenger test: n={t['n']} acc={t['acc']:.4f} "
          f"brier={t['brier']:.4f} log={t['log']:.4f} "
          f"methodAcc={t['methodAcc']:.4f}")
    if c:
        print(f"champion   test: n={c.get('n')} acc={c.get('acc'):.4f} "
              f"brier={c.get('brier'):.4f} log={c.get('log'):.4f} "
              f"methodAcc={c.get('methodAcc'):.4f}")
    print(f"wrote {s['out']} in {s['seconds']}s; registered as "
          f"{s['version']} (shadow). Champion untouched.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
