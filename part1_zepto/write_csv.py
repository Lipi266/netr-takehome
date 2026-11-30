#!/usr/bin/env python3
"""Step 3: one run's parsed rows -> CSV, plus the check report next to it.

    python3 write_csv.py --run-id run1            # -> out/zepto_search_run1.csv, out/zepto_search_run1_checks.txt

Columns: the brief's 11 first, in its order, then extras. Grid rows carry `position` (1-based,
grid only, ads included); every other placement (carousels, out-of-stock block) leaves it blank
and uses `placement_rank` instead, so they never look like they share a grid slot. Exit code 1 if any check failed (the CSV is still written,
and the failures are in the _checks.txt file).
"""
import argparse, csv, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from zepto import config
from zepto.parse import parse_run

REQUIRED = ["locality", "keyword", "position", "product", "brand", "sponsored", "price", "in_stock",
            "units_available", "store_id", "crawled_at"]
EXTRA = ["run_id", "page", "placement", "result_section", "placement_rank", "widget_name", "carousel_sponsor", "ad_type",
         "advertiser_id", "advertiser_is_product_brand", "brand_id", "organic_rank", "other_positions", "mrp", "pack_size",
         "store_role", "primary_store_id", "product_id", "variant_id", "zepto_position", "zepto_organic_rank",
         "rank_before_boost", "rank_after_boost", "lat", "lng"]


def fmt(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def sort_key(r):
    loc = [a["locality"] for a in config.ADDRESSES]
    kw = config.KEYWORDS
    return (loc.index(r["locality"]) if r["locality"] in loc else 99,
            kw.index(r["keyword"]) if r["keyword"] in kw else 99,
            0 if r["placement"] == "grid" else 1,
            r.get("widget_name") or "" if r["placement"] != "grid" else "",
            r.get("position") or r.get("placement_rank") or 0)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--raw", default="raw")
    ap.add_argument("--out", default="out")
    a = ap.parse_args()

    rows, report = parse_run(a.raw, a.run_id)
    if not rows:
        sys.exit(f"No accepted pages found for run {a.run_id} under {a.raw}/")
    rows.sort(key=sort_key)
    for r in rows:
        if r["placement"] != "grid":
            r["position"] = None          # only grid cards are grid slots

    os.makedirs(a.out, exist_ok=True)
    csv_path = os.path.join(a.out, f"zepto_search_{a.run_id}.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(REQUIRED + EXTRA)
        for r in rows:
            w.writerow([fmt(r.get(c)) for c in REQUIRED + EXTRA])

    checks_path = os.path.join(a.out, f"zepto_search_{a.run_id}_checks.txt")
    with open(checks_path, "w", encoding="utf-8") as f:
        searches = {(r["locality"], r["keyword"]) for r in rows}
        f.write(f"run {a.run_id}: {len(rows)} rows, {len(searches)} searches\n\n")
        f.write("FAILED CHECKS\n" if report.issues else "All checks passed.\n")
        for name, ex in sorted(report.issues.items()):
            f.write(f"  {name}: {len(ex)}\n" + "".join(f"    {e}\n" for e in ex))
        f.write("\nFOR INFORMATION\n" + "".join(f"  {k}: {n}\n" for k, n in sorted(report.info.items())))

    print(f"wrote {csv_path} ({len(rows)} rows) and {checks_path}")
    print("checks: " + ("all passed" if not report.issues else
                        ", ".join(f"{k} ({len(v)})" for k, v in sorted(report.issues.items()))))
    sys.exit(1 if report.issues else 0)


if __name__ == "__main__":
    main()
