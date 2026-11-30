#!/usr/bin/env python3
"""Step 2: parse one run's raw responses and print the check report.

    python3 parse_run.py --run-id run1            # report only
    python3 parse_run.py --run-id run1 --show 5   # plus the first 5 rows of each placement
"""
import argparse, os, sys
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from zepto.parse import parse_run


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--raw", default="raw")
    ap.add_argument("--show", type=int, default=0)
    a = ap.parse_args()

    rows, report = parse_run(a.raw, a.run_id)
    searches = {(r["locality"], r["keyword"]) for r in rows}
    print(f"run {a.run_id}: {len(rows)} rows from {len(searches)} searches")
    for (place, sp), n in sorted(Counter((r["placement"], r["sponsored"]) for r in rows).items()):
        print(f"  {place:<26} {'sponsored' if sp else 'organic':<10} {n}")

    print("\nChecks (should all be empty):" if report.issues else "\nChecks: all passed")
    for name, examples in sorted(report.issues.items()):
        print(f"  {name}: {len(examples)}")
        for e in examples[:3]:
            print(f"      e.g. {e}")
    print("\nFor information:")
    for k, n in sorted(report.info.items()):
        print(f"  {k}: {n}")

    if a.show:
        cols = ["position", "placement_rank", "brand", "product", "sponsored", "ad_type", "price", "mrp",
                "in_stock", "units_available", "store_role", "organic_rank", "other_positions"]
        for place in ("grid", "sponsored_brand_carousel"):
            print(f"\nfirst {a.show} {place} rows:")
            for r in [r for r in rows if r["placement"] == place][:a.show]:
                print("  " + " | ".join(f"{c}={str(r.get(c))[:38]}" for c in cols if r.get(c) is not None))


if __name__ == "__main__":
    main()
