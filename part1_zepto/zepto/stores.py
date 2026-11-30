"""Address -> store headers, from one get_page response."""
import json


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


def store_headers_from_get_page(j):
    """The five store headers the browser sends after a location is set.

    store_serviceability lists every store that can deliver here (primary, secondary and
    'tertiary', with cost and ETA). Search mixes in products from all of them; recon showed that
    leaving it out silently drops the tertiary stores' products (2-3 of 30 grid items).
    Returns (headers, summary) or (None, reason) when the address isn't serviceable.
    """
    ssr = find_key(j, "storeServiceableResponse") or {}
    if not ssr.get("serviceable") or not ssr.get("storeId"):
        return None, "not serviceable"
    roles = {x["storeId"]: x.get("storeConstruct") for x in (find_key(j, "storeServiceableResponseV2") or [])}
    primary = ssr["storeId"]
    roles.setdefault(primary, "PRIMARY_STORE")
    for s in ssr.get("secondaryStoreIds") or []:
        roles.setdefault(s, "SECONDARY_STORE")
    eta = find_key(j, "etaServiceableInfo") or []
    data = {e["storeId"]: {"cost": e.get("cost"), "eta": e.get("etaInMinutes"), "type": roles.get(e["storeId"], "TERTIARY_STORE")}
            for e in eta if e.get("isDeliverable") and e.get("storeId")}
    secondary = [s for s, r in roles.items() if r == "SECONDARY_STORE"]
    headers = {"storeid": primary, "store_id": primary, "store_ids": ",".join([primary] + secondary),
               "store_serviceability": json.dumps({"version": "v1", "data": data}, separators=(",", ":")),
               "store_etas": json.dumps({e["storeId"]: e.get("etaInMinutes") for e in eta if e.get("storeId") in roles},
                                        separators=(",", ":"))}
    summary = {"primary": primary, "secondary": secondary,
               "tertiary": [s for s, v in data.items() if v["type"] == "TERTIARY_STORE"],
               "eta_minutes": {s: v["eta"] for s, v in data.items()}}
    return headers, summary
