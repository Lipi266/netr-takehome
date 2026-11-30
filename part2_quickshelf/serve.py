#!/usr/bin/env python3
"""Serve the morning page. Standard library only.

    python3 serve.py                  # http://127.0.0.1:8000
    python3 serve.py --port 9000

    /                          latest day, brand from QS_BRAND (default Peakfuel)
    /?day=2026-11-11           any crawled day
    /?brand=Brawn              any brand on the shelf
    /ask?q=...                 the ask-box as its own page (works without JavaScript). Either provider:
                                 ANTHROPIC_API_KEY (+ QS_MODEL, default claude-opus-5-5), or
                                 QS_PROVIDER=openai QS_BASE_URL=... QS_API_KEY=... QS_MODEL=...
                                 (any OpenAI-compatible API, e.g. https://api.venice.ai/api/v1)
    /ask.json?q=...            the same answer as JSON, for the ask-box on the dashboard
    /health                    is there data, and how fresh
"""
import argparse, json, os, sys, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qs import config, metrics as m
from qs.db import DB
from qs.morning import build
from qs.page import digest, error_page, render, render_answer
from qs import ask as askbox

DB_ = None


class Handler(BaseHTTPRequestHandler):
    server_version = "MorningBrief/1.0"

    def send(self, code, body, ctype="text/html; charset=utf-8"):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt, *args):
        sys.stderr.write("  %s %s\n" % (self.command, self.path))

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            if u.path == "/health":
                ready = ready_reason()
                return self.send(200, json.dumps({"ready": ready is None, "why_not": ready,
                                                  "latest_day": None if ready else m.latest_day(DB_)}), "application/json")
            if u.path == "/ask.json":
                return self.send(200, json.dumps(ask_json((q.get("q") or "").strip()), default=str), "application/json")
            if u.path == "/ask":
                why = ready_reason()
                if why:
                    return self.send(503, error_page("No data yet", why))
                ok, reason = askbox.available()
                q = (q.get("q") or "").strip()
                if not q:
                    return self.send(200, render_answer("", None, reason or "Type a question above."))
                return self.send(200, render_answer(q, askbox.ask(DB_, q) if ok else None, reason))
            if u.path != "/":
                return self.send(404, error_page("Not found", "Try / for the morning brief."))
            why = ready_reason()
            if why:
                return self.send(503, error_page("No data yet", why))
            days, brands = m.days(DB_), m.brands(DB_)
            day, brand = q.get("day") or days[-1], q.get("brand") or config.BRAND
            if day not in days:
                return self.send(400, error_page("Unknown day", f"{day} wasn't crawled. Days available: {days[0]} to {days[-1]}."))
            if brand not in brands:
                return self.send(400, error_page("Unknown brand", f"{brand} never appeared on a first screen. Brands: {', '.join(brands)}."))
            b = build(DB_, brand, day)
            b["ask_unavailable"] = askbox.available()[1]
            self.send(200, render(b))
        except Exception:
            traceback.print_exc()
            self.send(500, error_page("Something broke", "The page couldn't be built; the server log has the details."))


def ask_json(question):
    """The dashboard's ask-box: the answer plus the server-recorded trace, digested like the /ask page."""
    why = ready_reason()
    if why:
        return {"unavailable": why}
    ok, reason = askbox.available()
    if not ok:
        return {"unavailable": reason}
    if not question:
        return {"error": "Type a question first."}
    r = askbox.ask(DB_, question)
    return {"answer": r.get("answer"), "error": r.get("error"), "provider": r.get("provider"), "model": r.get("model"),
            "turns": r.get("turns"), "usage": r.get("usage"),
            "trace": [{"tool": t["tool"], "input": {k: v for k, v in t["input"].items() if v is not None},
                       "ok": not t["error"], "digest": digest(t["output"])} for t in r.get("trace", [])]}


def ready_reason():
    """None if the page can be built, else what to run first."""
    tables = {r[0] for r in DB_.q("SELECT name FROM sqlite_master WHERE type='table'")}
    if not DB_.one("SELECT COUNT(*) FROM results")[0]:
        return "Nothing crawled yet. Start the mock, then run: python3 crawl.py"
    if "fs_cells" not in tables or not DB_.one("SELECT COUNT(*) FROM fs_cells")[0]:
        return "The crawl hasn't finished its checks yet. Run python3 crawl.py to the end, or python3 checks.py."
    return None


def main():
    global DB_
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=config.DB_PATH)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    DB_ = DB(a.db)
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print(f"Morning brief on http://{a.host}:{a.port}  (Ctrl+C to stop)", flush=True)
    ok, reason = askbox.available()
    print(f"Ask-box: on ({askbox.describe()})" if ok else f"Ask-box: off. {reason}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped.")


if __name__ == "__main__":
    main()
