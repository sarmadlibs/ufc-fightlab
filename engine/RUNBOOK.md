# RUNBOOK — FightLab Paper Engine

Plain English. For anyone in the group. No engineering background needed.

## Start it

1. Open a terminal in this folder (`engine/`).
2. Run: `python3 server.py`
3. Open **http://127.0.0.1:8765** on the same machine, or on your phone
   using the computer's local network address.
4. First time only: the dashboard walks you through 3 choices (sport,
   paper bankroll, mode) and one START button. Takes under a minute.
5. The top of the dashboard should say **RUNNING**. If it says PAUSED,
   press the Start button next to it.

Leave that terminal window open while you want the engine running.

## Stop it

Press **Pause** on the dashboard to stop new picks locking (results so
far are kept), or close the terminal / press Ctrl+C to stop everything.
Nothing is lost either way — all picks live in `engine.db`.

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
4. Still STALE after a restart? The feed itself is down or the stub
   adapter is in use (live lines are not wired in v1 — the demo data
   is the fixture card). Paper results so far are unaffected.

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
