"""HTTP client: pacing, retries and the stop rules. Standard library only."""
import gzip, json, random, time, urllib.error, urllib.parse, urllib.request, uuid
from . import config


class StopCrawl(Exception):
    """Something is wrong with the session itself; carrying on would only save bad rows."""


class RequestFailed(Exception):
    """One request kept failing after all retries (not a session problem)."""


class Client:
    def __init__(self, session, log=print):
        self.s, self.log = session, log
        self.last = 0.0
        self.stats = {"requests": 0, "http_429": 0, "http_5xx": 0, "network_errors": 0}

    def _pace(self):
        wait = self.last + random.uniform(*config.DELAY_RANGE) - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.last = time.monotonic()

    def _headers(self, store_headers, json_body):
        h = dict(self.s.headers)
        h.update(store_headers or {})
        for name in self.s.id_header_names:
            h[name] = str(uuid.uuid4())
        h["Cookie"] = self.s.cookie_header
        h["Accept-Encoding"] = "gzip"
        if json_body:
            h["content-type"] = "application/json"
        return h

    def _send_once(self, method, url, headers, data):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                status, hdrs, raw = r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            status, hdrs, raw = e.code, e.headers, e.read()
        if "gzip" in (hdrs.get("Content-Encoding") or ""):
            raw = gzip.decompress(raw)
        return status, hdrs, raw.decode("utf-8", "replace")

    def request(self, method, path, params=None, body=None, store_headers=None):
        """Returns (status, parsed_json_or_None, attempts). Raises StopCrawl / RequestFailed."""
        url = config.BASE_URL + path + ("?" + urllib.parse.urlencode(params) if params else "")
        data = json.dumps(body, separators=(",", ":")).encode() if body is not None else None
        for attempt in range(1, config.MAX_ATTEMPTS + 1):
            self._pace()
            self.stats["requests"] += 1
            try:
                status, hdrs, text = self._send_once(method, url, self._headers(store_headers, body is not None), data)
            except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                self.stats["network_errors"] += 1
                wait = 5 * 2 ** (attempt - 1) + random.random()
                self.log(f"      network error ({type(e).__name__}), retry {attempt}/{config.MAX_ATTEMPTS} in {wait:.0f}s")
                time.sleep(wait)
                continue
            if status == 401:
                raise StopCrawl("HTTP 401: login token expired or rejected. Recapture the cURL and rerun "
                                "(finished pages are kept and skipped).")
            if status == 202:
                raise StopCrawl("HTTP 202 with no results: the server did not accept this session "
                                "(seen in recon when accessToken is missing). Recapture the cURL and rerun.")
            if status == 429:
                self.stats["http_429"] += 1
                ra = (hdrs.get("Retry-After") or "").strip()
                wait = (float(ra) if ra.replace(".", "", 1).isdigit() else 10 * 2 ** (attempt - 1)) + random.uniform(0, 3)
                self.log(f"      429 rate limited, retry {attempt}/{config.MAX_ATTEMPTS} in {wait:.0f}s")
                time.sleep(wait)
                continue
            if status >= 500:
                self.stats["http_5xx"] += 1
                wait = 5 * 2 ** (attempt - 1) + random.random()
                self.log(f"      HTTP {status}, retry {attempt}/{config.MAX_ATTEMPTS} in {wait:.0f}s")
                time.sleep(wait)
                continue
            try:
                parsed = json.loads(text)
            except ValueError:
                parsed = None
            return status, parsed, attempt
        raise RequestFailed(f"{method} {path} still failing after {config.MAX_ATTEMPTS} attempts")
