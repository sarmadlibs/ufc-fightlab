"""Test suite for the paper engine. Stdlib unittest only.

Run:  python3 run_tests.py
Covers: money math, ledger immutability, scoring math on a hand-checkable
mini dataset, confidence hard caps, no-leakage in relearn (walk-forward
Platt + promotion guard), and Monte Carlo sanity.
"""
import json
import sqlite3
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
