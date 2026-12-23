import logging
import os
import re
import time
from datetime import datetime, timedelta

import requests

from .config import (
    EASTERN_TZ,
    GRAPHQL_URL,
    HTTP_FORBIDDEN,
    HTTP_OK,
    RETRYABLE_HTTP_STATUS_CODES,
)

logger = logging.getLogger(__name__)


def normalize_url(value: str) -> str:
    from urllib.parse import urlparse

    value = value.strip()
    if not value:
        return ""
    parsed = urlparse(value)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{parsed.path.rstrip('/')}"
    return value.rstrip("/")


def leetcode_slug(value: str) -> str | None:
    match = re.search(r"leetcode\.com/problems/([^/?#]+)/?", value, re.IGNORECASE)
    return match.group(1).lower() if match else None


def make_row(date_text: str, link: str, source_type: str) -> list[str]:
    return [date_text, link, source_type, "", ""]


def fetch_accepted_submissions(start_date: datetime, end_date: datetime) -> list[dict]:
    username = os.getenv("LEETCODE_USERNAME", "apjo2009")
    headers = {
        "Referer": "https://leetcode.com",
        "User-Agent": "lc-excel-sync/1.0",
        "Content-Type": "application/json",
    }
    query = """
    query recentAcSubmissionList($username: String!, $limit: Int!) {
      recentAcSubmissionList(username: $username, limit: $limit) {
        id
        title
        titleSlug
        timestamp
        statusDisplay
      }
    }
    """

    cutoff_start = int(start_date.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    cutoff_end = int((end_date + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    payload = {"query": query, "variables": {"username": username, "limit": 20}}

    response = None
    for attempt in range(1, 4):
        try:
            response = requests.post(GRAPHQL_URL, json=payload, headers=headers, timeout=15)
            if response.status_code == HTTP_OK:
                break
            logger.warning("LeetCode request returned HTTP %s on attempt %s.", response.status_code, attempt)
            if response.status_code in RETRYABLE_HTTP_STATUS_CODES:
                time.sleep(2 ** (attempt - 1))
                continue
            if response.status_code == HTTP_FORBIDDEN:
                raise RuntimeError("LeetCode public request failed (403).")
            raise RuntimeError(f"LeetCode request failed with HTTP {response.status_code}: {response.text[:200]}")
        except requests.exceptions.RequestException as error:
            logger.warning("LeetCode network error on attempt %s: %s", attempt, error)
            if attempt == 3:
                raise
            time.sleep(2 ** (attempt - 1))

    if response is None or response.status_code != HTTP_OK:
        raise RuntimeError("LeetCode request failed after three attempts.")

    try:
        submissions = response.json()["data"]["recentAcSubmissionList"] or []
    except (KeyError, TypeError):
        logger.error("LeetCode returned an unexpected response shape.")
        raise RuntimeError("Unexpected LeetCode response shape.")

    results = []
    for submission in submissions:
        try:
            timestamp = int(submission["timestamp"])
        except (KeyError, TypeError, ValueError):
            continue
        status = submission.get("statusDisplay")
        if cutoff_start <= timestamp < cutoff_end and (status is None or status == "Accepted"):
            results.append(submission)
    return results


def format_leetcode_rows(submissions: list[dict]) -> list[list[str]]:
    rows = []
    for submission in submissions:
        timestamp = int(submission["timestamp"])
        date = datetime.fromtimestamp(timestamp, tz=EASTERN_TZ)
        date_text = f"{date.month}/{date.day}/{date.year}"
        slug = submission.get("titleSlug") or submission.get("title_slug")
        if slug:
            link = f"https://leetcode.com/problems/{slug}/"
        else:
            title = str(submission.get("title", "unknown")).strip()
            generated_slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            link = f"https://leetcode.com/problems/{generated_slug}/"
        rows.append(make_row(date_text, link, "LeetCode"))
    return rows
