# Test scripts

Each script places simulated browser calls (silent microphone + typed caller input) against a
running server (`.\run.ps1`, http://localhost:7870). They use your Gemini quota.

| Script | What it checks |
|---|---|
| `test_concurrent_calls.py` | 3 then 5 simultaneous calls: per-tab isolation, right caller/tools, peak tokens/min; then memory between calls |
| `test_latency.py` | Real response delay: question -> first non-silent audio (1 and 3 calls) |
| `test_order_flow.py` | Two-step order: asks product, creates draft, reads back, confirms only after "yes" |
| `test_guardrail_e2e.py` | Guardrail catches a fake "SMS sent" claim and makes the agent really do it. Start the server with `GUARDRAIL_DEBUG=1` |

Run: `..\.venv\Scripts\python.exe test_latency.py`

`app/eval_compare.py` compares agent versions (tokens, speed, answers) without the web server.
