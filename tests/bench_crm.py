"""Speed of every CRM lookup Mitu's tools use: demo data vs company-sized data (with and without indexes).
Usage: python tests/bench_crm.py     (build the big data first: python app/seed_real.py)"""
import random, shutil, sqlite3, statistics, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
import crm_db  # noqa: E402

N = 300
rng = random.Random(7)


def sample(db):
    c = sqlite3.connect(db)
    phones = [r[0] for r in c.execute("SELECT phone FROM customers WHERE type IN ('dealer','retailer','contractor') ORDER BY random() LIMIT 200")]
    phones += [r[0] for r in c.execute("SELECT phone FROM customers ORDER BY random() LIMIT 100")]
    orders = [r[0] for r in c.execute("SELECT id FROM orders ORDER BY random() LIMIT 200")]
    dists = [r[0] for r in c.execute("SELECT district FROM zones")]
    return phones, orders, dists


def caller_card(p):  # what /api/caller does when a call starts
    crm_db.find_customer(p); crm_db.last_calls(p, 2); crm_db.account_statement(p)


def bench(label, db, writes=True):
    crm_db.DB_PATH = Path(db)
    phones, orders, dists = sample(db)
    tests = {
        "caller card (call start)": lambda: caller_card(rng.choice(phones)),
        "find_customer": lambda: crm_db.find_customer(rng.choice(phones)),
        "get_order_status": lambda: crm_db.get_order(rng.choice(orders)),
        "list_my_orders": lambda: crm_db.orders_for_phone(rng.choice(phones)),
        "account_statement": lambda: crm_db.account_statement(rng.choice(phones)),
        "find_dealers": lambda: crm_db.find_dealers(rng.choice(dists), "Sadar"),
        "get_price": lambda: crm_db.get_price("PCC", rng.choice(dists), 600),
        "previous calls (memory)": lambda: crm_db.last_calls(rng.choice(phones), 2),
    }
    if writes:
        dealer = sqlite3.connect(db).execute("SELECT phone FROM customers WHERE id = 1").fetchone()[0]
        tests["place_order (draft)"] = lambda: crm_db.place_order(dealer, "PCC", 300, None, None)
        tests["create_ticket"] = lambda: crm_db.create_ticket(rng.choice(phones), "other", "bench", "low")
    out = {}
    for name, fn in tests.items():
        fn()  # warm the OS file cache
        ts = []
        for _ in range(N if "place_order" not in name else 50):
            t = time.perf_counter(); fn(); ts.append((time.perf_counter() - t) * 1000)
        ts.sort()
        out[name] = (statistics.median(ts), ts[int(len(ts) * 0.95) - 1])
    return label, out


def main():
    tmp = Path(tempfile.mkdtemp())
    demo, real = ROOT / "data" / "anwar_crm.sqlite3", ROOT / "data" / "anwar_crm_real.sqlite3"
    if not real.exists():
        sys.exit("Build the big data first: python app/seed_real.py")
    runs = []
    for label, src, drop in (("demo data", demo, False), ("real size, no indexes", real, True), ("real size, indexed", real, False)):
        db = tmp / f"{len(runs)}.sqlite3"
        shutil.copy(src, db)  # benchmark on a copy: writes never touch the real files
        c = sqlite3.connect(db)
        if drop:
            for (ix,) in c.execute("SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'ix_%'").fetchall():
                c.execute(f"DROP INDEX {ix}")
        else:
            c.executescript(crm_db.INDEXES)
        c.commit(); c.close()
        runs.append(bench(label, db))
        print(f"  done: {label}", flush=True)
    names = list(runs[0][1])
    print(f"\n{'lookup (ms, median / p95)':<28}" + "".join(f"{l:>26}" for l, _ in runs))
    for n in names:
        print(f"{n:<28}" + "".join(f"{r[n][0]:>16.2f} / {r[n][1]:>6.2f}" for _, r in runs))
    shutil.rmtree(tmp, ignore_errors=True)


main()
