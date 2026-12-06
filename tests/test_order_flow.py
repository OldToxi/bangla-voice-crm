"""E2E: two-step order flow through the real pipeline (typed caller input). Also proves the new VAD config is accepted."""
import asyncio, fractions, json, time, uuid
import aiohttp, numpy as np
from aiortc import MediaStreamTrack, RTCPeerConnection, RTCSessionDescription
from av import AudioFrame

BASE = "http://localhost:7870"
CLIENT_ID = str(uuid.uuid4()); T0 = time.time()
def log(*a): print(f"[{time.time()-T0:6.1f}s]", *a, flush=True)

class Silence(MediaStreamTrack):
    kind = "audio"
    def __init__(self): super().__init__(); self._ts = 0
    async def recv(self):
        await asyncio.sleep(0.02)
        f = AudioFrame.from_ndarray(np.zeros((1, 960), dtype=np.int16), format="s16", layout="mono")
        f.sample_rate, f.pts, f.time_base = 48000, self._ts, fractions.Fraction(1, 48000); self._ts += 960
        return f

async def main():
    buf, tools = [], []
    async def sse():
        async with aiohttp.ClientSession() as s, s.get(f"{BASE}/api/events?client={CLIENT_ID}") as r:
            async for line in r.content:
                line = line.decode().strip()
                if not line.startswith("data:"): continue
                ev = json.loads(line[5:]); t = ev["type"]
                if t == "agent_text": buf.append(ev["text"]); continue
                if buf and t in ("agent_speaking", "tool", "user_text", "guardrail", "call_ended"):
                    if "".join(buf).strip(): log("MITU:", "".join(buf).strip())
                    buf.clear()
                if t == "user_text": log("CALLER:", ev["text"])
                elif t == "tool": tools.append(ev["name"]); log("TOOL:", ev["name"], ev["args"])
                elif t == "guardrail": log(f"GUARDRAIL [{ev['status']}] {ev['action']}")
                elif t in ("call_started", "call_ended", "error"): log("EVENT", t, ev.get("message", ""))
    task = asyncio.create_task(sse()); await asyncio.sleep(0.5)
    pc = RTCPeerConnection(); pc.addTransceiver(Silence(), direction="sendrecv"); pc.addTransceiver("video", direction="recvonly")
    dc = pc.createDataChannel("chat")
    @pc.on("track")
    def _t(track):
        async def drain():
            while True:
                try: await track.recv()
                except Exception: return
        asyncio.ensure_future(drain())
    async def pinger():
        while True:
            if dc.readyState == "open": dc.send(f"ping: {time.time()}")
            await asyncio.sleep(1)
    ping = asyncio.create_task(pinger())
    await pc.setLocalDescription(await pc.createOffer())
    async with aiohttp.ClientSession() as s:
        ans = await (await s.post(f"{BASE}/api/offer", json={"sdp": pc.localDescription.sdp, "type": pc.localDescription.type,
                                                            "pc_id": None, "request_data": {"caller_phone": "01711000101", "client_id": CLIENT_ID}})).json()
        await pc.setRemoteDescription(RTCSessionDescription(sdp=ans["sdp"], type=ans["type"]))
        await asyncio.sleep(9)
        steps = [("Ami ekta notun order dite chai.", 12),
                 ("300 bosta lagbe.", 12),                     # product deliberately missing
                 ("PCC. Fatullah te delivery, porshu dile hobe.", 18),
                 ("Ha, thik ache, confirm koren.", 16)]
        for text, wait in steps:
            await s.post(f"{BASE}/api/say", json={"text": text, "client_id": CLIENT_ID})
            await asyncio.sleep(wait)
            log(f"   tools so far: {tools}")
        acts = await (await s.get(f"{BASE}/api/activity")).json()
    ping.cancel(); await pc.close(); await asyncio.sleep(6); task.cancel()
    log("ORDERS:", [(o["id"], o["bags"], o["product_code"], o["status"]) for o in acts["orders"]])
    i_place = tools.index("place_order") if "place_order" in tools else -1
    i_conf = tools.index("confirm_order") if "confirm_order" in tools else -1
    log(f"place_order before confirm_order: {0 <= i_place < i_conf}")

asyncio.run(main())
