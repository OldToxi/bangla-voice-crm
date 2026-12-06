"""Check which Gemini live (real-time voice) models your API key can connect to.

Google's model list does not include live models, so this tries to open a
short live session with each candidate name (on API version v1beta, which
is what Pipecat uses; the default v1 does not serve live voice).
"""

import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=True)
client = genai.Client(api_key=os.environ["GOOGLE_API_KEY"], http_options=types.HttpOptions(api_version="v1beta"))

CANDIDATES = ["gemini-4-live", "gemini-3.8-live", "gemini-4-flash-live", "gemini-4-live-preview"]


async def check(model: str) -> str:
    try:
        async with asyncio.timeout(15):
            async with client.aio.live.connect(model=model, config={"response_modalities": ["AUDIO"]}):
                return "available"
    except Exception as e:  # noqa: BLE001
        return f"not available ({type(e).__name__})"


async def main():
    print("Live models for your key:\n")
    for m in CANDIDATES:
        print(f"  {m:<24} {await check(m)}")
    print("\nPut the one you want in .env as GEMINI_LIVE_MODEL.")


asyncio.run(main())
