"""Guardrail: catch the agent claiming an action (ticket, SMS, order, callback, engineer visit)
that no tool actually performed, make it do the action for real, and flag it for review.

Why: in tests the model sometimes said "your ticket number is DMG-98765" or "I've sent the
SMS" without calling any tool. Prompt rules reduced this but did not eliminate it.
"""

import asyncio
import re
import time

from loguru import logger

import crm_db
from tracker import bus, emit

# Sentence ends: Bangla dari, ?, !, ., newline
_SENT_SPLIT = re.compile(r"(?<=[।?!.\n])\s*")

# Sentences that are offers/questions, not claims ("চাইলে আমি SMS করে দিতে পারি?")
_OFFER = re.compile(
    r"চাইলে|পারি\b|পারব|পারবো|দেব কি|দিব কি|দেবো কি|করব কি|করবো কি|পাঠাব কি|পাঠাবো কি|চান\b|চাইছেন|"
    r"would you|shall i|can i|do you want|if you|\?$", re.IGNORECASE)

# action -> (claim regex, tools that back the claim, wording for the correction)
ACTIONS = {
    "ticket": (
        re.compile(r"(টিকিট|টিকেট|ticket|কমপ্লেইন|কমপ্লেন|অভিযোগ)[^।?!]*?(তৈরি|নথিভুক্ত|রেজিস্টার|করা হয়েছে|করেছি|করছি|"
                   r"নম্বর|নাম্বার|created|logged|raised|registered|number)", re.IGNORECASE),
        {"create_ticket", "transfer_to_human"}, "create_ticket", "created a ticket / gave a ticket number", "ticket number"),
    "sms": (
        re.compile(r"((এসএমএস|SMS|মেসেজ|ম্যাসেজ|message)[^।?!]*?(পাঠিয়ে দি|পাঠিয়েছি|পাঠানো হয়েছে|পাঠাচ্ছি|করে দি|করে দিয়েছি|sent|sending))|"
                   r"((মোবাইলে|ফোনে|নম্বরে|নাম্বারে)[^।?!]*?(পাঠিয়ে দি|পাঠিয়েছি|পাঠানো হয়েছে|পাঠাচ্ছি))", re.IGNORECASE),
        {"send_sms"}, "send_sms", "sent an SMS", "confirmation"),
    "order": (
        re.compile(r"(নতুন অর্ডার|অর্ডারটি|অর্ডার|order)[^।?!]*?(নিয়েছি|নেওয়া হয়েছে|প্লেস করা|প্লেস করেছি|গ্রহণ করা হয়েছে|তৈরি করা হয়েছে|"
                   r"তৈরি করেছি|placed|created)", re.IGNORECASE),
        {"confirm_order"}, "confirm_order", "placed an order", "order ID"),
    "callback": (
        re.compile(r"(কল ?ব্যাকের ব্যবস্থা|কলব্যাক|callback|call back)[^।?!]*?(করেছি|করা হয়েছে|করে দিচ্ছি|করছি|বুক|শিডিউল|arranged|scheduled|booked)|"
                   r"(কলের ব্যবস্থা|ফোনের ব্যবস্থা)[^।?!]*?(করেছি|করা হয়েছে|করে দিচ্ছি|করছি)", re.IGNORECASE),
        {"schedule_callback", "transfer_to_human", "create_ticket"}, "schedule_callback", "arranged a callback", "callback reference"),
    "site_visit": (
        re.compile(r"(ইঞ্জিনিয়ার|engineer|সাইট ভিজিট|site visit)[^।?!]*?(বুক করেছি|বুক করা হয়েছে|ব্যবস্থা করেছি|ব্যবস্থা করা হয়েছে|ব্যবস্থা করে দিচ্ছি|"
                   r"শিডিউল|booked|scheduled|arranged)", re.IGNORECASE),
        {"request_site_visit"}, "request_site_visit", "booked an engineer visit", "visit request number"),
}

BACKING_WINDOW_BEFORE = 60   # a matching tool call in the last 60 s backs the claim
GRACE_AFTER = 5              # ...or one that happens within 5 s after the sentence
VERIFY_AFTER_NUDGE = 25      # seconds to wait for the corrected tool call


def find_claims(text: str) -> list[tuple[str, str]]:
    """Return [(action, sentence)] for completed-action claims in agent speech."""
    out = []
    for sentence in _SENT_SPLIT.split(text):
        s = sentence.strip()
        if not s or _OFFER.search(s):
            continue
        for action, (rx, *_rest) in ACTIONS.items():
            if rx.search(s):
                out.append((action, s))
                break
    return out


class Guardrail:
    """One per call. Fed with finished agent speech segments and tool-call events."""

    def __init__(self, call: dict, nudge):
        self.call = call
        self.nudge = nudge                     # async fn(text) -> injects a developer message
        self.tool_log: list[tuple[str, float]] = []
        self.nudged: set[str] = set()
        self.tasks: set[asyncio.Task] = set()

    def on_tool(self, name: str) -> None:
        self.tool_log.append((name, time.time()))

    def _backed(self, tools: set[str], since: float, until: float) -> bool:
        return any(n in tools and since <= t <= until for n, t in self.tool_log)

    def on_agent_segment(self, text: str) -> None:
        now = time.time()
        for action, sentence in find_claims(text):
            t = asyncio.create_task(self._check(action, sentence, now))
            self.tasks.add(t)
            t.add_done_callback(self.tasks.discard)

    async def _check(self, action: str, sentence: str, ts: float) -> None:
        _rx, tools, tool, label, what = ACTIONS[action]
        await asyncio.sleep(GRACE_AFTER)
        if self._backed(tools, ts - BACKING_WINDOW_BEFORE, time.time()):
            return
        call_id = self.call.get("id")
        flag_id = crm_db.create_guardrail_flag(call_id, action, sentence, "checking")
        logger.warning(f"[guardrail] unbacked '{action}' claim: {sentence}")
        if action in self.nudged:
            crm_db.update_guardrail_flag(flag_id, "needs_review", "repeat claim after a correction")
            emit(self.call, {"type": "guardrail", "action": action, "sentence": sentence, "status": "needs_review"})
            bus.publish({"type": "activity_changed"})
            return
        self.nudged.add(action)
        emit(self.call, {"type": "guardrail", "action": action, "sentence": sentence, "status": "checking"})
        bus.publish({"type": "activity_changed"})
        if action == "order":
            msg = ("SYSTEM CHECK (not from the caller; never mention it): you told the caller the order is placed, but it is NOT "
                   "confirmed or sent. Tell the caller it is not final yet, read back product, bags, address and date, ask for a "
                   "clear yes, and only then call confirm_order (use place_order first if no draft exists).")
        else:
            msg = (f"SYSTEM CHECK (not from the caller; never mention it): you just told the caller you {label}, but the {tool} "
                   f"tool was NOT called, so nothing was actually done. Call {tool} now with the details already given in this "
                   f"call, then tell the caller the real {what} it returns. If you said a number earlier, politely correct it.")
        await self.nudge(msg)
        nudged_at = time.time()
        await asyncio.sleep(VERIFY_AFTER_NUDGE)
        fixed = self._backed(tools, nudged_at, time.time())
        status = "auto_fixed" if fixed else "needs_review"
        crm_db.update_guardrail_flag(flag_id, status, f"{tool} {'called' if fixed else 'still not called'} after correction")
        logger.info(f"[guardrail] '{action}' -> {status}")
        emit(self.call, {"type": "guardrail", "action": action, "sentence": sentence, "status": status})
        bus.publish({"type": "activity_changed"})

    def close(self) -> None:
        for t in list(self.tasks):
            t.cancel()
        if self.call.get("id") is not None:
            crm_db.close_checking_flags(self.call["id"])
