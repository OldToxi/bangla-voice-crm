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
import hashlib
import hmac
from urllib.parse import parse_qs

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger

APP_DIR = Path(__file__).resolve().parent
load_dotenv(APP_DIR.parent / ".env", override=True)

from pipecat.transports.smallwebrtc.request_handler import SmallWebRTCRequest, SmallWebRTCRequestHandler  # noqa: E402

import crm_db  # noqa: E402
import seatwatch  # noqa: E402  (optional side task; no-op unless TG_BOT_TOKEN is set)
from agent import ACTIVE_CALLS, run_call, run_ws_call  # noqa: E402
from tracker import bus, tracker  # noqa: E402

webrtc = SmallWebRTCRequestHandler()
call_tasks: set[asyncio.Task] = set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    crm_db.init_db()
    seatwatch.start()  # no-op unless TG_BOT_TOKEN/TG_CHAT_ID are set
    yield
    for t in list(call_tasks):
        t.cancel()
    await webrtc.close()


app = FastAPI(lifespan=lifespan)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

# ---------------------------------------------------------------- access gate
# Set APP_PASSWORD on a public server so strangers can't use your Gemini quota or see the CRM.
# Empty (default, local use) = open.
APP_PASSWORD = os.getenv("APP_PASSWORD", "")
_SECRET = (os.getenv("SESSION_SECRET") or hashlib.sha256(f"desk:{APP_PASSWORD}".encode()).hexdigest()).encode()
_TOKEN = hmac.new(_SECRET, b"desk-ok", hashlib.sha256).hexdigest()
OPEN_PATHS = {"/login", "/healthz"}


def _authed(cookies) -> bool:
    return not APP_PASSWORD or hmac.compare_digest(cookies.get("desk", ""), _TOKEN)


@app.middleware("http")
async def gate(request: Request, call_next):
    if request.url.path not in OPEN_PATHS and not _authed(request.cookies):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"error": "login required"}, status_code=401)
        return RedirectResponse("/login", status_code=303)
    return await call_next(request)


LOGIN_HTML = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Anwar Cement · Call desk</title><style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#f3f3f1;color:#1a1a18;font:14px/20px "IBM Plex Sans",system-ui,sans-serif}
form{width:320px;display:flex;flex-direction:column;gap:12px}
h1{margin:0 0 12px;font-size:16px;font-weight:600}h1 span{font-weight:400;color:#74746d;margin-left:8px}
input{height:44px;padding:0 16px;border:1px solid rgba(26,26,24,.16);border-radius:12px;font:inherit;background:#fff}
button{height:44px;border:0;border-radius:12px;background:#1a1a18;color:#fff;font:inherit;font-weight:500;cursor:pointer}
p{margin:0;color:#c2372d;font-size:13px}</style></head><body>
<form method="post" action="/login"><h1>Anwar Cement<span>Call desk</span></h1>
<input type="password" name="password" placeholder="Password" autofocus required>__ERR__<button>Open</button></form></body></html>"""


@app.get("/login")
async def login_page():
    return HTMLResponse(LOGIN_HTML.replace("__ERR__", ""))


@app.post("/login")
async def login(request: Request):
    password = parse_qs((await request.body()).decode()).get("password", [""])[0]
    if not APP_PASSWORD or hmac.compare_digest(password, APP_PASSWORD):
        resp = RedirectResponse("/", status_code=303)
        secure = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        resp.set_cookie("desk", _TOKEN, httponly=True, samesite="lax", secure=secure, max_age=30 * 24 * 3600)
        return resp
    return HTMLResponse(LOGIN_HTML.replace("__ERR__", "<p>Wrong password</p>"), status_code=401)


@app.get("/healthz")
async def healthz():
    return {"ok": True}


@app.websocket("/api/call")
async def ws_call(ws: WebSocket, caller: str = "", client: str | None = None):
    """One call: browser microphone PCM in, Mitu's voice PCM out (see wsaudio.py)."""
    if not _authed(ws.cookies):
        await ws.close(code=4401)
        return
    await ws.accept()
    if not os.getenv("GOOGLE_API_KEY", "").strip():
        await ws.close(code=4503, reason="Server has no GOOGLE_API_KEY set")
        return
    try:
        await run_ws_call(ws, caller, client)
    except Exception as e:  # surface the reason on the page instead of a silent hang-up
        print("call failed:", repr(e), flush=True)
        try: await ws.close(code=4500, reason=str(e)[:120])
        except Exception: pass


@app.get("/")
async def index():
    """Serve the page with versioned asset URLs, so browsers never run stale CSS/JS after an update."""
    html = (APP_DIR / "static" / "index.html").read_text(encoding="utf-8")
    for asset in ("styles.css", "app.js"):
        v = int((APP_DIR / "static" / asset).stat().st_mtime)
        html = html.replace(f"/static/{asset}", f"/static/{asset}?v={v}")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


@app.websocket("/api/ws")
async def ws_events(ws: WebSocket, client: str | None = None):
    """Live events for one browser tab. A WebSocket, not SSE: SSE holds one of the browser's
    6 connections per site open, and a few open tabs then starve every other request."""
    if not _authed(ws.cookies):
        await ws.close(code=4401)
        return
    await ws.accept()
    q = bus.subscribe(client)
    try:
        await ws.send_text(json.dumps({"type": "hello", "snapshot": tracker.snapshot(client)}, ensure_ascii=False))
        while True:
            try:
                ev = await asyncio.wait_for(q.get(), timeout=20)
            except asyncio.TimeoutError:
                ev = {"type": "ping"}
            await ws.send_text(json.dumps(ev, ensure_ascii=False, default=str))
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        bus.unsubscribe(q)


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
    host = os.getenv("HOST", "localhost")  # 0.0.0.0 inside Docker
    logger.info(f"Anwar Cement call desk: http://{host}:{port}" + ("  (password protected)" if APP_PASSWORD else ""))
    uvicorn.run(app, host=host, port=port, log_level="warning", proxy_headers=True, forwarded_allow_ips="*")
