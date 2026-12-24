"""Write-once paper ledger (SQLite, stdlib only).

The ledger is the truth layer of the engine:

  - Every pick is LOCKED before the event, with the odds that existed at
    that minute, the model's probability, its edge, and its stake.
  - picks are IMMUTABLE. Database triggers abort any UPDATE or DELETE on
    the picks table. Corrections are new rows, never edits. A losing bet
    cannot be deleted, by anyone, through this schema.
  - Each lane starts with the same $1,000 paper bankroll so lanes are
    directly comparable:
        fightlab = champion (Sarosh's 24-feature model)
        market   = de-vigged market baseline (the thing to beat)
        chip     = shadow challenger (LLM/research lane, no promotion
                   without passing the same gate as everyone else)
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

LANES = ("fightlab", "market", "chip")
STARTING_BANKROLL = 1000.00

SCHEMA = """
CREATE TABLE IF NOT EXISTS lane_accounts (
    lane TEXT PRIMARY KEY,
    starting_bankroll REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    sport TEXT NOT NULL,
    name TEXT NOT NULL,
    starts_at TEXT NOT NULL,
    venue TEXT,
    status TEXT NOT NULL DEFAULT 'scheduled',
    winner TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS odds_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL REFERENCES events(id),
    book TEXT NOT NULL,
    taken_at TEXT NOT NULL,
    side_a TEXT NOT NULL,
    side_b TEXT NOT NULL,
    odds_a REAL NOT NULL,          -- decimal odds for side_a
    odds_b REAL NOT NULL,          -- decimal odds for side_b
    is_closing INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS picks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lane TEXT NOT NULL,
    model_version TEXT NOT NULL,
    event_id TEXT NOT NULL REFERENCES events(id),
    sport TEXT NOT NULL,
    selection TEXT NOT NULL,       -- the side picked (side_a / side_b label)
    segment TEXT,                  -- e.g. 'favorite:heavyweight'
    raw_prob REAL NOT NULL,        -- model's raw probability for selection
    prob REAL NOT NULL,            -- calibrated probability for selection
    market_prob REAL NOT NULL,     -- de-vigged market prob for selection
    edge REAL NOT NULL,            -- prob - market_prob at lock time
    odds_taken REAL NOT NULL,      -- decimal odds at lock time
    confidence REAL,               -- 0-100, see confidence.py
    reason TEXT,
    locked_at TEXT NOT NULL,
    UNIQUE (lane, event_id)
);
-- Immutability: a locked pick can never be edited or removed.
CREATE TRIGGER IF NOT EXISTS picks_no_update
BEFORE UPDATE ON picks
BEGIN SELECT RAISE(ABORT, 'picks are immutable'); END;
CREATE TRIGGER IF NOT EXISTS picks_no_delete
BEFORE DELETE ON picks
BEGIN SELECT RAISE(ABORT, 'picks are immutable'); END;

CREATE TABLE IF NOT EXISTS paper_bets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pick_id INTEGER NOT NULL UNIQUE REFERENCES picks(id),
    lane TEXT NOT NULL,
    event_id TEXT NOT NULL,
    stake REAL NOT NULL,
    odds_taken REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',   -- open | settled
    placed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settlements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    bet_id INTEGER NOT NULL UNIQUE REFERENCES paper_bets(id),
    pick_id INTEGER NOT NULL REFERENCES picks(id),
    result TEXT NOT NULL,          -- win | loss | push
    profit REAL NOT NULL,          -- dollars, negative on a loss
    closing_prob REAL,             -- de-vigged closing prob of the selection
    settled_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS model_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lane TEXT NOT NULL,
    sport TEXT NOT NULL,
    window_label TEXT NOT NULL,    -- '100' | '300' | 'all'
    computed_at TEXT NOT NULL,
    metrics_json TEXT NOT NULL
);
"""


class Ledger:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.executescript(SCHEMA)
        for lane in LANES:
            self.conn.execute(
                "INSERT OR IGNORE INTO lane_accounts(lane, starting_bankroll)"
                " VALUES (?, ?)",
                (lane, STARTING_BANKROLL),
            )
        self.conn.commit()

    def close(self):
        self.conn.close()

    # -- events & odds ----------------------------------------------------
    def add_event(self, event_id, sport, name, starts_at, venue=None,
                  created_at=""):
        self.conn.execute(
            "INSERT OR IGNORE INTO events(id, sport, name, starts_at, venue,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, sport, name, starts_at, venue, created_at),
        )
        self.conn.commit()

    def add_snapshot(self, event_id, book, taken_at, side_a, side_b,
                     odds_a, odds_b, is_closing=False):
        cur = self.conn.execute(
            "INSERT INTO odds_snapshots(event_id, book, taken_at, side_a,"
            " side_b, odds_a, odds_b, is_closing) VALUES (?,?,?,?,?,?,?,?)",
            (event_id, book, taken_at, side_a, side_b, odds_a, odds_b,
             1 if is_closing else 0),
        )
        self.conn.commit()
        return cur.lastrowid

    # -- picks & bets -------------------------------------------------------
    def lock_pick(self, *, lane, model_version, event_id, sport, selection,
                  segment, raw_prob, prob, market_prob, odds_taken, stake,
                  confidence, reason, locked_at):
        """Insert an immutable pick and its paper bet. Returns pick id."""
        if lane not in LANES:
            raise ValueError(f"Unknown lane: {lane}")
        cur = self.conn.execute(
            "INSERT INTO picks(lane, model_version, event_id, sport,"
            " selection, segment, raw_prob, prob, market_prob, edge,"
            " odds_taken, confidence, reason, locked_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (lane, model_version, event_id, sport, selection, segment,
             raw_prob, prob, market_prob, prob - market_prob, odds_taken,
             confidence, reason, locked_at),
        )
        pick_id = cur.lastrowid
        self.conn.execute(
            "INSERT INTO paper_bets(pick_id, lane, event_id, stake,"
            " odds_taken, placed_at) VALUES (?,?,?,?,?,?)",
            (pick_id, lane, event_id, stake, odds_taken, locked_at),
        )
        self.conn.commit()
        return pick_id

    def settle_pick(self, pick_id, winner, closing_prob, settled_at):
        """Settle the bet attached to a pick.

        winner == pick.selection -> win; winner is None/'push' -> push;
        anything else -> loss. Profit is in dollars.
        """
        row = self.conn.execute(
            "SELECT p.selection, b.id AS bet_id, b.stake, b.odds_taken"
            " FROM picks p JOIN paper_bets b ON b.pick_id = p.id"
            " WHERE p.id = ?",
            (pick_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"No pick/bet for pick_id={pick_id}")
        if winner is None or winner == "push":
            result, profit = "push", 0.0
        elif winner == row["selection"]:
            result = "win"
            profit = row["stake"] * (row["odds_taken"] - 1.0)
        else:
            result, profit = "loss", -row["stake"]
        self.conn.execute(
            "INSERT INTO settlements(bet_id, pick_id, result, profit,"
            " closing_prob, settled_at) VALUES (?,?,?,?,?,?)",
            (row["bet_id"], pick_id, result, round(profit, 2),
             closing_prob, settled_at),
        )
        self.conn.execute(
            "UPDATE paper_bets SET status = 'settled' WHERE id = ?",
            (row["bet_id"],),
        )
        self.conn.commit()
        return {"result": result, "profit": round(profit, 2)}

    # -- reads for scoring / dashboard --------------------------------------
    def settled_bets(self, lane=None, sport=None):
        """Settled bets as plain dicts, oldest first — scoring's input."""
        q = (
            "SELECT p.lane, p.sport, p.selection, p.segment, p.prob,"
            " p.raw_prob, p.market_prob, p.edge, p.odds_taken,"
            " p.confidence, p.locked_at, b.stake, s.result, s.profit,"
            " s.closing_prob, s.settled_at"
            " FROM settlements s"
            " JOIN picks p ON p.id = s.pick_id"
            " JOIN paper_bets b ON b.id = s.bet_id"
        )
        clauses, params = [], []
        if lane:
            clauses.append("p.lane = ?")
            params.append(lane)
        if sport:
            clauses.append("p.sport = ?")
            params.append(sport)
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY s.settled_at, s.id"
        return [dict(r) for r in self.conn.execute(q, params)]

    def all_picks(self):
        rows = self.conn.execute(
            "SELECT p.*, b.stake, b.status AS bet_status, s.result,"
            " s.profit, s.settled_at FROM picks p"
            " JOIN paper_bets b ON b.pick_id = p.id"
            " LEFT JOIN settlements s ON s.pick_id = p.id"
            " ORDER BY p.locked_at, p.id"
        )
        return [dict(r) for r in rows]

    def equity_curve(self, lane, starting_bankroll=STARTING_BANKROLL):
        """[(settled_at, bankroll), ...] starting at the lane's bankroll."""
        curve = [("", starting_bankroll)]
        bank = starting_bankroll
        for bet in self.settled_bets(lane=lane):
            bank = round(bank + bet["profit"], 2)
            curve.append((bet["settled_at"], bank))
        return curve

    def record_scores(self, lane, sport, window_label, metrics, computed_at):
        self.conn.execute(
            "INSERT INTO model_scores(lane, sport, window_label,"
            " computed_at, metrics_json) VALUES (?,?,?,?,?)",
            (lane, sport, window_label, computed_at, json.dumps(metrics)),
        )
        self.conn.commit()
