import datetime as dt
import unittest

from automations.owner_live_board import run as R

# Fiber template shape: name in col B, banners row 1 (MON over Apps), dates row 2,
# sub-headers row 3. Two days only: MON 30 (cols C..G), TUE 1 (cols H..L).
HDR1 = ["#", "Company", "MON", "", "", "", "", "TUE", "", "", "", ""]
HDR2 = ["", "", "30", "", "", "", "", "1", "", "", "", ""]
HDR3 = ["#", "WE", "Apps", "Int", "Int Up", "DTV", "NL", "Apps", "Int", "Int Up", "DTV", "NL"]


def grid(*reps):
    return [HDR1, HDR2, HDR3] + [list(r) for r in reps] + [["", "TOTALS"]]


TUE = dt.date(2026, 12, 1)


class ConfigTests(unittest.TestCase):
    def test_relay_key_joseph_is_delgado_not_logan(self):
        """'joseph' on the relay is Joseph Delgado's NDS office. Logan has no
        Lucy ECO, so his board must not read it (found 2026-12-12)."""
        for cfg in R.load_config():
            self.assertFalse(cfg["relay_key"] == "joseph"
                             and "logan" in cfg["owner"].lower(), cfg)


class PlanTests(unittest.TestCase):
    def test_writes_today_only(self):
        g = grid(["1", "Joshua Rice", "", "", "", "", "", "", "", "", "", ""])
        up, notes = R.plan(g, TUE, {"JOSHUA RICE": {"Int": 1, "Int Up": 0, "DTV": 1, "NL": 0}}, 2, {})
        self.assertEqual(sorted(u["range"] for u in up), ["I4", "K4"])
        self.assertEqual(notes, [])

    def test_tue_banner_is_found(self):
        g = R.normalize_banners(grid())
        self.assertEqual(g[0][7], "TUES")

    def test_status_letter_blocks(self):
        g = grid(["1", "Saxon Reeves", "", "", "", "", "", "", "T", "", "", ""])
        up, notes = R.plan(g, TUE, {"SAXON REEVES": {"Int": 0, "Int Up": 0, "DTV": 0, "NL": 3}}, 2, {})
        self.assertEqual(up, [])
        self.assertTrue(any("left alone" in n for n in notes))

    def test_never_blanks_a_number(self):
        g = grid(["1", "Nhan Phan", "", "", "", "", "", "", "2", "", "", ""])
        up, _ = R.plan(g, TUE, {"NHAN PHAN": {"Int": 0, "Int Up": 0, "DTV": 0, "NL": 1}}, 2, {})
        self.assertNotIn("I4", [u["range"] for u in up])

    def test_old_week_tab_not_written(self):
        g = grid(["1", "Joshua Rice"])
        up, notes = R.plan(g, dt.date(2026, 12, 8), {"JOSHUA RICE": {"Int": 1}}, 2, {})
        self.assertEqual(up, [])
        self.assertTrue(notes)

    def test_name_matching(self):
        rows = {4: "Sanjuanita Yanez", 5: "Mike Newman (NC)", 6: "Davyion Fults"}
        self.assertEqual(R.match_rep("SANJUANITA FAJARDO YANEZ", rows, {})[0], 4)
        self.assertEqual(R.match_rep("MICHAEL NEWMAN", rows, {"MICHAEL NEWMAN": "Mike Newman (NC)"})[0], 5)
        self.assertEqual(R.match_rep("DAYVION FULTS", rows, {"DAYVION FULTS": "Davyion Fults"})[0], 6)
        self.assertIsNone(R.match_rep("OLIVIA MATAELE", rows, {})[0])

    def test_unknown_seller_reported_not_added(self):
        g = grid(["1", "Joshua Rice"])
        up, notes = R.plan(g, TUE, {"OLIVIA MATAELE": {"Int": 1}}, 2, {})
        self.assertEqual(up, [])
        self.assertTrue(any("no row" in n for n in notes))


class TabTests(unittest.TestCase):
    def test_week_tab(self):
        t = ["Sales Board WE 12.6", "Line Up ", "Sales Board WE 11.29"]
        self.assertEqual(R.week_tab_title(t, dt.date(2026, 12, 2)), "Sales Board WE 12.6")
        self.assertEqual(R.week_tab_title(t, dt.date(2026, 12, 6)), "Sales Board WE 12.6")
        self.assertIsNone(R.week_tab_title(t, dt.date(2026, 12, 7)))
        self.assertEqual(R.week_tab_title(["Sales Board"], dt.date(2026, 12, 7)), "Sales Board")


if __name__ == "__main__":
    unittest.main()
