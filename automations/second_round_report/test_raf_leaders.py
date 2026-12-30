"""Raf's office by-leader page: reading his Daily Update tabs (made-up rows)."""
import datetime as dt
import unittest

from automations.second_round_report import raf_leaders as RL

HDR = ["Date", "1st round Interviewer", "2nd Round Interviewer", "First Name", "Last Name", "Phone Number",
       "Status", "BOB \nDate", "Time Slot", "Email", "SHOWED TO DAY 1", "Ad applied to"]


class RafSheet(unittest.TestCase):
    def test_tabs(self):
        self.assertEqual(RL.tab_month("November -2026"), (2026, 11))
        self.assertEqual(RL.tab_month("Febuary-2026"), (2026, 2))
        self.assertIsNone(RL.tab_month("2nd Rds"))

    def test_statuses(self):
        self.assertEqual([RL.kind(s) for s in ("NO SHOW ", "BOB 1:30", "Leader said no: bad fit",
                                               "Declined - took a different offer", "LM2", "Letting me know", "")],
                         ["noshow", "bob", "leader_no", "declined", "waiting", "waiting", ""])

    def test_rows(self):
        vals = [HDR,
                ["12/29/26", "Admin", "Tiffani Brown", "A", "One", "2145550101", "BOB", "1/4", "1:00", "a@x.com", "", "ad"],
                ["12/29/26", "Admin", "tiffani brown", "B", "Two", "2145550102", "Leader said no", "", "", "", "", "ad"],
                ["12/29/26", "Admin", "", "C", "Three", "2145550103", "NO SHOW", "", "", "", "", "ad"],
                ["12/7/26", "Admin", "Bill Hirwa", "D", "Four", "2145550104", "BOB", "12/14", "", "", "YES", "ad"]]
        rows = RL.rows_from_tab(vals, (2026, 12))
        RL.leader_names(rows)
        a, b, c, d = rows
        self.assertEqual((a["accepted"], a["offered"], a["orient"]), (True, True, dt.date(2027, 1, 4)))
        self.assertEqual((b["showed"], b["offered"], b["not_offered"]), (True, False, True))
        self.assertEqual((c["showed"], c["noshow"]), (False, True))
        self.assertEqual((d["ns_showed"], d["ns_marked"]), (True, True))
        self.assertEqual({a["shown"], b["shown"]}, {"Tiffani Brown"})


if __name__ == "__main__":
    unittest.main()
