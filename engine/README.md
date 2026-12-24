# FightLab Paper Trading Engine v1

A self-contained paper-trading engine for the FightLab sports project.
**Python standard library only. No pip installs. $0 required to run.**

Core loop, nothing else:

```
scan odds -> model probability -> edge vs de-vigged market
-> lock paper pick (immutable) -> settle -> score + confidence -> dashboard
```

Paper only. There is no real-money path in v1, and the dashboard keeps
real money locked until a lane passes the gate.

## The three lanes

| Lane       | What it is                                             |
|------------|--------------------------------------------------------|
| `fightlab` | Champion — Sarosh's 24-feature Elo/stats model         |
| `market`   | Baseline — the de-vigged market favourite, flat stake  |
| `chip`     | Shadow challenger — LLM/research lane                  |

Every lane starts at $1,000 paper, is scored identically, and faces the
same gate. Nobody gets promoted on reputation.

## Run it

```bash
python3 run_tests.py        # 28 tests, all should pass
python3 simulator.py        # replay the bundled FIXTURE card -> engine.db + stream.jsonl
python3 server.py           # dashboard at http://127.0.0.1:8765
```

**First run is onboarding in the dashboard itself** (no CLI, no config
files): 3 steps, under a minute — (1) sport, UFC preselected,
(2) paper bankroll, $1,000 preselected, (3) mode, "Auto paper trade"
preselected vs "Watch only" — then one START button. Choices persist to
`settings.json`, which the server creates.

The dashboard is phone-first and dark (trading-terminal style). It opens
in **Simple mode**: plain English first ("Not ready: needs 214 more
settled bets and positive CLV"), raw metrics underneath. The **Pro**
toggle just reveals the CLV / Brier / log-loss columns — it is a toggle,
not a separate system. A big RUNNING / PAUSED banner with one Start/Pause
button shows engine state and a "what happens next" line. Confidence is
shown as a hard meter; hover text explains it in one line: *"How much
the record supports this pick, based on past accuracy in similar spots."*

## The gate (per lane x sport, last 300 bets)

READY requires ALL of: 300+ settled bets, positive CLV, positive ROI,
Brier better than the market lane, calibration error < 5 points, max
drawdown < 25%. WATCH = 100+ bets and at least half the criteria met.
Otherwise RED. No manual override in v1.

## Confidence score (0–100)

Not a win probability — it measures how much the record supports a pick:

| Component         | Pts | Basis                                             |
|-------------------|-----|---------------------------------------------------|
| edge strength     | 30  | edge vs de-vigged market, full marks at +10pts    |
| prob strength     | 20  | calibrated probability above a coin flip          |
| segment history   | 20  | lane's past calibration in this segment           |
| CLV trend         | 15  | lane's recent closing-line value                  |
| segment sample    | 10  | settled bets in the segment, full marks at 200    |
| data quality      | 5   | completeness x odds freshness                     |

Hard caps: segment sample < 30, or segment calibration error > 10
points, caps confidence at **49** regardless of the sum. If the optional
qwen cross-check is enabled and strongly disagrees with the primary
probability (|diff| >= 0.15 / 0.25), confidence drops by 15 / 25 points
and the pick is marked (`confidence.disagreement_penalty`).

## Self-reinforcement, safely (relearn.py)

Walk-forward only. Nothing dated on/after time T may influence a
probability used at time T — there is a test that proves it.

- **Recalibration**: Platt scaling fitted only on picks settled strictly
  before the prediction date. Runs automatically weekly inside the
  server (see below).
- **Champion/challenger**: a retrain registers a challenger in
  `registry.json`. It is promoted ONLY if it beats the champion on Brier
  AND CLV in the NEXT period after its training window — never on its
  own training data.

## Groq (AI layer — on by default, two jobs only)

Verified against the group's Groq account; the account can call only
these chat models, and the routing uses two of them:

| Job                                            | Model                | When                    |
|------------------------------------------------|----------------------|-------------------------|
| News/injury/weigh-in -> structured features   | `openai/gpt-oss-20b` | every scanned matchup   |
| Pick explanations, Chip lane, daily recap      | `openai/gpt-oss-120b`| only edge-filtered picks|

Optional, OFF by default: `qwen/qwen3.6-27b` cross-check (expensive
output at $0.60/$3.00 per 1M — Settings toggle). `allam-2-7b` is never
used (Arabic dialect model, irrelevant).

Rules that keep this safe and cheap:

- Key is server-side only: `GROQ_API_KEY` in a local `.env` (see
  `.env.example`). Never committed, never sent to the frontend.
- **Core statistical picks never depend on an LLM call.** If Groq fails
  or times out, the engine continues, that pick's data-completeness
  drops (lowering its confidence), and the health panel shows
  "Groq: DOWN" in plain words.
- **Hard budget guard: $10/month** estimated cap (Settings). Calls and
  estimated cost are counted per day in the health panel. At the cap,
  Groq pauses, the dashboard shows "AI paused: monthly cap", and paper
  trading continues.
- Estimated cost: **under a cent per card** (a card ≈ 6 research calls
  + ~3 explanation calls). With Groq off or unavailable the engine runs
  at exactly **$0**.

## Sustainable by design

- $0 required running cost: stdlib only, no required paid API. The odds
  adapter defaults to the free/stub path (`adapters.py`); live
  DraftKings ingestion is a documented stub, not faked data — DK has no
  public API, and its lines will come via a licensed aggregator later.
- Self-maintaining, inside the server process (no cron to set up):
  weekly recalibration, a SQLite backup on each settlement day (last 8
  kept in `backups/`), stream log rotation at 5 MB.
- Degrades, never crashes: a dead feed shows **STALE** on the dashboard
  with the last known data. The health panel shows last odds update,
  last settlement, last recalibration, backup status, and Groq status
  as plain lines.
- Everything lives in this directory. Any of the four friends can clone
  it and run it; nothing depends on one person's machine or accounts.

## Files

```
money.py        odds conversion, de-vig, quarter-Kelly (cap 2%)
ledger.py       SQLite write-once ledger (picks immutable via triggers)
scoring.py      ROI / CLV / Brier / log loss / calibration / drawdown / gate
confidence.py   the 0-100 confidence formula + cross-check penalty
relearn.py      walk-forward Platt recalibration + promotion registry
simulator.py    Monte Carlo (>=10k sims) + fixture card replay -> JSONL stream
groq.py         Groq adapter: 2-job routing, usage/cost counter, budget cap
adapters.py     odds adapter interface; Fixture adapter real, DK stubbed
maintenance.py  backups, rotation, weekly recalibration, health info
server.py       dashboard backend + settings/onboarding API + maint. thread
dashboard.html  the terminal UI (no external assets)
fixture_card.json  FIXTURE data — invented fighters/odds/results, labeled
run_tests.py    unittest suite (28 tests)
RUNBOOK.md      plain-English operating guide for the group
RESULTS.md      what was built, tested, and measured
.env.example    optional keys template (no real secrets)
```
