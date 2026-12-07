import unittest

from automations.ov_sales_board import spectrum as S

ROSTER = [
    {"pk": "101", "name": "Aric Dale", "email": "a@x", "start": "11-13-2026", "retired": "", "roster": "active"},
    {"pk": "102", "name": "Zyon Wells McMillan", "email": "", "start": "11-25-2026", "retired": "", "roster": "active"},
    {"pk": "103", "name": "Jay Turnage", "email": "", "start": "11-18-2026", "retired": "12-06-2026", "roster": "inactive"},
    {"pk": "104", "name": "Jordan Garcia", "email": "", "start": "", "retired": "", "roster": "active"},
    {"pk": "105", "name": "Jordan Garcia", "email": "", "start": "", "retired": "", "roster": "active"},
]


class Names(unittest.TestCase):
    def test_last_first(self):
        self.assertEqual(S.first_last("Dale, Aric"), "Aric Dale")
        self.assertEqual(S.first_last("Aric  Dale"), "Aric Dale")

    def test_dates(self):
        self.assertEqual(S.to_iso("11/17/2026"), "2026-11-17")
        self.assertEqual(S.to_iso("11-30-2026"), "2026-11-30")
        self.assertEqual(S.to_iso(46362), "2026-12-06")
        self.assertEqual(S.to_iso(""), "")

    def test_roster_match(self):
        r = S.Roster(ROSTER)
        self.assertEqual(r.find("Dale, Aric")["pk"], "101")
        self.assertEqual(r.find("Zyon Wells")["pk"], "102")         # second surname
        self.assertEqual(r.find("Turnage, Jay")["pk"], "103")       # only an inactive one: still him
        self.assertIsNone(r.find("Jordan Garcia"))                  # two live people: don't guess
        self.assertIsNone(r.find("Nobody Here"))
        two_lists = S.Roster([dict(ROSTER[0]), dict(ROSTER[0], roster="lead")])
        self.assertEqual(two_lists.find("Dale, Aric")["pk"], "101")   # same person on two lists
        self.assertEqual(r.find("Dale, Aric")["pk"], r.find("Aric, Dale")["pk"])   # OpenDoor's swapped names


class Kinds(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(S.kind_of("Internet", "Spectrum Internet Premier"), "int")
        self.assertEqual(S.kind_of("Mobile", "Unlimited"), "nl")
        self.assertEqual(S.kind_of("Video", "Spectrum TV Select"), "dtv")
        self.assertEqual(S.kind_of("", ""), "")


class Block(unittest.TestCase):
    def test_build(self):
        knocks = [{"rep": "Dale, Aric", "date": "2026-12-01", "doors": 74, "tt": 15},
                  {"rep": "Dale, Aric", "date": "2026-12-01", "doors": 6, "tt": 1},
                  {"rep": "Moore, Kaniyah", "date": "2026-12-02", "doors": 10, "tt": 2},
                  {"rep": "Dale, Aric", "date": "2026-10-01", "doors": 9, "tt": 9}]      # before knock_from
        lines = [{"Rep": "Aric Dale", "Sale Date": "12/01/2026", "Product Type": "Internet", "Status": "Pending"},
                 {"Rep": "Aric Dale", "Sale Date": "12/01/2026", "Product Type": "Mobile", "Status": "Installed"},
                 {"Rep": "Aric Dale", "Sale Date": "12/02/2026", "Product Type": "Internet",
                  "Status": "Canceled", "Cancel Date": "12/04/2026"},
                 {"Rep": "Aric Dale", "Sale Date": "12/02/2026", "Product Type": "???", "Status": "Pending"}]
        b = S.build(S.Roster(ROSTER), knocks, lines, knock_from="2026-11-01", sales_from="2026-11-01")
        self.assertIn(["101", "2026-12-01", 80, 16], b["knocks"])
        self.assertIn(["sp:kaniyah moore", "2026-12-02", 10, 2], b["knocks"])
        self.assertNotIn("2026-10-01", [k[1] for k in b["knocks"]])
        self.assertIn(["101", "2026-12-01", 1, 0, 1, 0], b["sales"])
        self.assertIn(["101", "2026-12-02", 1, 0, 0, 0], b["sales"])     # canceled still sold that day
        self.assertIn(["101", "2026-12-04", 0, 0, 0, 1], b["sales"])     # ...and a Cx on the cancel date
        self.assertEqual(b["skippedLines"], 1)
        self.assertEqual(b["people"]["101"]["start"], "2026-11-13")
        self.assertEqual(b["unmatched"]["knocks"], ["Kaniyah Moore"])
        self.assertEqual(b["people"]["sp:kaniyah moore"]["name"], "Kaniyah Moore")


if __name__ == "__main__":
    unittest.main()
