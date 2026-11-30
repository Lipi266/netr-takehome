"""The crawl: discover what exists, then fetch every page of every store x keyword x day.

Resuming: the `pages` and `searches` tables are the ledger. On start, any search not finished is
scheduled; accepted pages are reused from raw_responses, never fetched again. A page that kept
failing is marked unmeasured with the reason, and retried in up to RESTART_ROUNDS later runs
(an outage may have cleared), then left as unmeasured for good.
"""
import json, math, random, threading, time, uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed, wait
from datetime import date, datetime, timedelta, timezone
from . import config
from .validate import check_keywords, check_search, check_stores

FAILED = ("rejected", "server_error", "network_error", "client_error")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Stopped(Exception):
    pass


class Crawler:
    def __init__(self, db, client, log=print, workers=config.WORKERS):
        self.db, self.client, self.log, self.workers = db, client, log, workers
        self.run_id = datetime.now(timezone.utc).strftime("run_%Y%m%dT%H%M%SZ_") + uuid.uuid4().hex[:4]
        self.stop = threading.Event()
        self.stats, self.stats_lock = Counter(), threading.Lock()

    def count(self, key, n=1):
        with self.stats_lock:
            self.stats[key] += n

    # ---------- one request, retried until it passes its checks or we give up ----------
    def fetch(self, endpoint, url, key, check, on_accept):
        """Returns (body, raw_id, attempts, None) or (None, None, attempts, reason).
        Every response is stored. An accepted one is stored in the same transaction as on_accept's
        ledger update, so the two can never disagree after a kill."""
        attempts = limited = streak = 0
        last = None
        seen = Counter()
        while attempts < config.MAX_ATTEMPTS and limited < config.MAX_RATE_LIMITED:
            if self.stop.is_set():
                raise Stopped()
            res = self.client.get(url)
            body, problems, warnings = None, [], []
            if res["error"]:
                verdict, problems = "network_error", [res["error"]]
            elif res["status"] == 429:
                verdict = "rate_limited"
            elif res["status"] >= 500:
                verdict, problems = "server_error", [f"HTTP {res['status']}"]
            elif res["status"] != 200:
                verdict, problems = "client_error", [f"HTTP {res['status']}"]
            else:
                try:
                    body = json.loads(res["text"])
                    problems, warnings = check(body)
                except ValueError:
                    problems = ["body is not JSON"]
                verdict = "rejected" if problems else "accepted"
            self.count("requests")
            self.count(verdict)
            if verdict == "rate_limited":
                limited += 1                            # "later", not "broken": doesn't break a streak
            else:
                attempts += 1
            if verdict not in ("accepted", "rate_limited"):
                why = "; ".join(problems) or verdict
                seen[why] += 1
                streak, last = (streak + 1, why) if why == last else (1, why)
            with self.db.tx() as c:
                cur = c.execute(
                    "INSERT INTO raw_responses (run_id, endpoint, store, keyword, day, page, url, attempt, requested_at,"
                    " elapsed_ms, http_status, retry_after, body, verdict, problems, warnings)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (self.run_id, endpoint, *key, url, attempts + limited, now(), res["elapsed_ms"], res["status"],
                     res["retry_after"], res["text"], verdict, json.dumps(problems), json.dumps(warnings)))
                if verdict == "accepted":
                    on_accept(c, cur.lastrowid, body, attempts + limited)
                    return body, cur.lastrowid, attempts + limited, None
            if verdict == "client_error":
                break                                   # a 4xx won't change on retry
            if streak >= config.SAME_ERROR_LIMIT:
                break                                   # same failure every time: not bad luck
            if verdict == "rate_limited":
                try:
                    wait = float(res["retry_after"])
                except (TypeError, ValueError):
                    wait = 2.0
                self.client.limiter.pause(wait + random.uniform(0, 0.5))
            elif verdict in ("server_error", "network_error"):
                time.sleep(min(config.MAX_BACKOFF_S, 0.5 * 2 ** attempts) + random.uniform(0, 0.5))
            else:
                time.sleep(0.2 + random.uniform(0, 0.3))
        reason = ", ".join(f"{why} x{n}" for why, n in seen.most_common(3)) or f"rate limited x{limited}"
        how = f"same error {streak}x in a row" if streak >= config.SAME_ERROR_LIMIT else f"{attempts + limited} tries"
        return None, None, attempts + limited, f"gave up ({how}): {reason}"

    # ---------- what exists ----------
    def discover(self):
        def save_stores(c, raw_id, body, _attempts):
            for s in body["stores"]:
                c.execute("INSERT OR REPLACE INTO stores VALUES (?,?,?,?,?,?)",
                          (s["store_id"], s.get("name"), s["city"], s.get("lat"), s.get("lng"), raw_id))

        def save_keywords(c, raw_id, body, _attempts):
            for k in body["keywords"]:
                c.execute("INSERT OR REPLACE INTO keywords VALUES (?,?,?)", (k["keyword"], k["monthly_searches"], raw_id))

        for path, check, save, table in (("/v1/stores", check_stores, save_stores, "stores"),
                                         ("/v1/keywords", check_keywords, save_keywords, "keywords")):
            body, _, _, why = self.fetch(path, self.client.url(path), (None,) * 4, check, save)
            if body is None:
                n = self.db.one(f"SELECT COUNT(*) n FROM {table}")["n"]
                if not n:
                    raise SystemExit(f"Could not read {path} ({why}) and nothing saved from an earlier run.")
                self.log(f"  {path} failed ({why}); using the {n} {table} saved by an earlier run")
        self.discover_days()
        stores = [r["store_id"] for r in self.db.q("SELECT store_id FROM stores ORDER BY store_id")]
        keywords = [r["keyword"] for r in self.db.q("SELECT keyword FROM keywords ORDER BY monthly_searches DESC")]
        days = [r["day"] for r in self.db.q("SELECT day FROM days ORDER BY day")]
        return stores, keywords, days

    def probe(self, day, store, keyword):
        """Is `day` a day the server has data for? 200 = yes, 400 = no (store and keyword are known
        good). Retries through 429/5xx like any request."""
        url = self.client.url("/v1/search", {"store": store, "keyword": keyword, "day": day, "page": 1})
        for _ in range(config.MAX_ATTEMPTS + config.MAX_RATE_LIMITED):
            res = self.client.get(url)
            self.count("requests")
            with self.db.tx() as c:
                c.execute("INSERT INTO raw_responses (run_id, endpoint, store, keyword, day, page, url, attempt, requested_at,"
                          " elapsed_ms, http_status, retry_after, body, verdict, problems, warnings)"
                          " VALUES (?,?,?,?,?,1,?,1,?,?,?,?,?,'probe','[]','[]')",
                          (self.run_id, "probe", store, keyword, day, url, now(), res["elapsed_ms"], res["status"],
                           res["retry_after"], res["text"]))
            if res["status"] == 200:
                return True
            if res["status"] == 400:
                return False
            if res["status"] == 429:
                self.client.limiter.pause(float(res["retry_after"] or 2))
            else:
                time.sleep(1)
        raise SystemExit(f"Could not tell whether {day} is a valid day (server keeps failing).")

    def discover_days(self):
        if self.db.one("SELECT COUNT(*) n FROM days")["n"]:
            return                                       # settled by an earlier run
        store = self.db.one("SELECT store_id FROM stores ORDER BY store_id")["store_id"]
        keyword = self.db.one("SELECT keyword FROM keywords ORDER BY monthly_searches DESC")["keyword"]
        d = lambda s: date.fromisoformat(s)
        start, end = d(config.DOC_DAYS[0]), d(config.DOC_DAYS[1])
        how = "range in QUICKSHELF_API.md, confirmed by probing"
        while start <= end and not self.probe(start.isoformat(), store, keyword):
            start += timedelta(days=1); how = "doc range narrowed by probing"
        while end >= start and not self.probe(end.isoformat(), store, keyword):
            end -= timedelta(days=1); how = "doc range narrowed by probing"
        for _ in range(62):
            if not self.probe((start - timedelta(days=1)).isoformat(), store, keyword):
                break
            start -= timedelta(days=1); how = "doc range extended by probing"
        for _ in range(62):
            if not self.probe((end + timedelta(days=1)).isoformat(), store, keyword):
                break
            end += timedelta(days=1); how = "doc range extended by probing"
        if start > end:
            raise SystemExit("No day in the documented range has data; check the server.")
        with self.db.tx() as c:
            day = start
            while day <= end:
                c.execute("INSERT OR REPLACE INTO days VALUES (?,?)", (day.isoformat(), how))
                day += timedelta(days=1)
        self.log(f"  days: {start} to {end} ({how})")

    # ---------- one store x keyword x day ----------
    def get_page(self, store, keyword, day, page, prev, expected_total, force=False):
        """Body of an accepted page (reused from storage when we already have it), or None."""
        if prev is not None and prev["state"] == "accepted" and not force:
            self.count("pages_reused")
            return json.loads(self.db.one("SELECT body FROM raw_responses WHERE id=?", (prev["raw_id"],))["body"])
        rounds = (prev["rounds"] + 1) if prev is not None and prev["state"] == "unmeasured" else 1
        url = self.client.url("/v1/search", {"store": store, "keyword": keyword, "day": day, "page": page})

        def accept(c, raw_id, body, attempts):
            c.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?,?, 'accepted', ?, ?, NULL, ?, ?)",
                      (store, keyword, day, page, raw_id, attempts, rounds, now()))

        check = lambda b: check_search(b, store, keyword, day, page, config.PAGE_SIZE, expected_total)
        body, raw_id, attempts, why = self.fetch("/v1/search", url, (store, keyword, day, page), check, accept)
        if body is None:
            with self.db.tx() as c:
                c.execute("INSERT OR REPLACE INTO pages VALUES (?,?,?,?, 'unmeasured', NULL, ?, ?, ?, ?)",
                          (store, keyword, day, page, attempts, why, rounds, now()))
        self.count("pages_accepted" if body is not None else "pages_unmeasured")
        return body

    def crawl_search(self, store, keyword, day):
        prev = {r["page"]: r for r in self.db.q(
            "SELECT * FROM pages WHERE store=? AND keyword=? AND day=?", (store, keyword, day))}
        notes = []

        def finish(state, total=None, n_pages=None):
            with self.db.tx() as c:
                c.execute("INSERT OR REPLACE INTO searches VALUES (?,?,?,?,?,?,?,?)",
                          (store, keyword, day, total, n_pages, state, "; ".join(notes) or None, now()))
            self.count(f"searches_{state}")

        p1 = self.get_page(store, keyword, day, 1, prev.get(1), None)
        if p1 is None:
            return finish("unmeasured")
        total = p1["total"]
        if total == 0:
            # A real "no results" repeats; a glitch usually doesn't. Ask once more before believing it.
            again = self.get_page(store, keyword, day, 1, None, None, force=True)
            if again is None:
                notes.append("0 results once; the confirming fetch failed")
                return finish("unmeasured", 0, 1)
            if again["total"] != 0:
                notes.append(f"first answer said 0 results, the re-fetch said {again['total']}")
                total = again["total"]
            else:
                return finish("empty", 0, 1)
        n_pages = math.ceil(total / config.PAGE_SIZE)
        if n_pages > config.MAX_PAGES:
            notes.append(f"total={total} implies {n_pages} pages; the API serves {config.MAX_PAGES}")
            n_pages = config.MAX_PAGES
        bodies = [p1]
        for page in range(2, n_pages + 1):
            bodies.append(self.get_page(store, keyword, day, page, prev.get(page), total))
        got = [b for b in bodies if b is not None]
        ids = [r["product_id"] for b in got for r in b["results"]]
        if len(ids) != len(set(ids)):
            notes.append(f"{len(ids) - len(set(ids))} product(s) appear on more than one page")
        finish("complete" if len(got) == n_pages else "partial", total, n_pages)

    # ---------- the whole crawl ----------
    def todo(self, stores, keywords, days):
        done = {(r["store"], r["keyword"], r["day"]) for r in self.db.q(
            "SELECT s.store, s.keyword, s.day FROM searches s WHERE s.state IN ('complete','empty') OR NOT EXISTS ("
            " SELECT 1 FROM pages p WHERE p.store=s.store AND p.keyword=s.keyword AND p.day=s.day"
            " AND p.state='unmeasured' AND p.rounds < ?)", (config.RESTART_ROUNDS,))}
        return [(s, k, d) for d in days for k in keywords for s in stores if (s, k, d) not in done]

    def run(self):
        t_start = time.monotonic()
        with self.db.tx() as c:
            c.execute("UPDATE crawl_runs SET status='killed' WHERE status='running'")
            c.execute("INSERT INTO crawl_runs VALUES (?,?,NULL,'running',NULL)", (self.run_id, now()))
        health = self.client.get(self.client.url("/health"), limited=False)
        if health["status"] != 200:
            raise SystemExit(f"QuickShelf is not answering at {self.client.base} ({health['error'] or health['status']}). "
                             "Start it with: python3 quickshelf_mock.py")
        self.log(f"{self.run_id}: discovering stores, keywords and days")
        stores, keywords, days = self.discover()
        work = self.todo(stores, keywords, days)
        total = len(stores) * len(keywords) * len(days)
        self.log(f"  {len(stores)} stores x {len(keywords)} keywords x {len(days)} days = {total} searches; "
                 f"{total - len(work)} already done, {len(work)} to crawl "
                 f"(ready {time.monotonic() - t_start:.1f}s after start)")
        status, t0, last = "finished", time.monotonic(), 0.0
        pool = ThreadPoolExecutor(max_workers=self.workers)
        futures = []
        try:
            futures = [pool.submit(self._safe, *w) for w in work]
            for i, f in enumerate(as_completed(futures), 1):
                f.result()
                if time.monotonic() - last > 5 or i == len(work):
                    last = time.monotonic()
                    el = last - t0
                    s = self.stats
                    self.log(f"  {i}/{len(work)} searches, {el:.0f}s, ~{el / i * (len(work) - i):.0f}s left | "
                             f"requests {s['requests']}, 429 {s['rate_limited']}, 5xx {s['server_error']}, "
                             f"rejected {s['rejected']}, unmeasured pages {s['pages_unmeasured']}")
        except KeyboardInterrupt:
            status = "interrupted"
            self.stop.set()
            self.log("\nStopping...")
            # Give requests in flight up to 2s to land; anything slower is dropped and simply
            # fetched again next run (nothing half-saved: each page commits in one transaction).
            wait(futures, timeout=2)
        finally:
            pool.shutdown(wait=(status == "finished"), cancel_futures=True)
            with self.db.tx() as c:
                c.execute("UPDATE crawl_runs SET finished_at=?, status=?, stats_json=? WHERE run_id=?",
                          (now(), status, json.dumps(dict(self.stats)), self.run_id))
        return status

    def _safe(self, store, keyword, day):
        try:
            self.crawl_search(store, keyword, day)
        except Stopped:
            pass
