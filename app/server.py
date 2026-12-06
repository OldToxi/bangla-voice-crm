"""Web server for the Anwar Cement AI call-centre prototype.

    python server.py  ->  http://localhost:7870

Routes
  GET  /                  the call-centre page (static/index.html)
  POST /api/offer         WebRTC audio connection from the browser -> starts a call
  GET  /api/events        live events (Server-Sent Events): transcript, tools, usage
  GET  /api/personas      demo callers
  GET  /api/caller/{ph}   CRM profile for the caller card
  GET  /api/usage         tokens / cost / limits snapshot
  GET  /api/activity      tickets, orders, site visits, callbacks, SMS, guardrail flags
  POST /api/say           type as the caller into the current call
"""

import asyncio
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger

APP_DIR = Path(__file__).resolve().parent
load_dotenv(APP_DIR.parent / ".env", override=True)

from pipecat.transports.smallwebrtc.request_handler import SmallWebRTCRequest, SmallWebRTCRequestHandler  # noqa: E402

import crm_db  # noqa: E402
from agent import ACTIVE_CALLS, run_call  # noqa: E402
from tracker import bus, tracker  # noqa: E402

webrtc = SmallWebRTCRequestHandler()
call_tasks: set[asyncio.Task] = set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    crm_db.init_db()
    yield
    for t in list(call_tasks):
        t.cancel()
    await webrtc.close()


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")


@app.get("/")
async def index():
    return FileResponse(APP_DIR / "static" / "index.html")


@app.post("/api/offer")
async def offer(request: Request):
    data = await request.json()
    req = SmallWebRTCRequest.from_dict(data)
    rd = req.request_data if isinstance(req.request_data, dict) else {}
    caller, client_id = rd.get("caller_phone", ""), rd.get("client_id")

    async def on_connection(connection):
        task = asyncio.create_task(run_call(connection, caller, client_id))
        call_tasks.add(task)
        task.add_done_callback(call_tasks.discard)

    return await webrtc.handle_web_request(req, on_connection)


@app.get("/api/events")
async def events(request: Request, client: str | None = None):
    q = bus.subscribe(client)

    async def stream():
        try:
            yield f"data: {json.dumps({'type': 'hello', 'snapshot': tracker.snapshot(client)}, ensure_ascii=False)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                    yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            bus.unsubscribe(q)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.post("/api/say")
async def say(request: Request):
    """Type as the caller into the current call (testing without a microphone)."""
    body = await request.json()
    text, client_id = (body.get("text") or "").strip(), body.get("client_id")
    if not text:
        return {"ok": False, "error": "empty text"}
    mine = [cid for cid, c in ACTIVE_CALLS.items() if c.get("client_id") == client_id]
    if not mine:
        return {"ok": False, "error": "no active call in this tab"}
    await ACTIVE_CALLS[mine[-1]]["say"](text)
    return {"ok": True, "call_id": mine[-1]}


@app.post("/api/debug/claim")
async def debug_claim(request: Request):
    """TEST ONLY (GUARDRAIL_DEBUG=1): pretend the agent just said `text`, to exercise the guardrail."""
    body = await request.json()
    mine = [cid for cid, c in ACTIVE_CALLS.items() if c.get("client_id") == body.get("client_id")]
    if os.getenv("GUARDRAIL_DEBUG") != "1" or not mine:
        return {"ok": False}
    ACTIVE_CALLS[mine[-1]]["guard"].on_agent_segment(body["text"])
    return {"ok": True}


@app.get("/api/personas")
async def personas():
    return crm_db.personas()


@app.get("/api/caller/{phone}")
async def caller(phone: str):
    c = crm_db.find_customer(phone)
    last = crm_db.last_calls(phone, 2)
    if not c:
        return {"found": False, "phone": crm_db.normalize_phone(phone), "last_calls": last}
    c["found"] = True
    c["payments"] = (crm_db.account_statement(phone) or {}).get("recent_payments", [])
    c["last_calls"] = last
    return c


@app.get("/api/usage")
async def usage(client: str | None = None):
    return tracker.snapshot(client)


@app.get("/api/activity")
async def activity():
    return crm_db.activity()


if __name__ == "__main__":
    port = int(os.getenv("PORT", "7870"))
    logger.info(f"Anwar Cement AI call centre prototype: http://localhost:{port}")
    uvicorn.run(app, host="localhost", port=port, log_level="warning")
