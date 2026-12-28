import datetime as dt
import unittest

from carlos_sterling import report as R


class Report(unittest.TestCase):
    def test_recent_keeps_full_name_inside_window_newest_first(self):
        done = {"status": "Archived Order", "result": "Pass", "package": "Elite"}
        rows = [dict(done, candidateName="Doe, Jane", createdDate="2026-03-01", id="1"),
                dict(done, candidateName="Doe, Jane Marie", createdDate="11/02/2026", id="2"),
                dict(done, candidateName="Doe, Jane", createdDate="2025-01-01", id="3"),
                dict(done, candidateName="Roe, Jane", createdDate="2026-11-02", id="4"),
                dict(done, candidateName="Doe, Jane", createdDate="2026-12-01", id="5",
                     status="Expired Invite", result=""),
                dict(done, candidateName="Doe, Jane", createdDate="2026-12-02", id="6",
                     package="4 Panel Drug Screen", status="Completed", result="Clear")]
        got = R.recent(rows, "Jane", "Doe", 365, today=dt.date(2026, 12, 28))
        self.assertEqual([r["id"] for r in got], ["2", "1"])

    def test_only_reading_words_are_clicked(self):
        for ok in ("View Report", "Download PDF", "Print", "Report"):
            self.assertTrue(R.safe(ok), ok)
        for no in ("Cancel Order", "Resend Invite", "Adjudicate", "New Order",
                   "Dispute", "Submit", "Overview", "Send Report"):
            self.assertFalse(R.safe(no), no)


if __name__ == "__main__":
    unittest.main()
