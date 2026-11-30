"""Everything about *what* to crawl lives here; the code never hardcodes it."""

# Coordinates: OpenStreetMap (Nominatim), checked by reverse lookup to sit in the brief's PIN code.
# "ITPL Main Road" is ~5 km long and different stretches map to different dark stores, so the
# exact point matters; it is recorded on every row.
ADDRESSES = [
    {"slug": "koramangala", "locality": "Koramangala 5th Block, 560095", "lat": 12.93484, "lng": 77.61898,
     "coord_source": "OSM neighbourhood 'Koramangala 5th Block' (PIN 560095)"},
    {"slug": "whitefield", "locality": "Whitefield (ITPL Main Road), 560066", "lat": 12.98748, "lng": 77.73607,
     "coord_source": "OSM bus stop 'ITPL' on ITPL/Whitefield Main Road (PIN 560066)"},
    {"slug": "yelahanka", "locality": "Yelahanka New Town, 560064", "lat": 13.09780, "lng": 77.58119,
     "coord_source": "OSM quarter 'Yelahanka New Town' (PIN 560064)"},
]

KEYWORDS = ["protein bar", "peanut butter", "greek yogurt", "cold coffee", "energy drink",
            "dark chocolate", "muesli", "ice cream", "chips", "paneer"]

MAX_PAGES = 3                 # pages of up to 30 grid items; stop earlier when hasReachedEnd
DELAY_RANGE = (3.0, 6.0)      # seconds between requests, uniform jitter
MIN_TOKEN_MINUTES = 15        # refuse to start with less login time left than this
MAX_ATTEMPTS = 5              # per request, for 429 / 5xx / network errors

BASE_URL = "https://bff-gateway.zepto.com"
SEARCH_PATH = "/user-search-service/api/v3/search"
GET_PAGE_PATH = "/lms/api/v2/get_page"
GET_PAGE_PARAMS = {"page_type": "HOME", "version": "v2", "show_new_eta_banner": "true",
                   "page_size": "3", "enforce_platform_type": "DESKTOP"}
SEARCH_MODE = "SHOW_ALL_RESULTS"

# Header handling (from recon/replay_results.json and recon/location_test.py):
STORE_HEADERS = ("storeid", "store_id", "store_ids", "store_serviceability", "store_etas")  # rebuilt per address
PER_REQUEST_ID_HEADERS = ("request_id", "requestid")  # fresh UUID per request, like the browser
DROP_HEADERS = ("request-signature", "content-length", "host")  # signature not enforced; a stale one would be misleading

REDACT_KEYS = ("userSessionId",)  # removed from saved raw responses
