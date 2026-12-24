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

- **Live DraftKings odds ingestion: DONE** — see "Live odds layer"
  below (The Odds API adapter + runner; superseded by that section).
- **Live runner: DONE in basic form** — see "Live odds layer" below.
  The replay still proves the loop tick-by-tick on the fixture.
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

## Live odds layer (added 2026-12-24)

Built against a real recorded Odds API response
(`sample_odds_mma.json`: 36 MMA events, 8 with live DraftKings
prices, captured 2026-12-24). No live API calls were made during the
build and no key exists anywhere in the code.

**What works**

- `OddsApiAdapter` (adapters.py) parses Odds API v4 odds responses
  (bookmakers -> draftkings -> h2h outcomes, American prices),
  normalizes into the engine's event/odds_snapshot shapes, and skips
  events with no DraftKings prices (28 of the 36 sample events).
  Key comes from `ODDS_API_KEY` (env or local `.env`, host-side only);
  `.env.example` documents it. The old `DraftKingsOddsAdapter` stub
  now subclasses it — superseded, kept for import compatibility.
- `runner.py`:
  - `--once --sport mma_mixed_martial_arts`: one pass. Live when a
    key is present; otherwise loads the sample and labels everything
    SAMPLE (book `draftkings-sample`, SAMPLE logs/notes). Writes
    events + snapshots to the ledger.
  - Edge screen: 4%+ edge vs de-vigged line, quarter-Kelly capped at
    2%, fightlab lane only, and ONLY where a model probability is
    supplied via `--probs`. Otherwise: snapshot + "no model price"
    note in `runner_notes.jsonl`. Probabilities are never invented.
  - Loop mode polls every 900s (configurable) behind a **credit
    guard**: usage tracked from response headers (or the recorded
    payload's `usage`) in `odds_credits.json`; polling hard-stops at
    450 of the free 500 credits/month with a plain log line.
  - `--settle scores.json`: Odds API scores shape; winner = higher
    score; open bets settle through `ledger.settle_pick`.
    `scores_fixture.json` (hand-made, from the sample's event ids)
    exercises it.
- Integration result (temp DB, sample): 8 snapshots written, 0 picks
  without probabilities; with a test probabilities file (Garcia 0.75)
  exactly 1 pick locked ($20 cap stake, +19.9% edge), then settled
  as a win for +$14.81 by the scores fixture.

**Tests: 38 total, 38 passed** (`python3 run_tests.py`) — the original
28 plus 10 new: adapter parsing (36 events / 8 priced; known price
Steve Garcia Jr. -135 / Yair Rodriguez +114 on 2027-01-16), unpriced
events skipped, header usage parsing, no-key fetch raises, credit
guard (authoritative counter + delta accumulation + persistence),
runner --once integration (no-probs and probs paths), settlement.

**Still missing (honest list)**

- **FightLab JS model bridge — DONE** — see "Model bridge" below.
  The runner consumes probabilities through `--probs probs.json`;
  `bridge.mjs` prices upcoming events with the real FightLab model
  and writes that file.
- Live mode itself was not exercised end to end in this build (no
  live calls by design); it is covered by an injected-transport test
  and by the recorded real response. First real `--once` on the host
  (with the key in `.env`) is the remaining verification step.
- Scores are settled from a file the operator supplies; automatic
  scores polling on the same credit budget is a small follow-up.
- Dashboard does not yet surface runner notes / credit state; the
  JSONL notes file and `odds_credits.json` are the integration points.

## Model bridge (added 2026-12-24)

`bridge.mjs` (Node, no dependencies) connects Sarosh's FightLab model
to the runner. It loads `src/model.js` the same way the repo's own
`scripts/train.mjs` does, builds fighter profiles from
`src/history.json` (4,630 fighters, 9,050 fights), and prices each
DraftKings-priced event in an odds payload with
`Model.forecast(a, b, 3, '', commence date, weights)` using the
trained `src/weights.json`. The FightLab repo is read-only to it.

- Name matching: exact roster name first, then a normalized match
  (lowercase, punctuation stripped, Jr./Sr./II/III suffixes dropped).
  That is how the feed's "Steve Garcia Jr." finds the roster's
  "Steve Garcia". Normalized keys shared by two roster fighters are
  treated as ambiguous and never used. Every unmatched fighter is
  logged by name; nothing is guessed silently.
- Sanity pair: forecast is run both ways (a vs b and b vs a) and the
  two outputs are normalized to sum to exactly 1. On the sample the
  raw pairs already summed to 1.000, so normalization changed nothing.
- Fighters with no UFC bouts (forecast returns null) get NO entry,
  logged as "no model price: insufficient history". Probabilities are
  never invented.
- Output is exactly the runner's `--probs` format, with
  `model_version: "fightlab-weights-2026-12-12"` (the weights'
  `stats.through` date). Probability keys are the odds-feed names,
  which is what the runner looks up.

**Verification runs (2026-12-24)**

- Bridge on `sample_odds_mma.json`: 36 events seen, 8 priced,
  8 matched, 8 priced with probabilities, 0 unmatched, 0 insufficient
  history. The 2027-01-16 event: **Steve Garcia Jr. 62.5% /
  Yair Rodriguez 37.5%** (market de-vigged: 55.1% / 44.9%).
- Full suite: **39/39 tests pass** (the previous 38 plus a new
  BridgeTests case that runs bridge.mjs on the sample and asserts
  the Garcia/Rodriguez pair exists, is keyed by the feed names, and
  sums to 1).
- End to end in a temp dir with a temp DB
  (`node bridge.mjs` -> `python3 runner.py --once --probs probs.json`):
  8 snapshots written, **6 picks locked**, all at the $20.00 stake cap
  (quarter-Kelly capped at 2% of $1,000): Garcia Jr. +7.3% edge,
  Sean Brady +9.3%, Michael Morales +28.1%, Benoit Saint-Denis
  +17.4%, Jorge Masvidal +22.2%, Nassourdine Imavov +17.3%. Two
  events passed under the 4% threshold (Van/Kape +2.2%,
  Guskov/Whittaker +3.1%). These are the real model disagreeing with
  the recorded sample lines, which is the system working as designed
  — they settle only when real scores arrive.

**Remaining limits**

- Name matching is exact-or-normalized only; a genuinely renamed or
  transliterated fighter will land in the unmatched log for a human
  to resolve, by design.
- All forecasts use the 3-round default; the odds feed does not say
  which bouts are 5-round main events, so method probabilities for
  those would be slightly off (win probabilities are unaffected in
  shape but use 3-round method features).
- Division is passed as '' (unknown from the odds feed), so the
  method model's division features are neutral. Win probability uses
  no division input.
- Fighter profiles are built from the full history file, which ends
  2026-12-12 (the weights' through date). Fights after that date were
  invisible to the bridge until the group-owned refresh landed —
  see "Robustness package" below (Sarosh has handed the project off
  and refreshes nothing).

## Robustness package (2026-12-24)

Sarosh has fully handed the project off: he will not maintain or
refresh anything. The group owns the data, the model lifecycle, and
the hosting now. This package makes that real. Full suite after the
package: **43/43 tests pass** (the previous 39 plus refresh
dedupe/merge, digest smoke, and retrain smoke tests).

### 1. Data refresh — `refresh_data.py` (we own the data now)

- `data/history_overlay.json` (group-owned, starts empty) mirrors the
  repo history schema. `refresh_data.py import <scores.json>` appends
  genuinely new completed bouts from an Odds API scores-shaped
  payload, deduping by unordered fighter pair + date against BOTH the
  base history and the overlay. New fighters are added with the
  minimal bio the model tolerates (null dob/ht/reach/stance, which
  the model zeroes out in its features).
- `data/history_merged.json` is rebuilt on every import: fighters and
  events appended with indices remapped, fights stable-sorted by
  event date (the order Model.build consumes). `bridge.mjs` now
  takes `--history <file>`, and when no flag is given it uses
  `data/history_merged.json` if present, else the repo history as
  before. The repo's `src/history.json` is NEVER written (a test
  byte-compares it before/after a merge).
- Demo run (temp overlay, scores fixture): first import **+1 bout**
  (Garcia over Rodriguez, 2027-01-16), 1 not-final skipped; second
  import of the same file **+0** (1 duplicate skipped). Merged:
  4,630 fighters, 803 events, **9,051 fights** (base 9,050 + 1).
  The shipped overlay is still empty, so the shipped merged file is
  base-identical at 9,050 fights until the first real import.
- HONEST LIMIT: scores data carries the winner only — no method,
  round, or strike stats. Overlay bouts are stored with empty stat
  lines, so they update Elo and win/loss recency inside Model.build
  but do NOT grow a fighter's statistical depth (Model's s.n). A
  brand-new fighter with only overlay bouts still cannot be priced
  (forecast requires stat-bearing bouts). Stated in the overlay file
  itself, in refresh_data.py's header, and here.

### 2. Retraining — `retrain.py` + `dump_features.mjs` (challenger only)

- `dump_features.mjs` loads the repo Model and a history file exactly
  like scripts/train.mjs and emits its train/test rows (split at
  2024-01-01): on the full history, **5,292 train / 1,275 test** —
  identical counts to train.mjs's own run, which is the replication
  check.
- `retrain.py` fits the same models in pure Python stdlib (full-batch
  gradient descent, no intercept, sklearn's objective shape with
  C=.04 win / C=.08 method; no numpy/sklearn anywhere). Full-history
  run: **37.8 seconds** total.
- Challenger vs champion, same held-out test split (n=1,275):

  | metric    | challenger (pure Python) | champion (sklearn, Sarosh) |
  |-----------|--------------------------|----------------------------|
  | accuracy  | 0.6549                   | 0.6549                     |
  | Brier     | 0.2190                   | 0.2190                     |
  | log loss  | 0.6287                   | 0.6286                     |
  | methodAcc | 0.5691                   | 0.5714                     |

  The pure-Python fit reproduces the champion's win model to four
  decimals on Brier/accuracy; method accuracy is 0.2 points lower
  (solver tolerance, noted not hidden). Not flagged (the wild-result
  tripwire is > 1.5x champion Brier).
- Output is `data/weights_challenger.json`; the version
  `challenger-pure-python-2026-12-24` is registered as a shadow
  challenger in `data/model_registry.json` (champion seeded once from
  the repo weights' own recorded stats). `src/weights.json` is never
  written — a test byte-compares it around a retrain. Promotion still
  goes through relearn.py's next-period Brier + CLV rule.

### 3. Daily digest — `digest.py`

- Prints and writes `digests/YYYY-MM-DD.md`: picks locked today,
  settled today with P&L, per-lane bankroll and gate status in words,
  Odds credits remaining, Groq spend vs cap. Sends nothing anywhere.
- Sample (fixture ledger state, 2026-12-21): headline "Settled today:
  11 (7 won, 4 lost), P&L +$16.92"; fightlab lane line reads
  "bankroll $1,005.41 (3 settled bets, P&L +$5.41 ROI +12.5%, Brier
  0.169, CLV -4.1%). Gate: RED: not ready yet, still needs: 300+
  bets; positive CLV; calibration < 5pts."

### 4. Host setup — `setup.sh` / `start.sh`

- `setup.sh`: idempotent. Checks python3 + node, creates `.env` from
  `.env.example` only if missing (never overwrites), makes
  data/digests/backups dirs, runs the full test suite, prints the
  exact daily commands. Ran clean on this machine (43/43).
- `start.sh`: starts server.py in the background via a PID file
  (server.pid), prints the dashboard URL and log path; re-running it
  reports the running server instead of starting a second one.
  Verified live: dashboard answered HTTP 200, second run detected
  the running server, kill via the PID file stopped it cleanly.
  (An earlier process-name-matching version was replaced: pgrep
  false-matched unrelated shells mentioning the server command.)

### 5. CI — `ci/engine-tests.yml`

- Kept in `engine/ci/` as the source of truth. It only takes effect
  copied to the repo root: `.github/workflows/engine-tests.yml` in
  sarmadlibs/ufc-fightlab (the copy step is in the file's header
  comment). On push/PR: Python 3.12 + Node 20, repo `npm run build`,
  `npm run validate`, every `scripts/test-*.mjs` except
  test-client.mjs (excluded per the repo README), then
  `python3 engine/run_tests.py`. YAML validated by parsing.

### Remaining limits

- Overlay data is winner-only (above): Elo/recency stay current,
  statistical depth does not, until a stat-bearing source is added.
- The merged history and the feature dump (`data/features_dump.json`,
  ~4.5 MB) are generated artifacts; both are regenerated by
  refresh_data.py / retrain.py and can be deleted safely.
- Retraining trains on the repo history by default; pass
  `--history data/history_merged.json` to include group-refreshed
  bouts. Overlay bouts add training rows only when both fighters
  already have stat-bearing history (the model's own onBefore rule).
- The digest's gate wording inherits scoring.gate_status verbatim,
  including the market lane failing its own "Brier beats market"
  criterion (it is compared to itself); cosmetic, pre-existing.
- CI is written and validated but not yet active: nobody has copied
  it into the fork's .github/workflows/ yet (no pushes in this run).
