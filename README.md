# Netr take-home

- **Part 1:** Zepto search results for 3 Bengaluru addresses × 10 keywords, pulled from Zepto's API.
- **Part 2:** the QuickShelf pipeline for Peakfuel: crawler → SQLite → data checks → morning page → ask-box.

Needs Python 3.10+. No installs, except `pip install anthropic` if you use an Anthropic key.

## Run Part 2

Three terminals, from the repo root:

```bash
# 1. the mock platform
python3 quickshelf_mock.py
```

```bash
# 2. the crawler (about 14 minutes). Stop it any time with Ctrl+C or kill -9; run it again to carry on.
cd part2_quickshelf
python3 crawl.py
```

```bash
# 3. the morning page, http://127.0.0.1:8000 (set an API key first, see below)
cd part2_quickshelf
python3 serve.py
```

The page shows the last finished crawl; before the first one finishes it says "No data yet".
`python3 crawl.py --status` shows what's measured so far and why anything isn't.

### API key for the ask-box

The key is read from environment variables, so set it in terminal 3 before `python3 serve.py`. When the server
starts it prints `Ask-box: on (...)`, or what's missing.

| | Provider and model | Set this |
|---|---|---|
| **Tested with (recommended)** | Venice, GLM 5.2. The full eval ran on it | `export QS_PROVIDER=openai QS_BASE_URL=https://api.venice.ai/api/v1 QS_API_KEY=<your Venice key> QS_MODEL=zai-org-glm-5-2 QS_EFFORT=high` |
| **Also works** | Anthropic (default model `claude-opus-5-5`). Tested only with a fake model | `pip install anthropic` then `export ANTHROPIC_API_KEY=<your key>` (optional: `QS_MODEL=...`) |
| **Also works** | Any other OpenAI-compatible API | Same as Venice, with that API's `QS_BASE_URL` and `QS_MODEL` |

Without a key the rest of the page still works, and the ask-box says what to set.

## Run Part 1 (needs your own Zepto login)

The deliverable is already in the repo: `part1_zepto/out/zepto_search_run1.csv`. `zepto_search_run2.csv` is a second
crawl 38 minutes later, used only to check run 1. To crawl again:

```bash
cd part1_zepto
# Log in on zepto.com, search anything. DevTools > Network > the POST .../api/v3/search request > Copy as cURL,
# saved to session/search.curl (gitignored: it holds your login token).
python3 crawl.py --session session/search.curl --run-id run1      # 3 addresses x 10 keywords x up to 3 pages
python3 write_csv.py --run-id run1                                # -> out/zepto_search_run1.csv + checks report
python3 part1_numbers.py --runs run1 run2 --brand Amul            # the numbers in WRITEUP.md
python3 make_samples.py --run-id run1                             # raw response samples, account fields removed
```

The API recon scripts run from the repo root and need their own gitignored captures: `python3 recon/replay_test.py
recon/search.curl` (which headers matter) and `python3 recon/location_test.py recon/location.curl recon/search.curl`.

## Tests

From `part2_quickshelf/`. The first two need the mock running; the rest need no key unless marked.

```bash
python3 tests/kill_restart.py                  # stops the crawler at random times (Ctrl+C and kill -9), checks nothing lost or duplicated
python3 tests/ground_truth.py                  # every stored row vs the mock's own serp() (test-only; the pipeline never reads the mock)
python3 tests/test_ask_loop.py                 # the ask loop, both providers, with a fake model
python3 tests/eval_askbox.py --tools-only      # ask-box tools vs independent plain SQL
python3 tests/eval_askbox.py --self-test       # the graders against known good and bad answers
python3 tests/eval_askbox.py --set all         # the 15 + 5 held-out questions against the model (needs a key)
python3 tests/eval_askbox.py --regrade FILE    # re-score saved answers without calling the model
python3 brief.py [--day 2026-11-11] [--brand Brawn]   # the morning brief as plain text
```

If the mock runs somewhere other than `http://127.0.0.1:8765`, set `QS_MOCK_URL`.

## Where to find what

| The brief asks for | Where it is |
|---|---|
| Part 1 CSV | [`part1_zepto/out/zepto_search_run1.csv`](part1_zepto/out/zepto_search_run1.csv) (the 11 columns first, extra columns below) |
| Part 1 code | [`part1_zepto/`](part1_zepto/) (crawler, parser, CSV writer) and [`recon/`](recon/) (API recon) |
| Part 1 raw responses | [`part1_zepto/samples/`](part1_zepto/samples/) (account fields removed) |
| Part 1 half page | [`part1_zepto/WRITEUP.md`](part1_zepto/WRITEUP.md) |
| Part 2 crawler, storage, checks, page, ask-box | [`part2_quickshelf/`](part2_quickshelf/), run with the commands above |
| How the ask-box answers are checked | [`part2_quickshelf/tests/eval_askbox.py`](part2_quickshelf/tests/eval_askbox.py) and [`part2_quickshelf/eval_results/`](part2_quickshelf/eval_results/) |
| Choices, what was left out, scaling, disagreements with the AI | [Write-up](#write-up), below |
| AI chat logs | [`ai_logs/`](ai_logs/) |

```text
README.md                    this file
BACKGROUND.md                (from Netr) how a brand manager reads this data
QUICKSHELF_API.md            (from Netr) the mock's API
quickshelf_mock.py           (from Netr) the mock platform
ai_logs/                     the AI chat logs (exports)

part1_zepto/                 Part 1
  WRITEUP.md                 the half-page: how the data was collected and checked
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
  checks.py                  CLI: re-parse + data checks + metrics
  serve.py                   the morning page, /ask (answer page) and /ask.json (the dashboard's ask-box)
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
  qs/page.py                 the dashboard (dark, offline, works on a phone): ask-box, charts, competitors, sortable grid
  qs/tools.py                the ask-box's tools (thin wrappers over metrics)
  qs/ask.py                  the ask loop: tools only, trace, no-tool answers discarded
  qs/providers.py            Anthropic and OpenAI-compatible adapters
  tests/                     kill/restart, ground truth, ask loop, eval
  eval_results/              every eval run's answers + traces
  requirements.txt           anthropic (Anthropic ask-box only)
  data/                      (gitignored) SQLite database, logs
```

### Part 1 CSV columns beyond the brief's 11

The first 11 columns are the brief's, in its order. The rest:

| Column | What it is |
|---|---|
| `run_id` | Which crawl the row is from (`run1` is the deliverable, `run2` the check) |
| `page` | API page (1-3) the row came from |
| `placement` | `grid` (ranked results), `sponsored_brand_carousel`, `out_of_stock_block`, `select_picks_carousel` |
| `result_section` | Grid only: `results`, `similar_products` or `more_to_explore`. Zepto keeps numbering the grid after real matches run out; 205 of 2,682 grid rows in run 1 aren't matches |
| `placement_rank` | Place inside its carousel or block, for non-grid rows (their `position` is blank, so they never look like grid slots) |
| `widget_name` | Zepto's widget name, e.g. `PCA_SPONSORED_BRANDS` (top carousel) vs `PCA_SPONSORED_BRANDS_ADS_L2` (mid-page) |
| `carousel_sponsor` | The brand in a carousel's "Sponsored by …" line |
| `ad_type` | `CPC` (grid ads) or `CPM` (brand carousels); blank for organic rows or a card with no ad tag |
| `advertiser_id` | The field after CPC/CPM in Zepto's ad tag. An ad account, usually but not always the product's brand |
| `advertiser_is_product_brand` | `no` on 118 of 1,101 CPC ads in run 1: one account advertises for 7 unrelated brands |
| `brand_id` | Zepto's brand id for the product |
| `organic_rank` | Rank among organic, real-match grid slots only |
| `other_positions` | Other grid slots the same product holds in the same search (usually one ad slot + one organic slot) |
| `mrp` | MRP in ₹ (`price` is the selling price) |
| `pack_size` | Pack size as Zepto shows it |
| `store_role` | Whether the product came from the location's `primary`, `secondary` or `tertiary` store |
| `primary_store_id` | The location's primary store (`store_id` is the product's own store) |
| `product_id`, `variant_id` | Zepto's ids |
| `zepto_position` | Zepto's own `item.position` + 1; equals `position` on every grid row (a check) |
| `zepto_organic_rank` | Zepto's own organic `index` + 1 |
| `rank_before_boost`, `rank_after_boost` | Zepto's "previously bought" personalisation, before and after. Page-1 organic items only; moved 0 of 486 in run 1 |
| `lat`, `lng` | The coordinates used for the address (OpenStreetMap, checked against the PIN code) |

## Write-up

### At a glance

- **Part 1, Zepto.** Zepto's search API is called directly (no browser): 3 Bengaluru addresses × 10 keywords × up to 3
  pages. Two clean runs 38 minutes apart (13:52 and 14:30 IST), each 90/90 pages accepted, 0 retries, 0 rate limits.
  CSV: [`part1_zepto/out/zepto_search_run1.csv`](part1_zepto/out/zepto_search_run1.csv) (3,098 rows). Write-up:
  [`part1_zepto/WRITEUP.md`](part1_zepto/WRITEUP.md).
- **Part 2, QuickShelf for Peakfuel.** Crawler → SQLite → data checks → morning page → ask-box. Stop the crawler at any
  moment with Ctrl+C or `kill -9`: a restart is crawling again in ~0.2 s, and the result matches an uninterrupted crawl
  and the mock's own ground truth row for row (39,496 rows). Anything not measured shows as "not measured" with the
  reason, never as 0. Ask-box held-out score: **3/5 before fixes**. One failure exposed a real bug in our own pipeline
  (tools and page showed organic + sponsored combined); the other was the model ignoring a tool's note.
- **AI chat logs:** [`ai_logs/`](ai_logs/).

### Main choices and why

**Part 1: Zepto** (the full story is in [`part1_zepto/WRITEUP.md`](part1_zepto/WRITEUP.md))

- **I called Zepto's API directly instead of driving a browser.** It's faster, and the API gives me things the screen doesn't, like the ad tag and the store each product came from. I send all four stores for a location (primary, secondary, two tertiary), the same way the website does.
- **I found the required headers by removing them one at a time**, and re-sent the untouched request after each failure to make sure it was the header and not something else. The signature turned out not to be checked. If it had been, I'd have reported it as a limit rather than tried to reverse-engineer Zepto's signing code.
- **`position` counts grid cards only, ads included, across pages**, and it matches Zepto's own `item.position` on every row. Carousels and the out-of-stock block get a blank position and their own `placement_rank`, so they never look like grid slots.
- **I added the out-of-stock block to the CSV.** Zepto never shows out-of-stock products in the grid, so without it `in_stock` would just say "yes" on every row.
- **I measured personalisation instead of guessing.** Search needs a login, so results could depend on my order history. The "previously bought" boost moved 0 of 486 page-1 items.
- **Amul is my brand** because it shows up in the most keywords. I match it by brand ID, after first listing every brand name with "Amul" in it, so sub-brands aren't missed.

**Part 2: QuickShelf**

- **Python and SQLite, standard library only**, so you don't have to install anything to run it. SQLite's WAL mode lets the page read while the crawler is still writing.
- **Raw data, the crawl log and parsed rows are kept separate.** Raw responses are only ever added to. The crawl log says, for each page, whether it was accepted or why it wasn't. Parsed rows are rebuilt only from accepted responses, so a bad response can never sneak into the numbers.
- **Nothing is trusted until it's checked.** Every response has to have its fields, echo back what I asked for, add up (page numbers, positions, totals) and agree with the catalogue. A `200` with no `total` is a failure, not an empty page.
- **Retries:** if a page fails with the same error 4 times in a row, I stop and mark it "not measured" with the reason. This works for any kind of outage without knowing about it in advance. With 3, about one page every two crawls was lost to plain bad luck; with 4 it's about one in 70.
- **You can kill it whenever you like.** After Ctrl+C or `kill -9`, a restart is crawling again in about 0.2 s. After random kills, the data matches an uninterrupted crawl row for row, and matches the mock's own `serp()` for all 39,496 rows.
- **Checks across responses** catch a store that is really another store (identical results, counted once), a store returning the wrong store's data, prices above MRP, and changes in the ad pattern. These are learned from the data, not hardcoded to this mock.
- **The main number is first-screen share** (positions 1–8), weighted by how often each keyword is searched, with each physical store counted once. **Organic and sponsored are never added together.** Organic is what Peakfuel has earned; sponsored stops the day the ads stop.
- **If less than 90% of a city-day's first screens were measured, it shows "not measured" with the reason**, never 0.
- **A drop has to be at least 5 points and clearly bigger than that keyword's normal day-to-day noise** (3 standard errors; 5 if it only started today). I check per city, not per store, because single stores gave too many false alarms. Each drop says when it started and why, in order: stock first, then competitors, then our own ads, each with a number.
- **Stockouts are "confirmed" (seen in 2+ searches or on 2+ days) or "seen once".** Only confirmed ones make the headline, sorted by how visible the product usually is.
- **The headline is written by rules, not by AI**, so it can't make anything up. It leads with organic.
- **The ask-box can only answer by calling tools**, and those tools use the same metrics code as the page, so the two can't disagree. Every tool call is shown under the answer, and an answer that didn't call a tool is thrown away. It works with Anthropic or any OpenAI-compatible API.
- **The dashboard went through a few designs.** After two versions I wasn't happy with, I tried variants in Google Stitch, then settled the final (dark) design on a Claude design canvas and had it rebuilt as plain HTML and CSS. It loads nothing from the internet, and every number on the page was checked against the old page after each rebuild. The ask-box sits at the top, next to the headline; charts show values on hover, the keyword grid sorts and filters, and a competitors card shows every brand's organic and sponsored share.

### How I know the ask-box is right

The expected answers come from plain SQL, written separately from the metrics code, so a bug in the metrics can't pass its own test. The graders are simple rules, and they're tested too, against answers I know are right or wrong (23/23).

The number I'd trust is the **held-out 3/5**. I wrote those 5 questions after tuning the prompt on the main 15, and two failed. One ("which store was hit hardest?") wasn't the model's fault: **our own tools and page were showing organic and sponsored added together**, so we fixed the pipeline, not the prompt. The other ignored a tool's note that one store is a duplicate of another, so the prompt now says to pass tool notes on. The graders aren't perfect either. They gave a few false fails and missed a couple of real problems, so I read every answer myself. The eval ran on GLM 5.2 through Venice. The Anthropic path has only been tested with a fake model.

`part2_quickshelf/eval_results/`, all re-scored with the final graders (`--regrade`):

| File | Questions | Score |
|---|---|---|
| `main_1_before_fixes__q1_lost.jsonl` | 15 (Q1's answer lost to an overwritten file) | 12/14 answered |
| `main_2_after_prompt_fix.jsonl` | 15 | 15/15 |
| `main_3_after_all_fixes.jsonl` | 15 | 15/15 |
| `holdout_1_before_fixes.jsonl` | 5 held-out | 3/5 |
| `holdout_2_after_fixes.jsonl` | the same 5, after fixes they prompted (no longer held-out) | 5/5 |

### What I left out

- **Testing with a changed mock config.** The checks are written so they don't depend on this mock's specific traps, but I never actually ran them against a different config (the store switch turned on, a different duplicate store, a different outage day). That's the first thing I'd do next.
- **Checking the thresholds on other seeds.** The drop thresholds were set on one dataset, and the stricter rule for drops that started today (5× noise) was picked after I'd seen this data. They may be a bit tuned to it.
- **A live test of the Anthropic ask-box.** I only had a Venice key, so the Anthropic call is kept to the basic fields, and if it fails the ask-box shows a plain message instead of breaking the page.
- **Part 1:** no scheduling or automatic login (the token lasts 60 minutes and I copied it by hand), nothing past page 3, and no logged-out results.
- **An AI judge for the eval.** I read every answer myself instead.
- **A per-keyword ranking tool for the ask-box.** "What's our strongest keyword?" works, but takes 12 tool calls.
- **Logins, alerts by email or Slack, and prices on the page.** Prices are in the data and checked, just not shown.
- **Revenue impact.** There's no sales data, so I show impact as a share of the search demand we track.

### Running it at 40 stores × 150 keywords × 4 times a day

- **How much that is:** 6,000 searches per crawl, so about 18,000 requests with 3 pages each, or 72,000 a day. That's roughly 144,000 rows per crawl and around 210 million a year.
- **Do less first.** The first screen is all on page 1. Long-tail keywords could get page 1 every crawl and pages 2–3 once a day, which halves their requests.
- **Crawling:** a job queue (a Postgres table with `SKIP LOCKED`, or SQS) feeding simple workers that share one rate budget per platform (in Redis, say). The "same error 4 times" rule and the crawl log stay exactly as they are.
- **Storage:** raw responses compressed in S3 or GCS, organised by platform, day and crawl. A Zepto page is 400–700 KB, so that's tens of GB a day before compression. Parsed rows go in ClickHouse or BigQuery, or Postgres split by day.
- **Time of day matters.** With 4 crawls a day, "yesterday" turns into "this slot vs the same slot over the last 7 days", because stock and ads change during the day.
- **Sessions:** a pool of logged-in sessions that refresh their own tokens, and store IDs looked up again on every crawl. At this size I'd also want an agreement with the platforms or an official data feed, not just a bigger crawler.
- **Monitoring:** alerts when "not measured" starts clustering, failure rates by store and platform, coverage dropping, and new widget types showing up. That last one is how a Zepto layout change would show itself.
- **Ask-box:** same design, reading from the warehouse, with caching and access per user. In the eval a question took a median of 2 tool calls (13 at most), so cost grows with questions asked, not with data size.

### Where I disagreed with the AI

**Part 1**
- It quietly changed my page limit from 5 to 3. Three was fine in the end, but I'd asked it to tell me before changing my decisions.
- It wanted to find Amul by one brand ID. Sub-brands like "Amul Kool" could have their own IDs, so I had it list every Amul brand name first.
- "43 of 90 slots are ads" sounded too high to me, so I checked it against the "Ad" labels in the app before trusting the rule.
- It said Yoga Bar was "wasting ad spend" based on one keyword, at one store, in one run. I kept it as an observation and had it checked across all 30 searches.
- For the 118 ads where the advertiser wasn't the product's brand, it said "probably parent companies". I asked for examples, and it turned out to be one ad account advertising for 7 unrelated brands. So the column became `advertiser_id`, not a brand.

**Part 2**
- **Outages.** It suggested a shortcut based on the outage day and page number, which only fits this mock. I replaced it with "the same error N times in a row", which also cut the crawl from 28 to 14 minutes. It then worked out the chance of a false trip per page instead of per crawl. After we lost 2 pages to bad luck, I raised N from 3 to 4.
- "Matches the baseline" only proves the crawler is consistent, not that it's right, so I asked for a test against the mock's own `serp()`.
- I wanted clean Ctrl+C handling and random kill times in the restart test, because that's how a reviewer would actually test it.
- The eval's expected answers had to come from separate SQL. Otherwise a bug in the metrics would pass its own test.
- I added "since when" to every drop. A 7-day baseline that already has the bad days in it makes a drop look smaller than it is.
- My own first stockout rule was too noisy (20–35 alerts a day), so we split stockouts into confirmed and seen once.
- I pushed back on the thresholds as overfitted, and it agreed the day-one rule was tuned to this data (it's listed under what I left out).
- The ad check said "ads are at positions 1 and 5". I changed it to "did the ad pattern change", so it doesn't depend on this mock.
- The headline led with a combined 26.1%. I made it lead with organic.
- The prompt was tuned on the same 15 questions it was scored on, so I insisted on a held-out set. It scored 3/5 and found the combined totals in our own tools and page.
- I had the Anthropic features we couldn't test live (fallbacks, thinking, effort) taken out.
- **The dashboard.** I rejected two designs and the Stitch variants, and pushed for one that's minimal and readable in a few seconds. After the rebuild I clicked through other days and brands and found the banner hiding its reason on 5 Nov, and the Brawn headline reading as if a drop caused a rise. I also pointed out the page wasn't interactive, the ask-box was buried at the bottom, and competitors weren't shown. All fixed.
- **Bugs caught along the way:** a header marked "safe to drop" that silently removed the tertiary store's products; a script called `numbers.py` that shadowed Python's own `numbers` module; an output setting ignored under `-I` that left the kill-test logs empty; f-strings that don't work on Python 3.10; a zsh `path` variable that broke `curl`; and the AI's own test run overwriting my eval results.
