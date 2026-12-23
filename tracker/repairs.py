import logging
import re
from datetime import datetime, timedelta
from pathlib import Path

import requests

from .config import (
    EASTERN_TZ,
    HTTP_OK,
    LEGACY_BEYONDCTCI_TEXT,
    UTC_TZ,
)
from .github_client import (
    algorithms_daily_leetcode_from_filename,
    beyondctci_problem_from_filename,
    github_headers,
)
from .leetcode import make_row
from .sheets import normalize_url, parse_sheet_date, sheet_state, sort_sheet_ascending

logger = logging.getLogger(__name__)


def legacy_beyondctci_sha(problem_text: str) -> str | None:
    match = re.search(r"submission ([0-9a-f]{7,8})$", problem_text, re.IGNORECASE)
    return match.group(1) if match else None


def repair_beyondctci_rows(worksheet, all_values: list[list[str]], dry_run: bool) -> list[dict]:
    repairs = []
    bad_rows_by_key = {}

    for sheet_index, row in enumerate(all_values[1:], start=2):
        if len(row) < 2:
            continue
        date_text = row[0].strip()
        problem_text = row[1].strip()
        sha = legacy_beyondctci_sha(problem_text)
        if sha is None or not LEGACY_BEYONDCTCI_TEXT.fullmatch(problem_text):
            continue

        date = parse_sheet_date(date_text)
        if date is None:
            continue
        day_end = date + timedelta(days=1)
        start_utc = date.astimezone(UTC_TZ).isoformat().replace("+00:00", "Z")
        end_utc = day_end.astimezone(UTC_TZ).isoformat().replace("+00:00", "Z")

        response = requests.get(
            "https://api.github.com/repos/Apjo/beyondctci-code-submissions/commits",
            params={"since": start_utc, "until": end_utc, "per_page": 100},
            headers=github_headers(), timeout=20,
        )
        if response.status_code != HTTP_OK:
            logger.warning("Could not search sheet row %s: commits for %s returned HTTP %s.", sheet_index, date_text, response.status_code)
            continue

        for commit_summary in response.json():
            commit_response = requests.get(
                f"https://api.github.com/repos/Apjo/beyondctci-code-submissions/commits/{commit_summary['sha']}",
                headers=github_headers(), timeout=20,
            )
            if commit_response.status_code != HTTP_OK:
                continue
            detail = commit_response.json()
            committed_at = detail["commit"]["committer"]["date"]
            commit_dt = datetime.fromisoformat(committed_at)
            full_sha = detail["sha"]
            commit_url = detail["html_url"]

            for file_info in detail.get("files", []):
                filename = file_info["filename"]
                if sha not in Path(filename).stem:
                    continue
                folder_name = beyondctci_problem_from_filename("Apjo", "beyondctci-code-submissions", filename)
                if not folder_name:
                    continue

                key = (date_text, folder_name)
                candidate = {
                    "key": key,
                    "sheet_index": sheet_index,
                    "replacement": commit_url,
                    "commit_dt": commit_dt,
                    "filename": filename,
                    "full_sha": full_sha,
                }
                bad_rows_by_key.setdefault(key, []).append(candidate)

    for candidates in bad_rows_by_key.values():
        latest = max(candidates, key=lambda item: (item["commit_dt"], item["filename"]))
        keep_index = min(item["sheet_index"] for item in candidates)
        delete_indices = sorted({item["sheet_index"] for item in candidates if item["sheet_index"] != keep_index}, reverse=True)
        repairs.append({"keep_index": keep_index, "delete_indices": delete_indices, "replacement": latest["replacement"]})

    if dry_run:
        for repair in repairs:
            logger.info("Would repair row %s: %s; delete rows %s", repair["keep_index"], repair["replacement"], repair["delete_indices"])
        return repairs

    for repair in repairs:
        worksheet.update_cell(repair["keep_index"], 2, repair["replacement"])
        worksheet.update_cell(repair["keep_index"], 3, "GitHub (beyondctci-code-submissions)")
        worksheet.update_cell(repair["keep_index"], 4, "")
        worksheet.update_cell(repair["keep_index"], 5, "")
        logger.info("Repaired sheet row %s: %s", repair["keep_index"], repair["replacement"])
        for delete_index in repair["delete_indices"]:
            worksheet.delete_rows(delete_index)
            logger.info("Deleted duplicate legacy sheet row %s.", delete_index)
    sort_sheet_ascending(worksheet)
    return repairs


def daily_algorithms_rows_for_range(start_date: datetime, end_date: datetime) -> list[list[str]]:
    range_start = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
    range_end = (end_date + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = range_start.astimezone(UTC_TZ).isoformat().replace("+00:00", "Z")
    end_utc = range_end.astimezone(UTC_TZ).isoformat().replace("+00:00", "Z")

    response = requests.get(
        "https://api.github.com/repos/Apjo/algorithms_and_datastructures/commits",
        params={"since": start_utc, "until": end_utc, "per_page": 100},
        headers=github_headers(), timeout=20,
    )
    if response.status_code != HTTP_OK:
        raise RuntimeError(f"Could not fetch algorithms commits: HTTP {response.status_code}")

    rows = {}
    for commit_summary in response.json():
        commit_response = requests.get(
            f"https://api.github.com/repos/Apjo/algorithms_and_datastructures/commits/{commit_summary['sha']}",
            headers=github_headers(), timeout=20,
        )
        if commit_response.status_code != HTTP_OK:
            continue
        detail = commit_response.json()
        commit_url = detail["html_url"]
        for file_info in detail.get("files", []):
            daily = algorithms_daily_leetcode_from_filename("Apjo", "algorithms_and_datastructures", file_info["filename"])
            if daily:
                date_text, _problem_text = daily
                rows[(date_text, commit_url)] = make_row(date_text, commit_url, "LC POTD")
    return list(rows.values())


def repair_algorithms_daily_rows(worksheet, all_values: list[list[str]], dry_run: bool) -> list[list[str]]:
    start_date = datetime(2026, 1, 1, tzinfo=EASTERN_TZ)
    today = datetime.now(EASTERN_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    daily_rows = daily_algorithms_rows_for_range(start_date, today)
    normalized, _slugs, _text_keys, _last_date = sheet_state(all_values)

    repairs = []
    for row in daily_rows:
        if normalize_url(row[1]).lower() not in normalized:
            repairs.append(row)

    if dry_run:
        for row in repairs:
            logger.info("Would append %s  %s  LC POTD", row[0], row[1])
        return repairs

    for row in repairs:
        worksheet.append_row(row, value_input_option="USER_ENTERED")
        logger.info("Repaired algorithms daily row: %s  %s", row[0], row[1])
    sort_sheet_ascending(worksheet)
    return repairs
