"""collect._read_tab header matching (11/23: Jairo's "full name" lowercase)."""
import sys
import types
import unittest
from unittest import mock

from automations.ad_photo_threads import collect


class _Sh:
    def __init__(self, rows):
        self._rows = rows

    def worksheet(self, _tab):
        return types.SimpleNamespace(get_all_values=lambda: self._rows)


def _read(rows):
    fake_fill = types.SimpleNamespace(_retry=lambda fn: fn())
    with mock.patch.dict(sys.modules,
                         {"automations.recruiting_report.fill": fake_fill}):
        return collect._read_tab(_Sh(rows), "Jairo Ruiz")


class ReadTabHeaders(unittest.TestCase):
    def test_lowercase_full_name_header_is_read(self):
        rows = [["Client Name", "Date 1st Rd", "1st Round Interviewer",
                 "full name", "Ad Title"],
                ["Jairo Ruiz", "11/23/2026", "Milena", "Eloy Dalama", "Sales"]]
        out = _read(rows)
        self.assertEqual(out[0]["Full Name"], "Eloy Dalama")
        self.assertEqual(out[0]["Ad Title"], "Sales")

    def test_blank_header_after_interviewer_still_means_full_name(self):
        rows = [["Date 1st Rd", "1st Round Interviewer", "", "Ad Title"],
                ["11/23/2026", "Milena", "Rehan Roy", "Sales"]]
        self.assertEqual(_read(rows)[0]["Full Name"], "Rehan Roy")

    def test_owner_header_before_full_name_is_the_interviewer(self):
        """Colten 12/29: his interviewers sit under a header that says Owner."""
        rows = [["Client Name", "Date 1st Rd", "#REF!", "Owner", "Full Name", "Ad Title"],
                ["Colten Wright", "11/23/2026", "", "Nelsy", "Ana Paz", "Sales"]]
        self.assertEqual(_read(rows)[0]["1st Round Interviewer"], "Nelsy")

    def test_owner_header_is_left_alone_when_the_interviewer_has_one(self):
        rows = [["Date 1st Rd", "1st Round Interviewer", "Owner", "Full Name", "Ad Title"],
                ["11/23/2026", "Nelsy", "Colten", "Ana Paz", "Sales"]]
        self.assertEqual(_read(rows)[0]["1st Round Interviewer"], "Nelsy")
        self.assertEqual(_read(rows)[0]["Owner"], "Colten")

    def test_miguel_thread_titles(self):
        from automations.ad_photo_threads import config
        off = config.OFFICES
        o = off["miguel"] if isinstance(off, dict) else next(x for x in off if x["key"] == "miguel")
        rx = o["sources"][0]["thread_re"]
        for t in ("Good morning! FIRST ROUND THREAD 12/21", "1ST ROUND THREAD DEC 1ST",
                  ":santa::christmas_tree:*Nobilis marketing - December 29th- 1st Rounds*"):
            self.assertTrue(rx.search(t), t)
        for t in (":clipboard: *1st Round Scorecards \u2014 Miguel Zaragoza's office*",
                  "*Christmas Schedule - 1st Rounds*"):
            self.assertFalse(rx.search(t), t)

    def test_missing_header_still_raises(self):
        rows = [["Date 1st Rd", "Name", "Ad Title"], ["11/23/2026", "X", "Y"]]
        with self.assertRaises(RuntimeError):
            _read(rows)


if __name__ == "__main__":
    unittest.main()
