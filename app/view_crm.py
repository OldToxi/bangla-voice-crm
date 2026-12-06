"""Print what the agent created (tickets, orders, visits, callbacks, SMS) and recent call transcripts."""

import json
import sqlite3

from crm_db import DB_PATH, activity, init_db

init_db()
a = activity()

print("=== Tickets ===")
for t in a["tickets"]:
    flag = "  [NEEDS HUMAN]" if t["needs_human"] else ""
    print(f"#{t['id']} {t['created_at']} {t['customer_phone']} {t['category']}/{t['priority']} order={t['order_id']}{flag}\n    {t['description']}")
print("\n=== Orders placed by AI ===")
for o in a["orders"]:
    print(f"{o['id']} {o['bags']} bags {o['product_code']} {o['amount_bdt']} BDT {o['status']}  {o['note']}")
print("\n=== Site visits ===")
for v in a["site_visits"]:
    print(f"#{v['id']} {v['location']} | {v['purpose']} | {v['preferred_date']}")
print("\n=== Callbacks ===")
for c in a["callbacks"]:
    print(f"#{c['id']} {c['department']} | {c['reason']} | {c['preferred_time']}")
print("\n=== SMS outbox ===")
for s in a["sms"]:
    print(f"to {s['to_phone']}: {s['body']}")

conn = sqlite3.connect(DB_PATH)
conn.row_factory = sqlite3.Row
print("\n=== Last 3 calls ===")
for c in conn.execute("SELECT * FROM calls ORDER BY id DESC LIMIT 3"):
    print(f"\nCall #{c['id']} from {c['caller_phone']}  {c['started_at']} -> {c['ended_at']}")
    for m in json.loads(c["transcript_json"] or "[]"):
        if m.get("role") == "tool":
            print(f"   [tool] {m['name']} {m.get('args')}")
        else:
            print(f"  {m['role']:>6}: {m.get('text', '')}")
