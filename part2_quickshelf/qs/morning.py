"""Everything on the morning page, as data, plus the headline written by rules (no AI).

build() gathers the numbers from qs/metrics.py; headline() turns them into 2-3 sentences. The
rules only ever restate numbers that are on the page, so the headline can't say anything the
data doesn't. Organic (owned) leads; sponsored (rented) is always stated separately.
"""
from collections import OrderedDict
from datetime import date
from . import config, metrics as m

STEADY = 0.005                 # a change under 0.5 share points is "steady"
BOUGHT = 0.6                   # a competitor's gain that is >= 60% sponsored = "bought the ad slots"
OUR_ADS_CUT = 0.02             # our sponsored share down >= 2 points = "we lost our ad slots"


def nice(day):
    d = date.fromisoformat(day)
    return f"{d:%a} {d.day} {d:%b}"


def pct(x):
    return f"{x * 100:.1f}%"


def pts(x):
    return f"{abs(x) * 100:.1f} pts"


def signed(x):
    return f"{'+' if x >= 0 else '−'}{abs(x) * 100:.1f} pts"


def join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def short_title(title, brand):
    """'Peakfuel Chocolate Protein Bar Small' -> 'Chocolate Protein Bar Small' when it's our own product."""
    return title[len(brand) + 1:] if title.lower().startswith(brand.lower() + " ") else title


def causes(db, brand, e, names):
    """Why this scope dropped, in BACKGROUND.md's order: stock first, then competitors, then our ads."""
    out = []
    if "ours" not in e:
        return out
    if e["stockouts"]:
        prods = OrderedDict()
        for s in e["stockouts"]:
            prods.setdefault(short_title(s["title"], brand), []).append(names.get(s["store"], s["store"]))
        for title, stores in prods.items():
            out.append({"kind": "stock", "title": title, "stores": stores,
                        "text": f"{title} out of stock at {join(stores)}, still listed but can't be bought "
                                f"({pts(e['unbuyable_now'])} of our share)"})
    if e["gainers"]:
        g = e["gainers"][0]
        bought = g["sponsored"] >= BOUGHT * g["total"]
        out.append({"kind": "competitor", "brand": g["brand"], "bought": bought,
                    "text": f"{g['brand']}: organic {signed(g['organic'])}, ads {signed(g['sponsored'])}"})
    if e["ours"]["sponsored"] <= -OUR_ADS_CUT:
        out.append({"kind": "our_ads", "text": f"our sponsored share {signed(e['ours']['sponsored'])}"})
    return out


def scope_weights(db, day):
    """(keyword, city) -> search demand on that city's first screens (monthly searches x stores)."""
    return {(r[0], r[1]): r[2] for r in db.q(
        "SELECT keyword, city, SUM(monthly_searches) FROM fs_cells WHERE day=? AND NOT (measured=1 AND slots=0) "
        "GROUP BY keyword, city", (day,))}


def build(db, brand=None, day=None):
    brand = brand or config.BRAND
    ds = m.days(db)
    day = day or ds[-1]
    upto = ds[:ds.index(day) + 1]
    names = dict(db.q("SELECT store_id, name FROM stores"))
    b = {"brand": brand, "day": day, "day_nice": nice(day), "is_latest": day == ds[-1],
         "prev_day": ds[ds.index(day) - 1] if ds.index(day) > 0 else None,
         "next_day": ds[ds.index(day) + 1] if day != ds[-1] else None,
         "baseline": m.baseline_days(db, day), "first_screen": config.FIRST_SCREEN,
         "brands": m.brands(db), "cities": m.cities(db)}
    run = db.one("SELECT finished_at, run_id FROM crawl_runs WHERE status='finished' ORDER BY finished_at DESC LIMIT 1")
    b["crawled_at"] = run[0] if run else None

    b["overall"] = m.compare(db, brand, day)
    b["by_city"] = {c: m.compare(db, brand, day, c) for c in b["cities"]}

    mv = m.movers(db, brand, day)
    b["drops"] = []
    for x in [x for x in mv if x["confidence"] == "confirmed"][:3]:
        e = m.explain(db, brand, x["keyword"], x["city"], day=day)
        b["drops"].append({**x, "explain": e, "causes": causes(db, brand, e, names),
                           "stores": [{**s, "name": names.get(s["store"], s["store"])} for s in e.get("stores", [])]})
    b["watch"] = [x for x in mv if x["confidence"] == "new"]

    al = m.stock_alerts(db, brand, day)
    vis = [r for r in al["confirmed"] if (r["usual_first_screen_demand"] or 0) > 0]
    b["stock"] = {"confirmed": vis, "confirmed_low": [r for r in al["confirmed"] if r not in vis], "seen": al["seen"]}
    for r in b["stock"]["confirmed"] + b["stock"]["confirmed_low"] + b["stock"]["seen"]:
        r["store_name"] = names.get(r["store"], r["store"])

    # How much of the tracked search demand the confirmed drops sit on, and how much of the overall
    # change they explain (each scope's change x its weight in the headline number).
    w = scope_weights(db, day)
    total_w = sum(w.values()) or 1
    shown = b["drops"][:2]
    b["demand_share"] = sum(w.get((d["keyword"], d["city"]), 0) for d in shown) / total_w if shown else 0
    oc = b["overall"].get("change")
    if shown and oc and oc["total"] < 0:
        contrib = sum(d["compare"]["change"]["total"] * w.get((d["keyword"], d["city"]), 0) / total_w for d in shown)
        b["explained"] = contrib / oc["total"]
    else:
        b["explained"] = None

    # Every brand on the shelf, same compare() as our own numbers: who holds the first screen and who is moving.
    # Sorted by organic share (owned); sponsored stays a separate column, never added in.
    b["competitors"] = {}
    for scope, city in [("All cities", None)] + [(c, c) for c in b["cities"]]:
        rows = [{"brand": x, **m.compare(db, x, day, city)} for x in b["brands"]]
        rows = [r for r in rows if r["now"]["measured"]]
        b["competitors"][scope] = sorted(rows, key=lambda r: -r["now"]["organic"])

    b["trend"] = {"All cities": m.series(db, brand, day_list=upto)}
    for c in b["cities"]:
        b["trend"][c] = m.series(db, brand, c, day_list=upto)

    vol = dict(db.q("SELECT keyword, monthly_searches FROM keywords"))
    b["keywords"] = []
    for kw in sorted(vol, key=lambda k: -vol[k]):
        for c in b["cities"]:
            b["keywords"].append({"keyword": kw, "city": c, "volume": vol[kw], **m.compare(db, brand, day, c, kw)})

    b["measured"] = measured_notes(db, day, b["baseline"], names)
    b["checks"] = [dict(r) for r in db.q("SELECT check_name, level, summary FROM check_findings ORDER BY "
                                         "CASE level WHEN 'fail' THEN 0 WHEN 'warn' THEN 1 WHEN 'info' THEN 2 ELSE 3 END")]
    b["status"], b["headline"] = headline(b)
    return b


def measured_notes(db, day, base, names):
    """The 'what was and wasn't measured' strip: short, plain sentences."""
    cities = [{"city": r["city"], "measured": r["page1_measured"], "of": r["searches"], "trusted": bool(r["trusted"])}
              for r in db.q("SELECT * FROM day_trust WHERE day=? ORDER BY city", (day,))]
    notes = []
    for r in db.q("SELECT store_id, physical_store FROM store_map WHERE store_id != physical_store"):
        notes.append(f"{names[r[0]]} is the same store as {names[r[1]]} (identical results): counted once.")
    window = base + [day]
    ph = ",".join("?" * len(window))
    for r in db.q(f"SELECT day, group_concat(DISTINCT page) pages, COUNT(DISTINCT store) stores, SUM(page=1) p1 "
                  f"FROM pages WHERE state='unmeasured' AND day IN ({ph}) GROUP BY day ORDER BY day", window):
        pages = sorted(int(p) for p in r["pages"].split(","))
        what = f"page{'s' if len(pages) > 1 else ''} {'–'.join(map(str, [pages[0], pages[-1]])) if len(pages) > 1 else pages[0]}"
        notes.append(f"{nice(r['day'])}: {what} missing at {r['stores']} store{'s' if r['stores'] > 1 else ''}"
                     + ("; first screens complete." if not r["p1"] else f"; {r['p1']} first screen(s) not measured."))
    for r in db.q("SELECT c.keyword, s.city FROM coverage c JOIN stores s ON s.store_id=c.store "
                  "GROUP BY c.keyword, s.city HAVING SUM(c.state='empty') = COUNT(*)"):
        notes.append(f"{r[0]} in {r[1]}: no results there at all, shown as n/a (not 0%).")
    return {"cities": cities, "notes": notes}


def headline(b):
    """Returns (status, [sentences]). Every number in it is on the page below."""
    brand, when = b["brand"], ("yesterday" if b["is_latest"] else f"on {b['day_nice']}")
    o = b["overall"]
    if not o["now"]["measured"]:
        return "not_measured", [f"{brand}'s first screens couldn't be measured {when}: {o['now']['reason']}."]
    now, ch = o["now"], o.get("change")
    s1 = f"{brand}'s organic share of first screens was {pct(now['organic'])} {when}"
    if ch:
        d = ch["organic"]
        s1 += ", steady vs the previous 7 days." if abs(d) < STEADY else f", {'down' if d < 0 else 'up'} {pts(d)} vs the previous 7 days."
        s1 += f" Sponsored {pct(now['sponsored'])}" + ("." if abs(ch["sponsored"]) < STEADY else f" ({signed(ch['sponsored'])}).")
    else:
        s1 += f" (no earlier days to compare). Sponsored {pct(now['sponsored'])}."
    out = [s1]

    drops = b["drops"][:2]
    if drops:
        by_city = OrderedDict()
        for d in drops:
            by_city.setdefault(d["city"], []).append(d["keyword"])
        scope = " and ".join(f"{join(k)} in {c}" for c, k in by_city.items())
        since = min(d["since"][0] for d in drops)
        lead = ("Most of the drop" if b["explained"] >= 0.5 else "Part of the drop") if b["explained"] is not None \
            else "The biggest drop"
        why, seen = [], set()
        for d in drops:
            for c in d["causes"]:
                key = (c["kind"], c.get("title") or c.get("brand"))
                if key in seen:
                    continue
                seen.add(key)
                if c["kind"] == "stock":
                    n = len(c["stores"])
                    why.append(f"our {c['title']} is out of stock at {n} store{'s' if n > 1 else ''}")
                elif c["kind"] == "competitor":
                    why.append(f"{c['brand']} {'bought the ad slots' if c['bought'] else 'out-ranked us'}")
                elif c["kind"] == "our_ads":
                    why.append("we lost our own ad slots")
        why.sort(key=lambda t: 0 if t.startswith("our ") else (2 if t.startswith("we ") else 1))   # stock first
        out.append(f"{lead} is {scope} since {nice(since)}: {join(why) if why else 'no single cause stands out (details below)'}.")
        n = sum(len(k) for k in by_city.values())
        out.append(f"{'These searches are' if n > 1 else 'This search is'} {b['demand_share'] * 100:.0f}% of the search demand we track.")
    else:
        out.append("No keyword moved beyond its normal day-to-day range."
                   + (f" {len(b['watch'])} new dip{'s' if len(b['watch']) > 1 else ''} to watch below." if b["watch"] else ""))
        if b["stock"]["confirmed"]:
            n = len(b["stock"]["confirmed"])
            out.append(f"{n} of our products {'are' if n > 1 else 'is'} confirmed out of stock where {'they usually sit' if n > 1 else 'it usually sits'} on the first screen.")

    if drops or b["stock"]["confirmed"]:
        status = "attention"
    elif b["watch"] or b["stock"]["confirmed_low"]:
        status = "watch"
    else:
        status = "ok"
    return status, out
