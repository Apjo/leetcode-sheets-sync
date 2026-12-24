import os
import unittest
from datetime import datetime
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import lc_excel_sync
from tracker import notify_failure, repairs


class TestFailureReporting(unittest.TestCase):
    @patch.object(lc_excel_sync, "filter_and_append_new_rows")
    @patch.object(lc_excel_sync, "fetch_github_rows", side_effect=lc_excel_sync.requests.exceptions.ConnectionError("offline"))
    @patch.object(lc_excel_sync, "fetch_accepted_submissions", side_effect=RuntimeError("unavailable"))
    @patch.object(lc_excel_sync, "read_sheet")
    @patch.object(lc_excel_sync.logger, "exception")
    def test_main_fails_when_both_sources_are_unavailable(
        self, _log_error, read_sheet, _fetch_leetcode, _fetch_github, filter_rows
    ):
        read_sheet.return_value = (
            Mock(),
            [["Date", "problem link", "type", "pattern", "notes"],
             ["12/7/2026", "Earlier problem", "LeetCode", "", ""]],
        )

        with self.assertRaisesRegex(RuntimeError, "Both LeetCode and GitHub sources failed"):
            lc_excel_sync.main()

        filter_rows.assert_not_called()

    @patch.dict(os.environ, {"SMTP_USERNAME": "sender@gmail.com", "SMTP_PASSWORD": "app-password"}, clear=True)
    @patch.object(notify_failure.smtplib, "SMTP")
    def test_failure_email_is_sent_to_configured_recipient(self, smtp):
        notify_failure.main()

        email = smtp.return_value.__enter__.return_value.send_message.call_args.args[0]
        self.assertEqual(email["To"], "tempregex@gmail.com")


class TestLegacyBeyondCTCIRepair(unittest.TestCase):
    def test_recognizes_legacy_submission_text(self):
        text = "2026 12 01 17 27 25 submission 7dc625d8"
        self.assertEqual(
            lc_excel_sync.legacy_beyondctci_sha(text),
            "7dc625d8",
        )

    def test_rejects_folder_based_text(self):
        text = "merge-two-sorted-arrays — https://github.com/Apjo/beyondctci-code-submissions"
        self.assertIsNone(lc_excel_sync.legacy_beyondctci_sha(text))


class TestBeyondCTCIFolders(unittest.TestCase):
    def test_extracts_problem_folder_name(self):
        filename = (
            "DSA-problems/count-pairs-with-sum-greater-than-target/"
            "2026-12-10-03-27-03-submission-d6aa29a2.py"
        )

        folder = lc_excel_sync.beyondctci_problem_from_filename(
            "Apjo",
            "beyondctci-code-submissions",
            filename,
        )

        self.assertEqual(folder, "count-pairs-with-sum-greater-than-target")

    def test_ignores_folder_rule_for_other_repository(self):
        folder = lc_excel_sync.beyondctci_problem_from_filename(
            "Apjo",
            "algorithms_and_datastructures",
            "DSA-problems/example/problem.py",
        )

        self.assertIsNone(folder)


class TestLeetCodeRows(unittest.TestCase):
    def test_formats_today_submission_as_leetcode_url(self):
        eastern = ZoneInfo("America/New_York")
        submission = {
            "id": "123",
            "timestamp": int(datetime(2026, 12, 9, 9, 30, tzinfo=eastern).timestamp()),
            "statusDisplay": "Accepted",
            "titleSlug": "two-sum",
            "title": "Two Sum",
        }

        rows = lc_excel_sync.format_leetcode_rows([submission])

        self.assertEqual(
            rows,
            [["12/9/2026", "https://leetcode.com/problems/two-sum/", "LeetCode", "", ""]],
        )


class TestGitHubRows(unittest.TestCase):
    def test_problem_name_from_descriptive_filename(self):
        self.assertEqual(
            lc_excel_sync.problem_name_from_filename("1-two-sum.py"),
            "1 two sum",
        )

    def test_problem_name_from_plain_filename(self):
        self.assertEqual(
            lc_excel_sync.problem_name_from_filename("solution.py"),
            "solution",
        )


class TestAppendBehavior(unittest.TestCase):
    def test_dry_run_does_not_write(self):
        worksheet = Mock()

        rows = lc_excel_sync.filter_and_append_new_rows(
            worksheet=worksheet,
            all_values=[["Date", "Problem"]],
            new_rows=[["12/9/2026", "Two Sum"]],
            dry_run=True,
        )

        worksheet.append_rows.assert_not_called()
        self.assertEqual(rows, [])

    def test_sort_sheet_moves_complete_rows_together(self):
        worksheet = Mock()
        all_values = [
            ["Date", "problem link", "type", "pattern", "notes"],
            ["12/19/2026", "late-link", "late-type", "late-pattern", "late-note"],
            ["5/18/2026", "middle-link", "middle-type", "middle-pattern", "middle-note"],
            ["1/1/2026", "early-link", "early-type", "early-pattern", "early-note"],
        ]

        changed = lc_excel_sync.sort_sheet_ascending(worksheet, all_values)

        self.assertTrue(changed)
        worksheet.update.assert_called_once_with(
            "A1:E4",
            [
                ["Date", "problem link", "type", "pattern", "notes"],
                ["1/1/2026", "early-link", "early-type", "early-pattern", "early-note"],
                ["5/18/2026", "middle-link", "middle-type", "middle-pattern", "middle-note"],
                ["12/19/2026", "late-link", "late-type", "late-pattern", "late-note"],
            ],
            value_input_option="USER_ENTERED",
        )

    def test_duplicate_rows_are_not_appended(self):
        worksheet = Mock()

        lc_excel_sync.filter_and_append_new_rows(
            worksheet=worksheet,
            all_values=[
                ["Date", "problem link", "type", "pattern", "notes"],
                ["12/9/2026", "https://leetcode.com/problems/two-sum/", "LeetCode", "", ""],
            ],
            new_rows=[["12/9/2026", "https://leetcode.com/problems/two-sum/", "LeetCode", "", ""]],
            dry_run=False,
        )

        worksheet.append_rows.assert_not_called()


class TestDailyFallback(unittest.TestCase):
    @patch.object(lc_excel_sync.logger, "info")
    @patch.object(lc_excel_sync, "filter_and_append_new_rows")
    @patch.object(lc_excel_sync, "fetch_github_rows", return_value=[])
    @patch.object(lc_excel_sync, "fetch_accepted_submissions", return_value=[])
    @patch.object(lc_excel_sync, "read_sheet")
    def test_no_placeholder_fallback_is_added(
        self,
        read_sheet,
        fetch_accepted,
        fetch_github,
        filter_rows,
        append_log,
    ):
        worksheet = Mock()
        read_sheet.return_value = (
            worksheet,
            [["Date", "problem link", "type", "pattern", "notes"],
             ["12/7/2026", "Earlier problem", "LeetCode", "", ""]],
        )

        lc_excel_sync.main(dry_run=False)

        filter_rows.assert_called_once()
        new_rows = filter_rows.call_args.args[2]
        self.assertEqual(new_rows, [])


class TestAlgorithmsDailyRepair(unittest.TestCase):
    @patch.object(repairs, "daily_algorithms_rows_for_range")
    def test_dry_run_returns_only_missing_rows(self, daily_rows_for_range):
        worksheet = Mock()
        daily_rows_for_range.return_value = [
            ["12/18/2026", "https://github.com/Apjo/algorithms_and_datastructures/commit/new", "LC POTD", "", ""],
            ["12/19/2026", "https://github.com/Apjo/algorithms_and_datastructures/commit/existing", "LC POTD", "", ""],
        ]
        all_values = [
            ["Date", "problem link", "type", "pattern", "notes"],
            ["12/19/2026", "https://github.com/Apjo/algorithms_and_datastructures/commit/existing", "LC POTD", "", ""],
        ]

        result = repairs.repair_algorithms_daily_rows(worksheet, all_values, dry_run=True)

        worksheet.append_row.assert_not_called()
        self.assertEqual(result, [daily_rows_for_range.return_value[0]])


class TestAlgorithmsDailyLeetCodeFiles(unittest.TestCase):
    def test_extracts_filename_date_and_text(self):
        filename = "src/dsa/python/_2026/nov_24.py"

        daily = lc_excel_sync.algorithms_daily_leetcode_from_filename(
            "Apjo",
            "algorithms_and_datastructures",
            filename,
        )

        self.assertEqual(
            daily,
            ("11/24/2026", "Solved daily LC problem for 2026_11_24"),
        )

    def test_ignores_daily_rule_for_beyondctci_repository(self):
        daily = lc_excel_sync.algorithms_daily_leetcode_from_filename(
            "Apjo",
            "beyondctci-code-submissions",
            "src/dsa/python/_2026/nov_24.py",
        )

        self.assertIsNone(daily)


if __name__ == "__main__":
    unittest.main()
