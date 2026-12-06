"""Live event bus (for the web page) and token / cost / limit tracker."""

import asyncio
import os
import time
from datetime import datetime

import crm_db


class EventBus:
    """Fan-out of events to open browser pages (Server-Sent Events).

    Events that carry a client_id (transcript, tools, guardrail of one call) go only to the page
    (browser tab) that placed that call. Events without client_id (activity_changed, usage) go to all.
    """

    def __init__(self):
        self._subscribers: dict[asyncio.Queue, str | None] = {}

    def subscribe(self, client_id: str | None = None) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self._subscribers[q] = client_id
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subscribers.pop(q, None)

    def publish(self, event: dict) -> None:
        event.setdefault("ts", time.time())
        owner = event.get("client_id")
        for q, client in list(self._subscribers.items()):
            if owner and client != owner:
                continue
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass


bus = EventBus()


def emit(call: dict, event: dict) -> None:
    """Publish an event that belongs to one call: only the browser tab that placed it receives it."""
    event["call_id"] = call.get("id")
    event["client_id"] = call.get("client_id")
    bus.publish(event)


def _f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


class UsageTracker:
    """Turns Gemini usage reports into tokens, estimated cost, and limit gauges."""

    def __init__(self):
        self.active_calls: set[int] = set()
        self.client_last_call: dict[str, int] = {}   # browser tab -> its latest call id

    @property
    def prices(self) -> dict:
        # USD per 1 million tokens. Defaults are estimates for Gemini live models: check
        # https://ai.google.dev/gemini-api/docs/pricing and edit .env to match.
        return {
            "input_text": _f("PRICE_INPUT_TEXT_PER_M", 0.50),
            "input_audio": _f("PRICE_INPUT_AUDIO_PER_M", 3.00),
            "output_text": _f("PRICE_OUTPUT_TEXT_PER_M", 2.00),
            "output_audio": _f("PRICE_OUTPUT_AUDIO_PER_M", 12.00),
        }

    def cost_usd(self, prompt: int, completion: int, in_audio: int, out_audio: int) -> float:
        p = self.prices
        in_text = max(prompt - in_audio, 0)
        out_text = max(completion - out_audio, 0)
        return (in_text * p["input_text"] + in_audio * p["input_audio"]
                + out_text * p["output_text"] + out_audio * p["output_audio"]) / 1_000_000

    def record(self, call_id: int | None, usage) -> None:
        prompt = usage.prompt_tokens or 0
        completion = usage.completion_tokens or 0
        in_audio = usage.input_audio_tokens or 0
        out_audio = usage.output_audio_tokens or 0
        cost = self.cost_usd(prompt, completion, in_audio, out_audio)
        crm_db.record_usage(call_id, time.time(), prompt, completion, in_audio, out_audio, cost)
        bus.publish({"type": "usage"})  # pages re-fetch /api/usage?client=... for their own call

    def snapshot(self, client_id: str | None = None) -> dict:
        now = time.time()
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        month = datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp()
        call_id = self.client_last_call.get(client_id) if client_id else None
        minute = crm_db.usage_totals(now - 60)
        tpm_limit = int(_f("TPM_LIMIT", 65000))
        budget = _f("MONTHLY_BUDGET_USD", 10.0)
        month_totals = crm_db.usage_totals(month)
        return {
            "model": os.getenv("GEMINI_LIVE_MODEL", "") or "pipecat default",
            "tier_note": os.getenv("BILLING_TIER", "free"),
            "usd_to_bdt": _f("USD_TO_BDT", 122.0),
            "prices_per_million": self.prices,
            "active_calls": len(self.active_calls),
            "this_call": crm_db.usage_totals(0, call_id) if call_id else None,
            "today": crm_db.usage_totals(today),
            "month": month_totals,
            "limits": {
                "tpm_limit": tpm_limit,
                "tpm_used_last_60s": minute["prompt"],
                "tpm_pct": round(100 * minute["prompt"] / tpm_limit, 1) if tpm_limit else 0,
                "rpm_limit": os.getenv("RPM_LIMIT", "Unlimited"),
                "rpd_limit": os.getenv("RPD_LIMIT", "Unlimited"),
                "monthly_budget_usd": budget,
                "budget_pct": round(100 * month_totals["cost_usd"] / budget, 1) if budget else 0,
            },
        }


tracker = UsageTracker()
