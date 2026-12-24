# RESULTS — Paper Trading Engine v1

Built in this directory (`engine/`), separate from the FightLab repo,
which was not modified. Python standard library only, no pip installs,
no API keys anywhere in the code, nothing pushed to GitHub.

## Simplification directive (applied)

Mid-build, Sarmad directed: **functional, not convoluted** — if anything
conflicted with "simple and functional," simplicity won. Applied:

- The core loop is all there is: scan odds -> model probability ->
  edge -> lock paper pick -> settle -> score/confidence -> dashboard.
  No parlays, no props, no extra modes in v1 (moneyline-style two-way
  picks only, even though the FightLab DK code supports more).
- 3 lanes (fightlab / market / chip) and the gate — kept, nothing added.
- Onboarding is exactly 3 steps. Simple mode is the default view; Pro
  is a column toggle, not a separate system.
- Groq cut to **2 jobs** (see below). The qwen cross-check was demoted
  to an optional setting, OFF by default.
- A hard AI budget guard was added ($10/month, below).

## Tests

`python3 run_tests.py` — **28 tests, 28 passed, 0 failed.**

Coverage: money math (American/decimal conversion, de-vig, Kelly cap),
ledger immutability (UPDATE and DELETE on picks both raise), scoring
math on a hand-checkable 2-bet dataset (Brier 0.26, CLV +20%, cal error
0.10, max DD 10/1010 — all matched), confidence hard caps (sample < 30
and cal error > 10pts both cap at 49), **no-leakage proof** (adding
future-dated samples does not change a Platt fit made before them;
promotion is refused when the evaluation period overlaps training),
promotion only on next-period Brier+CLV superiority, Monte Carlo sanity
(a 100%-probability pick never ruins; min 10,000 sims enforced),
maintenance (backup rotation keeps last 8, stream rotation,
recalibration writes params), and Groq (routing uses only the 2 default
models, cross-check fires only when enabled, failures are graceful and
counted, monthly cap pauses AI before any call is made, no key = DOWN
not crash, disagreement penalty −25 at |diff| 0.25 and marked).

## Fixture card replay (end to end)

`python3 simulator.py` stepped through the bundled FIXTURE card
(invented fighters, odds, and results — labeled FIXTURE in the file, the
stream, and the dashboard data): 18 odds snapshots, 11 picks locked,
11 settled, 53 events in `stream.jsonl`.

| Lane     | Picks | P&L (paper) | ROI    | CLV    | Brier  | Cal err |
|----------|-------|-------------|--------|--------|--------|---------|
| fightlab | 3     | +$5.41      | +12.5% | −4.1%  | 0.1686 | 0.390   |
| market   | 6     | +$5.51      | +9.2%  | −4.1%  | 0.2161 | 0.151   |
| chip     | 2     | +$6.00      | +15.0% | −3.9%  | 0.2557 | 0.025   |

All three gates: **RED** — correct and expected. The failing criteria
are printed per lane (300+ bets, positive CLV, calibration). One card
proves the plumbing, not an edge; negative CLV on a 6-fight fixture is
noise, and the gate exists precisely so nobody mistakes it for signal.

One deliberate demonstration in the fixture: fight 4's segment history
is thin (n=12), so its fightlab pick's confidence is hard-capped at 49
even though the model liked it. The cap works in the live path, not
just in tests.

## Monte Carlo (fixture card, fightlab picks)

10,000 sims on the 3 locked fightlab picks, $1,000 start:

- Median ending bankroll: **$1,005.41** (mean $1,002.30)
- 5th–95th percentile band: **$973.65 – $1,026.07**
- P(profit): **59.5%** · P(ruin): **0.00%**

## Server check

`python3 server.py --port 8791`, verified with curl, then stopped:

- `GET /` — 200, dashboard served (30.5 KB, single file, no external assets)
- `GET /api/state` — picks (11), scores, gates (all RED), equity curves,
  Monte Carlo summary, stream, settings (`null` on first run -> the
  dashboard shows onboarding), and health including Groq status
- `POST /api/settings` and `POST /api/engine` — persist choices to
  `settings.json` (created by the server), Start/Pause flips state
- **Self-maintenance ran on its own** during the check: the background
  thread produced `backups/engine-20261224-231134.db` and a
  `recalibration.json` with no human action
- `settings.json` was removed after the check so the group's first
  open of the dashboard is the real onboarding flow

Groq health on this machine reports **DOWN — no API key found in .env**,
which is the correct graceful state here (no key was added, by design).
The engine, replay, and dashboard are fully functional in that state.

## UI direction (applied to dashboard.html)

Design quality target: ascendedtrainer.com's clean editorial hierarchy,
generous spacing, phone-first — with the opposite tone. Dark trading
terminal, DraftKings-dark serious:

- Near-black `#0B0D10` background, `#101318` panels, 1px `#232830`
  borders, sharp corners everywhere (no rounded/bubbly cards)
- Off-white primary text, muted gray secondary; one hard accent system:
  electric green (positive / READY), red (negative / RED), amber
  (WATCH / confidence). P&L is always green/red semantic
- Condensed uppercase tracked-out section labels (PICKS, EQUITY, CLV,
  BRIER, GATE, EXPOSURE); big tabular numbers for bankroll/ROI/confidence
- Layout: top bar carries per-lane gate status; main column is the live
  pick feed; right rail is per-lane equity + Monte Carlo band;
  confidence is a hard bar meter, not a badge
- No emojis, no mascots, no decorative gradients, no friendly copy

## Onboarding & ease of use (applied)

- **First run is a 3-step setup in the dashboard**: (1) sport — UFC
  preselected, (2) paper bankroll — $1,000 preselected, (3) mode —
  "Auto paper trade" preselected vs "Watch only". One START button, no
  CLI, no config editing. Choices persist to `settings.json`.
- **Plain English first**: readiness reads "Not ready: needs 214 more
  settled bets and positive CLV" with the raw criteria listed under it;
  confidence has a one-line plain explanation; Simple mode (default)
  hides the CLV/Brier/log-loss columns, Pro toggle reveals them.
- **Engine status is unmissable**: RUNNING / PAUSED banner, one
  Start/Pause button, and a "what happens next" line in plain words.
- Phone-first layout, 48px minimum tap targets, horizontal table scroll.
- Real money is shown as **LOCKED** in Settings and stays that way
  until a lane passes the gate. There is no unlock control in v1.

## Groq routing (final, simplified)

ON by default in Settings. Two jobs only:

| Job                                          | Model                |
|----------------------------------------------|----------------------|
| News/injury/weigh-in -> structured features  | `openai/gpt-oss-20b` |
| Explanations for edge-filtered picks         | `openai/gpt-oss-120b`|

Optional and OFF by default: `qwen/qwen3.6-27b` cross-check (expensive
output, $0.60/$3.00 per 1M; when enabled, strong disagreement applies
the confidence penalty and marks the pick). `allam-2-7b` never used.

- Key: `GROQ_API_KEY` in a local `.env`, server-side only (see
  `.env.example`). Never committed, never in the frontend.
- Failures are graceful: pick's data-completeness drops, confidence
  drops with it, health panel shows "Groq: DOWN" in plain words, and
  the statistical core never waits on an LLM.
- **Budget guard: $10/month estimated cap.** The health panel shows
  calls today, estimated cost today, and estimated month spend vs the
  cap. At the cap: "AI paused: monthly cap" and paper trading continues.
- **Cost line: $0/month required.** With Groq on, estimated spend is
  under a cent per card (~6 research + ~3 explanation calls). With
  Groq off or down, the engine runs at exactly $0. The dashboard footer
  says so, live, from the actual counters.

## Sustainable to run (applied)

- $0 required cost; stdlib only; no required paid API (odds adapter
  defaults to the fixture/stub path)
- Self-maintaining inside the server process — no cron for the group
  to set up: weekly recalibration, backup per settlement day (last 8
  kept), 5 MB stream rotation
- Feed failure degrades to a STALE warning banner with last known data,
  never a crash; health panel shows last odds update, last settlement,
  last recalibration, backup status, Groq status as plain lines
- `RUNBOOK.md` (one page, plain English) covers start/stop/backup,
  adding a sport, adding a model, and the STALE case, written for a
  non-engineer in the group
- Everything lives in this directory with `.env.example`; any of the
  four friends can clone and run it — no dependency on one person's
  machine or accounts

## Stubbed / TODO (honest list)

- **Live DraftKings odds ingestion: STUBBED.** `adapters.py` defines
  the interface and a working Fixture adapter; `DraftKingsOddsAdapter`
  raises NotImplementedError on purpose. DK has no public API; live
  lines are planned via a licensed aggregator (needs a key, server-side)
  and DK execution stays manual via deep link per BUILDOUT.md. No live
  data is faked anywhere — the only odds in the system today are the
  labeled fixture's.
- **Live runner**: the replay proves the loop tick-by-tick on the
  fixture. A daemon that polls an aggregator on the BUILDOUT schedule
  and locks real-time picks is the next build step; the ledger,
  scoring, confidence, and gate it would write to are done and tested.
- **Groq live calls**: the adapter is implemented and unit-tested with
  a fake transport; it has not been called against the real Groq API
  from this engine (no key on this machine — deliberately). First live
  run needs `GROQ_API_KEY` in `.env` on the host.
- **Alerts / daily digest** (BUILDOUT §7): not in v1. The JSONL stream
  and `/api/state` are the integration points for them.
- **NBA model** (BUILDOUT phase 5): not started; MMA only, deliberately,
  until the MMA pipeline has real settled volume.
- Settings bankroll choice is persisted and shown, but v1 ledger lanes
  are fixed at $1,000 each for comparability; applying a custom
  bankroll to new lanes lands with the live runner.
