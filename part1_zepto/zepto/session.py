"""The login session, read from a cURL command copied from Chrome DevTools just before a run.

Only the session parts are taken from the capture (cookies, device/session ids, app version,
...). Store headers are rebuilt per address, request ids are regenerated per request, and the
request signature is dropped (recon showed it is not enforced). Values are never printed.
"""
import base64, json, re, shlex, time
from . import config


def _ansi_c(s):
    simple = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "'": "'", '"': '"'}
    def rep(m):
        e = m.group(1)
        if e in simple:
            return simple[e]
        if e[0] in "xuU":
            return chr(int(e[1:], 16))
        return "\\" + e
    return re.sub(r"\\(u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|x[0-9a-fA-F]{1,2}|.)", rep, s, flags=re.S)


def parse_curl(path):
    src = open(path, encoding="utf-8").read()
    src = re.sub(r"\\\r?\n", " ", src)
    src = re.sub(r"\$'((?:[^'\\]|\\.)*)'", lambda m: shlex.quote(_ansi_c(m.group(1))), src, flags=re.S)
    t = shlex.split(src)
    if not t or t[0] != "curl":
        raise SystemExit(f"{path} is not a cURL command. In DevTools: right-click the search request > Copy > Copy as cURL.")
    url, headers, cookies, body, i = None, [], [], None, 1
    while i < len(t):
        a, nxt = t[i], (t[i + 1] if i + 1 < len(t) else "")
        if a in ("-H", "--header"):
            name, _, val = nxt.partition(":")
            name, val = name.strip(), val.strip()
            if name.lower() == "cookie":
                cookies += [tuple(p.strip().split("=", 1)) for p in val.split(";") if "=" in p]
            elif name and not name.startswith(":"):
                headers.append((name, val))
            i += 2
        elif a in ("-b", "--cookie"):
            cookies += [tuple(p.strip().split("=", 1)) for p in nxt.split(";") if "=" in p]; i += 2
        elif a in ("-d", "--data", "--data-raw", "--data-binary"):
            body = nxt; i += 2
        elif a in ("-X", "--request", "-A", "--user-agent", "-e", "--referer", "--url"):
            if a in ("-A", "--user-agent"):
                headers.append(("user-agent", nxt))
            elif a in ("-e", "--referer"):
                headers.append(("referer", nxt))
            elif a == "--url":
                url = nxt
            i += 2
        elif a.startswith("-"):
            i += 1
        else:
            url = url or a; i += 1
    return url, headers, cookies, body


class Session:
    def __init__(self, path):
        url, headers, cookies, body = parse_curl(path)
        if not url or config.SEARCH_PATH not in url:
            raise SystemExit(f"{path} is not the search request (expected {config.SEARCH_PATH}). "
                             "Copy the POST .../api/v3/search request as cURL.")
        skip = set(config.STORE_HEADERS) | set(config.PER_REQUEST_ID_HEADERS) | set(config.DROP_HEADERS)
        self.headers = [(k, v) for k, v in headers if k.lower() not in skip and k.lower() != "accept-encoding"]
        self.id_header_names = [k for k, _ in headers if k.lower() in config.PER_REQUEST_ID_HEADERS]
        self.cookie_header = "; ".join(f"{k}={v}" for k, v in cookies)
        self.cookies = dict(cookies)
        self.header_names = [k for k, _ in self.headers]
        missing = [h for h in ("appversion", "device_id", "deviceid", "session_id", "sessionid", "x-without-bearer")
                   if h not in {k.lower() for k in self.header_names}]
        if missing or "accessToken" not in self.cookies:
            raise SystemExit(f"Capture is missing {missing + ([] if 'accessToken' in self.cookies else ['accessToken cookie'])}; "
                             "copy a fresh cURL of the search request while logged in.")

    def token_minutes_left(self):
        """Minutes until the accessToken JWT expires (None if it isn't a readable JWT)."""
        parts = self.cookies.get("accessToken", "").split(".")
        if len(parts) != 3:
            return None
        try:
            payload = json.loads(base64.urlsafe_b64decode(parts[1] + "=" * (-len(parts[1]) % 4)))
            return (payload["exp"] - time.time()) / 60
        except (ValueError, KeyError):
            return None
