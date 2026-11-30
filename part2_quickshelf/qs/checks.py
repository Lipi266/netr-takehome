"""Data checks: decide what can be trusted before anything is shown. Offline, from stored data only.

The crawler already refused responses that broke the API contract (qs/validate.py). These checks
look across responses for problems no single response can reveal, and write the tables the page
and the ask-box read:

  store_map     store_id -> physical store. Two store ids whose results are identical on nearly
                every search are one store listed twice; counting both would double its weight.
  coverage      per store x keyword x day: was page 1 (the first screen) measured? all pages?
  day_trust     per city x day: share of first screens measured; below TRUST_MIN the page shows
                "not measured" for that city-day instead of a number.
  stock_status  per product x physical store x day: in stock / out of stock / conflicting, from
                every search the product appeared in that day (the API has no stock endpoint).
  stockouts     out-of-stock runs: new (first day) or persistent (2+ days in a row), with since.
  check_findings  one line per check: pass / warn / fail / info, with the evidence.

Nothing here knows which stores, days or brands the mock misbehaves for.
"""
import json, statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from . import config

TRUST_MIN = config.TRUST_MIN  # first-screen coverage needed to show a city-day's numbers
ALIAS_MIN_SHARE = 0.95    # identical on >= 95% of compared searches -> same physical store
ALIAS_MIN_COMPARED = 10   # ...over at least this many searches
SAME_DAY_MIN_KEYWORDS = 3 # identical on every keyword of one day (>= 3) -> one store served the other's data

SCHEMA = """
DROP TABLE IF EXISTS store_map;
CREATE TABLE store_map (store_id TEXT PRIMARY KEY, physical_store TEXT, city TEXT, reason TEXT);
DROP TABLE IF EXISTS coverage;
CREATE TABLE coverage (store TEXT, keyword TEXT, day TEXT, physical_store TEXT, duplicate INTEGER,
  page1_measured INTEGER, all_measured INTEGER, results_known INTEGER, state TEXT, note TEXT,
  PRIMARY KEY (store, keyword, day));
DROP TABLE IF EXISTS day_trust;
CREATE TABLE day_trust (city TEXT, day TEXT, searches INTEGER, page1_measured INTEGER,
  share REAL, trusted INTEGER, PRIMARY KEY (city, day));
DROP TABLE IF EXISTS stock_status;
CREATE TABLE stock_status (store TEXT, day TEXT, product_id TEXT, brand TEXT, title TEXT,
  searches INTEGER, searches_oos INTEGER, status TEXT, PRIMARY KEY (store, day, product_id));
DROP TABLE IF EXISTS stockouts;
CREATE TABLE stockouts (store TEXT, day TEXT, product_id TEXT, brand TEXT, title TEXT,
  since TEXT, days_running INTEGER, kind TEXT, evidence TEXT,
  confidence TEXT,                    -- confirmed: out of stock in 2+ searches that day, or 2+ days running; seen: once
  usual_first_screen_demand REAL,     -- avg monthly searches of the first screens it sat on, previous 7 days
  usual_best_position INTEGER,        -- median best position over the previous 7 days
  PRIMARY KEY (store, day, product_id));
DROP TABLE IF EXISTS check_findings;
CREATE TABLE check_findings (check_name TEXT, level TEXT, summary TEXT, detail TEXT, checked_at TEXT);
"""


def page1_lists(db):
    """(store, keyword, day) -> ordered tuple of page-1 rows, built in Python so order is guaranteed."""
    out = defaultdict(list)
    for r in db.q("SELECT store, keyword, day, position, product_id, price, in_stock, sponsored FROM results "
                  "WHERE page = 1 ORDER BY store, keyword, day, position"):
        out[(r["store"], r["keyword"], r["day"])].append(tuple(r)[3:])
    return {k: tuple(v) for k, v in out.items()}


def run(db, log=print):
    with db.lock:
        db.conn.executescript(SCHEMA)
    findings = []
    add = lambda name, level, summary, detail=None: findings.append((name, level, summary, json.dumps(detail or {})))

    stores = {r["store_id"]: dict(r) for r in db.q("SELECT * FROM stores")}
    days = [r["day"] for r in db.q("SELECT day FROM days ORDER BY day")]
    keywords = [r["keyword"] for r in db.q("SELECT keyword FROM keywords")]

    # ---------- 1. one physical store listed under two ids ----------
    fp = page1_lists(db)
    by_store = defaultdict(dict)
    for (s, k, d), f in fp.items():
        by_store[s][(k, d)] = f
    ids = sorted(stores)
    physical = {s: s for s in ids}
    same_day = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            common = set(by_store[a]) & set(by_store[b])
            if not common:
                continue
            same = [kd for kd in common if by_store[a][kd] == by_store[b][kd]]
            share = len(same) / len(common)
            if share == 1.0 and len(common) < ALIAS_MIN_COMPARED:
                # identical on everything compared so far, but too little to call it one store (e.g. a crawl
                # still in progress). Not flagged as a one-day mix-up either: that needs them to differ elsewhere.
                add("duplicate_store", "info", f"{a} and {b} have matched on all {len(common)} searches compared so far; "
                    f"too few to decide whether they are one store")
                continue
            if share >= ALIAS_MIN_SHARE and len(common) >= ALIAS_MIN_COMPARED:
                physical[b] = physical[a]
                coords = (stores[a]["lat"], stores[a]["lng"]) == (stores[b]["lat"], stores[b]["lng"])
                add("duplicate_store", "warn",
                    f"{b} ({stores[b]['name']}) shows exactly the same results as {a} ({stores[a]['name']}) on "
                    f"{len(same)}/{len(common)} searches{' and has the same coordinates' if coords else ''}: "
                    f"treated as one store, counted once", {"store": b, "same_as": a, "share": share, "same_coords": coords})
            else:
                per_day = defaultdict(lambda: [0, 0])
                for k, d in common:
                    per_day[d][0] += 1
                    per_day[d][1] += by_store[a][(k, d)] == by_store[b][(k, d)]
                for d, (n, eq) in per_day.items():
                    if n >= SAME_DAY_MIN_KEYWORDS and eq == n:
                        same_day.append((a, b, d, n))
    for a, b, d, n in same_day:
        add("same_results_one_day", "fail",
            f"{a} and {b} show identical results on all {n} keywords on {d} but not on other days: one of them "
            f"was served the other's data; both marked not measured that day", {"stores": [a, b], "day": d})
    suspect = {(s, d) for a, b, d, _ in same_day for s in (a, b)}
    if not any(f[0] == "duplicate_store" for f in findings):
        add("duplicate_store", "pass", "no two store ids show the same results")
    if not same_day:
        add("same_results_one_day", "pass", "no store showed another store's results on any single day")
    dup_of = {s: p for s, p in physical.items() if p != s}
    with db.tx() as c:
        for s in ids:
            reason = f"same results as {physical[s]}" if s in dup_of else "own results"
            c.execute("INSERT INTO store_map VALUES (?,?,?,?)", (s, physical[s], stores[s]["city"], reason))

    # ---------- 2. coverage: what was measured ----------
    searches = {(r["store"], r["keyword"], r["day"]): dict(r) for r in db.q("SELECT * FROM searches")}
    p1 = {(r["store"], r["keyword"], r["day"]) for r in db.q("SELECT store, keyword, day FROM pages WHERE page=1 AND state='accepted'")}
    cov_rows, not_crawled = [], 0
    for d in days:
        for k in keywords:
            for s in ids:
                se = searches.get((s, k, d))
                state = se["state"] if se else "not crawled"
                not_crawled += se is None
                bad = (s, d) in suspect
                page1 = int((s, k, d) in p1 and not bad)
                full = int(page1 and state in ("complete", "empty"))
                note = "identical to another store's results that day" if bad else (se["notes"] if se else None)
                cov_rows.append((s, k, d, physical[s], int(s in dup_of), page1, full,
                                 int(page1 and state != "unmeasured"), "suspect" if bad else state, note))
    with db.tx() as c:
        c.executemany("INSERT INTO coverage VALUES (?,?,?,?,?,?,?,?,?,?)", cov_rows)
    total = len(cov_rows)
    st = Counter(r[8] for r in cov_rows)
    add("coverage", "pass" if st.get("complete", 0) + st.get("empty", 0) == total else "warn",
        f"{total} searches: {st.get('complete', 0)} fully measured, {st.get('empty', 0)} confirmed no results, "
        f"{st.get('partial', 0)} first screen only (deeper pages unmeasured), {st.get('unmeasured', 0)} unmeasured, "
        f"{st.get('suspect', 0)} suspect, {not_crawled} not crawled", dict(st))
    un = db.q("SELECT day, page, reason, COUNT(*) n, COUNT(DISTINCT store) stores FROM pages WHERE state='unmeasured' "
              "GROUP BY day, page, reason ORDER BY n DESC")
    if un:
        add("unmeasured_pattern", "warn", "; ".join(f"{r['n']} page-{r['page']} pages on {r['day']} across {r['stores']} "
                                                    f"store(s): {r['reason']}" for r in un[:4]),
            [dict(r) for r in un])

    # ---------- 3. city x day trust gate ----------
    trust = []
    for d in days:
        for city in sorted({stores[s]["city"] for s in ids}):
            rows = [r for r in cov_rows if r[2] == d and stores[r[0]]["city"] == city and not r[4]]
            n, m = len(rows), sum(r[5] for r in rows)
            trust.append((city, d, n, m, m / n if n else 0.0, int(n > 0 and m / n >= TRUST_MIN)))
    with db.tx() as c:
        c.executemany("INSERT INTO day_trust VALUES (?,?,?,?,?,?)", trust)
    low = [t for t in trust if not t[5]]
    add("day_trust", "warn" if low else "pass",
        f"{len(trust) - len(low)}/{len(trust)} city-days have >= {TRUST_MIN:.0%} of first screens measured"
        + (f"; not trusted: {', '.join(f'{t[0]} {t[1]} ({t[4]:.0%})' for t in low)}" if low else ""))

    # ---------- 4. catalogue: a product id must always mean the same product ----------
    conflicts = db.q("SELECT product_id, COUNT(DISTINCT brand) b, COUNT(DISTINCT title) t, COUNT(DISTINCT mrp) m "
                     "FROM results GROUP BY product_id HAVING b > 1 OR t > 1 OR m > 1")
    n_products = db.one("SELECT COUNT(DISTINCT product_id) FROM results")[0]
    add("catalogue_consistency", "fail" if conflicts else "pass",
        f"{len(conflicts)} of {n_products} product ids change brand, title or MRP between rows"
        if conflicts else f"all {n_products} product ids keep the same brand, title and MRP everywhere",
        [dict(r) for r in conflicts[:20]])

    # ---------- 5. prices ----------
    bad_price = db.one("SELECT COUNT(*) FROM results WHERE price <= 0 OR price > mrp")[0]
    add("price_sanity", "fail" if bad_price else "pass",
        f"{bad_price} rows with price <= 0 or above MRP" if bad_price else "every price is > 0 and <= MRP")
    spread = db.one("SELECT COUNT(*) n, SUM(k > 1) diff FROM (SELECT COUNT(DISTINCT price) k FROM results r "
                    "JOIN store_map m ON m.store_id = r.store AND m.physical_store = r.store GROUP BY store, day, product_id)")
    add("price_consistency_across_searches", "info",
        f"for {spread['diff'] or 0} of {spread['n']} product-store-days ({(spread['diff'] or 0) / max(1, spread['n']):.0%}) the "
        f"price differs between searches on the same day; the page uses the lowest price seen")

    # ---------- 6. stock, per product x physical store x day, from every search it appeared in ----------
    ss = db.q("SELECT r.store, r.day, r.product_id, MAX(r.brand) brand, MAX(r.title) title, COUNT(*) n, "
              "SUM(1 - r.in_stock) oos FROM results r JOIN store_map m ON m.store_id = r.store AND m.physical_store = r.store "
              "GROUP BY r.store, r.day, r.product_id")
    status_rows = [(r["store"], r["day"], r["product_id"], r["brand"], r["title"], r["n"], r["oos"],
                    "out_of_stock" if r["oos"] == r["n"] else ("in_stock" if r["oos"] == 0 else "conflicting")) for r in ss]
    with db.tx() as c:
        c.executemany("INSERT INTO stock_status VALUES (?,?,?,?,?,?,?,?)", status_rows)
    sc = Counter(r[7] for r in status_rows)
    add("stock_consistency", "info",
        f"{sc['conflicting']} of {len(status_rows)} product-store-days show the product in stock in one search and out of "
        f"stock in another on the same day: treated as noise, not a stockout. Out of stock in every search: {sc['out_of_stock']}")

    # How visible a product usually is at a store: the search demand of the first screens it sat on.
    # Used to rank stockout alerts: a product that sat on big first screens last week matters most.
    vis = defaultdict(dict)
    for r in db.q("SELECT r.store, r.product_id, r.day, SUM(k.monthly_searches) demand, MIN(r.position) best "
                  "FROM results r JOIN keywords k ON k.keyword = r.keyword "
                  "JOIN store_map m ON m.store_id = r.store AND m.physical_store = r.store "
                  "WHERE r.position <= ? GROUP BY r.store, r.product_id, r.day", (config.FIRST_SCREEN,)):
        vis[(r["store"], r["product_id"])][r["day"]] = (r["demand"], r["best"])

    def usual(s, pid, d):
        i = days.index(d)
        window = days[max(0, i - config.BASELINE_DAYS):i] or [d]      # day 1 has no history: use itself
        seen = vis.get((s, pid), {})
        demand = sum(seen.get(w, (0, None))[0] for w in window) / len(window)
        bests = [seen[w][1] for w in window if w in seen]
        return round(demand, 1), (int(statistics.median(bests)) if bests else None)

    # Stockout runs: out of stock in every search it appeared in that day (new on day 1, persistent
    # after). Confirmed = 2+ searches agree that day, or 2+ days running; seen = one sighting, which
    # random stock noise produces often (most products appear in only one search).
    by_ps = defaultdict(dict)
    for r in status_rows:
        by_ps[(r[0], r[2])][r[1]] = r
    outs = []
    for (s, pid), per_day in by_ps.items():
        run_start, length = None, 0
        for d in days:
            r = per_day.get(d)
            if r and r[7] == "out_of_stock":
                run_start, length = (run_start or d), length + 1
                kind = "new" if length == 1 else "persistent"
                confidence = "confirmed" if r[6] >= 2 or length >= 2 else "seen"
                where = {1: "in the only search it appears in", 2: "in both searches it appears in"}.get(
                    r[5], f"in all {r[5]} searches it appears in")
                evidence = f"out of stock {where}" + (f", {length} days running" if length > 1 else "")
                outs.append((s, d, pid, r[3], r[4], run_start, length, kind, evidence, confidence, *usual(s, pid, d)))
            else:
                run_start, length = None, 0      # in stock, conflicting, or not seen: the run ends
    with db.tx() as c:
        c.executemany("INSERT INTO stockouts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", outs)
    last = days[-1]
    conf_last = [o for o in outs if o[1] == last and o[9] == "confirmed"]
    add("stockouts", "info",
        f"on {last}: {len(conf_last)} confirmed and {sum(o[1] == last and o[9] == 'seen' for o in outs)} seen-once stockouts "
        f"across all brands (seen-once is mostly stock noise; drill-down only). All days: "
        f"{sum(o[9] == 'confirmed' for o in outs)} confirmed, {sum(o[9] == 'seen' for o in outs)} seen once")

    # ---------- 7. did the ad layout change? ----------
    # The usual pattern is learned from the data (the most common set of sponsored page-1 positions),
    # never assumed; the check reports where and since when searches stopped following it.
    pattern = {k: ",".join(str(row[0]) for row in rows if row[4]) or "none" for k, rows in fp.items()}
    if pattern:
        usual_p, n_usual = Counter(pattern.values()).most_common(1)[0]
        odd = {k: p for k, p in pattern.items() if p != usual_p}
        if not odd:
            add("ad_pattern_changed", "pass", f"no: every one of {len(pattern)} first screens puts ads in the same "
                f"positions ({usual_p}; learned from the data, not assumed)")
        else:
            top = lambda i: dict(Counter(k[i] for k in odd).most_common(3))
            add("ad_pattern_changed", "warn",
                f"yes, in {len(odd)}/{len(pattern)} first screens (usual positions: {usual_p}); first seen {min(k[2] for k in odd)}; "
                f"new patterns {dict(Counter(odd.values()).most_common(3))}; most affected days {top(2)}, "
                f"stores {top(0)}, keywords {top(1)}", {"usual": usual_p, "changed": len(odd)})

    # ---------- 8. empty searches: structural, or a glitch? ----------
    empties = db.q("SELECT c.keyword, s.city, SUM(c.state='empty') e, COUNT(*) n FROM coverage c JOIN stores s ON s.store_id = c.store "
                   "WHERE c.page1_measured = 1 GROUP BY c.keyword, s.city HAVING e > 0")
    for r in empties:
        level = "info" if r["e"] == r["n"] else "warn"
        add("empty_searches", level, f"'{r['keyword']}' in {r['city']}: no results in {r['e']}/{r['n']} measured searches"
            + (" (every store, every day: nothing sold there)" if level == "info" else " (only sometimes: check)"))

    # ---------- 9. rows the crawler accepted but flagged ----------
    w = db.one("SELECT COUNT(*) FROM raw_responses WHERE verdict='accepted' AND warnings != '[]'")[0]
    add("row_warnings", "warn" if w else "pass", f"{w} accepted responses had odd rows" if w else "no odd rows in accepted responses")

    with db.tx() as c:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        c.executemany("INSERT INTO check_findings VALUES (?,?,?,?,?)", [(*f, now) for f in findings])
    return findings
