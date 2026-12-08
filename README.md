# Anwar Cement — AI call-centre prototype (Gemini Live)

AI phone agent "Mitu" that understands Bangla, English and Banglish, uses a CRM
(dealers, orders, prices, accounts, tickets) and shows everything live on a web page,
with a token / cost / limit tracker.  **All company data is fake sample data** (prototype; not affiliated with
or endorsed by the company named).

## Setup (once, Windows + Python 3.12)
```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env      # then open .env and paste your Gemini API key (https://aistudio.google.com)
```
`.env` holds your API key and is ignored by git. Never commit it.

## Run
```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1
```
Open http://localhost:7870 (Chrome/Edge), choose a caller, press **Call Anwar Cement**, allow the microphone.

Other commands: `.\run.ps1 crm` (print tickets/transcripts), `.\run.ps1 reset` (fresh sample data),
`.\run.ps1 models` (check live models for your key).

## Deploy (Dokploy or any Docker host)
- Build from the `Dockerfile` (port **7870**, health check `/healthz`).
- Environment: everything from `.env.example`. **Set `GOOGLE_API_KEY` and `APP_PASSWORD` in the server's
  environment settings, never in the repo.**
- Mount a volume on `/srv/data` to keep the demo CRM and call history across deploys.
- Needs **HTTPS** (browsers only allow the microphone on https or localhost). Call audio runs over a WebSocket
  on the same address, so no UDP ports or TURN server are needed behind a reverse proxy.

## The page
- Left: pick which customer is "calling" (dealer, retailer, contractor, home builder, engineer, unknown) and see their CRM profile.
- Centre: live transcript, plus every CRM action the agent takes (click to see the data it got).
- Right: **Usage & limits** (cost today in $ and ৳, tokens-per-minute vs your 65K limit, monthly budget,
  per call / day / month), **CRM activity** (tickets, orders, engineer visits, callbacks, SMS created by the agent),
  **Try saying** (test phrases per customer type).

## What the agent can do (tools)
lookup_policy · find_customer · get_price · find_dealers · get_order_status · list_my_orders · place_order · confirm_order · account_statement ·
estimate_cement (bags for slab/column/beam/foundation/floor/plaster/brick work) · create_ticket · request_site_visit ·
schedule_callback · send_sms (simulated) · transfer_to_human (simulated: creates an urgent ticket)

## Files
- `app/server.py`    web server (page, WebRTC audio, live events, dashboard API)
- `app/agent.py`     agent instructions, tools, Gemini Live pipeline
- `app/knowledge.md` company policies the agent answers from (SAMPLE: replace with real policies)
- `app/crm_db.py`    demo CRM in SQLite: `data/anwar_crm.sqlite3`
- `app/estimator.py` cement quantity calculator
- `app/tracker.py`   token / cost / limit tracking
- `app/static/`      the web page
- `.env`             API key, model, voice, limits, prices for the cost estimate

## Guardrail (app/guardrail.py)
After every spoken reply, sentences that claim a finished action (ticket created / ticket number, SMS sent,
order placed, callback arranged, engineer booked) are checked against the tools that actually ran
(last 60 s, or within 5 s after the sentence). If nothing backs the claim, the agent gets a hidden correction
("do it now and give the real number"); the flag is saved as `auto_fixed` or `needs_review` and shown live
in the transcript and under CRM activity → Guardrail flags. Offers/questions ("চাইলে ... পারি") are ignored.

## Several calls at once, memory between calls
Each browser tab is its own "phone" (only sees its own call). Tested: 3 simultaneous calls ≈ 71% of a 65K
tokens/min free-tier limit, 5 calls ≈ 98%. Each finished call gets a factual summary (what the caller said +
tickets/orders/callbacks actually done); when the same number calls again, the agent sees the last 2.

## Orders are two-step
`place_order` only creates a draft; the agent reads it back and calls `confirm_order` after the caller says yes.
Unconfirmed drafts are cancelled when the call ends.

## Response delay (measured)
Question → first audio: ~0.8–1.3 s (CRM lookups ~0.3 s slower). For spoken input add the end-of-speech wait
`VAD_SILENCE_MS` (800 ms). Raise it if callers get cut off mid-sentence, lower it for snappier replies.

## Company-sized data (speed test)
Set `CRM_DATASET=real` to run on a CRM sized like a mid-size cement brand (~1.2 million tonnes a year):
47k customers (450 distributors, 5,500 retailers, 2,200 contractors, 1,200 engineers, 38k individuals),
5,967 shops in the dealer finder across all 64 districts, ~180k orders over 3 years, ~170k payments, ~15k tickets,
~120k past calls. All generated (`app/seed_real.py`, about 10 s on first start); the 5 demo callers keep their
scripted orders. `demo` and `real` use separate files, so switching back loses nothing.

Measured (`tests/bench_crm.py`, `tests/test_latency_ws.py`):
- every CRM lookup stays under 1 ms (median) at this size thanks to the indexes; without them the caller card
  took ~210 ms
- voice delay with a CRM lookup is ~1.0-1.4 s either way: the time is Gemini, not the database

## Testing without a microphone
During a call, type into the box under the conversation to speak as the caller.
`tests/` has end-to-end scripts (concurrency, latency, orders, guardrail); `app/eval_compare.py` compares
agent versions (tokens, speed, answers).

## Notes
- Pipecat 1.18 predates Gemini 4; `GeminiLive` in agent.py fixes its version check (otherwise the agent never greets).
- Cost figures are estimates from token counts and the prices in `.env`. On the free tier the real bill is 0.
