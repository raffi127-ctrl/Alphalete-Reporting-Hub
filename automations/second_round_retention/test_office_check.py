"""A report that comes back for another office must never be kept."""
import datetime as dt
import unittest
from unittest import mock

from automations.second_round_retention import run

DAY = dt.date(2026, 12, 6)
OFFICE = {"office_id": "22477", "owner": "Owner A", "company": "A"}


class Page:
    def __init__(self, banners):
        self.banners = list(banners)

    def evaluate(self, _js):
        b = self.banners.pop(0)
        return "Office ID: %s   Owner: X" % b if b else "no banner here"


class OfficeCheck(unittest.TestCase):
    def setUp(self):
        run.NO_BANNER.clear()

    def read(self, banners, reports):
        with mock.patch.object(run, "report_week", side_effect=reports) as rw, \
                mock.patch.object(run, "switch", return_value=True) as sw:
            try:
                return run.office_week(Page(banners), "t", OFFICE, DAY), rw, sw
            except RuntimeError as e:
                return e, rw, sw

    def test_right_office_is_kept_first_time(self):
        got, rw, sw = self.read(["22477"], ["mine"])
        self.assertEqual((got, rw.call_count, sw.call_count), ("mine", 1, 0))

    def test_wrong_office_is_thrown_away_and_read_again(self):
        got, rw, sw = self.read(["22583", "22477"], ["theirs", "mine"])
        self.assertEqual((got, rw.call_count, sw.call_count), ("mine", 2, 1))

    def test_always_wrong_fails_the_office(self):
        got, _, _ = self.read(["22583"] * 3, ["theirs"] * 3)
        self.assertIsInstance(got, RuntimeError)

    def test_no_banner_is_reported(self):
        got, _, _ = self.read([""], ["mine"])
        self.assertEqual(got, "mine")
        self.assertEqual(run.NO_BANNER, {"22477"})


class KeptRows(unittest.TestCase):
    def row(self, week, oid, n="1"):
        return [week, week, "Dom", oid, "X", "X", n, n, "1"]

    def test_only_run_replaces_its_office_and_keeps_the_rest(self):
        old = [self.row("2026-11-29", "1"), self.row("2026-11-29", "2"),
               self.row("2026-12-06", "1")]
        kept = run.kept_rows(old, [self.row("2026-11-29", "1", "9")],
                             [dt.date(2026, 11, 29)], set())
        self.assertEqual(kept, old[1:])

    def test_failed_office_keeps_its_old_numbers(self):
        old = [self.row("2026-11-29", "1"), self.row("2026-11-29", "2")]
        kept = run.kept_rows(old, [self.row("2026-11-29", "1", "9")],
                             [dt.date(2026, 11, 29)], {"2"})
        self.assertEqual(kept, old[1:])


if __name__ == "__main__":
    unittest.main()
