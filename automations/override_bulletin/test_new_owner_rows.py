import unittest

from automations.override_bulletin import backtrack as B
from automations.override_bulletin import new_owner_rows as N

ROSTER = {"ana paz": (2, True, "Ana Paz"), "luis rey": (3, False, "Luis Rey"),
          "zoe sol": (4, True, "Zoe Sol")}


class NewOwnerRows(unittest.TestCase):
    def test_plan(self):
        add, act, unk = N.plan(
            ["Nora Gil", "Luis Rey", "Sin Plata"],
            {"nora gil": 10.0, "luis rey": 5.0, "ana paz": 3.0, "otro mas": 7.0,
             "sin plata": 0}, ROSTER, None)
        self.assertEqual(add, ["Nora Gil"])
        self.assertEqual(act, [(3, "Luis Rey")])
        self.assertEqual(unk, ["otro mas"])

    def test_row_stays_inside_the_total(self):
        self.assertEqual(N.insert_at("Nora Gil", ROSTER), 4)
        self.assertEqual(N.insert_at("Aaron A", ROSTER), 3)
        self.assertEqual(N.insert_at("Zz Top", ROSTER), 4)

    def test_copied_numbers_are_blanked_formulas_kept(self):
        reqs = N.insert_requests(1, 5, "Nora Gil", ["Ana", "YES", "=X4", "", 1, 2, "=Y4", 3])
        blanked = [(r["repeatCell"]["range"]["startColumnIndex"],
                    r["repeatCell"]["range"]["endColumnIndex"])
                   for r in reqs if "repeatCell" in r]
        self.assertEqual(blanked, [(4, 6), (7, 8)])


class RowsMovedWhileReading(unittest.TestCase):
    """The tab was sorted by amount while a pass was between its read and its
    write (2026-12-25): every number landed on somebody else's row."""

    def test_follows_the_person(self):
        got = B.follow_rows([(6, 2, "Ana", 1, 2), (6, 6, "x", 1, 2)],
                            ["T", "Ana", "Bea", "Cy", "Total", "Captain Override"],
                            ["T", "Cy", "Ana", "Bea", "Total", "Captain Override"])
        self.assertEqual([c[1] for c in got], [3, 6])

    def test_ambiguous_row_refuses(self):
        with self.assertRaises(RuntimeError):
            B.follow_rows([(6, 3, "x", 1, 2)], ["T", "Total", "Captain Override", ""],
                          ["T", "Total", "", "Captain Override", "Captain Override"])


if __name__ == "__main__":
    unittest.main()
