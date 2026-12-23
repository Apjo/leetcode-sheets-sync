# LeetCode to Google Sheets Sync

This script updates `LC-2026` in Google Sheets with accepted LeetCode submissions and submissions found in the configured GitHub repositories. It is designed to run locally or automatically through GitHub Actions.

## Sheet Layout

The script maintains these five columns:

| Column | Header | Purpose |
|---|---|---|
| A | Date | Eastern date in `M/D/YYYY` or `YYYY-MM-DD` format |
| B | problem link | LeetCode problem URL or GitHub commit URL |
| C | type | `LC POTD`, `LeetCode`, `GitHub (algorithms_and_datastructures)`, or `GitHub (beyondctci-code-submissions)` |
| D | pattern | Reserved for manual topic tags; syncs leave it unchanged |
| E | notes | Reserved for manual notes; syncs leave it unchanged |

The last valid date in column A is used as the sync start date. A same-day rerun remains allowed because existing URLs and LeetCode slugs are deduplicated before appending.

## Requirements

- Python 3.11 or newer
- Google service-account access for GitHub Actions, or local OAuth credentials
- Access to the target Google Sheet
- Network access to LeetCode and GitHub

Install dependencies:

```sh
cd /path/to/lc_excel_sync
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Local Google Authentication

Without `GCP_SA_KEY`, the script uses:

```text
credentials/google_oauth.json
```

The Google account must have edit access to sheet ID:

```text
1LR57A5rKO0b53TC_iBRIP2lK7RH4TK1FwRGytIfJxLE
```

A local test can use OAuth:

```sh
source .venv/bin/activate
python lc_excel_sync.py --dry-run
```

For service-account testing, set `GCP_SA_KEY` in `.env` or the terminal to the complete JSON key object:

```text
GCP_SA_KEY={"type":"service_account",...}
SHEET_ID=optional_test_sheet_id
LEETCODE_USERNAME=apjo2009
```

The script loads `.env` automatically. Do not commit service-account keys or OAuth credentials.

## GitHub Actions

The workflow in `.github/workflows/daily_tracker.yml`:

- Runs manually through `workflow_dispatch`
- Supports a manual `dry_run` input for a no-sheet-write preview
- Runs daily at 10:00 PM New York time
- Uses `cron: '0 3 * * *'` for EST
- Comments that EDT requires `cron: '0 2 * * *'`
- Executes `python lc_excel_sync.py`
- Sends a failure email to `aniket.joshi6789@gmail.com`

Configure these GitHub Actions repository secrets:

- `GCP_SA_KEY`: complete Google service-account JSON
- `GITHUB_TOKEN`: a GitHub token; the repository's automatic `GITHUB_TOKEN` is also available
- `SMTP_USERNAME`: Gmail address used to send failure notifications
- `SMTP_PASSWORD`: Gmail app password for `SMTP_USERNAME`

Optional:

- `SHEET_ID`: test or alternate sheet ID in GitHub Actions
- `LEETCODE_USERNAME`: defaults to `apjo2009`

The Google service account must be shared as an editor with the target Google Sheet.
Create a Gmail app password for the sending account and add these two values under **Settings > Secrets and variables > Actions**. Failure emails are sent through Gmail SMTP; they are not sent by GitHub's built-in notification system.

## Safe Testing Without Changing the Sheet

The safest local test is dry-run mode:

```sh
source .venv/bin/activate
python lc_excel_sync.py --dry-run
```

Dry-run mode:

- Reads the configured sheet
- Fetches LeetCode and GitHub data
- Builds the intended rows
- Logs and prints the planned changes
- Does not append or update any sheet rows
- Does not run GitHub Actions

To test against a disposable sheet instead of the real sheet, set `SHEET_ID`:

```sh
SHEET_ID=your_test_sheet_id python lc_excel_sync.py --dry-run
```

The test sheet must contain a tab named `LC-2026` and a valid header/dates in column A.

For a safe GitHub Actions test, open **Actions > Daily LC Excel Tracker > Run workflow**, enable `dry_run`, and start the run. The workflow executes `python lc_excel_sync.py --dry-run` for that manual run.

Run unit tests without API or sheet writes:

```sh
source .venv/bin/activate
python -m unittest -v test_lc_excel_sync.py
python -m py_compile lc_excel_sync.py
```

## Repair and Sync Commands

Normal sync:

```sh
python lc_excel_sync.py
```

Preview a normal sync without sheet writes:

```sh
python lc_excel_sync.py --dry-run
```

Preview BeyondCTCI legacy-row repair:

```sh
python lc_excel_sync.py --repair --dry-run
```

Apply BeyondCTCI repair:

```sh
python lc_excel_sync.py --repair
```

Preview or apply algorithms-daily repair:

```sh
python lc_excel_sync.py --repair-algorithms-daily --dry-run
python lc_excel_sync.py --repair-algorithms-daily
```

## What the Script Does

- Stops before reading or changing the sheet after Eastern time passes `2026-12-31 23:59:59`.
- Reads the highest valid date in column A.
- Accepts `M/D/YYYY` and `YYYY-MM-DD` date formats.
- Fetches public LeetCode submissions using `recentAcSubmissionList`.
- Fetches commits from:
  - `Apjo/algorithms_and_datastructures`
  - `Apjo/beyondctci-code-submissions`
- Keeps original LeetCode entries instead of duplicating them with repo-A GitHub commits.
- Keeps repo-B BeyondCTCI submissions independent on their commit date.
- Appends exactly five values: date, link, type, empty pattern, and empty notes.
- Re-sorts complete five-column rows in ascending date order after normal appends and repair operations.
- Logs run details and errors to the console using Python's standard logging module.

## Troubleshooting

- **Google authorization error:** Verify `GCP_SA_KEY` JSON or `credentials/google_oauth.json`, and confirm the sheet is shared as an editor.
- **Sheet not found:** Confirm `SHEET_ID`, tab name `LC-2026`, and service-account access.
- **No LeetCode rows:** Verify `LEETCODE_USERNAME`; the default is `apjo2009`, and public recent accepted submissions must be visible.
- **GitHub API failure:** Verify repository names and API rate limits. Public repositories can work without a token.
- **Unexpected rows:** Run `--dry-run` first and review the printed rows before a normal run.
