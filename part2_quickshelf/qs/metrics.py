"""Every number the page and the ask-box show comes from here, so the two can never disagree.

The unit is one first screen: the top FIRST_SCREEN slots a shopper at one physical store saw for
one keyword on one day. For a brand, in each first screen:
  organic share    = its organic slots / slots on that screen   (owned visibility)
  sponsored share  = its sponsored slots / slots on that screen (rented visibility)
  buyable share    = its in-stock slots / slots on that screen  (visible AND sellable)
Organic + sponsored = its total share; the two are always reported apart.

Aggregating many first screens: each is weighted by its keyword's monthly searches (big searches
matter more) and every physical store counts once (a store listed twice is merged by the checks).
Only measured first screens count. If the measured ones carry less than TRUST_MIN of the search
volume in scope, the answer is "not measured" with the reason, never a number and never zero.
A search with no results at all (nothing sold there) has no slots and is left out, not counted as 0.
"""
from collections import defaultdict
from . import config

SCHEMA = """
DROP TABLE IF EXISTS fs_cells;
CREATE TABLE fs_cells (store TEXT, city TEXT, keyword TEXT, day TEXT, monthly_searches INTEGER,
  measured INTEGER, slots INTEGER, state TEXT, PRIMARY KEY (store, keyword, day));
DROP TABLE IF EXISTS fs_brand;
CREATE TABLE fs_brand (store TEXT, keyword TEXT, day TEXT, brand TEXT, organic INTEGER, sponsored INTEGER,
  buyable INTEGER, PRIMARY KEY (store, keyword, day, brand));
"""


def build(db):
    """First-screen tables, from results + the checks' coverage and store_map. Physical stores only."""
    with db.lock:
        db.conn.executescript(SCHEMA)
    fs = config.FIRST_SCREEN
    with db.tx() as c:
        c.execute("""INSERT INTO fs_cells
            SELECT cv.store, s.city, cv.keyword, cv.day, k.monthly_searches, cv.page1_measured,
                   (SELECT COUNT(*) FROM results r WHERE r.store=cv.store AND r.keyword=cv.keyword AND r.day=cv.day AND r.position<=?),
                   cv.state
            FROM coverage cv JOIN stores s ON s.store_id=cv.store JOIN keywords k ON k.keyword=cv.keyword
            WHERE cv.duplicate=0""", (fs,))
        c.execute("""INSERT INTO fs_brand
            SELECT r.store, r.keyword, r.day, r.brand, SUM(1-r.sponsored), SUM(r.sponsored), SUM(r.in_stock)
            FROM results r JOIN fs_cells f ON f.store=r.store AND f.keyword=r.keyword AND f.day=r.day AND f.measured=1
            WHERE r.position<=? GROUP BY r.store, r.keyword, r.day, r.brand""", (fs,))


# ---------- basic lookups ----------
def days(db):
    return [r[0] for r in db.q("SELECT day FROM days ORDER BY day")]


def latest_day(db):
    return days(db)[-1]


def baseline_days(db, day, n=config.BASELINE_DAYS):
    ds = days(db)
    i = ds.index(day)
    return ds[max(0, i - n):i]


def cities(db):
    return [r[0] for r in db.q("SELECT DISTINCT city FROM fs_cells ORDER BY city")]


def stores_in(db, city=None):
    return [r[0] for r in db.q("SELECT DISTINCT store FROM fs_cells WHERE (? IS NULL OR city=?) ORDER BY store", (city, city))]


def brands(db):
    return [r[0] for r in db.q("SELECT DISTINCT brand FROM fs_brand ORDER BY brand")]


# ---------- the one aggregation everything uses ----------
def _cells(db, day_list, city=None, keyword=None, store=None):
    ph = ",".join("?" * len(day_list))
    return db.q(f"SELECT * FROM fs_cells WHERE day IN ({ph}) AND (? IS NULL OR city=?) AND (? IS NULL OR keyword=?) "
                f"AND (? IS NULL OR store=?) AND NOT (measured=1 AND slots=0)",
                (*day_list, city, city, keyword, keyword, store, store))


def share(db, brand, day_list, city=None, keyword=None, store=None):
    """Search-volume-weighted first-screen share of `brand` over the given days and scope.
    Returns {"measured": True, organic, sponsored, total, buyable, coverage, screens} or
    {"measured": False, "coverage", "reason"}. Shares are fractions (0.25 = 25%)."""
    if isinstance(day_list, str):
        day_list = [day_list]
    cells = _cells(db, day_list, city, keyword, store)
    if not cells:
        ph = ",".join("?" * len(day_list))
        empty = db.one(f"SELECT COUNT(*) FROM fs_cells WHERE day IN ({ph}) AND measured=1 AND slots=0 AND (? IS NULL OR city=?) "
                       f"AND (? IS NULL OR keyword=?) AND (? IS NULL OR store=?)",
                       (*day_list, city, city, keyword, keyword, store, store))[0]
        return {"measured": False, "coverage": 0.0, "no_results": bool(empty),
                "reason": ("this search returns no results at all here, so there is no share to report (not 0%)"
                           if empty else "nothing in this scope was crawled")}
    w_all = sum(c["monthly_searches"] for c in cells)
    measured = [c for c in cells if c["measured"]]
    w_m = sum(c["monthly_searches"] for c in measured)
    coverage = w_m / w_all if w_all else 0.0
    if not measured or coverage < config.TRUST_MIN:
        missing = [c for c in cells if not c["measured"]]
        not_crawled = sum(c["state"] == "not crawled" for c in missing)
        why = []
        if not_crawled:
            why.append(f"{not_crawled} not crawled yet")
        if len(missing) - not_crawled:
            why.append(f"{len(missing) - not_crawled} could not be read from the platform")
        return {"measured": False, "coverage": coverage,
                "reason": f"only {coverage:.0%} of first screens (by search volume) were measured; "
                          f"of {len(cells)}, {' and '.join(why)}"}
    ph = ",".join("?" * len(day_list))
    got = {(r["store"], r["keyword"], r["day"]): r for r in db.q(
        f"SELECT * FROM fs_brand WHERE brand=? AND day IN ({ph}) AND (? IS NULL OR keyword=?) AND (? IS NULL OR store=?)",
        (brand, *day_list, keyword, keyword, store, store))}
    acc = defaultdict(float)
    for c in measured:
        b = got.get((c["store"], c["keyword"], c["day"]))
        w = c["monthly_searches"] / w_m
        if b:
            acc["organic"] += w * b["organic"] / c["slots"]
            acc["sponsored"] += w * b["sponsored"] / c["slots"]
            acc["buyable"] += w * b["buyable"] / c["slots"]
    return {"measured": True, "organic": acc["organic"], "sponsored": acc["sponsored"],
            "total": acc["organic"] + acc["sponsored"], "buyable": acc["buyable"],
            "coverage": coverage, "screens": len(measured)}


def series(db, brand, city=None, keyword=None, store=None, day_list=None):
    """Daily share, oldest first: [(day, share-dict), ...]."""
    return [(d, share(db, brand, [d], city, keyword, store)) for d in (day_list or days(db))]


def compare(db, brand, day=None, city=None, keyword=None, store=None):
    """Yesterday (the latest day, or `day`) vs the BASELINE_DAYS before it."""
    day = day or latest_day(db)
    base = baseline_days(db, day)
    now, before = share(db, brand, [day], city, keyword, store), share(db, brand, base, city, keyword, store)
    out = {"day": day, "baseline_days": base, "now": now, "before": before}
    if now["measured"] and before["measured"]:
        out["change"] = {k: now[k] - before[k] for k in ("organic", "sponsored", "total", "buyable")}
    return out


def brand_shares(db, day_list, city=None, keyword=None, store=None):
    """Every brand's share in scope, biggest first."""
    rows = [(b, share(db, b, day_list, city, keyword, store)) for b in brands(db)]
    return sorted([r for r in rows if r[1]["measured"]], key=lambda r: -r[1]["total"])


# ---------- since when ----------
def change_start(points, min_drop=config.MIN_DROP, min_z=config.MIN_Z):
    """When did a drop start? Splits a daily series at the point that best separates a 'before'
    level from an 'after' level (least squares). It counts as a drop only if the after-level is at
    least `min_drop` lower AND that gap is `min_z` times its standard error, where the noise is
    measured inside the two periods (measuring it over the whole series would let the drop itself
    inflate the noise and hide real drops). Returns (start_day, before_mean, after_mean, z) or None.
    Unmeasured days are skipped, never treated as zero."""
    pts = [(d, v) for d, v in points if v is not None]
    if len(pts) < 3:
        return None
    best = None
    for i in range(1, len(pts)):
        a, b = [v for _, v in pts[:i]], [v for _, v in pts[i:]]
        ma, mb = sum(a) / len(a), sum(b) / len(b)
        sse = sum((v - ma) ** 2 for v in a) + sum((v - mb) ** 2 for v in b)
        if best is None or sse < best[0]:
            best = (sse, i, ma, mb)
    sse, i, ma, mb = best
    noise = (sse / max(1, len(pts) - 2)) ** 0.5
    se = noise * (1 / i + 1 / (len(pts) - i)) ** 0.5
    z = (ma - mb) / se if se > 0 else (float("inf") if ma > mb else 0.0)
    return (pts[i][0], ma, mb, z) if ma - mb >= min_drop and z >= min_z else None


# ---------- where we lost ground, and why ----------
def movers(db, brand, day=None, min_drop=config.MIN_DROP):
    """Keyword x city scopes where `brand`'s first-screen share fell, biggest impact first.
    Impact = share points lost x monthly searches x stores in scope, i.e. its weight in the headline.
    Detected per city, not per store: one store's first screen moves 12.5 points per slot, and
    testing every store x keyword separately raises false alarms; stores are shown inside a city's
    drop instead (explain()['stores'])."""
    day = day or latest_day(db)
    scopes = [(k, c, None) for k in [r[0] for r in db.q("SELECT keyword FROM keywords")] for c in cities(db)]
    vol = dict(db.q("SELECT keyword, monthly_searches FROM keywords"))
    out = []
    for kw, city, store in scopes:
        cmp_ = compare(db, brand, day, city, kw, store)
        if "change" not in cmp_ or cmp_["change"]["total"] > -min_drop:
            continue
        n_stores = 1 if store else len(stores_in(db, city))
        pts = [(d, s["total"] if s["measured"] else None) for d, s in series(db, brand, city, kw, store, days(db)[:days(db).index(day) + 1])]
        since = change_start(pts, min_drop)
        if since is None:
            continue                     # within this scope's normal day-to-day movement
        # Same labels as stockouts: confirmed once it has lasted 2+ days (or is very strong on day one);
        # a drop that only started today is "new" and goes on the watch list, not the headline.
        confirmed = since[0] < day or since[3] >= config.MIN_Z_DAY_ONE
        out.append({"keyword": kw, "city": city or db.one("SELECT city FROM fs_cells WHERE store=?", (store,))[0],
                    "store": store, "compare": cmp_, "since": since,
                    "confidence": "confirmed" if confirmed else "new",
                    "impact": -cmp_["change"]["total"] * vol[kw] * n_stores})
    return sorted(out, key=lambda m: (m["confidence"] != "confirmed", -m["impact"]))


def explain(db, brand, keyword, city=None, store=None, day=None):
    """Why did `brand` drop here? Compares the period since the drop started (or yesterday) with the
    period before, and checks, in this order: stock (our products listed but unbuyable / confirmed
    stockouts), our own ads, then who gained."""
    day = day or latest_day(db)
    ds = days(db)[:days(db).index(day) + 1]
    pts = [(d, s["total"] if s["measured"] else None) for d, s in series(db, brand, city, keyword, store, ds)]
    cp = change_start(pts)
    after = [d for d in ds if cp and d >= cp[0]] or [day]
    before = [d for d in ds if cp and d < cp[0]][-config.BASELINE_DAYS:] or baseline_days(db, day)
    a, b = share(db, brand, after, city, keyword, store), share(db, brand, before, city, keyword, store)
    out = {"keyword": keyword, "city": city, "store": store, "since": cp[0] if cp else None,
           "after_days": after, "before_days": before, "after": a, "before": b}
    if not (a["measured"] and b["measured"]):
        return out
    out["ours"] = {k: a[k] - b[k] for k in ("organic", "sponsored", "total", "buyable")}
    # stock: unbuyable share = visible but out of stock
    out["unbuyable_now"] = a["total"] - a["buyable"]
    st = [s for s in stores_in(db, city)] if not store else [store]
    ph_s, ph_d = ",".join("?" * len(st)), ",".join("?" * len(after))
    out["stockouts"] = [dict(r) for r in db.q(
        f"SELECT so.store, so.product_id, so.title, MIN(so.since) since, MAX(so.days_running) days_running, so.confidence "
        f"FROM stockouts so WHERE so.brand=? AND so.confidence='confirmed' AND so.store IN ({ph_s}) AND so.day IN ({ph_d}) "
        f"AND so.product_id IN (SELECT DISTINCT product_id FROM results WHERE keyword=? AND position<=?) "
        f"GROUP BY so.store, so.product_id ORDER BY so.store", (brand, *st, *after, keyword, config.FIRST_SCREEN))]
    gains = []
    for other in brands(db):
        if other == brand:
            continue
        x, y = share(db, other, after, city, keyword, store), share(db, other, before, city, keyword, store)
        if x["measured"] and y["measured"]:
            gains.append({"brand": other, "organic": x["organic"] - y["organic"], "sponsored": x["sponsored"] - y["sponsored"],
                          "total": x["total"] - y["total"], "now_total": x["total"], "now_sponsored": x["sponsored"]})
    # gainers are ranked on organic+sponsored internally, but only their organic and sponsored changes are shown
    out["gainers"] = sorted([g for g in gains if g["total"] > 0.01], key=lambda g: -g["total"])[:3]
    if not store:
        per = []
        for s in stores_in(db, city):
            x, y = share(db, brand, after, city, keyword, s), share(db, brand, before, city, keyword, s)
            ok = x["measured"] and y["measured"]
            per.append({"store": s, "measured": ok,
                        "organic_change": (x["organic"] - y["organic"]) if ok else None,
                        "sponsored_change": (x["sponsored"] - y["sponsored"]) if ok else None})
        # worst first by ORGANIC change: owned visibility is what matters most (and Peakfuel barely runs ads)
        out["stores"] = sorted(per, key=lambda p: p["organic_change"] if p["organic_change"] is not None else 9)
    return out


def stock_alerts(db, brand, day=None):
    """Stockouts on `day`, most visible first. confirmed -> headline; seen -> drill-down."""
    day = day or latest_day(db)
    rows = [dict(r) for r in db.q(
        "SELECT so.*, m.city FROM stockouts so JOIN store_map m ON m.store_id=so.store WHERE so.brand=? AND so.day=? "
        "ORDER BY so.usual_first_screen_demand DESC, so.days_running DESC", (brand, day))]
    return {"confirmed": [r for r in rows if r["confidence"] == "confirmed"],
            "seen": [r for r in rows if r["confidence"] == "seen"]}


def coverage_note(db, day=None):
    """What was and wasn't measured, in plain words, for the page footer and the ask-box."""
    day = day or latest_day(db)
    out = []
    for r in db.q("SELECT * FROM day_trust WHERE day=? ORDER BY city", (day,)):
        out.append(f"{r['city']}: {r['page1_measured']}/{r['searches']} first screens measured"
                   + ("" if r["trusted"] else " - too few, numbers hidden"))
    for r in db.q("SELECT summary FROM check_findings WHERE level IN ('warn','fail') ORDER BY level"):
        out.append(r[0])
    return out
