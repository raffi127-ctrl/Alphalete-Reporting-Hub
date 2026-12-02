"""OV BG Status on the rolling and Funnel OBCL tabs -- Megan 2026-12-01,
"Yes, all 4 tabs": kept current every pass off the rosters already read.

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.obcl_ov_sweep.test_ov_bg_other_tabs
"""
from __future__ import annotations

import types
import unittest
from unittest import mock

from automations.obcl_ov_sweep import config, run
from automations.obcl_ov_sweep.test_charter_submit import (BLANK, DONE, HEADS,
                                                           _cells)

PEND = {"text": "Pending 11/30/26", "html": "<span class='label label-pending'>"}
UP_BG = {"text": "Photo Background Check",
         "html": "<div class='label label-success label-document'>Photo</div>"
                 "<div class='label label-success label-document'>"
                 "Background Check</div>"}


def _p(name, row, *, charter=False, ov_bg="NA", final_status="", col=14,
       submitted=False):
    return types.SimpleNamespace(name=name, row=row, charter=charter,
                                 ov_bg=ov_bg, final_status=final_status,
                                 ov_bg_col=col,
                                 ticked={"Owner Submit": submitted})


ATT = (HEADS, {"Daniel Tubman": _cells(c4=DONE),
               "Joseph Garcia": _cells(c4=PEND),
               "Nathan Haskins": _cells(c4=BLANK)})
CHARTER = (HEADS, {"Anthony Johnson": _cells(c4=DONE),
                   "Proc Sanders": _cells(c4=DONE, c5=UP_BG)})


def words(people, main=(), rosters=None):
    rosters = {False: ATT, True: CHARTER} if rosters is None else rosters
    return {p.name: w for p, w in
            run.ov_bg_other_updates(people, list(main), rosters)}


class OtherTabWords(unittest.TestCase):
    def test_att_rows_read_off_res_att(self):
        self.assertEqual({"Daniel Tubman": "Passed", "Joseph Garcia": "Pending"},
                         words([_p("Daniel Tubman", 5),
                                _p("Joseph Garcia", 6, ov_bg="NA"),
                                _p("Nathan Haskins", 7, ov_bg="NA")]))

    def test_spectrum_rows_read_off_charter_pending_until_report(self):
        self.assertEqual({"Anthony Johnson": "Pending", "Proc Sanders": "Passed"},
                         words([_p("Anthony Johnson", 5, charter=True),
                                _p("Proc Sanders", 6, charter=True)]))

    def test_not_on_the_roster_is_left_alone_even_blank(self):
        # unread is not NA: a short read must never overwrite real answers
        self.assertEqual({}, words([_p("Nobody Here", 5, ov_bg=""),
                                    _p("Someone Else", 6, ov_bg="Passed")]))

    def test_gone_rows_are_left_alone(self):
        self.assertEqual({}, words([_p("Daniel Tubman", 5, final_status="Quit"),
                                    _p("Joseph Garcia", 6,
                                       final_status="No Show")]))

    def test_a_programme_not_read_this_pass_is_untouched(self):
        self.assertEqual({}, words([_p("Anthony Johnson", 5, charter=True)],
                                   rosters={False: ATT}))
        self.assertEqual({}, words([_p("Daniel Tubman", 5)],
                                   rosters={True: CHARTER}))

    def test_unchanged_cell_is_not_written(self):
        self.assertEqual({}, words([_p("Daniel Tubman", 5, ov_bg="Passed")]))

    def test_no_campaign_chart_takes_spectrum_from_the_dated_tab(self):
        # rolling tab's 11/30 chart has no Campaign column -> reads AT&T
        row = _p("Anthony Johnson", 5, charter=False)
        main = [_p("Anthony Johnson", 40, charter=True)]
        self.assertEqual({"Anthony Johnson": "Pending"}, words([row], main))

    def test_name_on_both_programmes_keeps_its_own_row_campaign(self):
        row = _p("Daniel Tubman", 5, charter=False)
        main = [_p("Daniel Tubman", 40, charter=True),
                _p("Daniel Tubman", 41, charter=False)]
        self.assertEqual({"Daniel Tubman": "Passed"}, words([row], main))

    def test_owner_submitted_is_passed_even_off_the_roster_or_gone(self):
        # 278 old-week reps on the rolling tab, submitted, read NA off the fill
        self.assertEqual(
            {"Old Rep": "Passed", "Quit Later": "Passed", "Sara Rep": "Passed",
             "Anthony Johnson": "Passed"},
            words([_p("Old Rep", 5, submitted=True),
                   _p("Quit Later", 6, submitted=True, final_status="Terminated"),
                   _p("Sara Rep", 7, final_status="Sara+ Received"),
                   _p("Anthony Johnson", 8, charter=True,
                      final_status="Owner submitted", ov_bg="Pending")]))

    def test_submitted_rule_runs_with_nothing_read(self):
        self.assertEqual({"Old Rep": "Passed"},
                         words([_p("Old Rep", 5, submitted=True),
                                _p("Daniel Tubman", 6)], rosters={}))

    def test_row_without_the_column_is_skipped(self):
        self.assertEqual({}, words([_p("Daniel Tubman", 5, col=0)]))


class OtherTabWrites(unittest.TestCase):
    def setUp(self):
        run.ROSTERS.clear()
        run.ROSTERS.update({False: ATT})
        self.addCleanup(run.ROSTERS.clear)
        self.tabs = {}
        self.main = mock.MagicMock(id=config.OV_BG_OTHER_TABS[0])

        def by_id(gid):
            if gid not in self.tabs:
                ws = mock.MagicMock(id=gid, title=f"tab {gid}")
                ws.get_all_values.return_value = []
                self.tabs[gid] = ws
            return self.tabs[gid]
        self.main.spreadsheet.get_worksheet_by_id.side_effect = by_id
        self.people = mock.patch.object(
            run.sweep, "people",
            return_value=[_p("Daniel Tubman", 9, ov_bg="NA")]).start()
        self.addCleanup(mock.patch.stopall)

    def test_live_writes_only_that_column_raw_and_skips_the_main_tab(self):
        run._ov_bg_other_tabs(self.main, [], live=True)
        self.assertNotIn(config.OV_BG_OTHER_TABS[0], self.tabs)
        for gid in config.OV_BG_OTHER_TABS[1:]:
            ws = self.tabs[gid]
            self.assertEqual([{"range": "N9", "values": [["Passed"]]}],
                             ws.batch_update.call_args.args[0])
            self.assertEqual("RAW",
                             ws.batch_update.call_args.kwargs["value_input_option"])

    def test_dry_run_writes_nothing(self):
        run._ov_bg_other_tabs(self.main, [], live=False)
        for ws in self.tabs.values():
            ws.batch_update.assert_not_called()

    def test_nothing_read_this_pass_writes_only_the_submitted_rule(self):
        run.ROSTERS.clear()
        run._ov_bg_other_tabs(self.main, [], live=True)
        for ws in self.tabs.values():
            ws.batch_update.assert_not_called()   # Tubman: unread, not submitted

    def test_one_tab_failing_does_not_stop_the_others_or_raise(self):
        bad = config.OV_BG_OTHER_TABS[1]
        orig = self.main.spreadsheet.get_worksheet_by_id.side_effect

        def by_id(gid):
            if gid == bad:
                raise RuntimeError("429 quota")
            return orig(gid)
        self.main.spreadsheet.get_worksheet_by_id.side_effect = by_id
        run._ov_bg_other_tabs(self.main, [], live=True)
        self.tabs[config.OV_BG_OTHER_TABS[2]].batch_update.assert_called_once()


if __name__ == "__main__":
    unittest.main()
