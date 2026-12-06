"""End-to-end guardrail test through the real Pipecat pipeline (simulated browser call + typed input)."""
import asyncio
import uuid
import fractions
import json
import time

import aiohttp
import numpy as np
from aiortc import MediaStreamTrack, RTCPeerConnection, RTCSessionDescription
from av import AudioFrame

BASE = "http://localhost:7870"
CLIENT_ID = str(uuid.uuid4())
T0 = time.time()


def log(*a):
    print(f"[{time.time() - T0:6.1f}s]", *a, flush=True)


class Silence(MediaStreamTrack):
    kind = "audio"

    def __init__(self):
        super().__init__()
        self._ts = 0

    async def recv(self):
        await asyncio.sleep(0.02)
        f = AudioFrame.from_ndarray(np.zeros((1, 960), dtype=np.int16), format="s16", layout="mono")
        f.sample_rate, f.pts, f.time_base = 48000, self._ts, fractions.Fraction(1, 48000)
        self._ts += 960
        return f


async def main():
    agent_buf = []

    async def sse():
        async with aiohttp.ClientSession() as s, s.get(f"{BASE}/api/events?client={CLIENT_ID}") as r:
            async for line in r.content:
                line = line.decode().strip()
                if not line.startswith("data:"):
                    continue
                ev = json.loads(line[5:])
                t = ev["type"]
                if t == "agent_text":
                    agent_buf.append(ev["text"])
                    continue
                if agent_buf and t in ("agent_speaking", "tool", "user_text", "guardrail", "call_ended"):
                    if "".join(agent_buf).strip():
                        log("MITU:", "".join(agent_buf).strip())
                    agent_buf.clear()
                if t == "user_text":
                    log("CALLER (typed):", ev["text"])
                elif t == "tool":
                    log("TOOL:", ev["name"], ev["args"])
                elif t == "guardrail":
                    log(f"GUARDRAIL [{ev['status']}] {ev['action']}: {ev['sentence']}")
                elif t in ("call_started", "call_ended", "error"):
                    log("EVENT", t, ev.get("message", ""))

    sse_task = asyncio.create_task(sse())
    await asyncio.sleep(0.5)

    pc = RTCPeerConnection()
    pc.addTransceiver(Silence(), direction="sendrecv")
    pc.addTransceiver("video", direction="recvonly")
    dc = pc.createDataChannel("chat")

    @pc.on("track")
    def on_track(track):
        async def drain():
            while True:
                try:
                    await track.recv()
                except Exception:
                    return
        asyncio.ensure_future(drain())

    async def pinger():
        while True:
            if dc.readyState == "open":
                dc.send(f"ping: {time.time()}")
            await asyncio.sleep(1)

    ping = asyncio.create_task(pinger())
    await pc.setLocalDescription(await pc.createOffer())
    async with aiohttp.ClientSession() as s:
        ans = await (await s.post(f"{BASE}/api/offer", json={"sdp": pc.localDescription.sdp, "type": pc.localDescription.type,
                                                            "pc_id": None, "request_data": {"caller_phone": "01811000202", "client_id": CLIENT_ID}})).json()
        await pc.setRemoteDescription(RTCSessionDescription(sdp=ans["sdp"], type=ans["type"]))
        await asyncio.sleep(9)

        log("---- TEST 1: typed complaint (real ticket should NOT be flagged)")
        await s.post(f"{BASE}/api/say", json={"text": "AC-50177 chalan e 6 ta bosta chera chilo, ekta ticket kore din please.", "client_id": CLIENT_ID})
        await asyncio.sleep(22)

        log("---- TEST 2: ask for a dealer, then inject a FAKE 'SMS sent' claim")
        await s.post(f"{BASE}/api/say", json={"text": "Sylhet e ar kon dealer theke cement nite pari?", "client_id": CLIENT_ID})
        await asyncio.sleep(16)
        fake = "আমি আপনার মোবাইলে ডিলারের ঠিকানা ও নম্বর পাঠিয়ে দিয়েছি।"
        log("INJECTED FAKE CLAIM:", fake)
        await s.post(f"{BASE}/api/debug/claim", json={"text": fake, "client_id": CLIENT_ID})
        await asyncio.sleep(40)

        acts = await (await s.get(f"{BASE}/api/activity")).json()

    ping.cancel()
    await pc.close()
    await asyncio.sleep(6)
    sse_task.cancel()
    log("---- guardrail flags in CRM:")
    for g in acts["guardrail"]:
        print("   ", g["status"], g["action"], "|", g["note"], "|", g["sentence"])
    log("---- SMS outbox:", [x["body"][:80] for x in acts["sms"]])
    log("---- tickets:", [(t["id"], t["category"]) for t in acts["tickets"]])


asyncio.run(main())
