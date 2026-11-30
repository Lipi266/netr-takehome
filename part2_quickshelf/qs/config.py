"""Crawler settings. Nothing about *which* stores, keywords or anomalies exist lives here:
stores and keywords come from the API, and days are confirmed by probing at crawl start."""
import os

BASE_URL = os.environ.get("QS_MOCK_URL", "http://127.0.0.1:8765")   # not QS_BASE_URL: that is the ask-box provider's URL
DB_PATH = os.environ.get("QS_DB", "data/quickshelf.db")

# From QUICKSHELF_API.md. The API has no endpoint that lists days, so the crawler starts from
# this range and probes outward/inward until the server's 200/400 answers agree with it.
DOC_DAYS = ("2026-11-01", "2026-11-14")
PAGE_SIZE = 8          # "One page (up to 8 results)"; every page is checked against it
MAX_PAGES = 3          # "Pages run 1 to 3 at most"; a page beyond this is never requested

WORKERS = 6            # concurrent searches; one slow store must not stall the rest
RATE_PER_SEC = 8.0     # our own cap, below the server's limit, shared by all workers
TIMEOUT_S = 15         # long enough for slow responses, short enough to notice a hang
MAX_ATTEMPTS = 6       # per page, for errors and responses that fail the checks
SAME_ERROR_LIMIT = 4   # the same error this many times in a row = it isn't going away; stop and
                       # mark the page unmeasured. At 3, the mock's 4% silent failures repeated by
                       # chance about once every 2 crawls (~5,700 pages); at 4, about once in 70.
MAX_BACKOFF_S = 4      # longest wait between retries of one page
MAX_RATE_LIMITED = 20  # per page, separate budget: a 429 says "later", not "broken"
RESTART_ROUNDS = 2     # a page given up on is retried in at most this many later runs

# What the brand manager reads (BACKGROUND.md)
BRAND = os.environ.get("QS_BRAND", "Peakfuel")   # the client; every metric works for any brand
FIRST_SCREEN = 8       # "Being seen on the first screen. On QuickShelf, that's positions 1-8."
BASELINE_DAYS = 7      # "yesterday" is compared with the 7 days before it
TRUST_MIN = 0.90       # share of first screens (by search volume) that must be measured to show a number
MIN_DROP = 0.05        # a fall smaller than 5 share points isn't reported as a drop (one slot of 8 is 12.5)
MIN_Z = 3.0            # ...and it must be 3x bigger than the series' own day-to-day noise: ad slots
                       # are reshuffled daily, so a one-day dip of 5 points is often just that
MIN_Z_DAY_ONE = 5.0    # a drop that started today is "confirmed" (headline) only if this strong;
                       # otherwise it is "new today" (watch list) until it lasts a second day
