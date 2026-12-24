"""
Filename: lc_excel_sync.py
Date: 2026-12-09
"""

import argparse
import logging
from datetime import datetime

import requests
from dotenv import load_dotenv

from tracker.config import CUTOFF, EASTERN_TZ
from tracker.github_client import (
    algorithms_daily_leetcode_from_filename,
    beyondctci_problem_from_filename,
    fetch_github_rows,
    github_headers,
    problem_name_from_filename,
)
from tracker.leetcode import (
    fetch_accepted_submissions,
    format_leetcode_rows,
    leetcode_slug,
    make_row,
    normalize_url,
)
from tracker.repairs import (
    daily_algorithms_rows_for_range,
    legacy_beyondctci_sha,
    repair_algorithms_daily_rows,
    repair_beyondctci_rows,
)
from tracker.sheets import (
    deduplicate_rows,
    filter_and_append_new_rows,
    parse_sheet_date,
    read_sheet,
    sheet_state,
    sort_sheet_ascending,
)

load_dotenv()
logger = logging.getLogger(__name__)


def main(dry_run: bool = False, repair_beyondctci: bool = False, repair_algorithms_daily: bool = False) -> None:
    run_started_at = datetime.now(EASTERN_TZ)
    if run_started_at > CUTOFF:
        logger.info("Sync expired; no changes made.")
        return

    today = run_started_at.replace(hour=0, minute=0, second=0, microsecond=0)
    logger.info("Sync started at %s; dry_run=%s", run_started_at.isoformat(timespec="seconds"), dry_run)

    try:
        worksheet, all_values = read_sheet()
    except Exception:
        logger.exception("Could not read Google Sheet")
        raise

    if repair_algorithms_daily:
        try:
            daily_rows = repair_algorithms_daily_rows(worksheet, all_values, dry_run=dry_run)
            logger.info("Algorithms daily repair found %s missing daily problem row(s).", len(daily_rows))
        except Exception:
            logger.exception("Algorithms daily repair failed")
            raise
        return

    if repair_beyondctci:
        try:
            repairs = repair_beyondctci_rows(worksheet, all_values, dry_run=dry_run)
            logger.info("Repair process found and processed %s issue(s).", len(repairs))
        except Exception:
            logger.exception("Repair process failed")
            raise
        return

    _normalized, _slugs, _text_keys, last_date = sheet_state(all_values)
    if last_date is None:
        raise RuntimeError("No dated rows found in the sheet.")

    logger.info("Last valid date in sheet: %s", last_date.strftime("%m/%d/%Y"))
    start_date = last_date
    leetcode_rows = []
    github_rows = []
    leetcode_succeeded = False
    github_succeeded = False

    try:
        submissions = fetch_accepted_submissions(start_date, today)
        leetcode_rows = format_leetcode_rows(submissions)
        leetcode_succeeded = True
        logger.info("LeetCode returned %s accepted submission row(s).", len(leetcode_rows))
    except Exception:
        logger.exception("LeetCode source failed")

    try:
        github_rows = fetch_github_rows(start_date, today, leetcode_rows=leetcode_rows)
        github_succeeded = True
        logger.info("GitHub returned %s solution row(s).", len(github_rows))
    except (requests.exceptions.RequestException, RuntimeError):
        github_succeeded = False
        logger.exception("GitHub source failed")

    if not leetcode_succeeded and not github_succeeded:
        raise RuntimeError("Both LeetCode and GitHub sources failed; no data was synchronized.")

    filter_and_append_new_rows(worksheet, all_values, list(leetcode_rows + github_rows), dry_run=dry_run)
    logger.info("Sync completed; LeetCode_success=%s, GitHub_success=%s.", leetcode_succeeded, github_succeeded)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    parser = argparse.ArgumentParser(description="Sync coding solutions to Google Sheets.")
    parser.add_argument("--dry-run", action="store_true", help="Find rows and log without writing.")
    parser.add_argument("--repair", action="store_true", help="Repair legacy BeyondCTCI rows.")
    parser.add_argument("--repair-algorithms-daily", action="store_true", help="Repair algorithms daily rows.")
    arguments = parser.parse_args()

    try:
        main(dry_run=arguments.dry_run, repair_beyondctci=arguments.repair, repair_algorithms_daily=arguments.repair_algorithms_daily)
    except Exception:
        logger.exception("Sync failed")
        raise SystemExit(1) from None
