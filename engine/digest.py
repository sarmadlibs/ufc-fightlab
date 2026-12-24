#!/usr/bin/env python3
"""Daily digest: the whole engine state in plain English, one page.

Reads the ledger and the scoring module (the same numbers the
dashboard shows) and writes digests/YYYY-MM-DD.md, also printing it
to stdout. It sends nothing anywhere: no email, no chat, no posts.
A human (or a scheduler a human set up) decides what happens with it.

Contents: picks locked today, bets settled today with P&L, each
lane's bankroll and readiness gate in words, Odds API credits
remaining this month, and Groq spend vs the monthly cap.

Usage:
  python3 digest.py [--date YYYY-MM-DD] [--db engine.db]
                    [--out-dir digests] [--no-file]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from ledger import Ledger, LANES, STARTING_BANKROLL  # noqa: E402
from scoring import compute_metrics, gate_status  # noqa: E402

FREE_PLAN_CREDITS = 500


def _money(x):
    return f"${x:,.2f}"


def _signed(x):
    return f"+${x:,.2f}" if x >= 0 else f"-${abs(x):,.2f}"


def _gate_words(gate, metrics):
    if metrics is None or metrics["n"] == 0:
        return "no settled bets yet, gate not started"
    if gate["status"] == "READY":
        return "READY: this lane has passed every gate criterion"
    failing = gate["failing"]
    return (f"{gate['status']}: not ready yet, still needs: "
            + "; ".join(failing))


def _credits_line(credits_path, today):
    p = Path(credits_path)
    if not p.exists():
        return (f"Odds API credits: no runner state file yet "
                f"({FREE_PLAN_CREDITS} free credits/month untouched)")
    try:
        state = json.loads(p.read_text())
    except (ValueError, OSError):
        return "Odds API credits: state file unreadable"
    if state.get("month") != today[:7]:
        return (f"Odds API credits: {FREE_PLAN_CREDITS} of "
                f"{FREE_PLAN_CREDITS} remaining (new month, counter "
                "resets on the next runner pass)")
    used = int(state.get("used", 0))
    return (f"Odds API credits: {used} of {FREE_PLAN_CREDITS} used "
            f"this month, {FREE_PLAN_CREDITS - used} remaining "
            f"(runner stops itself at 450)")


def _groq_line(usage_path, cap):
    month = date.today().isoformat()[:7]
    spent = 0.0
    p = Path(usage_path)
    if p.exists():
        try:
            data = json.loads(p.read_text())
            spent = sum(v.get("est_cost_usd", 0.0)
                        for k, v in data.items() if k.startswith(month))
        except (ValueError, OSError):
            pass
    return (f"Groq AI: {_money(spent)} of {_money(cap)} monthly cap "
            f"used ({spent / cap * 100:.1f}%); at the cap the AI "
            "pauses and paper trading continues")


def _cap_from_settings(db_dir):
    for candidate in (Path(db_dir) / "settings.json",
                      HERE / "settings.json"):
        if candidate.exists():
            try:
                s = json.loads(candidate.read_text())
                return float(s.get("ai_monthly_cap_usd", 10.0))
            except (ValueError, OSError, TypeError):
                pass
    return 10.0


def build_digest(db_path, date_str=None, credits_path=None,
                 groq_usage_path=None):
    date_str = date_str or date.today().isoformat()
    db_path = Path(db_path)
    if not db_path.exists():
        return (f"# FightLab daily digest — {date_str}\n\n"
                f"No ledger found at {db_path}. The engine has not "
                "locked any picks yet.\n")
    led = Ledger(str(db_path))
    try:
        picks = led.all_picks()
        settled = led.settled_bets()
        bankrolls = {lane: led.equity_curve(lane)[-1][1]
                     for lane in LANES}
    finally:
        led.close()

    locked_today = [p for p in picks
                    if str(p["locked_at"]).startswith(date_str)]
    settled_today = [b for b in settled
                     if str(b["settled_at"]).startswith(date_str)]
    pnl_today = sum(b["profit"] for b in settled_today)
    wins_today = sum(1 for b in settled_today if b["result"] == "win")
    losses_today = sum(1 for b in settled_today
                       if b["result"] == "loss")

    by_lane = {}
    for lane in LANES:
        rows = [b for b in settled if b["lane"] == lane]
        by_lane[lane] = rows
    metrics = {lane: compute_metrics(rows[-300:])
               for lane, rows in by_lane.items()}
    market_metrics = metrics.get("market")

    lines = [f"# FightLab daily digest — {date_str}", ""]
    lines.append("## Today")
    lines.append(f"- Picks locked today: {len(locked_today)}")
    for p in locked_today:
        lines.append(
            f"  - {p['lane']}: {p['selection']} at "
            f"{p['odds_taken']:.2f}, model {p['prob'] * 100:.1f}%, "
            f"edge {p['edge'] * 100:+.1f}%, stake {_money(p['stake'])}")
    lines.append(
        f"- Settled today: {len(settled_today)} "
        f"({wins_today} won, {losses_today} lost), "
        f"P&L {_signed(pnl_today)}")
    lines.append("")
    lines.append("## Lanes")
    for lane in LANES:
        gate = gate_status(metrics[lane], market_metrics)
        m = metrics[lane]
        extra = ""
        if m["n"]:
            extra = (f" ROI {m['roi'] * 100:+.1f}%, "
                     f"Brier {m['brier']:.3f}"
                     + (f", CLV {m['clv'] * 100:+.1f}%"
                        if m["clv"] is not None else ""))
        lines.append(
            f"- **{lane}**: bankroll {_money(bankrolls[lane])} "
            f"({m['n']} settled bets, P&L "
            f"{_signed(m['profit'])}{extra}). "
            f"Gate: {_gate_words(gate, m)}.")
    lines.append("")
    lines.append("## Credits and AI")
    lines.append("- " + _credits_line(
        credits_path or db_path.with_name("odds_credits.json"),
        date_str))
    lines.append("- " + _groq_line(
        groq_usage_path or (HERE / "groq-usage.json"),
        _cap_from_settings(db_path.parent)))
    lines.append("")
    lines.append(f"Paper only. Bankrolls started at "
                 f"{_money(STARTING_BANKROLL)} per lane.")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(HERE / "engine.db"))
    ap.add_argument("--date", default=None,
                    help="YYYY-MM-DD (default: today)")
    ap.add_argument("--out-dir", default=str(HERE / "digests"))
    ap.add_argument("--no-file", action="store_true",
                    help="print only, do not write the markdown file")
    args = ap.parse_args(argv)
    date_str = args.date or date.today().isoformat()
    text = build_digest(args.db, date_str)
    print(text, end="")
    if not args.no_file:
        out_dir = Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"{date_str}.md"
        out.write_text(text)
        print(f"[digest written to {out}]", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
