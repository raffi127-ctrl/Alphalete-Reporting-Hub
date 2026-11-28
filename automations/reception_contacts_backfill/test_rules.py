import datetime as dt
import unittest

from automations.reception_contacts_backfill import run as B
from automations.reception_contacts_cleanup import run as CLEAN


def rep(first, last, phone="", email="", roster="active", start="11-09-2026"):
    return {"first": first, "last": last, "phone": phone, "email": email,
            "roster": roster, "start": start}


def placed(*a):
    return [r for r in B.plan(*a) if r["status"] != "unmatched"]


class WeekTabs(unittest.TestCase):
    def test_two_newest_not_far_future(self):
        titles = ["Sales Board WE 11.15", "Sales Board WE 11.29", "Sales Board WE 11.22",
                  "Line Up", "Sales Board WE 12.13"]
        self.assertEqual(B.week_tabs(titles, dt.date(2026, 11, 28)),
                         ["Sales Board WE 11.29", "Sales Board WE 11.22"])

    def test_year_wrap(self):
        titles = ["Sales Board WE 12.27", "Sales Board WE 1.3"]
        self.assertEqual(B.week_tabs(titles, dt.date(2027, 1, 1)),
                         ["Sales Board WE 1.3", "Sales Board WE 12.27"])


BOARD_ROWS = [
    ["", "      ", "      ", "RUNNING WEEK TOTALS", "Trainer", "Email"],
    ["", "", "", "", "", ""],
    [" ", "#", "WE 11/23 - 11/29", "Total Apps", "REP", ""],
    ["", "1", "Brian Sigman (Wk 3)", "1.00", "Travis Smith", "briman99777@gmail.com"],
    ["", "2", "Bryson Knowles", "1.00", "Ana Griffin", ""],
    ["", "3", "Chrisjen Davis (Wk 3)", "0.00", "Willie Henderson", "Chrisjen2828@gmail.com"],
    ["", "4", "Roman Albert", "", "", ""],
    ["", "5", "Eric (Lioney) Garcia (Wk 2)", "", "", "lioneygarcia11@yahoo.com"],
    ["", "6", "Old Guy", "", "", ""],
]


class BoardRows(unittest.TestCase):
    def test_columns_by_header_and_tags_dropped(self):
        got = B.board_reps(BOARD_ROWS)
        self.assertEqual(got[0], {"cell": "Brian Sigman (Wk 3)", "keys": ["brian sigman"],
                                  "email": "briman99777@gmail.com"})
        self.assertEqual(got[4]["keys"], ["eric garcia", "lioney garcia"])
        self.assertNotIn("travis smith", [k for r in got for k in r["keys"]])

    def test_no_header_refuses(self):
        with self.assertRaises(RuntimeError):
            B.board_reps([["a", "b"], ["Brian Sigman"]])


class Plan(unittest.TestCase):
    board = B.board_reps(BOARD_ROWS)

    def test_found_by_board_email_even_if_ownerville_name_differs(self):
        rows = B.plan(self.board, [rep("Lioney", "Garcia", "(214) 555-0199",
                                       "lioneygarcia11@yahoo.com")], {}, {}, {})
        got = [r for r in rows if r["status"] == "add"]
        self.assertEqual([(r["name"], r["phone"]) for r in got],
                         [("Lioney Garcia", "2145550199")])

    def test_board_rep_ownerville_cannot_place_is_only_logged(self):
        rows = B.plan(self.board, [], {}, {}, {})
        self.assertEqual({r["status"] for r in rows}, {"unmatched"})
        self.assertEqual(len(rows), 6)

    def test_missing_rep_is_added(self):
        rows = placed(self.board, [rep("Brian", "Sigman", "(972) 951-1105", "b@x.com")],
                      {}, {}, {})
        self.assertEqual([(r["name"], r["status"], r["phone"]) for r in rows],
                         [("Brian Sigman", "add", "9729511105")])

    def test_saved_by_phone_or_email_is_left_alone(self):
        reps = [rep("Brian", "Sigman", "972-951-1105"), rep("Bryson", "Knowles", "", "k@x.com")]
        rows = placed(self.board, reps, {"9729511105": "Brian S"}, {"k@x.com": "BK"}, {})
        self.assertEqual({r["status"] for r in rows}, {"exists"})

    def test_same_name_other_number_is_never_a_second_card(self):
        rows = placed(self.board, [rep("Brian", "Sigman", "972-951-1105")], {}, {},
                      {"brian sigman": "Brian Sigman"})
        self.assertEqual(rows[0]["status"], "check")

    def test_placeholder_phone_does_not_count_as_a_second_number(self):
        reps = [rep("Chrisjen", "Davis", "(414) 801-2063", "chrisjen2828@gmail.com"),
                rep("Chrisjen", "Davis", "(111) 111-1111", "chrisjen2828@gmail.co",
                    roster="inactive")]
        rows = placed(self.board, reps, {}, {}, {})
        self.assertEqual((rows[0]["status"], rows[0]["phone"]), ("add", "4148012063"))

    def test_two_real_phones_is_skipped(self):
        reps = [rep("Bryson", "Knowles", "469-610-1233"), rep("Bryson", "Knowles", "469-000-1234")]
        self.assertEqual(placed(self.board, reps, {}, {}, {})[0]["status"], "skip")

    def test_only_active_reps_and_only_board_names(self):
        reps = [rep("Old", "Guy", "214-555-0101", roster="inactive"),
                rep("Not", "OnBoard", "214-555-0102")]
        self.assertEqual(placed(self.board, reps, {}, {}, {}), [])

    def test_suffix_on_ownerville_name(self):
        rows = placed(self.board, [rep("Roman", "Albert RT", "915-303-0218")], {}, {}, {})
        self.assertEqual(rows[0]["status"], "add")


class NoteSurvivesMonthlyCleanup(unittest.TestCase):
    def test_backfilled_card_is_kept_by_cleanup(self):
        row = {"first": "Brian", "last": "Sigman", "phone": "9729511105", "email": "b@x.com"}
        body = B.person_body(row, "WE 11.29", dt.date(2026, 11, 28))
        contact = dict(body, names=[{"displayName": "Brian Sigman"}])
        ov = [rep("Brian", "Sigman", "972-951-1105", "b@x.com", roster="inactive",
                  start="08-01-2025")]
        by_p, by_e = CLEAN.ov_index(ov)
        verdict, _ = CLEAN.decide(contact, today=dt.date(2027, 6, 1), labels=[],
                                  board=set(), ov_by_phone=by_p, ov_by_email=by_e)
        self.assertEqual(verdict, "keep")
        self.assertIsNone(CLEAN.interview_date(body["biographies"][0]["value"]))


if __name__ == "__main__":
    unittest.main()
