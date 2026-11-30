"""Raw responses on disk: one JSON file per request, keyed by run/address/keyword/page.

Each file is {"meta": {...what was asked, when, how it went...}, "response": <redacted JSON>}.
A file whose meta.accepted is true is never fetched again, which makes a stopped run resumable.
"""
import json, os, re
from . import config


def slug(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def path_for(root, run_id, address_slug, keyword=None, page=None):
    if keyword is None:
        return os.path.join(root, run_id, address_slug, "get_page.json")
    return os.path.join(root, run_id, address_slug, slug(keyword), f"p{page}.json")


def redact(x):
    if isinstance(x, dict):
        return {k: redact(v) for k, v in x.items() if k not in config.REDACT_KEYS}
    if isinstance(x, list):
        return [redact(v) for v in x]
    return x


def save(path, meta, response):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"meta": meta, "response": redact(response)}, f, ensure_ascii=False)
    os.replace(tmp, path)          # atomic: a killed run never leaves a half-written file


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None
