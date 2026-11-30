#!/usr/bin/env python3
"""Stop the crawler at random moments, restart it, and prove nothing was lost or duplicated.

    python3 tests/kill_restart.py                      # 3 random stops, then let it finish (~15 min)
    python3 tests/kill_restart.py --kills 5 --seed 7   # reproducible
    python3 tests/kill_restart.py --signal int         # only Ctrl+C (SIGINT); --signal kill = only kill -9

Each stop is a random time into the run and, by default, randomly either kill -9 (no chance to
clean up) or Ctrl+C (must stop cleanly: a one-line message, no traceback). Uses its own database
(data/killtest.db), so it never touches data/quickshelf.db. Needs the mock running.

Checks at the end: database integrity, every accepted page backed by an accepted raw response,
no page accepted twice, every search accounted for. For correctness against the mock's own
ground truth, run tests/ground_truth.py --db data/killtest.db afterwards.
"""
import argparse, os, random, re, signal, sqlite3, subprocess, sys, time, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHILDREN = []


def start(db, log):
    # -u, not PYTHONUNBUFFERED: -I makes Python ignore PYTHON* environment variables
    p = subprocess.Popen([sys.executable, "-I", "-u", os.path.join(HERE, "crawl.py")], cwd=HERE,
                         env={**os.environ, "QS_DB": db}, stdout=open(log, "w"), stderr=subprocess.STDOUT)
    CHILDREN.append(p)
    return p


def snapshot(db):
    c = sqlite3.connect(db)
    q = lambda s: c.execute(s).fetchone()[0]
    try:
        return {"searches_done": q("SELECT COUNT(*) FROM searches"),
                "pages_accepted": q("SELECT COUNT(*) FROM pages WHERE state='accepted'"),
                "raw_rows": q("SELECT COUNT(*) FROM raw_responses")}
    except sqlite3.OperationalError:
        return {"searches_done": 0, "pages_accepted": 0, "raw_rows": 0}
    finally:
        c.close()


def ready_time(log, t_launch, timeout=60):
    """Seconds from launch until the crawler says how much is already done and starts crawling."""
    while time.monotonic() - t_launch < timeout:
        m = re.search(r"(\d+) already done, (\d+) to crawl", open(log).read())
        if m:
            return time.monotonic() - t_launch, int(m.group(1)), int(m.group(2))
        time.sleep(0.05)
    return None, None, None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="data/killtest.db")
    ap.add_argument("--kills", type=int, default=3)
    ap.add_argument("--min-s", type=float, default=5)
    ap.add_argument("--max-s", type=float, default=60)
    ap.add_argument("--signal", choices=["mixed", "kill", "int"], default="mixed")
    ap.add_argument("--seed", type=int, default=None)
    a = ap.parse_args()
    seed = a.seed if a.seed is not None else random.randrange(10_000)
    rng = random.Random(seed)
    base = os.environ.get("QS_MOCK_URL", "http://127.0.0.1:8765")
    try:
        urllib.request.urlopen(base + "/health", timeout=5)
    except OSError:
        sys.exit(f"QuickShelf isn't answering at {base}. Start it first: python3 quickshelf_mock.py")

    db = os.path.join(HERE, a.db)
    os.makedirs(os.path.dirname(db), exist_ok=True)
    for ext in ("", "-wal", "-shm"):
        if os.path.exists(db + ext):
            os.remove(db + ext)
    print(f"seed {seed}: {a.kills} stops at random times between {a.min_s:.0f}s and {a.max_s:.0f}s, signal={a.signal}")

    failures, t_all = [], time.monotonic()
    for i in range(1, a.kills + 2):
        log = os.path.join(HERE, "data", f"killtest_run{i}.log")
        t0 = time.monotonic()
        p = start(db, log)
        ready, done, todo = ready_time(log, t0)
        if ready is None:
            failures.append(f"run {i}: never started crawling (see {log})")
            p.kill()
            break
        resumed = f"{done} searches already done, {todo} left, crawling {ready:.1f}s after launch"
        if i > a.kills:
            p.wait()
            print(f"run {i}: {resumed}; finished in {time.monotonic() - t0:.0f}s (exit {p.returncode})")
            if p.returncode != 0:
                failures.append(f"final run exited with {p.returncode}")
            break
        after = rng.uniform(a.min_s, a.max_s)
        sig = rng.choice([signal.SIGKILL, signal.SIGINT]) if a.signal == "mixed" else \
            (signal.SIGKILL if a.signal == "kill" else signal.SIGINT)
        while time.monotonic() - t0 < after and p.poll() is None:
            time.sleep(0.1)
        if p.poll() is not None:
            print(f"run {i}: finished before the planned stop at {after:.0f}s")
            break
        p.send_signal(sig)
        t_sig = time.monotonic()
        p.wait()
        stop_s = time.monotonic() - t_sig
        out = open(log).read()
        name = "kill -9" if sig == signal.SIGKILL else "Ctrl+C"
        line = f"run {i}: {resumed}; {name} at {after:.0f}s"
        if sig == signal.SIGINT:
            last = [l for l in out.splitlines() if l.strip()][-1] if out.strip() else ""
            line += f", stopped in {stop_s:.1f}s with: {last!r}"
            if "Traceback" in out:
                failures.append(f"run {i}: Ctrl+C printed a traceback")
            if not last.startswith("stopped:"):
                failures.append(f"run {i}: Ctrl+C didn't end with the 'stopped:' line")
        print(line + f" -> {snapshot(db)}")
    print(f"total {time.monotonic() - t_all:.0f}s")

    c = sqlite3.connect(db)
    q = lambda s: c.execute(s).fetchall()
    exp = q("SELECT (SELECT COUNT(*) FROM stores)*(SELECT COUNT(*) FROM keywords)*(SELECT COUNT(*) FROM days)")[0][0]
    checks = {
        "database integrity": q("PRAGMA integrity_check")[0][0] == "ok",
        "every search accounted for": q("SELECT COUNT(*) FROM searches")[0][0] == exp,
        "every accepted page backed by a matching accepted raw response": q(
            "SELECT COUNT(*) FROM pages p LEFT JOIN raw_responses r ON r.id=p.raw_id WHERE p.state='accepted' AND "
            "(r.id IS NULL OR r.verdict!='accepted' OR r.store!=p.store OR r.keyword!=p.keyword OR r.day!=p.day "
            "OR r.page!=p.page)")[0][0] == 0,
        "no page accepted twice": q(
            "SELECT COUNT(*) FROM (SELECT r.store, r.keyword, r.day, r.page FROM raw_responses r "
            "LEFT JOIN searches s USING (store, keyword, day) WHERE r.verdict='accepted' AND r.endpoint='/v1/search' "
            "AND COALESCE(s.state,'') != 'empty' GROUP BY 1,2,3,4 HAVING COUNT(*) > 1)")[0][0] == 0,
        "parsed rows only from accepted pages": q(
            "SELECT COUNT(*) FROM results x LEFT JOIN pages p USING (store, keyword, day, page) "
            "WHERE p.state IS NOT 'accepted'")[0][0] == 0,
    }
    print("\nchecks")
    for name, ok in checks.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
        if not ok:
            failures.append(name)
    print("  searches by state:", dict(q("SELECT state, COUNT(*) FROM searches GROUP BY state")))
    print("\n" + ("ALL PASSED" if not failures else "FAILED: " + "; ".join(failures)))
    print(f"Next: python3 tests/ground_truth.py --db {a.db}")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    try:
        main()
    finally:
        for p in CHILDREN:                     # never leave a crawler running if the test fails
            if p.poll() is None:
                p.kill()
