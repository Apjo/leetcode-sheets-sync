import json
import logging
import os
import re
from datetime import datetime

import gspread

from .config import EASTERN_TZ, SHEET_ID, SHEET_TAB
from .leetcode import leetcode_slug, normalize_url

logger = logging.getLogger(__name__)


def parse_sheet_date(value: str) -> datetime | None:
    value = value.strip()
    if not value:
        return None
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt).replace(
                hour=0, minute=0, second=0, microsecond=0, tzinfo=EASTERN_TZ
            )
        except ValueError:
            continue
    return None


def sheet_state(all_values: list[list[str]]) -> tuple[set[str], set[str], set[str], datetime | None]:
    normalized_urls = set()
    slugs = set()
    text_keys = set()
    last_date = None

    for row in all_values[1:] if all_values else []:
        if not row:
            continue
        if len(row) >= 2:
            link = row[1].strip()
            if link:
                normalized_urls.add(normalize_url(link).lower())
                slug = leetcode_slug(link)
                if slug:
                    slugs.add(slug)
                text_keys.add(re.sub(r"[^a-z0-9]+", " ", link.lower()).strip())

        if row and row[0].strip():
            parsed = parse_sheet_date(row[0].strip())
            if parsed and (last_date is None or parsed > last_date):
                last_date = parsed

    return normalized_urls, slugs, text_keys, last_date


def read_sheet():
    gcp_key = os.getenv("GCP_SA_KEY")
    if gcp_key:
        gc = gspread.service_account_from_dict(json.loads(gcp_key))
    else:
        gc = gspread.oauth(credentials_filename="credentials/google_oauth.json")

    spreadsheet = gc.open_by_key(os.getenv("SHEET_ID", SHEET_ID))
    worksheet = spreadsheet.worksheet(SHEET_TAB)
    return worksheet, worksheet.get_all_values()


def deduplicate_rows(rows: list[list[str]]) -> list[list[str]]:
    seen = set()
    unique = []
    for row in rows:
        padded = list(row[:5])
        padded.extend([""] * (5 - len(padded)))
        link = padded[1]
        slug = leetcode_slug(link)
        normalized = normalize_url(link).lower()
        key = (padded[0], slug or normalized, padded[2])
        if key not in seen:
            seen.add(key)
            unique.append(padded)
    return unique


def sort_sheet_ascending(worksheet, all_values: list[list[str]] | None = None) -> bool:
    if all_values is None:
        all_values = worksheet.get_all_values()

    header = list(all_values[0][:5]) if all_values else ["Date", "problem link", "type", "pattern", "notes"]
    header.extend([""] * (5 - len(header)))

    indexed_valid = []
    invalid = []
    for index, row in enumerate(all_values[1:] if all_values else []):
        padded = list(row[:5])
        padded.extend([""] * (5 - len(padded)))
        parsed = parse_sheet_date(padded[0])
        if parsed:
            indexed_valid.append((parsed, index, padded))
        else:
            invalid.append((index, padded))

    sorted_valid = [row for _parsed, _index, row in sorted(indexed_valid, key=lambda item: (item[0], item[1]))]
    sorted_body = sorted_valid + [row for _index, row in invalid]

    if (all_values[1:] if all_values else []) == sorted_body:
        return False

    worksheet.update(
        f"A1:E{len(sorted_body) + 1}",
        [header] + sorted_body,
        value_input_option="USER_ENTERED",
    )
    return True


def filter_and_append_new_rows(worksheet, all_values: list[list[str]], new_rows: list[list[str]], dry_run: bool) -> list[list[str]]:
    normalized_urls, existing_slugs, existing_text, _last_date = sheet_state(all_values)
    rows_to_add = []

    for row in deduplicate_rows(new_rows):
        link = row[1]
        normalized = normalize_url(link).lower()
        slug = leetcode_slug(link)
        text_key = re.sub(r"[^a-z0-9]+", " ", link.lower()).strip()
        if normalized and normalized in normalized_urls:
            continue
        if slug and slug in existing_slugs:
            continue
        if text_key and text_key in existing_text:
            continue
        rows_to_add.append(row)
        if normalized:
            normalized_urls.add(normalized)
        if slug:
            existing_slugs.add(slug)
        if text_key:
            existing_text.add(text_key)

    if not rows_to_add:
        logger.info("No new rows to append.")
        return []

    if dry_run:
        logger.info("Dry run: would append %s row(s):", len(rows_to_add))
        for row in rows_to_add:
            logger.info("  %s  %s  %s", row[0], row[1], row[2])
        return []

    worksheet.append_rows(rows_to_add, value_input_option="USER_ENTERED")
    appended_values = [all_values[0][:5] if all_values else ["Date", "problem link", "type", "pattern", "notes"]]
    appended_values.extend([row[:5] for row in all_values[1:] if all_values])
    appended_values.extend([row[:5] for row in rows_to_add])
    sort_sheet_ascending(worksheet, appended_values)
    logger.info("Appended %s row(s) to %s.", len(rows_to_add), SHEET_TAB)
    return rows_to_add
