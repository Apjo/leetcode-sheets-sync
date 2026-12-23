import logging
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import requests

from .config import (
    EASTERN_TZ,
    GITHUB_REPOS,
    HTTP_OK,
    MONTH_NUMBERS,
    UTC_TZ,
)
from .leetcode import leetcode_slug, make_row, normalize_url

logger = logging.getLogger(__name__)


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
    successful_repositories = 0
    ignored_extensions = {".md", ".txt", ".json", ".yaml", ".yml", ".xml", ".gitignore", ""}

    for owner, repo in GITHUB_REPOS:
        response = requests.get(
            f"https://api.github.com/repos/{owner}/{repo}/commits",
            params={"since": start_utc, "until": end_utc, "per_page": 100},
            headers=github_headers(), timeout=20,
        )
        if response.status_code != HTTP_OK:
            logger.warning("GitHub %s/%s failed with HTTP %s: %s", owner, repo, response.status_code, response.text[:200])
            continue

        try:
            commits = response.json()
        except requests.exceptions.JSONDecodeError:
            logger.warning("GitHub %s/%s returned invalid JSON.", owner, repo)
            continue
        successful_repositories += 1

        for commit_summary in commits:
            sha = commit_summary["sha"]
            commit_url = commit_summary["html_url"]
            commit_response = requests.get(
                f"https://api.github.com/repos/{owner}/{repo}/commits/{sha}",
                headers=github_headers(), timeout=20,
            )
            if commit_response.status_code != HTTP_OK:
                logger.warning("GitHub commit %s/%s@%s failed with HTTP %s.", owner, repo, sha[:7], commit_response.status_code)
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

    from .sheets import deduplicate_rows
    if successful_repositories == 0:
        raise RuntimeError("Could not fetch commits from any configured GitHub repository.")
    return deduplicate_rows(rows)
