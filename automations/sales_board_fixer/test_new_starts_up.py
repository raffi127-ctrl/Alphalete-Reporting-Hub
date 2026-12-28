"""python -m unittest automations.sales_board_fixer.test_new_starts_up"""
import unittest

from automations.sales_board_fixer import new_starts_up as NS


def row(*x):
    return list(x) + [""] * (15 - len(x))


def grid(status="5th Wk+"):
    return [row("x", "", "RUNNING WEEK TOTALS", "LAST WEEK'S TOTALS", "MON", "", "SUN", "", "Trainer",
                "Direct Deposit", "Field Status", "Team", "Leadership Status", "Location"),
            row(),
            row("", "WE 12/7-12/13", "Apps", "Apps", "Apps", "Roll Call", "Apps", "Roll Call"),
            row(1, "Gary Full", "=E4", 3, "", "", "", "", "Own", "", status, "Blue", "Level 1", "Tyler"),
            row(2, "Orlando", "=E5", 0, "", "", "", "", "Gary", "", status, "Blue", "Entry Level"),
            row(3, "Ana Up Wk2 (NC)", "=E6", 0, "", "", "", "", "Gary", "", status, "Blue"),
            row(4, "", "=E7", 10, "", "", "", "", "", False, "Extra"),
            row(5, "", "=E8", 0, "", "", "", "", "", False, "Extra"),
            row(6, "", "=E9", 0, "", "", "", "", "", False, "Extra"),
            row("", "TOTALS"),
            row("", "New Starts"),
            row("", "Classroom", "Trainers", "Ran Orientation", "Monday", "Thursday", "Team", "Location"),
            row("", "", "", "", "Roll Call", "Roll Call"),
            row("", "", "PRISSY"),
            row("", "Bo New", "Gary", True, "Here", "Here", "", "Arp"),
            row("", "Cy Short", "", False, "Here"),
            row("", "Di Never", "Gary", "", "Rescheduled"),
            row("", "Ed Quit", "Gary", "", "Here", "Terminated"),
            row("", "Orlando Diaz", "Gary", "", "Here"),
            row("", "Ana Up", "Gary", "", "Here"),
            row("", "Zack (2 week start delay)", "", "", "Here")]


class Box(unittest.TestCase):
    def setUp(self):
        g = grid()
        self.p = NS.plan(g, g, g, [4])
        self.c = self.p["cells"]

    def test_who_came_goes_up_on_a_clean_row(self):
        self.assertEqual(self.p["up"], ["Bo New", "Cy Short"])
        # row 7 has no name but still a gone rep's 10 apps
        self.assertNotIn("B7", self.c)
        self.assertEqual([self.c.get(x) for x in ("B8", "I8", "K8", "L8", "M8", "N8")],
                         ["Bo New", "Gary", "2nd Wk", "Blue", "Entry Level", "Arp"])
        self.assertEqual(self.c["B9"], "Cy Short")

    def test_box_rows(self):
        for a1 in ("B15", "C15", "E15", "B16", "B18", "B20"):       # up, quit, already up
            self.assertEqual(self.c.get(a1), "", a1)
        self.assertIs(self.c["D15"], False)                         # a ticked box is unticked
        self.assertNotIn("C14", self.c)                             # the trainer list stays
        self.assertNotIn("B17", self.c)                             # never came: stays ...
        self.assertEqual(self.c["E17"], "")                         # ... for a fresh week

    def test_quit_counts_as_terminated(self):
        for word in ("Quit", "quit "):
            g = grid()
            g[17][5] = word
            p = NS.plan(g, g, g, [4])
            self.assertEqual(p["up"], ["Bo New", "Cy Short"])
            self.assertEqual(p["cells"].get("B18"), "")

    def test_unclear_names_stay_and_are_reported(self):
        self.assertEqual(self.p["stay"], ["Orlando Diaz", "Zack (2 week start delay)"])
        self.assertEqual(self.p["check"], ["Cy Short"])
        text = NS.message("Rashad", self.p)
        self.assertIn("Cy Short", text)
        self.assertIn("Orlando Diaz", text)

    def test_board_that_does_not_count_weeks_gets_no_status(self):
        g = grid(status="LVL-1")
        self.assertNotIn("K8", NS.plan(g, g, g, [4])["cells"])

    def test_no_box_no_change(self):
        g = grid()[:10]
        self.assertEqual(NS.plan(g, g, g, [4])["cells"], {})
        self.assertEqual(NS.message("Atef", NS.plan(g, g, g, [4])), "")

    def test_filter_goes_back_without_sorting_the_board(self):
        class Book:
            def fetch_sheet_metadata(self, _):
                return {"sheets": [{"properties": {"title": "T"}, "basicFilter": {
                    "range": {}, "criteria": {"72": {"hiddenValues": ["Extra"]}},
                    "filterSpecs": [1], "sortSpecs": [1]}}]}
        f = NS.refilter_request(Book(), "T")[0]["setBasicFilter"]["filter"]
        self.assertEqual(sorted(f), ["criteria", "range"])


if __name__ == "__main__":
    unittest.main()
