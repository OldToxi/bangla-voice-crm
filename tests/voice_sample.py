"""Record what Mitu says (greeting + one answer) to a WAV file, to compare voices by ear.
Usage: python tests/voice_sample.py out.wav [base_url]"""
import asyncio, sys, time, uuid, wave

import aiohttp
import numpy as np

OUT = sys.argv[1]
BASE = (sys.argv[2] if len(sys.argv) > 2 else "http://localhost:7871").rstrip("/")
WS = BASE.replace("http://", "ws://").replace("https://", "wss://")


async def main():
    cid, pcm, st = str(uuid.uuid4()), bytearray(), {"loud": 0.0}
    async with aiohttp.ClientSession() as s:
        call = await s.ws_connect(f"{WS}/api/call?caller=01611000404&client={cid}")   # Shirin Akter, home builder

        async def read_audio():
            async for m in call:
                if m.type == aiohttp.WSMsgType.BINARY:
                    pcm.extend(m.data)
                    a = np.frombuffer(m.data, dtype=np.int16).astype(np.float32)
                    if a.size and np.sqrt(np.mean(a * a)) > 300: st["loud"] = time.time()

        async def send_silence():
            z = np.zeros(320, dtype=np.int16).tobytes()
            while not call.closed: await call.send_bytes(z); await asyncio.sleep(0.02)

        async def quiet(limit):
            t0 = time.time()
            while time.time() - t0 < limit:
                if st["loud"] and time.time() - st["loud"] > 1.5: return
                await asyncio.sleep(0.1)

        tasks = [asyncio.create_task(read_audio()), asyncio.create_task(send_silence())]
        await quiet(25)
        st["loud"] = 0.0
        await s.post(f"{BASE}/api/say", json={"text": "Amar barir chad dhalai hobe samner mashe, kon cement ta bhalo hobe?", "client_id": cid})
        await asyncio.sleep(2); await quiet(30)
        await call.close()
        for t in tasks: t.cancel()
    a = np.frombuffer(bytes(pcm), dtype=np.int16)
    loud = np.where(np.abs(a) > 500)[0]                      # trim the silence between sentences at the ends
    a = a[max(loud[0] - 2400, 0): loud[-1] + 4800] if loud.size else a
    with wave.open(OUT, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(a.tobytes())
    print(f"{OUT}: {len(a) / 24000:.1f}s")


asyncio.run(main())
