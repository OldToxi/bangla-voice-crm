"""Measure real response delay: question sent -> first NON-SILENT audio from Mitu arrives (true voice latency).
Typed input skips the end-of-speech wait; for spoken input add VAD_SILENCE_MS (1.0 s) on top."""
import asyncio, fractions, json, statistics, sys, time, uuid
import aiohttp, numpy as np
from aiortc import MediaStreamTrack, RTCPeerConnection, RTCSessionDescription
from av import AudioFrame

BASE = "http://localhost:7870"

class Silence(MediaStreamTrack):
    kind = "audio"
    def __init__(self): super().__init__(); self._ts = 0
    async def recv(self):
        await asyncio.sleep(0.02)
        f = AudioFrame.from_ndarray(np.zeros((1, 960), dtype=np.int16), format="s16", layout="mono")
        f.sample_rate, f.pts, f.time_base = 48000, self._ts, fractions.Fraction(1, 48000); self._ts += 960
        return f

QUESTIONS = [  # (label, needs CRM tool?, text)
    ("curing (no tool)", False, "PCC cement e curing koto din korte hobe?"),
    ("order status (tool)", True, "AC-50231 order er truck ta kothay?"),
    ("pcc vs opc (no tool)", False, "Chad er jonno PCC bhalo na OPC?"),
    ("balance (tool)", True, "Amar balance koto ekhon?"),
    ("estimate (tool)", True, "20 by 30 feet chad, 5 inch, koto bosta lagbe?"),
]

class Caller:
    def __init__(self, phone): self.phone = phone; self.cid = str(uuid.uuid4()); self.last_loud = 0.0; self.loud_after = None; self.asked = None

    async def connect(self, s):
        pc = RTCPeerConnection(); self.pc = pc
        pc.addTransceiver(Silence(), direction="sendrecv"); pc.addTransceiver("video", direction="recvonly")
        dc = pc.createDataChannel("chat")
        @pc.on("track")
        def _t(track):
            if track.kind != "audio": return
            async def drain():
                while True:
                    try: fr = await track.recv()
                    except Exception: return
                    a = fr.to_ndarray().astype(np.float32)
                    if np.sqrt(np.mean(a * a)) > 300:          # real speech, not silence
                        now = time.time(); self.last_loud = now
                        if self.asked and self.loud_after is None: self.loud_after = now
            asyncio.ensure_future(drain())
        async def pinger():
            while True:
                if dc.readyState == "open": dc.send(f"ping: {time.time()}")
                await asyncio.sleep(1)
        self.ping = asyncio.create_task(pinger())
        await pc.setLocalDescription(await pc.createOffer())
        ans = await (await s.post(f"{BASE}/api/offer", json={"sdp": pc.localDescription.sdp, "type": pc.localDescription.type,
                     "pc_id": None, "request_data": {"caller_phone": self.phone, "client_id": self.cid}})).json()
        await pc.setRemoteDescription(RTCSessionDescription(sdp=ans["sdp"], type=ans["type"]))

    async def wait_quiet(self, quiet=1.5, limit=40):
        t0 = time.time()
        while time.time() - t0 < limit:
            if self.last_loud and time.time() - self.last_loud > quiet: return
            await asyncio.sleep(0.1)

    async def ask(self, s, text):
        await self.wait_quiet()
        self.loud_after = None; self.asked = time.time()
        await s.post(f"{BASE}/api/say", json={"text": text, "client_id": self.cid})
        t0 = time.time()
        while self.loud_after is None and time.time() - t0 < 20: await asyncio.sleep(0.02)
        d = (self.loud_after - self.asked) if self.loud_after else None
        self.asked = None
        return d

    async def close(self): self.ping.cancel(); await self.pc.close()

async def run(n):
    phones = ["01711000101", "01711000101", "01711000101"][:n]
    callers = [Caller(p) for p in phones]
    results = {q[0]: [] for q in QUESTIONS}
    async with aiohttp.ClientSession() as s:
        for c in callers: await c.connect(s)
        await asyncio.gather(*(c.wait_quiet(quiet=1.5, limit=25) for c in callers))   # let greetings finish
        for label, _tool, text in QUESTIONS:
            ds = await asyncio.gather(*(c.ask(s, text) for c in callers))
            results[label].extend(d for d in ds if d is not None)
            print(f"  [{n} call(s)] {label:<22} " + "  ".join(f"{d:.2f}s" if d else "no audio" for d in ds), flush=True)
        for c in callers: await c.close()
    allv = [d for v in results.values() for d in v]
    tool = [d for (l, t, _), v in zip(QUESTIONS, results.values()) if t for d in v]
    notool = [d for (l, t, _), v in zip(QUESTIONS, results.values()) if not t for d in v]
    print(f"  => {n} call(s): median {statistics.median(allv):.2f}s | no-tool median {statistics.median(notool):.2f}s | "
          f"with CRM tool median {statistics.median(tool):.2f}s | worst {max(allv):.2f}s\n", flush=True)

async def main():
    for n in [int(x) for x in (sys.argv[1:] or ["1", "3"])]:
        print(f"=== {n} simultaneous call(s) ===", flush=True)
        await run(n)
        await asyncio.sleep(30)

asyncio.run(main())
