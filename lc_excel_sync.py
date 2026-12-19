"""
Filename: lc_excel_sync.py
Date: 2026-12-09
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import gspread
import requests
from dotenv import load_dotenv

load_dotenv()

SHEET_ID = "1LR57A5rKO0b53TC_iBRIP2lK7RH4TK1FwRGytIfJxLE"
SHEET_TAB = "LC-2026"
GRAPHQL_URL = "https://leetcode.com/graphql"
GITHUB_REPOS = (
    ("Apjo", "algorithms_and_datastructures"),
    ("Apjo", "beyondctci-code-submissions"),
)
CHANGELOG_FILE = Path(__file__).resolve().parent / "CHANGELOG.md"
EASTERN_TZ = ZoneInfo("America/New_York")
UTC_TZ = ZoneInfo("UTC")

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


def append_changelog(message: str) -> None:
    timestamp = datetime.now(EASTERN_TZ).isoformat(timespec="seconds")
    entry = f"- [{timestamp}] {message}\n"
    CHANGELOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with CHANGELOG_FILE.open("a", encoding="utf-8") as log:
        log.write(entry)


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


def normalize_url(value: str) -> str:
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
    cutoff_end = int((end_date + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp())
    payload = {"query": query, "variables": {"username": username, "limit": 20}}

    response = None
    for attempt in range(1, 4):
        try:
            response = requests.post(GRAPHQL_URL, json=payload, headers=headers, timeout=15)
            if response.status_code == HTTP_OK:
                break

            append_changelog(f"LeetCode request HTTP {response.status_code} on attempt {attempt}.")
            if response.status_code in RETRYABLE_HTTP_STATUS_CODES:
                time.sleep(2 ** (attempt - 1))
                continue
            if response.status_code == HTTP_FORBIDDEN:
                raise RuntimeError("LeetCode public request failed (403).")
            raise RuntimeError(f"LeetCode request failed with HTTP {response.status_code}: {response.text[:200]}")
        except requests.exceptions.RequestException as error:
            append_changelog(f"LeetCode network error on attempt {attempt}: {error}.")
            if attempt == 3:
                raise
            time.sleep(2 ** (attempt - 1))

    if response is None or response.status_code != HTTP_OK:
        raise RuntimeError("LeetCode request failed after three attempts.")

    try:
        submissions = response.json()["data"]["recentAcSubmissionList"] or []
    except (KeyError, TypeError):
        append_changelog("LeetCode returned an unexpected response shape.")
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


def github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "lc-excel-sync",
    }
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    if not token:
        gh_path = shutil.which("gh")
        if gh_path:
            result = subprocess.run(
                [gh_path, "auth", "token"], capture_output=True, text=True, timeout=10, check=False
            )
            if result.returncode == 0:
                token = result.stdout.strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def problem_name_from_filename(filename: str) -> str:
    name = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
    if name:
        words = name.split()
        if words and words[0].rstrip(".").isdigit():
            name = " ".join(words).replace(".", " ", 1).strip()
        return " ".join(name.split())
    return Path(filename).name or filename


def beyondctci_problem_from_filename(owner: str, repo: str, filename: str) -> str | None:
    if owner != "Apjo" or repo != "beyondctci-code-submissions":
        return None
    parts = filename.split("/")
    try:
        index = parts.index("DSA-problems")
    except ValueError:
        return None
    return parts[index + 1].strip() if index + 1 < len(parts) else None


def algorithms_daily_leetcode_from_filename(owner: str, repo: str, filename: str) -> tuple[str, str] | None:
    if owner != "Apjo" or repo != "algorithms_and_datastructures":
        return None
    match = re.search(r"/_(?P<year>\d{4})/(?P<month>[a-z]+)_(?P<day>\d{1,2})\.py$", filename, re.IGNORECASE)
    if not match:
        return None
    year = int(match.group("year"))
    month_name = match.group("month").lower()
    day = int(match.group("day"))
    month = MONTH_NUMBERS.get(month_name)
    if month is None:
        return None
    try:
        solution_date = datetime(year, month, day)
    except ValueError:
        return None
    date_text = f"{solution_date.month}/{solution_date.day}/{solution_date.year}"
    compact_date = f"{year}_{month:02d}_{day:02d}"
    return date_text, f"Solved daily LC problem for {compact_date}"


def inferred_repo_leetcode_slug(filename: str) -> str | None:
    stem = Path(filename).stem.lower()
    stem = re.sub(r"^\d+[-_ ]*", "", stem)
    stem = re.sub(r"[^a-z0-9]+", "-", stem).strip("-")
    return stem or None


def fetch_github_rows(start_date: datetime, end_date: datetime, leetcode_rows: list[list[str]] | None = None) -> list[list[str]]:
    range_start = start_date.replace(hour=0, minute=0, second=0, microsecond=0)
    range_end = (end_date + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = range_start.astimezone(UTC_TZ).isoformat().replace("+00:00", "Z")
    end_utc = range_end.astimezone(UTC_TZ).isoformat().replace("+00:00", "Z")

    leetcode_rows = leetcode_rows or []
    leetcode_dates = {row[0] for row in leetcode_rows}
    leetcode_slugs = {slug for row in leetcode_rows if (slug := leetcode_slug(row[1]))}

    rows = []
    ignored_extensions = {".md", ".txt", ".json", ".yaml", ".yml", ".xml", ".gitignore", ""}

    for owner, repo in GITHUB_REPOS:
        response = requests.get(
            f"https://api.github.com/repos/{owner}/{repo}/commits",
            params={"since": start_utc, "until": end_utc, "per_page": 100},
            headers=github_headers(), timeout=20,
        )
        if response.status_code != HTTP_OK:
            append_changelog(f"GitHub {owner}/{repo} failed with HTTP {response.status_code}: {response.text[:200]}")
            continue

        try:
            commits = response.json()
        except requests.exceptions.JSONDecodeError:
            append_changelog(f"GitHub {owner}/{repo} returned invalid JSON.")
            continue

        for commit_summary in commits:
            sha = commit_summary["sha"]
            commit_url = commit_summary["html_url"]
            commit_response = requests.get(
                f"https://api.github.com/repos/{owner}/{repo}/commits/{sha}",
                headers=github_headers(), timeout=20,
            )
            if commit_response.status_code != HTTP_OK:
                append_changelog(f"GitHub commit {owner}/{repo}@{sha[:7]} failed with HTTP {commit_response.status_code}.")
                continue

            commit_detail = commit_response.json()
            committed_at = commit_detail["commit"]["committer"]["date"]
            commit_dt = datetime.fromisoformat(committed_at)
            local_dt = commit_dt.astimezone(EASTERN_TZ)
            if not (range_start <= local_dt < range_end):
                continue
            date_text = f"{local_dt.month}/{local_dt.day}/{local_dt.year}"

            seen_files_for_commit = set()
            for file_info in commit_detail.get("files", []):
                filename = file_info["filename"]
                if Path(filename).suffix.lower() in ignored_extensions:
                    continue

                if repo == "beyondctci-code-submissions":
                    folder_name = beyondctci_problem_from_filename(owner, repo, filename)
                    if folder_name:
                        key = (date_text, folder_name)
                        if key not in seen_files_for_commit:
                            seen_files_for_commit.add(key)
                            rows.append(make_row(date_text, commit_url, "GitHub (beyondctci-code-submissions)"))
                    continue

                daily = algorithms_daily_leetcode_from_filename(owner, repo, filename)
                if daily:
                    solution_date_text, _problem_text = daily
                    if solution_date_text in leetcode_dates:
                        continue
                    key = (solution_date_text, commit_url)
                    if key not in seen_files_for_commit:
                        seen_files_for_commit.add(key)
                        rows.append(make_row(solution_date_text, commit_url, "LC POTD"))
                    continue

                slug = inferred_repo_leetcode_slug(filename)
                if slug and slug in leetcode_slugs:
                    continue
                key = (date_text, commit_url)
                if key not in seen_files_for_commit:
                    seen_files_for_commit.add(key)
                    rows.append(make_row(date_text, commit_url, "GitHub (algorithms_and_datastructures)"))

    return deduplicate_rows(rows)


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
        append_changelog("No new rows were found after deduplication.")
        print("No new rows to append.")
        return []

    if dry_run:
        append_changelog(f"Dry run found {len(rows_to_add)} row(s) but did not write them.")
        print(f"Dry run: would append {len(rows_to_add)} row(s):")
        for row in rows_to_add:
            print(f"  {row[0]}  {row[1]}  {row[2]}")
        return []

    worksheet.append_rows(rows_to_add, value_input_option="USER_ENTERED")
    appended_values = [all_values[0][:5] if all_values else ["Date", "problem link", "type", "pattern", "notes"]]
    appended_values.extend([row[:5] for row in all_values[1:] if all_values])
    appended_values.extend([row[:5] for row in rows_to_add])
    sort_sheet_ascending(worksheet, appended_values)
    append_changelog(f"Appended {len(rows_to_add)} row(s) to {SHEET_TAB}.")
    print(f"Appended {len(rows_to_add)} row(s) to {SHEET_TAB}.")
    for row in rows_to_add:
        append_changelog(f"Added {row[0]}: {row[1]} ({row[2]})")
    return rows_to_add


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
            append_changelog(f"Could not search sheet row {sheet_index}: commits for {date_text} returned HTTP {response.status_code}.")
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
            append_changelog(f"Dry run repair: row {repair['keep_index']} -> {repair['replacement']}; delete rows {repair['delete_indices']}")
            print(f"Would repair row {repair['keep_index']}: {repair['replacement']}")
        return repairs

    for repair in repairs:
        worksheet.update_cell(repair["keep_index"], 2, repair["replacement"])
        worksheet.update_cell(repair["keep_index"], 3, "GitHub (beyondctci-code-submissions)")
        worksheet.update_cell(repair["keep_index"], 4, "")
        worksheet.update_cell(repair["keep_index"], 5, "")
        append_changelog(f"Repaired sheet row {repair['keep_index']}: {repair['replacement']}")
        for delete_index in repair["delete_indices"]:
            worksheet.delete_rows(delete_index)
            append_changelog(f"Deleted duplicate legacy sheet row {delete_index}.")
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
            append_changelog(f"Dry run algorithms repair: append {row[0]}  {row[1]}.")
            print(f"Would append {row[0]}  {row[1]}  LC POTD")
        return daily_rows

    for row in repairs:
        worksheet.append_row(row, value_input_option="USER_ENTERED")
        append_changelog(f"Repaired algorithms daily row: {row[0]}  {row[1]}")
    sort_sheet_ascending(worksheet)
    return daily_rows


def main(dry_run: bool = False, repair_beyondctci: bool = False, repair_algorithms_daily: bool = False) -> None:
    run_started_at = datetime.now(EASTERN_TZ)
    cutoff = datetime(2026, 12, 31, 23, 59, 59, tzinfo=EASTERN_TZ)
    if run_started_at > cutoff:
        append_changelog("Sync stopped: expiration cutoff 2026-12-31 23:59:59 America/New_York has passed.")
        print("[INFO] Sync expired; no changes made.")
        return

    today = run_started_at.replace(hour=0, minute=0, second=0, microsecond=0)
    append_changelog(f"Sync started for {today.strftime('%m/%d/%Y')}; dry_run={str(dry_run).lower()}.")
    print(f"[INFO] Sync started at {run_started_at.isoformat(timespec='seconds')}")

    try:
        worksheet, all_values = read_sheet()
    except Exception as error:
        append_changelog(f"ERROR: Could not read Google Sheet: {error}")
        print(f"[ERROR] Could not read Google Sheet: {error}")
        raise

    if repair_algorithms_daily:
        try:
            daily_rows = repair_algorithms_daily_rows(worksheet, all_values, dry_run=dry_run)
            append_changelog(f"Algorithms daily repair found {len(daily_rows)} dated daily problem row(s).")
        except Exception as error:
            append_changelog(f"Algorithms daily repair failed: {error}")
            print(f"[ERROR] Algorithms daily repair failed: {error}")
            raise
        return

    if repair_beyondctci:
        try:
            repairs = repair_beyondctci_rows(worksheet, all_values, dry_run=dry_run)
            append_changelog(f"Repair process found and processed {len(repairs)} issue(s)." if repairs else "No issues found during the repair process.")
        except Exception as error:
            append_changelog(f"Repair process failed: {error}")
            print(f"[ERROR] Repair process failed: {error}")
            raise
        return

    _normalized, _slugs, _text_keys, last_date = sheet_state(all_values)
    if last_date is None:
        raise RuntimeError("No dated rows found in the sheet.")

    print(f"[INFO] Last valid date in sheet: {last_date:%m/%d/%Y}")
    start_date = last_date

    leetcode_rows = []
    github_rows = []
    leetcode_succeeded = False
    github_succeeded = False

    try:
        submissions = fetch_accepted_submissions(start_date, today)
        leetcode_rows = format_leetcode_rows(submissions)
        leetcode_succeeded = True
        append_changelog(f"LeetCode returned {len(leetcode_rows)} accepted submission row(s) from {start_date:%m/%d/%Y} through {today:%m/%d/%Y}.")
    except Exception as error:
        append_changelog(f"LeetCode source failed from {start_date:%m/%d/%Y} through {today:%m/%d/%Y}: {error}")
        print(f"[ERROR] LeetCode source failed: {error}")

    try:
        github_rows = fetch_github_rows(start_date, today, leetcode_rows=leetcode_rows)
        github_succeeded = True
        append_changelog(f"GitHub returned {len(github_rows)} solution row(s) from {start_date:%m/%d/%Y} through {today:%m/%d/%Y}.")
    except requests.exceptions.RequestException as error:
        github_succeeded = False
        append_changelog(f"GitHub source failed from {start_date:%m/%d/%Y} through {today:%m/%d/%Y}: {error}")
        print(f"[ERROR] GitHub source failed: {error}")

    combined_rows = list(leetcode_rows + github_rows)

    filter_and_append_new_rows(worksheet, all_values, combined_rows, dry_run=dry_run)
    append_changelog(f"Sync completed for {start_date:%m/%d/%Y} through {today:%m/%d/%Y}; LeetCode_success={leetcode_succeeded}, GitHub_success={github_succeeded}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Sync coding solutions to Google Sheets.")
    parser.add_argument("--dry-run", action="store_true", help="Find rows and log without writing.")
    parser.add_argument("--repair", action="store_true", help="Repair legacy BeyondCTCI rows.")
    parser.add_argument("--repair-algorithms-daily", action="store_true", help="Repair algorithms daily rows.")
    arguments = parser.parse_args()

    try:
        main(dry_run=arguments.dry_run, repair_beyondctci=arguments.repair, repair_algorithms_daily=arguments.repair_algorithms_daily)
    except Exception as error:
        append_changelog(f"FATAL: Sync failed: {error}")
        print(f"[ERROR] Sync failed: {error}")
        raise
