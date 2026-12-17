"""The big logs stay out of AUTOMATION MASTER (2026-12-17).

    python -m unittest automations.sms_audit.test_logs_book
"""
import pathlib
import unittest

from automations.day_orchestrator.control_books import LEGACY_BOOK
from automations.icd_sales_board import knocks_log
from automations.sms_audit import logs_book

ROOT = pathlib.Path(__file__).resolve().parents[1]


class BigLogsHaveTheirOwnBooks(unittest.TestCase):
    def test_every_pull_writes_the_logs_book(self):
        for f in ("analyze", "pull_log", "pull_activity", "pull_email_tracking",
                  "pull_call_list", "probe_calls", "backfill"):
            text = (ROOT / "sms_audit" / (f + ".py")).read_text(encoding="utf-8")
            self.assertNotIn(LEGACY_BOOK, text, f)
            self.assertIn("logs_book", text, f)
        for p in ("sms_thread_dump/run.py", "applicant_push/dump_activity.py"):
            text = (ROOT / p).read_text(encoding="utf-8")
            self.assertNotIn(LEGACY_BOOK, text, p)

    def test_knocks_writer_and_readers_agree(self):
        self.assertNotEqual(knocks_log.SHEET_ID, LEGACY_BOOK)
        self.assertNotEqual(knocks_log.SHEET_ID, logs_book.SHEET_ID)
        text = (ROOT / "lucy_recordings_sheet" / "run.py").read_text(encoding="utf-8")
        self.assertIn('KNOCKS_SSID, KNOCKS_TAB = "%s"' % knocks_log.SHEET_ID, text)


if __name__ == "__main__":
    unittest.main()
