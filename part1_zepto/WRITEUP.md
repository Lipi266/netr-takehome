# Part 1: how I got the data, and how I checked it

**How I got it.** Zepto's site makes two calls that matter. `get_page?latitude=..&longitude=..` maps a location to its stores (one primary, one secondary, two tertiary). `POST …/api/v3/search` returns results. For each address my code finds the coordinates (OpenStreetMap, checked against the PIN code), gets the stores, and pages through search with Zepto's `nextPageParams`: 3 pages, up to 90 grid slots. Raw responses are saved before parsing. A page is accepted only if its product count matches Zepto's `pageProductCount`. Both runs: 90/90 pages, 0 retries.

**What got in the way**
- **Login.** Search needs a token that lasts 60 minutes. I paste a fresh cURL before each run, and the crawler refuses to start with under 15 minutes left.
- **Fake successes.** With no token Zepto returned `202` and no products; without the app-version header it returned `200` and no products. So I check product counts, not status codes.
- **Bot checks.** The `request-signature` header and the AWS bot cookie aren't enforced. Missing device, session or request IDs give `429`s. At one request every 3–6 s, I hit no rate limits.
- **Location.** Two points on ITPL Main Road, about 4 km apart, get different stores, so the CSV keeps exact coordinates.

**How I checked it**
- **Two runs, 38 minutes apart.** The ad/organic pattern of the first 8 slots matched in 30/30 searches. 87% of the organic products there were the same; for ads it was 76%, because they rotate.
- **The sponsored flag.** Sponsored means a `uclId` ad tag. Against the app's "Ad" labels, 75% matched slot for slot; the rest were the same ads in rotated slots.
- **Two silent skews.** After the real matches end, the grid continues with "similar products" (205 rows). Out-of-stock items leave the grid for a separate block. Both are labelled in the CSV, and `position` counts grid slots only.

**What I couldn't get.** Results past page 3: protein bar has 352 results, so I see about the top quarter. A logged-out view: results are one account's, though the "previously bought" boost moved 0 of 486 rankings.

**Amul**, the brand I picked, is #1 organically for dark chocolate at all 3 addresses and #2 for ice cream with no ads. Two of its greek yogurts were out of stock everywhere, in both runs.
