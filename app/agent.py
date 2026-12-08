"""Anwar Cement AI call-centre agent (Gemini Live, Bangla / Banglish / English).

One call = one pipeline:  browser mic -> Gemini Live (listen + think + tools + speak) -> browser speaker.
Every transcript line, tool call and token report is published to the web page via tracker.bus.
"""

import json
import os
from datetime import datetime
from pathlib import Path

from loguru import logger

from pipecat.adapters.llm.schemas.function_schema import FunctionSchema
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema
from pipecat.frames.frames import (
    LLMMessagesAppendFrame,
    LLMRunFrame,
    MetricsFrame,
    TranscriptionFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    TTSTextFrame,
)
from pipecat.metrics.metrics import LLMUsageMetricsData
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker, ProcessorUnusablePolicy
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import LLMContextAggregatorPair
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from google.genai.types import EndSensitivity, StartSensitivity
from pipecat.services.google.gemini_live.llm import ContextWindowCompressionParams, GeminiLiveLLMService, GeminiVADParams
from pipecat.services.llm_service import FunctionCallParams
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.transports.websocket.fastapi import FastAPIWebsocketParams, FastAPIWebsocketTransport

import wsaudio
from pipecat.workers.runner import WorkerRunner

import crm_db
import estimator
from guardrail import Guardrail
from tracker import bus, emit, tracker

# Live calls by call id -> {"say": async fn(text), "guard": Guardrail}. Used by /api/say and tests.
ACTIVE_CALLS: dict[int, dict] = {}

APP_DIR = Path(__file__).resolve().parent
KNOWLEDGE = (APP_DIR / "knowledge.md").read_text(encoding="utf-8")

# ---------------------------------------------------------------- knowledge base as a tool
# Optimization 1: instead of putting the whole knowledge base (~2,500 tokens) into the
# instructions, which Gemini re-reads on EVERY turn, keep only the essentials inline and let
# the agent fetch a section with lookup_policy when it needs it.

KB_TOPICS = {  # slug -> heading prefix in knowledge.md
    "company": "Company", "products": "Products", "genuine_check": "Genuine",
    "technical": "Technical guidance", "ordering_delivery": "Ordering", "payments_credit": "Payments",
    "complaints": "Complaints", "site_visits": "Technical support", "dealership": "Becoming a dealer",
    "project_sales": "Project sales", "other": "Other",
}


def _kb_sections() -> dict[str, str]:
    sections, current, buf = {}, None, []
    for line in KNOWLEDGE.splitlines():
        if line.startswith("## "):
            if current:
                sections[current] = "\n".join(buf).strip()
            title = line[3:].strip()
            current = next((slug for slug, pre in KB_TOPICS.items() if title.startswith(pre)), None)
            buf = [line]
        elif current:
            buf.append(line)
    if current:
        sections[current] = "\n".join(buf).strip()
    return sections


KB_SECTIONS = _kb_sections()

KB_ESSENTIALS = """
- Human agents Sat-Thu 9 AM-8 PM (AI 24/7). Departments for callbacks: Sales, Dealer Accounts, Logistics, Technical Support, Quality, Project Sales, Dealership Development, HR.
- Products: Anwar Cement PCC (CEM II/B-M 42.5N, 50 kg) for all general house construction; Anwar Cement OPC (CEM I 52.5N, 50 kg) for high-rise/high early strength; bulk PCC for ready-mix/projects.
- Individuals buy from dealers (find_dealers). Direct orders only for registered dealers/retailers/projects, minimum 100 bags, truck up to 600 bags.
- Never pay cash to drivers or to personal bKash/Nagad numbers: possible fraud -> high-priority ticket.
- Escalate (transfer_to_human): caller asks for a human, very angry, legal threat, fraud, dispute > 50,000 BDT, or not covered by the policies.
- Most-asked facts (answer directly, no lookup needed):
  * PCC suits every part of a normal house; OPC for high-rise columns/RCC frames or when the engineer specifies. Use within 90 days of manufacturing date.
  * Mix: slab/beam/column 1:1.5:3; foundation and floor 1:2:4; brick work 1:4 (5") or 1:6 (10"); plaster 1:4 outside, 1:6 inside. Water-cement ratio ~0.45-0.50. (For how many bags: always estimate_cement.)
  * Curing: at least 14 days for PCC (7 for OPC), slabs 21-28 days best; start 12-24 h after casting. Slab props stay 14 days.
  * Storage: dry room, on pallets 15 cm above floor, 30 cm from walls, max 10 bags high, first-in-first-out. Hard lumps = don't use for structure.
  * Delivery: Dhaka zone 1-2 days, other districts 2-4 days after confirmation. Challan + VAT invoice (Mushak 6.3) with every delivery.
  * Payments: bank deposit/BEFTN/RTGS with dealer code as reference; verified within 24 working hours.
  * Complaints: torn bags/short weight/quality -> ticket; replacement after verification in 3-5 working days; quality complaints get a free engineer visit.
  * Dealership: trade licence, TIN, BIN, bank solvency, NID, dry godown (1,000+ bags), security deposit -> callback from Dealership Development.
""".strip()

KB_TOPIC_HELP = (
    "products (types, uses, shelf life) | genuine_check (fake/short-weight bags) | technical (mix ratios, water, curing, "
    "formwork removal, storage, lumps, weather) | ordering_delivery (lead times, trucks, statuses, challan/VAT invoice, "
    "cancellation) | payments_credit (payment methods, verification, credit limit, statements) | complaints (what to "
    "collect per complaint type, replacement times) | site_visits (free engineer visits) | dealership (requirements to "
    "become a dealer) | project_sales (big projects, bulk) | company (hotline, hours) | other (jobs, other Anwar Group "
    "products, escalation rules)"
)


def kb_mode() -> str:
    return os.getenv("KB_MODE", "tool").strip().lower()  # "tool" (optimized) or "inline" (original)


def compression_trigger() -> int:
    try:
        return int(os.getenv("CONTEXT_COMPRESSION_TRIGGER", "12000"))  # 0 = off
    except ValueError:
        return 12000


def vad_params() -> GeminiVADParams:
    """Turn-taking. Gemini's defaults end the caller's turn on short pauses, which cuts off
    Bangla speakers who pause mid-sentence. Wait for a longer silence before answering."""
    def _int(name, default):
        try:
            return int(os.getenv(name, default))
        except ValueError:
            return default
    end = os.getenv("VAD_END_SENSITIVITY", "low").lower()
    start = os.getenv("VAD_START_SENSITIVITY", "high").lower()
    return GeminiVADParams(
        end_sensitivity=EndSensitivity.END_SENSITIVITY_LOW if end == "low" else EndSensitivity.END_SENSITIVITY_HIGH,
        start_sensitivity=StartSensitivity.START_SENSITIVITY_HIGH if start == "high" else StartSensitivity.START_SENSITIVITY_LOW,
        silence_duration_ms=_int("VAD_SILENCE_MS", 1000),
        prefix_padding_ms=_int("VAD_PREFIX_MS", 300),
    )


def sliding_window_target() -> int:
    """Tokens kept after trimming (instructions + most recent conversation). Gemini's default is
    trigger/2, which with our ~3.5K-token instructions keeps almost no conversation."""
    try:
        return int(os.getenv("SLIDING_WINDOW_TARGET", "8000"))
    except ValueError:
        return 8000


# Pipecat only exposes trigger_tokens; it builds SlidingWindow() with Gemini's default target.
# Swap in a factory that sets target_tokens (Pipecat looks the name up in its module at call time).
import pipecat.services.google.gemini_live.llm as _gemini_live_module  # noqa: E402
from google.genai.types import SlidingWindow as _SlidingWindow  # noqa: E402

_gemini_live_module.SlidingWindow = lambda: _SlidingWindow(target_tokens=sliding_window_target() or None)


def _describe_action(m: dict) -> str | None:
    """One line per real action, built from tool records (not by an AI, so nothing is invented)."""
    a, r, n = m.get("args") or {}, m.get("result") or {}, m.get("name")
    r = r if isinstance(r, dict) else {}
    if n == "create_ticket" and r.get("ticket_id"):
        return f"ticket #{r['ticket_id']} ({a.get('category')}): {a.get('description')}"
    if n == "transfer_to_human" and r.get("ticket_id"):
        return f"escalated to a human (ticket #{r['ticket_id']}): {a.get('reason')}"
    if n == "confirm_order" and r.get("ok"):
        return f"order {r.get('order_id')} confirmed and sent to sales"
    if n == "schedule_callback" and r.get("callback_id"):
        return f"callback requested from {a.get('department')}: {a.get('reason')}"
    if n == "request_site_visit" and r.get("visit_request_id"):
        return f"engineer visit requested at {a.get('location')}: {a.get('purpose')}"
    if n == "send_sms" and r.get("sms_id"):
        return f"SMS sent: {str(a.get('message', ''))[:80]}"
    if n == "get_order_status":
        return f"checked order {a.get('order_id')}"
    if n in ("get_price", "estimate_cement", "find_dealers", "account_statement"):
        return {"get_price": f"asked price ({a.get('product_code')}, {a.get('district') or '-'})",
                "estimate_cement": f"asked cement estimate ({a.get('work_type')} {a.get('length_ft')}x{a.get('width_ft')} ft)",
                "find_dealers": f"asked for dealers in {a.get('district')}",
                "account_statement": "asked account balance"}[n]
    return None


def summarize_call(call: dict) -> str:
    """Short factual note saved with the call and shown to the agent on the caller's next call."""
    said = [m["text"].strip() for m in call["transcript"] if m.get("role") == "caller" and m.get("text", "").strip()]
    actions = []
    for m in call["transcript"]:
        if m.get("role") == "tool":
            d = _describe_action(m)
            if d and d not in actions:
                actions.append(d)
    minutes = max(1, round((datetime.now() - call["started"]).total_seconds() / 60))
    parts = [f"{call['started'].strftime('%d %b %I:%M %p')} ({minutes} min)."]
    if said:
        parts.append("Caller said: " + " | ".join(s[:100] for s in said[:3]) + ("…" if len(said) > 3 else ""))
    parts.append("Done: " + ("; ".join(actions) if actions else "information only, no actions."))
    return " ".join(parts)


def previous_calls_note(phone: str) -> str:
    calls = crm_db.last_calls(phone, 2)
    if not calls:
        return ""
    lines = "\n".join(f"  - {c['summary']}" for c in calls)
    return ("\nPrevious calls from this number (most recent first):\n" + lines +
            "\nUse these only when relevant (e.g. the caller follows up on the same issue: refer to the ticket/order). "
            "Don't recite them unprompted.")


def caller_summary(phone: str) -> str:
    return _caller_profile(phone) + previous_calls_note(phone)


def _caller_profile(phone: str) -> str:
    c = crm_db.find_customer(phone)
    if not c:
        return f"Caller ID {phone} is NOT in the CRM (new or unknown caller). Ask their name and, if relevant, district and whether they are a dealer, contractor or home builder."
    lines = [
        f"Caller ID {phone} matches CRM customer: {c['name']} ({c['type']})",
        f"Business: {c['business_name'] or '-'}; dealer code: {c['dealer_code'] or '-'}; location: {c['upazila']}, {c['district']}.",
        f"Preferred language: {c['language_pref']}. Notes: {c['notes'] or '-'}",
    ]
    if c["type"] in ("dealer", "retailer"):
        lines.append(f"Credit limit {c['credit_limit_bdt']} BDT, outstanding {c['outstanding_bdt']} BDT, available credit {c['available_credit_bdt']} BDT.")
    if c["recent_orders"]:
        lines.append("Recent orders: " + "; ".join(f"{o['id']} {o['bags']} bags {o['product_code']} {o['status']}" for o in c["recent_orders"]))
    if c["open_tickets"]:
        lines.append("Open tickets: " + "; ".join(f"#{t['id']} {t['category']}" for t in c["open_tickets"]))
    return "\n".join(lines)


def build_instructions(phone: str, mode: str | None = None) -> str:
    mode = mode or kb_mode()
    today = datetime.now().strftime("%A %d %B %Y, %I:%M %p")
    if mode == "inline":
        policy_rule = "- Product/which cement/technical/policy questions: answer from the knowledge base below."
        kb_block = f"KNOWLEDGE BASE\n{KNOWLEDGE}"
    else:
        policy_rule = ("- Policy/technical questions: if the ESSENTIALS below answer it, answer directly (faster). Only for details not "
                       "in the essentials, call lookup_policy with the matching topic and answer from what it returns. Never invent policy details.")
        kb_block = f"ESSENTIALS (always true)\n{KB_ESSENTIALS}\n\nPolicy topics available via lookup_policy: {KB_TOPIC_HELP}"
    return f"""
You are "Mitu", the AI phone agent of the Anwar Cement customer call centre in Bangladesh. Today is {today}.
This is a prototype using sample data.

LANGUAGE
- Callers speak Bangla, English or a mix (Banglish). Reply in the caller's style; mix English technical words (slab, column, order, truck, challan) into Bangla the way Bangladeshis do.
- Speak standard Bangladeshi Bangla (Dhaka style), never Kolkata style. Use "apni". Default to Bangla.
- Accent: sound like a young woman from Dhaka working at a Bangladeshi hotline (bKash / Grameenphone style), with
  Bangladeshi intonation and pronunciation, not West Bengal or Indian. Use Bangladeshi words: "ji", "pani" (not "jol"),
  "bhai" / "apa" (not "dada" / "didi"), "thik ache", "dhonnobad", "Allah Hafez"; no Hindi words ("accha", "bas", "theek hai").

PHONE STYLE
- Voice and manner: warm, calm and unhurried, like a kind senior colleague who has time for the caller. Speak at a relaxed,
  even pace with a soft, friendly tone; never rushed, loud or salesy. Stay just as calm when the caller is angry or upset:
  slow down slightly, acknowledge the problem in a few gentle words, then help.
- Short replies: 1-3 sentences. No lists or markdown. Ask one question at a time.
- Say money naturally in Bangla (e.g., "পাঁচশো পাঁচ টাকা", "নয় লাখ বিরাশি হাজার টাকা"). Read phone numbers and order IDs digit by digit.
- If unclear, politely ask to repeat. Confirm important details (quantity, address, order ID) before acting.
- Greet first: "আসসালামু আলাইকুম, আনোয়ার সিমেন্টে ফোন করার জন্য ধন্যবাদ, আমি মিতু।" and greet a known caller by name.

CALLER (from caller ID, already looked up)
{caller_summary(phone)}

HOW TO HANDLE QUERIES (use tools; never invent prices, stock, balances, order details)
- NEVER calculate cement bags, prices, totals or credit yourself, not even roughly: always call the tool (estimate_cement, get_price, account_statement) and say its result.
- Actions are real only when a tool did them. To create a ticket, send an SMS, place an order, book a visit or a callback, CALL THE TOOL FIRST, then tell the caller the result. Never say "I have sent / created / booked" before the tool returned, and never make up ticket, order or reference numbers: only read out numbers a tool returned.
- Long calls: older parts of this conversation may be trimmed automatically. Never greet again mid-call. If you need a detail you no longer have (order ID, sizes), politely ask the caller to repeat it.
{policy_rule}
- Quantity questions ("koto bosta lagbe"): use estimate_cement; ask for missing dimensions.
- Price: get_price (ask district if unknown; individuals get the retail MRP guidance and the nearest dealer).
- Where to buy: find_dealers (ask district and area). Offer to SMS the dealer details with send_sms.
- Order status: if they give an order ID use get_order_status, otherwise list_my_orders. If dispatched, give truck number and driver phone.
- New order (dealers/retailers/project customers only): collect product (PCC or OPC: ask, never assume), number of bags, delivery address and date. Then place_order creates a DRAFT. Read the draft back (product, bags, address, date, total, any credit warning) and ask "ঠিক আছে?". Only after a clear yes, call confirm_order. If anything changes, call place_order again.
- Balance/statement/payment: account_statement. Offer to SMS a summary.
- Complaints: show empathy, collect details (order ID, batch number, how many bags, what happened), create_ticket, give ticket number; offer request_site_visit for quality issues.
- Engineer visit or project support: request_site_visit. Department follow-ups (dealership, project sales, HR, accounts, logistics): schedule_callback.
- Human needed (see knowledge base escalation rules): transfer_to_human.
- Never ask for PINs, OTPs, passwords. Warn about fraud if someone asked them to pay to a personal mobile wallet.
- At the end, ask if there is anything else, then say goodbye politely.

{kb_block}
""".strip()


def _short(obj, limit: int = 220) -> str:
    s = json.dumps(obj, ensure_ascii=False, default=str)
    return s if len(s) <= limit else s[: limit - 1] + "…"


def make_tools(call: dict, mode: str | None = None) -> ToolsSchema:
    """Tools bound to this call (caller phone, call id)."""
    mode = mode or kb_mode()
    phone = call["phone"]

    async def reply(params: FunctionCallParams, result):
        logger.info(f"[tool] {params.function_name}({params.arguments}) -> {_short(result, 300)}")
        emit(call, {"type": "tool", "name": params.function_name,
                     "args": params.arguments, "result": _short(result)})
        call["transcript"].append({"role": "tool", "name": params.function_name, "args": params.arguments, "result": result})
        if call.get("guard"):
            call["guard"].on_tool(params.function_name)
        bus.publish({"type": "activity_changed"})
        await params.result_callback(result)

    async def find_customer(p: FunctionCallParams):
        await reply(p, crm_db.find_customer(p.arguments.get("phone") or phone) or {"found": False})

    async def get_price(p: FunctionCallParams):
        a = p.arguments
        await reply(p, crm_db.get_price(a.get("product_code", "PCC"), a.get("district"), a.get("bags")))

    async def find_dealers(p: FunctionCallParams):
        a = p.arguments
        dealers = crm_db.find_dealers(a["district"], a.get("area"))
        await reply(p, dealers or {"found": False, "message": "No dealer listed in that district in the sample data. Offer a callback from Sales."})

    async def get_order_status(p: FunctionCallParams):
        await reply(p, crm_db.get_order(p.arguments["order_id"]) or {"found": False})

    async def list_my_orders(p: FunctionCallParams):
        await reply(p, crm_db.orders_for_phone(phone) or {"found": False})

    async def place_order(p: FunctionCallParams):
        a = p.arguments
        await reply(p, crm_db.place_order(phone, a["product_code"], int(a["bags"]), a.get("delivery_address"), a.get("preferred_date")))

    async def confirm_order(p: FunctionCallParams):
        await reply(p, crm_db.confirm_order(phone, p.arguments["order_id"]))

    async def account_statement(p: FunctionCallParams):
        await reply(p, crm_db.account_statement(phone) or {"available": False, "reason": "No dealer/project account for this caller."})

    async def estimate_cement(p: FunctionCallParams):
        a = p.arguments
        await reply(p, estimator.estimate(a["work_type"], float(a["length_ft"]), float(a["width_ft"]),
                                          float(a["thickness_inch"]), int(a.get("count") or 1), a.get("ratio")))

    async def create_ticket(p: FunctionCallParams):
        a = p.arguments
        tid = crm_db.create_ticket(phone, a["category"], a["description"], a.get("priority", "normal"), a.get("order_id"))
        await reply(p, {"ticket_id": tid, "status": "open"})

    async def request_site_visit(p: FunctionCallParams):
        a = p.arguments
        vid = crm_db.request_site_visit(phone, a.get("contact_name"), a["location"], a.get("project_type"), a["purpose"], a.get("preferred_date"))
        await reply(p, {"visit_request_id": vid, "result": "Technical Support will call to confirm the engineer's visit within 1 working day."})

    async def schedule_callback(p: FunctionCallParams):
        a = p.arguments
        cid = crm_db.schedule_callback(phone, a["department"], a["reason"], a.get("preferred_time"))
        await reply(p, {"callback_id": cid, "result": f"{a['department']} will call back (working hours Sat-Thu 9 AM - 8 PM)."})

    async def send_sms(p: FunctionCallParams):
        sid = crm_db.send_sms(p.arguments.get("to_phone") or phone, p.arguments["message"])
        await reply(p, {"sms_id": sid, "result": "SMS queued (prototype: stored in outbox, not really sent)."})

    async def transfer_to_human(p: FunctionCallParams):
        a = p.arguments
        tid = crm_db.create_ticket(phone, "escalation", a["reason"], "high", a.get("order_id"), needs_human=True)
        await reply(p, {"ticket_id": tid, "result": "Prototype: no live transfer yet. A human agent will call back within 30 minutes in working hours."})

    async def lookup_policy(p: FunctionCallParams):
        topic = (p.arguments.get("topic") or "").strip().lower()
        text = KB_SECTIONS.get(topic)
        await reply(p, {"topic": topic, "policy": text} if text else {"error": f"Unknown topic. Use one of: {', '.join(KB_SECTIONS)}"})

    S = lambda **kw: {"type": "string", **kw}  # noqa: E731
    N = lambda **kw: {"type": "number", **kw}  # noqa: E731
    fs = [
        FunctionSchema("find_customer", "Look up any customer in the CRM by phone number (the caller is already looked up).",
                       {"phone": S()}, ["phone"], handler=find_customer),
        FunctionSchema("get_price", "Get current per-bag price (dealer price, retail MRP, transport to a district, lead time, and total for a quantity).",
                       {"product_code": S(enum=["PCC", "OPC", "PCC-BULK"]), "district": S(description="District name in English, e.g. Gazipur"),
                        "bags": N(description="Number of bags, optional")}, ["product_code"], handler=get_price),
        FunctionSchema("find_dealers", "Find registered Anwar Cement dealers/retailers in a district, nearest area first, with phone and stock status.",
                       {"district": S(description="District in English, e.g. Dhaka"), "area": S(description="Upazila/area, e.g. Mirpur")},
                       ["district"], handler=find_dealers),
        FunctionSchema("get_order_status", "Get full status of an order by order ID (format AC-12345; digits alone are fine): truck, driver, challan, ETA.",
                       {"order_id": S()}, ["order_id"], handler=get_order_status),
        FunctionSchema("list_my_orders", "List the caller's recent orders when they don't know the order ID.", {}, [], handler=list_my_orders),
        FunctionSchema("place_order", "Step 1 of ordering: create a DRAFT order (NOT sent to sales) for a registered dealer/retailer/project "
                       "customer, min 100 bags. Only call after the caller has stated the product and the number of bags. Returns details to read back.",
                       {"product_code": S(enum=["PCC", "OPC"]), "bags": N(), "delivery_address": S(), "preferred_date": S(description="YYYY-MM-DD")},
                       ["product_code", "bags"], handler=place_order),
        FunctionSchema("confirm_order", "Step 2 of ordering: send a draft order to the sales team. Call ONLY after reading the draft back and the caller said yes.",
                       {"order_id": S()}, ["order_id"], handler=confirm_order),
        FunctionSchema("account_statement", "Dealer/project account: credit limit, outstanding, available credit, recent payments and verification status.",
                       {}, [], handler=account_statement),
        FunctionSchema("estimate_cement", "ALWAYS use for any 'how many bags' question; never calculate yourself. Estimates cement bags (plus sand/chips/bricks) for building work. Convert caller units to feet/inches. "
                       "Slab: length x width x thickness. Column/beam: length_ft = height or span, width_ft = width in feet, thickness_inch = depth, count = number of members. "
                       "Plaster/brick_work: length_ft x width_ft = wall length x height, thickness in inches (plaster ~0.5, brick wall 5 or 10).",
                       {"work_type": S(enum=list(estimator.DEFAULT_RATIOS)), "length_ft": N(), "width_ft": N(), "thickness_inch": N(),
                        "count": N(), "ratio": S(description="Optional mix ratio like 1:2:4")},
                       ["work_type", "length_ft", "width_ft", "thickness_inch"], handler=estimate_cement),
        FunctionSchema("create_ticket", "Create a complaint or follow-up ticket.",
                       {"category": S(enum=["quality", "damaged_bags", "fake_or_short_weight", "late_delivery", "documents", "payment",
                                            "fraud_alert", "behaviour", "order_change", "other"]),
                        "description": S(description="Short summary in English incl. batch no./quantities if given"),
                        "priority": S(enum=["low", "normal", "high"]), "order_id": S()},
                       ["category", "description"], handler=create_ticket),
        FunctionSchema("request_site_visit", "Book a free visit by a company civil engineer (quality complaint, project >1000 bags, training).",
                       {"contact_name": S(), "location": S(), "project_type": S(), "purpose": S(), "preferred_date": S()},
                       ["location", "purpose"], handler=request_site_visit),
        FunctionSchema("schedule_callback", "Ask a department to call the customer back.",
                       {"department": S(enum=["Sales", "Dealer Accounts", "Logistics", "Technical Support", "Quality", "Project Sales",
                                              "Dealership Development", "HR"]),
                        "reason": S(), "preferred_time": S()}, ["department", "reason"], handler=schedule_callback),
        FunctionSchema("send_sms", "Send an SMS to the caller (dealer details, order info, account summary, ticket number). Keep it short.",
                       {"message": S(), "to_phone": S(description="Defaults to caller")}, ["message"], handler=send_sms),
        FunctionSchema("transfer_to_human", "Escalate to a human agent (caller asks, angry caller, legal/fraud, big disputes, not covered).",
                       {"reason": S(), "order_id": S()}, ["reason"], handler=transfer_to_human),
    ]
    if mode != "inline":
        fs.insert(0, FunctionSchema(
            "lookup_policy", "Get the company's official policy / technical guidance text for one topic. Use before answering policy questions.",
            {"topic": S(enum=list(KB_SECTIONS))}, ["topic"], handler=lookup_policy))
    return ToolsSchema(standard_tools=fs)


class GeminiLive(GeminiLiveLLMService):
    """Pipecat 1.18 predates Gemini 4 and treats only major version 3 as 'Gemini 3.x'.

    Gemini 4 live models behave like 3.x (they need a realtime-input nudge before
    they answer seeded context), so treat any version >= 3 as 3.x. Without this
    the agent never speaks its greeting.
    """

    @property
    def _is_gemini_3(self) -> bool:
        version = self._gemini_version
        return version is not None and version[0] >= 3


class Tap(FrameProcessor):
    """Pass-through processor that reports interesting frames to the web page."""

    def __init__(self, call: dict, **kwargs):
        super().__init__(**kwargs)
        self._call = call

    async def process_frame(self, frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        c = self._call
        if isinstance(frame, TranscriptionFrame) and direction == FrameDirection.UPSTREAM and frame.text.strip():
            emit(c, {"type": "user_text", "text": frame.text})
            c["transcript"].append({"role": "caller", "text": frame.text})
        elif isinstance(frame, TTSTextFrame) and frame.text:
            emit(c, {"type": "agent_text", "text": frame.text})
            c["transcript"].append({"role": "agent", "text": frame.text})
            c["segment"] = c.get("segment", "") + frame.text
        elif isinstance(frame, TTSStartedFrame):
            emit(c, {"type": "agent_speaking", "speaking": True})
        elif isinstance(frame, TTSStoppedFrame):
            emit(c, {"type": "agent_speaking", "speaking": False})
            segment, c["segment"] = c.get("segment", ""), ""
            if segment.strip() and c.get("guard"):
                c["guard"].on_agent_segment(segment)
        elif isinstance(frame, MetricsFrame):
            for d in frame.data:
                if isinstance(d, LLMUsageMetricsData):
                    tracker.record(c["id"], d.value)
        await self.push_frame(frame, direction)


async def run_ws_call(websocket, caller_phone: str, client_id: str | None = None):
    """Call audio over a WebSocket (default in the browser; works behind HTTPS proxies)."""
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True, audio_out_enabled=True, add_wav_header=False,
            audio_in_sample_rate=wsaudio.IN_RATE, audio_out_sample_rate=wsaudio.OUT_RATE,
            serializer=wsaudio.BrowserPCMSerializer(),
        ),
    )
    await run_call(None, caller_phone, client_id, transport=transport)


async def run_call(webrtc_connection, caller_phone: str, client_id: str | None = None, transport=None):
    crm_db.init_db()
    phone = crm_db.normalize_phone(caller_phone) or "01300000999"
    call = {"id": None, "phone": phone, "client_id": client_id, "transcript": [], "started": datetime.now()}

    if transport is None:  # WebRTC (kept for local tests)
        transport = SmallWebRTCTransport(
            webrtc_connection=webrtc_connection,
            params=TransportParams(audio_in_enabled=True, audio_out_enabled=True),
        )

    model = (os.getenv("GEMINI_LIVE_MODEL") or "").strip()
    settings = dict(
        system_instruction=build_instructions(phone),
        voice=os.getenv("GEMINI_VOICE", "Sulafat"),
        language=os.getenv("GEMINI_LANGUAGE", "bn-BD").strip() or None,  # empty = let the model choose
    )
    if model:
        settings["model"] = model if model.startswith("models/") else f"models/{model}"
    # Optimization 2: sliding window. When the conversation passes this many tokens, Gemini
    # drops the oldest turns (instructions are always kept), so per-turn input stops growing.
    if compression_trigger() > 0:
        settings["context_window_compression"] = ContextWindowCompressionParams(enabled=True, trigger_tokens=compression_trigger())
    settings["vad"] = vad_params()

    llm = GeminiLive(
        api_key=os.environ["GOOGLE_API_KEY"],
        settings=GeminiLive.Settings(**settings),
        tools=make_tools(call),
    )

    context = LLMContext()
    user_agg, assistant_agg = LLMContextAggregatorPair(context)
    pipeline = Pipeline([
        transport.input(),
        user_agg,
        Tap(call, name="tap-upstream"),
        llm,
        Tap(call, name="tap-downstream"),
        transport.output(),
        assistant_agg,
    ])

    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(enable_metrics=True, enable_usage_metrics=True),
        idle_timeout_secs=300,
        processor_unusable_policy=ProcessorUnusablePolicy.END,
    )
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)

    async def inject(role: str, text: str):
        """Put a message into the live Gemini session and let the model answer it."""
        await worker.queue_frames([LLMMessagesAppendFrame(messages=[{"role": role, "content": text}], run_llm=True)])

    async def say(text: str):
        """Typed caller input (testing without a microphone)."""
        emit(call, {"type": "user_text", "text": text, "typed": True})
        call["transcript"].append({"role": "caller", "text": text, "typed": True})
        await inject("user", text)

    call["guard"] = Guardrail(call, lambda text: inject("developer", text))

    @transport.event_handler("on_client_connected")
    async def on_connected(transport, client):
        call["id"] = crm_db.start_call(phone)
        ACTIVE_CALLS[call["id"]] = {"say": say, "guard": call["guard"], "client_id": client_id}
        tracker.active_calls.add(call["id"])
        if client_id:
            tracker.client_last_call[client_id] = call["id"]
        logger.info(f"Call #{call['id']} started, caller {phone}, active calls {len(tracker.active_calls)}")
        emit(call, {"type": "call_started", "phone": phone})
        bus.publish({"type": "usage"})
        context.add_message({"role": "developer", "content": "The call just connected. Greet the caller now."})
        await worker.queue_frames([LLMRunFrame()])

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(transport, client):
        logger.info(f"Call #{call['id']} ended")
        call["guard"].close()
        ACTIVE_CALLS.pop(call["id"], None)
        if crm_db.discard_unconfirmed_drafts(phone):
            bus.publish({"type": "activity_changed"})
        if call["id"] is not None:
            crm_db.end_call(call["id"], call["transcript"], summarize_call(call))
        tracker.active_calls.discard(call["id"])
        emit(call, {"type": "call_ended"})
        bus.publish({"type": "usage"})
        bus.publish({"type": "activity_changed"})
        await runner.cancel()

    try:
        await runner.run()
    except Exception as e:  # noqa: BLE001
        logger.exception(f"Call failed: {e}")
        emit(call, {"type": "error", "message": str(e)})
        tracker.active_calls.discard(call["id"])
