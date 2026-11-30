"""Raw search responses -> one row per product slot, plus a report of everything that looked off.

Rows come only from pages the crawler accepted. Placements kept:
  grid                      PRODUCT_GRID widgets (SEARCHED_PRODUCTS_n). `position` counts these only,
                            1-based, continuing across pages, ads included. `result_section` says
                            whether a slot is a real match or "similar products"/"more to explore".
  sponsored_brand_carousel  PREMIUM_CONTEXTUAL_ADS_* widgets (paid, CPM).
  out_of_stock_block        OOS_SEARCH_WIDGET: matches Zepto pulled out of the ranked grid because
                            they are out of stock. The grid itself never holds out-of-stock items,
                            so this block is the only place `in_stock` = no can appear.
  select_picks_carousel     SELECT_PICKS_CAROUSEL: a curated, unpaid row of products on page 1.
Only grid rows get `position`; the others use `placement_rank` (place inside their widget).
Everything else (title, filters, cross-sell) is counted in the report, not turned into rows.

`advertiser_id` is the field after CPC/CPM in the ad tag. It usually equals the product's own
brandId, but in run 1 one id was the advertiser on ads for 7 unrelated brands, so it identifies
an ad account, not necessarily the brand; `advertiser_is_product_brand` says which case a row is.

A product can fill two grid slots (once as an ad, once organically); both rows are kept and
`other_positions` points from each to the other.
"""
import glob, json, os, re
from collections import Counter, defaultdict

AD_TYPES = ("CPC", "CPM")


def parse_ucl(ucl):
    """uclId is a '|'-separated ad tag. Find the ad type by value, not by index, so a field added
    or moved by Zepto shows up as 'unknown' instead of a wrong value. The advertiser's brand id is
    the field right after it (in recon it matched the product's own brandId)."""
    if not ucl:
        return None, None
    parts = ucl.split("|")
    for i, p in enumerate(parts):
        if p in AD_TYPES:
            return p, (parts[i + 1] if i + 1 < len(parts) and parts[i + 1] else None)
    return "unknown", None


def rupees(paise):
    return round(paise / 100, 2) if isinstance(paise, (int, float)) else None


def product_fields(pr):
    p, v = pr.get("product") or {}, pr.get("productVariant") or {}
    oos = pr.get("outOfStock")
    return {
        "product": p.get("name"), "brand": p.get("brand"), "brand_id": p.get("brandId"),
        "price": rupees(pr.get("discountedSellingPrice")), "mrp": rupees(pr.get("mrp")),
        "in_stock": None if oos is None else not oos, "units_available": pr.get("availableQuantity"),
        "store_id": pr.get("storeId"), "pack_size": v.get("formattedPacksize"),
        "product_id": p.get("id"), "variant_id": v.get("id"),
        "_selling_price": rupees(pr.get("sellingPrice")),
        "_organic_bucket": (pr.get("cachedReRankingParams") or {}).get("IsOrganicBucket"),
        "_meta": pr.get("meta") or {},
    }


def _sponsor(outer):
    text = "".join(t.get("text", "") for t in (outer.get("subtitle") or []) if isinstance(t, dict))
    m = re.search(r"sponsored by\s*(.+)", text, re.I)
    return m.group(1).strip() if m else (text.strip() or None)


def _items(w):
    return (((w.get("data") or {}).get("resolver") or {}).get("data") or {}).get("items") or []


class Report:
    def __init__(self):
        self.issues = defaultdict(list)       # name -> examples
        self.info = Counter()

    def flag(self, name, example):
        self.issues[name].append(example)


def _section_name(w):
    """A HEADER_WIDGET starts a new section of the page ("Similar Products", "More to Explore").
    Grid widgets after it keep the SEARCHED_PRODUCTS_n name but are no longer matches."""
    t = (((w.get("data") or {}).get("resolver") or {}).get("data") or {}).get("title")
    if isinstance(t, list):
        t = "".join(x.get("text", "") for x in t if isinstance(x, dict))
    return re.sub(r"[^a-z0-9]+", "_", (t or w.get("widgetName") or "section").lower()).strip("_")


def parse_page(doc, report, section="results"):
    """Returns (rows, section at the end of the page); the section carries over to the next page."""
    meta, j = doc["meta"], doc["response"]
    stores = meta.get("stores") or {}
    role = {stores.get("primary"): "primary", **{s: "secondary" for s in stores.get("secondary", [])},
            **{s: "tertiary" for s in stores.get("tertiary", [])}}
    base = {"run_id": meta["run_id"], "locality": meta["locality"], "keyword": meta["keyword"], "page": meta["page"],
            "crawled_at": meta["requested_at"], "primary_store_id": stores.get("primary"),
            "lat": meta["lat"], "lng": meta["lng"], "_known_stores": {s for s in role if s}}
    where = f"{meta['address_slug']}/{meta['keyword']}/p{meta['page']}"
    rows = []
    with_role = lambda f: {**f, "store_role": role.get(f["store_id"], "unexpected")}
    for w in j.get("layout") or []:
        wid, wname = w.get("widgetId"), w.get("widgetName") or ""
        if wid == "HEADER_WIDGET":
            section = _section_name(w)
            report.info[f"section header seen: {section}"] += 1
            continue
        if wid == "PRODUCT_GRID":
            items = _items(w)
            m = re.search(r"_(\d+)$", wname)
            if m and items and items[0].get("position") != int(m.group(1)):
                report.flag("widget_offset_mismatch", f"{where} {wname} starts at item.position {items[0].get('position')}")
            for it in items:
                pr = it.get("productResponse") or {}
                f = with_role(product_fields(pr))
                ad_type, advertiser = parse_ucl(it.get("uclId"))
                sponsored = bool(it.get("uclId"))
                bm = f["_meta"]
                rows.append({**base, **f, "placement": "grid", "result_section": section,
                             "widget_name": wname, "placement_rank": None,
                             "sponsored": sponsored, "ad_type": ad_type, "advertiser_id": advertiser,
                             "carousel_sponsor": None,
                             "zepto_position": it["position"] + 1 if isinstance(it.get("position"), int) else None,
                             "zepto_organic_rank": it["index"] + 1 if isinstance(it.get("index"), int) else None,
                             "rank_before_boost": _plus1(bm.get("position_before_previously_bought_boost")),
                             "rank_after_boost": _plus1(bm.get("position_after_previously_bought_boost")),
                             # sponsored = uclId present; cross-check: ads carry no organic `index`.
                             # (IsOrganicBucket was a third signal on page 1, but it is False for every
                             # item on pages 2+, so it is only counted for information.)
                             "_signals": (sponsored, it.get("index") is None),
                             "_where": where})
        elif wid and wid.startswith("PREMIUM_CONTEXTUAL_ADS"):
            for outer in _items(w):
                sponsor, rank = _sponsor(outer), 0
                for card in outer.get("items") or []:
                    if card.get("type") != "PRODUCT_ITEM":
                        report.info[f"carousel non-product card: {card.get('type')}"] += 1
                        continue
                    rank += 1
                    d = card.get("data") or {}
                    f = with_role(product_fields(d))
                    ad_type, advertiser = parse_ucl(d.get("uclId"))
                    rows.append({**base, **f, "placement": "sponsored_brand_carousel", "result_section": None,
                                 "widget_name": wname,
                                 "placement_rank": rank, "sponsored": True, "ad_type": ad_type,
                                 "advertiser_id": advertiser, "carousel_sponsor": sponsor,
                                 "zepto_position": None, "zepto_organic_rank": None,
                                 "rank_before_boost": None, "rank_after_boost": None,
                                 "_signals": None, "_where": where})
        elif wid == "OOS_SEARCH_WIDGET" or wname.startswith("SELECT_PICKS"):
            placement = "out_of_stock_block" if wid == "OOS_SEARCH_WIDGET" else "select_picks_carousel"
            for rank, it in enumerate(_items(w), 1):
                # OOS items wrap a productResponse; Select-picks items are the productResponse itself
                pr = it.get("productResponse") if isinstance(it.get("productResponse"), dict) else it
                f = with_role(product_fields(pr))
                ucl = it.get("uclId") or pr.get("uclId")
                ad_type, advertiser = parse_ucl(ucl)
                rows.append({**base, **f, "placement": placement,
                             "result_section": section if placement == "out_of_stock_block" else None,
                             "widget_name": wname, "placement_rank": rank, "sponsored": bool(ucl),
                             "ad_type": ad_type, "advertiser_id": advertiser, "carousel_sponsor": None,
                             "zepto_position": it["position"] + 1 if isinstance(it.get("position"), int) else None,
                             "zepto_organic_rank": None, "rank_before_boost": None, "rank_after_boost": None,
                             "_signals": None, "_where": where})
        else:
            report.info[f"widget not turned into rows: {wname or wid}"] += 1
    return rows, section


def _plus1(x):
    return x + 1 if isinstance(x, int) else None


def parse_run(raw_root, run_id):
    """All accepted pages of one run -> (rows, report). Rows are in crawl order."""
    report, rows = Report(), []
    files = sorted(glob.glob(os.path.join(raw_root, run_id, "*", "*", "p*.json")),
                   key=lambda p: (p.split(os.sep)[-3], p.split(os.sep)[-2], int(re.search(r"p(\d+)", os.path.basename(p)).group(1))))
    sections = {}
    for path in files:
        doc = json.load(open(path, encoding="utf-8"))
        meta = doc["meta"]
        if not meta.get("accepted"):
            report.flag("page_not_accepted (unmeasured)", f"{meta.get('address_slug')}/{meta.get('keyword')}/p{meta.get('page')}: {meta.get('problems')}")
            continue
        key = (meta["address_slug"], meta["keyword"])
        page_rows, sections[key] = parse_page(doc, report, sections.get(key, "results"))
        rows += page_rows
    _finish(rows, report)
    return rows, report


def _finish(rows, report):
    by_search = defaultdict(list)
    for r in rows:
        by_search[(r["run_id"], r["locality"], r["keyword"])].append(r)
    for key, rs in by_search.items():
        grid = [r for r in rs if r["placement"] == "grid"]
        for i, r in enumerate(grid, 1):              # position = running count of grid slots across pages
            r["position"] = i
        pages = sorted({r["page"] for r in grid})
        if pages and pages != list(range(1, pages[-1] + 1)):
            report.flag("missing_page_in_middle", f"{key[1]}/{key[2]}: pages {pages}")
        organic = [r for r in grid if not r["sponsored"] and r["result_section"] == "results"]
        for i, r in enumerate(organic, 1):    # rank among real matches only, not "similar products"
            r["organic_rank"] = i
        slots = defaultdict(list)
        for r in grid:
            slots[r["variant_id"]].append(r["position"])
        for r in rs:
            others = [p for p in slots.get(r["variant_id"], []) if p != r.get("position")]
            r["other_positions"] = ";".join(map(str, others)) or None
        for r in rs:
            r.setdefault("position", None)
            r.setdefault("organic_rank", None)
    for r in rows:
        _check(r, report)


def _check(r, report):
    w = f"{r['_where']} pos {r.get('position')}" if r["placement"] == "grid" else f"{r['_where']} {r['widget_name']} #{r['placement_rank']}"
    if r["placement"] == "grid":
        if r["position"] != r["zepto_position"]:
            report.flag("position_differs_from_zepto", f"{w}: zepto says {r['zepto_position']}")
        if len(set(r["_signals"])) > 1:
            report.flag("ad_signals_disagree", f"{w}: uclId present={r['_signals'][0]}, organic index missing={r['_signals'][1]}")
        if r["_organic_bucket"] is (not r["sponsored"]):
            report.info[f"IsOrganicBucket agrees with uclId (page {r['page']})"] += 1
        else:
            report.info[f"IsOrganicBucket disagrees with uclId (page {r['page']})"] += 1
        b, a = r["rank_before_boost"], r["rank_after_boost"]
        if b is not None and a is not None and b != a:
            report.info["organic items moved by previously-bought boost"] += 1
        elif b is not None:
            report.info["organic items not moved by boost"] += 1
    if r["sponsored"] and r["ad_type"] == "unknown":
        report.flag("ad_type_unknown", w)
    r["advertiser_is_product_brand"] = (r["advertiser_id"] == r["brand_id"]) if r["sponsored"] and r["advertiser_id"] else None
    if r["advertiser_is_product_brand"] is False:
        report.info[f"ads where advertiser_id != product brandId ({r['placement']})"] += 1
    if r["placement"] == "out_of_stock_block" and r["in_stock"] is not False:
        report.flag("out_of_stock_block_item_in_stock", w)
    if r["placement"] == "grid" and r["in_stock"] is False:
        report.flag("out_of_stock_item_in_grid", w)      # recon: Zepto keeps these out of the grid
    report.info[f"rows by placement: {r['placement']}"] += 1
    for field in ("product", "brand", "price", "mrp", "in_stock", "store_id"):
        if r.get(field) is None:
            report.flag(f"missing_{field}", w)
    if r["price"] is not None and r["mrp"] is not None and r["price"] > r["mrp"]:
        report.flag("price_above_mrp", f"{w}: {r['price']} > {r['mrp']}")
    if r["price"] is not None and r["price"] <= 0:
        report.flag("price_not_positive", w)
    if r["_selling_price"] is not None and r["price"] is not None and r["_selling_price"] != r["price"]:
        report.flag("sellingPrice_differs_from_discountedSellingPrice", f"{w}: {r['_selling_price']} vs {r['price']}")
    u = r["units_available"]
    if r["in_stock"] is True and u == 0:
        report.flag("in_stock_but_0_units", w)
    if r["in_stock"] is False and isinstance(u, int) and u > 0:
        report.flag("out_of_stock_but_units", f"{w}: {u}")
    if r["store_id"] and r["store_id"] not in r["_known_stores"]:
        report.flag("product_from_unexpected_store", f"{w}: {r['store_id'][:8]}")
    report.info[f"rows from {r['store_role']} store"] += 1
    if r["placement"] == "grid":
        report.info[f"grid rows in section: {r['result_section']}"] += 1
