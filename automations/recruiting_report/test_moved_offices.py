"""python -m unittest automations.recruiting_report.test_moved_offices"""
from __future__ import annotations

import datetime as dt
import json
import unittest
from pathlib import Path
from unittest import mock

from automations.recruiting_report import fetch_office as F
from automations.recruiting_report import moved_offices as M

NEW, OLD = "24066", "23171"
WEEK = dt.date(2026, 12, 20)


def _read(pages, office=NEW):
    asked = []

    def fetch(oid):
        asked.append(oid)
        return pages[oid]
    return M.read(office, fetch, log=lambda *_: None), asked


class Weekly(unittest.TestCase):
    def test_new_office_still_empty_reads_the_old_one(self):
        got, _ = _read({NEW: {"first_booked": 0}, OLD: {"first_booked": 106}})
        self.assertEqual(got["first_booked"], 106)

    def test_one_stray_email_is_not_numbers(self):
        got, _ = _read({NEW: {"first_booked": 0, "emails_received": 1},
                        OLD: {"first_booked": 62}})
        self.assertEqual(got["first_booked"], 62)

    def test_new_office_with_numbers_wins_and_old_is_not_opened(self):
        got, asked = _read({NEW: {"first_booked": 5}, OLD: {"first_booked": 90}})
        self.assertEqual(got["first_booked"], 5)
        self.assertEqual(asked, [NEW])

    def test_both_empty_stays_on_the_new_one(self):
        new = {"first_booked": 0}
        got, _ = _read({NEW: new, OLD: {"first_booked": 0}})
        self.assertIs(got, new)

    def test_old_office_closed_stays_on_the_new_one(self):
        new = {"first_booked": 0}
        got, _ = _read({NEW: new, OLD: {}})
        self.assertIs(got, new)

    def test_new_office_denied_uses_old_or_reports_the_denial(self):
        self.assertEqual(_read({NEW: {}, OLD: {"first_booked": 9}})[0],
                         {"first_booked": 9})
        self.assertEqual(_read({NEW: {}, OLD: {}})[0], {})

    def test_a_bad_read_is_never_taken_as_an_empty_office(self):
        got, asked = _read({NEW: {"first_booked": None}, OLD: {"first_booked": 9}})
        self.assertIsNone(got["first_booked"])
        self.assertEqual(asked, [NEW])

    def test_everyone_else_is_read_once(self):
        got, asked = _read({"20034": {"first_booked": 0}}, office="20034")
        self.assertEqual(asked, ["20034"])


class Daily(unittest.TestCase):
    def test_same_rule_on_the_per_day_shape(self):
        old = {"first_booked": {"monday": 20, "tuesday": None}}
        got, _ = _read({NEW: {"first_booked": {"monday": 0, "tuesday": 0}}, OLD: old})
        self.assertIs(got, old)
        new = {"first_booked": {"monday": 0, "tuesday": 3}}
        self.assertIs(_read({NEW: new, OLD: old})[0], new)
        bad = {"first_booked": {"monday": None, "tuesday": None}}
        self.assertIs(_read({NEW: bad, OLD: old})[0], bad)


class Wired(unittest.TestCase):
    def test_both_fetchers_go_through_the_rule(self):
        for public, inner in (("fetch_one", "_fetch_one"),
                              ("fetch_one_daily", "_fetch_one_daily")):
            with mock.patch.object(F, inner, side_effect=lambda p, oid, h, w: {
                    "first_booked": 7 if oid == OLD else 0}):
                got = getattr(F, public)(None, NEW, "Coel Reif", WEEK)
            self.assertEqual(got, {"first_booked": 7}, public)

    def test_the_mapping_files_hold_the_new_office(self):
        here = Path(F.__file__).parent
        conf = json.loads((here / "office-mapping.json").read_text(encoding="utf-8"))["confirmed"]
        self.assertEqual([c["office_id"] for c in conf if c["sheet_tab"] == "Coel Reif"], [NEW])


if __name__ == "__main__":
    unittest.main()
