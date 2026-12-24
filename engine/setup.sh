#!/usr/bin/env bash
# FightLab Paper Engine — one-time host setup.
# Safe to re-run: it never overwrites an existing .env, never deletes
# anything, and only checks + verifies.
set -u
cd "$(dirname "$0")"

echo "== FightLab Paper Engine setup =="

fail=0
if command -v python3 >/dev/null 2>&1; then
  echo "python3: $(python3 --version 2>&1)"
else
  echo "MISSING: python3 (need 3.10 or newer). Install Python, then re-run."
  fail=1
fi
if command -v node >/dev/null 2>&1; then
  echo "node: $(node --version 2>&1)"
else
  echo "MISSING: node (need 18 or newer, for the model bridge). Install Node, then re-run."
  fail=1
fi
if [ "$fail" -ne 0 ]; then
  exit 1
fi

if [ -f .env ]; then
  echo ".env: already exists, left untouched"
else
  cp .env.example .env
  echo ".env: created from .env.example (keys are empty; the engine runs at \$0 without them)"
fi

mkdir -p data digests backups

echo
echo "== Running the test suite =="
if python3 run_tests.py; then
  echo "== Setup OK =="
else
  echo "== Setup finished, but tests FAILED (see above). Do not trust this host yet. =="
  exit 1
fi

cat <<'EOF'

Next commands (run from this folder):
  Start the dashboard:   ./start.sh
                         (or in the foreground: python3 server.py)
  Price a card:          node bridge.mjs --odds sample_odds_mma.json --out probs.json
  Run one odds pass:     python3 runner.py --once --probs probs.json
  Refresh fight history: python3 refresh_data.py import scores.json
  Daily digest:          python3 digest.py
  Retrain a challenger:  python3 retrain.py

Dashboard: http://127.0.0.1:8765 (port from ENGINE_PORT in .env)
Full plain-English guide: RUNBOOK.md
EOF
