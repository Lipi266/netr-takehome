# Netr take-home

Python 3.10+. Everything runs on the standard library except the Anthropic ask-box provider (`pip install anthropic`).

## Part 1: Zepto search crawl

Deliverable: `part1_zepto/out/zepto_search_run1.csv`. `zepto_search_run2.csv` is a second crawl ~38 minutes
later, used only to check run 1.

```bash
cd part1_zepto
# 1. Log in on zepto.com, set any address, search anything. DevTools > Network > the POST .../api/v3/search
#    request > Copy as cURL, saved to session/search.curl (gitignored: it holds your session tokens).
python3 crawl.py --session session/search.curl --run-id run1      # 3 addresses x 10 keywords x up to 3 pages
python3 write_csv.py --run-id run1                                # -> out/zepto_search_run1.csv + checks report
python3 part1_numbers.py --runs run1 run2 --brand Amul            # stability and shelf numbers for the write-up
python3 make_samples.py --run-id run1                             # raw response samples, account fields removed
```

Recon scripts (need `recon/search.curl` / `recon/location.curl`, gitignored):
`python3 recon/replay_test.py recon/search.curl` (which headers/cookies are required, is the signature enforced) and
`python3 recon/location_test.py recon/location.curl recon/search.curl` (address -> store -> search).

## Part 2: QuickShelf pipeline for Peakfuel

```bash
python3 quickshelf_mock.py                 # terminal 1: the mock, http://127.0.0.1:8765

cd part2_quickshelf                        # terminal 2
python3 crawl.py                           # crawl -> parse -> data checks -> metrics (~14 min)
                                           # Ctrl+C or kill -9 at any time; run it again to carry on
python3 crawl.py --status                  # what's measured, what isn't, and why
python3 serve.py                           # the morning page: http://127.0.0.1:8000
```

**Ask-box** (on the page, or `/ask?q=...`). Set one provider before starting `serve.py`:

```bash
# Anthropic (default provider)
pip install anthropic
export ANTHROPIC_API_KEY=...               # QS_MODEL optional, default claude-opus-5-5

# or any OpenAI-compatible API (no install needed), e.g. Venice
export QS_PROVIDER=openai QS_BASE_URL=https://api.venice.ai/api/v1 QS_API_KEY=... QS_MODEL=zai-org-glm-5-2 QS_EFFORT=high
```

How it was tested: the live eval ran on GLM 5.2 (`zai-org-glm-5-2`) via Venice. The Anthropic path has only been
tested against a scripted fake model (`tests/test_ask_loop.py`), so it sends only the basic request fields; if a call
fails, the ask-box shows a plain message instead of an error page. Without any key the page works and the ask-box
says what to set.

**Tests and checks**

```bash
python3 tests/kill_restart.py                  # stops the crawler at random times (Ctrl+C and kill -9), restarts, checks nothing lost or duplicated
python3 tests/ground_truth.py                  # every stored row vs the mock's own serp() (test-only; the pipeline never reads the mock)
python3 tests/test_ask_loop.py                 # the ask loop, both providers, with a fake model (no key)
python3 tests/eval_askbox.py --tools-only      # ask-box tools vs independent plain SQL (no key)
python3 tests/eval_askbox.py --self-test       # the graders against hand-written and real answers (no key)
python3 tests/eval_askbox.py --set all         # the 15 + 5 held-out questions against the model (needs a key)
python3 tests/eval_askbox.py --regrade FILE    # re-score saved answers with the current graders (no model call)
python3 checks.py                              # re-run the data checks on what's stored
python3 brief.py [--day 2026-11-11] [--brand Brawn]   # the morning brief as text
```

## File map

```text
README.md                    this file
BACKGROUND.md                (from Netr) how a brand manager reads this data
QUICKSHELF_API.md            (from Netr) the mock's API
quickshelf_mock.py           (from Netr) the mock platform

part1_zepto/                 Part 1
  crawl.py                   fetch + save raw responses; checks each page before accepting it; resumable
  parse_run.py               raw -> rows, with the parser's checks printed
  write_csv.py               rows -> out/zepto_search_<run>.csv (+ _checks.txt)
  part1_numbers.py           numbers for the write-up (stability run1 vs run2, shelf, Amul)
  make_samples.py            copies a few raw responses to samples/, account fields removed
  zepto/                     config (addresses, keywords), session from cURL, HTTP client, stores, parser
  out/                       the CSVs, check reports, part1_numbers.txt
  samples/                   4 raw responses (get_page + 3 search pages)

recon/                       Part 1 API recon: which headers matter, signature test, address -> store test
  replay_results*.json       header/cookie names and outcomes only (no values)

part2_quickshelf/            Part 2
  crawl.py                   CLI: crawl, then parse, checks, metrics; --status
  checks.py                  CLI: data checks
  serve.py                   the morning page + /ask
  brief.py                   the morning brief as text
  qs/config.py               every setting and threshold, with the reason next to it
  qs/client.py               HTTP client, shared rate limiter
  qs/validate.py             the per-response contract checks
  qs/crawler.py              discovery, the crawl ledger, retries, resume
  qs/db.py                   SQLite schema: raw responses / ledger / parsed, kept apart
  qs/parse.py                parsed rows, rebuilt from accepted raw responses only
  qs/checks.py               cross-response data checks, trust gate, stockouts
  qs/metrics.py              every number the page and ask-box show
  qs/morning.py              the page's data + the rules-based headline
  qs/page.py                 HTML (phone-first), SVG charts, answer page
  qs/tools.py                the ask-box's tools (thin wrappers over metrics)
  qs/ask.py                  the ask loop: tools only, trace, no-tool answers discarded
  qs/providers.py            Anthropic and OpenAI-compatible adapters
  tests/                     kill/restart, ground truth, ask loop, eval
  eval_results/              every eval run's answers + traces (see below)
  requirements.txt           anthropic (Anthropic ask-box only)
  data/                      (gitignored) SQLite database, logs
```

`part2_quickshelf/eval_results/`, all re-scored with the final graders (`--regrade`):

| File | Questions | Score |
|---|---|---|
| `main_1_before_fixes__q1_lost.jsonl` | 15 (Q1's answer lost to an overwritten file) | 12/14 answered |
| `main_2_after_prompt_fix.jsonl` | 15 | 15/15 |
| `main_3_after_all_fixes.jsonl` | 15 | 15/15 |
| `holdout_1_before_fixes.jsonl` | 5 held-out | 3/5 |
| `holdout_2_after_fixes.jsonl` | the same 5, after fixes they prompted (no longer held-out) | 5/5 |
