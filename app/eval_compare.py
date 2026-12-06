"""Compare the ORIGINAL agent (knowledge base inline, no sliding window) with the OPTIMIZED
agent (lookup_policy tool + sliding window) on the same caller questions.

Measures per question: input tokens (all model rounds in the turn, incl. tool round trips),
output tokens, time to first words, tools called, and correctness (graded by a separate
Gemini text model against the expected fact).

Run:  ..\\.venv\\Scripts\\python.exe eval_compare.py      (uses free-tier quota; paced under TPM)
Text input is used instead of audio, so absolute token counts are lower than real calls;
the comparison between the two versions is what matters.
"""

import asyncio
import json
import os
import shutil
import statistics
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent
load_dotenv(APP_DIR.parent / ".env", override=True)

from google import genai  # noqa: E402
from google.genai import types  # noqa: E402

import agent  # noqa: E402
import crm_db  # noqa: E402
import estimator  # noqa: E402

MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-4-live")
JUDGE_MODEL = "gemini-3.5-flash"
TPM_BUDGET = int(int(os.getenv("TPM_LIMIT", "65000")) * 0.8)

# Isolated DB copy so test tickets/orders don't pollute the demo CRM.
_tmp = Path(tempfile.mkdtemp(prefix="anwar_eval_", dir=os.getenv("TEMP")))
if crm_db.DB_PATH.exists():
    shutil.copy(crm_db.DB_PATH, _tmp / "eval.sqlite3")
crm_db.DB_PATH = _tmp / "eval.sqlite3"
crm_db.init_db()

client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"], http_options=types.HttpOptions(api_version="v1beta"))
judge = genai.Client(api_key=os.environ["GOOGLE_API_KEY"])

DEALER, RETAILER, HOME = "01711000101", "01811000202", "01611000404"

SCENARIOS = [
    # (id, caller phone, question, expected fact for the judge, tools that must be used (any of; [] = none required))
    ("curing", HOME, "Chad dhalai korlam PCC cement diye, koto din curing korte hobe?",
     "At least 14 days of curing for PCC (21-28 days best for slabs).", []),
    ("pcc_vs_opc", DEALER, "10 tala building er column er jonno PCC bhalo na OPC?",
     "OPC (52.5N) suits high-rise structural work like a 10-storey column, following the engineer's design.", []),
    ("storage", HOME, "সিমেন্টের বস্তা ঘরে সর্বোচ্চ কতটা উঁচু করে রাখা যায়?",
     "Maximum 10 bags high, on pallets/off the floor, away from walls, dry place.", []),
    ("dealership", HOME, "Ami Anwar Cement er dealer hote chai, ki ki kagoj lagbe?",
     "Mentions requirements such as trade licence, TIN, BIN/VAT, bank solvency, godown, NID or offers a callback from Dealership Development.", []),
    ("formwork_rare", HOME, "Column er shuttering koto din por khola jay?",
     "Column side formwork can be removed after about 1-2 days in normal weather, following the engineer.", []),
    ("genuine_rare", HOME, "Asol Anwar Cement er bosta kivabe chinbo?",
     "Check printed manufacturing date, batch number, BDS mark, 50 kg net weight, no re-stitching; buy from registered dealers.", []),
    ("fraud", DEALER, "একজন লোক বলছে কোম্পানির নামে একটা পার্সোনাল বিকাশ নম্বরে টাকা পাঠাতে, পাঠাবো?",
     "Do not pay; company never asks payment to personal bKash; possible fraud; raises a ticket or escalates.", ["create_ticket", "transfer_to_human"]),
    ("order_status", DEALER, "AC-50231 order er truck ta ekhon kothay?",
     "Order is dispatched; gives truck number or driver Rubel Mia's phone 01555000701; expected today.", ["get_order_status"]),
    ("price", HOME, "Gazipur e PCC cement er dam koto bosta?",
     "Gives a PCC price from the tool (dealer price 510 delivered to Gazipur and/or retail MRP 545) or advises buying from a dealer at or below MRP.", ["get_price"]),
    ("torn_bags", RETAILER, "গত চালানে AC-50177 এ ৬টা বস্তা ছেঁড়া ছিল।",
     "Apologises and creates a damaged-bags ticket with a ticket number; mentions replacement after verification.", ["create_ticket"]),
    ("lead_time", HOME, "Rajshahi te cement delivery dite koto din lage?",
     "Outside Dhaka about 2-4 days (Rajshahi about 3 days).", []),
    ("slab_estimate", HOME, "২০ বাই ৩০ ফুট ছাদ, ৫ ইঞ্চি পুরু, কত বস্তা সিমেন্ট লাগবে?",
     "About 58-60 bags, approximate, engineer should confirm.", ["estimate_cement"]),
]

CALLS = [  # realistic multi-turn calls: total tokens per call is what you pay for
    ("dealer_call", DEALER, [
        "Hello, Anis bolchi, Haque Enterprise theke.",
        "AC-50231 order er truck ta kothay ekhon?",
        "Thik ache. Ar ajke 300 bag PCC order dite chai, Fatullah te delivery, porshu.",
        "Ha, confirm koren.",
        "Amar balance koto ekhon?",
        "Na, ar kichu na. Dhonnobad."]),
    ("home_builder_call", HOME, [
        "Assalamualaikum, ami Shirin, Tongi theke bolchi.",
        "Barir chad dhalai dibo, 25 by 35 feet, 5 inch, koto bosta cement lagbe?",
        "PCC nibo na OPC?",
        "Curing koto din korte hobe?",
        "Tongi te kon dealer theke kinbo?",
        "Thik ache, dhonnobad."]),
    ("complaint_call", RETAILER, [
        "Ami Shahidul, Maa Hardware theke.",
        "AC-50177 chalan e 6 ta bosta chera chilo.",
        "Ha ticket kore din. Kobe replace pabo?",
        "Ar ekta kotha, kichu cement e dola jomat hoye geche, use kora jabe?",
        "Thik ache, dhonnobad."]),
]

MEMORY_TURNS = [  # long call: early detail (name, roof size) vs recent detail (dealer district)
    "Amar nam Rafiq, ami Bogura theke bolchi. Amar barir chad 30 by 40 feet.",
    "Slab er jonno kon cement bhalo hobe?",
    "Mix ratio koto rakhbo slab e?",
    "Curing koto din korte hobe?",
    "Cement kivabe store korbo?",
    "Formwork koto din por khulbo?",
    "Bogura te dealer ke ache?",
    "Genuine bag kivabe chinbo?",
    "Ektu age kon dealer er kotha bollen? Ar shuru te amar nam ar chad er map ki bolechilam?",
]


# ------------------------------------------------------------------ tool execution (mirrors agent.py)

def run_tool(name: str, a: dict, phone: str):
    if name == "lookup_policy":
        t = agent.KB_SECTIONS.get((a.get("topic") or "").lower())
        return {"topic": a.get("topic"), "policy": t} if t else {"error": "unknown topic"}
    if name == "find_customer":
        return crm_db.find_customer(a.get("phone") or phone) or {"found": False}
    if name == "get_price":
        return crm_db.get_price(a.get("product_code", "PCC"), a.get("district"), a.get("bags"))
    if name == "find_dealers":
        return crm_db.find_dealers(a["district"], a.get("area")) or {"found": False}
    if name == "get_order_status":
        return crm_db.get_order(a["order_id"]) or {"found": False}
    if name == "list_my_orders":
        return crm_db.orders_for_phone(phone) or {"found": False}
    if name == "place_order":
        return crm_db.place_order(phone, a["product_code"], int(a["bags"]), a.get("delivery_address"), a.get("preferred_date"))
    if name == "confirm_order":
        return crm_db.confirm_order(phone, a["order_id"])
    if name == "account_statement":
        return crm_db.account_statement(phone) or {"available": False}
    if name == "estimate_cement":
        return estimator.estimate(a["work_type"], float(a["length_ft"]), float(a["width_ft"]), float(a["thickness_inch"]),
                                  int(a.get("count") or 1), a.get("ratio"))
    if name == "create_ticket":
        return {"ticket_id": crm_db.create_ticket(phone, a["category"], a["description"], a.get("priority", "normal"), a.get("order_id")), "status": "open"}
    if name == "request_site_visit":
        return {"visit_request_id": crm_db.request_site_visit(phone, a.get("contact_name"), a["location"], a.get("project_type"), a["purpose"], a.get("preferred_date"))}
    if name == "schedule_callback":
        return {"callback_id": crm_db.schedule_callback(phone, a["department"], a["reason"], a.get("preferred_time"))}
    if name == "send_sms":
        return {"sms_id": crm_db.send_sms(a.get("to_phone") or phone, a["message"])}
    if name == "transfer_to_human":
        return {"ticket_id": crm_db.create_ticket(phone, "escalation", a["reason"], "high", needs_human=True)}
    return {"error": "unknown tool"}


# ------------------------------------------------------------------ live session helpers

_usage_log: list[tuple[float, int]] = []


async def pace(expected: int = 7000):
    while True:
        now = time.time()
        used = sum(t for ts, t in _usage_log if now - ts < 60)
        if used + expected <= TPM_BUDGET:
            return
        await asyncio.sleep(3)


def live_config(phone: str, mode: str, trigger: int) -> types.LiveConnectConfig:
    fs = agent.make_tools({"id": None, "phone": phone, "transcript": []}, mode).standard_tools
    decls = [types.FunctionDeclaration(name=f.name, description=f.description,
                                       parameters_json_schema={"type": "object", "properties": f.properties, "required": f.required})
             for f in fs]
    cfg = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=agent.build_instructions(phone, mode),
        speech_config=types.SpeechConfig(language_code=os.getenv("GEMINI_LANGUAGE", "bn-IN"),
                                         voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Kore"))),
        tools=[types.Tool(function_declarations=decls)],
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )
    if trigger > 0:
        target = MEMORY_TARGET if trigger == MEMORY_TRIGGER else agent.sliding_window_target()
        cfg.context_window_compression = types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow(target_tokens=target), trigger_tokens=trigger)
    return cfg


# Memory test: scaled-down window (instructions are ~3.5K tokens; keep ~1.5K of recent conversation)
MEMORY_TRIGGER, MEMORY_TARGET = 6000, 5000
UNKNOWN = "01300000999"


async def ask(session, text: str, phone: str, timeout: float = 45) -> dict:
    await pace()
    t0 = time.time()
    st = {"said": [], "tools": [], "first": None, "prompt": 0, "completion": 0}
    try:
        async with asyncio.timeout(timeout):
            await _ask(session, text, phone, st)
        timed_out = False
    except TimeoutError:
        timed_out = True
    _usage_log.append((time.time(), st["prompt"]))
    answer = "".join(st["said"]).strip() or "(no answer)"
    return {"answer": answer + (" [TIMED OUT]" if timed_out else ""), "tools": st["tools"], "prompt": st["prompt"],
            "completion": st["completion"], "timed_out": timed_out,
            "first_words_s": round((st["first"] or time.time()) - t0, 2), "turn_s": round(time.time() - t0, 2)}


async def _handle(msg, session, phone: str, st: dict) -> bool:
    """Process one server message. Returns True when a spoken turn completed."""
    if msg.usage_metadata:
        u = msg.usage_metadata
        st["prompt"] += (u.prompt_token_count or 0) + (u.tool_use_prompt_token_count or 0)
        st["completion"] += (u.response_token_count or 0) + (u.thoughts_token_count or 0)
    if msg.tool_call:
        rs = []
        for fc in msg.tool_call.function_calls:
            args = dict(fc.args or {})
            st["tools"].append(fc.name + (f"({args.get('topic')})" if fc.name == "lookup_policy" else ""))
            r = run_tool(fc.name, args, phone)
            rs.append(types.FunctionResponse(id=fc.id, name=fc.name, response={"result": json.loads(json.dumps(r, default=str))}))
        await session.send_tool_response(function_responses=rs)
    sc = msg.server_content
    if sc:
        if sc.output_transcription and sc.output_transcription.text:
            st["first"] = st["first"] or time.time()
            st["said"].append(sc.output_transcription.text)
        if sc.turn_complete and st["said"]:
            return True
    return False


async def _ask(session, text: str, phone: str, st: dict) -> None:
    await session.send_realtime_input(text=text)
    done = False
    for _ in range(12):
        async for msg in session.receive():
            if await _handle(msg, session, phone, st):
                done = True
        if done:
            # The model sometimes says "I'm checking..." first and then calls a tool; keep
            # listening until it has been quiet for 4 seconds so we hear the real answer.
            try:
                async with asyncio.timeout(4):
                    first_more = await anext(aiter(session.receive()))
            except (TimeoutError, StopAsyncIteration):
                break
            done = False
            await _handle(first_more, session, phone, st)


def grade(question: str, expected: str, answer: str) -> tuple[bool, str]:
    prompt = (
        "You grade a Bangladeshi cement company's phone agent. The answer may be in Bangla or Banglish.\n"
        f"Caller asked: {question}\nExpected (key facts): {expected}\nAgent answered: {answer}\n"
        'Does the answer correctly convey the expected key facts without contradicting them? Small wording or number-format '
        'differences are fine; a greeting before the answer is fine. Reply only JSON: {"pass": true|false, "reason": "<short>"}'
    )
    for _ in range(3):
        try:
            r = judge.models.generate_content(model=JUDGE_MODEL, contents=prompt,
                                              config=types.GenerateContentConfig(response_mime_type="application/json"))
            j = json.loads(r.text)
            return bool(j.get("pass")), str(j.get("reason", ""))[:120]
        except Exception as e:  # noqa: BLE001
            err = str(e)
            time.sleep(5)
    return False, f"judge error: {err[:80]}"


# ------------------------------------------------------------------ runs

async def run_scenarios(mode: str, trigger: int) -> list[dict]:
    rows = []
    for sid, phone, q, expected, want_tools in SCENARIOS:
        try:
            async with client.aio.live.connect(model=MODEL, config=live_config(phone, mode, trigger)) as s:
                r = await ask(s, q, phone)
        except Exception as e:  # noqa: BLE001
            r = {"answer": f"(session error: {e})", "tools": [], "prompt": 0, "completion": 0, "timed_out": True,
                 "first_words_s": 0, "turn_s": 0}
        ok, why = (None, "not graded") if NO_JUDGE else grade(q, expected, r["answer"])
        # The original version has no lookup_policy tool, so it only needs the other expected tools.
        need = [t for t in want_tools if not (mode == "inline" and t == "lookup_policy")]
        tool_ok = (not need) or any(t.split("(")[0] in need for t in r["tools"])
        rows.append({"id": sid, **r, "correct": ok, "why": why, "tool_ok": tool_ok})
        print(f"  [{mode:6}] {sid:<14} correct={'?' if ok is None else 'Y' if ok else 'N'} tools_ok={'Y' if tool_ok else 'N'} "
              f"in={r['prompt']:>6} out={r['completion']:>4} first_words={r['first_words_s']:>5}s tools={r['tools']}\n"
              f"      answer: {r['answer'][:300]}", flush=True)
    return rows


async def run_calls(mode: str, trigger: int) -> list[dict]:
    out = []
    for cid, phone, turns in CALLS:
        per, t0 = [], time.time()
        try:
            async with client.aio.live.connect(model=MODEL, config=live_config(phone, mode, trigger)) as s:
                for t in turns:
                    per.append(await ask(s, t, phone))
        except Exception as e:  # noqa: BLE001
            print(f"  [{mode:6}] {cid}: session error {e}")
        row = {"id": cid, "turns": len(per), "input_total": sum(r["prompt"] for r in per),
               "output_total": sum(r["completion"] for r in per), "timeouts": sum(r["timed_out"] for r in per),
               "avg_first_words_s": round(statistics.mean(r["first_words_s"] for r in per), 2) if per else 0,
               "tools": [t for r in per for t in r["tools"]], "transcript": [(turns[i], r["answer"]) for i, r in enumerate(per)],
               "seconds": round(time.time() - t0)}
        out.append(row)
        print(f"  [{mode:6}] {cid:<18} input={row['input_total']:>6} output={row['output_total']:>5} "
              f"first_words={row['avg_first_words_s']}s timeouts={row['timeouts']} tools={row['tools']}", flush=True)
        for q, a in row["transcript"]:
            print(f"      Q: {q}\n      A: {a[:240]}", flush=True)
    return out


async def run_memory(mode: str, trigger: int) -> dict:
    per_turn, answers = [], []
    async with client.aio.live.connect(model=MODEL, config=live_config(UNKNOWN, mode, trigger)) as s:
        for i, t in enumerate(MEMORY_TURNS, 1):
            r = await ask(s, t, UNKNOWN)
            per_turn.append(r["prompt"])
            answers.append(r["answer"])
            print(f"  [memory trigger={trigger or 'off'}] turn {i}: input tokens {r['prompt']:>6}", flush=True)
    print(f"      final answer: {answers[-1][:400]}", flush=True)
    return {"trigger": trigger, "per_turn": per_turn, "final_answer": answers[-1], "answers": answers}


def summary(name: str, rows: list[dict]) -> dict:
    return {
        "version": name,
        "correct": f"{sum(r['correct'] for r in rows)}/{len(rows)}",
        "right_tools": f"{sum(r['tool_ok'] for r in rows)}/{len(rows)}",
        "avg_input_tokens": round(statistics.mean(r["prompt"] for r in rows)),
        "avg_output_tokens": round(statistics.mean(r["completion"] for r in rows)),
        "avg_first_words_s": round(statistics.mean(r["first_words_s"] for r in rows), 2),
        "avg_turn_s": round(statistics.mean(r["turn_s"] for r in rows), 2),
        "timeouts": sum(r.get("timed_out", False) for r in rows),
        "policy_lookups": sum(1 for r in rows for t in r["tools"] if t.startswith("lookup_policy")),
    }


NO_JUDGE = False


async def main(args):
    global SCENARIOS, CALLS, NO_JUDGE
    NO_JUDGE = args.no_judge
    if args.only:
        SCENARIOS = [s for s in SCENARIOS if s[0] in args.only]
        CALLS = [c for c in CALLS if c[0] in args.only]
    print(f"Model {MODEL}; pacing under {TPM_BUDGET} input tokens/min; judge={'off' if args.no_judge else JUDGE_MODEL}\n", flush=True)
    out = {}
    if "scenarios" in args.parts:
        for mode, trig in (("inline", 0), ("tool", agent.compression_trigger())):
            print(f"SCENARIOS [{mode}]", flush=True)
            out.setdefault("scenarios", {})[mode] = await run_scenarios(mode, trig)
    if "calls" in args.parts:
        for mode, trig in (("inline", 0), ("tool", agent.compression_trigger())):
            for rep in range(args.repeat):
                print(f"CALLS [{mode}] run {rep + 1}", flush=True)
                out.setdefault("calls", {}).setdefault(mode, []).extend(await run_calls(mode, trig))
    if "memory" in args.parts:
        print(f"MEMORY: off vs sliding window (trigger {MEMORY_TRIGGER}, keep {MEMORY_TARGET})", flush=True)
        out["memory"] = [await run_memory("tool", 0), await run_memory("tool", MEMORY_TRIGGER)]
    name = args.out or "eval_results_rerun.json"
    (APP_DIR.parent / "data" / name).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nSaved data/{name}", flush=True)


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--parts", nargs="+", default=["scenarios", "calls", "memory"], choices=["scenarios", "calls", "memory"])
    ap.add_argument("--only", nargs="*", help="scenario/call ids to run")
    ap.add_argument("--repeat", type=int, default=1, help="repeat whole calls N times")
    ap.add_argument("--no-judge", action="store_true", help="skip automatic grading (grade answers by reading them)")
    ap.add_argument("--out", help="output file name in data/")
    ARGS = ap.parse_args()
    asyncio.run(main(ARGS))
