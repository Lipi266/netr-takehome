#!/usr/bin/env python3
"""Crawl QuickShelf into SQLite. Safe to kill at any moment; run it again and it carries on.

    python3 crawl.py              # crawl whatever is missing, then rebuild the parsed tables
    python3 crawl.py --status     # what's measured, what isn't, and why (no network)

Environment: QS_MOCK_URL (default http://127.0.0.1:8765), QS_DB (default data/quickshelf.db).
"""
import argparse, json, os, sys
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qs import config
from qs.client import Client
from qs.crawler import Crawler
from qs.db import DB
from qs.parse import rebuild
from qs.checks import run as run_checks
from checks import report as checks_report
from qs.metrics import build as build_metrics


def stopped_line(db):
    n = lambda sql: db.one(sql)[0]
    expected = n("SELECT COUNT(*) FROM stores") * n("SELECT COUNT(*) FROM keywords") * n("SELECT COUNT(*) FROM days")
    done = n("SELECT COUNT(*) FROM searches")
    return (f"stopped: {done}/{expected or '?'} searches done. "
            f"Run `python3 crawl.py` again to continue from there.")


def quit_now(db):
    """Exit without waiting for worker threads still inside a slow request. Taking the database
    lock first means no thread is mid-write when we go; whatever they were fetching is simply
    fetched again next run."""
    line = stopped_line(db)
    db.lock.acquire()
    print(line, flush=True)
    os._exit(130)


def status(db):
    n = lambda sql, a=(): db.one(sql, a)[0]
    stores, kws, days = n("SELECT COUNT(*) FROM stores"), n("SELECT COUNT(*) FROM keywords"), n("SELECT COUNT(*) FROM days")
    expected = stores * kws * days
    by_state = dict(db.q("SELECT state, COUNT(*) FROM searches GROUP BY state"))
    print(f"searches: {expected} expected ({stores} stores x {kws} keywords x {days} days)")
    print(f"  complete {by_state.get('complete', 0)}, empty (confirmed no results) {by_state.get('empty', 0)}, "
          f"partial {by_state.get('partial', 0)}, unmeasured {by_state.get('unmeasured', 0)}, "
          f"not crawled yet {expected - sum(by_state.values())}")
    pages = dict(db.q("SELECT state, COUNT(*) FROM pages GROUP BY state"))
    print(f"pages: accepted {pages.get('accepted', 0)}, unmeasured {pages.get('unmeasured', 0)}")
    un = db.q("SELECT store, keyword, day, page, reason, rounds FROM pages WHERE state='unmeasured'")
    if un:
        print("unmeasured pages, by reason:")
        for reason, c in Counter(r["reason"] for r in un).most_common(6):
            print(f"  {c:>4}  {reason}")
        for label, key in (("day", "day"), ("store", "store"), ("page number", "page"), ("keyword", "keyword")):
            dist = Counter(r[key] for r in un)
            print(f"  by {label}: {dict(dist.most_common(8))}")
    print("raw responses by verdict:", dict(db.q("SELECT verdict, COUNT(*) FROM raw_responses GROUP BY verdict")))
    warn = n("SELECT COUNT(*) FROM raw_responses WHERE verdict='accepted' AND warnings != '[]'")
    print(f"accepted responses with row warnings: {warn}")
    print(f"parsed result rows: {n('SELECT COUNT(*) FROM results')}")
    print("runs (counted from raw_responses, so a killed run's numbers survive):")
    for r in db.q("SELECT run_id, started_at, status, stats_json FROM crawl_runs ORDER BY started_at"):
        v = dict(db.q("SELECT verdict, COUNT(*) FROM raw_responses WHERE run_id=? GROUP BY verdict", (r["run_id"],)))
        s = json.loads(r["stats_json"] or "{}")
        reused = s.get("pages_reused", "n/a (killed)" if r["status"] == "killed" else 0)
        print(f"  {r['run_id']}  {r['status']:<11} requests {sum(v.values())}, accepted {v.get('accepted', 0)}, "
              f"429 {v.get('rate_limited', 0)}, 5xx {v.get('server_error', 0)}, rejected {v.get('rejected', 0)}, "
              f"pages reused from storage {reused}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=config.DB_PATH)
    ap.add_argument("--base-url", default=config.BASE_URL)
    ap.add_argument("--workers", type=int, default=config.WORKERS)
    ap.add_argument("--rate", type=float, default=config.RATE_PER_SEC)
    ap.add_argument("--status", action="store_true", help="report coverage only; no requests")
    a = ap.parse_args()
    db = DB(a.db)
    if a.status:
        return status(db)
    log = lambda *x: print(*x, flush=True)          # visible live even when piped to a file
    try:
        result = Crawler(db, Client(a.base_url, a.rate), log=log, workers=a.workers).run()
    except KeyboardInterrupt:
        result = "interrupted"            # Ctrl+C during start-up, or a second Ctrl+C while stopping
    if result == "interrupted":
        quit_now(db)
    rows = rebuild(db)
    print(f"\ncrawl {result}; parsed {rows} result rows from accepted pages\n")
    status(db)
    print("\ndata checks")
    checks_report(run_checks(db))
    build_metrics(db)
    sys.exit(0 if result == "finished" else 130)


if __name__ == "__main__":
    main()
