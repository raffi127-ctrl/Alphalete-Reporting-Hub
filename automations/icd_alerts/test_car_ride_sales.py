"""Carlos 2026-12-23: car rides picture after the AT&T sales text -- sellers
green, each car ride's sales on the far right, to NEW A Players + ATT B2B Leaders."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.icd_alerts import car_ride_sales as CR
from automations.icd_alerts import post as P

Y = (255, 229, 153)


def _cells():
    def row(*vals):
        return [(v, None) for v in vals]
    return [row("CAR RIDES"),
            row("Territory Leader", "Rep #1", "Rep #2", "Rep #3", "Notes"),
            row("Cinthya Reyes", "Anairt Triana", "Stacy Larissa Perez", "", "a note"),
            [("Nathaly Benitez", None), ("Tacey Lynn Smith", Y), ("", None), ("", None)],
            row("", "", "", ""),
            row("Stations"),
            row("Territory Leader", "Rep #1")]


class Box(unittest.TestCase):
    def test_reads_the_box_with_its_colours_and_skips_empty_rides(self):
        labels, rides = CR.box_from_grid(_cells())
        # Rep #3 is empty in every ride: left out (Carlos 12/23)
        self.assertEqual(labels, ["Territory Leader", "Rep #1", "Rep #2"])
        self.assertEqual(len(rides), 2)                       # notes col + empty row out
        self.assertEqual(len(rides[0]), 3)
        self.assertEqual(rides[1][1], ("Tacey Lynn Smith", Y))

    def test_no_stations_title_no_box(self):
        self.assertEqual(CR.box_from_grid(_cells()[:4]), ([], []))


class Tally(unittest.TestCase):
    @mock.patch.dict("automations.icd_alerts.rep_names.SOLD_UNDER", {}, clear=True)
    def test_saraplus_names_land_on_car_ride_names_and_upgrades_dont_count(self):
        _l, rides = CR.box_from_grid(_cells())
        sales = {"ANAIRT TRIANA": {"NL": 2, "Air": 1, "Int Up": 5},
                 "NATHALY BENITEZ": {"Int Up": 2},              # upgrade only: not green
                 "SOMEONE ELSE": {"NL": 4}}                     # in no car ride
        per, totals = CR.tally(rides, sales, dt.date(2026, 12, 23))
        self.assertEqual(per, {"Anairt Triana": 3})
        self.assertEqual(totals, [3, 0])

    def test_draws_a_png(self):
        labels, rides = CR.box_from_grid(_cells())
        with tempfile.TemporaryDirectory() as d:
            out = CR.render(labels, rides, {"Anairt Triana": 3}, [3, 0],
                            dt.date(2026, 12, 23), Path(d) / "x.png")
            self.assertTrue(out.exists() and out.stat().st_size > 1000)

    def test_only_carlos_and_only_his_two_chats(self):
        self.assertTrue(CR.wanted("carlos-b2batt", "NEW A Players"))
        self.assertTrue(CR.wanted("carlos-b2batt", "ATT B2B Leaders "))
        self.assertFalse(CR.wanted("carlos-b2batt", "Alphalete Owners"))
        self.assertFalse(CR.wanted("raf", "NEW A Players"))
        self.assertIsNone(CR.picture_for("raf", dt.date(2026, 12, 23), {}))

    def test_a_failed_read_is_no_picture(self):
        with mock.patch.object(CR, "read_box", side_effect=RuntimeError("quota")):
            self.assertIsNone(CR.picture_for("carlos-b2batt", dt.date(2026, 12, 23), {},
                                             log=lambda m: None))


class Sends(unittest.TestCase):
    def test_picture_goes_right_after_the_text_in_order(self):
        sent = []

        def fake(group, text, dry_run=True, dest=None, images=()):
            sent.append((group, text, tuple(images)))
        ts = P._TextSender(send=False, log=lambda m: None, sender=fake)
        for g in ("NEW A Players", "ATT B2B Leaders"):
            ts.add("carlos-b2batt", "standings", g, "board", {})
            ts.add("carlos-b2batt", "car rides picture", g, "", {}, images=["p.png"])
        ts.finish()
        self.assertEqual(sent, [("NEW A Players", "board", ()),
                                ("NEW A Players", "", ("p.png",)),
                                ("ATT B2B Leaders", "board", ()),
                                ("ATT B2B Leaders", "", ("p.png",))])


if __name__ == "__main__":
    unittest.main()
