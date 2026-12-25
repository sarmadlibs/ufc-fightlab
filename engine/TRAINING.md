# TRAINING — Historical Training Mode

Generated 2026-12-25T00:08:33.587454+00:00 by `python3 training.py`.
Paper/training only. Production's `engine.db` is never touched;
all training rows live in the separate `training.db` ledger.

## Where the historical odds live

`ufc-fightlab/src/weights.json` -> `cases`: `[fightId, storedProb, oddsA, oddsB, dkFlag]` — recorded OPENING
odds (the same table `src/profit.js` `returnTest()` reads; the
repo audit's 728 moneyline bets came from these rows under a
looser any-positive-EV $1-flat screen). Prices here were
recomputed walk-forward with the FightLab model (Model.build
onBefore, strictly-prior fights only) and reproduce the stored
probabilities to within 5.00e-07
(float rounding). No closing prices exist in the repo, so CLV
is reported as unavailable — not zero, and never invented.

## Coverage

- Cases in weights.json: 1231; priced walk-forward: 1231; unpriced: 0
- In the held-out period (>= 2024-01-01, the weights never trained on it): 1231 fights
- Price sources: 79 DraftKings / 1152 BestFightOdds (opening odds)
- Period: 2024-01-13 to 2026-12-12
- Excluded as pre-period (in-sample for the weights): 0

## Probability quality (every priced fight, bet or not)

- Model Brier: **0.2167** vs market Brier: **0.2121**
- Calibration error: model 0.0429 vs market 0.0184
- Note: the repo audit's 0.2099 vs 0.2106 used FightReplay's
  endurance-adjusted, market-blended probability on the 2025+
  subset. The numbers above use the raw forecast — the same
  probability the production bridge feeds the runner — on all
  1,231 priced fights. On that like-for-like basis the raw
  model does NOT beat the market overall; its edge is
  segment-specific (see below).

## Betting replay (production rules: 4% edge, quarter-Kelly, 2% cap)

- Bets locked + settled in training.db: **940** (417 won)
- Skipped: 288 under the 4% edge screen, 3 at Kelly 0
- P&L: $+45.11 on paper (ROI +0.29%, final bankroll $1045.11 from $1,000)
- Bet Brier: 0.2173 · calibration error: 0.103 · max drawdown: 54.2%
- CLV: unavailable (no closing prices in the historical record)

## Per-segment stats (what confidence.py consumes)

| Segment | n | ROI | Brier | Market Brier | Cal error |
|---|---|---|---|---|---|
| favorite | 232 | 18.93% | 0.1955 | 0.2131 | 0.0574 |
| underdog | 708 | -5.64% | 0.2244 | 0.211 | 0.1297 |

## Recalibration (Platt, walk-forward: first half fits, second half is judged)

- Fit on 465 bets before 2025-06-21 (a=1.7948, b=-0.5115); judged on 470 later bets: Brier **0.2201 -> 0.2118** after recalibration

## Learning curve (cumulative, in time order)

| After bet # | Brier | Calibration error |
|---|---|---|
| 50 | 0.223 | 0.0941 |
| 100 | 0.2152 | 0.1274 |
| 150 | 0.2165 | 0.1365 |
| 200 | 0.2157 | 0.1189 |
| 250 | 0.2118 | 0.1073 |
| 300 | 0.2097 | 0.1328 |
| 350 | 0.212 | 0.1217 |
| 400 | 0.2146 | 0.1116 |
| 450 | 0.2134 | 0.1214 |
| 500 | 0.2153 | 0.1186 |
| 550 | 0.2144 | 0.1177 |
| 600 | 0.2148 | 0.1217 |
| 650 | 0.2132 | 0.1195 |
| 700 | 0.2133 | 0.1168 |
| 750 | 0.2163 | 0.1133 |
| 800 | 0.2158 | 0.1117 |
| 850 | 0.2164 | 0.1094 |
| 900 | 0.2178 | 0.1028 |
| 940 | 0.2173 | 0.103 |

Full machine-readable results: `training_report.json`.
Regenerate everything with `python3 training.py`.
