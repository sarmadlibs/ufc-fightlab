"""Odds ingestion adapters.

Sources, in plain terms:

  - FixtureOddsAdapter — the bundled, clearly-labeled FIXTURE card.
    Real code path, invented data. Used by the replay and the tests.
  - OddsApiAdapter — LIVE DraftKings lines via The Odds API
    (api.the-odds-api.com, v4). DraftKings has no public API of its
    own; this aggregator carries its h2h (moneyline) prices. The key
    is read from the ODDS_API_KEY environment variable or a local .env
    on the host machine ONLY — never from this repo, never committed.
  - DraftKingsOddsAdapter — superseded by OddsApiAdapter. It used to be
    an honest stub that raised; it now simply delegates (subclasses
    OddsApiAdapter) so old imports keep working. Do NOT scrape
    DraftKings or automate a login — that stays prohibited.
"""
from __future__ import annotations

import json
import os
import urllib.request
from abc import ABC, abstractmethod
from pathlib import Path

API_BASE = "https://api.the-odds-api.com/v4"
BOOK_KEY = "draftkings"
BOOK_LABEL = "draftkings"


def _load_env_key(name):
    """Read a key from the environment, falling back to a local .env
    next to this file (host-side only, same pattern as server.py)."""
    val = os.environ.get(name)
    if val:
        return val
    env_file = Path(__file__).parent / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                if k.strip() == name and v.strip():
                    return v.strip()
    return None


class OddsAdapter(ABC):
    """A source of events and timestamped two-way odds snapshots."""

    @abstractmethod
    def get_events(self, sport):
        """Return [{'id', 'sport', 'name', 'starts_at', 'venue'}]."""

    @abstractmethod
    def get_snapshots(self, event_id):
        """Return [{'book', 'taken_at', 'side_a', 'side_b',
        'odds_a', 'odds_b', 'is_closing'}] with DECIMAL odds."""


class FixtureOddsAdapter(OddsAdapter):
    """Reads the bundled, clearly-labeled FIXTURE card. Real code path,
    fake (and labeled) data — used by the replay and the tests."""

    def __init__(self, fixture_path):
        self.data = json.loads(Path(fixture_path).read_text())
        assert self.data.get("FIXTURE") is True, "fixture must be labeled"

    def get_events(self, sport):
        if sport != self.data["sport"]:
            return []
        return [{"id": self.data["event_id"], "sport": sport,
                 "name": self.data["event_name"],
                 "starts_at": self.data["base_time"],
                 "venue": self.data.get("venue")}]

    def get_snapshots(self, event_id):
        from money import american_to_decimal
        out = []
        for fight in self.data["fights"]:
            if event_id not in (self.data["event_id"], fight["fight_id"]):
                continue
            for tick in fight["ticks"]:
                out.append({
                    "book": "FIXTURE",
                    "taken_at": tick["offset_min"],
                    "side_a": fight["side_a"], "side_b": fight["side_b"],
                    "odds_a": american_to_decimal(tick["odds_a"]),
                    "odds_b": american_to_decimal(tick["odds_b"]),
                    "is_closing": tick is fight["ticks"][-1],
                })
        return out


def _unwrap(payload):
    """Accept a raw Odds API response (a list of events) or the helper
    output shape {"data": [...], "usage": {...}}. Returns (events, usage)."""
    if isinstance(payload, dict):
        return payload.get("data") or [], payload.get("usage") or {}
    return payload or [], {}


def parse_event(raw):
    """Normalize one Odds API v4 event into the engine's shape.

    Returns None when the event has no DraftKings h2h prices — those
    events are skipped everywhere downstream (no price, no snapshot,
    no pick, ever). Sides are home_team / away_team.
    """
    from money import american_to_decimal
    book = next((b for b in raw.get("bookmakers") or []
                 if b.get("key") == BOOK_KEY), None)
    if book is None:
        return None
    market = next((m for m in book.get("markets") or []
                   if m.get("key") == "h2h"), None)
    if market is None or len(market.get("outcomes") or []) != 2:
        return None
    home, away = raw.get("home_team"), raw.get("away_team")
    by_name = {o["name"]: o for o in market["outcomes"]}
    if home not in by_name or away not in by_name:
        return None
    sides = []
    for name in (home, away):
        price = by_name[name]["price"]
        sides.append({"name": name, "american": price,
                      "decimal": american_to_decimal(price)})
    return {
        "id": raw["id"],
        "sport": raw.get("sport_key"),
        "name": f"{home} vs {away}",
        "starts_at": raw.get("commence_time"),
        "venue": None,
        "home": home,
        "away": away,
        "sides": sides,               # [home, away], Odds API order kept
        "book": BOOK_LABEL,
        "taken_at": (market.get("last_update")
                     or book.get("last_update")),
    }


class OddsApiAdapter(OddsAdapter):
    """DraftKings h2h lines from The Odds API (v4).

    Two ways in:
      - Live: fetch(sport) does one HTTP GET (key from env/.env only).
      - Offline: load_payload(raw) with a previously recorded response
        (a list of events, or {"data": [...], "usage": {...}}).
    Either way, get_events / get_snapshots / priced_events serve the
    normalized result. Events without DraftKings prices are skipped.

    `transport` is injectable for tests: a callable(url) returning
    (headers_dict, parsed_json). No test should ever hit the network.
    """

    def __init__(self, api_key=None, transport=None):
        self.api_key = api_key or _load_env_key("ODDS_API_KEY")
        self.transport = transport
        self.events = []      # normalized priced events, last payload
        self.usage = {}       # credit counters from headers / payload

    # -- ingestion ---------------------------------------------------------
    def load_payload(self, payload):
        events_raw, usage = _unwrap(payload)
        if usage:
            self.usage = {k: int(v) for k, v in usage.items()
                          if str(v).lstrip("-").isdigit()}
        self.events = [ev for ev in (parse_event(e) for e in events_raw)
                       if ev is not None]
        return self.events

    def fetch(self, sport, regions="us"):
        """One live odds call for a sport. Raises if no key is set —
        callers decide whether to fall back to a sample; this never
        silently invents data."""
        if not self.api_key:
            raise RuntimeError(
                "ODDS_API_KEY is not set (env or local .env) — "
                "cannot fetch live odds")
        url = (f"{API_BASE}/sports/{sport}/odds"
               f"?apiKey={self.api_key}&regions={regions}"
               f"&markets=h2h&bookmakers={BOOK_KEY}&oddsFormat=american")
        if self.transport is not None:
            headers, payload = self.transport(url)
        else:
            req = urllib.request.Request(
                url, headers={"User-Agent": "fightlab-paper-engine/1"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                headers = {k.lower(): v for k, v in resp.headers.items()}
                payload = json.loads(resp.read().decode("utf-8"))
        # Credit counters ride on the response headers.
        for src, dst in (("x-requests-used", "requests_used"),
                         ("x-requests-remaining", "requests_remaining"),
                         ("x-requests-last", "requests_last")):
            if src in headers:
                try:
                    self.usage[dst] = int(float(headers[src]))
                except (TypeError, ValueError):
                    pass
        return self.load_payload(payload)

    # -- OddsAdapter interface ----------------------------------------------
    def get_events(self, sport):
        return [{"id": ev["id"], "sport": ev["sport"],
                 "name": ev["name"], "starts_at": ev["starts_at"],
                 "venue": ev["venue"]}
                for ev in self.events if ev["sport"] == sport]

    def get_snapshots(self, event_id):
        for ev in self.events:
            if ev["id"] == event_id:
                a, b = ev["sides"]
                return [{"book": ev["book"], "taken_at": ev["taken_at"],
                         "side_a": a["name"], "side_b": b["name"],
                         "odds_a": a["decimal"], "odds_b": b["decimal"],
                         "is_closing": False}]
        return []

    def priced_events(self, sport=None):
        """All normalized DraftKings-priced events (optionally one sport)."""
        return [ev for ev in self.events
                if sport is None or ev["sport"] == sport]


class DraftKingsOddsAdapter(OddsApiAdapter):
    """Superseded by OddsApiAdapter (DraftKings lines arrive via The
    Odds API — DK has no public API). Kept as a subclass so any code
    importing the old name gets the real implementation, not the stub."""
