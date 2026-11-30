#!/usr/bin/env python3
"""The morning brief as text: the same numbers the page shows, for a terminal or a quick check.

    python3 brief.py                 # latest day, brand from QS_BRAND (default Peakfuel)
    python3 brief.py --day 2026-11-10 --brand Brawn
"""
import argparse, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qs import config, metrics as m
from qs.db import DB


def pct(x):
    return f"{x * 100:.1f}%"


def pp(x):
    return f"{x * 100:+.1f} pts"


def fmt_share(s):
    if not s["measured"]:
        return f"not measured ({s['reason']})"
    return f"organic {pct(s['organic'])}, sponsored {pct(s['sponsored'])} (buyable {pct(s['buyable'])})"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=config.DB_PATH)
    ap.add_argument("--brand", default=config.BRAND)
    ap.add_argument("--day")
    ap.add_argument("--top", type=int, default=5)
    a = ap.parse_args()
    db = DB(a.db)
    day = a.day or m.latest_day(db)
    base = m.baseline_days(db, day)
    print(f"{a.brand}, first screen (positions 1-{config.FIRST_SCREEN}), {day} vs {base[0]}..{base[-1]}\n")
    for city in [None] + m.cities(db):
        c = m.compare(db, a.brand, day, city)
        line = f"  {city or 'All cities':<12} {fmt_share(c['now'])}"
        if "change" in c:
            ch = c["change"]
            line += f"  | vs last {len(base)} days: organic {pp(ch['organic'])}, sponsored {pp(ch['sponsored'])}"
        print(line)

    print(f"\nWhere we lost ground (keyword x city, biggest impact first)")
    for mv in m.movers(db, a.brand, day)[:a.top]:
        e = m.explain(db, a.brand, mv["keyword"], mv["city"], day=day)
        since = f"since {e['since']}" if e["since"] else "yesterday only"
        label = "" if mv["confidence"] == "confirmed" else "  [new today: watch, not yet confirmed]"
        print(f"  {mv['keyword']} in {mv['city']}: organic {pct(e['before']['organic'])} -> {pct(e['after']['organic'])}, "
              f"sponsored {pct(e['before']['sponsored'])} -> {pct(e['after']['sponsored'])} ({since}){label}")
        if "ours" in e:
            print(f"      ours: organic {pp(e['ours']['organic'])}, sponsored {pp(e['ours']['sponsored'])}; "
                  f"listed but out of stock now: {pct(e['unbuyable_now'])}")
            for s in e["stockouts"]:
                print(f"      stock: {s['title']} out of stock at {s['store']} since {s['since']} ({s['days_running']} days)")
            for g in e["gainers"]:
                print(f"      gained: {g['brand']} organic {pp(g['organic'])}, sponsored {pp(g['sponsored'])}")
            names = dict(db.q("SELECT store_id, name FROM stores"))
            print("      by store (worst organic first): " + ", ".join(
                f"{names[s['store']]} organic {pp(s['organic_change'])}, sponsored {pp(s['sponsored_change'])}"
                if s["organic_change"] is not None else f"{names[s['store']]} not measured" for s in e["stores"]))

    al = m.stock_alerts(db, a.brand, day)
    print(f"\nOut of stock, confirmed ({len(al['confirmed'])}; {len(al['seen'])} more seen once, in the drill-down)")
    for r in al["confirmed"][:a.top]:
        print(f"  {r['title']} at {r['store']} ({r['city']}): since {r['since']}, {r['days_running']} day(s); "
              f"usually on first screens worth {r['usual_first_screen_demand']:.0f} searches/month")

    print("\nWhat was measured")
    for line in m.coverage_note(db, day):
        print(f"  {line}")


if __name__ == "__main__":
    main()
