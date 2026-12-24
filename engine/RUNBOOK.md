# RUNBOOK — FightLab Paper Engine

Plain English. For anyone in the group. No engineering background needed.

## Set up a new computer (once)

1. Open a terminal in this folder (`engine/`).
2. Run: `./setup.sh`
   It checks Python and Node are installed, creates your `.env` file
   if you do not have one (it never overwrites an existing one), runs
   the full test suite, and prints the commands you will use daily.
   Safe to re-run any time.
3. Then start the dashboard with `./start.sh` (next section).

## Start it

1. Open a terminal in this folder (`engine/`).
2. Run: `./start.sh` — it starts the server in the background and
   prints the dashboard address and the log file location. Running it
   again while the server is up just tells you it is already running.
   (Foreground instead, if you prefer watching it: `python3 server.py`.)
3. Open **http://127.0.0.1:8765** on the same machine, or on your phone
   using the computer's local network address.
4. First time only: the dashboard walks you through 3 choices (sport,
   paper bankroll, mode) and one START button. Takes under a minute.
5. The top of the dashboard should say **RUNNING**. If it says PAUSED,
   press the Start button next to it.

Leave that terminal window open while you want the engine running.

## Pull live odds

In a second terminal in this folder:

1. One pass: `python3 runner.py --once`
2. Or keep it polling: `python3 runner.py` (every 15 minutes; stop
   with Ctrl+C).
3. Settle finished fights: save the scores payload as `scores.json`,
   then `python3 runner.py --settle scores.json`.

The key lives in the `.env` file in this folder (`ODDS_API_KEY=...`).
Never put it anywhere else, and never commit that file. The free plan
allows 500 credits a month; the runner watches the count itself and
**stops polling at 450**, printing a plain line saying so. If there is
no key, the runner uses a saved sample instead and labels everything
SAMPLE — that is practice data, not live lines.

For picks, price the card with the model first:
`node bridge.mjs --odds sample_odds_mma.json --out probs.json`, then
run the runner with `--probs probs.json`. Without that file the
runner still records odds and writes "no model price" notes, but
locks no picks on its own. Picks come from the model, never a guess.

## Stop it

Press **Pause** on the dashboard to stop new picks locking (results so
far are kept). If you started with `./start.sh`, stop the server with
`kill $(cat server.pid)`. If it is running in a terminal, close the
terminal / press Ctrl+C. Nothing is lost either way — all picks live
in `engine.db`.

## Refresh the fight history

The fight history bundled in the FightLab repo is frozen (it ends
2026-12-12) and nobody upstream updates it anymore — the group owns
the data now. The engine keeps its own update file and never touches
the repo's history:

1. After a card, save the scores payload as `scores.json` (same file
   you use for settling).
2. Run: `python3 refresh_data.py import scores.json`
   It adds only genuinely new finished bouts to
   `data/history_overlay.json` (duplicates are skipped by fighter
   pair + date) and rebuilds `data/history_merged.json`. The bridge
   uses the merged file automatically when it exists.
3. Know the limit: scores data says who won, nothing else. Imported
   bouts update a fighter's Elo and win/loss form, but carry no
   strike or grappling stats, so a brand-new fighter cannot be priced
   by the model until stat-bearing bouts exist for them. The digest
   and RESULTS.md say this too — it is a data limit, not a bug.

## Retrain a challenger

About once a month, or after a big history refresh:

1. Run: `python3 retrain.py`
   It refits the model on all history up to 2024 plus everything the
   group has added (pass `--history data/history_merged.json` to
   train on the refreshed history), scores the new version on the
   same held-out fights the champion was scored on, and shows you
   both sets of numbers side by side.
2. The new version is saved as a **challenger** and runs in shadow.
   It never replaces the current model by itself. Promotion still
   needs it to beat the champion on accuracy and CLV over the
   following period — see "Add a model later" below.

## Daily digest

Run `python3 digest.py` any time. It prints a one-page summary
(today's picks and settled results, each lane's bankroll and gate
status in plain words, credits left, AI spend vs cap) and saves it
to `digests/YYYY-MM-DD.md`. It sends nothing anywhere; sharing it is
a human's job.

## Back it up

It backs itself up: on every day that has a settlement, the engine
saves a copy of the database into the `backups/` folder and keeps the
last 8. The dashboard Health panel tells you the latest backup name.

To take your own copy (before moving computers, for example): copy
`engine.db` and `settings.json` somewhere safe. That is the whole state.

## Add a sport later

Right now only UFC/MMA is wired up. Adding one (say NBA) is a coding
job, not a settings change: it needs an odds feed and a model for that
sport in the engine, then it appears in the Step 1 sport list. Ask
whoever is on engine duty; budget a weekend, not an evening.

## Add a model later

New models never replace the current one directly. They are registered
as a *challenger*, run in shadow on the same fights, and only get
promoted if they beat the current model on accuracy and CLV in the
following period. If someone says "just swap in my new model," the
answer is: register it as a challenger and let the scores decide.

## If it shows STALE

STALE means the odds feed has not updated recently. The dashboard keeps
showing the last known data — nothing is broken and nothing is lost.

1. Check the computer running the engine is on and online.
2. Look at the Health panel: "Last odds update" tells you when data
   last arrived.
3. Restart the engine (stop it, start it again, above).
4. Still STALE after a restart? Check the runner terminal: either the
   feed itself is down, the credit guard stopped polling (450 credits
   used this month — it resets next month), or there is no
   `ODDS_API_KEY` in `.env` and the runner is on SAMPLE data. Paper
   results so far are unaffected.

## If it shows "Groq: DOWN" or "AI paused: monthly cap"

Both are fine. The AI layer is an add-on, not the engine:

- **Groq: DOWN** — the AI service did not answer, or there is no key in
  the `.env` file. Picks keep locking and settling without it.
- **AI paused: monthly cap** — estimated AI spend hit the $10/month cap
  in Settings. It resets next month, or raise the cap in Settings if
  the group agrees. Paper trading never stops either way.

## Money

Running cost is **$0/month required**. Groq is on by default and costs
an estimated cent or less per card, capped at $10/month. This engine is
paper only: it cannot place a real bet, and real money stays locked on
the dashboard until a lane passes the readiness gate (300+ settled
bets, positive CLV and returns, accuracy beating the market). Nobody
can override the gate in this version — that is deliberate.
