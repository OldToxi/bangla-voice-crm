"""Company-sized fake CRM for speed testing (CRM_DATASET=real).

Sized like a mid-size Bangladeshi cement brand selling ~1.2 million tonnes (~24 million bags) a year,
with 3 years of order history and 1 year of call-centre history. ALL DATA IS GENERATED: names, phone
numbers, balances and orders are random. The 5 demo callers (ids 1-5) and their scripted orders stay as
they are, so every demo phrase and test still works.

Run directly to (re)build data/anwar_crm_real.sqlite3:  python seed_real.py
"""

import random
import sqlite3
from datetime import date, datetime, timedelta

YEARS_ORDERS = 3
DAYS_CALLS = 365
CALLS_PER_DAY = 350

N_DISTRIBUTORS = 450      # type dealer: 25-60 orders a year, 300-1200 bags (truck = 600)
N_RETAILERS = 5_500       # type retailer (sub-dealers): 3-9 orders a year, 100-300 bags
N_CONTRACTORS = 2_200     # project customers: 1-3 orders a year, 300-3000 bags
N_ENGINEERS = 1_200
N_INDIVIDUALS = 38_000    # people who have called the hotline before

# 64 districts: (district, zone, transport per bag, lead time days, depot)
DISTRICTS = [
    ("Kishoreganj", "Dhaka", 12, "2", "Main factory"), ("Madaripur", "South", 14, "2", "Main factory"),
    ("Rajbari", "South", 14, "2", "Main factory"), ("Gopalganj", "South", 16, "2-3", "Main factory"),
    ("Shariatpur", "South", 14, "2", "Main factory"),
    ("Lakshmipur", "Chattogram", 16, "2-3", "Chattogram depot"), ("Chandpur", "Chattogram", 12, "2", "Main factory"),
    ("Brahmanbaria", "Chattogram", 12, "2", "Main factory"), ("Rangamati", "Chattogram", 28, "3-4", "Chattogram depot"),
    ("Khagrachhari", "Chattogram", 30, "3-4", "Chattogram depot"), ("Bandarban", "Chattogram", 30, "3-4", "Chattogram depot"),
    ("Pabna", "North", 18, "2-3", "Bogura depot"), ("Sirajganj", "North", 16, "2-3", "Bogura depot"),
    ("Natore", "North", 20, "3", "Bogura depot"), ("Naogaon", "North", 22, "3", "Bogura depot"),
    ("Chapainawabganj", "North", 24, "3", "Bogura depot"), ("Joypurhat", "North", 20, "3", "Bogura depot"),
    ("Satkhira", "South", 22, "3", "Khulna depot"), ("Bagerhat", "South", 20, "3", "Khulna depot"),
    ("Kushtia", "South", 20, "3", "Khulna depot"), ("Jhenaidah", "South", 20, "3", "Khulna depot"),
    ("Magura", "South", 18, "2-3", "Khulna depot"), ("Narail", "South", 18, "2-3", "Khulna depot"),
    ("Chuadanga", "South", 22, "3", "Khulna depot"), ("Meherpur", "South", 24, "3", "Khulna depot"),
    ("Patuakhali", "South", 24, "3", "Khulna depot"), ("Bhola", "South", 26, "3-4", "Khulna depot"),
    ("Pirojpur", "South", 22, "3", "Khulna depot"), ("Jhalokati", "South", 22, "3", "Khulna depot"),
    ("Barguna", "South", 26, "3-4", "Khulna depot"),
    ("Habiganj", "Sylhet", 18, "2-3", "Sylhet depot"), ("Sunamganj", "Sylhet", 24, "3", "Sylhet depot"),
    ("Thakurgaon", "North", 28, "3-4", "Bogura depot"), ("Panchagarh", "North", 30, "3-4", "Bogura depot"),
    ("Nilphamari", "North", 26, "3-4", "Bogura depot"), ("Lalmonirhat", "North", 26, "3-4", "Bogura depot"),
    ("Kurigram", "North", 28, "3-4", "Bogura depot"), ("Gaibandha", "North", 22, "3", "Bogura depot"),
    ("Jamalpur", "North", 14, "2-3", "Main factory"), ("Sherpur", "North", 16, "2-3", "Main factory"),
    ("Netrokona", "North", 16, "2-3", "Main factory"),
]
DEPOT_BY_ZONE = {"Dhaka": "Main factory", "Chattogram": "Chattogram depot", "Sylhet": "Sylhet depot",
                 "North": "Bogura depot", "South": "Khulna depot"}

UPAZILAS = {
    "Dhaka": ["Mirpur", "Uttara", "Jatrabari", "Mohammadpur", "Badda", "Savar", "Keraniganj", "Demra", "Tejgaon", "Dhamrai"],
    "Gazipur": ["Tongi", "Gazipur Sadar", "Kaliakair", "Sreepur", "Kapasia", "Kaliganj"],
    "Narayanganj": ["Fatullah", "Siddhirganj", "Rupganj", "Sonargaon", "Araihazar", "Bandar"],
    "Chattogram": ["Double Mooring", "Hathazari", "Patiya", "Sitakunda", "Panchlaish", "Bakalia", "Mirsharai", "Anwara"],
    "Cumilla": ["Cumilla Sadar", "Laksam", "Chauddagram", "Daudkandi", "Debidwar", "Muradnagar"],
    "Sylhet": ["Sylhet Sadar", "Beanibazar", "Golapganj", "Companiganj", "Jaintiapur"],
    "Rajshahi": ["Boalia", "Paba", "Godagari", "Bagha", "Puthia"],
    "Khulna": ["Sonadanga", "Khalishpur", "Dumuria", "Phultala", "Rupsha"],
    "Bogura": ["Bogura Sadar", "Sherpur", "Shibganj", "Dhunat", "Gabtali"],
    "Mymensingh": ["Mymensingh Sadar", "Trishal", "Bhaluka", "Muktagachha", "Gafargaon"],
    "Rangpur": ["Rangpur Sadar", "Mithapukur", "Pirganj", "Badarganj"],
    "Barishal": ["Barishal Sadar", "Bakerganj", "Gournadi", "Babuganj"],
}
SPOTS = ["Bazar", "Bus Stand", "Station Road", "College Road", "Chowrasta", "Main Road", "Bypass", "Hat",
         "Thana Road", "Ghat", "Mor", "Bridge Road"]

MALE = ["Abdul", "Md. Rafiq", "Kamal", "Jamal", "Habib", "Shafiq", "Mizan", "Nurul", "Faruk", "Delwar", "Anwar",
        "Saiful", "Monir", "Rezaul", "Shahin", "Jashim", "Belal", "Golam", "Harun", "Selim", "Rubel", "Sohel",
        "Mahbub", "Mostafa", "Aminul", "Tofazzal", "Abul", "Shamsul", "Zahid", "Ripon", "Kawsar", "Masud",
        "Liton", "Alamgir", "Iqbal", "Sharif", "Tareq", "Arif", "Nazmul", "Rakib", "Sabbir", "Tanvir", "Imran",
        "Mamun", "Babul", "Khokon", "Shahidul", "Mofiz", "Enamul", "Ashraf"]
FEMALE = ["Shirin", "Nasrin", "Farhana", "Rokeya", "Salma", "Shahnaz", "Taslima", "Rina", "Nazma", "Sultana",
          "Ayesha", "Fatema", "Rehana", "Sabina", "Jesmin", "Moushumi", "Lipi", "Sharmin", "Tania", "Rumana"]
LAST = ["Hossain", "Rahman", "Islam", "Uddin", "Ahmed", "Alam", "Karim", "Miah", "Haque", "Chowdhury", "Sarker",
        "Mollah", "Sheikh", "Talukder", "Bhuiyan", "Khan", "Akter", "Begum", "Siddique", "Mridha", "Howlader",
        "Pramanik", "Mondal", "Biswas", "Kabir", "Hasan", "Ali", "Babu", "Bepari", "Patwary"]
SHOP_FIRST = ["Maa", "Bismillah", "Al-Madina", "Rahima", "Bhai Bhai", "Sonali", "Padma", "Meghna", "Jamuna", "Rupali",
              "Nirman", "Babar", "Shapla", "Madina", "Haji", "Desh", "Shahjalal", "Ittefaq", "Janata", "Allahar Dan"]
SHOP_LAST = ["Traders", "Enterprise", "Building Materials", "Cement House", "Hardware", "Store", "Nirman Bitan",
             "Steel & Cement", "Corporation", "Cement Point"]
FIRMS = ["Builders Ltd", "Construction", "Engineering Ltd", "Developers", "Properties Ltd", "Housing Ltd", "Associates"]

TICKET_CATS = [("late_delivery", 26), ("damaged_bags", 22), ("payment", 14), ("documents", 9), ("order_change", 9),
               ("quality", 8), ("other", 6), ("fake_or_short_weight", 3), ("behaviour", 2), ("fraud_alert", 1)]
TICKET_TEXT = {
    "late_delivery": "Truck not arrived by promised date for order {o}.",
    "damaged_bags": "{n} torn/wet bags in order {o}.",
    "payment": "Deposit of {a} BDT not reflected in ledger.",
    "documents": "Needs VAT challan / invoice copy for order {o}.",
    "order_change": "Wants to change quantity / delivery address for order {o}.",
    "quality": "Says cement is setting slowly; batch no. on bag reported.",
    "other": "General query forwarded to sales.",
    "fake_or_short_weight": "Suspects short-weight bags (about 47 kg) from local shop.",
    "behaviour": "Complaint about delivery driver behaviour.",
    "fraud_alert": "Someone asked for payment to a personal bKash number in company name.",
}
CALL_SUMMARY = [
    ("Asked order status of {o}; told {s}.", 30), ("Asked dealer price of PCC for {d}.", 18),
    ("Asked nearest dealer in {d}; given 2 shops.", 14), ("Asked account balance; outstanding read out.", 10),
    ("Asked bags needed for a roof slab; estimate given.", 8), ("Complaint about torn bags; ticket created.", 6),
    ("Placed draft order; caller confirmed.", 5), ("Asked PCC vs OPC for house building.", 5),
    ("Callback requested from Dealer Accounts.", 4),
]
CALLBACK_DEPTS = ["Sales", "Dealer Accounts", "Logistics", "Technical Support", "Quality", "Project Sales",
                  "Dealership Development"]


def _wchoice(rng, pairs):
    items, weights = zip(*pairs)
    return rng.choices(items, weights=weights)[0]


def seed(conn: sqlite3.Connection, rnd_seed: int = 42) -> None:
    rng = random.Random(rnd_seed)
    today = date.today()
    t0 = datetime.now()

    # ---- zones: the demo has 23 districts; add the other 41
    conn.executemany("INSERT OR IGNORE INTO zones VALUES (?,?,?,?)", [d[:4] for d in DISTRICTS])
    zones = {r[0]: (r[1], r[2]) for r in conn.execute("SELECT district, zone, transport_per_bag_bdt FROM zones")}
    districts = list(zones)
    # Dhaka-side districts buy far more cement
    dweights = [12 if d in ("Dhaka",) else 6 if d in ("Gazipur", "Narayanganj", "Chattogram") else
                3 if zones[d][0] in ("Dhaka", "Chattogram") else 1.5 for d in districts]

    used = {r[0] for r in conn.execute("SELECT phone FROM customers")} | {r[0] for r in conn.execute("SELECT phone FROM dealers")}

    def phone():
        while True:
            p = rng.choice("3456789")
            p = f"01{p}{rng.randrange(10**8):08d}"
            if p not in used:
                used.add(p)
                return p

    def person():
        if rng.random() < 0.12:
            return f"{rng.choice(FEMALE)} {rng.choice(LAST)}"
        return f"{rng.choice(MALE)} {rng.choice(LAST)}"

    def place():
        d = rng.choices(districts, weights=dweights)[0]
        up = rng.choice(UPAZILAS.get(d, [f"{d} Sadar"]))
        return d, up, f"{up} {rng.choice(SPOTS)}, {d}"

    def since(max_years=12):
        return (today - timedelta(days=rng.randint(30, 365 * max_years))).isoformat()

    # ---- customers
    customers, dealers = [], []
    cid = 5
    dist_ids, ret_ids, con_ids, others = [], [], [], []
    for kind, n in (("dealer", N_DISTRIBUTORS), ("retailer", N_RETAILERS), ("contractor", N_CONTRACTORS),
                    ("engineer", N_ENGINEERS), ("individual", N_INDIVIDUALS)):
        for _ in range(n):
            cid += 1
            name, ph = person(), phone()
            d, up, addr = place()
            biz, code, limit, owed, note = None, None, 0, 0, None
            if kind == "dealer":
                biz = f"{rng.choice(SHOP_FIRST)} {rng.choice(SHOP_LAST)}"
                code = f"AD-{cid:04d}"
                limit = rng.choice([1_500_000, 2_000_000, 3_000_000, 4_000_000, 5_000_000, 8_000_000])
                owed = int(limit * rng.uniform(0.2, 1.05)) // 500 * 500
                note = f"Distributor. About {rng.randint(1, 5)} trucks a week."
                dist_ids.append(cid)
            elif kind == "retailer":
                biz = f"{rng.choice(SHOP_FIRST)} {rng.choice(SHOP_LAST)}"
                code = f"SD-{cid:05d}"
                limit = rng.choice([100_000, 200_000, 300_000, 500_000])
                owed = int(limit * rng.uniform(0, 1.1)) // 500 * 500
                ret_ids.append(cid)
            elif kind == "contractor":
                biz = f"{name.split()[-1]} {rng.choice(FIRMS)}"
                note = f"{rng.choice(['6', '8', '10', '12', '14'])}-storey project in {up}."
                con_ids.append(cid)
            elif kind == "engineer":
                name = "Engr. " + name
                biz = f"{rng.choice(LAST)} {rng.choice(['Consultants', 'Design Studio', 'Structural Associates'])}"
                others.append(cid)
            else:
                note = rng.choice(["Building a 2-storey house.", "Building a 3-storey family house.",
                                   "Roof casting next month.", "Boundary wall and floor work.", None])
                others.append(cid)
            customers.append((cid, name, ph, kind, biz, code, d, up, addr, limit, owed, since(),
                              rng.choice(["Bangla", "Bangla", "Banglish", "English"]), note))
            if kind in ("dealer", "retailer"):
                stock = _wchoice(rng, [("in stock", 80), ("low stock", 15), ("out of stock (restock in 2 days)", 5)])
                dealers.append((biz, name, ph, d, up, addr, stock, rng.choice(["8am-9pm", "9am-9pm", "8am-10pm", "9am-8pm"])))
    conn.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", customers)
    conn.executemany("INSERT INTO dealers (shop_name, owner, phone, district, upazila, address, stock_status, opens) "
                     "VALUES (?,?,?,?,?,?,?,?)", dealers)
    cust = {c[0]: c for c in customers}
    cust.update({r[0]: tuple(r) for r in conn.execute("SELECT * FROM customers WHERE id <= 5")})

    # ---- orders: per-customer schedules, then sorted by date so ids rise with time
    start = today - timedelta(days=365 * YEARS_ORDERS)
    plan = []  # (day, customer_id, product, bags)

    def schedule(ids, per_year, bag_range, opc_share, stop_before=0):
        for c in ids:
            rate = per_year(c)
            day = start + timedelta(days=rng.randint(0, 20))
            last = today - timedelta(days=stop_before)
            while day <= last:
                bags = rng.choice(bag_range)
                prod = "OPC" if rng.random() < opc_share else ("PCC-BULK" if rng.random() < 0.02 and bags >= 600 else "PCC")
                plan.append((day, c, prod, bags))
                day += timedelta(days=max(1, int(rng.expovariate(rate / 365))))

    schedule(dist_ids, lambda c: rng.uniform(25, 60), [300, 400, 500, 600, 600, 600, 900, 1200], 0.25)
    schedule([1], lambda c: 130, [400, 600, 600, 900, 1200], 0.3, stop_before=10)   # Haque Enterprise: 2-3 trucks/week
    schedule(ret_ids, lambda c: rng.uniform(3, 9), [100, 100, 150, 200, 200, 300], 0.1)
    schedule([2], lambda c: 10, [100, 150, 200], 0.1, stop_before=10)
    schedule(con_ids, lambda c: rng.uniform(1, 3), [300, 500, 800, 1000, 1500, 3000], 0.6)
    schedule([3], lambda c: 6, [1000, 2000], 0.7, stop_before=10)
    plan.sort(key=lambda r: r[0])

    prices = {r[0]: r[1] for r in conn.execute("SELECT code, dealer_price_bdt FROM products")}
    statuses_recent = [("delivered", 35), ("dispatched", 25), ("loading", 10), ("confirmed", 15), ("pending_confirmation", 15)]
    orders, next_id = [], 100_001
    for day, c, prod, bags in plan:
        d = cust[c][6]
        zone, transport = zones.get(d, ("Dhaka", 0))
        age = (today - day).days
        status = _wchoice(rng, statuses_recent) if age <= 3 else ("cancelled" if rng.random() < 0.02 else "delivered")
        qty_price = prices[prod] * (bags / 20 if prod == "PCC-BULK" else bags) + (0 if prod == "PCC-BULK" else transport * bags)
        moving = status in ("dispatched", "delivered", "loading")
        ch = rng.randint(100_000, 999_999)
        orders.append((
            f"AC-{next_id}", c, prod, bags, int(qty_price), status, cust[c][8], DEPOT_BY_ZONE[zone],
            f"{rng.choice(['Dhaka Metro', 'Chatta Metro', 'Dhaka', 'Sylhet', 'Bogura', 'Khulna'])}-Ta {rng.randint(11, 24)}-{rng.randint(1000, 9999)}" if moving else None,
            person() if moving else None, phone() if moving and age <= 3 else None,
            f"CH-{ch}" if moving else None, day.isoformat(),
            (day + timedelta(days=int(rng.choice(["1", "2", "3"])))).isoformat(),
            "Split in trucks of 600 bags." if bags > 600 else "", "erp"))
        next_id += 1
        if len(orders) >= 20_000:
            conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", orders)
            orders.clear()
    conn.executemany("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", orders)

    # ---- payments: distributors weekly, retailers/contractors after most orders
    pays = []
    methods = ["Bank deposit (Dutch-Bangla Bank)", "Bank deposit (Islami Bank)", "BEFTN", "RTGS", "Bank deposit (Sonali Bank)",
               "Bank deposit (BRAC Bank)", "Cheque", "bKash merchant"]
    for c in dist_ids + [1]:
        day = start + timedelta(days=rng.randint(0, 7))
        while day <= today - timedelta(days=4 if c == 1 else 0):
            amt = rng.choice([100_000, 150_000, 200_000, 250_000, 300_000, 500_000])
            pays.append((c, day.isoformat(), amt, rng.choice(methods), f"TRX-{rng.randint(10**7, 10**8 - 1)}",
                         "pending_verification" if (today - day).days < 1 else "verified"))
            day += timedelta(days=rng.randint(4, 10))
    for day, c, prod, bags in plan:
        if c in (1,) or cust[c][3] == "dealer" or rng.random() > 0.85:
            continue
        pd = day + timedelta(days=rng.randint(0, 20))
        if pd <= today:
            pays.append((c, pd.isoformat(), int(prices[prod] * bags * rng.uniform(0.5, 1.0)) // 1000 * 1000,
                         rng.choice(methods), f"TRX-{rng.randint(10**7, 10**8 - 1)}",
                         "pending_verification" if (today - pd).days < 1 else "verified"))
    pays.sort(key=lambda r: r[1])
    conn.executemany("INSERT INTO payments (customer_id, paid_on, amount_bdt, method, reference, status) VALUES (?,?,?,?,?,?)", pays)

    # ---- tickets (~1 per 12 orders), mostly closed
    tickets = []
    for day, c, prod, bags in rng.sample(plan, len(plan) // 12):
        cat = _wchoice(rng, TICKET_CATS)
        created = datetime.combine(day + timedelta(days=rng.randint(0, 4)), datetime.min.time()) + timedelta(minutes=rng.randint(480, 1260))
        if created.date() > today:
            continue
        age = (today - created.date()).days
        text = TICKET_TEXT[cat].format(o="(order on file)", n=rng.randint(2, 20), a=rng.choice([50_000, 120_000, 250_000]))
        tickets.append((cust[c][2], None, cat, text, rng.choice(["normal", "normal", "low", "high"]),
                        "open" if age < 3 and rng.random() < 0.7 else "closed", 1 if cat in ("fraud_alert", "behaviour") else 0,
                        created.isoformat(timespec="seconds")))
    tickets.sort(key=lambda r: r[7])
    conn.executemany("INSERT INTO tickets (customer_phone, order_id, category, description, priority, status, needs_human, created_at) "
                     "VALUES (?,?,?,?,?,?,?,?)", tickets)

    # ---- call-centre history: ~350 calls a day for a year, with the short summaries Mitu sees
    caller_pool = [(c, 40) for c in dist_ids[:200]] + [(c, 3) for c in ret_ids] + [(c, 2) for c in con_ids] + [(c, 1) for c in others]
    pool_ids, pool_w = zip(*caller_pool)
    calls, cbs, sms = [], [], []
    for back in range(DAYS_CALLS, 0, -1):
        day = today - timedelta(days=back)
        n = int(CALLS_PER_DAY * (0.55 if day.weekday() == 4 else 1.0) * rng.uniform(0.8, 1.2))   # Friday is quiet
        callers = rng.choices(pool_ids, weights=pool_w, k=n)
        for c in callers:
            st = datetime.combine(day, datetime.min.time()) + timedelta(seconds=rng.randint(9 * 3600, 21 * 3600))
            en = st + timedelta(seconds=int(rng.lognormvariate(5.0, 0.5)))      # median ~2.5 min
            summ = _wchoice(rng, CALL_SUMMARY).format(o="an order", s=rng.choice(["dispatched", "delivered", "loading"]),
                                                      d=cust[c][6])
            calls.append((cust[c][2], st.isoformat(timespec="seconds"), en.isoformat(timespec="seconds"), None, summ))
            if "Callback" in summ:
                cbs.append((cust[c][2], "Dealer Accounts", "Wants ledger reconciliation.", "after 3pm", "done",
                            st.isoformat(timespec="seconds")))
            elif rng.random() < 0.25:
                sms.append((cust[c][2], "Anwar Cement: details as discussed on your call. Hotline 16xxx.", en.isoformat(timespec="seconds")))
        if len(calls) >= 20_000:
            conn.executemany("INSERT INTO calls (caller_phone, started_at, ended_at, transcript_json, summary) VALUES (?,?,?,?,?)", calls)
            calls.clear()
    conn.executemany("INSERT INTO calls (caller_phone, started_at, ended_at, transcript_json, summary) VALUES (?,?,?,?,?)", calls)
    conn.executemany("INSERT INTO callbacks (customer_phone, department, reason, preferred_time, status, created_at) VALUES (?,?,?,?,?,?)", cbs)
    conn.executemany("INSERT INTO sms_outbox (to_phone, body, created_at) VALUES (?,?,?)", sms)

    visits = []
    for c in rng.sample(con_ids, 1500) + rng.sample(others, 2000):
        d = (today - timedelta(days=rng.randint(0, 365))).isoformat()
        visits.append((cust[c][2], cust[c][1], cust[c][8], rng.choice(["Residential building", "Roof casting", "Factory shed", "Bridge"]),
                       rng.choice(["Mix design advice", "Quality complaint check", "Project quotation", "Curing training"]),
                       d, "done" if d < today.isoformat() else "requested", d + "T10:00:00"))
    conn.executemany("INSERT INTO site_visits (customer_phone, contact_name, location, project_type, purpose, preferred_date, status, created_at) "
                     "VALUES (?,?,?,?,?,?,?,?)", visits)
    conn.commit()
    print(f"seed_real: built in {(datetime.now() - t0).total_seconds():.0f}s", flush=True)


if __name__ == "__main__":
    import os
    os.environ["CRM_DATASET"] = "real"
    import crm_db
    if crm_db.DB_PATH.exists():
        crm_db.DB_PATH.unlink()
    crm_db.init_db()
    with sqlite3.connect(crm_db.DB_PATH) as c:
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"):
            print(f"  {t:<16}{c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]:>10,}")
    print(f"  file: {crm_db.DB_PATH} ({crm_db.DB_PATH.stat().st_size / 1e6:.0f} MB)")
