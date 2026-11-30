"""HTTP GET with one rate limiter shared by all workers. Standard library only."""
import socket, threading, time, urllib.error, urllib.parse, urllib.request
from . import config


class RateLimiter:
    """Token bucket for our own request rate, plus a shared pause: when the server says 429 with
    Retry-After, every worker waits, not just the one that got it."""

    def __init__(self, rate):
        self.rate, self.cap = rate, max(1.0, rate)
        self.tokens, self.t = self.cap, time.monotonic()
        self.pause_until = 0.0
        self.lock = threading.Lock()

    def pause(self, seconds):
        with self.lock:
            self.pause_until = max(self.pause_until, time.monotonic() + seconds)

    def wait(self):
        while True:
            with self.lock:
                now = time.monotonic()
                if now < self.pause_until:
                    sleep_for = self.pause_until - now
                else:
                    self.tokens = min(self.cap, self.tokens + (now - self.t) * self.rate)
                    self.t = now
                    if self.tokens >= 1:
                        self.tokens -= 1
                        return
                    sleep_for = (1 - self.tokens) / self.rate
            time.sleep(sleep_for)


class Client:
    def __init__(self, base_url=config.BASE_URL, rate=config.RATE_PER_SEC, timeout=config.TIMEOUT_S):
        self.base, self.timeout = base_url.rstrip("/"), timeout
        self.limiter = RateLimiter(rate)

    def url(self, path, params=None):
        return self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")

    def get(self, url, limited=True):
        """Returns dict(status, retry_after, text, elapsed_ms, error). Never raises for HTTP/network
        problems: the caller decides what each outcome means."""
        if limited:
            self.limiter.wait()
        t0 = time.monotonic()
        out = {"status": None, "retry_after": None, "text": None, "error": None}
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": "application/json"}),
                                        timeout=self.timeout) as r:
                out.update(status=r.status, text=r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            out.update(status=e.code, retry_after=e.headers.get("Retry-After"),
                       text=e.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as e:
            reason = getattr(e, "reason", e)
            out["error"] = f"{type(e).__name__}: {reason}"
        out["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
        return out
