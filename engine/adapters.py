"""Odds ingestion adapters — INTERFACE ONLY for live books (stubbed).

Live DraftKings ingestion is deliberately NOT implemented in v1:

  - DraftKings has no public API for pulling its sportsbook lines or for
    placing bets. Any "integration" would be scraping / automated login,
    which DraftKings' terms prohibit.
  - The intended live path (see BUILDOUT.md) is a third-party odds
    aggregator (e.g. The Odds API) feeding this same interface, with the
    DraftKings account used manually via deep links at execution time.

So: the interface below is real, the fixture adapter is real, and the
DraftKings adapter is an honest stub that raises instead of faking data.
No adapter in this file returns invented "live" odds.
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path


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


class DraftKingsOddsAdapter(OddsAdapter):
    """STUB / TODO — live DK ingestion is not implemented and not faked.

    TODO(live): implement against a licensed odds aggregator feed that
    carries DraftKings lines, mapping its payload onto get_events /
    get_snapshots. Requires an aggregator API key held server-side
    (never in this repo). Do NOT scrape DraftKings or automate a login.
    """

    def get_events(self, sport):
        raise NotImplementedError(
            "Live DraftKings ingestion is stubbed in v1 — see BUILDOUT.md")

    def get_snapshots(self, event_id):
        raise NotImplementedError(
            "Live DraftKings ingestion is stubbed in v1 — see BUILDOUT.md")
