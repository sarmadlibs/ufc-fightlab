"""Dashboard backend — stdlib http.server only, no dependencies, $0 to run.

Serves dashboard.html at / and a JSON state feed at /api/state, built live
from the ledger (engine.db) and the event stream (stream.jsonl) in this
directory. The dashboard polls /api/state every 2 seconds.

First run: if settings.json does not exist, the dashboard opens its
3-step onboarding (sport / bankroll / mode, one START button) and posts
the choices here. No CLI, no config editing needed to use the engine.

Self-maintenance runs in a background thread inside this process
(maintenance.py): weekly recalibration, a DB backup on each settlement
day (last 8 kept), and stream rotation. No cron job to set up. If a
feed/adapter fails, the state feed reports feed_status STALE and the
dashboard shows a warning with the last known data — nothing crashes.

Endpoints:
  GET  /api/state     dashboard state (picks, scores, gates, health...)
  POST /api/settings  save onboarding/settings choices to settings.json
  POST /api/engine    {"running": true|false} — the Start/Pause button

Run:  python3 server.py [--port 8765]
"""
from __future__ import annotations

import argparse
import json
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from groq import GroqClient, groq_status
from ledger import Ledger
from maintenance import health_info, maintenance_cycle
from scoring import gate_status, score_all
from simulator import monte_carlo

HERE = Path(__file__).parent
DB_PATH = HERE / "engine.db"
STREAM_PATH = HERE / "stream.jsonl"
SETTINGS_PATH = HERE / "settings.json"
RECAL_PATH = HERE / "recalibration.json"
BACKUPS_DIR = HERE / "backups"
MAINT_STATE_PATH = HERE / "maintenance-state.json"

DEFAULT_SETTINGS = {
    "sport": "mma",               # onboarding step 1 (UFC preselected)
    "bankroll": 1000,             # onboarding step 2 ($1,000 preselected)
    "mode": "auto",               # onboarding step 3: auto | watch
    "groq_enabled": True,         # Groq is ON by default (2 jobs only)
    "groq_crosscheck_enabled": False,  # optional qwen check, OFF (cost)
    "ai_monthly_cap_usd": 10,     # hard AI budget guard
    "engine_running": False,
    "onboarding_complete": False,
}


def _load_dotenv():
    """Load a local .env (server-side only) into os.environ for keys
    that are not already set. The key never leaves this process: it is
    not in the repo, not in settings.json, never sent to the frontend."""
    env_file = HERE / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()


def load_settings():
    if SETTINGS_PATH.exists():
        saved = json.loads(SETTINGS_PATH.read_text())
        return {**DEFAULT_SETTINGS, **saved}
    return None  # no settings yet -> dashboard shows onboarding


def save_settings(patch):
    current = load_settings() or dict(DEFAULT_SETTINGS)
    current.update(patch)
    SETTINGS_PATH.write_text(json.dumps(current, indent=2))
    return current


def build_state(db_path=DB_PATH, stream_path=STREAM_PATH):
    settings = load_settings()
    groq_client = GroqClient(monthly_cap_usd=(
        (settings or {}).get("ai_monthly_cap_usd", 10)))
    state = {"picks": [], "scores": {}, "gates": {}, "equity": {},
             "monte_carlo": None, "stream": [],
             "settings": settings,
             "health": health_info(db_path, RECAL_PATH, BACKUPS_DIR,
                                   stream_path)}
    state["health"]["groq"] = groq_status(
        groq_client, bool((settings or {}).get("groq_enabled", True)))
    if Path(stream_path).exists():
        lines = Path(stream_path).read_text().strip().splitlines()
        state["stream"] = [json.loads(ln) for ln in lines[-50:] if ln]
    if not Path(db_path).exists():
        return state
    ledger = Ledger(db_path)
    try:
        state["picks"] = ledger.all_picks()
        scores = score_all(ledger)
        state["scores"] = {f"{lane}:{sport}": w
                           for (lane, sport), w in scores.items()}
        for lane in ("fightlab", "market", "chip"):
            state["equity"][lane] = ledger.equity_curve(lane)
            metrics = scores.get((lane, "mma"), {}).get("all")
            market_metrics = scores.get(("market", "mma"), {}).get("all")
            state["gates"][lane] = gate_status(metrics, market_metrics)
        fl_picks = [p for p in state["picks"] if p["lane"] == "fightlab"]
        if fl_picks:
            state["monte_carlo"] = monte_carlo([
                {"prob": p["prob"], "odds": p["odds_taken"],
                 "stake": p["stake"]} for p in fl_picks])
    finally:
        ledger.close()
    return state


def _maintenance_loop(stop_event):
    """Run one maintenance cycle shortly after startup, then hourly.
    Weekly recalibration / daily backup decisions live in
    maintenance_cycle itself, keyed off its state file."""
    while not stop_event.wait(10):
        try:
            maintenance_cycle(DB_PATH, STREAM_PATH, RECAL_PATH,
                              BACKUPS_DIR, MAINT_STATE_PATH)
        except Exception:  # noqa: BLE001 — maintenance must never kill us
            pass
        stop_event.wait(3600)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(HERE), **kw)

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/api/state":
            self._json(build_state())
            return
        if self.path == "/":
            self.path = "/dashboard.html"
        super().do_GET()

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            self._json({"error": "invalid JSON"}, 400)
            return
        if self.path == "/api/settings":
            allowed = {"sport", "bankroll", "mode", "groq_enabled",
                       "groq_crosscheck_enabled", "ai_monthly_cap_usd",
                       "engine_running", "onboarding_complete"}
            patch = {k: v for k, v in payload.items() if k in allowed}
            if patch.get("mode") == "auto" or patch.get("onboarding_complete"):
                patch.setdefault("engine_running", True)
            self._json({"settings": save_settings(patch)})
            return
        if self.path == "/api/engine":
            running = bool(payload.get("running"))
            self._json({"settings": save_settings(
                {"engine_running": running})})
            return
        self._json({"error": "not found"}, 404)

    def log_message(self, *a):  # keep the console quiet
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--db", default=str(DB_PATH))
    ap.add_argument("--stream", default=str(STREAM_PATH))
    args = ap.parse_args()
    DB_PATH, STREAM_PATH = Path(args.db), Path(args.stream)
    stop = threading.Event()
    threading.Thread(target=_maintenance_loop, args=(stop,),
                     daemon=True).start()
    print(f"Dashboard on http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    try:
        ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    except KeyboardInterrupt:
        stop.set()
