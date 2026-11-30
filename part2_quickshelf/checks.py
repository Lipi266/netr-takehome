#!/usr/bin/env python3
"""Run the data checks on what's stored and print what can and can't be trusted.

    python3 checks.py            # no network; also runs automatically at the end of a finished crawl

Writes store_map, coverage, day_trust, stock_status, stockouts and check_findings (see qs/checks.py).
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qs import config
from qs.checks import run
from qs.db import DB
from qs.metrics import build as build_metrics

MARK = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "info": "info"}


def report(findings):
    for name, level, summary, _ in sorted(findings, key=lambda f: ["fail", "warn", "info", "pass"].index(f[1])):
        print(f"  {MARK[level]:<4}  {name}: {summary}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=config.DB_PATH)
    a = ap.parse_args()
    db = DB(a.db)
    if not db.one("SELECT COUNT(*) FROM results")[0]:
        sys.exit("Nothing crawled yet: run python3 crawl.py first.")
    print("data checks")
    report(run(db))
    build_metrics(db)                              # metrics read the checks' tables: keep them in step


if __name__ == "__main__":
    main()
