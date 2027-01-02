"""The weekly PNL: arithmetic, who is on it, when it runs. No browser, no Google."""
import datetime as dt
import unittest
from unittest import mock

from automations.icd_alerts import pnl as P
from automations.icd_alerts import pnl_sheet as S
from automations.icd_alerts import pnl_week as W

APEX = (
    "﻿Company,Alphalete\n"
    "Pay Period,11/22/2026 - 11/28/2026\n"
    "Owner\n"
    "First Name,Last Name,Gross Pay\n"
    "Jairo,Ruiz,\"1,000.00\"\n"
    "Total,,1000\n"
    "Office Admins\n"
    "First Name,Last Name,Gross Pay\n"
    "Some,Admin,500\n"
    "Total,,500\n"
    "Sales Reps\n"
    "First Name,Last Name,Gross Pay\n"
    "Jane,Doe,400\n"
    "Bob,Smith,100\n"
    "Other,Office,999\n"
    "Zero,Pay,0\n"
    "Total,,1499\n"
    "Contractors\n"
    "First Name,Last Name,Gross Pay\n"
    "Ann,Lee,50\n"
    "Total,,50\n"
    "Company Total,,3049\n"
)
WE = dt.date(2026, 11, 29)
DD = {"Jane Marie Doe": 1000.0, "Bob Smith": 0.0, "Ann Lee": 200.0,
      "Not Paid": 300.0, "Zero Pay": 0.0, P.NO_REP: 80.0}


class Arithmetic(unittest.TestCase):
    def setUp(self):
        per, apex = W.apex_sections(APEX)
        self.per = per
        self.w = W.build(WE, per, DD, apex, "Jairo Ruiz")
        self.rows = {r[0]: r for r in self.w.rows}

    def test_period_read(self):
        self.assertEqual(self.per, (dt.date(2026, 11, 22), dt.date(2026, 11, 28)))

    def test_profit_is_brought_in_minus_paid_times_112(self):
        self.assertEqual(self.rows["Jane Marie Doe"][1:4], (1000.0, 400.0, 552.0))

    def test_contractors_count_as_reps(self):
        self.assertEqual(self.rows["Ann Lee"][2], 50.0)

    def test_owner_is_on_it_with_his_pay(self):
        # Raf via Maud 2026-12-07: the owner's pay goes on the PNL.
        self.assertEqual(self.rows["Jairo Ruiz (owner)"][1:4], (0.0, 1000.0, -1120.0))
        self.assertTrue(self.w.owner_found)

    def test_other_offices_and_admins_stay_off(self):
        self.assertNotIn("Other Office", self.rows)
        self.assertNotIn("Some Admin", self.rows)

    def test_nothing_in_nothing_paid_is_left_off(self):
        self.assertNotIn("Zero Pay", self.rows)

    def test_dd_rep_with_no_pay_line_is_kept_and_named(self):
        self.assertEqual(self.rows["Not Paid"][1:5],
                         (300.0, 0.0, 300.0, "not in Apex this week"))
        self.assertIn("Not Paid", self.w.not_in_apex)

    def test_totals(self):
        self.assertEqual(self.w.brought_in, 1580.0)      # 1000+0+200+300 + 80 no-rep
        self.assertEqual(self.w.paid, 1550.0)            # 400+100+50+1000
        self.assertEqual(self.w.office_pnl, round(1580 - 1550 * 1.12, 2))

    def test_grid_shape(self):
        g = W.grid(self.w)
        self.assertEqual(g[3][:4], ["Name", "Brought In", "Got Paid", "Profit/Loss"])
        self.assertEqual(g[-1][0], "PNL Office")
        self.assertEqual(g[-5], ["", "", "", "", ""])
        self.assertTrue(all(len(r) == 5 for r in g))

    def test_summary_line_has_no_money(self):
        line = W.summary_line(self.w)
        self.assertNotIn("$", line)
        self.assertNotIn("1000", line)


class AllPaidWithoutOwner(unittest.TestCase):
    def test_owner_not_in_apex_is_said(self):
        per, apex = W.apex_sections(APEX.replace("Jairo,Ruiz", "Someone,Else"))
        w = W.build(WE, per, {"Jane Doe": 10.0}, apex, "Jairo Ruiz")
        self.assertFalse(w.owner_found)
        self.assertIn("owner NOT found", W.summary_line(w))


class NearNames(unittest.TestCase):
    """Colten 2027-01-02: Apex keeps a shorter name than the DD."""
    DD = {"Ana Mora Diaz": 500.0, "Eva Paz-Rios": 400.0, "Leo Admin": 300.0,
          "Nobody Here Known": 200.0, "Jo Kim Lee": 100.0, "Jo Kim Park": 100.0}
    APEX = {"Owner": {"Jairo Ruiz": 1000.0},
            "Office Admins": {"Leo Admin": 50.0, "Other Admin": 70.0},
            "Sales Reps": {"Ana Mora": 200.0, "Eva Paz": 100.0, "Jo Kim": 90.0,
                           "Jairo Ruiz (D2D)": 250.0},
            "Contractors": {}}

    def rows(self, **k):
        w = W.build(WE, None, self.DD, self.APEX, "Jairo Ruiz", **k)
        return w, {r[0]: r for r in w.rows}

    def test_shorter_name_is_paired_and_said(self):
        _, r = self.rows(near=True)
        self.assertEqual(r["Ana Mora Diaz"][2:], (200.0, 276.0, "in Apex as Ana Mora"))
        self.assertEqual(r["Eva Paz-Rios"][2], 100.0)

    def test_two_people_it_could_be_means_neither(self):
        w, r = self.rows(near=True)
        self.assertEqual(r["Jo Kim Lee"][2], 0.0)
        self.assertEqual(w.not_in_apex,
                         ["Jo Kim Lee", "Jo Kim Park", "Nobody Here Known"])

    def test_a_name_another_rep_already_has_is_not_reused(self):
        dd = {"Ana Mora": 10.0, "Ana Mora Diaz": 20.0}
        w = W.build(WE, None, dd, self.APEX, "Jairo Ruiz", near=True)
        self.assertEqual(w.not_in_apex, ["Ana Mora Diaz"])

    def test_dd_rep_paid_as_admin(self):
        _, r = self.rows(near=True)
        self.assertEqual(r["Leo Admin"][2], 50.0)
        self.assertNotIn("Other Admin", r)

    def test_owner_second_line_counts_and_is_said(self):
        _, r = self.rows(near=True)
        self.assertEqual(r["Jairo Ruiz (owner)"][2], 1250.0)
        self.assertIn("(D2D)", r["Jairo Ruiz (owner)"][4])

    def test_off_by_default(self):
        w, r = self.rows()
        self.assertEqual(r["Ana Mora Diaz"][2], 0.0)
        self.assertEqual(r["Jairo Ruiz (owner)"][2], 1000.0)
        self.assertEqual(len(w.not_in_apex), 6)


class When(unittest.TestCase):
    ok = {"apex_ok_v2": "2026-12-02"}

    def at(self, y, m, d, h):
        return dt.datetime(y, m, d, h)

    def test_not_before_thursday_afternoon(self):
        self.assertFalse(P.week_due(self.ok, self.at(2026, 12, 9, 16)))    # Wed
        self.assertFalse(P.week_due(self.ok, self.at(2026, 12, 10, 10)))   # Thu am
        self.assertTrue(P.week_due(self.ok, self.at(2026, 12, 10, 15)))    # Thu 3pm
        self.assertTrue(P.week_due(self.ok, self.at(2026, 12, 13, 11)))    # Sun

    def test_once_a_week(self):
        s = dict(self.ok, sheet_done_thu="2026-12-10")
        self.assertFalse(P.week_due(s, self.at(2026, 12, 12, 11)))
        self.assertTrue(P.week_due(s, self.at(2026, 12, 17, 16)))

    def test_not_before_apex_works(self):
        self.assertFalse(P.week_due({}, self.at(2026, 12, 10, 16)))

    def test_jairo_is_on(self):
        self.assertIn("jairo15", P.PNL_SHEET_KEYS)
        self.assertIn("colten", P.PNL_SHEET_KEYS)


class Run(unittest.TestCase):
    def _run(self, allowed=True):
        rec = {"office_key": "jairo15", "owner": "Jairo Ruiz"}
        faults = []
        with mock.patch.object(P.C, "active_enrollments", return_value=[rec]), \
                mock.patch.object(P, "_load", return_value={}), \
                mock.patch.object(P, "_save"), \
                mock.patch.object(S, "allowed", return_value=allowed), \
                mock.patch("automations.icd_alerts.autoprompt.offer", return_value=True), \
                mock.patch("automations.icd_alerts.relay.report_fault",
                           side_effect=lambda st, line, **k: faults.append((st, line))):
            P.run_week(log=lambda *_: None, now=dt.datetime(2026, 12, 10, 16))
        return faults

    def test_no_allow_opens_the_window_and_writes_nothing(self):
        with mock.patch.object(P, "read_apex") as ra:
            faults = self._run(allowed=False)
        ra.assert_not_called()
        self.assertEqual(faults[0][0], "pnl-week")
        self.assertIn("no Google Allow yet (Allow window opened)", faults[0][1])

    def test_written_line_has_link_and_no_money(self):
        import tempfile
        from pathlib import Path
        f = Path(tempfile.mkdtemp()) / "apex.csv"
        f.write_text(APEX, encoding="utf-8")
        wrote = {}
        with mock.patch.object(P, "read_apex", return_value=("ok", f)), \
                mock.patch.object(P, "read_dd", return_value=(True, "", "", {WE: DD})), \
                mock.patch.object(S, "write_week", side_effect=lambda o, we, g: (
                    wrote.update(owner=o, we=we, grid=g)
                    or "https://docs.google.com/spreadsheets/d/x")):
            faults = self._run()
        self.assertEqual(wrote["we"], WE)
        self.assertIn("written https://docs.google.com/spreadsheets/d/x", faults[0][1])
        self.assertNotIn("$", faults[0][1])


class Sheet(unittest.TestCase):
    def test_tab_names(self):
        y = dt.date.today().year
        self.assertEqual(S.tab_name(dt.date(y, 11, 29)), "WE 11.29")
        self.assertEqual(S.tab_name(dt.date(2025, 6, 15)), "WE 6.15.25")

    def test_only_its_own_files(self):
        self.assertEqual(S.SCOPE, "https://www.googleapis.com/auth/drive.file")

    def test_allow_window_is_offered(self):
        from automations.icd_alerts import autoprompt as AU
        self.assertEqual(AU.SYSTEMS["pnl_google"]["module"],
                         "automations.icd_alerts.pnl_sheet")


if __name__ == "__main__":
    unittest.main()
