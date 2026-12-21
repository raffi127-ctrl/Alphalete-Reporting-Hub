"""python -m unittest automations.admin_bookings.test_run"""
import datetime as dt
import unittest

from automations.admin_bookings import run

SEC = "FIRST INTERVIEWS\tBrought on Board: 0 | Interview Completed: "
HDR = ["SECTION", SEC, "Time", "First Name", "Last Name", "Phone", "Cell Phone",
       "Email", "Rating", "Booked by", "Job Board", "Show Up", "Done By",
       "Vetted By", "Remove", "Follow Up Status", "Follow Up By",
       "Follow Up Time", "", "Action"]


def row(slot, booked, show, done="SELECT=None", fus="SELECT=None"):
    return ["ROW", SEC, slot, "A", "B", "555-0100", "", "a@example.com", "",
            booked, "Indeed", show, done, "", "", fus, "", "", "", "Pause"]


class FirstRowsTest(unittest.TestCase):
    def test_reads_first_interviews_only_and_no_names(self):
        day = dt.date(2026, 12, 14)
        raw = [["SECTION", "SECOND INTERVIEWS", "Time", "First Name"],
               ["ROW", "SECOND INTERVIEWS", "9:00 AM", "C"],
               HDR,
               row("9:45 AM", "AI Messaging at 12/14 07:02 AM", "Yes No ; (x)1 ; ( )2",
                   done="SELECT=Some One"),
               row("1:00 PM", "Some Admin at 12/13 04:10 PM", "Yes No ; ( )1 ; (x)2",
                   fus="SELECT=Late Join"),
               row("3:00 PM", "Some Admin at 12/14 09:00 AM", "Yes No ; ( )1 ; ( )2")]
        got = run.first_rows(day, raw)
        self.assertEqual(len(got), 3)
        self.assertEqual(got[0], ["2026-12-14", "9:45 AM", "AI Messaging at 12/14 07:02 AM",
                                  "yes", "Indeed", "", "Some One"])
        self.assertEqual(got[1][3], "no")
        self.assertEqual(got[1][5], "Late Join")
        self.assertEqual(got[2][3], "")
        flat = " ".join(c for r in got for c in r)
        for leak in ("555-0100", "a@example.com"):
            self.assertNotIn(leak, flat)

    def test_moved_on_means_showed(self):
        self.assertEqual(run.show_up("2nd On Nov 25"), "yes")
        self.assertEqual(run.show_up("First Day of Sales"), "yes")
        self.assertEqual(run.show_up(""), "")


if __name__ == "__main__":
    unittest.main()
