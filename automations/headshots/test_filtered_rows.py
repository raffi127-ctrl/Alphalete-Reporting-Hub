"""OBCL ticks and colours must land on rows the team's filter hides.

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.headshots.test_filtered_rows

WHY (2026-11-30). Google silently SKIPS a repeatCell request on a row hidden
by the tab's filter: the batch_update succeeds and the cell does not change
(proven on 11.30 Q39, the response itself showed the old colour). With the
team filtering "D2D OBCL 11.30" to Spectrum, the headshot bot logged Jone
Williams "marked" while her box stayed FALSE, and the OBCL sweep's green
paint never reached 12 ticked Headshot boxes. updateCells lands either way.
"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.headshots import sheet_log
from automations.obcl_ov_sweep import run as sweep_run


class _WS:
    id = 1721504489

    def __init__(self):
        self.spreadsheet = mock.MagicMock()


class HeadshotTick(unittest.TestCase):
    def test_tick_is_updatecells_with_value_and_green(self):
        ws = _WS()
        sheet_log.mark(ws, 43, 17)
        req = ws.spreadsheet.batch_update.call_args[0][0]["requests"][0]
        self.assertNotIn("repeatCell", req)
        uc = req["updateCells"]
        self.assertEqual(uc["start"], {"sheetId": ws.id, "rowIndex": 42,
                                       "columnIndex": 16})
        cell = uc["rows"][0]["values"][0]
        self.assertEqual(cell["userEnteredValue"], {"boolValue": True})
        self.assertEqual(cell["userEnteredFormat"]["backgroundColor"],
                         sheet_log.LIGHT_GREEN)
        self.assertIn("userEnteredValue", uc["fields"])

    def test_dry_run_writes_nothing(self):
        ws = _WS()
        sheet_log.mark(ws, 43, 17, dry_run=True)
        ws.spreadsheet.batch_update.assert_not_called()


class SweepTint(unittest.TestCase):
    def test_tint_is_updatecells_colour_only(self):
        p = mock.Mock(row=39, cols={"Headshot Photo": 17})
        req = sweep_run._tint(_WS(), p, {"red": 1}, "Headshot Photo")
        self.assertNotIn("repeatCell", req)
        uc = req["updateCells"]
        self.assertEqual(uc["start"]["rowIndex"], 38)
        self.assertEqual(uc["start"]["columnIndex"], 16)
        self.assertEqual(uc["fields"], "userEnteredFormat.backgroundColor",
                         "a tint must never touch the checkbox value")


if __name__ == "__main__":
    unittest.main()
