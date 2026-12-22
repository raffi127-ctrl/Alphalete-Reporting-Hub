import datetime as dt
import unittest

from automations.daily_update_audit import audit as A
from automations.raf_daily_update import layout as RL

DAY = dt.date(2026, 12, 8)

DREW_HDR = ["", "1st round Interviewer", "LEAD REP", "2nd Round Interviewer",
            "First Name", "Last Name", "Follow Up Status", "BOB \nDate",
            "Phone Number", "SHOWED TO DAY 1", "", "", "MONTHLY TOTALS", "x"]
VINCENT_HDR = ["Date", "1st round Interviewer", "2nd Round Interviewer",
               "First Name", "Last Name", "Email", "Phone Number",
               "Follow Up Status", "BOB \nDate", "SHOWED\nTO DAY 1", "", "",
               "MONTHLY TOTALS"]


def exp(first, last, status, bob="", phone=""):
    return {"first": first, "last": last, "status": status, "bob_date": bob,
            "phone": phone}


def typed(first, last, status, bob="", phone="", row=2):
    return {"first": first, "last": last, "status": status, "bob_date": bob,
            "phone": phone, "_row": row}


class Resolve(unittest.TestCase):
    def test_drew_blank_date_header(self):
        lay = A.resolve(DREW_HDR)
        self.assertEqual(lay["date"], 0)
        self.assertEqual(lay["status"], 6)
        self.assertEqual(lay["first"], 4)
        self.assertNotIn("x", lay)           # stops at MONTHLY TOTALS

    def test_vincent(self):
        lay = A.resolve(VINCENT_HDR)
        self.assertEqual((lay["date"], lay["status"], lay["bob_date"]),
                         (0, 7, 8))

    def test_missing_status_column_raises(self):
        with self.assertRaises(ValueError):
            A.resolve(["Date", "First Name", "Last Name"])

    def test_sheet_rows_only_that_day(self):
        lay = A.resolve(DREW_HDR)
        grid = [DREW_HDR,
                ["12/8/26", "Kamila", "Drew", "Drew", "Ana", "Lopez", "BOB",
                 "12/14", "1407"],
                ["12/7/26", "Kamila", "Drew", "Drew", "Bo", "Ray", "BOB"],
                ["12/8/26", "", "", "", "", "", ""]]
        rows = A.sheet_rows(grid, lay, DAY)
        self.assertEqual([(r["first"], r["_row"]) for r in rows], [("Ana", 2)])


class Audit(unittest.TestCase):
    def kinds(self, fs):
        return [(f.kind, f.name) for f in fs]

    def test_all_good(self):
        fs = A.audit([exp("Ana", "Lopez", RL.BOB, "12/14")],
                     [typed("Ana", "Lopez", "BOB", "12/14/26")])
        self.assertEqual(fs, [])

    def test_missing_and_extra(self):
        fs = A.audit([exp("Ana", "Lopez", RL.LEADER_NO)],
                     [typed("Bo", "Ray", "Leader said no")])
        self.assertEqual(self.kinds(fs), [(A.MISSING, "Ana Lopez"),
                                          (A.EXTRA, "Bo Ray")])

    def test_typo_matched_by_phone(self):
        fs = A.audit([exp("Jonathan", "Smith", RL.BOB, "12/14", "14075551234")],
                     [typed("Jon", "Smyth", "BOB", "12/14", "407-555-1234")])
        self.assertEqual(fs, [])

    def test_typo_matched_by_initial_and_last(self):
        fs = A.audit([exp("Jonathan", "Smith", RL.NO_SHOW)],
                     [typed("Jon", "Smith", "NO SHOW")])
        self.assertEqual(fs, [])

    def test_status_contradiction(self):
        fs = A.audit([exp("Ana", "Lopez", RL.BOB, "12/14")],
                     [typed("Ana", "Lopez", "NO SHOW")])
        self.assertEqual(self.kinds(fs), [(A.STATUS, "Ana Lopez")])
        self.assertIn("NO SHOW", fs[0].detail)

    def test_pending_call_blank_or_lm_is_fine(self):
        for st in ("", "LM", "BOB", "Letting me know"):
            fs = A.audit([exp("Ana", "Lopez", RL.TO_CALL)],
                         [typed("Ana", "Lopez", st, "12/14")])
            self.assertEqual(fs, [], st)

    def test_pending_call_but_sheet_says_no_show(self):
        fs = A.audit([exp("Ana", "Lopez", RL.TO_CALL)],
                     [typed("Ana", "Lopez", "NO SHOW")])
        self.assertEqual(self.kinds(fs), [(A.STATUS, "Ana Lopez")])

    def test_bob_without_date(self):
        fs = A.audit([exp("Ana", "Lopez", RL.BOB, "12/14")],
                     [typed("Ana", "Lopez", "BOB", "")])
        self.assertEqual(self.kinds(fs), [(A.BOB_DATE, "Ana Lopez")])

    def test_bob_wrong_date(self):
        fs = A.audit([exp("Ana", "Lopez", RL.BOB, "12/14")],
                     [typed("Ana", "Lopez", "BOB", " Monday 12/15")])
        self.assertIn("12/15", fs[0].detail)

    def test_office_without_no_show_rows_skips_missing_no_shows(self):
        e = [exp("Ana", "Lopez", RL.NO_SHOW), exp("Bo", "Ray", RL.BOB, "12/14")]
        fs = A.audit(e, [], logs_no_shows=False)
        self.assertEqual(self.kinds(fs), [(A.MISSING, "Bo Ray")])
        fs = A.audit(e, [])
        self.assertEqual(len(fs), 2)

    def test_typed_under_interview_day_is_not_missing(self):
        # Casey Greco: BOB'd 12/8, interviewed (and typed) on 12/7.
        near = [dict(typed("Casey", "Greco", "BOB", "12/14", row=1983),
                     _day=dt.date(2026, 12, 7))]
        fs = A.audit([exp("Casey", "Greco", RL.BOB, "12/14")], [], near)
        self.assertEqual(fs, [])

    def test_typed_without_a_date(self):
        # Eve 2026-12-22: the row was there, only its Date cell was blank.
        lay = A.resolve(VINCENT_HDR)
        blank = ["", "", "Lead", "Ana", "Lopez", "", "", "Leader said no"]
        grid = [VINCENT_HDR, blank, ["12/8/26"] + blank[1:3] + ["Bo", "Ray"],
                [""] * 8]
        undated = A.rows_undated(grid, lay)
        self.assertEqual([r["_row"] for r in undated], [2])
        fs = A.audit([exp("Ana", "Lopez", RL.LEADER_NO),
                      exp("Cy", "Diaz", RL.LEADER_NO)], [], undated=undated)
        self.assertEqual(self.kinds(fs), [(A.MISSING, "Cy Diaz"),
                                          (A.NO_DATE, "Ana Lopez")])
        self.assertIn("Ana Lopez (row 2) — on the sheet, but the date is "
                      "blank", A.report("V", DAY, 2, 0, fs))

    def test_rescheduled_no_show_is_not_a_mistake(self):
        # Darlene Vidal (Vincent): no-show 12/15, AppStream moved her to 12/16.
        from unittest import mock
        from automations.daily_update_audit import config as C
        from automations.daily_update_audit import run as R
        later = [{"first": "Darlene", "last": "Vidal", "phone": ""}]
        o = C.office("vincent")

        def go(status, found):
            with mock.patch.object(R, "read_later_rosters", **found) as m:
                t = [typed("Darlene", "Vidal", status, row=81)]
                return R.find_mistakes(o, DAY, [], t, []), m.call_count
        self.assertEqual(go("NO SHOW", {"return_value": later}), ([], 1))
        # nobody by that name later, or AppStream down -> still flagged
        self.assertEqual(len(go("NO SHOW", {"return_value": []})[0]), 1)
        self.assertEqual(
            len(go("NO SHOW", {"side_effect": RuntimeError("x")})[0]), 1)
        # BOB typed on the wrong day is a real mistake: no lookup at all
        fs, calls = go("BOB", {"return_value": later})
        self.assertEqual((len(fs), calls), (1, 0))

    def test_rows_near(self):
        lay = A.resolve(VINCENT_HDR)
        grid = [VINCENT_HDR,
                ["12/7/26", "", "", "Casey", "Greco", "", "", "BOB"],
                ["12/8/26", "", "", "Ana", "Lopez", "", "", "BOB"],
                ["11/1/26", "", "", "Old", "Row", "", "", "BOB"]]
        self.assertEqual([r["first"] for r in A.rows_near(grid, lay, DAY)],
                         ["Casey"])

    def test_report_text(self):
        self.assertIn("All good", A.report("Drew Tepper", DAY, 1, 1, []))
        fs = A.audit([exp("Ana", "Lopez", RL.BOB, "12/14")], [])
        txt = A.report("Drew Tepper", DAY, 1, 0, fs)
        self.assertIn("1 person is missing from the sheet", txt)
        self.assertNotIn("AppStream: 1", txt)  # no counts line
        self.assertIn("Ana Lopez", txt)


    def test_dm_goes_to_owner_admin_and_eve(self):
        from automations.daily_update_audit import config as C
        from automations.daily_update_audit import run as R
        self.assertEqual(R.dm_users(C.office("vincent")),
                         "U09K1SXDZK2,U0CKSM4E5Q8")  # owner + admin, no Eve
        # no admin on file -> owner + Eve
        o = C.Office(key="x", owner="X", appstream_id="1", sheet="s",
                     owner_slack="U1")
        self.assertEqual(R.dm_users(o), "U1," + C.EVE)
        # Lucy ECO offices are Megan's auditor, not this one
        self.assertIsNone(C.office("drew"))


    def test_same_person_not_sent_two_nights(self):
        import datetime as dt
        from automations.daily_update_audit import config as C
        from automations.daily_update_audit import run as R
        o = C.office("vincent")
        f = A.Finding(kind="missing", name="Matthew  Delay", detail="x")
        sent = {R._key(o, f): "2026-12-09"}
        self.assertEqual(R.not_sent_yet(o, [f], dt.date(2026, 12, 10), sent), [])
        self.assertEqual(R.not_sent_yet(o, [f], dt.date(2026, 12, 20), sent), [f])


if __name__ == "__main__":
    unittest.main()
