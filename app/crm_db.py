"""Demo CRM for the Anwar Cement call-centre prototype.

ALL DATA HERE IS FAKE SAMPLE DATA for the prototype (names, prices, dealers,
balances). Replace with your real CRM / ERP later; the agent tools only call
the functions in this module.
"""

import json
import math
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

# CRM_DATASET=demo (default): 5 sample callers, a handful of orders.
# CRM_DATASET=real: the same 5 callers inside a company-sized CRM (~47k customers, ~250k orders; see seed_real.py).
DATASET = os.getenv("CRM_DATASET", "demo").strip().lower()
DB_PATH = Path(__file__).resolve().parent.parent / "data" / (
    "anwar_crm_real.sqlite3" if DATASET == "real" else "anwar_crm.sqlite3")

INDEXES = """
CREATE INDEX IF NOT EXISTS ix_orders_customer ON orders(customer_id, ordered_at);
CREATE INDEX IF NOT EXISTS ix_orders_by ON orders(created_by);
CREATE INDEX IF NOT EXISTS ix_payments_customer ON payments(customer_id, paid_on);
CREATE INDEX IF NOT EXISTS ix_tickets_phone ON tickets(customer_phone, status);
CREATE INDEX IF NOT EXISTS ix_dealers_district ON dealers(lower(district));
CREATE INDEX IF NOT EXISTS ix_calls_phone ON calls(caller_phone, id);
CREATE INDEX IF NOT EXISTS ix_usage_ts ON usage(ts);
CREATE INDEX IF NOT EXISTS ix_usage_call ON usage(call_id);
"""


# ------------------------------------------------------------------ helpers


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def normalize_phone(phone: str | None) -> str:
    """Normalize Bangladeshi numbers to 01XXXXXXXXX. Accepts +880, spaces, dashes, Bangla digits."""
    if not phone:
        return ""
    phone = phone.translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789"))
    digits = "".join(ch for ch in phone if ch.isdigit())
    if digits.startswith("880"):
        digits = digits[2:]
    return digits


def normalize_order_id(order_id: str) -> str:
    oid = order_id.translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")).upper()
    digits = "".join(ch for ch in oid if ch.isdigit())
    return f"AC-{digits}" if digits else oid.strip()


def _rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


# ------------------------------------------------------------------ schema + seed


def init_db() -> None:
    with _connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS customers (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                phone TEXT UNIQUE NOT NULL,
                type TEXT NOT NULL,            -- dealer | retailer | contractor | individual | engineer
                business_name TEXT,
                dealer_code TEXT,
                district TEXT,
                upazila TEXT,
                address TEXT,
                credit_limit_bdt INTEGER DEFAULT 0,
                outstanding_bdt INTEGER DEFAULT 0,
                customer_since TEXT,
                language_pref TEXT,
                notes TEXT
            );
            CREATE TABLE IF NOT EXISTS products (
                code TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                cement_type TEXT NOT NULL,
                standard TEXT,
                strength_class TEXT,
                bag_kg INTEGER,
                best_for TEXT,
                dealer_price_bdt INTEGER,      -- per bag, ex-factory, for registered dealers
                retail_mrp_bdt INTEGER         -- per bag, max retail price at shops (Dhaka zone)
            );
            CREATE TABLE IF NOT EXISTS zones (
                district TEXT PRIMARY KEY,
                zone TEXT NOT NULL,
                transport_per_bag_bdt INTEGER NOT NULL,
                lead_time_days TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS dealers (
                id INTEGER PRIMARY KEY,
                shop_name TEXT NOT NULL,
                owner TEXT,
                phone TEXT,
                district TEXT,
                upazila TEXT,
                address TEXT,
                stock_status TEXT,
                opens TEXT
            );
            CREATE TABLE IF NOT EXISTS orders (
                id TEXT PRIMARY KEY,
                customer_id INTEGER REFERENCES customers(id),
                product_code TEXT REFERENCES products(code),
                bags INTEGER NOT NULL,
                amount_bdt INTEGER NOT NULL,
                status TEXT NOT NULL,          -- pending_confirmation | confirmed | loading | dispatched | delivered | cancelled
                delivery_address TEXT,
                source_depot TEXT,
                truck_no TEXT,
                driver_name TEXT,
                driver_phone TEXT,
                challan_no TEXT,
                ordered_at TEXT,
                eta TEXT,
                note TEXT,
                created_by TEXT DEFAULT 'erp'
            );
            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_id INTEGER REFERENCES customers(id),
                paid_on TEXT,
                amount_bdt INTEGER,
                method TEXT,
                reference TEXT,
                status TEXT                     -- verified | pending_verification
            );
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_phone TEXT,
                order_id TEXT,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                priority TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                needs_human INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS site_visits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_phone TEXT,
                contact_name TEXT,
                location TEXT,
                project_type TEXT,
                purpose TEXT,
                preferred_date TEXT,
                status TEXT DEFAULT 'requested',
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS callbacks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                customer_phone TEXT,
                department TEXT,
                reason TEXT,
                preferred_time TEXT,
                status TEXT DEFAULT 'pending',
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS sms_outbox (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                to_phone TEXT,
                body TEXT,
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS calls (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                caller_phone TEXT,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                transcript_json TEXT
            );
            CREATE TABLE IF NOT EXISTS guardrail_flags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                call_id INTEGER,
                action TEXT,
                sentence TEXT,
                status TEXT,                   -- checking | auto_fixed | needs_review
                note TEXT,
                created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                call_id INTEGER,
                ts REAL NOT NULL,              -- unix time
                prompt_tokens INTEGER,
                completion_tokens INTEGER,
                input_audio_tokens INTEGER,
                output_audio_tokens INTEGER,
                cost_usd REAL
            );
            """
        )
        try:  # added later: short factual summary of each call (memory between calls)
            conn.execute("ALTER TABLE calls ADD COLUMN summary TEXT")
        except sqlite3.OperationalError:
            pass  # column already exists
        if conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0:
            _seed(conn)
            if DATASET == "real":
                import seed_real
                seed_real.seed(conn)
        conn.executescript(INDEXES)


def _seed(conn: sqlite3.Connection) -> None:
    today = datetime.now().date()

    def d(days: int) -> str:
        return (today + timedelta(days=days)).isoformat()

    conn.executemany(
        "INSERT INTO products VALUES (?,?,?,?,?,?,?,?,?)",
        [
            ("PCC", "Anwar Cement PCC", "Portland Composite Cement", "BDS EN 197-1 CEM II/B-M", "42.5N", 50,
             "All general construction: house building, plaster, brick work, floor, roof slab, column, beam", 505, 545),
            ("OPC", "Anwar Cement OPC", "Ordinary Portland Cement", "BDS EN 197-1 CEM I", "52.5N", 50,
             "High strength and early strength: high-rise RCC frames, pre-cast, bridges, piles, ready-mix", 535, 575),
            ("PCC-BULK", "Anwar Cement PCC (bulk / loose)", "Portland Composite Cement", "BDS EN 197-1 CEM II/B-M", "42.5N", 0,
             "Ready-mix plants and large projects; supplied by bulk carrier, price per tonne = 20 bags equivalent", 9900, 0),
        ],
    )

    zones = [
        ("Dhaka", "Dhaka", 0, "1-2"), ("Narayanganj", "Dhaka", 0, "1-2"), ("Gazipur", "Dhaka", 5, "1-2"),
        ("Munshiganj", "Dhaka", 0, "1-2"), ("Manikganj", "Dhaka", 8, "1-2"), ("Narsingdi", "Dhaka", 8, "1-2"),
        ("Cumilla", "Chattogram", 12, "2-3"), ("Chattogram", "Chattogram", 15, "2-3"), ("Feni", "Chattogram", 14, "2-3"),
        ("Cox's Bazar", "Chattogram", 25, "3-4"), ("Noakhali", "Chattogram", 16, "2-3"),
        ("Sylhet", "Sylhet", 20, "2-3"), ("Moulvibazar", "Sylhet", 20, "2-3"),
        ("Mymensingh", "North", 12, "2-3"), ("Tangail", "North", 10, "2"), ("Bogura", "North", 18, "2-3"),
        ("Rajshahi", "North", 22, "3"), ("Rangpur", "North", 24, "3"), ("Dinajpur", "North", 26, "3-4"),
        ("Khulna", "South", 20, "3"), ("Jashore", "South", 18, "2-3"), ("Barishal", "South", 20, "3"),
        ("Faridpur", "South", 12, "2"),
    ]
    conn.executemany("INSERT INTO zones VALUES (?,?,?,?)", zones)

    customers = [
        (1, "Md. Anisul Haque", "01711000101", "dealer", "Haque Enterprise", "AD-0142", "Narayanganj", "Fatullah",
         "Pagla Bazar, Fatullah, Narayanganj", 4000000, 2850000, "2016-05-02", "Banglish", "Top-20 dealer. Orders 2-3 trucks per week."),
        (2, "Shahidul Islam", "01811000202", "retailer", "Maa Hardware & Cement Store", "SD-2210", "Sylhet", "Sylhet Sadar",
         "Amberkhana, Sylhet", 300000, 315500, "2021-09-14", "Bangla", "Sub-dealer under Sylhet distributor. Over credit limit."),
        (3, "Engr. Kamal Uddin", "01911000303", "contractor", "Kamal Builders Ltd", None, "Chattogram", "Panchlaish",
         "Panchlaish R/A, Chattogram", 0, 0, "2023-02-11", "English", "Building a 10-storey residential project at Khulshi."),
        (4, "Shirin Akter", "01611000404", "individual", None, None, "Gazipur", "Tongi",
         "Cherag Ali, Tongi, Gazipur", 0, 0, "2026-10-01", "Bangla", "Building a 3-storey family house. Buys through local dealer."),
        (5, "Engr. Farhana Rahman", "01511000505", "engineer", "Design & Build Consultants", None, "Dhaka", "Dhanmondi",
         "Road 27, Dhanmondi, Dhaka", 0, 0, "2024-07-19", "English", "Structural engineer; often asks technical data."),
    ]
    conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", customers)

    dealers = [
        ("Haque Enterprise", "Md. Anisul Haque", "01711000101", "Narayanganj", "Fatullah", "Pagla Bazar, Fatullah", "in stock", "8am-9pm"),
        ("Bhai Bhai Traders", "Abdul Karim", "01712345601", "Dhaka", "Mirpur", "Mirpur 1, near Shah Ali market", "in stock", "8am-10pm"),
        ("Uttara Building Materials", "Rafiqul Islam", "01712345602", "Dhaka", "Uttara", "Sector 10, Uttara", "in stock", "9am-9pm"),
        ("Jatrabari Cement House", "Nurul Amin", "01712345603", "Dhaka", "Jatrabari", "Kazla, Jatrabari", "low stock", "8am-9pm"),
        ("Tongi Steel & Cement", "Mizanur Rahman", "01712345604", "Gazipur", "Tongi", "Station Road, Tongi", "in stock", "8am-9pm"),
        ("Joydebpur Nirman Bitan", "Habibur Rahman", "01712345605", "Gazipur", "Gazipur Sadar", "Joydebpur Chowrasta", "in stock", "9am-8pm"),
        ("Agrabad Cement Point", "Jashim Uddin", "01812345606", "Chattogram", "Double Mooring", "Agrabad Access Road", "in stock", "9am-9pm"),
        ("Hathazari Traders", "Abu Taher", "01812345607", "Chattogram", "Hathazari", "Hathazari Bus Stand", "in stock", "8am-8pm"),
        ("Sylhet Cement Distributor", "Kamrul Hasan", "01812345608", "Sylhet", "Sylhet Sadar", "Bandar Bazar, Sylhet", "in stock", "9am-9pm"),
        ("Maa Hardware & Cement Store", "Shahidul Islam", "01811000202", "Sylhet", "Sylhet Sadar", "Amberkhana, Sylhet", "in stock", "9am-9pm"),
        ("Padma Building Materials", "Golam Mostafa", "01912345609", "Rajshahi", "Boalia", "Saheb Bazar, Rajshahi", "in stock", "9am-9pm"),
        ("Rupsha Traders", "Shafiqul Alam", "01912345610", "Khulna", "Sonadanga", "Sonadanga Bus Terminal Road", "low stock", "9am-8pm"),
        ("Karatoa Nirman", "Monirul Islam", "01912345611", "Bogura", "Bogura Sadar", "Satmatha, Bogura", "in stock", "9am-9pm"),
        ("Gomti Cement House", "Belal Hossain", "01912345612", "Cumilla", "Cumilla Sadar", "Kandirpar, Cumilla", "in stock", "9am-9pm"),
        ("Brahmaputra Traders", "Saiful Islam", "01912345613", "Mymensingh", "Mymensingh Sadar", "Charpara, Mymensingh", "out of stock (restock in 2 days)", "9am-8pm"),
        ("Kirtankhola Building Store", "Delwar Hossain", "01912345614", "Barishal", "Barishal Sadar", "Nathullabad, Barishal", "in stock", "9am-8pm"),
        ("Teesta Cement Point", "Rezaul Karim", "01912345615", "Rangpur", "Rangpur Sadar", "Medical More, Rangpur", "in stock", "9am-8pm"),
    ]
    conn.executemany(
        "INSERT INTO dealers (shop_name, owner, phone, district, upazila, address, stock_status, opens) VALUES (?,?,?,?,?,?,?,?)",
        dealers,
    )

    orders = [
        ("AC-50231", 1, "PCC", 600, 600 * 505, "dispatched", "Pagla Bazar, Fatullah, Narayanganj", "Main factory",
         "Dhaka Metro-Ta 11-4521", "Rubel Mia", "01555000701", "CH-889120", d(-1), d(0), "", "erp"),
        ("AC-50198", 1, "OPC", 400, 400 * 535, "delivered", "Pagla Bazar, Fatullah, Narayanganj", "Main factory",
         "Dhaka Metro-Ta 14-1180", "Selim Reza", "01555000702", "CH-887455", d(-6), d(-5), "Received 400 bags, signed by Anis.", "erp"),
        ("AC-50260", 1, "PCC", 300, 300 * 505, "pending_confirmation", "Pagla Bazar, Fatullah, Narayanganj", "Main factory",
         None, None, None, None, d(0), d(2), "Waiting: credit limit check.", "erp"),
        ("AC-50177", 2, "PCC", 200, 200 * (505 + 20), "delivered", "Amberkhana, Sylhet", "Sylhet depot",
         "Sylhet-Ta 11-0912", "Jamal Uddin", "01555000703", "CH-886002", d(-9), d(-7), "Customer reported 6 torn bags.", "erp"),
        ("AC-50245", 3, "OPC", 2000, 2000 * (535 + 15), "loading", "Khulshi project site, Chattogram", "Chattogram depot",
         "Chatta Metro-Ta 11-7788", "Harun Or Rashid", "01555000704", "CH-889301", d(-1), d(1), "Split in 4 trucks of 500 bags.", "erp"),
    ]
    conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", orders)

    payments = [
        (1, d(-3), 250000, "Bank deposit (Dutch-Bangla Bank)", "DBBL-TRX-77120", "verified"),
        (1, d(0), 180000, "BEFTN", "BEFTN-552981", "pending_verification"),
        (2, d(-15), 50000, "Bank deposit (Islami Bank)", "IBBL-44102", "verified"),
        (3, d(-2), 1100000, "RTGS", "RTGS-90031", "verified"),
    ]
    conn.executemany(
        "INSERT INTO payments (customer_id, paid_on, amount_bdt, method, reference, status) VALUES (?,?,?,?,?,?)",
        payments,
    )


# ------------------------------------------------------------------ lookups used by tools


def find_customer(phone: str) -> dict | None:
    phone = normalize_phone(phone)
    with _connect() as conn:
        c = conn.execute("SELECT * FROM customers WHERE phone = ?", (phone,)).fetchone()
        if not c:
            return None
        cust = dict(c)
        cust["recent_orders"] = _rows(
            conn.execute(
                "SELECT id, product_code, bags, status, ordered_at, eta FROM orders WHERE customer_id = ? ORDER BY ordered_at DESC LIMIT 5",
                (cust["id"],),
            )
        )
        cust["open_tickets"] = _rows(
            conn.execute(
                "SELECT id, category, description, created_at FROM tickets WHERE customer_phone = ? AND status = 'open'",
                (phone,),
            )
        )
    if cust["type"] in ("dealer", "retailer"):
        cust["available_credit_bdt"] = cust["credit_limit_bdt"] - cust["outstanding_bdt"]
    return cust


def list_products() -> list[dict]:
    with _connect() as conn:
        return _rows(conn.execute("SELECT * FROM products"))


def get_price(product_code: str, district: str | None, bags: int | None) -> dict:
    with _connect() as conn:
        p = conn.execute("SELECT * FROM products WHERE code = ?", (product_code.upper(),)).fetchone()
        if not p:
            return {"error": f"Unknown product {product_code}. Products: PCC, OPC, PCC-BULK."}
        p = dict(p)
        z = None
        if district:
            z = conn.execute("SELECT * FROM zones WHERE lower(district) = lower(?)", (district.strip(),)).fetchone()
    transport = z["transport_per_bag_bdt"] if z else None
    result = {
        "product": p["name"],
        "dealer_price_per_bag_ex_factory": p["dealer_price_bdt"],
        "retail_mrp_per_bag_dhaka": p["retail_mrp_bdt"],
        "district": district,
        "zone": z["zone"] if z else "unknown district - ask the caller for the nearest district",
        "transport_per_bag": transport,
        "delivered_dealer_price_per_bag": p["dealer_price_bdt"] + transport if transport is not None else None,
        "lead_time_days": z["lead_time_days"] if z else None,
        "price_valid": "Sample prices, valid this week. Prices can change with market; confirm before payment.",
    }
    if bags and transport is not None and product_code.upper() != "PCC-BULK":
        unit = p["dealer_price_bdt"] + transport
        discount = 5 if bags >= 1000 else (3 if bags >= 500 else 0)
        result.update(
            {
                "bags": bags,
                "volume_discount_per_bag": discount,
                "estimated_total_bdt": bags * (unit - discount),
                "trucks_needed": math.ceil(bags / 600),
            }
        )
    return result


def find_dealers(district: str, upazila: str | None = None) -> list[dict]:
    with _connect() as conn:
        rows = _rows(
            conn.execute(
                "SELECT shop_name, owner, phone, district, upazila, address, stock_status, opens FROM dealers "
                "WHERE lower(district) = lower(?) ORDER BY stock_status <> 'in stock', id",
                (district.strip(),),
            )
        )
    if upazila:
        near = [r for r in rows if upazila.strip().lower() in (r["upazila"] or "").lower()]
        rows = near + [r for r in rows if r not in near]
    return rows[:4]


def get_order(order_id: str) -> dict | None:
    oid = normalize_order_id(order_id)
    with _connect() as conn:
        row = conn.execute(
            "SELECT o.*, c.name AS customer_name, c.phone AS customer_phone, p.name AS product_name "
            "FROM orders o LEFT JOIN customers c ON c.id = o.customer_id LEFT JOIN products p ON p.code = o.product_code "
            "WHERE o.id = ?",
            (oid,),
        ).fetchone()
    return dict(row) if row else None


def orders_for_phone(phone: str) -> list[dict]:
    phone = normalize_phone(phone)
    with _connect() as conn:
        return _rows(
            conn.execute(
                "SELECT o.id, o.product_code, o.bags, o.status, o.ordered_at, o.eta, o.truck_no, o.driver_phone "
                "FROM orders o JOIN customers c ON c.id = o.customer_id WHERE c.phone = ? ORDER BY o.ordered_at DESC LIMIT 5",
                (phone,),
            )
        )


def place_order(phone: str, product_code: str, bags: int, delivery_address: str | None, preferred_date: str | None) -> dict:
    cust = find_customer(phone)
    if not cust or cust["type"] not in ("dealer", "retailer", "contractor"):
        return {"ok": False, "reason": "Only registered dealers, retailers and project customers can order directly. Individuals buy from a dealer."}
    price = get_price(product_code, cust["district"], bags)
    if "error" in price:
        return {"ok": False, "reason": price["error"]}
    if bags < 100:
        return {"ok": False, "reason": "Minimum direct order is 100 bags."}
    total = price.get("estimated_total_bdt") or 0
    status, note = "draft", "Draft created by AI agent; must be read back and confirmed by the caller."
    credit_warning = None
    if cust["type"] in ("dealer", "retailer") and total > cust["available_credit_bdt"]:
        credit_warning = f"Exceeds available credit ({cust['available_credit_bdt']} BDT): needs payment or credit approval."
        note += " " + credit_warning
    with _connect() as conn:
        last = conn.execute("SELECT id FROM orders ORDER BY rowid DESC LIMIT 1").fetchone()
        n = int("".join(ch for ch in (last[0] if last else "") if ch.isdigit()) or 50300) + 1
        while conn.execute("SELECT 1 FROM orders WHERE id = ?", (f"AC-{n}",)).fetchone():
            n += 1
        oid = f"AC-{n}"
        conn.execute(
            "INSERT INTO orders (id, customer_id, product_code, bags, amount_bdt, status, delivery_address, source_depot, "
            "ordered_at, eta, note, created_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (oid, cust["id"], product_code.upper(), bags, total, status, delivery_address or cust["address"],
             "Main factory", datetime.now().date().isoformat(), preferred_date, note, "ai_agent"),
        )
    return {"ok": True, "order_id": oid, "status": "draft_not_sent_yet",
            "read_back_to_caller": {"product": price["product"], "bags": bags, "delivery_address": delivery_address or cust["address"],
                                    "preferred_date": preferred_date, "estimated_total_bdt": total,
                                    "lead_time_days": price.get("lead_time_days"), "credit_warning": credit_warning},
            "next_step": "Read these details back to the caller and ask for a clear yes. Only then call confirm_order. "
                         "If they change anything, call place_order again with the corrected details."}


def confirm_order(phone: str, order_id: str) -> dict:
    """Second step: the caller said yes to the read-back. Sends the draft to the sales team."""
    oid = normalize_order_id(order_id)
    with _connect() as conn:
        row = conn.execute(
            "SELECT o.id, o.status, o.note FROM orders o JOIN customers c ON c.id = o.customer_id WHERE o.id = ? AND c.phone = ?",
            (oid, normalize_phone(phone)),
        ).fetchone()
        if not row:
            return {"ok": False, "reason": f"No draft order {oid} for this caller."}
        if row["status"] != "draft":
            return {"ok": False, "reason": f"Order {oid} is already {row['status']}."}
        note = row["note"].replace("Draft created by AI agent; must be read back and confirmed by the caller.",
                                   "Confirmed by caller on AI call; sales team confirms within 2 working hours.")
        conn.execute("UPDATE orders SET status = 'pending_confirmation', note = ? WHERE id = ?", (note, oid))
    return {"ok": True, "order_id": oid, "status": "pending_confirmation",
            "result": "Sent to the sales team; they confirm within 2 working hours."}


def discard_unconfirmed_drafts(phone: str) -> int:
    """At call end: drafts the caller never confirmed are cancelled."""
    with _connect() as conn:
        cur = conn.execute(
            "UPDATE orders SET status = 'cancelled', note = note || ' Cancelled: caller did not confirm.' "
            "WHERE status = 'draft' AND customer_id = (SELECT id FROM customers WHERE phone = ?)",
            (normalize_phone(phone),),
        )
        return cur.rowcount


def account_statement(phone: str) -> dict | None:
    cust = find_customer(phone)
    if not cust or cust["type"] not in ("dealer", "retailer", "contractor"):
        return None
    with _connect() as conn:
        pays = _rows(
            conn.execute(
                "SELECT paid_on, amount_bdt, method, reference, status FROM payments WHERE customer_id = ? ORDER BY paid_on DESC LIMIT 5",
                (cust["id"],),
            )
        )
    return {
        "name": cust["name"],
        "business": cust["business_name"],
        "dealer_code": cust["dealer_code"],
        "credit_limit_bdt": cust["credit_limit_bdt"],
        "outstanding_bdt": cust["outstanding_bdt"],
        "available_credit_bdt": cust.get("available_credit_bdt"),
        "recent_payments": pays,
    }


# ------------------------------------------------------------------ actions used by tools


def create_ticket(customer_phone, category, description, priority="normal", order_id=None, needs_human=False) -> int:
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO tickets (customer_phone, order_id, category, description, priority, needs_human, created_at) VALUES (?,?,?,?,?,?,?)",
            (normalize_phone(customer_phone), order_id, category, description, priority, 1 if needs_human else 0, _now()),
        )
        return cur.lastrowid


def request_site_visit(customer_phone, contact_name, location, project_type, purpose, preferred_date) -> int:
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO site_visits (customer_phone, contact_name, location, project_type, purpose, preferred_date, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (normalize_phone(customer_phone), contact_name, location, project_type, purpose, preferred_date, _now()),
        )
        return cur.lastrowid


def schedule_callback(customer_phone, department, reason, preferred_time) -> int:
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO callbacks (customer_phone, department, reason, preferred_time, created_at) VALUES (?,?,?,?,?)",
            (normalize_phone(customer_phone), department, reason, preferred_time, _now()),
        )
        return cur.lastrowid


def send_sms(to_phone, body) -> int:
    """Prototype: SMS is NOT really sent, only stored in the outbox table."""
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO sms_outbox (to_phone, body, created_at) VALUES (?,?,?)",
            (normalize_phone(to_phone), body, _now()),
        )
        return cur.lastrowid


# ------------------------------------------------------------------ guardrail flags


def create_guardrail_flag(call_id, action, sentence, status) -> int:
    with _connect() as conn:
        return conn.execute(
            "INSERT INTO guardrail_flags (call_id, action, sentence, status, created_at) VALUES (?,?,?,?,?)",
            (call_id, action, sentence, status, _now()),
        ).lastrowid


def update_guardrail_flag(flag_id, status, note) -> None:
    with _connect() as conn:
        conn.execute("UPDATE guardrail_flags SET status = ?, note = ? WHERE id = ?", (status, note, flag_id))


def close_checking_flags(call_id) -> None:
    """Call ended before a correction could be verified."""
    with _connect() as conn:
        conn.execute(
            "UPDATE guardrail_flags SET status = 'needs_review', note = 'call ended before the correction was verified' "
            "WHERE call_id = ? AND status = 'checking'",
            (call_id,),
        )


# ------------------------------------------------------------------ calls + usage


def start_call(caller_phone: str) -> int:
    with _connect() as conn:
        return conn.execute(
            "INSERT INTO calls (caller_phone, started_at) VALUES (?, ?)", (normalize_phone(caller_phone), _now())
        ).lastrowid


def end_call(call_id: int, transcript: list, summary: str | None = None) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE calls SET ended_at = ?, transcript_json = ?, summary = ? WHERE id = ?",
            (_now(), json.dumps(transcript, ensure_ascii=False, default=str), summary, call_id),
        )


def last_calls(phone: str, n: int = 2) -> list[dict]:
    with _connect() as conn:
        return _rows(conn.execute(
            "SELECT id, started_at, ended_at, summary FROM calls WHERE caller_phone = ? AND summary IS NOT NULL "
            "ORDER BY id DESC LIMIT ?", (normalize_phone(phone), n)))


def record_usage(call_id, ts, prompt, completion, in_audio, out_audio, cost_usd) -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT INTO usage (call_id, ts, prompt_tokens, completion_tokens, input_audio_tokens, output_audio_tokens, cost_usd) "
            "VALUES (?,?,?,?,?,?,?)",
            (call_id, ts, prompt, completion, in_audio, out_audio, cost_usd),
        )


def usage_totals(since_ts: float, call_id: int | None = None) -> dict:
    q = ("SELECT COUNT(*) AS turns, COALESCE(SUM(prompt_tokens),0) AS prompt, COALESCE(SUM(completion_tokens),0) AS completion, "
         "COALESCE(SUM(input_audio_tokens),0) AS in_audio, COALESCE(SUM(output_audio_tokens),0) AS out_audio, "
         "COALESCE(SUM(cost_usd),0) AS cost_usd FROM usage WHERE ts >= ?")
    args: list = [since_ts]
    if call_id is not None:
        q += " AND call_id = ?"
        args.append(call_id)
    with _connect() as conn:
        r = dict(conn.execute(q, args).fetchone())
        r["calls"] = conn.execute(
            "SELECT COUNT(DISTINCT call_id) FROM usage WHERE ts >= ?" + (" AND call_id = ?" if call_id is not None else ""), args
        ).fetchone()[0]
    return r


# ------------------------------------------------------------------ dashboard


def personas() -> list[dict]:
    with _connect() as conn:
        rows = _rows(conn.execute("SELECT name, phone, type, business_name, district FROM customers ORDER BY id LIMIT 5"))
    rows.append({"name": "New / unknown caller", "phone": "01300000999", "type": "unknown", "business_name": None, "district": None})
    return rows


def activity() -> dict:
    with _connect() as conn:
        return {
            "guardrail": _rows(conn.execute("SELECT * FROM guardrail_flags ORDER BY id DESC LIMIT 15")),
            "tickets": _rows(conn.execute("SELECT * FROM tickets ORDER BY id DESC LIMIT 15")),
            "orders": _rows(conn.execute("SELECT id, product_code, bags, amount_bdt, status, ordered_at, note FROM orders WHERE created_by = 'ai_agent' ORDER BY rowid DESC LIMIT 10")),
            "site_visits": _rows(conn.execute("SELECT * FROM site_visits ORDER BY id DESC LIMIT 10")),
            "callbacks": _rows(conn.execute("SELECT * FROM callbacks ORDER BY id DESC LIMIT 10")),
            "sms": _rows(conn.execute("SELECT * FROM sms_outbox ORDER BY id DESC LIMIT 10")),
            "calls": _rows(conn.execute("SELECT id, caller_phone, started_at, ended_at, summary FROM calls ORDER BY id DESC LIMIT 10")),
        }
