"""Marking a step `n/a` from whichever machine the board is reached on.

`mark_not_applicable` opened the week tab with gspread and read
`ws.get_all_values()` with no office branch at all, so on an office machine --
no Google access, board reached through the relay -- it raised

    ImportError: cannot import name 'sheet' from 'automations.icd_onboarding'

and took the whole owner-submit step down with it (Raf's box, 2026-12-01).
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.icd_onboarding import office_steps as OS

WEEK = dt.date(2026, 11, 29)
ROWS = [{"Name": "Ada", "Last Name": "Byron"},
        {"Name": "Grace", "Last Name": "Hopper"}]


class OnAnOfficeMachine(unittest.TestCase):

    def setUp(self):
        self.p = mock.patch.multiple(
            "automations.icd_onboarding.fillers",
            on_office_machine=mock.DEFAULT, rows_anywhere=mock.DEFAULT)
        self.m = self.p.start()
        self.addCleanup(self.p.stop)
        self.m["on_office_machine"].return_value = True
        self.m["rows_anywhere"].return_value = ROWS
        q = mock.patch.object(OS, "skipped_for", return_value=["Blue Ink"])
        q.start()
        self.addCleanup(q.stop)

    def test_it_reads_through_the_relay_and_never_touches_gspread(self):
        with mock.patch("automations.icd_onboarding.relay_board.write_values",
                        return_value={"changed": 2}) as wv, \
                mock.patch("automations.icd_onboarding.sheet.board_for") as bf:
            n = OS.mark_not_applicable("raf", WEEK, dry_run=False,
                                       log=lambda *a: None)
        self.assertEqual(n, 2)
        bf.assert_not_called()
        self.m["rows_anywhere"].assert_called_once()

    def test_it_writes_the_literal_na_not_a_date(self):
        """A tick stamps the date, and a date in a step this office does not
        do reads as somebody having done it."""
        with mock.patch("automations.icd_onboarding.relay_board.write_values",
                        return_value={"changed": 2}) as wv, \
                mock.patch("automations.icd_onboarding.relay_board.tick") as tk:
            OS.mark_not_applicable("raf", WEEK, dry_run=False, log=lambda *a: None)
        tk.assert_not_called()
        values = wv.call_args[0][3]
        self.assertEqual(set(values.values()), {OS.NOT_APPLICABLE})
        self.assertEqual(sorted(values), ["Ada Byron", "Grace Hopper"])

    def test_a_dry_run_writes_nothing(self):
        with mock.patch("automations.icd_onboarding.relay_board.write_values") as wv:
            n = OS.mark_not_applicable("raf", WEEK, dry_run=True,
                                       log=lambda *a: None)
        self.assertEqual(n, 0)
        wv.assert_not_called()

    def test_an_empty_week_writes_nothing(self):
        """`rows_anywhere` raises rather than answering nobody when it cannot
        read, so an empty list here really is an empty week."""
        self.m["rows_anywhere"].return_value = []
        with mock.patch("automations.icd_onboarding.relay_board.write_values") as wv:
            n = OS.mark_not_applicable("raf", WEEK, dry_run=False,
                                       log=lambda *a: None)
        self.assertEqual(n, 0)
        wv.assert_not_called()


class OnALucy(unittest.TestCase):

    def test_the_gspread_path_is_unchanged(self):
        with mock.patch("automations.icd_onboarding.fillers.on_office_machine",
                        return_value=False), \
                mock.patch("automations.icd_onboarding.fillers.rows_anywhere",
                           return_value=ROWS), \
                mock.patch.object(OS, "skipped_for", return_value=["Blue Ink"]), \
                mock.patch("automations.icd_onboarding.sheet.board_for",
                           return_value=mock.MagicMock()), \
                mock.patch("automations.icd_onboarding.fillers.workbook_for"), \
                mock.patch("automations.icd_onboarding.sheet.write_step",
                           return_value=2) as ws, \
                mock.patch("automations.icd_onboarding.relay_board.write_values") as wv:
            n = OS.mark_not_applicable("omar", WEEK, dry_run=False,
                                       log=lambda *a: None)
        self.assertEqual(n, 2)
        ws.assert_called_once()
        wv.assert_not_called()


class TheRelayAcceptsAnExplicitValue(unittest.TestCase):

    def test_a_non_status_column_now_takes_values_and_stays_write_once(self):
        from pathlib import Path
        src = Path("resources/icd-alerts-relay.gs").read_text()
        block = src.split("var isStatus =")[1].split("var wrote =")[0]
        # the else branch (a non-status column) reads a.values as well as names
        self.assertIn("a.values", block.split("} else {")[1])
        # and the write-once rule is still inside the row loop that follows.
        #
        # Scoped to _boardTick's own body rather than the first 900 characters
        # after `var wrote =`: a comment added inside the loop pushed the line
        # out of that window on 2026-12-08 and failed a rule that was still
        # there. The question is "is it in this function", not "is it within
        # 900 characters".
        i = src.index("function _boardTick")
        body = src[i:src.index("\nfunction ", i + 1)]
        after = body[body.index("var wrote ="):]
        self.assertIn("if (!isStatus) { held++; return; }", after)


if __name__ == "__main__":
    unittest.main()
