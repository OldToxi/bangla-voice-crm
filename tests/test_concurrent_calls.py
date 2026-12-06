"""Concurrent-call test through the real server: isolation, correctness, load, and memory between calls."""
import asyncio, fractions, json, statistics, sys, time, uuid
import aiohttp, numpy as np
from aiortc import MediaStreamTrack, RTCPeerConnection, RTCSessionDescription
from av import AudioFrame

BASE = "http://localhost:7870"; T0 = time.time()
def log(*a): print(f"[{time.time()-T0:6.1f}s]", *a, flush=True)

class Silence(MediaStreamTrack):
    kind = "audio"
    def __init__(self): super().__init__(); self._ts = 0
    async def recv(self):
        await asyncio.sleep(0.02)
        f = AudioFrame.from_ndarray(np.zeros((1, 960), dtype=np.int16), format="s16", layout="mono")
        f.sample_rate, f.pts, f.time_base = 48000, self._ts, fractions.Fraction(1, 48000); self._ts += 960
        return f

PERSONAS = {
    "dealer":   ("01711000101", "আনিস",   ["AC-50231 order er truck ta kothay?", "Amar balance koto ekhon?"]),
    "retailer": ("01811000202", "শহীদুল", ["AC-50177 chalan e 6 ta bosta chera chilo, ekta ticket kore din.", "Kobe replace pabo?"]),
    "home":     ("01611000404", "শিরিন",  ["20 by 30 feet chad, 5 inch, koto bosta cement lagbe?", "Tongi te kon dealer ache?"]),
    "engineer": ("01511000505", "ফারহানা", ["What is the strength class of your OPC?", "PCC curing kotodin?"]),
    "unknown":  ("01300000999", None,     ["Ami Rajshahi theke bolchi, PCC er dam koto bosta?", "Rajshahi te dealer ke ache?"]),
}

class Caller:
    def __init__(self, key, turns=None):
        self.key = key; self.phone, self.name, default_turns = PERSONAS[key]; self.turns = turns or default_turns
        self.cid = str(uuid.uuid4()); self.call_id = None; self.events = []; self.agent_text = ""
        self.tools = []; self.errors = []; self.first_words = []; self._asked_at = None; self.answers = []

    async def sse(self, session):
        async with session.get(f"{BASE}/api/events?client={self.cid}") as r:
            async for line in r.content:
                line = line.decode().strip()
                if not line.startswith("data:"): continue
                ev = json.loads(line[5:]); self.events.append(ev); t = ev["type"]
                if t == "call_started": self.call_id = ev["call_id"]
                elif t == "agent_text":
                    if self._asked_at: self.first_words.append(time.time() - self._asked_at); self._asked_at = None
                    self.agent_text += ev["text"]
                elif t == "tool": self.tools.append((ev["name"], ev["args"]))
                elif t == "error": self.errors.append(ev.get("message"))

    def take_answer(self):
        a, self.agent_text = self.agent_text.strip(), ""; self.answers.append(a); return a

    async def run(self, session, wait_per_turn=16):
        self.sse_task = asyncio.create_task(self.sse(session)); await asyncio.sleep(0.3)
        pc = RTCPeerConnection(); self.pc = pc
        pc.addTransceiver(Silence(), direction="sendrecv"); pc.addTransceiver("video", direction="recvonly")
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
        self.ping = asyncio.create_task(pinger())
        t_start = time.time()
        await pc.setLocalDescription(await pc.createOffer())
        try:
            ans = await (await session.post(f"{BASE}/api/offer", json={"sdp": pc.localDescription.sdp, "type": pc.localDescription.type,
                         "pc_id": None, "request_data": {"caller_phone": self.phone, "client_id": self.cid}})).json()
            await pc.setRemoteDescription(RTCSessionDescription(sdp=ans["sdp"], type=ans["type"]))
        except Exception as e:
            self.errors.append(f"connect: {e}"); return
        self._asked_at = t_start
        await asyncio.sleep(10)
        greeting = self.take_answer()
        log(f"{self.key:9} call #{self.call_id} GREETING: {greeting[:110]}")
        for text in self.turns:
            self._asked_at = time.time()
            r = await (await session.post(f"{BASE}/api/say", json={"text": text, "client_id": self.cid})).json()
            if not r.get("ok"): self.errors.append(f"say: {r}")
            await asyncio.sleep(wait_per_turn)
            log(f"{self.key:9} Q: {text[:50]}\n{'':20}A: {self.take_answer()[:150]}")

    async def hang_up(self):
        self.ping.cancel(); await self.pc.close()

    def report(self):
        own = self.call_id
        leaks = [e for e in self.events if e.get("call_id") not in (None, own)]
        return {"caller": self.key, "call_id": own, "greeted_by_name": bool(self.name and self.name in (self.answers[0] if self.answers else "")) if self.name else None,
                "tools": [t for t, _ in self.tools], "leaked_events_from_other_calls": len(leaks),
                "avg_first_words_s": round(statistics.mean(self.first_words), 2) if self.first_words else None,
                "errors": self.errors}

async def sample_tpm(session, stop, peaks):
    while not stop.is_set():
        try:
            u = await (await session.get(f"{BASE}/api/usage")).json()
            peaks.append((u["limits"]["tpm_used_last_60s"], u["active_calls"]))
        except Exception: pass
        await asyncio.sleep(2)

async def round_(n_keys, label):
    log(f"================ {label}: {len(n_keys)} simultaneous calls ================")
    callers = [Caller(k) for k in n_keys]
    async with aiohttp.ClientSession() as s:
        stop, peaks = asyncio.Event(), []
        sampler = asyncio.create_task(sample_tpm(s, stop, peaks))
        await asyncio.gather(*(c.run(s) for c in callers))
        for c in callers: await c.hang_up()
        await asyncio.sleep(7); stop.set(); await sampler
        for c in callers: c.sse_task.cancel()
    for c in callers: log("REPORT", json.dumps(c.report(), ensure_ascii=False))
    log(f"peak tokens/min during round: {max((p for p, _ in peaks), default=0)} ; max active calls seen: {max((a for _, a in peaks), default=0)}")
    return callers

async def memory_test():
    log("================ MEMORY: retailer calls back about yesterday's complaint ================")
    c = Caller("retailer", ["Ami abar call korlam. Amar ager complain ta r ki update?"])
    async with aiohttp.ClientSession() as s:
        info = await (await s.get(f"{BASE}/api/caller/{c.phone}")).json()
        log("previous-call notes Mitu will see:", [x["summary"][:160] for x in info.get("last_calls", [])])
        await c.run(s, wait_per_turn=18); await c.hang_up(); await asyncio.sleep(6); c.sse_task.cancel()
    log("REPORT", json.dumps(c.report(), ensure_ascii=False))

async def main():
    which = sys.argv[1:] or ["3", "5", "memory"]
    if "3" in which: await round_(["dealer", "retailer", "home"], "ROUND 1")
    if "5" in which:
        await asyncio.sleep(45)  # let the per-minute token window drain
        await round_(["dealer", "retailer", "home", "engineer", "unknown"], "ROUND 2")
    if "memory" in which:
        await asyncio.sleep(20)
        await memory_test()

asyncio.run(main())
