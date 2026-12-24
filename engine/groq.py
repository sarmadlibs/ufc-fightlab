"""Groq adapter — OPTIONAL enrichment layer, ON by default in settings.

Verified live against Sarmad's Groq account (2026-12-24): the account can
call ONLY these chat models, and the routing below uses exactly them:

  RESEARCH_MODEL    openai/gpt-oss-20b   research / feature extraction:
                                         news, injuries, weigh-ins ->
                                         structured JSON features.
                                         Default workhorse; runs on every
                                         scanned matchup.
  REASONING_MODEL   openai/gpt-oss-120b  deep reasoning: Chip challenger
                                         lane picks, pick explanations,
                                         daily recap. Expensive, so ONLY
                                         on picks that already passed the
                                         edge filter — never every matchup.
  CROSSCHECK_MODEL  qwen/qwen3.6-27b     OPTIONAL second opinion, OFF by
                                         default (settings toggle). It is
                                         the expensive output model
                                         ($0.60/$3.00 per 1M), so v1 runs
                                         without it. If enabled, strong
                                         disagreement lowers the pick's
                                         confidence (see
                                         confidence.disagreement_penalty)
                                         and marks the pick in the feed.

  NOT USED: allam-2-7b (Arabic dialect model, irrelevant here), and the
  account's whisper / prompt-guard / orpheus models (not chat models).

Hard rules:
  - The API key comes from the GROQ_API_KEY environment variable (loaded
    server-side from a local .env, see server.py). It is NEVER in this
    repo, never committed, never sent to the frontend.
  - Core statistical picks NEVER depend on an LLM call succeeding. Every
    public function here returns None on failure instead of raising; the
    caller lowers that pick's data-completeness and carries on.
  - Every call is counted (per day, per role) with a rough cost estimate
    in groq-usage.json, surfaced in the dashboard health panel so spend
    is always visible. If Groq is off or down, the engine runs at $0.
"""
from __future__ import annotations

import json
import os
import urllib.request
from datetime import date
from pathlib import Path

RESEARCH_MODEL = "openai/gpt-oss-20b"
REASONING_MODEL = "openai/gpt-oss-120b"
CROSSCHECK_MODEL = "qwen/qwen3.6-27b"
MODELS_NOT_USED = ("allam-2-7b",)  # Arabic dialect model — irrelevant
API_URL = "https://api.groq.com/openai/v1/chat/completions"

# ROUGH per-1M-token prices (USD, input/output) for the cost estimate.
# These are estimates for visibility, not billing figures — update here
# if Groq pricing changes. The estimate lands within cents per card.
PRICING_PER_1M = {
    RESEARCH_MODEL: (0.075, 0.30),
    REASONING_MODEL: (0.15, 0.60),
    CROSSCHECK_MODEL: (0.60, 3.00),  # expensive output — optional, off
}
DEFAULT_MONTHLY_CAP_USD = 10.00  # hard AI budget guard, see chat()
DEFAULT_USAGE_PATH = Path(__file__).parent / "groq-usage.json"


class GroqUnavailable(Exception):
    """Raised internally; public helpers convert it to a None return."""


def _default_transport(url, headers, payload, timeout):
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **headers},
        method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


class GroqClient:
    """Thin Groq chat client with per-day usage/cost accounting.

    transport is injectable for tests: a callable
    (url, headers, payload, timeout) -> parsed JSON response dict.
    """

    def __init__(self, api_key=None, transport=None, usage_path=None,
                 timeout=15, monthly_cap_usd=DEFAULT_MONTHLY_CAP_USD):
        self.api_key = api_key or os.environ.get("GROQ_API_KEY")
        self.transport = transport or _default_transport
        self.usage_path = Path(usage_path or DEFAULT_USAGE_PATH)
        self.timeout = timeout
        self.monthly_cap_usd = monthly_cap_usd

    @property
    def has_key(self):
        return bool(self.api_key)

    # -- usage accounting ---------------------------------------------------
    def _record(self, role, model, usage, ok):
        today = date.today().isoformat()
        data = {}
        if self.usage_path.exists():
            try:
                data = json.loads(self.usage_path.read_text())
            except json.JSONDecodeError:
                data = {}
        day = data.setdefault(today, {"calls": 0, "failures": 0,
                                      "by_role": {}, "est_cost_usd": 0.0,
                                      "last_status": None})
        day["calls"] += 1
        day["by_role"][role] = day["by_role"].get(role, 0) + 1
        if not ok:
            day["failures"] += 1
        day["last_status"] = "ok" if ok else "error"
        if usage:
            pin, pout = PRICING_PER_1M.get(model, (0.15, 0.60))
            day["est_cost_usd"] = round(
                day["est_cost_usd"]
                + usage.get("prompt_tokens", 0) / 1e6 * pin
                + usage.get("completion_tokens", 0) / 1e6 * pout, 6)
        self.usage_path.write_text(json.dumps(data, indent=2))

    def usage_today(self):
        if self.usage_path.exists():
            try:
                data = json.loads(self.usage_path.read_text())
                return data.get(date.today().isoformat(),
                                {"calls": 0, "failures": 0,
                                 "est_cost_usd": 0.0, "last_status": None})
            except json.JSONDecodeError:
                pass
        return {"calls": 0, "failures": 0, "est_cost_usd": 0.0,
                "last_status": None}

    def usage_month(self):
        """Estimated spend in the current calendar month (all roles)."""
        total = 0.0
        if self.usage_path.exists():
            try:
                data = json.loads(self.usage_path.read_text())
                prefix = date.today().isoformat()[:7]  # YYYY-MM
                total = sum(v.get("est_cost_usd", 0.0)
                            for k, v in data.items() if k.startswith(prefix))
            except json.JSONDecodeError:
                pass
        return round(total, 6)

    def cap_reached(self):
        return self.usage_month() >= self.monthly_cap_usd

    # -- core call ------------------------------------------------------------
    def chat(self, role, model, system, user, json_mode=False):
        """One chat call. Raises GroqUnavailable on any failure; callers
        that must not fail should use the safe_* helpers below."""
        if not self.has_key:
            raise GroqUnavailable("GROQ_API_KEY is not set")
        if self.cap_reached():
            # Hard budget guard: at the monthly cap, Groq pauses. The
            # engine keeps paper trading; only the AI layer stops.
            raise GroqUnavailable("monthly AI budget cap reached")
        payload = {"model": model,
                   "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": user}],
                   "temperature": 0.1}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            resp = self.transport(
                API_URL, {"Authorization": f"Bearer {self.api_key}"},
                payload, self.timeout)
            text = resp["choices"][0]["message"]["content"]
        except Exception as e:  # noqa: BLE001 — any failure = unavailable
            self._record(role, model, None, ok=False)
            raise GroqUnavailable(str(e)) from e
        self._record(role, model, resp.get("usage"), ok=True)
        return text

    # -- routed helpers (never raise) -----------------------------------------
    def research_features(self, matchup_summary):
        """gpt-oss-20b: news/injury/weigh-in scan -> structured JSON
        features dict, or None if Groq is unavailable."""
        try:
            text = self.chat(
                "research", RESEARCH_MODEL,
                "You extract structured pre-fight features. Reply with a "
                "JSON object only: {injuries: [], weigh_in: "
                "'ok|missed|unknown', short_notice: bool, notes: ''}.",
                matchup_summary, json_mode=True)
            return json.loads(text)
        except (GroqUnavailable, json.JSONDecodeError):
            return None

    def deep_reasoning(self, pick_context):
        """gpt-oss-120b: explanation / challenger reasoning for a pick
        that ALREADY passed the edge filter. Text, or None."""
        try:
            return self.chat(
                "reasoning", REASONING_MODEL,
                "You are the challenger lane's analyst. Give a short, "
                "plain-English explanation of this paper pick, including "
                "the main risk. No hype, no certainty you do not have.",
                pick_context)
        except GroqUnavailable:
            return None

    def crosscheck_prob(self, pick_context):
        """qwen3.6-27b: independent probability for the same selection.
        Returns a float in (0,1), or None if unavailable/unparseable."""
        try:
            text = self.chat(
                "crosscheck", CROSSCHECK_MODEL,
                "Reply with a JSON object only: {prob: <your independent "
                "probability, 0 to 1, that the named selection wins>}.",
                pick_context, json_mode=True)
            prob = float(json.loads(text)["prob"])
            return prob if 0.0 < prob < 1.0 else None
        except (GroqUnavailable, json.JSONDecodeError, KeyError,
                TypeError, ValueError):
            return None


def enrich_pick(client, *, matchup_summary, pick_context,
                crosscheck_enabled=False):
    """Groq enrichment for one edge-filtered pick. NEVER raises.

    v1 keeps this to TWO jobs: gpt-oss-20b feature extraction and
    gpt-oss-120b explanation. The qwen cross-check runs ONLY when
    crosscheck_enabled is set (optional setting, off by default).

    Returns {features, explanation, crosscheck_prob, groq_ok,
    data_completeness}. On any Groq failure the caller still has its
    statistical pick — it just gets data_completeness 0.6 instead of 1.0
    (which lowers the confidence score's data-quality component) and
    groq_ok False so the dashboard can show Groq: DOWN.
    """
    out = {"features": None, "explanation": None, "crosscheck_prob": None,
           "groq_ok": True, "data_completeness": 1.0}
    out["features"] = client.research_features(matchup_summary)
    if out["features"] is None:
        out["groq_ok"] = False
        out["data_completeness"] = 0.6
        return out
    out["explanation"] = client.deep_reasoning(pick_context)
    if crosscheck_enabled:
        out["crosscheck_prob"] = client.crosscheck_prob(pick_context)
    if out["explanation"] is None:
        out["groq_ok"] = False
        out["data_completeness"] = 0.85
    return out


def groq_status(client, enabled):
    """Plain-words Groq health for the dashboard health panel."""
    today = client.usage_today()
    base = {"enabled": enabled, "calls_today": today["calls"],
            "failures_today": today["failures"],
            "est_cost_today_usd": today["est_cost_usd"],
            "est_cost_month_usd": client.usage_month(),
            "monthly_cap_usd": client.monthly_cap_usd}
    if not enabled:
        return {**base, "status": "OFF",
                "plain": "Groq: OFF — engine running without it ($0)"}
    if client.cap_reached():
        return {**base, "status": "PAUSED",
                "plain": "AI paused: monthly cap"}
    if not client.has_key:
        return {**base, "status": "DOWN",
                "plain": "Groq: DOWN — no API key found in .env"}
    if today.get("last_status") == "error":
        return {**base, "status": "DOWN",
                "plain": "Groq: DOWN — last call failed, picks continue "
                         "without it"}
    return {**base, "status": "ON",
            "plain": "Groq: ON"}
