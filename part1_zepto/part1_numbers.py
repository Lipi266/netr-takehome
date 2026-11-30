#!/usr/bin/env python3
"""Step 4: the numbers for the Part 1 write-up, from the two runs' CSVs and raw files.

    python3 part1_numbers.py --runs run1 run2 --brand Amul      # prints and writes out/part1_numbers.txt

Run-to-run stability compares the first 8 grid slots of each (address, keyword), with organic and
sponsored slots kept apart, because ads rotate between identical requests.
"""
import argparse, csv, glob, json, os, statistics, sys
from collections import Counter, defaultdict
from datetime import datetime

OUT = []


def say(s=""):
    print(s)
    OUT.append(s)


def load(run):
    return list(csv.DictReader(open(f"out/zepto_search_{run}.csv", encoding="utf-8")))


def crawl_stats(run):
    metas = [json.load(open(f))["meta"] for f in glob.glob(f"raw/{run}/**/*.json", recursive=True)]
    search = [m for m in metas if m.get("kind") == "search"]
    times = sorted(datetime.fromisoformat(m["requested_at"]) for m in metas)
    return {"get_page": sum(1 for m in metas if m.get("kind") == "get_page"),
            "pages": len(search), "accepted": sum(1 for m in search if m.get("accepted")),
            "attempts": sum(m.get("attempts", 1) for m in metas),
            "retried": sum(1 for m in metas if m.get("attempts", 1) > 1),
            "start": times[0].strftime("%H:%M"), "end": times[-1].strftime("%H:%M"),
            "minutes": (times[-1] - times[0]).total_seconds() / 60,
            "full_3_pages": sum(1 for m in search if m["page"] == 3 and m.get("accepted"))}


def first8(rows):
    by = defaultdict(list)
    for r in rows:
        if r["placement"] == "grid" and r["position"] and int(r["position"]) <= 8:
            by[(r["locality"], r["keyword"])].append(r)
    return {k: sorted(v, key=lambda r: int(r["position"])) for k, v in by.items()}


def jacc(a, b):
    a, b = set(a), set(b)
    return len(a & b) / len(a | b) if a | b else 1.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs=2, default=["run1", "run2"])
    ap.add_argument("--brand", default="Amul")
    a = ap.parse_args()
    r1, r2 = a.runs
    R = {r: load(r) for r in a.runs}

    say("== Crawl")
    for r in a.runs:
        s = crawl_stats(r)
        say(f"{r}: {s['start']}-{s['end']} IST ({s['minutes']:.0f} min), {s['get_page']} get_page + {s['pages']} search pages, "
            f"{s['accepted']}/{s['pages']} accepted, {s['attempts']} HTTP requests incl. retries, {s['retried']} requests needed a retry, "
            f"{s['full_3_pages']}/30 searches filled all 3 pages, {len(R[r])} CSV rows")

    say("\n== Run-to-run stability, first 8 grid slots (30 address x keyword pairs)")
    f1, f2 = first8(R[r1]), first8(R[r2])
    same_slot, same_kind, org_j, ad_j, org_order = [], [], [], [], []
    for k in f1:
        x, y = f1[k], f2.get(k, [])
        if len(x) < 8 or len(y) < 8:
            continue
        same_slot.append(sum(p["variant_id"] == q["variant_id"] for p, q in zip(x, y)) / 8)
        same_kind.append(sum(p["sponsored"] == q["sponsored"] for p, q in zip(x, y)) / 8)
        ox, oy = [p["variant_id"] for p in x if p["sponsored"] == "no"], [p["variant_id"] for p in y if p["sponsored"] == "no"]
        ax, ay = [p["variant_id"] for p in x if p["sponsored"] == "yes"], [p["variant_id"] for p in y if p["sponsored"] == "yes"]
        org_j.append(jacc(ox, oy)); ad_j.append(jacc(ax, ay)); org_order.append(ox == oy)
    n = len(same_slot)
    say(f"pairs compared: {n}")
    say(f"same product in the same slot: mean {statistics.mean(same_slot):.0%} (min {min(same_slot):.0%})")
    say(f"same ad/organic pattern of the 8 slots: mean {statistics.mean(same_kind):.0%}")
    say(f"organic products in first 8, set overlap: mean {statistics.mean(org_j):.0%} (min {min(org_j):.0%}); "
        f"identical organic order in {sum(org_order)}/{n} pairs")
    say(f"sponsored products in first 8, set overlap: mean {statistics.mean(ad_j):.0%} (min {min(ad_j):.0%})")

    for r in a.runs:
        rows = R[r]
        g = [x for x in rows if x["placement"] == "grid"]
        res = [x for x in g if x["result_section"] == "results"]
        say(f"\n== {r}: shelf")
        say(f"grid slots {len(g)}: real matches {len(res)}, 'similar products'/'more to explore' {len(g) - len(res)}")
        f8 = [x for x in g if int(x["position"]) <= 8]
        say(f"sponsored share: all grid matches {sum(x['sponsored'] == 'yes' for x in res) / len(res):.0%}, "
            f"first 8 slots {sum(x['sponsored'] == 'yes' for x in f8) / len(f8):.0%}")
        kw_share = defaultdict(list)
        for x in f8:
            kw_share[x["keyword"]].append(x["sponsored"] == "yes")
        say("sponsored share of first 8 by keyword: " + ", ".join(f"{k} {sum(v) / len(v):.0%}" for k, v in sorted(kw_share.items(), key=lambda kv: -sum(kv[1]) / len(kv[1]))))
        say(f"rows by placement: {dict(Counter(x['placement'] for x in rows))}")
        say(f"rows by source store: {dict(Counter(x['store_role'] for x in rows))}")
        cpc = [x for x in rows if x["ad_type"] == "CPC"]
        mm = [x for x in cpc if x["advertiser_is_product_brand"] == "no"]
        say(f"CPC ads whose advertiser_id is not the product's brand: {len(mm)}/{len(cpc)} ({len(mm) / len(cpc):.0%}); "
            f"top advertiser ids: {dict(Counter(x['advertiser_id'][:8] for x in mm).most_common(2))}")
        boost = [x for x in g if x["rank_before_boost"]]
        say(f"previously-bought boost: fields present on {len(boost)} organic grid items (page 1 only); "
            f"moved {sum(x['rank_before_boost'] != x['rank_after_boost'] for x in boost)}")
        flags = Counter()
        for f in glob.glob(f"raw/{r}/*/*/p*.json"):
            m = ((json.load(open(f))["response"].get("meta") or {}).get("qrl_rerank_info_v2") or {}).get("user_personalization_meta") or {}
            flags[m.get("is_user_personalized_ranking_done")] += 1
        say(f"Zepto's own flag is_user_personalized_ranking_done, per search page: {dict(flags)}")
        oos = [x for x in rows if x["placement"] == "out_of_stock_block"]
        say(f"out-of-stock block: {len(oos)} products in {len({(x['locality'], x['keyword']) for x in oos})} searches "
            f"({', '.join(sorted({x['keyword'] for x in oos}))}); grid rows out of stock: {sum(x['in_stock'] == 'no' for x in g)}")

        # ad + organic double slots (the Phab / Yoga Bar observation), all 30 pairs
        both = defaultdict(lambda: defaultdict(list))
        for x in res:
            both[(x["locality"], x["keyword"], x["variant_id"])][x["sponsored"]].append(int(x["position"]))
        doubles = [(k, v) for k, v in both.items() if v["yes"] and v["no"]]
        above = sum(1 for _, v in doubles if min(v["yes"]) < min(v["no"]))
        pairs_with = len({(k[0], k[1]) for k, _ in doubles})
        by_brand = Counter()
        brand_of = {(x["locality"], x["keyword"], x["variant_id"]): x["brand"] for x in res}
        for k, v in doubles:
            by_brand[(brand_of[k], "ad above organic" if min(v["yes"]) < min(v["no"]) else "ad below organic")] += 1
        say(f"products holding both an ad and an organic slot in the same search: {len(doubles)} in {pairs_with}/30 searches; "
            f"ad slot above its organic slot in {above}, below in {len(doubles) - above}")
        say("  by brand: " + ", ".join(f"{b} {kind} x{c}" for (b, kind), c in by_brand.most_common(8)))

    say(f"\n== {a.brand} ({r1}; {r2} in brackets)")
    def brand_view(rows):
        out = {}
        for x in rows:
            if (x["brand"] or "").lower().startswith(a.brand.lower()):
                k = (x["locality"].split(",")[0], x["keyword"])
                o = out.setdefault(k, {"best_org": None, "first8": 0, "ads": 0, "oos": 0, "slots": 0})
                if x["placement"] == "grid" and x["result_section"] == "results":
                    o["slots"] += 1
                    if x["organic_rank"] and (o["best_org"] is None or int(x["organic_rank"]) < o["best_org"]):
                        o["best_org"] = int(x["organic_rank"])
                    o["first8"] += int(x["position"]) <= 8
                    o["ads"] += x["sponsored"] == "yes"
                o["oos"] += x["placement"] == "out_of_stock_block"
        return out
    b1, b2 = brand_view(R[r1]), brand_view(R[r2])
    kws = sorted({k[1] for k in b1} | {k[1] for k in b2})
    absent = sorted({x["keyword"] for x in R[r1]} - set(kws))
    say(f"keywords with any {a.brand} row: {len(kws)}/10; never seen: {', '.join(absent) or 'none'}")
    for k in sorted(set(b1) | set(b2), key=lambda k: (k[1], k[0])):
        p, q = b1.get(k, {}), b2.get(k, {})
        say(f"  {k[1]:<15} {k[0]:<22} best organic rank {p.get('best_org')} ({q.get('best_org')}), "
            f"slots in first 8: {p.get('first8', 0)} ({q.get('first8', 0)}), match slots {p.get('slots', 0)} ({q.get('slots', 0)}), "
            f"own ads {p.get('ads', 0)} ({q.get('ads', 0)}), out-of-stock block {p.get('oos', 0)} ({q.get('oos', 0)})")

    os.makedirs("out", exist_ok=True)
    open("out/part1_numbers.txt", "w", encoding="utf-8").write("\n".join(OUT) + "\n")
    print("\nwritten to out/part1_numbers.txt")


if __name__ == "__main__":
    main()
