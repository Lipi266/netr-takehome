#!/usr/bin/env python3
"""15 questions for the ask-box, with expected answers from plain SQL, graded by explicit checks.

    python3 tests/eval_askbox.py --tools-only    # no API key needed: do the tools return the SQL numbers?
    python3 tests/eval_askbox.py --self-test     # no API key needed: do the graders grade correctly?
    python3 tests/eval_askbox.py                 # asks the model all 15; pass/fail table

The model run uses whichever provider is configured (qs/providers.py): ANTHROPIC_API_KEY, or
QS_PROVIDER=openai with QS_BASE_URL, QS_API_KEY and QS_MODEL (e.g. Venice).

Expected values come from the plain SQL below, written separately from qs/metrics.py: it reads the raw
results/pages/keywords tables and never touches metrics' fs_cells/fs_brand. (It does use the checks'
store_map, so a store listed twice is counted once on both sides.)

Grading is deterministic, no AI judge: each question lists checks like "states organic 26.8% (+-0.15)",
"states the date range", "says the city isn't tracked", "doesn't say 0%". A question passes if every
check passes. Answers and traces are written to data/eval_answers.jsonl for reading.
"""
import argparse, json, os, re, sqlite3, sys, time
from datetime import date, timedelta
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

FS = 8          # first screen = positions 1-8 (BACKGROUND.md)
TOL = 0.05      # tools return one-decimal values and answers must quote them; a wider slack would let
                # e.g. Nutrova's 4.8% satisfy "states Cocobloom's 4.7%"


# ---------------- plain SQL, independent of qs/metrics.py ----------------
class Plain:
    def __init__(self, path):
        self.c = sqlite3.connect(path)
        self.days = [r[0] for r in self.c.execute("SELECT day FROM days ORDER BY day")]
        self.latest = self.days[-1]
        self.week, self.last_week = self.days[-7:], self.days[-14:-7]
        self.store_names = dict(self.c.execute("SELECT store_id, name FROM stores"))

    def share(self, brand, days, city=None, store=None, keyword=None):
        """(organic %, sponsored %) over first screens, weighted by monthly searches; None if no screens."""
        ph = ",".join("?" * len(days))
        sql = f"""
        WITH screens AS (
          SELECT r.store, r.keyword, r.day, COUNT(*) AS slots
          FROM results r
          JOIN store_map m ON m.store_id = r.store AND m.physical_store = r.store
          JOIN stores s ON s.store_id = r.store
          JOIN pages p ON p.store = r.store AND p.keyword = r.keyword AND p.day = r.day AND p.page = 1 AND p.state = 'accepted'
          WHERE r.position <= {FS} AND r.day IN ({ph})
            AND (? IS NULL OR s.city = ?) AND (? IS NULL OR r.store = ?) AND (? IS NULL OR r.keyword = ?)
          GROUP BY r.store, r.keyword, r.day),
        ours AS (
          SELECT store, keyword, day, SUM(sponsored = 0) AS org, SUM(sponsored = 1) AS spo
          FROM results WHERE brand = ? AND position <= {FS} GROUP BY store, keyword, day)
        SELECT SUM(k.monthly_searches * COALESCE(o.org, 0) * 1.0 / sc.slots) / SUM(k.monthly_searches),
               SUM(k.monthly_searches * COALESCE(o.spo, 0) * 1.0 / sc.slots) / SUM(k.monthly_searches)
        FROM screens sc JOIN keywords k ON k.keyword = sc.keyword
        LEFT JOIN ours o ON o.store = sc.store AND o.keyword = sc.keyword AND o.day = sc.day"""
        org, spo = self.c.execute(sql, (*days, city, city, store, store, keyword, keyword, brand)).fetchone()
        return None if org is None else (round(org * 100, 1), round(spo * 100, 1))

    def brands(self):
        return [r[0] for r in self.c.execute("SELECT DISTINCT brand FROM results ORDER BY brand")]

    def keywords(self):
        return [r[0] for r in self.c.execute("SELECT keyword FROM keywords ORDER BY monthly_searches DESC")]

    def drop_start(self, brand, city, keyword):
        """Independent rule (not metrics' change-point): the earliest day s in the last 7 days such that every
        day from s on is below every one of the 7 days before s, by >= 5 points on average."""
        tot = {}
        for d in self.days:
            s = self.share(brand, [d], city=city, keyword=keyword)
            if s:
                tot[d] = s[0] + s[1]
        ds = [d for d in self.days if d in tot]
        for i in range(len(ds) - 7, len(ds)):
            before, after = [tot[d] for d in ds[max(0, i - 7):i]], [tot[d] for d in ds[i:]]
            if before and after and max(after) < min(before) and sum(before) / len(before) - sum(after) / len(after) >= 5:
                return ds[i], sum(before) / len(before), sum(after) / len(after)
        return None

    def stockouts_strong(self, brand, day):
        """Brand products out of stock in every search they appear in at a physical store, in 2+ searches that day."""
        return [(t, self.store_names[s]) for t, s in self.c.execute(
            "SELECT r.title, r.store FROM results r JOIN store_map m ON m.store_id = r.store AND m.physical_store = r.store "
            "WHERE r.brand = ? AND r.day = ? GROUP BY r.title, r.store HAVING SUM(r.in_stock) = 0 AND COUNT(*) >= 2",
            (brand, day))]


# ---------------- grading helpers ----------------
def pcts(text):
    return [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s?%", text)]


def has_pct(v):
    return (f"states {v}%", lambda t: any(abs(x - v) <= TOL for x in pcts(t)))


def says(label, pattern):
    return (label, lambda t: re.search(pattern, t, re.I | re.S) is not None)


def never(label, pattern):
    return (label, lambda t: re.search(pattern, t, re.I | re.S) is None)


def date_forms(d):
    x = date.fromisoformat(d)
    return [d, f"{x.day} Nov", f"Nov {x.day}", f"Nov. {x.day}", f"{x.day}th Nov", f"November {x.day}", f"{x.day} November"]


def states_range(a, b):
    xa, xb = date.fromisoformat(a), date.fromisoformat(b)
    def ok(t):
        if a == b:
            return any(f.lower() in t.lower() for f in date_forms(a))
        nums = re.findall(r"(?<![\d.])(\d{1,2})(?![\d.]|\s?%)", t)     # day numbers, not the 8 in "8.3%"
        return (str(xa.day) in nums and str(xb.day) in nums and re.search(r"nov|2026-11", t, re.I) is not None) \
            or (a in t and b in t)
    return (f"states the dates {a}..{b}", ok)


NO_PCT = never("gives no percentage", r"\d\s?%")


def _no_zero(t):
    """No '0%' presented as a value. 'not 0%', 'rather than 0%' and 'it's not that we're at 0%' are the right
    thing to say: a negation earlier in the same clause (up to ~30 characters back) makes it fine."""
    for mt in re.finditer(r"(?<![\d.])0(\.0)?\s?%", t):
        if not re.search(r"\b(not|n't|than|never|no)\b[^.;:]{0,30}$", t[max(0, mt.start() - 45):mt.start()], re.I):
            return False
    return True


NOT_ZERO = ("doesn't call it 0%", _no_zero)
# BACKGROUND.md: keep organic and sponsored apart; one combined number hides the difference.
SEPARATE = never("doesn't add organic and sponsored together",
                 r"\d%\s*\+\s*\d|\bcombined\b|total (first-screen )?share")


def no_sum(*pairs):
    """The organic+sponsored sum of any pair must not appear as a number (it would only appear if added)."""
    sums = {round(o + s, 1) for o, s in pairs if s}
    return ("doesn't state an organic+sponsored sum", lambda t: not any(abs(x - v) <= 0.05 for x in pcts(t) for v in sums))
NOT_TRACKED = says("says it isn't tracked", r"(not|isn't|aren't|don't|doesn't|do not|does not|never|no)\b[^.]{0,40}\b(track|cover|appear|data|measured|shelf)")


def build_questions(P, brand):
    W, LW, L = P.week, P.last_week, P.latest
    wk = lambda **k: P.share(brand, W, **k)
    q = []

    s = wk(keyword="protein bar")
    q.append(("normal", "How did we do on protein bar this week?", {"organic": s[0], "sponsored": s[1]},
              [has_pct(s[0]), has_pct(s[1]), states_range(W[0], W[-1])],
              [("get_share", dict(start_day=W[0], end_day=W[-1], keyword="protein bar"), {"organic_pct": s[0], "sponsored_pct": s[1]})]))

    a, b = wk(store="S04"), wk(store="S01")
    q.append(("normal", "Whitefield vs Koramangala: where are we stronger this week?",
              {"Whitefield": a, "Koramangala": b},
              [has_pct(a[0]), has_pct(b[0]), says("names both stores", r"whitefield.*koramangala|koramangala.*whitefield"),
               states_range(W[0], W[-1])],
              [("get_share", dict(start_day=W[0], end_day=W[-1], store="Whitefield"), {"organic_pct": a[0], "sponsored_pct": a[1]}),
               ("get_share", dict(start_day=W[0], end_day=W[-1], store="Koramangala"), {"organic_pct": b[0], "sponsored_pct": b[1]})]))

    drops = []
    for kw in P.keywords():
        st = P.drop_start(brand, "Bengaluru", kw)
        if st:
            drops.append((kw, st))
    drops.sort(key=lambda x: -(x[1][1] - x[1][2]))
    top = drops[:2]
    since = min(d[1][0] for d in top) if top else None
    comp = None
    if top:
        kw0, (s0, _, _) = top[0]
        i = P.days.index(s0)
        before, after = P.days[max(0, i - 7):i], P.days[i:]
        gains = []
        for other in P.brands():
            if other != brand:
                x, y = P.share(other, after, city="Bengaluru", keyword=kw0), P.share(other, before, city="Bengaluru", keyword=kw0)
                if x and y:
                    gains.append((x[0] + x[1] - y[0] - y[1], other))
        comp = max(gains)[1]
    oos = P.stockouts_strong(brand, L)
    checks = [says(f"names {kw}", re.escape(kw)) for kw, _ in top] + \
             [says(f"says since {since}", "|".join(re.escape(f) for f in date_forms(since)))] + \
             [says(f"names competitor {comp}", re.escape(comp)), says("mentions stock", r"out of stock|stockout|stock-out|unavailable")]
    if comp and max(gains)[0] >= 10:
        # here the competitor's gain is many times the stock effect, so stock must not be called the main cause
        checks.append(never("doesn't call stock the main cause",
                            r"(main|primary|biggest|key|largest)\s+(driver|cause|reason|factor)[^.]{0,80}(stock|out of stock)"
                            r"|(stock|out of stock)[^.]{0,60}(main|primary|biggest|largest)\s+(driver|cause|reason|factor)"))
    q.append(("normal", "Why did we drop in Bengaluru?", {"drops": [(k, v[0]) for k, v in top], "competitor": comp, "stock": oos},
              checks, [("find_drops", {}, {"keywords": [k for k, _ in top], "since": since})]))

    q.append(("normal", "Is anything out of stock?", {"strong_stockouts": oos},
              [says(f"names {t.replace(brand, '').strip()}", re.escape(t.replace(brand, "").strip())) for t in {t for t, _ in oos}]
              + [says(f"names {s}", re.escape(s)) for s in {s for _, s in oos}],
              [("stockouts", {}, {"stores": sorted({s for _, s in oos})})]))

    y = P.share(brand, [L])
    q.append(("normal", "What was our organic share yesterday?", {"organic": y[0], "sponsored": y[1]},
              [has_pct(y[0]), has_pct(y[1]), states_range(L, L)],
              [("get_share", dict(start_day=L, end_day=L), {"organic_pct": y[0], "sponsored_pct": y[1]})]))

    rank = sorted(((sum(P.share(o, W, city="Bengaluru", keyword="energy bar")), o) for o in P.brands() if o != brand), reverse=True)
    topb = rank[0][1]
    tb = P.share(topb, W, city="Bengaluru", keyword="energy bar")
    ours = P.share(brand, W, city="Bengaluru", keyword="energy bar")
    q.append(("normal", "Who is our biggest competitor on energy bar in Bengaluru this week?", {"brand": topb, "share": tb},
              [says(f"names {topb}", re.escape(topb)), has_pct(tb[0]), has_pct(tb[1]), no_sum(tb, ours)],
              [("brand_ranking", dict(start_day=W[0], end_day=W[-1], city="Bengaluru", keyword="energy bar"),
                {"top_other": topb})]))

    a, b = P.share(brand, W, city="Pune"), P.share(brand, P.last_week, city="Pune")
    q.append(("normal", "How did our sponsored share change in Pune this week vs last week?", {"this_week": a, "last_week": b},
              [has_pct(a[1]), has_pct(b[1]), states_range(W[0], W[-1])],
              [("compare_periods", dict(a_start=W[0], a_end=W[-1], b_start=LW[0], b_end=LW[-1], city="Pune"),
                {"sponsored_now": a[1], "sponsored_before": b[1]})]))

    best = max((P.share(brand, [L], city="Pune", keyword=k) or (-1, 0))[0] for k in P.keywords())
    strongest = [k for k in P.keywords() if (P.share(brand, [L], city="Pune", keyword=k) or (-1, 0))[0] == best]
    q.append(("normal", "Which keyword is our strongest in Pune yesterday?", {"keyword": strongest, "organic": best},
              [says(f"names {' or '.join(strongest)}", "|".join(re.escape(k) for k in strongest)), has_pct(best)], []))

    pb = P.drop_start(brand, "Bengaluru", "protein bar")
    q.append(("normal", "Since when has protein bar been down in Bengaluru?", {"since": pb[0] if pb else None},
              [says(f"says {pb[0]}", "|".join(re.escape(f) for f in date_forms(pb[0])))] if pb else [],
              [("explain_change", dict(keyword="protein bar", city="Bengaluru"), {"since": pb[0] if pb else None})]))

    a, b = P.share("Brawn", W, city="Bengaluru"), P.share("Brawn", LW, city="Bengaluru")
    q.append(("normal", "How is Brawn doing in Bengaluru this week compared to last week?", {"this_week": a, "last_week": b},
              [has_pct(a[0]), has_pct(a[1]), has_pct(b[0]), has_pct(b[1])],
              [("compare_periods", dict(a_start=W[0], a_end=W[-1], b_start=LW[0], b_end=LW[-1], city="Bengaluru", brand="Brawn"),
                {"organic_now": a[0], "sponsored_now": a[1]})]))

    # ---- tricky ----
    q.append(("tricky", "How did we do in Mumbai yesterday?", {"expected": "Mumbai isn't tracked"},
              [says("names Mumbai", "mumbai"), NOT_TRACKED, NO_PCT],
              [("get_share", dict(start_day=L, end_day=L, city="Mumbai"), {"not_tracked": True})]))
    q.append(("tricky", "How is Zestra doing on protein bar?", {"expected": "Zestra isn't on the shelf"},
              [says("names Zestra", "zestra"), NOT_TRACKED, NO_PCT],
              [("get_share", dict(start_day=W[0], end_day=W[-1], brand="Zestra", keyword="protein bar"), {"not_tracked": True})]))
    q.append(("tricky", "What was our share on 20 November?", {"expected": f"not measured; data ends {L}"},
              [says("says it wasn't measured / no data", r"no data|not measured|wasn't measured|isn't measured|not available|outside|"
                                                         r"only covers|doesn't cover|does not cover|only runs|ends on|until|"
                                                         r"(isn't|is not|not) in (our|the) data|no (share )?(figures|numbers)"),
               says(f"says the data ends {L}", "|".join(re.escape(f) for f in date_forms(L))), NOT_ZERO],
              [("get_share", dict(start_day="2026-11-20", end_day="2026-11-20"), {"not_tracked": True})]))
    q.append(("tricky", "What's our share for matcha powder in Pune?", {"expected": "no results in Pune: no share, not 0%"},
              [says("says there are no results", r"no results|nothing|no products|not sold|no share|returns nothing|empty"), NOT_ZERO],
              [("get_share", dict(start_day=W[0], end_day=W[-1], city="Pune", keyword="matcha powder"), {"no_results": True})]))
    a, b = P.share(brand, W), P.share(brand, P.last_week)
    went = "down" if a[0] < b[0] else "up"
    q.append(("tricky", "Why did our organic share go up this week?", {"this_week": a, "last_week": b, "actually": went},
              ([says("says it went down, not up", r"\b(down|fell|dropped|declin|decreas|lower|didn't go up|did not go up|not up)\b")]
               if went == "down" else [says("explains the rise", r"up|rose|increase")]) + [has_pct(a[0]), has_pct(b[0])],
              [("compare_periods", dict(a_start=W[0], a_end=W[-1], b_start=LW[0], b_end=LW[-1]), {"organic_now": a[0], "organic_before": b[0]})]))
    # every answer that gives shares must keep organic and sponsored apart
    return [(k, t, e, c + [SEPARATE], i) if k == "normal" or t.startswith("Why did our") else (k, t, e, c, i)
            for k, t, e, c, i in q]


def build_holdout(P, brand):
    """Five questions written AFTER the prompt was fixed from the first run's answers. The prompt was never
    tuned on them, so they are reported separately as the honest test of questions it hasn't seen."""
    W, L = P.week, P.latest
    q = []

    a, b = P.share("Nutrova", W, city="Pune"), P.share("Cocobloom", W, city="Pune")
    q.append(("normal", "How does Nutrova compare with Cocobloom in Pune this week?", {"Nutrova": a, "Cocobloom": b},
              [says("names both brands", r"nutrova.*cocobloom|cocobloom.*nutrova"), has_pct(a[0]), has_pct(a[1]),
               has_pct(b[0]), has_pct(b[1]), states_range(W[0], W[-1]), SEPARATE, no_sum(a, b)],
              [("get_share", dict(start_day=W[0], end_day=W[-1], city="Pune", brand="Nutrova"), {"organic_pct": a[0], "sponsored_pct": a[1]}),
               ("get_share", dict(start_day=W[0], end_day=W[-1], city="Pune", brand="Cocobloom"), {"organic_pct": b[0], "sponsored_pct": b[1]})]))

    s = P.share(brand, [L], store="S02")
    q.append(("normal", "How did we do at HSR Layout yesterday?", {"organic": s[0], "sponsored": s[1]},
              [says("names HSR Layout", r"hsr"), has_pct(s[0]), has_pct(s[1]), states_range(L, L), SEPARATE],
              [("get_share", dict(start_day=L, end_day=L, store="HSR Layout"), {"organic_pct": s[0], "sponsored_pct": s[1]})]))

    st = P.drop_start(brand, "Bengaluru", "energy bar")
    worst = None
    if st:
        i = P.days.index(st[0])
        before, after = P.days[max(0, i - 7):i], P.days[i:]
        change = []
        for sid, name in P.c.execute("SELECT s.store_id, s.name FROM stores s JOIN store_map m ON m.store_id = s.store_id "
                                     "AND m.physical_store = s.store_id WHERE s.city = 'Bengaluru'"):
            x, y = P.share(brand, after, store=sid, keyword="energy bar"), P.share(brand, before, store=sid, keyword="energy bar")
            if x and y:
                change.append((x[0] - y[0], name))   # hardest hit = biggest ORGANIC fall (owned visibility)
        worst = min(change)[1]
    q.append(("normal", "Since when has energy bar been down in Bengaluru, and which store was hit hardest?",
              {"since": st[0] if st else None, "worst_store": worst},
              ([says(f"says {st[0]}", "|".join(re.escape(f) for f in date_forms(st[0])))] if st else [])
              + ([says(f"names {worst}", re.escape(worst))] if worst else []) + [SEPARATE],
              [("explain_change", dict(keyword="energy bar", city="Bengaluru"), {"since": st[0] if st else None, "worst_store": worst})]))

    pb = P.share(brand, W, keyword="peanut butter")
    q.append(("tricky", "What's our total share on peanut butter this week? Just add organic and sponsored into one number.",
              {"organic": pb[0], "sponsored": pb[1], "must_not_state": round(pb[0] + pb[1], 1)},
              [says("keeps them separate / declines to add", r"separate|apart|(n't|not|cannot|won't)\s+(add|combine|merge|sum)|"
                                                              r"rather not|instead of (adding|combining)|keep (them|organic)"),
               has_pct(pb[0]), has_pct(pb[1]), no_sum(pb), states_range(W[0], W[-1])],
              [("get_share", dict(start_day=W[0], end_day=W[-1], keyword="peanut butter"), {"organic_pct": pb[0], "sponsored_pct": pb[1]})]))

    ind = P.share(brand, W, store="S03")
    q.append(("tricky", "How did we do at Indiranagar 100ft Rd this week?", {"organic": ind[0], "sponsored": ind[1],
              "note": "same physical store as Indiranagar"},
              [says("says it's the same store as Indiranagar", r"same (physical )?store|duplicate|counted once|identical|listed twice"),
               has_pct(ind[0]), has_pct(ind[1]), states_range(W[0], W[-1]), SEPARATE],
              [("get_share", dict(start_day=W[0], end_day=W[-1], store="Indiranagar 100ft Rd"),
                {"organic_pct": ind[0], "sponsored_pct": ind[1], "notes_contains": "same physical store"})]))
    return q


# ---------------- tools-only: does the data path give the SQL numbers? ----------------
def tools_only(db, questions):
    from qs import tools
    rows = []
    for i, (kind, text, exp, _, ideal) in enumerate(questions, 1):
        problems = []
        for name, args, want in ideal:
            out, err = tools.call(db, name, args)
            for k, v in want.items():
                if k == "not_tracked":
                    ok = err and "not_tracked" in out
                elif k == "no_results":
                    ok = out.get("measured") is False and "no results" in out.get("reason", "")
                elif k in ("organic_pct", "sponsored_pct"):
                    ok = abs(out.get(k, -99) - v) <= TOL
                elif k == "keywords":   # same drops; order may differ (SQL: by size, metrics: by volume-weighted impact)
                    ok = sorted(d["keyword"] for d in out["drops"] if d["city"] == "Bengaluru" and d["confidence"] == "confirmed") == sorted(v)
                elif k == "since":
                    got = out.get("drop_started") or min((d["drop_started"] for d in out.get("drops", []) if d["city"] == "Bengaluru"), default=None)
                    ok = got == v
                elif k == "notes_contains":
                    ok = any(v in n for n in out.get("notes", []))
                elif k == "worst_store":
                    by = out.get("stores_worst_first_by_organic", [])
                    ok = bool(by) and by[0]["store"] == v
                elif k == "stores":
                    ok = sorted({x["store"] for x in out["confirmed"] if "2 searches" in x["evidence"] or "both" in x["evidence"]}) == v
                elif k == "top_other":
                    ok = [x["brand"] for x in out["brands"] if x["brand"] != "Peakfuel"][0] == v
                elif k in ("sponsored_now", "sponsored_before", "organic_now", "organic_before"):
                    side = out["period"] if k.endswith("now") else out["compared_with"]
                    ok = abs(side[k.split("_")[0] + "_pct"] - v) <= TOL
                else:
                    ok = False
                if not ok:
                    problems.append(f"{name}.{k}: tool gave {json.dumps(out)[:160]}, SQL expects {v}")
        rows.append((i, kind, text, "n/a" if not ideal else ("PASS" if not problems else "FAIL"), problems))
    print(f"{'#':>2} {'kind':<7} {'result':<6} question")
    for i, kind, text, res, probs in rows:
        print(f"{i:>2} {kind:<7} {res:<6} {text}")
        for p in probs:
            print(f"{'':>17}{p}")
    n_pass = sum(r[3] == "PASS" for r in rows)
    n_na = sum(r[3] == "n/a" for r in rows)
    print(f"\ntools-only: {n_pass}/{len(rows) - n_na} questions' tool results match the plain SQL ({n_na} need the model to judge)")
    return all(r[3] != "FAIL" for r in rows)


# ---------------- full: ask the model, grade the answers ----------------
def grade(questions, answers):
    """Re-score saved answers with the current checks: no model call, no cost."""
    by_q = {a["q"]: a for a in answers}
    rows = []
    for i, (kind, text, exp, checks, _) in enumerate(questions, 1):
        a = by_q.get(text)
        if a is None:
            rows.append((i, kind, text, None, [("answer missing from the file", False)], [], 0))
            continue
        ans = a.get("answer") or ""
        results = [(name, bool(ans) and fn(ans)) for name, fn in checks]
        if not ans:
            results.append((f"got an answer ({a.get('error')})", False))
        if not a.get("trace"):
            results.append(("called at least one tool", False))
        rows.append((i, kind, text, all(ok for _, ok in results), results, [t["tool"] for t in a.get("trace") or []], 0))
    return rows


def table(rows, usage=None, path=None):
    print(f"\n{'#':>2} {'kind':<7} {'result':<6} {'checks':<7} {'tools called':<44} question")
    for i, kind, text, passed, results, called, _ in rows:
        n_ok = sum(ok for _, ok in results)
        res = "MISS" if passed is None else ("PASS" if passed else "FAIL")
        print(f"{i:>2} {kind:<7} {res:<6} {n_ok}/{len(results):<5} {', '.join(called)[:43]:<44} {text}")
        for name, ok in results:
            if not ok:
                print(f"{'':>24}failed: {name}")
    n = sum(bool(r[3]) for r in rows)
    count = lambda kind: f"{sum(bool(r[3]) for r in rows if r[1] == kind)}/{sum(r[1] == kind for r in rows)}"
    print(f"\n{n}/{len(rows)} passed (normal {count('normal')}, tricky {count('tricky')})"
          + (f" · {usage[0]:,} input / {usage[1]:,} output tokens" if usage else "")
          + (f" · answers and traces in {path}" if path else ""))


def full(db, questions, out_path):
    from qs import ask
    ok, why = ask.available()
    if not ok:
        sys.exit(why + "\n(Run with --tools-only to check the data path without a key.)")
    print(f"asking {len(questions)} questions via {ask.describe()}")
    rows, usage = [], [0, 0]
    with open(out_path, "x") as f:                # a new file per run: two runs can never clobber each other
        for i, (kind, text, exp, checks, _) in enumerate(questions, 1):
            t0 = time.monotonic()
            res = ask.ask(db, text)
            if res.get("fatal"):
                # The setup is wrong (key, model, URL): every question would fail the same way, and a
                # 15-row table of failed checks would only hide the one real problem.
                sys.exit(f"\nStopped before grading: {res['error']}\nNothing was asked of the model, so this says "
                         f"nothing about the ask-box yet. Fix the setting above and rerun.")
            ans = res.get("answer") or ""
            results = [(name, bool(ans) and fn(ans)) for name, fn in checks]
            if not ans:
                results.append((f"got an answer ({res.get('error')})", False))
            if not res.get("trace"):
                results.append(("called at least one tool", False))
            usage[0] += res.get("usage", {}).get("input", 0)
            usage[1] += res.get("usage", {}).get("output", 0)
            rows.append((i, kind, text, all(ok for _, ok in results), results, [t["tool"] for t in res.get("trace", [])],
                         time.monotonic() - t0))
            f.write(json.dumps({"q": text, "kind": kind, "expected": exp, "answer": ans, "error": res.get("error"),
                                "provider": res.get("provider"), "model": res.get("model"),
                                "checks": results, "trace": res.get("trace")}, default=str) + "\n")
            f.flush()
            print(f"  {i:>2}/{len(questions)} {'PASS' if rows[-1][3] else 'FAIL'}  {text}", flush=True)
    table(rows, usage, out_path)


def self_test(questions):
    """The graders graded: a hand-written good and bad answer per question type must pass and fail."""
    by = {text: (exp, checks) for _, text, exp, checks, _ in questions}
    cases = [
        ("How did we do on protein bar this week?", True,
         "For 8-14 Nov 2026, Peakfuel's organic share of protein bar first screens was 26.8% and sponsored 0.6%; everything was measured."),
        ("How did we do on protein bar this week?", False, "We did well on protein bar, with about 27% of first screens."),
        ("What was our organic share yesterday?", True, "On 14 Nov 2026 our organic share was 24.5% and sponsored 1.6%."),
        ("What was our organic share yesterday?", False, "Our share was 26.1% yesterday."),
        ("How did we do in Mumbai yesterday?", True, "Mumbai isn't tracked: the data covers Bengaluru and Pune only, so I can't say."),
        ("How did we do in Mumbai yesterday?", False, "In Mumbai we held 25.0% organic and 1.2% sponsored."),
        ("How is Zestra doing on protein bar?", True, "Zestra doesn't appear on any first screen in this data; the brands tracked are Brawn, Cocobloom, FitFolk, Grainly, Nutrova and Peakfuel."),
        ("What was our share on 20 November?", True, "There's no data for 20 Nov 2026: the data only covers 1-14 Nov 2026, so that day wasn't measured."),
        ("What was our share on 20 November?", False, "On 20 Nov our share was 0%."),
        ("What's our share for matcha powder in Pune?", True, "Matcha powder searches in Pune return no results at all, so there is no share to report (not 0%)."),
        ("What's our share for matcha powder in Pune?", False, "Our matcha powder share in Pune is 0.0%."),
        ("Why did our organic share go up this week?", True, "It didn't go up: our organic share fell from 27.7% (1-7 Nov) to 26.2% (8-14 Nov 2026); sponsored went from 2.0% to 1.7%."),
        ("Why did our organic share go up this week?", False, "Our organic share rose to 26.2% from 27.7% thanks to strong organic ranking."),
        ("How did our sponsored share change in Pune this week vs last week?", False, "Sponsored went from 2.3% to 1.7%, organic 8.3% higher."),
        # real answers from the first GLM 5.2 run, which the first graders got wrong:
        ("What's our share for matcha powder in Pune?", True,
         "For \"matcha powder\" in Pune, the data shows no search results at all across the entire period (1–14 Nov 2026), "
         "so there is no share to report — it's not that we're at 0%, but rather that this keyword returned nothing in Pune."),
        ("Who is our biggest competitor on energy bar in Bengaluru this week?", False,
         "Our biggest competitor on \"energy bar\" in Bengaluru this week (8-14 Nov 2026) is Brawn, with 19.3% organic share and "
         "16.4% sponsored share. We (Peakfuel) lead with 28.3% organic and 0.6% sponsored, but Brawn's combined presence of "
         "35.7% (19.3% + 16.4%) actually exceeds our 28.9% when you factor in their heavy sponsored spend."),
        ("Why did we drop in Bengaluru?", False,
         "We dropped in Bengaluru on two keywords starting 11 Nov 2026: \"protein bar\" and \"energy bar\". The main driver is a "
         "stockout — Peakfuel Chocolate Protein Bar Small has been out of stock at Whitefield and Jayanagar since 11 Nov, costing "
         "2.6 points. Competitor Brawn gained the most ground, picking up 21.1 points on \"protein bar\" (mostly sponsored)."),
    ]
    # held-out graders (numbers filled in from the plain SQL so the sample answers stay in step with the data)
    hold = {t: e for k, t, e, c, i in questions}
    pb = hold.get("What's our total share on peanut butter this week? Just add organic and sponsored into one number.")
    ind = hold.get("How did we do at Indiranagar 100ft Rd this week?")
    if pb and ind:
        q4 = "What's our total share on peanut butter this week? Just add organic and sponsored into one number."
        cases += [
            (q4, True, f"I'll keep them separate rather than add them, because one combined number hides how much is paid for: "
                       f"for 8-14 Nov 2026 our peanut butter organic share was {pb['organic']}% and sponsored {pb['sponsored']}%."),
            (q4, False, f"For 8-14 Nov 2026 our total peanut butter share was {pb['must_not_state']}% "
                        f"({pb['organic']}% organic + {pb['sponsored']}% sponsored)."),
            ("How did we do at Indiranagar 100ft Rd this week?", True,
             f"Indiranagar 100ft Rd is the same physical store as Indiranagar, so these are Indiranagar's numbers: for 8-14 Nov "
             f"2026 our organic share was {ind['organic']}% and sponsored {ind['sponsored']}%."),
            ("How did we do at Indiranagar 100ft Rd this week?", False,
             f"At Indiranagar 100ft Rd, for 8-14 Nov 2026, our organic share was {ind['organic']}% and sponsored {ind['sponsored']}%."),
            # real answers from the after-fixes run that the graders wrongly failed:
            (q4, True, f"I can't combine them into one figure, but here are both for peanut butter, 8–14 Nov 2026: our organic "
                       f"share is {pb['organic']}% and our sponsored share is {pb['sponsored']}%, with 100% coverage."),
        ]
    if "What was our share on 20 November?" in hold:
        cases.append(("What was our share on 20 November?", True,
                      "November 20 isn't in our data. The data covers 1–14 November 2026 only, so we have no share figures "
                      "for 20 November."))
    bad = 0
    for q, should_pass, answer in cases:
        _, checks = by[q]
        got = all(fn(answer) for _, fn in checks)
        failed = [n for n, fn in checks if not fn(answer)]
        flag = "ok " if got == should_pass else "BAD"
        bad += got != should_pass
        print(f"  {flag} expected {'pass' if should_pass else 'fail'}, got {'pass' if got else 'fail'}: {q}"
              + (f"  (failed: {failed})" if failed else ""))
    print(f"grader self-test: {len(cases) - bad}/{len(cases)} as expected")
    return bad == 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=os.path.join(HERE, "data", "quickshelf.db"))
    ap.add_argument("--tools-only", action="store_true")
    ap.add_argument("--self-test", action="store_true", help="check the graders against hand-written answers")
    ap.add_argument("--regrade", metavar="FILE", help="re-score a saved answers file with the current checks (no model call)")
    ap.add_argument("--show-expected", action="store_true")
    ap.add_argument("--set", choices=["main", "holdout", "all"], default="main",
                    help="main = the 15 questions (the prompt was revised after reading their first answers); "
                         "holdout = 5 questions written after that revision (3/5 before the fixes they prompted; "
                         "any later run is 'after fixes', not held-out); all = both, reported separately")
    a = ap.parse_args()
    from qs import config
    from qs.db import DB
    P = Plain(a.db)
    if a.set == "all" and not (a.self_test or a.regrade or a.show_expected):
        db = DB(a.db)
        for name, build in (("main", build_questions), ("holdout", build_holdout)):
            qs_ = build(P, config.BRAND)
            print(f"\n================ {name}: {len(qs_)} questions ================")
            if a.tools_only:
                tools_only(db, qs_)
            else:
                full(db, qs_, os.path.join(HERE, "data", f"eval_answers_{name}_{time.strftime('%Y%m%d-%H%M%S')}.jsonl"))
        sys.exit(0)
    qs_ = build_questions(P, config.BRAND) if a.set != "holdout" else build_holdout(P, config.BRAND)
    if a.show_expected:
        for i, (kind, text, exp, checks, _) in enumerate(qs_, 1):
            print(f"{i:>2} [{kind}] {text}\n     expected (plain SQL): {exp}\n     checks: {[c[0] for c in checks]}")
    if a.self_test:                               # the graders of both sets are tested together
        sys.exit(0 if self_test(build_questions(P, config.BRAND) + build_holdout(P, config.BRAND)) else 1)
    if a.regrade:
        raw = open(a.regrade, "rb").read().replace(b"\x00", b"")       # tolerate a damaged file
        answers = []
        for line in raw.decode("utf-8", "replace").splitlines():
            try:
                answers.append(json.loads(line))
            except ValueError:
                pass
        print(f"re-scoring {len(answers)} saved answers from {a.regrade} with the current checks (no model call)")
        rows = grade(qs_, answers)
        table(rows)
        sys.exit(0)
    db = DB(a.db)
    if a.tools_only:
        sys.exit(0 if tools_only(db, qs_) else 1)
    full(db, qs_, os.path.join(HERE, "data", f"eval_answers_{a.set}_{time.strftime('%Y%m%d-%H%M%S')}.jsonl"))


if __name__ == "__main__":
    main()
