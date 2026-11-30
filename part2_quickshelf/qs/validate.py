"""Checks every response must pass before it is trusted. Built from the API contract in
QUICKSHELF_API.md, not from known failures, so failures nobody anticipated are caught too.

Each check returns (problems, warnings):
  problems  the response can't be trusted -> rejected, fetched again
  warnings  the response is structurally sound but a row looks odd -> accepted, kept for the
            data checks (dropping a whole page for one odd price would lose more than it saves)
"""
import math

ROW_FIELDS = {"position": int, "product_id": str, "title": str, "brand": str,
              "price": (int, float), "mrp": (int, float), "in_stock": bool, "sponsored": bool}


def _is(v, t):
    return isinstance(v, t) and not (t is int and isinstance(v, bool))


def check_search(body, store, keyword, day, page, page_size, expected_total=None):
    if not isinstance(body, dict):
        return ["response is not a JSON object"], []
    missing = [k for k in ("store_id", "keyword", "day", "page", "total", "has_next", "results") if k not in body]
    if missing:
        # e.g. a 200 with results: [] and no total: looks like "no results", isn't one
        return [f"missing field(s) {missing}"], []
    p, w = [], []
    for name, want in (("store_id", store), ("keyword", keyword), ("day", day), ("page", page)):
        if body[name] != want:
            p.append(f"asked {name}={want!r}, response says {body[name]!r}")
    total, results = body["total"], body["results"]
    if not _is(total, int) or total < 0:
        return p + [f"total is {total!r}"], w
    if not isinstance(results, list):
        return p + ["results is not a list"], w
    if expected_total is not None and total != expected_total:
        p.append(f"total={total} but page 1 said {expected_total}")
    last_page = max(1, math.ceil(total / page_size))
    if page > last_page:
        p.append(f"page {page} is past the last page ({last_page}) for total={total}")
    expected_n = max(0, min(page_size, total - (page - 1) * page_size))
    if len(results) != expected_n:
        p.append(f"{len(results)} results, expected {expected_n} for page {page} of total={total}")
    if bool(body["has_next"]) != (page * page_size < total):
        p.append(f"has_next={body['has_next']} contradicts total={total}")

    start = (page - 1) * page_size + 1
    seen = set()
    for i, row in enumerate(results):
        if not isinstance(row, dict):
            p.append(f"row {i} is not an object")
            continue
        bad = [f for f, t in ROW_FIELDS.items() if not _is(row.get(f), t)]
        if bad:
            p.append(f"row {i}: missing or wrong type {bad}")
            continue
        if row["position"] != start + i:
            p.append(f"row {i}: position {row['position']}, expected {start + i}")
        if row["product_id"] in seen:
            p.append(f"product {row['product_id']} appears twice on the page")
        seen.add(row["product_id"])
        if row["price"] <= 0:
            w.append(f"{row['product_id']}: price {row['price']}")
        elif row["mrp"] < row["price"]:
            w.append(f"{row['product_id']}: price {row['price']} above mrp {row['mrp']}")
    return p, w


def check_stores(body):
    if not isinstance(body, dict) or not isinstance(body.get("stores"), list) or not body["stores"]:
        return ["no stores list"], []
    p, ids = [], set()
    for s in body["stores"]:
        if not (isinstance(s, dict) and isinstance(s.get("store_id"), str) and isinstance(s.get("city"), str)):
            p.append(f"bad store entry {s!r}")
        elif s["store_id"] in ids:
            p.append(f"store {s['store_id']} listed twice")
        else:
            ids.add(s["store_id"])
    return p, []


def check_keywords(body):
    if not isinstance(body, dict) or not isinstance(body.get("keywords"), list) or not body["keywords"]:
        return ["no keywords list"], []
    p = [f"bad keyword entry {k!r}" for k in body["keywords"]
         if not (isinstance(k, dict) and isinstance(k.get("keyword"), str) and _is(k.get("monthly_searches"), int))]
    return p, []
