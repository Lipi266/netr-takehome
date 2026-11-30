#!/usr/bin/env python3
"""Step 1 of the Zepto crawl: fetch search pages and save every raw response.

    python3 crawl.py --session session/search.curl --run-id run1
    python3 crawl.py --session session/search.curl --run-id run1 --address koramangala --keyword "protein bar"

For each address: get_page (lat/lng -> stores), then for each keyword page through search until
hasReachedEnd or MAX_PAGES. Every response is checked before it is accepted (grid size matches
pageProductCount, the page number is the one asked for, the grid is not empty) and saved under
raw/<run>/<address>/<keyword>/p<n>.json. Rerunning the same --run-id skips accepted files, so a
stopped run carries on where it stopped. A 401/202 stops the run: the login has to be recaptured.
"""
import argparse, os, sys, time, uuid
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from zepto import config, rawstore
from zepto.client import Client, RequestFailed, StopCrawl
from zepto.session import Session
from zepto.stores import find_key, store_headers_from_get_page

IST = timezone(timedelta(hours=5, minutes=30))
now_ist = lambda: datetime.now(IST).isoformat(timespec="seconds")


def grid_size(j):
    n = 0
    for w in (j or {}).get("layout") or []:
        if isinstance(w, dict) and w.get("widgetId") == "PRODUCT_GRID":
            n += len(find_key(w, "items") or [])
    return n


def page_problems(j, page_number):
    """Reasons not to accept a search response. Empty list = accept."""
    if not isinstance(j, dict) or "layout" not in j:
        return ["response is not a search layout"]
    p, n, ppc = [], grid_size(j), j.get("pageProductCount")
    if ppc is None:
        p.append("no pageProductCount")
    elif n != ppc:
        p.append(f"grid has {n} items but pageProductCount={ppc}")
    if j.get("currentPage") is not None and j.get("currentPage") != page_number:
        p.append(f"asked for page {page_number}, got currentPage={j.get('currentPage')}")
    if n == 0 and not (page_number > 0 and j.get("hasReachedEnd")):
        p.append("empty grid")
    return p


def crawl_address(client, args, addr, log):
    gp_path = rawstore.path_for(args.out, args.run_id, addr["slug"])
    saved = rawstore.load(gp_path)
    if saved and saved["meta"].get("accepted"):
        gp = saved["response"]
    else:
        t = now_ist()
        status, gp, attempts = client.request("GET", config.GET_PAGE_PATH,
                                              params={"latitude": addr["lat"], "longitude": addr["lng"], **config.GET_PAGE_PARAMS})
        ok = status == 200 and isinstance(gp, dict)
        rawstore.save(gp_path, {"kind": "get_page", "run_id": args.run_id, "locality": addr["locality"], "lat": addr["lat"],
                                "lng": addr["lng"], "coord_source": addr["coord_source"], "requested_at": t,
                                "http_status": status, "attempts": attempts, "accepted": ok}, gp)
        if not ok:
            log(f"  get_page failed (HTTP {status}); skipping {addr['slug']}")
            return {"address": addr["slug"], "skipped": f"get_page HTTP {status}"}
    store_headers, summary = store_headers_from_get_page(gp)
    if store_headers is None:
        log(f"  {addr['locality']}: {summary}; skipping")
        return {"address": addr["slug"], "skipped": summary}
    log(f"  stores: primary {summary['primary'][:8]}, secondary {[s[:8] for s in summary['secondary']]}, "
        f"tertiary {[s[:8] for s in summary['tertiary']]}")

    result = {"address": addr["slug"], "pages_accepted": 0, "pages_rejected": 0, "pages_skipped_existing": 0}
    empty_streak = 0
    for kw in args.keywords:
        session_id = str(uuid.uuid4())          # one search session per keyword, kept across its pages
        extra, page_number = {}, 0
        for page in range(1, args.max_pages + 1):
            path = rawstore.path_for(args.out, args.run_id, addr["slug"], kw, page)
            saved = rawstore.load(path)
            if saved and saved["meta"].get("accepted"):
                j = saved["response"]
                result["pages_skipped_existing"] += 1
                log(f"    {kw:<15} p{page}  already saved")
            else:
                body = {"query": kw, "pageNumber": page_number, "mode": config.SEARCH_MODE,
                        "userSessionId": session_id, **{k: v for k, v in extra.items() if k != "pageNumber"}}
                for check in (1, 2):            # one re-fetch if the response fails the checks
                    t0, t = time.monotonic(), now_ist()
                    try:
                        status, j, attempts = client.request("POST", config.SEARCH_PATH, body=body, store_headers=store_headers)
                    except RequestFailed as e:
                        status, j, attempts = None, None, config.MAX_ATTEMPTS
                        log(f"    {kw:<15} p{page}  {e}")
                    problems = page_problems(j, page_number) if status == 200 else [f"HTTP {status}"]
                    if not problems:
                        break
                    log(f"    {kw:<15} p{page}  rejected ({'; '.join(problems)})" + (", fetching again" if check == 1 else ""))
                meta = {"kind": "search", "run_id": args.run_id, "locality": addr["locality"], "address_slug": addr["slug"],
                        "lat": addr["lat"], "lng": addr["lng"], "keyword": kw, "page": page, "api_page_number": page_number,
                        "request_extra": {k: v for k, v in extra.items() if k != "pageNumber"}, "requested_at": t,
                        "http_status": status, "attempts": attempts, "fetch_ms": int((time.monotonic() - t0) * 1000),
                        "stores": summary, "accepted": not problems, "problems": problems}
                rawstore.save(path, meta, j)
                if problems:
                    result["pages_rejected"] += 1
                    if "empty grid" in problems and page == 1:
                        empty_streak += 1
                        if empty_streak >= 2:
                            raise StopCrawl("Two searches in a row came back with an empty grid: the session is "
                                            "probably no longer valid. Recapture the cURL and rerun.")
                    break                       # don't page past a page we couldn't trust
                result["pages_accepted"] += 1
                empty_streak = 0
                log(f"    {kw:<15} p{page}  ok: {grid_size(j)} grid items, hasReachedEnd={j.get('hasReachedEnd')}, "
                    f"{meta['fetch_ms']} ms")
            if j.get("hasReachedEnd") or not j.get("nextPageParams"):
                break
            extra = j["nextPageParams"]
            page_number = extra.get("pageNumber", page_number + 1)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session", default="session/search.curl", help="cURL of the search request (gitignored)")
    ap.add_argument("--run-id", default=datetime.now(IST).strftime("run_%Y%m%d_%H%M"))
    ap.add_argument("--out", default="raw")
    ap.add_argument("--address", action="append", help="address slug(s); default all")
    ap.add_argument("--keyword", action="append", help="keyword(s); default all")
    ap.add_argument("--max-pages", type=int, default=config.MAX_PAGES)
    ap.add_argument("--min-token-minutes", type=float, default=config.MIN_TOKEN_MINUTES)
    args = ap.parse_args()
    args.keywords = args.keyword or config.KEYWORDS
    addresses = [a for a in config.ADDRESSES if not args.address or a["slug"] in args.address]

    session = Session(args.session)
    left = session.token_minutes_left()
    print(f"run {args.run_id}: {len(addresses)} addresses x {len(args.keywords)} keywords, up to {args.max_pages} pages each")
    print(f"login token: {'unknown' if left is None else f'{left:.0f} min left'}")
    if left is not None and left < args.min_token_minutes:
        sys.exit(f"Less than {args.min_token_minutes:.0f} min of login left. Reload Zepto, copy a fresh cURL, and rerun.")

    client, results, stopped = Client(session), [], None
    started = time.monotonic()
    try:
        for addr in addresses:
            print(f"\n{addr['locality']}  ({addr['lat']}, {addr['lng']})")
            results.append(crawl_address(client, args, addr, print))
    except StopCrawl as e:
        stopped = str(e)
    print(f"\nrequests {client.stats['requests']}, 429s {client.stats['http_429']}, 5xx {client.stats['http_5xx']}, "
          f"network errors {client.stats['network_errors']}, {time.monotonic() - started:.0f}s")
    for r in results:
        print(" ", r)
    if stopped:
        print(f"\nSTOPPED: {stopped}")
        sys.exit(2)


if __name__ == "__main__":
    main()
