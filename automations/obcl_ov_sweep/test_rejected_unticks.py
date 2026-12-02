"""A ticked Owner Submit that OwnerVille shows REJECTED is cleared -- Megan
2026-12-02, "i want it to be 100% accurate of what is on OV". The only Owner
Submit un-tick there is; blank, unread or Accepted never clears.

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.obcl_ov_sweep.test_rejected_unticks
"""
from __future__ import annotations

import types
import unittest
from unittest import mock

from automations.obcl_ov_sweep import config, ov_table, run
from automations.obcl_ov_sweep.test_charter_submit import (BLANK, HEADS,
                                                           _cells)

REJECTED = {"text": "Rejected",
            "html": "<div class='label label-danger'> <i class='fa fa-ban'></i>"
                    " Rejected </div>"}
ACCEPTED = {"text": "Accepted",
            "html": "<div class='label label-success'> <i class='fa fa-check'>"
                    "</i> Accepted </div>"}

ROSTERS = {True: (HEADS, {"Charlie Cabrera": _cells(c10=REJECTED),
                          "Erron Ferrand": _cells(c10=ACCEPTED),
                          "Proc Sanders": _cells(c10=BLANK)}),
           False: (HEADS, {"Cristobal Saravia Ortez": _cells(c10=REJECTED)})}


def _p(name, row, *, charter=True, ticked=True, final="Owner submitted"):
    return types.SimpleNamespace(
        name=name, row=row, charter=charter, final_status=final,
        cols={"Owner Submit": 27}, status_col=12,
        ticked={"Owner Submit": ticked})


def names(people, rosters=ROSTERS):
    return [p.name for p in run.rejected_unticks(people, rosters)]


class Pick(unittest.TestCase):
    def test_rejected_word_only(self):
        self.assertTrue(ov_table.owner_submit_rejected(REJECTED))
        self.assertFalse(ov_table.owner_submit_rejected(ACCEPTED))
        self.assertFalse(ov_table.owner_submit_rejected(BLANK))
        self.assertFalse(ov_table.owner_submit_rejected(None))

    def test_ticked_and_rejected_is_cleared_on_both_programmes(self):
        self.assertEqual(["Cristobal Saravia Ortez", "Charlie Cabrera"],
                         names([_p("Charlie Cabrera", 38),
                                _p("Cristobal Saravia Ortez", 9,
                                   charter=False)]))

    def test_accepted_blank_unticked_or_off_roster_are_left(self):
        self.assertEqual([], names([_p("Erron Ferrand", 41),
                                    _p("Proc Sanders", 42),
                                    _p("Charlie Cabrera", 38, ticked=False),
                                    _p("Nobody Here", 50)]))

    def test_read_on_its_own_programme_only(self):
        # an AT&T row is never judged off Charter's Rejected, nor the reverse
        self.assertEqual([], names([_p("Charlie Cabrera", 38, charter=False)]))
        self.assertEqual([], names([_p("Charlie Cabrera", 38)],
                                   rosters={False: ROSTERS[False]}))


class Write(unittest.TestCase):
    def setUp(self):
        run.ROSTERS.clear()
        run.ROSTERS.update(ROSTERS)
        self.addCleanup(run.ROSTERS.clear)
        self.ws = mock.MagicMock(title="D2D OBCL 11.30")
        self.ws.get_all_values.return_value = []
        rows = [_p("Charlie Cabrera", 38),
                _p("Cristobal Saravia Ortez", 9, charter=False,
                   final="Showed Up To CR"),
                _p("Erron Ferrand", 41)]
        mock.patch.object(run.sweep, "people", return_value=rows).start()
        mock.patch.object(run, "ROOT", new=mock.MagicMock()).start()
        self.addCleanup(mock.patch.stopall)

    def test_live_unticks_and_resets_only_an_owner_submitted_status(self):
        with mock.patch.object(config, "UNTICK_STALE_LIVE", True):
            run._rejected_unticks(self.ws, [], live=True)
        sent = self.ws.batch_update.call_args.args[0]
        self.assertEqual(
            [{"range": "AA9", "values": [["FALSE"]]},
             {"range": "AA38", "values": [["FALSE"]]},
             {"range": "L38", "values": [[run.SHOWED_UP]]}], sent)
        self.assertEqual("USER_ENTERED",
                         self.ws.batch_update.call_args.kwargs[
                             "value_input_option"])

    def test_dry_or_gate_off_writes_nothing(self):
        run._rejected_unticks(self.ws, [], live=False)
        with mock.patch.object(config, "UNTICK_STALE_LIVE", False):
            run._rejected_unticks(self.ws, [], live=True)
        self.ws.batch_update.assert_not_called()

    def test_trouble_never_raises(self):
        self.ws.get_all_values.side_effect = RuntimeError("429 quota")
        everyone = ["kept"]
        self.assertIs(everyone, run._rejected_unticks(self.ws, everyone,
                                                      live=True))


if __name__ == "__main__":
    unittest.main()
