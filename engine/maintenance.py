"""Self-maintenance: backups, log rotation, weekly recalibration, health.

Everything here runs INSIDE the server process (see server.py's
maintenance thread) — no cron job, no setup step, nothing for the group
to remember. Every function is defensive: a maintenance failure is
recorded in the health info and shown on the dashboard as a status line,
it never takes the engine down.

Costs: $0. Stdlib only, local files only.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from relearn import fit_platt

KEEP_BACKUPS = 8
MAX_STREAM_BYTES = 5 * 1024 * 1024


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_backup(db_path, backups_dir, stamp=None):
    """Snapshot the SQLite DB into backups_dir, rotate to the last 8.

    Uses SQLite's own backup API (safe on a live database), not a raw
    file copy. Returns the backup path or None if there is no DB yet.
    """
    db_path, backups_dir = Path(db_path), Path(backups_dir)
    if not db_path.exists():
        return None
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    dest = backups_dir / f"engine-{stamp}.db"
    src = sqlite3.connect(str(db_path))
    try:
        dst = sqlite3.connect(str(dest))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    backups = sorted(backups_dir.glob("engine-*.db"))
    for old in backups[:-KEEP_BACKUPS]:
        old.unlink()
    return dest


def rotate_file(path, max_bytes=MAX_STREAM_BYTES, keep=3):
    """Rotate a growing file (the event stream) by size. Returns True if
    a rotation happened."""
    path = Path(path)
    if not path.exists() or path.stat().st_size <= max_bytes:
        return False
    for i in range(keep - 1, 0, -1):
        prev = path.with_suffix(path.suffix + f".{i}")
        nxt = path.with_suffix(path.suffix + f".{i + 1}")
        if prev.exists():
            prev.replace(nxt)
    path.replace(path.with_suffix(path.suffix + ".1"))
    return True


def run_recalibration(db_path, out_path):
    """Refit Platt scaling on ALL settled bets strictly before now and
    write the parameters + timestamp to out_path (JSON).

    Walk-forward by construction: the fit's cutoff is the moment it runs,
    and the parameters are only ever applied to picks locked after it.
    Returns the params dict, or None if the DB does not exist yet.
    """
    if not Path(db_path).exists():
        return None
    from ledger import Ledger  # local import: avoids a cycle at module load
    ledger = Ledger(db_path)
    try:
        samples = [{"prob": b["prob"],
                    "outcome": 1 if b["result"] == "win" else 0,
                    "settled_at": b["settled_at"]}
                   for b in ledger.settled_bets()
                   if b["result"] in ("win", "loss")]
    finally:
        ledger.close()
    params = fit_platt(samples, _now_iso())
    params = dict(params, ran_at=_now_iso())
    Path(out_path).write_text(json.dumps(params, indent=2))
    return params


def health_info(db_path, recal_path, backups_dir, stream_path=None):
    """Plain-status health facts for the dashboard. Never raises: any
    problem degrades to a status string instead of an exception."""
    info = {"last_odds_update": None, "last_settlement": None,
            "last_recalibration": None, "backup_status": "No backup yet",
            "feed_status": "NO DATA", "errors": []}
    try:
        if Path(recal_path).exists():
            info["last_recalibration"] = json.loads(
                Path(recal_path).read_text()).get("ran_at")
    except Exception as e:  # noqa: BLE001 — health must not crash
        info["errors"].append(f"recalibration file: {e}")
    try:
        backups = sorted(Path(backups_dir).glob("engine-*.db"))
        if backups:
            info["backup_status"] = f"OK — latest {backups[-1].name}"
    except Exception as e:  # noqa: BLE001
        info["errors"].append(f"backups: {e}")
    try:
        if Path(db_path).exists():
            conn = sqlite3.connect(str(db_path))
            try:
                row = conn.execute(
                    "SELECT MAX(taken_at) FROM odds_snapshots").fetchone()
                info["last_odds_update"] = row[0] if row else None
                row = conn.execute(
                    "SELECT MAX(settled_at) FROM settlements").fetchone()
                info["last_settlement"] = row[0] if row else None
            finally:
                conn.close()
    except Exception as e:  # noqa: BLE001
        info["errors"].append(f"database: {e}")
    if info["last_odds_update"]:
        # Degrade, don't crash: an old feed is a STALE warning on the
        # dashboard, with the last known data still shown.
        try:
            last = datetime.strptime(
                info["last_odds_update"], "%Y-%m-%dT%H:%M:%SZ")
            age_days = (datetime.now(timezone.utc).replace(tzinfo=None)
                        - last).days
            info["feed_status"] = "STALE" if age_days > 7 else "OK"
        except ValueError:
            info["feed_status"] = "OK"
    if stream_path and not Path(stream_path).exists():
        info["feed_status"] = "NO DATA"
    return info


def maintenance_cycle(db_path, stream_path, recal_path, backups_dir,
                      state_path):
    """One full maintenance pass. Called by the server thread at startup
    and then hourly; the weekly recalibration and per-settlement-day
    backup are decided here from the state file, so restarts are safe.

    state_path: small JSON file remembering what maintenance last did.
    Returns a short log dict; never raises.
    """
    log = {"ran_at": _now_iso(), "actions": [], "errors": []}
    state = {}
    try:
        if Path(state_path).exists():
            state = json.loads(Path(state_path).read_text())
    except Exception as e:  # noqa: BLE001
        log["errors"].append(f"state read: {e}")
    try:
        if rotate_file(stream_path):
            log["actions"].append("rotated event stream")
    except Exception as e:  # noqa: BLE001
        log["errors"].append(f"rotation: {e}")
    try:
        health = health_info(db_path, recal_path, backups_dir, stream_path)
        last_settle_day = (health["last_settlement"] or "")[:10]
        # Backup once per settlement day, not once per cycle.
        if last_settle_day and state.get("last_backup_day") != last_settle_day:
            dest = make_backup(db_path, backups_dir)
            if dest:
                state["last_backup_day"] = last_settle_day
                log["actions"].append(f"backup {dest.name}")
        # Recalibrate weekly (or on first run once there is data).
        last_recal = state.get("last_recalibration_at")
        due = True
        if last_recal:
            try:
                last_dt = datetime.strptime(last_recal, "%Y-%m-%dT%H:%M:%SZ")
                due = (datetime.now(timezone.utc).replace(tzinfo=None)
                       - last_dt).days >= 7
            except ValueError:
                due = True
        if due and health["last_settlement"]:
            params = run_recalibration(db_path, recal_path)
            if params is not None:
                state["last_recalibration_at"] = params["ran_at"]
                log["actions"].append(
                    f"recalibrated on {params['n']} settled bets")
    except Exception as e:  # noqa: BLE001
        log["errors"].append(f"cycle: {e}")
    try:
        Path(state_path).write_text(json.dumps(state, indent=2))
    except Exception as e:  # noqa: BLE001
        log["errors"].append(f"state write: {e}")
    return log
