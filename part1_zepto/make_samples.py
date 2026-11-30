#!/usr/bin/env python3
"""Copy a few raw responses into samples/ for the submission, with account-specific fields removed.

    python3 make_samples.py --run-id run1

The crawler already drops userSessionId. This also drops what describes the logged-in account:
its Zepto Pass block (cohort, order counts, membership) and the A/B experiment buckets it is in.
Every removed key is listed in the sample's meta.removed_keys so a reader can see what's missing.
"""
import argparse, json, os, re

SAMPLES = [  # (file under raw/<run>/, why it's a useful sample)
    ("koramangala/get_page.json", "location -> stores: storeServiceableResponse and etaServiceableInfo"),
    ("koramangala/protein_bar/p1.json", "page 1: grid with CPC ads, two sponsored brand carousels (CPM), cross-sell"),
    ("koramangala/paneer/p1.json", "page 1 with a Select picks carousel"),
    ("koramangala/paneer/p2.json", "out-of-stock block, then a 'More to Explore' header; later grid slots are not matches"),
]
DROP_KEYS = re.compile(r"^(passDetails|homePageExperiment|experiments|userCohort|user_?id|customer\w*|phone\w*|email\w*|userSessionId)$", re.I)


def strip(x, removed, path=""):
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            if DROP_KEYS.match(k):
                removed.add(f"{path}/{k}")
            else:
                out[k] = strip(v, removed, f"{path}/{k}")
        return out
    if isinstance(x, list):
        return [strip(v, removed, f"{path}[]") for v in x]
    return x


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-id", default="run1")
    ap.add_argument("--raw", default="raw")
    ap.add_argument("--out", default="samples")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    for rel, why in SAMPLES:
        doc = json.load(open(os.path.join(a.raw, a.run_id, rel), encoding="utf-8"))
        removed = set()
        resp = strip(doc["response"], removed)
        meta = {**doc["meta"], "sample_note": why, "removed_keys": sorted(removed) + ["userSessionId (removed at crawl time)"]}
        name = f"{a.run_id}__{rel.replace('/', '__')}"
        with open(os.path.join(a.out, name), "w", encoding="utf-8") as f:
            json.dump({"meta": meta, "response": resp}, f, ensure_ascii=False, indent=1)
        print(f"{name}: removed {sorted(removed) or 'nothing'}")


if __name__ == "__main__":
    main()
