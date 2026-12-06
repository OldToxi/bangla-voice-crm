"""E2E: a call over the WebSocket audio path (what the browser uses, and what works behind Dokploy).
Sends silent 16 kHz PCM, asks a typed question, checks Mitu's audio comes back and the right tool ran.
Usage: python test_ws_call.py [base_url]   (default http://localhost:7870; for a password-protected
server set DESK_COOKIE to the value of the 'desk' cookie)."""
import asyncio, json, os, sys, time, uuid

import aiohttp
import numpy as np

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:7870").rstrip("/")
WS = BASE.replace("https://", "wss://").replace("http://", "ws://")
CLIENT = str(uuid.uuid4())
COOKIES = {"desk": os.environ["DESK_COOKIE"]} if os.getenv("DESK_COOKIE") else {}
T0 = time.time()
def log(*a): print(f"[{time.time()-T0:5.1f}s]", *a, flush=True)


async def main():
    tools, text, loud = [], [], {"first": None, "frames": 0, "bytes": 0}
    async with aiohttp.ClientSession(cookies=COOKIES) as s:
        events = await s.ws_connect(f"{WS}/api/ws?client={CLIENT}")
        call = await s.ws_connect(f"{WS}/api/call?caller=01711000101&client={CLIENT}")

        async def read_events():
            async for m in events:
                ev = json.loads(m.data)
                if ev["type"] == "tool": tools.append(ev["name"]); log("TOOL", ev["name"], ev["args"])
                elif ev["type"] == "agent_text": text.append(ev["text"])
                elif ev["type"] in ("call_started", "call_ended", "error"): log("EVENT", ev["type"], ev.get("message", ""))

        async def read_audio():
            async for m in call:
                if m.type == aiohttp.WSMsgType.BINARY:
                    loud["bytes"] += len(m.data)
                    a = np.frombuffer(m.data, dtype=np.int16).astype(np.float32)
                    if a.size and np.sqrt(np.mean(a * a)) > 300:
                        loud["frames"] += 1
                        loud["first"] = loud["first"] or time.time()

        async def send_silence():
            chunk = np.zeros(320, dtype=np.int16).tobytes()   # 20 ms @ 16 kHz
            while not call.closed:
                await call.send_bytes(chunk)
                await asyncio.sleep(0.02)

        tasks = [asyncio.create_task(f()) for f in (read_events, read_audio, send_silence)]
        await asyncio.sleep(9)
        log("greeting:", "".join(text)[:120]); text.clear()
        loud["first"] = None
        t_ask = time.time()
        r = await (await s.post(f"{BASE}/api/say", json={"text": "AC-50231 order er truck ta kothay?", "client_id": CLIENT})).json()
        log("say ->", r)
        await asyncio.sleep(14)
        log("answer:", "".join(text)[:160])
        delay = (loud["first"] - t_ask) if loud["first"] else None
        log(f"audio received: {loud['bytes']/48000:.1f}s of 24 kHz audio, first sound after question: {delay and round(delay, 2)}s")
        await call.close(); await asyncio.sleep(3); await events.close()
        for t in tasks: t.cancel()
    ok = "get_order_status" in tools and loud["frames"] > 10
    log("RESULT:", "PASS" if ok else "FAIL")


asyncio.run(main())
