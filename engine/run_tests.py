"""Test suite for the paper engine. Stdlib unittest only.

Run:  python3 run_tests.py
Covers: money math, ledger immutability, scoring math on a hand-checkable
mini dataset, confidence hard caps, no-leakage in relearn (walk-forward
Platt + promotion guard), and Monte Carlo sanity.
"""
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from confidence import confidence_score, segment_key
from ledger import Ledger
from money import (american_to_decimal, decimal_to_american, devig_two_way,
                   kelly_fraction, kelly_stake)
from relearn import (apply_platt, evaluate_promotion, fit_platt,
                     register_challenger, register_champion)
from confidence import disagreement_penalty
from groq import (CROSSCHECK_MODEL, REASONING_MODEL, RESEARCH_MODEL,
                  GroqClient, enrich_pick, groq_status)
from maintenance import make_backup, rotate_file, run_recalibration
from scoring import compute_metrics
from simulator import monte_carlo
from training import run_training


class MoneyMathTests(unittest.TestCase):
    def test_american_conversions(self):
        self.assertAlmostEqual(american_to_decimal(-150), 1 + 100 / 150)
        self.assertAlmostEqual(american_to_decimal(130), 2.30)
        self.assertAlmostEqual(american_to_decimal(-110), 1 + 100 / 110)
        for a in (-250, -110, 100, 145, 300):
            self.assertAlmostEqual(
                decimal_to_american(american_to_decimal(a)), a)

    def test_devig(self):
        pa, pb = devig_two_way(american_to_decimal(-150),
                               american_to_decimal(130))
        self.assertAlmostEqual(pa + pb, 1.0)
        self.assertGreater(pa, 0.5)  # favourite side keeps the bigger share
        # A no-vig fair pair stays 50/50.
        pa, pb = devig_two_way(2.0, 2.0)
        self.assertAlmostEqual(pa, 0.5)

    def test_kelly(self):
        self.assertLessEqual(kelly_fraction(0.5, 2.0), 0.0)  # no edge, no bet
        self.assertAlmostEqual(kelly_fraction(0.6, 2.0), 0.2)
        # Quarter-Kelly on 0.6 @ 2.0, $1000: 0.2*0.25 = 5% -> capped at 2%.
        self.assertEqual(kelly_stake(0.6, 2.0, 1000.0), 20.00)
        # Small edge under the cap is not capped and not rounded up:
        # p=0.52 @ 2.0 -> full Kelly 0.04, quarter = 1% of $1000 = $10.
        stake = kelly_stake(0.52, 2.0, 1000.0)
        self.assertAlmostEqual(stake, 10.00, places=2)
        self.assertEqual(kelly_stake(0.4, 2.0, 1000.0), 0.0)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.led = Ledger(self.tmp.name)
        self.led.add_event("e1", "mma", "A vs B", "2026-12-20T22:00:00Z")

    def _pick(self):
        return self.led.lock_pick(
            lane="fightlab", model_version="v1", event_id="e1", sport="mma",
            selection="A", segment="favorite:heavyweight", raw_prob=0.62,
            prob=0.60, market_prob=0.55, odds_taken=1.90, stake=15.0,
            confidence=72.0, reason="test", locked_at="2026-12-20T20:00:00Z")

    def test_lock_and_settle_win(self):
        pid = self._pick()
        out = self.led.settle_pick(pid, "A", 0.58, "2026-12-21T01:00:00Z")
        self.assertEqual(out["result"], "win")
        self.assertAlmostEqual(out["profit"], 15.0 * 0.90)
        bets = self.led.settled_bets(lane="fightlab")
        self.assertEqual(len(bets), 1)
        self.assertEqual(bets[0]["prob"], 0.60)

    def test_picks_are_immutable(self):
        pid = self._pick()
        with self.assertRaises(sqlite3.IntegrityError):
            self.led.conn.execute(
                "UPDATE picks SET prob = 0.99 WHERE id = ?", (pid,))
        with self.assertRaises(sqlite3.IntegrityError):
            self.led.conn.execute("DELETE FROM picks WHERE id = ?", (pid,))
        self.led.conn.rollback()

    def test_unknown_lane_rejected(self):
        with self.assertRaises(ValueError):
            self.led.lock_pick(
                lane="rogue", model_version="v1", event_id="e1", sport="mma",
                selection="A", segment=None, raw_prob=0.5, prob=0.5,
                market_prob=0.5, odds_taken=2.0, stake=1.0, confidence=None,
                reason="", locked_at="2026-12-20T20:00:00Z")


def _bet(prob, result, odds=2.0, stake=10.0, closing=0.6, edge=0.05):
    profit = stake * (odds - 1) if result == "win" else (
        0.0 if result == "push" else -stake)
    return {"prob": prob, "result": result, "odds_taken": odds,
            "stake": stake, "closing_prob": closing, "profit": profit,
            "edge": edge}


class ScoringTests(unittest.TestCase):
    def test_hand_checkable_metrics(self):
        # Two bets at p=0.6, $10 @ 2.0: one win (closing .65), one loss (.55).
        bets = [_bet(0.6, "win", closing=0.65), _bet(0.6, "loss", closing=0.55)]
        m = compute_metrics(bets)
        self.assertEqual(m["n"], 2)
        self.assertAlmostEqual(m["roi"], 0.0)                # +10 -10 / 20
        self.assertAlmostEqual(m["brier"], (0.16 + 0.36) / 2)
        self.assertAlmostEqual(m["clv"], (0.30 + 0.10) / 2)  # 2*.65-1, 2*.55-1
        # Both in the 0.6-0.7 bucket: avg p .6, win rate .5 -> err .1.
        self.assertAlmostEqual(m["calibration_error"], 0.1)
        # Equity: 1000 -> 1010 -> 1000, max DD = 10/1010.
        self.assertAlmostEqual(m["max_drawdown"], 10 / 1010)

    def test_push_excluded_from_prob_metrics(self):
        bets = [_bet(0.6, "win"), _bet(0.6, "push")]
        m = compute_metrics(bets)
        self.assertEqual(m["n"], 2)
        self.assertEqual(m["n_prob"], 1)
        self.assertAlmostEqual(m["brier"], 0.16)


class ConfidenceTests(unittest.TestCase):
    def _good(self, **kw):
        base = dict(calibrated_prob=0.7, edge=0.09, segment_cal_error=0.03,
                    segment_n=150, lane_recent_clv=0.04,
                    data_completeness=1.0, freshness_minutes=2.0)
        base.update(kw)
        return confidence_score(**base)

    def test_good_pick_scores_high(self):
        self.assertGreater(self._good()["score"], 70)

    def test_cap_on_small_segment_sample(self):
        out = self._good(segment_n=10)
        self.assertTrue(out["capped"])
        self.assertLessEqual(out["score"], 49)

    def test_cap_on_bad_segment_calibration(self):
        out = self._good(segment_cal_error=0.20)
        self.assertTrue(out["capped"])
        self.assertLessEqual(out["score"], 49)

    def test_segment_key(self):
        self.assertEqual(segment_key(0.6, 0.55, "heavyweight"),
                         "favorite:heavyweight")
        self.assertEqual(segment_key(0.4, 0.45), "underdog")


class RelearnTests(unittest.TestCase):
    def _samples(self):
        # 40 settled samples across Dec 2025, mild miscalibration.
        out = []
        for i in range(40):
            p = 0.55 + (i % 5) * 0.05
            out.append({"prob": p, "outcome": 1 if i % 3 else 0,
                        "settled_at": f"2025-12-{(i % 28) + 1:02d}T00:00:00Z"})
        return out

    def test_no_leakage_future_samples_do_not_change_fit(self):
        samples = self._samples()
        fit_before = fit_platt(samples, "2026-01-01T00:00:00Z")
        poisoned = samples + [
            {"prob": 0.99, "outcome": 0, "settled_at": "2026-06-01T00:00:00Z"},
            {"prob": 0.01, "outcome": 1, "settled_at": "2026-06-02T00:00:00Z"},
        ]
        fit_after = fit_platt(poisoned, "2026-01-01T00:00:00Z")
        self.assertEqual(fit_before["n"], 40)
        self.assertEqual(fit_before["a"], fit_after["a"])
        self.assertEqual(fit_before["b"], fit_after["b"])

    def test_identity_when_too_few_samples(self):
        params = fit_platt(self._samples()[:5], "2026-01-01T00:00:00Z")
        self.assertTrue(params["identity"])
        self.assertAlmostEqual(apply_platt(0.63, params), 0.63)

    def test_promotion_requires_next_period_superiority(self):
        with tempfile.TemporaryDirectory() as td:
            reg = str(Path(td) / "registry.json")
            register_champion(reg, "v1", "2025-12-31")
            register_challenger(reg, "v2", "2025-12-31")
            # Challenger worse on Brier in the NEXT period: no promotion.
            d = evaluate_promotion(
                reg, period_start="2026-01-01", period_end="2026-01-31",
                champion_next={"brier": 0.20, "clv": 0.02},
                challenger_next={"brier": 0.21, "clv": 0.03})
            self.assertFalse(d["promoted"])
            # Challenger better on both, next period: promoted.
            d = evaluate_promotion(
                reg, period_start="2026-01-01", period_end="2026-01-31",
                champion_next={"brier": 0.20, "clv": 0.02},
                challenger_next={"brier": 0.18, "clv": 0.04})
            self.assertTrue(d["promoted"])
            saved = json.loads(Path(reg).read_text())
            self.assertEqual(saved["champion"]["version"], "v2")

    def test_promotion_blocked_when_period_overlaps_training(self):
        with tempfile.TemporaryDirectory() as td:
            reg = str(Path(td) / "registry.json")
            register_champion(reg, "v1", "2025-12-31")
            register_challenger(reg, "v2", "2025-12-31")
            d = evaluate_promotion(
                reg, period_start="2025-12-15", period_end="2026-01-15",
                champion_next={"brier": 0.20, "clv": 0.02},
                challenger_next={"brier": 0.10, "clv": 0.09})
            self.assertFalse(d["promoted"])
            self.assertIn("leak", d["reason"])


class MonteCarloTests(unittest.TestCase):
    def test_certain_pick_never_ruins(self):
        out = monte_carlo([{"prob": 1.0, "odds": 2.0, "stake": 10.0}],
                          sims=10000, seed=7)
        self.assertEqual(out["p_ruin"], 0.0)
        self.assertEqual(out["median_ending"], 1010.0)
        self.assertEqual(out["p_profit"], 1.0)

    def test_certain_loss(self):
        out = monte_carlo([{"prob": 0.0, "odds": 2.0, "stake": 10.0}],
                          sims=10000, seed=7)
        self.assertEqual(out["median_ending"], 990.0)
        self.assertEqual(out["p_profit"], 0.0)

    def test_min_sims_enforced(self):
        with self.assertRaises(ValueError):
            monte_carlo([], sims=100)


class MaintenanceTests(unittest.TestCase):
    def test_backup_rotation_keeps_last_8(self):
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "e.db")
            led = Ledger(db)
            led.add_event("e1", "mma", "A vs B", "2026-12-20T22:00:00Z")
            led.close()
            bdir = Path(td) / "backups"
            for i in range(10):
                make_backup(db, bdir, stamp=f"202601{i + 1:02d}-000000")
            self.assertEqual(len(list(bdir.glob("engine-*.db"))), 8)

    def test_rotate_file(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s.jsonl"
            p.write_text("x" * 100)
            self.assertTrue(rotate_file(p, max_bytes=10))
            self.assertTrue(Path(str(p) + ".1").exists())

    def test_recalibration_writes_params(self):
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "e.db")
            led = Ledger(db)
            led.add_event("e1", "mma", "A vs B", "2026-12-20T22:00:00Z")
            pid = led.lock_pick(
                lane="fightlab", model_version="v1", event_id="e1",
                sport="mma", selection="A", segment=None, raw_prob=0.6,
                prob=0.6, market_prob=0.55, odds_taken=1.9, stake=10.0,
                confidence=None, reason="", locked_at="2026-12-20T20:00:00Z")
            led.settle_pick(pid, "A", 0.58, "2026-12-21T01:00:00Z")
            led.close()
            out = Path(td) / "recal.json"
            params = run_recalibration(db, out)
            self.assertIsNotNone(params)
            self.assertTrue(out.exists())
            # 1 settled bet < 20 samples -> identity, by design.
            self.assertTrue(params["identity"])


def _fake_transport(calls, fail=False):
    def transport(url, headers, payload, timeout):
        calls.append(payload["model"])
        if fail:
            raise RuntimeError("simulated Groq outage")
        model = payload["model"]
        if model == CROSSCHECK_MODEL:
            content = '{"prob": 0.9}'
        elif payload.get("response_format"):
            content = ('{"injuries": [], "weigh_in": "ok",'
                       ' "short_notice": false, "notes": ""}')
        else:
            content = "Solid pick. Main risk: the other fighter."
        return {"choices": [{"message": {"content": content}}],
                "usage": {"prompt_tokens": 1000, "completion_tokens": 200}}
    return transport


class GroqTests(unittest.TestCase):
    def test_routing_two_jobs_by_default(self):
        with tempfile.TemporaryDirectory() as td:
            calls = []
            client = GroqClient(
                api_key="test-key", transport=_fake_transport(calls),
                usage_path=str(Path(td) / "usage.json"))
            out = enrich_pick(client, matchup_summary="A vs B",
                              pick_context="pick A")
            # Only gpt-oss-20b (research) + gpt-oss-120b (explanation).
            self.assertEqual(calls, [RESEARCH_MODEL, REASONING_MODEL])
            self.assertIsNotNone(out["features"])
            self.assertIsNotNone(out["explanation"])
            self.assertIsNone(out["crosscheck_prob"])  # off by default
            self.assertTrue(out["groq_ok"])

    def test_crosscheck_only_when_enabled(self):
        with tempfile.TemporaryDirectory() as td:
            calls = []
            client = GroqClient(
                api_key="test-key", transport=_fake_transport(calls),
                usage_path=str(Path(td) / "usage.json"))
            out = enrich_pick(client, matchup_summary="A vs B",
                              pick_context="pick A",
                              crosscheck_enabled=True)
            self.assertIn(CROSSCHECK_MODEL, calls)
            self.assertAlmostEqual(out["crosscheck_prob"], 0.9)

    def test_failure_is_graceful_and_counted(self):
        with tempfile.TemporaryDirectory() as td:
            calls = []
            client = GroqClient(
                api_key="test-key",
                transport=_fake_transport(calls, fail=True),
                usage_path=str(Path(td) / "usage.json"))
            out = enrich_pick(client, matchup_summary="A vs B",
                              pick_context="pick A")
            self.assertFalse(out["groq_ok"])
            self.assertEqual(out["data_completeness"], 0.6)
            self.assertEqual(groq_status(client, True)["status"], "DOWN")
            self.assertGreater(client.usage_today()["failures"], 0)

    def test_monthly_cap_pauses_ai(self):
        with tempfile.TemporaryDirectory() as td:
            calls = []
            client = GroqClient(
                api_key="test-key", transport=_fake_transport(calls),
                usage_path=str(Path(td) / "usage.json"),
                monthly_cap_usd=0)
            self.assertIsNone(client.research_features("A vs B"))
            self.assertEqual(calls, [])  # paused before any call is made
            self.assertEqual(groq_status(client, True)["status"], "PAUSED")
            self.assertEqual(groq_status(client, True)["plain"],
                             "AI paused: monthly cap")

    def test_no_key_is_down_not_crash(self):
        client = GroqClient(api_key="", transport=_fake_transport([]),
                            usage_path="/tmp/nope-usage.json")
        self.assertIsNone(client.research_features("A vs B"))
        self.assertEqual(groq_status(client, True)["status"], "DOWN")

    def test_disagreement_penalty(self):
        base = confidence_score(calibrated_prob=0.7, edge=0.09,
                                segment_cal_error=0.03, segment_n=150,
                                lane_recent_clv=0.04)
        marked = disagreement_penalty(base, 0.7, 0.45)  # diff 0.25 -> -25
        self.assertTrue(marked["crosscheck_disagreement"])
        self.assertAlmostEqual(marked["score"], base["score"] - 25)
        agree = disagreement_penalty(base, 0.7, 0.68)
        self.assertFalse(agree["crosscheck_disagreement"])
        self.assertEqual(agree["score"], base["score"])


ENGINE_DIR = Path(__file__).parent
SAMPLE_ODDS = ENGINE_DIR / "sample_odds_mma.json"
GARCIA_EVENT = "086f668a953e33488ccbe3902b5d3abb"


class OddsApiAdapterTests(unittest.TestCase):
    def setUp(self):
        from adapters import OddsApiAdapter
        self.adapter = OddsApiAdapter(api_key="test-key")
        self.events = self.adapter.load_payload(
            json.loads(SAMPLE_ODDS.read_text()))

    def test_sample_event_and_priced_counts(self):
        raw = json.loads(SAMPLE_ODDS.read_text())
        self.assertEqual(len(raw["data"]), 36)   # all events in sample
        self.assertEqual(len(self.events), 8)    # only 8 carry DK prices
        self.assertEqual(
            len(self.adapter.get_events("mma_mixed_martial_arts")), 8)
        self.assertEqual(self.adapter.get_events("basketball_nba"), [])

    def test_known_price_garcia_vs_rodriguez(self):
        ev = next(e for e in self.events if e["id"] == GARCIA_EVENT)
        self.assertEqual(ev["starts_at"], "2027-01-16T22:00:00Z")
        prices = {s["name"]: s["american"] for s in ev["sides"]}
        self.assertEqual(prices["Steve Garcia Jr."], -135)
        self.assertEqual(prices["Yair Rodriguez"], 114)
        dec = {s["name"]: s["decimal"] for s in ev["sides"]}
        self.assertAlmostEqual(dec["Steve Garcia Jr."], 1 + 100 / 135)
        self.assertAlmostEqual(dec["Yair Rodriguez"], 2.14)
        snap = self.adapter.get_snapshots(GARCIA_EVENT)
        self.assertEqual(len(snap), 1)
        self.assertEqual(snap[0]["book"], "draftkings")

    def test_unpriced_events_are_skipped(self):
        raw = json.loads(SAMPLE_ODDS.read_text())
        unpriced = next(e for e in raw["data"] if not e["bookmakers"])
        self.assertEqual(self.adapter.get_snapshots(unpriced["id"]), [])
        self.assertNotIn(unpriced["id"],
                         [e["id"] for e in self.events])

    def test_usage_counters_parsed(self):
        self.assertEqual(self.adapter.usage["requests_used"], 1)
        self.assertEqual(self.adapter.usage["requests_remaining"], 499)

    def test_fetch_uses_injected_transport_no_network(self):
        from adapters import OddsApiAdapter
        raw = json.loads(SAMPLE_ODDS.read_text())
        seen = {}

        def transport(url):
            seen["url"] = url
            return ({"x-requests-used": "12",
                     "x-requests-remaining": "488",
                     "x-requests-last": "1"}, raw["data"])

        adapter = OddsApiAdapter(api_key="test-key", transport=transport)
        events = adapter.fetch("mma_mixed_martial_arts")
        self.assertEqual(len(events), 8)
        self.assertIn("bookmakers=draftkings", seen["url"])
        self.assertEqual(adapter.usage["requests_used"], 12)

    def test_fetch_without_key_raises(self):
        import os
        from adapters import OddsApiAdapter
        saved = os.environ.pop("ODDS_API_KEY", None)
        try:
            adapter = OddsApiAdapter(api_key=None)
            adapter.api_key = None  # ignore any local .env in this test
            with self.assertRaises(RuntimeError):
                adapter.fetch("mma_mixed_martial_arts")
        finally:
            if saved is not None:
                os.environ["ODDS_API_KEY"] = saved


class CreditGuardTests(unittest.TestCase):
    def test_api_used_counter_is_authoritative(self):
        from runner import CreditGuard
        with tempfile.TemporaryDirectory() as td:
            guard = CreditGuard(str(Path(td) / "credits.json"), limit=450)
            self.assertEqual(guard.record({"requests_used": 449}), 449)
            self.assertFalse(guard.exhausted)
            guard.record({"requests_used": 450})
            self.assertTrue(guard.exhausted)

    def test_deltas_accumulate_and_persist(self):
        from runner import CreditGuard
        with tempfile.TemporaryDirectory() as td:
            path = str(Path(td) / "credits.json")
            guard = CreditGuard(path, limit=450)
            guard.record({"requests_last": 3})
            guard.record({"requests_last": 2})
            self.assertEqual(guard.used, 5)
            self.assertEqual(CreditGuard(path, limit=450).used, 5)


class RunnerIntegrationTests(unittest.TestCase):
    def _probs_file(self, td):
        probs = {"model_version": "fightlab-test-bridge",
                 "probabilities": {GARCIA_EVENT: {
                     "Steve Garcia Jr.": 0.75, "Yair Rodriguez": 0.25}}}
        path = Path(td) / "probs.json"
        path.write_text(json.dumps(probs))
        return path

    def test_once_sample_no_probs_no_picks(self):
        from runner import run_once
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "test.db")
            summary = run_once(db, "mma_mixed_martial_arts",
                               sample_path=str(SAMPLE_ODDS))
            self.assertEqual(summary["source"], "SAMPLE")
            self.assertEqual(summary["snapshots"], 8)
            self.assertEqual(summary["picks_locked"], 0)
            self.assertEqual(summary["no_model_price"], 8)
            led = Ledger(db)
            snaps = led.conn.execute(
                "SELECT COUNT(*) c FROM odds_snapshots").fetchone()["c"]
            self.assertEqual(snaps, 8)
            self.assertEqual(led.all_picks(), [])
            notes = Path(td, "runner_notes.jsonl").read_text()
            self.assertIn("no_model_price", notes)
            led.close()

    def test_once_with_probs_locks_and_settles(self):
        from runner import run_once, settle_scores
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "test.db")
            probs_path = self._probs_file(td)
            from runner import load_probabilities
            probs, version = load_probabilities(str(probs_path))
            summary = run_once(db, "mma_mixed_martial_arts", probs=probs,
                               model_version=version,
                               sample_path=str(SAMPLE_ODDS))
            self.assertEqual(summary["picks_locked"], 1)
            led = Ledger(db)
            picks = led.all_picks()
            self.assertEqual(len(picks), 1)
            self.assertEqual(picks[0]["selection"], "Steve Garcia Jr.")
            self.assertEqual(picks[0]["lane"], "fightlab")
            # Confidence must be stamped on runner-locked picks (gap
            # spotted in the 2026-12-24 live run): segment set, score
            # present, and capped at 49 with zero settled segment
            # history behind it.
            self.assertEqual(picks[0]["segment"], "favorite")
            self.assertIsNotNone(picks[0]["confidence"])
            self.assertGreater(picks[0]["confidence"], 0)
            self.assertLessEqual(picks[0]["confidence"], 49)
            # 0.75 prob, capped at 2% of $1000 -> $20 stake.
            self.assertAlmostEqual(picks[0]["stake"], 20.00)
            self.assertGreaterEqual(picks[0]["edge"], 0.04)
            led.close()
            out = settle_scores(db, str(ENGINE_DIR / "scores_fixture.json"))
            self.assertEqual(out["settled"], 1)
            led = Ledger(db)
            bets = led.settled_bets(lane="fightlab")
            self.assertEqual(len(bets), 1)
            self.assertEqual(bets[0]["result"], "win")
            # $20 at decimal 1.7407 -> profit 20 * 0.7407 = 14.81.
            self.assertAlmostEqual(bets[0]["profit"], 14.81, places=2)
            led.close()


class RefreshDataTests(unittest.TestCase):
    """refresh_data.py: overlay import dedupe + merge, base untouched."""

    def _base(self):
        return {
            "fighters": [
                {"name": "Alpha One", "id": "a" * 16, "dob": "1990-01-01",
                 "ht": 72, "wt": 155, "reach": 72, "stance": "Orthodox",
                 "nick": None},
                {"name": "Beta Two", "id": "b" * 16, "dob": "1991-01-01",
                 "ht": 70, "wt": 155, "reach": 70, "stance": "Southpaw",
                 "nick": None},
            ],
            "events": [{"name": "UFC Base", "id": "c" * 16,
                        "date": "2026-12-01", "location": "Las Vegas"}],
            "fights": [{"e": 0, "a": 0, "b": 1, "w": 1, "div": "Lightweight",
                        "method": "Decision", "r": 3, "t": 300, "sec": 900,
                        "n": 3, "id": "d" * 16, "x": [1] * 22,
                        "y": [1] * 22, "detail": "", "ref": ""}],
        }

    def _scores_payload(self):
        return {"data": [
            # Duplicate of the base bout (same pair, same date).
            {"id": "s1", "sport_key": "mma_mixed_martial_arts",
             "commence_time": "2026-12-01T22:00:00Z", "completed": True,
             "home_team": "Alpha One", "away_team": "Beta Two",
             "scores": [{"name": "Alpha One", "score": "1"},
                        {"name": "Beta Two", "score": "0"}]},
            # Genuinely new bout, with a brand-new fighter.
            {"id": "s2", "sport_key": "mma_mixed_martial_arts",
             "commence_time": "2026-12-19T22:00:00Z", "completed": True,
             "home_team": "Gamma Three", "away_team": "Alpha One",
             "scores": [{"name": "Gamma Three", "score": "1"},
                        {"name": "Alpha One", "score": "0"}]},
            # Not final: must be skipped.
            {"id": "s3", "sport_key": "mma_mixed_martial_arts",
             "commence_time": "2026-12-26T22:00:00Z", "completed": False,
             "home_team": "Alpha One", "away_team": "Beta Two",
             "scores": None},
        ]}

    def test_import_dedupe_and_new_fighter(self):
        import refresh_data as rd
        with tempfile.TemporaryDirectory() as td:
            scores = Path(td) / "scores.json"
            scores.write_text(json.dumps(self._scores_payload()))
            base = self._base()
            overlay = rd.empty_overlay()
            s = rd.import_scores(str(scores), base, overlay)
            self.assertEqual(s["added"], 1)
            self.assertEqual(s["skipped_duplicate"], 1)
            self.assertEqual(s["skipped_not_final"], 1)
            self.assertEqual(s["new_fighters"], ["Gamma Three"])
            self.assertEqual(len(base["fights"]), 1)  # base untouched
            bout = overlay["fights"][0]
            self.assertEqual(bout["w"], 1)  # home fighter won
            gamma = next(f for f in overlay["fighters"]
                         if f["name"] == "Gamma Three")
            self.assertIsNone(gamma["dob"])  # minimal tolerated bio
            # Second import of the same payload adds nothing.
            s2 = rd.import_scores(str(scores), base, overlay)
            self.assertEqual(s2["added"], 0)
            self.assertEqual(s2["skipped_duplicate"], 2)

    def test_merge_overlay_bout_appears_base_file_unchanged(self):
        import refresh_data as rd
        with tempfile.TemporaryDirectory() as td:
            base_path = Path(td) / "history.json"
            base_path.write_text(json.dumps(self._base()))
            before = base_path.read_bytes()
            scores = Path(td) / "scores.json"
            scores.write_text(json.dumps(self._scores_payload()))
            base = rd.load_json(base_path)
            overlay = rd.empty_overlay()
            rd.import_scores(str(scores), base, overlay)
            merged_path = Path(td) / "merged.json"
            merged = rd.write_merged(base, overlay, merged_path)
            self.assertEqual(len(merged["fights"]), 2)
            self.assertEqual(merged["overlay_fights_added"], 1)
            names = [f["name"] for f in merged["fighters"]]
            self.assertIn("Gamma Three", names)
            new_bout = merged["fights"][-1]
            self.assertEqual(
                merged["fighters"][new_bout["a"]]["name"], "Gamma Three")
            self.assertEqual(new_bout["w"], 1)
            self.assertEqual(
                merged["events"][new_bout["e"]]["date"], "2026-12-19")
            self.assertEqual(base_path.read_bytes(), before)


class DigestTests(unittest.TestCase):
    def test_digest_smoke_on_fixture_db(self):
        from digest import build_digest, main as digest_main
        from simulator import run_replay
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "test.db")
            run_replay(str(ENGINE_DIR / "fixture_card.json"), db,
                       str(Path(td) / "stream.jsonl"))
            text = build_digest(
                db, "2026-12-21",
                credits_path=str(Path(td) / "no-credits.json"),
                groq_usage_path=str(Path(td) / "no-groq.json"))
            self.assertIn("Settled today: 11", text)
            self.assertIn("+$16.92", text)
            self.assertIn("**fightlab**", text)
            self.assertIn("Gate: RED", text)
            out_dir = Path(td) / "digests"
            rc = digest_main(["--db", db, "--date", "2026-12-21",
                              "--out-dir", str(out_dir)])
            self.assertEqual(rc, 0)
            self.assertTrue((out_dir / "2026-12-21.md").exists())


REPO_DIR = ENGINE_DIR.parent / "ufc-fightlab"


@unittest.skipUnless(shutil.which("node") and
                     (REPO_DIR / "src" / "model.js").exists(),
                     "needs node and the FightLab repo")
class BridgeTests(unittest.TestCase):
    """bridge.mjs: real FightLab model probabilities for the sample."""

    def test_bridge_prices_garcia_vs_rodriguez(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "probs.json"
            proc = subprocess.run(
                ["node", str(ENGINE_DIR / "bridge.mjs"),
                 "--odds", str(SAMPLE_ODDS), "--out", str(out)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(out.read_text())
            self.assertTrue(
                data["model_version"].startswith("fightlab-weights"))
            probs = data["probabilities"]
            # All 8 priced sample events get a real model price.
            self.assertEqual(len(probs), 8)
            pair = probs[GARCIA_EVENT]
            self.assertEqual(set(pair),
                             {"Steve Garcia Jr.", "Yair Rodriguez"})
            self.assertAlmostEqual(sum(pair.values()), 1.0, places=6)
            self.assertTrue(all(0 < p < 1 for p in pair.values()))


@unittest.skipUnless(shutil.which("node") and
                     (REPO_DIR / "src" / "model.js").exists(),
                     "needs node and the FightLab repo")
class RetrainSmokeTests(unittest.TestCase):
    """retrain.py on a small history slice: shape, registry, no writes
    to the champion weights."""

    def _slice(self, td):
        full = json.loads((REPO_DIR / "src" / "history.json").read_text())
        keep_events = {}
        events = []
        for i, e in enumerate(full["events"]):
            if "2023-01-01" <= e["date"] <= "2024-12-31":
                keep_events[i] = len(events)
                events.append(e)
        fights = [dict(f, e=keep_events[f["e"]]) for f in full["fights"]
                  if f["e"] in keep_events]
        path = Path(td) / "slice.json"
        path.write_text(json.dumps({"fighters": full["fighters"],
                                    "events": events, "fights": fights}))
        return path

    def test_retrain_smoke_small_slice(self):
        from retrain import run_retrain
        weights_path = REPO_DIR / "src" / "weights.json"
        before = weights_path.read_bytes()
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "weights_challenger.json"
            registry = Path(td) / "registry.json"
            summary = run_retrain(
                repo=REPO_DIR, history=self._slice(td), out=out,
                registry=registry, dump_path=Path(td) / "dump.json",
                max_iter=300, log=lambda *a: None)
            payload = json.loads(out.read_text())
            self.assertEqual(len(payload["win"]), 24)
            self.assertEqual(len(payload["method"]), 3)
            self.assertTrue(all(len(c) == 19 for c in payload["method"]))
            self.assertGreater(payload["stats"]["total"]["n"], 0)
            self.assertGreater(summary["trained"], 0)
            reg = json.loads(registry.read_text())
            self.assertEqual(reg["challenger"]["version"],
                             summary["version"])
            self.assertEqual(reg["challenger"]["status"], "shadow")
            self.assertIsNotNone(reg["champion"])  # seeded, not replaced
        self.assertEqual(weights_path.read_bytes(), before)


def _train_row(rid, date, a, b, model_p, odds_a, odds_b, winner_side,
               dk=False):
    return {"id": rid, "date": date, "event": "Test Event", "a": a,
            "b": b, "rounds": 3, "div": "Lightweight",
            "winner_side": winner_side,
            "winner": a if winner_side == "a" else b,
            "model_p": model_p, "odds_a": odds_a, "odds_b": odds_b,
            "dk": dk}


class TrainingTests(unittest.TestCase):
    """training.py: isolation from production, segment-stat shape."""

    def _rows(self):
        # 3 favourite bets (model 0.75 vs de-vigged ~0.58 at -150/+130),
        # 3 underdog bets (model 0.45 on the +170 side vs ~0.36 market),
        # 1 no-edge row (model == de-vigged market), 1 pre-period row
        # with a huge fake edge that must be excluded, never bet on.
        rows = []
        for i in range(3):
            rows.append(_train_row(
                f"fav{i}", f"2024-0{i + 1}-15", f"Fav A{i}", f"Fav B{i}",
                0.75, -150, 130, "a"))
            rows.append(_train_row(
                f"dog{i}", f"2024-0{i + 1}-20", f"Dog A{i}", f"Dog B{i}",
                0.55, -200, 170, "b"))
        rows.append(_train_row(
            "noedge", "2024-07-01", "Even A", "Even B",
            0.5797, -150, 130, "a"))
        rows.append(_train_row(
            "preperiod", "2023-06-01", "Old A", "Old B",
            0.95, -150, 130, "a"))
        return rows

    def test_training_isolated_from_production_and_refuses_engine_db(self):
        with tempfile.TemporaryDirectory() as td:
            prod = Path(td) / "prod.db"
            led = Ledger(prod)
            self.assertEqual(led.all_picks(), [])
            led.close()
            train_db = Path(td) / "training.db"
            report = run_training(self._rows(), train_db,
                                  log=lambda *a: None)
            # Training rows landed in the training ledger only.
            led = Ledger(train_db)
            picks = led.all_picks()
            self.assertEqual(len(picks), 6)
            self.assertTrue(all(p["bet_status"] == "settled"
                                for p in picks))
            self.assertTrue(all(p["segment"] in ("favorite", "underdog")
                                for p in picks))
            self.assertTrue(all(p["confidence"] is not None
                                for p in picks))
            led.close()
            led = Ledger(prod)
            self.assertEqual(led.all_picks(), [])
            led.close()
            # The production filename itself is refused outright.
            with self.assertRaises(ValueError):
                run_training(self._rows(), Path(td) / "engine.db",
                             log=lambda *a: None)
            self.assertFalse((Path(td) / "engine.db").exists())
            # Pre-period row was counted as excluded, never bet on.
            self.assertEqual(report["coverage"]["excluded_pre_period"], 1)
            self.assertEqual(report["bets"]["locked"], 6)
            self.assertEqual(report["bets"]["skipped_no_edge"], 1)
            # No closing prices in the record: CLV is null, not zero.
            self.assertIsNone(report["bets"]["clv"])

    def test_segment_stats_shape_matches_confidence_inputs(self):
        with tempfile.TemporaryDirectory() as td:
            report = run_training(self._rows(), Path(td) / "training.db",
                                  log=lambda *a: None)
            segs = report["segments"]
            self.assertEqual(set(segs), {"favorite", "underdog"})
            for name, s in segs.items():
                self.assertIsInstance(s["n"], int)
                self.assertTrue(s["cal_error"] is None or
                                isinstance(s["cal_error"], float))
                # Feed the stats straight into confidence.py, the way
                # runner._segment_history's output is consumed.
                out = confidence_score(
                    calibrated_prob=0.62, edge=0.08,
                    segment_cal_error=s["cal_error"], segment_n=s["n"],
                    lane_recent_clv=None, data_completeness=1.0,
                    freshness_minutes=0.0)
                self.assertIn("score", out)
                # Synthetic segments have n=3 < 30, so the hard cap
                # must engage: confidence can never exceed 49 on them.
                self.assertTrue(out["capped"])
                self.assertLessEqual(out["score"], 49)
            self.assertEqual(segs["favorite"]["n"], 3)
            self.assertEqual(segs["underdog"]["n"], 3)
            # Learning curve: increasing checkpoints, both metrics.
            curve = report["learning_curve"]
            self.assertTrue(curve)
            self.assertEqual(curve[-1]["after_bets"], 6)
            self.assertTrue(all("brier" in pt and
                                "calibration_error" in pt for pt in curve))


@unittest.skipUnless(shutil.which("node") and
                     (REPO_DIR / "src" / "model.js").exists(),
                     "needs node and the FightLab repo")
class TrainingDumpNoLeakageTests(unittest.TestCase):
    """training_dump.mjs: a fight's price never uses later data.

    Proof by truncation: dump the full history, then dump a history
    with every fight from 2025-01-01 onward REMOVED. Every price in
    the truncated dump must be identical to the full dump's price for
    the same fight — future fights cannot change a past price.
    """

    CUTOFF = "2025-01-01"

    def _full_history(self):
        merged = ENGINE_DIR / "data" / "history_merged.json"
        return merged if merged.exists() else REPO_DIR / "src" / "history.json"

    def _truncated(self, td):
        full = json.loads(self._full_history().read_text())
        keep = {}
        events = []
        for i, e in enumerate(full["events"]):
            if e["date"] < self.CUTOFF:
                keep[i] = len(events)
                events.append(e)
        fights = [dict(f, e=keep[f["e"]]) for f in full["fights"]
                  if f["e"] in keep]
        path = Path(td) / "truncated.json"
        path.write_text(json.dumps({"fighters": full["fighters"],
                                    "events": events, "fights": fights}))
        return path

    def _dump(self, td, history, name):
        out = Path(td) / name
        proc = subprocess.run(
            ["node", str(ENGINE_DIR / "training_dump.mjs"),
             "--history", str(history), "--out", str(out)],
            capture_output=True, text=True, timeout=300)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(out.read_text())

    def test_future_fights_cannot_change_past_prices(self):
        with tempfile.TemporaryDirectory() as td:
            full = self._dump(td, self._full_history(), "full.json")
            trunc = self._dump(td, self._truncated(td), "trunc.json")
            full_by_id = {r["id"]: r for r in full["rows"]}
            self.assertGreater(len(trunc["rows"]), 100)
            self.assertLess(len(trunc["rows"]), len(full["rows"]))
            for r in trunc["rows"]:
                self.assertLess(r["date"], self.CUTOFF)
                self.assertIn(r["id"], full_by_id)
                self.assertAlmostEqual(r["model_p"],
                                       full_by_id[r["id"]]["model_p"],
                                       places=9)
            # And the truncated dump covers exactly the full dump's
            # pre-cutoff rows — nothing earlier was lost either.
            pre = [r for r in full["rows"] if r["date"] < self.CUTOFF]
            self.assertEqual(len(pre), len(trunc["rows"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
