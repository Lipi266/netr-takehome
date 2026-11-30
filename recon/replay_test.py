#!/usr/bin/env python3
"""Replay test for one request copied from Chrome DevTools ("Copy as cURL (bash)").

Answers, without guessing:
  1. Is the request-signature header enforced? Is it tied to the request body?
  2. Which headers and cookies does the endpoint actually need?

Method: send the request unchanged (the baseline), then change ONE thing per request and
compare with the baseline. The comparison uses the list of products returned, not only the
HTTP status, because platforms often answer 200 with empty or different results when
something is missing.

Every failure is followed by a control: the unchanged request is sent again. If the control
fails too, the failure came from outside the test (rate limit, expired session, bot check)
and the test is marked INCONCLUSIVE instead of blaming the header that was removed.

Results accumulate in replay_results.json next to the capture; a rerun overrides only the
tests it repeats, so a slow rerun of a few tests can fix a run that went bad halfway.

Only header/cookie NAMES and outcomes are printed or saved. Values are never printed, and
any value echoed back inside an error body is masked.

Usage (standard library only):
  python3 -I recon/replay_test.py recon/search.curl                 # full run
  python3 -I recon/replay_test.py recon/search.curl --baseline      # 1 request: is the capture still valid?
  python3 -I recon/replay_test.py recon/search.curl --only tenant,x-timezone,cookies --delay 6
  options: --delay SECONDS (default 3)   --client python|curl (default python)
           --only NAMES  rerun just these header/cookie tests ("cookies" = all cookie tests)
"""
import argparse, base64, gzip, json, os, random, re, shlex, subprocess, sys, time, urllib.error, urllib.request, uuid

SKIP_HEADERS = {"content-length", "host"}
GROUPS = {"store": r"store", "signature": r"sign", "auth/token": r"auth|token", "session": r"session",
          "device": r"device", "request id": r"request.?id"}
BOT_WORDS = ("captcha", "cloudflare", "akamai", "access denied", "perimeterx", "are you a robot", "datadome")
FAILS = ("FAIL", "FAIL-SOFT", "BLOCKED", "ERROR")


# ---------- parse the cURL command ----------
def _ansi_c(s):
    simple = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"', "a": "\a", "b": "\b",
              "e": "\x1b", "f": "\f", "v": "\v", "?": "?"}
    def rep(m):
        e = m.group(1)
        if e in simple:
            return simple[e]
        if e[0] in "xuU":
            return chr(int(e[1:], 16))
        return "\\" + e
    return re.sub(r"\\(u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|x[0-9a-fA-F]{1,2}|.)", rep, s, flags=re.S)


def _cookies(s):
    out = []
    for part in s.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out.append((k.strip(), v.strip()))
    return out


def parse_curl(path):
    src = open(path, encoding="utf-8").read()
    src = re.sub(r"\\\r?\n", " ", src)                      # line continuations
    src = re.sub(r"\$'((?:[^'\\]|\\.)*)'", lambda m: shlex.quote(_ansi_c(m.group(1))), src, flags=re.S)
    t = shlex.split(src)
    if not t or t[0] != "curl":
        sys.exit("That file doesn't start with a curl command.")
    req = {"method": None, "url": None, "headers": [], "cookies": [], "body": None}
    i = 1
    while i < len(t):
        a, nxt = t[i], (t[i + 1] if i + 1 < len(t) else "")
        if a in ("-H", "--header"):
            name, _, val = nxt.partition(":")
            name, val = name.strip(), val.strip()
            if name.lower() == "cookie":
                req["cookies"] += _cookies(val)
            elif name and not name.startswith(":") and name.lower() not in SKIP_HEADERS:
                req["headers"].append((name, val))
            i += 2
        elif a in ("-b", "--cookie"):
            req["cookies"] += _cookies(nxt); i += 2
        elif a in ("-A", "--user-agent"):
            req["headers"].append(("user-agent", nxt)); i += 2
        elif a in ("-e", "--referer"):
            req["headers"].append(("referer", nxt)); i += 2
        elif a in ("-X", "--request"):
            req["method"] = nxt.upper(); i += 2
        elif a in ("-d", "--data", "--data-raw", "--data-binary", "--data-ascii"):
            req["body"] = nxt; i += 2
        elif a == "--url":
            req["url"] = nxt; i += 2
        elif a.startswith("-"):
            i += 1                                           # --compressed, --insecure, ...
        else:
            req["url"] = req["url"] or a; i += 1
    req["method"] = req["method"] or ("POST" if req["body"] is not None else "GET")
    if not req["url"]:
        sys.exit("No URL found in the curl command.")
    return req


def secrets_of(req):
    vals = [v for _, v in req["headers"]] + [v for _, v in req["cookies"]]
    try:
        stack = [json.loads(req["body"] or "null")]
        while stack:
            x = stack.pop()
            if isinstance(x, dict): stack += list(x.values())
            elif isinstance(x, list): stack += x
            elif isinstance(x, str): vals.append(x)
    except ValueError:
        pass
    return sorted({v for v in vals if len(v) >= 6}, key=len, reverse=True)


def mask(text, secrets):
    for s in secrets:
        text = text.replace(s, "***")
    return re.sub(r"[A-Za-z0-9+/_=.-]{20,}", "***", text)


def jwt_lifetimes(req):
    """For cookies/headers that hold a JWT: lifetime and time left. Never the value."""
    out = []
    for name, v in req["cookies"] + req["headers"]:
        parts = v.split(".")
        if len(parts) != 3 or not v.startswith("ey"):
            continue
        try:
            p = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
        except ValueError:
            continue
        exp, iat = p.get("exp"), p.get("iat")
        if isinstance(exp, (int, float)):
            life = f"lifetime {(exp - iat) / 60:.0f} min, " if isinstance(iat, (int, float)) else ""
            out.append(f"{name}: JWT, {life}expires in {(exp - time.time()) / 60:.0f} min")
    return out


# ---------- send ----------
def send_python(req):
    h = {k: v for k, v in req["headers"] if k.lower() != "accept-encoding"}
    h["Accept-Encoding"] = "gzip"                            # urllib can't decode br/zstd
    if req["cookies"]:
        h["Cookie"] = "; ".join(f"{k}={v}" for k, v in req["cookies"])
    data = req["body"].encode() if req["body"] is not None else None
    r = urllib.request.Request(req["url"], data=data, headers=h, method=req["method"])
    try:
        with urllib.request.urlopen(r, timeout=25) as resp:
            status, raw, enc = resp.status, resp.read(), resp.headers.get("Content-Encoding", "")
    except urllib.error.HTTPError as e:
        status, raw, enc = e.code, e.read(), e.headers.get("Content-Encoding", "")
    if "gzip" in enc:
        raw = gzip.decompress(raw)
    return status, raw.decode("utf-8", "replace")


def send_curl(req):
    q = lambda s: s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    cfg = [f'url = "{q(req["url"])}"', f'request = "{req["method"]}"', "silent", "compressed",
           'write-out = "\\n%{http_code}"', "max-time = 25"]
    cfg += [f'header = "{q(k + ": " + v)}"' for k, v in req["headers"]]
    if req["cookies"]:
        cfg.append(f'header = "{q("Cookie: " + "; ".join(f"{k}={v}" for k, v in req["cookies"]))}"')
    if req["body"] is not None:
        cfg.append(f'data-raw = "{q(req["body"])}"')
    p = subprocess.run(["curl", "-K", "-"], input="\n".join(cfg), capture_output=True, text=True, timeout=40)
    raw, _, code = p.stdout.rpartition("\n")
    if not code.strip().isdigit() or code.strip() == "000":
        raise OSError(f"curl exit {p.returncode}")
    return int(code), raw


# ---------- read the response ----------
def _find_layout(j):
    stack = [j]
    while stack:
        x = stack.pop()
        if isinstance(x, dict):
            if isinstance(x.get("layout"), list):
                return x["layout"]
            stack += list(x.values())
        elif isinstance(x, list):
            stack += x
    return None


def _is_searched_widget(w):
    vals = list(w.values()) if isinstance(w, dict) else []
    vals += [v2 for v in vals if isinstance(v, dict) for v2 in v.values()]
    return any(isinstance(v, str) and v.startswith("SEARCHED_PRODUCTS") for v in vals)


def _collect(node, out):
    if isinstance(node, dict):
        p = node.get("product")
        if isinstance(p, dict) and "name" in p:
            var = node.get("productVariant") if isinstance(node.get("productVariant"), dict) else {}
            pid = var.get("id") or p.get("id") or f'{p.get("brand", "")}|{p.get("name")}'
            out.append((str(pid), str(p.get("name", ""))))
        for k, v in node.items():
            if k != "product":
                _collect(v, out)
    elif isinstance(node, list):
        for v in node:
            _collect(v, out)


def analyse(status, raw):
    res = {"status": status, "ids": [], "names": [], "structure": "not json"}
    low = raw[:3000].lower()
    res["bot"] = any(w in low for w in BOT_WORDS) and not raw.lstrip().startswith("{")
    try:
        j = json.loads(raw)
    except ValueError:
        res["snippet"] = raw[:200]
        return res
    layout = _find_layout(j)
    widgets = [w for w in (layout or []) if _is_searched_widget(w)]
    found = []
    if widgets:
        _collect(widgets, found)
        res["structure"] = f"{len(widgets)} SEARCHED_PRODUCTS widgets"
    else:
        _collect(j, found)
        res["structure"] = "no SEARCHED_PRODUCTS widgets; counted every product in the response"
    res["ids"] = [f[0] for f in found]
    res["names"] = [f[1] for f in found]
    if not 200 <= status < 300 or not found:
        res["snippet"] = raw[:200]
    return res


def overlap(a, b):
    A, B = set(a), set(b)
    return len(A & B) / len(A | B) if A | B else 1.0


# ---------- the experiment ----------
class Runner:
    def __init__(self, req, client, delay):
        self.req, self.delay, self.secrets = req, delay, secrets_of(req)
        self.send = send_curl if client == "curl" else send_python
        self.base, self.threshold, self.rows, self.n, self.done, self.pause = None, 0.9, [], 0, {}, 30

    def fire(self, req):
        if self.n:
            time.sleep(self.delay + random.random())
        self.n += 1
        t0 = time.monotonic()
        try:
            status, raw = self.send(req)
        except Exception as e:                               # network error, timeout
            return {"status": None, "error": type(e).__name__, "ids": [], "names": [], "ms": 0}
        res = analyse(status, raw)
        res["ms"] = int((time.monotonic() - t0) * 1000)
        return res

    def verdict(self, r):
        if r["status"] is None:
            return "ERROR", r.get("error", "")
        n = len(r["ids"])
        if r.get("bot"):
            return "BLOCKED", f"HTTP {r['status']}, bot-check page"
        if not 200 <= r["status"] < 300:
            return "FAIL", f"HTTP {r['status']}"
        if n == 0:
            return "FAIL-SOFT", f"HTTP {r['status']} but 0 products"
        ov = overlap(r["ids"], self.base["ids"]) if self.base else 1.0
        d = f"HTTP {r['status']}, {n} products, {ov:.0%} same as baseline"
        return ("SAME" if ov >= self.threshold else "CHANGED"), d

    def test(self, label, req, note=""):
        if label in self.done:                               # same experiment already run
            return self.done[label]
        r = self.fire(req)
        v, d = self.verdict(r)
        control = ""
        if v in FAILS and self.base is not None:
            c = self.fire(self.req)                          # control: does the unchanged request fail too?
            cv, cd = self.verdict(c)
            control = cv
            if cv in FAILS:
                v, d = "INCONCLUSIVE", f"{d}; unchanged request also failed ({cd}). Pausing {self.pause}s"
            else:
                d += "; unchanged request still works"
        print(f"  {label:<44} {v:<12} {d}{('  ' + note) if note else ''}", flush=True)
        if v in FAILS + ("INCONCLUSIVE",) and r.get("snippet"):
            print(f"  {'':<44} {'':<12} server said: {mask(r['snippet'], self.secrets)!r}", flush=True)
        if v == "INCONCLUSIVE":
            time.sleep(self.pause)
        self.rows.append({"test": label, "verdict": v, "status": r["status"], "products": len(r["ids"]),
                          "overlap": round(overlap(r["ids"], self.base["ids"]), 3) if self.base else None,
                          "control": control or None, "ms": r.get("ms"), "at": time.strftime("%H:%M:%S")})
        self.done[label] = (v, r)
        return v, r


def variant(req, drop_headers=(), set_headers=None, drop_cookies=(), keep_cookies=None, body=None):
    new = dict(req)
    low = {h.lower() for h in drop_headers}
    new["headers"] = [(k, (set_headers or {}).get(k, v)) for k, v in req["headers"] if k.lower() not in low]
    cookies = [c for c in req["cookies"] if c[0] not in drop_cookies]
    new["cookies"] = [c for c in cookies if keep_cookies is None or c[0] in keep_cookies]
    if body is not None:
        new["body"] = body
    return new


def corrupt(v):
    if not v:
        return "x"
    last = v[-1]
    pool = "0123456789abcdef" if last.lower() in "0123456789abcdef" else "abcdefghijklmnopqrstuvwxyz"
    return v[:-1] + next(c for c in pool if c != last.lower())


def fresh_like(v):
    if re.fullmatch(r"[0-9a-fA-F-]{36}", v or ""):
        return str(uuid.uuid4())
    return "".join(random.choice("0123456789abcdef") for _ in range(max(len(v or ""), 16)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("curl_file")
    ap.add_argument("--delay", type=float, default=3.0)
    ap.add_argument("--client", choices=["python", "curl"], default="python")
    ap.add_argument("--baseline", action="store_true", help="send the request once and stop")
    ap.add_argument("--only", default="", help="comma-separated header/cookie names to retest; 'cookies' = all cookies")
    a = ap.parse_args()

    req = parse_curl(a.curl_file)
    age = (time.time() - os.path.getmtime(a.curl_file)) / 60
    hnames = [k for k, _ in req["headers"]]
    cnames = [k for k, _ in req["cookies"]]
    only = {x.strip() for x in a.only.split(",") if x.strip()}
    want = lambda name: not only or name in only
    out = os.path.join(os.path.dirname(os.path.abspath(a.curl_file)), "replay_results.json")
    prev = {}
    if only and os.path.exists(out):
        prev = {row["test"]: row for row in json.load(open(out)).get("tests", [])}

    print(f"{req['method']} {req['url'].split('?')[0]}")
    print(f"capture saved {age:.0f} min ago | client: {a.client} | {len(hnames)} headers, {len(cnames)} cookies")
    for line in jwt_lifetimes(req):
        print(f"  {line}")
    print(f"headers: {hnames}")
    print(f"cookies: {cnames}\n")

    R = Runner(req, a.client, a.delay)
    v, b1 = R.test("baseline (unchanged)", req)
    if v != "SAME":
        if a.client == "python":
            print("\nBaseline failed with Python's client. Trying the same request with curl...")
            R.send = send_curl
            v2, _ = R.test("baseline via curl", req)
            if v2 == "SAME":
                print("curl works but Python doesn't: the server is checking the client itself (TLS/HTTP2 "
                      "fingerprint, header order). Rerun with --client curl; the crawler will need a "
                      "browser-like HTTP client.")
        print("\nStopping: the unchanged request doesn't work, so other tests would mean nothing. If it "
              "worked in the browser a minute ago, the capture has expired: copy a fresh cURL and rerun.")
        return
    R.base = b1
    print(f"  {'':<44} {'':<12} response: {b1['structure']}")
    if a.baseline:
        print(f"\nCapture is still valid after {age:.0f} min.")
        return

    _, b2 = R.test("baseline again (natural variation)", req)
    bb = overlap(b1["ids"], b2["ids"])
    R.threshold = max(0.5, bb * 0.9)
    print(f"  {'':<44} {'':<12} two identical requests overlap {bb:.0%}; 'SAME' below means >= {R.threshold:.0%}\n")

    hdr = dict(req["headers"])
    groups = {g: [h for h in hnames if re.search(p, h, re.I)] for g, p in GROUPS.items()}
    sig = groups["signature"]

    if not only or set(sig) & only:
        print("Signature")
        if not sig:
            print("  (no header with 'sign' in its name)")
        for h in sig:
            R.test(f"remove {h}", variant(req, drop_headers=[h]))
            R.test(f"corrupt one character of {h}", variant(req, set_headers={h: corrupt(hdr[h])}))
        try:
            body = json.loads(req["body"] or "")
        except ValueError:
            body = None
        if isinstance(body, dict) and isinstance(body.get("query"), str):
            newq = "peanut butter" if "peanut" not in body["query"].lower() else "dark chocolate"
            v, r = R.test("different query, old signature", variant(req, body=json.dumps({**body, "query": newq})))
            hits = sum(newq.split()[0] in n.lower() for n in r["names"])
            if r["names"]:
                print(f"  {'':<44} {'':<12} {hits}/{len(r['names'])} product names contain '{newq.split()[0]}'")
            works = v in ("SAME", "CHANGED") and hits
            R.rows[-1]["verdict"] = "WORKS" if works else v
            for key in [k for k in body if re.search(r"session", k, re.I) and isinstance(body[k], str)]:
                if sig and not works:
                    print(f"  {'new random body.' + key:<44} {'SKIPPED':<12} the signature covers the body; can't test this field alone")
                    continue
                R.test(f"new random body.{key}", variant(req, body=json.dumps({**body, key: fresh_like(body[key])})))
        else:
            print("  (body isn't JSON with a 'query' field; skipped the body-binding test)")

    if any(want(h) for h in groups["request id"]):
        print("\nRequest id")
        for h in groups["request id"]:
            if want(h):
                R.test(f"remove {h}", variant(req, drop_headers=[h]))
                R.test(f"fresh random {h}", variant(req, set_headers={h: fresh_like(hdr[h])}))

    print("\nOne header removed at a time")
    for h in hnames:
        if h in sig or not want(h):
            continue
        if h.lower() == "accept-encoding" and a.client == "python":
            continue
        note = "(urllib sends its own UA)" if h.lower() == "user-agent" and a.client == "python" else ""
        R.test(f"remove {h}", variant(req, drop_headers=[h]), note)

    print("\nRelated headers removed together (one of a group can stand in for the others)")
    for g, members in groups.items():
        if len(members) >= 2 and any(want(m) for m in members):
            R.test(f"remove all '{g}' headers ({len(members)})", variant(req, drop_headers=members))

    if cnames and (not only or "cookies" in only or set(cnames) & only):
        print("\nCookies")
        if not only or "cookies" in only:
            R.test("remove all cookies", variant(req, keep_cookies=[]))
        for c in cnames:
            if not only or "cookies" in only or c in only:
                R.test(f"remove cookie {c}", variant(req, drop_cookies=[c]))

    # ---- combine this run with earlier runs (this run wins) ----
    rows = {**prev, **{row["test"]: row for row in R.rows}}
    vd = lambda label: rows.get(label, {}).get("verdict")
    needed = [h for h in hnames if vd(f"remove {h}") in FAILS]
    safe = [h for h in hnames if vd(f"remove {h}") == "SAME"]
    unknown = [h for h in hnames if h not in needed and h not in safe and not (h.lower() == "accept-encoding" and a.client == "python")]
    group_needs = {g: m for g, m in groups.items()
                   if len(m) >= 2 and vd(f"remove all '{g}' headers ({len(m)})") in FAILS + ("CHANGED",)}
    in_needed_group = {h for m in group_needs.values() for h in m}
    drop_h = [h for h in safe if h not in in_needed_group]
    all_cookies_safe = vd("remove all cookies") == "SAME"
    c_needed = [c for c in cnames if vd(f"remove cookie {c}") in FAILS]
    c_safe = cnames if all_cookies_safe else [c for c in cnames if vd(f"remove cookie {c}") == "SAME"]
    c_unknown = [c for c in cnames if c not in c_needed and c not in c_safe]

    print("\nMinimal request (drops only what tested SAFE; keeps anything unknown)")
    vmin, _ = R.test(f"{len(hnames) - len(drop_h)} headers + {len(cnames) - len(c_safe)} cookies",
                     variant(req, drop_headers=drop_h, drop_cookies=c_safe))

    print("\nSummary" + (" (this run combined with earlier results)" if prev else ""))
    if sig:
        bad = [vd(f"remove {h}") for h in sig] + [vd(f"corrupt one character of {h}") for h in sig]
        if any(b in FAILS for b in bad):
            nq = vd("different query, old signature")
            print("  signature: ENFORCED; a captured signature " + ("still works for another query (not tied to the body)"
                  if nq == "WORKS" else "fails for another query (covers the body)"))
        elif all(b == "SAME" for b in bad):
            nq = vd("different query, old signature")
            print("  signature: NOT enforced (removed or corrupted, same results)"
                  + ("; a different query also works" if nq == "WORKS" else ""))
        else:
            print("  signature: inconclusive, rerun these tests")
    print(f"  required headers: {needed or 'none on their own'}")
    for g, m in group_needs.items():
        if not set(m) & set(needed):                         # otherwise the members are already listed above
            print(f"  required as a group ('{g}'): at least one of {m}")
    print(f"  safe to drop: {drop_h}")
    print(f"  not yet known (untested or inconclusive): {unknown or 'none'}")
    print(f"  required cookies: {c_needed or 'none'} | safe to drop: {c_safe or 'none'} | unknown: {c_unknown or 'none'}")
    print(f"  minimal request works: {'yes' if vmin == 'SAME' else 'NO (' + vmin + ')'}")
    print(f"  capture age at start: {age:.0f} min, {R.n} requests sent this run")

    with open(out, "w") as f:
        json.dump({"endpoint": req["url"].split("?")[0], "client": a.client,
                   "header_names": hnames, "cookie_names": cnames,
                   "required_headers": needed, "required_groups": group_needs, "safe_to_drop": drop_h,
                   "unknown_headers": unknown, "required_cookies": c_needed, "safe_cookies": c_safe,
                   "unknown_cookies": c_unknown, "minimal_request_works": vmin == "SAME",
                   "tests": list(rows.values())}, f, indent=1)
    print(f"\nSaved names and outcomes (no values) to {out}")


if __name__ == "__main__":
    main()
