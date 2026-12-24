import re
from datetime import datetime
from zoneinfo import ZoneInfo

SHEET_ID = "1LR57A5rKO0b53TC_iBRIP2lK7RH4TK1FwRGytIfJxLE"
SHEET_TAB = "LC-2026"
GRAPHQL_URL = "https://leetcode.com/graphql"
GITHUB_REPOS = (
    ("Apjo", "algorithms_and_datastructures"),
    ("Apjo", "beyondctci-code-submissions"),
)
EASTERN_TZ = ZoneInfo("America/New_York")
UTC_TZ = ZoneInfo("UTC")
CUTOFF = datetime(2026, 12, 31, 23, 59, 59, tzinfo=EASTERN_TZ)

HTTP_OK = 200
HTTP_FORBIDDEN = 403
HTTP_TOO_MANY_REQUESTS = 429
HTTP_INTERNAL_SERVER_ERROR = 500
HTTP_BAD_GATEWAY = 502
HTTP_SERVICE_UNAVAILABLE = 503
HTTP_GATEWAY_TIMEOUT = 504
RETRYABLE_HTTP_STATUS_CODES = {
    HTTP_TOO_MANY_REQUESTS,
    HTTP_INTERNAL_SERVER_ERROR,
    HTTP_BAD_GATEWAY,
    HTTP_SERVICE_UNAVAILABLE,
    HTTP_GATEWAY_TIMEOUT,
}

LEGACY_BEYONDCTCI_TEXT = re.compile(
    r"^\d{4} \d{2} \d{2} \d{2} \d{2} \d{2} submission [0-9a-f]{7,8}$",
    re.IGNORECASE,
)

MONTH_NUMBERS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4,
    "may": 5, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
