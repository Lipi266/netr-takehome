#!/usr/bin/env python3
"""Does the crawler really set the delivery location through the API?

1. For each address, call get_page with that address's latitude/longitude and read back
   storeServiceableResponse (primary store, secondary stores, serviceable). Done twice:
   with the captured store headers, and without them, to check the answer comes from the
   coordinates and not from the store the browser was last on.
2. Replay the search with each address's store ID in the store headers and compare:
   - do the products' own storeId fields match the store we asked for?
   - do different addresses get different results?

Store IDs are not secrets and are printed shortened. Tokens and cookies are never printed.

Usage: python3 -I recon/location_test.py recon/location.curl recon/search.curl
"""
import json, re, sys, time, random
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import replay_test as rt

ADDRESSES = [  # (locality as in the brief, lat, lng, where the coordinates came from)
    ("Koramangala 5th Block, 560095", 12.93484, 77.61898, "OSM neighbourhood centroid"),
    ("Whitefield (ITPL Main Road), 560066", 12.98748, 77.73607, "OSM: ITPL bus stop on ITPL Main Road"),
    ("Yelahanka New Town, 560064", 13.09780, 77.58119, "OSM neighbourhood centroid"),
]
STORE_HEADERS = ("storeid", "store_id", "store_ids", "store_serviceability", "store_etas")
UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
short = lambda s: (s or "-")[:8]


def pause():
    time.sleep(4 + random.random())


def send(req):
    status, raw = rt.send_python(req)
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, None


def find_key(x, key):
    stack = [x]
    while stack:
        y = stack.pop()
        if isinstance(y, dict):
            if key in y:
                return y[key]
            stack += list(y.values())
        elif isinstance(y, list):
            stack += y
    return None


def with_latlng(req, lat, lng):
    u = urlsplit(req["url"])
    q = [(k, str(lat) if k == "latitude" else str(lng) if k == "longitude" else v)
         for k, v in parse_qsl(u.query, keep_blank_values=True)]
    return {**req, "url": urlunsplit(u._replace(query=urlencode(q)))}


def drop_store_headers(req):
    return {**req, "headers": [(k, v) for k, v in req["headers"] if k.lower() not in STORE_HEADERS]}


def store_headers_from_get_page(j):
    """The five store headers the browser sends, rebuilt from one get_page response.

    store_serviceability lists every store that can deliver (primary, secondary and 'tertiary'
    stores, with cost and ETA). Search mixes in products from all of them, so leaving it out
    silently drops the tertiary stores' products (seen: 2-3 of 30 grid items)."""
    roles = {x["storeId"]: x["storeConstruct"] for x in j["storeServiceableResponseV2"]}
    eta = find_key(j, "etaServiceableInfo") or []
    data = {e["storeId"]: {"cost": e["cost"], "eta": e["etaInMinutes"], "type": roles.get(e["storeId"], "TERTIARY_STORE")}
            for e in eta if e.get("isDeliverable")}
    primary = next(s for s, r in roles.items() if r == "PRIMARY_STORE")
    secondary = [s for s, r in roles.items() if r == "SECONDARY_STORE"]
    return {"storeid": primary, "store_id": primary, "store_ids": ",".join([primary] + secondary),
            "store_serviceability": json.dumps({"version": "v1", "data": data}, separators=(",", ":")),
            "store_etas": json.dumps({e["storeId"]: e["etaInMinutes"] for e in eta if e["storeId"] in roles},
                                     separators=(",", ":"))}


def with_store(req, primary, secondaries):
    """Point the search at another store by rewriting only the ID headers and dropping the
    ETA/serviceability ones. Works, but loses tertiary-store products: use
    store_headers_from_get_page() to match what a shopper sees."""
    old_ids = []
    for k, v in req["headers"]:
        if k.lower() == "store_ids":
            old_ids = re.findall(UUID, v)
    new_ids = [primary] + list(secondaries)
    hs = []
    for k, v in req["headers"]:
        lk = k.lower()
        if lk in ("store_serviceability", "store_etas"):
            continue
        if lk in ("storeid", "store_id"):
            v = primary
        elif lk == "store_ids":
            sep = re.sub(UUID, "", v)[:1] or ","
            v = sep.join(new_ids)
        hs.append((k, v))
    return {**req, "headers": hs}


def grid(j):
    """Grid products in order: (product id, brand, product's own storeId, sponsored)."""
    out = []
    for w in (find_key(j, "layout") or []):
        if not (isinstance(w, dict) and w.get("widgetId") == "PRODUCT_GRID"):
            continue
        for it in (find_key(w, "items") or []):
            pr = it.get("productResponse") or {}
            var, p = pr.get("productVariant") or {}, pr.get("product") or {}
            out.append((var.get("id") or p.get("id"), p.get("brand"), pr.get("storeId"), bool(it.get("uclId"))))
    return out


def main():
    loc, srch = rt.parse_curl(sys.argv[1]), rt.parse_curl(sys.argv[2])
    for line in rt.jwt_lifetimes(srch):
        print(line)

    print("\n1) get_page: address -> store")
    stores = {}
    for name, lat, lng, src in ADDRESSES:
        res = {}
        for label, r in (("with captured store headers", with_latlng(loc, lat, lng)),
                         ("without store headers", drop_store_headers(with_latlng(loc, lat, lng)))):
            status, j = send(r)
            ssr = find_key(j, "storeServiceableResponse") or {}
            res[label] = (status, ssr.get("storeId"), ssr.get("secondaryStoreIds") or [], ssr.get("serviceable"))
            pause()
        a, b = res["with captured store headers"], res["without store headers"]
        print(f"  {name:<38} ({lat}, {lng})")
        for label, (status, sid, sec, ok) in res.items():
            print(f"      {label:<30} HTTP {status}  store {short(sid)}  secondary {[short(s) for s in sec]}  serviceable={ok}")
        print(f"      same answer both ways: {a[1:] == b[1:]}")
        if b[1] or a[1]:
            stores[name] = (b[1] or a[1], b[2] if b[1] else a[2])

    print("\n2) search 'protein bar' pointed at each store")
    base_status, base_j = send(srch)
    base = grid(base_j)
    cap_store = next((v for k, v in srch["headers"] if k.lower() == "storeid"), "")
    print(f"  {'as captured (storeid ' + short(cap_store) + ')':<38} HTTP {base_status}  {len(base)} products, "
          f"product storeIds {sorted({short(s) for _, _, s, _ in base})}")
    pause()
    s2, j2 = send(with_store(srch, cap_store, [x for x in re.findall(UUID, dict(srch['headers']).get('store_ids', '')) if x != cap_store]))
    g2 = grid(j2)
    print(f"  {'captured store, rewritten headers':<38} HTTP {s2}  {len(g2)} products, overlap with captured "
          f"{rt.overlap([p for p, *_ in base], [p for p, *_ in g2]):.0%}  (checks the rewrite itself changes nothing)")
    results = {}
    for name, (primary, sec) in stores.items():
        pause()
        status, j = send(with_store(srch, primary, sec))
        g = grid(j)
        results[name] = g
        own = {s for _, _, s, _ in g}
        asked = {primary, *sec}
        print(f"  {name:<38} HTTP {status}  {len(g)} products | asked store {short(primary)} | "
              f"product storeIds {sorted(short(s) for s in own)} | all from asked stores: {own <= asked}")
    names = list(results)
    print("\n  overlap of product lists between addresses (1.00 = identical):")
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            ov = rt.overlap([p for p, *_ in results[a]], [p for p, *_ in results[b]])
            print(f"    {a.split(',')[0]:<28} vs {b.split(',')[0]:<28} {ov:.2f}")
    for name, g in results.items():
        org = [brand for _, brand, _, sponsored in g if not sponsored][:6]
        print(f"  first organic brands, {name.split(',')[0]:<26} {org}")


if __name__ == "__main__":
    main()
