"""The ask-box's tools. Each is a thin wrapper over qs/metrics.py, the module the morning page uses,
so an answer and the page can't disagree. Names are checked against what is actually tracked:
an unknown city, store, keyword, brand or date raises NotTracked with the list of what *is*
tracked, and the model is told to say so rather than guess.

Shares are returned as percentages with one decimal (24.5 = 24.5%), so the model never converts.
"""
import json, re, sqlite3, time
from datetime import date, timedelta
from . import config, metrics as m


class NotTracked(Exception):
    """The question names something we don't track (city, store, keyword, brand, date)."""
    key = "not_tracked"


class Refused(NotTracked):
    """A request we won't run (bad SQL, bad date format)."""
    key = "refused"


def r1(x):
    return None if x is None else round(x * 100, 1)


# ---------- resolving names and dates ----------
def scope(db):
    days = m.days(db)
    stores = [dict(r) for r in db.q("SELECT s.store_id, s.name, s.city, sm.physical_store FROM stores s "
                                    "JOIN store_map sm ON sm.store_id = s.store_id ORDER BY s.store_id")]
    return {"days": days, "brands": m.brands(db), "cities": m.cities(db), "stores": stores,
            "keywords": dict(db.q("SELECT keyword, monthly_searches FROM keywords ORDER BY monthly_searches DESC"))}


def resolve(db, brand=None, city=None, store=None, keyword=None):
    sc = scope(db)
    out, notes = {"brand": None, "city": None, "store": None, "keyword": None}, []
    b = brand or config.BRAND                  # no brand = the client ("we", "our")
    hit = [x for x in sc["brands"] if x.lower() == b.strip().lower()]
    if not hit:
        raise NotTracked(f"Brand '{b}' never appears on a first screen in this data. Brands on the shelf: "
                         f"{', '.join(sc['brands'])}.")
    out["brand"] = hit[0]
    if city:
        hit = [x for x in sc["cities"] if x.lower() == city.strip().lower()]
        if not hit:
            raise NotTracked(f"City '{city}' isn't tracked. Tracked cities: {', '.join(sc['cities'])}.")
        out["city"] = hit[0]
    if store:
        q = store.strip().lower()
        exact = [s for s in sc["stores"] if s["store_id"].lower() == q or s["name"].lower() == q]
        part = [s for s in sc["stores"] if q in s["name"].lower()]
        hit = exact or part
        if len({s["physical_store"] for s in hit}) != 1:
            names = "; ".join(f"{s['name']} ({s['store_id']}, {s['city']})" for s in sc["stores"])
            raise NotTracked(f"Store '{store}' " + ("is ambiguous" if hit else "isn't tracked") + f". Tracked stores: {names}.")
        s = hit[0]
        if s["physical_store"] != s["store_id"]:
            phys = next(x for x in sc["stores"] if x["store_id"] == s["physical_store"])
            notes.append(f"{s['name']} is the same physical store as {phys['name']} (identical results); used {phys['name']}.")
            s = phys
        if out["city"] and s["city"] != out["city"]:
            raise NotTracked(f"Store {s['name']} is in {s['city']}, not {out['city']}.")
        out["store"], out["store_name"] = s["store_id"], s["name"]
    if keyword:
        hit = [k for k in sc["keywords"] if k.lower() == keyword.strip().lower()]
        if not hit:
            raise NotTracked(f"Keyword '{keyword}' isn't tracked. Tracked keywords: {', '.join(sc['keywords'])}.")
        out["keyword"] = hit[0]
    return out, notes


def day_range(db, start, end):
    days = m.days(db)
    for d in (start, end):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d or ""):
            raise Refused(f"Dates must be YYYY-MM-DD; got {d!r}.")
    if start > end:
        start, end = end, start
    if start < days[0] or end > days[-1]:
        raise NotTracked(f"No data for {start} to {end}: the data covers {days[0]} to {days[-1]} only. "
                         f"Nothing outside that range was measured.")
    return [d for d in days if start <= d <= end]


def fmt(s):
    if not s["measured"]:
        return {"measured": False, "reason": s["reason"], "coverage_pct": r1(s.get("coverage"))}
    return {"measured": True, "organic_pct": r1(s["organic"]), "sponsored_pct": r1(s["sponsored"]),
            "buyable_pct": r1(s["buyable"]), "coverage_pct": r1(s["coverage"]), "first_screens_measured": s["screens"]}


def scope_label(r):
    return ", ".join(f"{k}={r[k] if k != 'store' else r.get('store_name')}" for k in ("brand", "city", "store", "keyword") if r[k])


# ---------- the tools ----------
def describe_data(db):
    sc = scope(db)
    d = [date.fromisoformat(x) for x in (sc["days"][0], sc["days"][-1])]
    last = d[1]
    span = lambda a, b: [(last - timedelta(days=a)).isoformat(), (last - timedelta(days=b)).isoformat()]
    return {
        "client_brand": config.BRAND, "brands_on_shelf": sc["brands"], "cities": sc["cities"],
        "stores": [{"id": s["store_id"], "name": s["name"], "city": s["city"],
                    **({"counted_as": s["physical_store"]} if s["physical_store"] != s["store_id"] else {})} for s in sc["stores"]],
        "keywords": [{"keyword": k, "monthly_searches": v} for k, v in sc["keywords"].items()],
        "data_covers": {"first_day": sc["days"][0], "last_day": sc["days"][-1]},
        "periods": {"yesterday": [sc["days"][-1]] * 2, "this_week": span(6, 0), "last_week": span(13, 7),
                    "all_data": [sc["days"][0], sc["days"][-1]]},
        "definitions": {
            "first_screen": f"positions 1-{config.FIRST_SCREEN} of a search, per store, per day",
            "organic_pct": "share of first-screen slots the brand holds organically (owned)",
            "sponsored_pct": "share of first-screen slots the brand holds with ads (rented)",
            "buyable_pct": "share of first-screen slots that are the brand's AND in stock",
            "weighting": "each keyword weighted by monthly searches; each physical store counted once",
            "not_measured": f"shown when < {config.TRUST_MIN:.0%} of first screens in scope were read; never a zero"},
        "sql_tables": "results(store,keyword,day,position,page,product_id,title,brand,price,mrp,in_stock,sponsored); "
                      "fs_cells(store,city,keyword,day,monthly_searches,measured,slots); "
                      "fs_brand(store,keyword,day,brand,organic,sponsored,buyable); stores(store_id,name,city); "
                      "store_map(store_id,physical_store,city); keywords(keyword,monthly_searches); "
                      "stockouts(store,day,product_id,brand,title,since,days_running,confidence); "
                      "day_trust(city,day,searches,page1_measured,share,trusted)"}


def get_share(db, start_day, end_day, brand=None, city=None, store=None, keyword=None):
    r, notes = resolve(db, brand, city, store, keyword)
    days = day_range(db, start_day, end_day)
    s = fmt(m.share(db, r["brand"], days, r["city"], r["keyword"], r["store"]))
    return {"scope": scope_label(r) or "all", "days": [days[0], days[-1]], **s, **({"notes": notes} if notes else {})}


def compare_periods(db, a_start, a_end, b_start, b_end, brand=None, city=None, store=None, keyword=None):
    r, notes = resolve(db, brand, city, store, keyword)
    da, dbb = day_range(db, a_start, a_end), day_range(db, b_start, b_end)
    a = fmt(m.share(db, r["brand"], da, r["city"], r["keyword"], r["store"]))
    b = fmt(m.share(db, r["brand"], dbb, r["city"], r["keyword"], r["store"]))
    out = {"scope": scope_label(r) or "all", "period": {"days": [da[0], da[-1]], **a},
           "compared_with": {"days": [dbb[0], dbb[-1]], **b}}
    if a["measured"] and b["measured"]:
        out["change_pts"] = {"organic": round(a["organic_pct"] - b["organic_pct"], 1),
                             "sponsored": round(a["sponsored_pct"] - b["sponsored_pct"], 1)}
    return {**out, **({"notes": notes} if notes else {})}


def daily_series(db, start_day, end_day, brand=None, city=None, store=None, keyword=None):
    r, notes = resolve(db, brand, city, store, keyword)
    days = day_range(db, start_day, end_day)
    rows = []
    for d, s in m.series(db, r["brand"], r["city"], r["keyword"], r["store"], days):
        f = fmt(s)
        rows.append({"day": d, **({"organic_pct": f["organic_pct"], "sponsored_pct": f["sponsored_pct"]}
                                  if f["measured"] else {"measured": False, "reason": f["reason"]})})
    return {"scope": scope_label(r) or "all", "series": rows, **({"notes": notes} if notes else {})}


def brand_ranking(db, start_day, end_day, city=None, store=None, keyword=None):
    r, notes = resolve(db, None, city, store, keyword)
    days = day_range(db, start_day, end_day)
    rows = m.brand_shares(db, days, r["city"], r["keyword"], r["store"])
    if not rows:
        probe = m.share(db, config.BRAND, days, r["city"], r["keyword"], r["store"])
        return {"days": [days[0], days[-1]], "measured": False, "reason": probe["reason"]}
    return {"scope": ", ".join(x for x in [r["city"], r.get("store_name"), r["keyword"]] if x) or "all",
            "days": [days[0], days[-1]], "coverage_pct": r1(rows[0][1]["coverage"]),
            "brands": [{"brand": b, "organic_pct": r1(s["organic"]), "sponsored_pct": r1(s["sponsored"])} for b, s in rows],
            **({"notes": notes} if notes else {})}


def _explain(db, brand, keyword, city, day):
    names = dict(db.q("SELECT store_id, name FROM stores"))
    e = m.explain(db, brand, keyword, city, day=day)
    out = {"keyword": keyword, "city": city, "drop_started": e["since"],
           "before": {"days": [e["before_days"][0], e["before_days"][-1]], **fmt(e["before"])},
           "after": {"days": [e["after_days"][0], e["after_days"][-1]], **fmt(e["after"])}}
    if "ours" not in e:
        return out
    out["our_change_pts"] = {"organic": r1(e["ours"]["organic"]), "sponsored": r1(e["ours"]["sponsored"])}
    out["listed_but_out_of_stock_pts"] = r1(e["unbuyable_now"])
    out["our_stockouts"] = [{"product": s["title"], "store": names.get(s["store"]), "since": s["since"],
                             "days": s["days_running"]} for s in e["stockouts"]]
    # organic and sponsored only: a combined total here was handed straight into answers (held-out H3)
    out["competitors_gained"] = [{"brand": g["brand"], "organic_pts": r1(g["organic"]), "sponsored_pts": r1(g["sponsored"])}
                                 for g in e["gainers"]]
    out["stores_worst_first_by_organic"] = [{"store": names.get(s["store"]), "organic_change_pts": r1(s["organic_change"]),
                                             "sponsored_change_pts": r1(s["sponsored_change"])}
                                            for s in e.get("stores", []) if s["organic_change"] is not None]
    return out


def find_drops(db, day=None, brand=None):
    r, _ = resolve(db, brand)
    day = day_range(db, day, day)[0] if day else m.latest_day(db)
    out = []
    for mv in m.movers(db, r["brand"], day):
        x = _explain(db, r["brand"], mv["keyword"], mv["city"], day)
        out.append({"confidence": "confirmed" if mv["confidence"] == "confirmed" else "new today, not yet confirmed",
                    "change_vs_previous_7_days_pts": {k: r1(v) for k, v in mv["compare"]["change"].items() if k in ("organic", "sponsored")},
                    **x})
    return {"brand": r["brand"], "day": day, "baseline": "the 7 days before", "drops": out,
            "rule": "a drop is reported only if >= 5 points and >= 3x its own day-to-day noise; detected per keyword x city"}


def explain_change(db, keyword, city, day=None, brand=None):
    r, _ = resolve(db, brand, city, None, keyword)
    day = day_range(db, day, day)[0] if day else m.latest_day(db)
    return {"brand": r["brand"], "day": day, **_explain(db, r["brand"], r["keyword"], r["city"], day)}


def stockouts(db, day=None, brand=None, include_seen=False):
    r, _ = resolve(db, brand)
    day = day_range(db, day, day)[0] if day else m.latest_day(db)
    names = dict(db.q("SELECT store_id, name FROM stores"))
    al = m.stock_alerts(db, r["brand"], day)
    row = lambda x: {"product": x["title"], "store": names.get(x["store"]), "city": x["city"], "since": x["since"],
                     "days": x["days_running"], "evidence": x["evidence"], "usual_best_position": x["usual_best_position"],
                     "usual_first_screen_searches_per_month": round(x["usual_first_screen_demand"] or 0)}
    return {"brand": r["brand"], "day": day,
            "confirmed": [row(x) for x in al["confirmed"]],
            "seen_once_count": len(al["seen"]),
            **({"seen_once": [row(x) for x in al["seen"]]} if include_seen else {}),
            "rule": "confirmed = out of stock in 2+ searches that day, or 2+ days running; seen once = often stock noise"}


def coverage(db, start_day, end_day):
    days = day_range(db, start_day, end_day)
    ph = ",".join("?" * len(days))
    trust = [dict(r) for r in db.q(f"SELECT city, day, page1_measured, searches, trusted FROM day_trust WHERE day IN ({ph}) ORDER BY day, city", days)]
    gaps = [dict(r) for r in db.q(f"SELECT day, page, COUNT(*) pages, COUNT(DISTINCT store) stores, MIN(reason) reason FROM pages "
                                  f"WHERE state='unmeasured' AND day IN ({ph}) GROUP BY day, page", days)]
    dup = [dict(r) for r in db.q("SELECT store_id, physical_store FROM store_map WHERE store_id != physical_store")]
    empty = [dict(r) for r in db.q("SELECT c.keyword, s.city FROM coverage c JOIN stores s ON s.store_id=c.store "
                                   "GROUP BY c.keyword, s.city HAVING SUM(c.state='empty') = COUNT(*)")]
    return {"days": [days[0], days[-1]], "first_screens_by_city_day": trust, "unmeasured_pages": gaps,
            "duplicate_stores_counted_once": dup, "searches_with_no_results_anywhere": empty,
            "checks_with_warnings": [r[0] for r in db.q("SELECT summary FROM check_findings WHERE level IN ('warn','fail')")]}


SQL_OK = re.compile(r"^\s*(select|with)\b", re.I)


def run_sql(db, query):
    """Read-only, last resort. Opens the database read-only and refuses anything but a SELECT."""
    if not SQL_OK.match(query) or ";" in query.strip().rstrip(";"):
        raise Refused("Only a single SELECT statement is allowed.")
    con = sqlite3.connect(f"file:{db.path}?mode=ro", uri=True)
    deadline = time.monotonic() + 2
    con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10000)
    try:
        cur = con.execute(query)
        cols = [c[0] for c in cur.description or []]
        rows = cur.fetchmany(50)
        return {"columns": cols, "rows": [list(r) for r in rows], "truncated_to_50_rows": len(rows) == 50}
    except sqlite3.Error as e:
        raise Refused(f"SQL error: {e}")
    finally:
        con.close()


# ---------- schemas (strict: optional fields are nullable but always present) ----------
S = lambda: {"type": "string"}
N = lambda: {"anyOf": [{"type": "string"}, {"type": "null"}]}   # strict mode: nullable via anyOf
BR = ("brand", "Brand name; null means the client brand (we/our).")
FILTERS = {"city": "City name or null", "store": "Store name or id, or null", "keyword": "Keyword or null"}


def schema(props, desc):
    return {"type": "object", "additionalProperties": False, "required": list(props),
            "properties": {k: {**t, "description": desc.get(k, "")} for k, t in props.items()}}


DAY = "YYYY-MM-DD"
TOOLS = [
    ("describe_data", describe_data, "What is tracked (brands, cities, stores, keywords), the dates the data covers, "
     "what 'yesterday', 'this week' and 'last week' mean for this data, and the definitions. Call this first.",
     schema({}, {})),
    ("get_share", get_share, "First-screen share of one brand over a date range, organic and sponsored separately, "
     "with coverage. Optional city, store or keyword filter.",
     schema({"start_day": S(), "end_day": S(), "brand": N(), "city": N(), "store": N(), "keyword": N()},
            {"start_day": DAY, "end_day": DAY, "brand": BR[1], **FILTERS})),
    ("compare_periods", compare_periods, "One brand's share in period A vs period B (e.g. this week vs last week), "
     "with the change in points, organic and sponsored separately.",
     schema({"a_start": S(), "a_end": S(), "b_start": S(), "b_end": S(), "brand": N(), "city": N(), "store": N(), "keyword": N()},
            {"a_start": "period A start " + DAY, "a_end": "period A end", "b_start": "period B start", "b_end": "period B end",
             "brand": BR[1], **FILTERS})),
    ("daily_series", daily_series, "One brand's share day by day over a range (for trends).",
     schema({"start_day": S(), "end_day": S(), "brand": N(), "city": N(), "store": N(), "keyword": N()},
            {"start_day": DAY, "end_day": DAY, "brand": BR[1], **FILTERS})),
    ("brand_ranking", brand_ranking, "Every brand's share over a range, biggest first: who holds the first screen, "
     "competitors.", schema({"start_day": S(), "end_day": S(), "city": N(), "store": N(), "keyword": N()},
                            {"start_day": DAY, "end_day": DAY, **FILTERS})),
    ("find_drops", find_drops, "Keyword x city drops for a brand on a day vs the 7 days before, with since when, "
     "and why (stock, competitors, our ads, worst stores).",
     schema({"day": N(), "brand": N()}, {"day": DAY + " or null for the latest day", "brand": BR[1]})),
    ("explain_change", explain_change, "Why one keyword in one city moved: before/after, our stockouts, competitor "
     "gains, per-store change.", schema({"keyword": S(), "city": S(), "day": N(), "brand": N()},
                                       {"keyword": "keyword", "city": "city", "day": DAY + " or null", "brand": BR[1]})),
    ("stockouts", stockouts, "Out-of-stock products for a brand on a day: confirmed ones (most visible first) and how "
     "many were seen once.", schema({"day": N(), "brand": N(), "include_seen": {"type": "boolean"}},
                                   {"day": DAY + " or null", "brand": BR[1], "include_seen": "also list seen-once items"})),
    ("coverage", coverage, "What was and wasn't measured over a date range, and data-check warnings.",
     schema({"start_day": S(), "end_day": S()}, {"start_day": DAY, "end_day": DAY})),
    ("run_sql", run_sql, "LAST RESORT, read-only single SELECT on the tables listed by describe_data. Use only if no "
     "other tool can answer.", schema({"query": S()}, {"query": "one SELECT statement"})),
]
FUNCS = {name: fn for name, fn, _, _ in TOOLS}
SPECS = [(n, d, s) for n, _, d, s in TOOLS]      # provider-neutral; qs/providers.py wraps them per API


def call(db, name, args):
    """Run a tool. Returns (result_dict, is_error)."""
    fn = FUNCS.get(name)
    if fn is None:
        return {"error": f"unknown tool {name}"}, True
    props = next(s for n, _, _, s in TOOLS if n == name)["properties"]
    if not isinstance(args, dict) or set(args) - set(props):
        return {"error": f"unexpected arguments {sorted(set(args or {}) - set(props))}"}, True
    try:
        return fn(db, **{k: v for k, v in args.items() if v is not None}), False
    except NotTracked as e:
        return {e.key: str(e)}, True
    except Exception as e:                      # a bug in our code, not the model's fault: say so plainly
        return {"error": f"{type(e).__name__}: {e}"}, True


def dumps(x):
    return json.dumps(x, separators=(",", ":"), default=str)
