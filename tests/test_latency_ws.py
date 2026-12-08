"""Voice delay over the WebSocket path the browser uses: question sent -> first audible audio from Mitu.
Usage: python tests/test_latency_ws.py [base_url] [rounds]    (default http://localhost:7870, 1 round)
Typed questions skip the end-of-speech wait; for spoken input add VAD_SILENCE_MS (0.8 s)."""
import asyncio, json, os, statistics, sys, time, uuid

import aiohttp
import numpy as np

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:7870").rstrip("/")
ROUNDS = int(sys.argv[2]) if len(sys.argv) > 2 else 1
WS = BASE.replace("https://", "wss://").replace("http://", "ws://")
PHONE = "01711000101"   # Haque Enterprise: exists in both datasets (415 orders in the real-size one)
COOKIES = {"desk": os.environ["DESK_COOKIE"]} if os.getenv("DESK_COOKIE") else {}
QUESTIONS = [  # (label, expected tool or None, text)
    ("curing (no tool)", None, "PCC cement e curing koto din korte hobe?"),
    ("order status", "get_order_status", "AC-50231 order er truck ta kothay?"),
    ("my orders", "list_my_orders", "Amar shesh koyta order er obostha bolen."),
    ("balance", "account_statement", "Amar balance koto ekhon?"),
    ("dealers", "find_dealers", "Mirpur, Dhaka te kache kon dealer ache?"),
    ("price", "get_price", "Gazipur e 600 bosta PCC er dam koto porbe?"),
]


async def main():
    cid = str(uuid.uuid4())
    st = {"loud": 0.0, "first": None, "asked": None, "tools": []}
    rows = []
    async with aiohttp.ClientSession(cookies=COOKIES) as s:
        events = await s.ws_connect(f"{WS}/api/ws?client={cid}")
        call = await s.ws_connect(f"{WS}/api/call?caller={PHONE}&client={cid}")

        async def read_events():
            async for m in events:
                ev = json.loads(m.data)
                if ev["type"] == "tool" and st["asked"]:
                    st["tools"].append((ev["name"], time.time() - st["asked"]))

        async def read_audio():
            async for m in call:
                if m.type == aiohttp.WSMsgType.BINARY:
                    a = np.frombuffer(m.data, dtype=np.int16).astype(np.float32)
                    if a.size and np.sqrt(np.mean(a * a)) > 300:
                        st["loud"] = time.time()
                        if st["asked"] and st["first"] is None:
                            st["first"] = st["loud"]

        async def send_silence():
            chunk = np.zeros(320, dtype=np.int16).tobytes()
            while not call.closed:
                await call.send_bytes(chunk); await asyncio.sleep(0.02)

        async def quiet(sec=1.5, limit=40):
            t0 = time.time()
            while time.time() - t0 < limit:
                if st["loud"] and time.time() - st["loud"] > sec: return
                await asyncio.sleep(0.1)

        tasks = [asyncio.create_task(f()) for f in (read_events, read_audio, send_silence)]
        await quiet(limit=25)                       # greeting
        for r in range(ROUNDS):
            for label, tool, text in QUESTIONS:
                await quiet()
                st.update(first=None, tools=[], asked=time.time())
                await s.post(f"{BASE}/api/say", json={"text": text, "client_id": cid})
                t0 = time.time()
                while st["first"] is None and time.time() - t0 < 20: await asyncio.sleep(0.02)
                d = st["first"] - st["asked"] if st["first"] else None
                used = ", ".join(f"{n}@{t:.2f}s" for n, t in st["tools"]) or "-"
                rows.append((label, tool, d, st["tools"]))
                print(f"  {label:<18} first audio {d:.2f}s   tools: {used}" if d else f"  {label:<18} NO AUDIO   tools: {used}", flush=True)
                st["asked"] = None
        await call.close(); await asyncio.sleep(2); await events.close()
        for t in tasks: t.cancel()
    ok = [r[2] for r in rows if r[2]]
    tool_d = [r[2] for r in rows if r[2] and r[1]]
    right = sum(1 for r in rows if r[1] is None or any(n == r[1] for n, _ in r[3]))
    print(f"  => median {statistics.median(ok):.2f}s | with CRM tool median {statistics.median(tool_d):.2f}s | "
          f"worst {max(ok):.2f}s | right tool {right}/{len(rows)}")


asyncio.run(main())
