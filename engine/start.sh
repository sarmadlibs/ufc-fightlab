#!/usr/bin/env bash
# FightLab Paper Engine — start the dashboard server in the background.
# Safe to re-run: if the server is already running it just tells you.
# Uses a PID file (server.pid) rather than guessing from process lists.
set -u
cd "$(dirname "$0")"

PORT=8765
if [ -f .env ]; then
  p="$(grep -E '^ENGINE_PORT=' .env | tail -1 | cut -d= -f2 | tr -d '[:space:]')"
  [ -n "$p" ] && PORT="$p"
fi
LOG="$(pwd)/server.log"
PIDFILE="$(pwd)/server.pid"

if [ -f "$PIDFILE" ]; then
  oldpid="$(cat "$PIDFILE" 2>/dev/null || true)"
  if [ -n "$oldpid" ] && kill -0 "$oldpid" 2>/dev/null; then
    echo "Server already running (PID $oldpid)."
    echo "Dashboard: http://127.0.0.1:$PORT"
    echo "Log: $LOG"
    exit 0
  fi
  rm -f "$PIDFILE"  # stale pid file, server is gone
fi

nohup python3 server.py >> "$LOG" 2>&1 &
echo $! > "$PIDFILE"
sleep 1
if kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
  echo "Server started in the background (PID $(cat "$PIDFILE"))."
else
  echo "Server may still be starting; check the log if the page does not load."
fi
echo "Dashboard: http://127.0.0.1:$PORT"
echo "Log: $LOG"
echo "Stop it: kill \$(cat server.pid)"
