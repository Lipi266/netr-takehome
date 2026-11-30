"""SQLite storage. Three layers, never mixed:

  raw_responses   every HTTP response exactly as received, append-only, with the verdict of the
                  checks and the reasons. Nothing is ever updated or deleted here.
  pages/searches  the crawl ledger: which page is accepted (and from which raw row), which is
                  unmeasured and why. This is what makes a killed crawl resumable.
  results         parsed rows, rebuilt from accepted raw responses only (qs/parse.py). It can be
                  dropped and rebuilt at any time without touching the network.

WAL mode lets the page and ask-box read while the crawler writes. Each page's raw row and ledger
update commit in one transaction, so a crawler killed at any instant leaves no half-saved page.
"""
import os, sqlite3, threading
from contextlib import contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS crawl_runs (
  run_id TEXT PRIMARY KEY, started_at TEXT, finished_at TEXT, status TEXT, stats_json TEXT);

CREATE TABLE IF NOT EXISTS raw_responses (
  id INTEGER PRIMARY KEY, run_id TEXT, endpoint TEXT,
  store TEXT, keyword TEXT, day TEXT, page INTEGER,          -- what we asked for (search only)
  url TEXT, attempt INTEGER, requested_at TEXT, elapsed_ms INTEGER,
  http_status INTEGER, retry_after TEXT, body TEXT,
  verdict TEXT,      -- accepted | rejected | rate_limited | server_error | client_error | network_error
  problems TEXT,     -- JSON list: why it was not accepted
  warnings TEXT);    -- JSON list: accepted, but something in the rows looked odd
CREATE INDEX IF NOT EXISTS raw_by_request ON raw_responses(store, keyword, day, page);

CREATE TABLE IF NOT EXISTS stores (
  store_id TEXT PRIMARY KEY, name TEXT, city TEXT, lat REAL, lng REAL, raw_id INTEGER);
CREATE TABLE IF NOT EXISTS keywords (
  keyword TEXT PRIMARY KEY, monthly_searches INTEGER, raw_id INTEGER);
CREATE TABLE IF NOT EXISTS days (day TEXT PRIMARY KEY, how TEXT);

CREATE TABLE IF NOT EXISTS pages (
  store TEXT, keyword TEXT, day TEXT, page INTEGER,
  state TEXT,        -- accepted | unmeasured
  raw_id INTEGER,    -- the accepted response
  attempts INTEGER, reason TEXT, rounds INTEGER DEFAULT 1, updated_at TEXT,
  PRIMARY KEY (store, keyword, day, page));

CREATE TABLE IF NOT EXISTS searches (
  store TEXT, keyword TEXT, day TEXT,
  total INTEGER, pages_expected INTEGER,
  state TEXT,        -- complete | partial | unmeasured | empty
  notes TEXT, updated_at TEXT,
  PRIMARY KEY (store, keyword, day));

CREATE TABLE IF NOT EXISTS results (
  store TEXT, keyword TEXT, day TEXT, position INTEGER, page INTEGER,
  product_id TEXT, title TEXT, brand TEXT, price REAL, mrp REAL,
  in_stock INTEGER, sponsored INTEGER, raw_id INTEGER,
  PRIMARY KEY (store, keyword, day, position));
CREATE INDEX IF NOT EXISTS results_by_brand ON results(brand, day);
"""


class DB:
    def __init__(self, path):
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")   # safe against a killed process
        self.conn.executescript(SCHEMA)
        self.lock = threading.RLock()

    @contextmanager
    def tx(self):
        """One atomic write. Workers share one connection, so writes are serialised by the lock."""
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise

    def q(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        rows = self.q(sql, args)
        return rows[0] if rows else None
