#!/usr/bin/env python3
"""TEST ONLY: compare what the crawler stored with the mock's own ground truth.

    python3 tests/ground_truth.py                         # checks data/quickshelf.db
    python3 tests/ground_truth.py --db data/killtest.db --mock ../quickshelf_mock.py

The mock computes every result list with serp(store, keyword, day) before any failure is injected.
This script imports that function from the mock file and checks, for every store x keyword x day:
  - every stored row equals the true row at that position (product, title, brand, price, mrp,
    stock, sponsored);
  - a 'complete' search has exactly the true number of rows; an 'empty' one is truly empty;
  - rows are missing only where a page is marked unmeasured, never silently.
It reads the mock's code, so it works with whatever config the mock is run with.

Nothing in the pipeline (crawler, checks, page, ask-box) imports this or the mock: the pipeline
only ever sees what the API returns, the way it would with a real platform.
"""
import argparse, importlib.util, math, os, sqlite3, sys
from collections import Counter

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIELDS = ("product_id", "title", "brand", "price", "mrp", "in_stock", "sponsored")


def load_mock(path):
    spec = importlib.util.spec_from_file_location("quickshelf_mock_groundtruth", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # defines serp(); the server only starts under __main__
    return mod


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default="data/quickshelf.db")
    ap.add_argument("--mock", default=os.path.join(HERE, "..", "quickshelf_mock.py"))
    a = ap.parse_args()
    mock = load_mock(a.mock)
    page_size = mock.PAGE_SIZE
    c = sqlite3.connect(os.path.join(HERE, a.db))
    c.row_factory = sqlite3.Row

    stored = {}
    for r in c.execute("SELECT * FROM results"):
        stored.setdefault((r["store"], r["keyword"], r["day"]), {})[r["position"]] = r
    pages = {}
    for r in c.execute("SELECT store, keyword, day, page, state FROM pages"):
        pages[(r["store"], r["keyword"], r["day"], r["page"])] = r["state"]
    searches = {(r["store"], r["keyword"], r["day"]): r["state"] for r in c.execute("SELECT * FROM searches")}

    problems, tally = [], Counter()
    for (store, keyword, day), state in searches.items():
        truth = mock.serp(store, keyword, day)
        rows = stored.get((store, keyword, day), {})
        for pos, r in rows.items():
            if pos > len(truth):
                problems.append(f"{store}/{keyword}/{day} pos {pos}: stored but the true list has only {len(truth)}")
                continue
            t = truth[pos - 1]
            diff = [f for f in FIELDS if (bool(r[f]) if f in ("in_stock", "sponsored") else r[f]) != t[f]]
            if diff:
                problems.append(f"{store}/{keyword}/{day} pos {pos}: {diff} differ from the truth")
            tally["rows checked"] += 1
        n_pages = max(1, math.ceil(len(truth) / page_size))
        for page in range(1, min(n_pages, mock.PAGES) + 1):
            want = set(range((page - 1) * page_size + 1, min(page * page_size, len(truth)) + 1))
            have = {p for p in rows if p in want}
            pstate = pages.get((store, keyword, day, page))
            if pstate == "accepted" and have != want:
                problems.append(f"{store}/{keyword}/{day} page {page}: accepted but rows {sorted(want - have)} missing")
            if pstate != "accepted" and have:
                problems.append(f"{store}/{keyword}/{day} page {page}: rows stored from a page not accepted")
            # If page 1 is unmeasured the crawler can't know later pages exist, so the whole search
            # being 'unmeasured' covers them; otherwise every missing page must be marked.
            if pstate is None and len(truth) > (page - 1) * page_size and not (page > 1 and state == "unmeasured"):
                problems.append(f"{store}/{keyword}/{day} page {page}: missing and not marked unmeasured")
            tally[f"pages {pstate or 'missing'}"] += 1
        if state == "empty" and truth:
            problems.append(f"{store}/{keyword}/{day}: marked empty, truly has {len(truth)} results")
        if state == "complete" and len(rows) != len(truth):
            problems.append(f"{store}/{keyword}/{day}: complete with {len(rows)} rows, truth has {len(truth)}")
        tally[f"searches {state}"] += 1
    expected = len(mock.STORES) * len(mock.KEYWORDS) * len(mock.DAYS)
    if len(searches) != expected:
        problems.append(f"{len(searches)} searches stored, the mock serves {expected}")

    print(f"ground truth from {os.path.basename(a.mock)} vs {a.db}")
    for k, v in sorted(tally.items()):
        print(f"  {k}: {v}")
    if problems:
        print(f"\nFAILED: {len(problems)} problem(s)")
        for p in problems[:20]:
            print("  " + p)
        sys.exit(1)
    print("\nPASS: every stored row matches the mock's ground truth; every missing row is marked unmeasured.")


if __name__ == "__main__":
    main()
