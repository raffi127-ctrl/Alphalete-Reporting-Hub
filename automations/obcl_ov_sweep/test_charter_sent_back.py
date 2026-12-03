"""Charter's own boxes tick on from OwnerVille, and a rep Charter sends back
gets Charter's note in Final Status, in red, and nothing more -- Megan
2026-12-02: "anytime charter comes back with a request we should put what they
say in the 'final Status' column and not do anything more for them- it should
also be red" / "once it's corrected by the team, we should still update the
tick boxes if they go green in OV".

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.obcl_ov_sweep.test_charter_sent_back
"""
from __future__ import annotations

import types
import unittest
from unittest import mock

from automations.obcl_ov_sweep import config, ov_table, owner_submit, run, sweep
from automations.obcl_ov_sweep.test_charter_submit import BLANK, DONE, HEADS, _cells

PILLS = {"text": "Photo Background Check Government ID Privacy Notice",
         "html": "<div class='label label-danger label-document'> Photo </div>"
                 "<div class='label label-success label-document'> <i class='fa fa-check'></i> Background Check </div>"
                 "<div class='label label-warning label-document'> <i class='fa fa-exclamation-triangle'></i> Government ID </div>"
                 "<div class='label label-success label-document'> <i class='fa fa-check'></i> Privacy Notice </div>"}
CORRECTABLE = {"text": "Correctable",
               "html": "<div class='label label-danger'><i class='fa fa-ban'></i> Correctable</div>"}
ACCEPTED = {"text": "Accepted", "html": "<div class='label label-success'>Accepted</div>"}
EXTRA = {label: 20 + i for i, label in enumerate(config.CHARTER_BOXES)}


def _p(name, row, *, charter=True, ticked=(), final="Showed Up To CR",
       blue_ink=True, submitted=False):
    return types.SimpleNamespace(
        name=name, row=row, charter=charter, final_status=final, status_col=12,
        extra_cols=dict(EXTRA), extra_ticked={c: c in ticked for c in EXTRA},
        cols={"Owner Submit": 40}, ticked={"Owner Submit": submitted},
        blue_ink=blue_ink)


class BoxDone(unittest.TestCase):
    def test_pills(self):
        cells = _cells(c5=PILLS)
        self.assertFalse(ov_table.charter_box_done(HEADS, cells, "pill", "photo"))
        self.assertTrue(ov_table.charter_box_done(HEADS, cells, "pill", "background check"))
        self.assertTrue(ov_table.charter_box_done(HEADS, cells, "pill", "government id"))
        self.assertTrue(ov_table.charter_box_done(HEADS, cells, "pill", "privacy notice"))
        self.assertIsNone(ov_table.charter_box_done(HEADS, cells, "pill", "ny certificate"))

    def test_columns(self):
        cells = _cells(c6=DONE, c7=BLANK)
        self.assertTrue(ov_table.charter_box_done(HEADS, cells, "col", "phone verify"))
        self.assertFalse(ov_table.charter_box_done(HEADS, cells, "col", "email verify"))
        self.assertIsNone(ov_table.charter_box_done(HEADS, cells, "col", "no such column"))


class BoxTicks(unittest.TestCase):
    REPS = {"Troy Cogdell": _cells(c5=PILLS, c7=BLANK)}

    def test_ticks_only_what_ov_shows_done_and_is_unticked(self):
        got = {c for _p_, c in run.charter_box_ticks(
            [_p("Troy Cogdell", 117, ticked=("Phone Verify",))], HEADS, self.REPS)}
        self.assertEqual({"BG Report Uploaded", "ID Uploaded",
                          "Privacy Notice Signed", "Charter D2D Course",
                          "Data Security Course"}, got)

    def test_att_rows_and_gone_rows_are_left_alone(self):
        self.assertEqual([], run.charter_box_ticks(
            [_p("Troy Cogdell", 117, charter=False),
             ], HEADS, self.REPS))
        self.assertEqual([], run.charter_box_ticks(
            [_p("Troy Cogdell", 117, final="Terminated")], HEADS, self.REPS))

    def test_sent_back_reps_still_get_their_boxes(self):
        reps = {"Troy Cogdell": _cells(c5=PILLS, c10=CORRECTABLE)}
        self.assertTrue(run.charter_box_ticks(
            [_p("Troy Cogdell", 117, final="Charter: Please submit non driving form")],
            HEADS, reps))


class SentBack(unittest.TestCase):
    REPS = {"Donnell Allen": _cells(c10=CORRECTABLE)}

    def test_note_goes_to_final_status(self):
        got = run.sent_back_updates([_p("Donnell Allen", 69)], self.REPS,
                                    {"Donnell Allen": "Please provide proof of SSN."})
        self.assertEqual([("Donnell Allen", "Charter: Please provide proof of SSN.")],
                         [(p.name, t) for p, t in got])

    def test_same_note_is_not_rewritten_and_unread_note_still_flags(self):
        same = _p("Donnell Allen", 69, final="Charter: Please provide proof of SSN.")
        self.assertEqual([], run.sent_back_updates(
            [same], self.REPS, {"Donnell Allen": "Please provide proof of SSN."}))
        got = run.sent_back_updates([_p("Donnell Allen", 69)], self.REPS,
                                    {"Donnell Allen": ""})
        self.assertTrue(got[0][1].startswith(config.SENT_BACK_PREFIX))

    def test_not_sent_back_or_att_is_untouched(self):
        self.assertEqual([], run.sent_back_updates([_p("Donnell Allen", 69)],
                                                   self.REPS, {}))
        self.assertEqual([], run.sent_back_updates(
            [_p("Donnell Allen", 69, charter=False)], self.REPS,
            {"Donnell Allen": "x"}))

    def test_note_parsed_from_the_modal_text(self):
        txt = ("Owner Submit Correctable Resubmit Resubmit Note: Please provide "
               "proof of SSN. Badge Required Action Notes Save Changes Close")
        self.assertEqual("Please provide proof of SSN.", owner_submit.resubmit_note(txt))
        self.assertEqual("", owner_submit.resubmit_note("Owner Submit NOT SUBMITTED"))

    def test_resubmitted_rep_goes_back_to_owner_submitted(self):
        p = _p("Donnell Allen", 69, final="Charter: Please provide proof of SSN.",
               submitted=True)
        p.status_col = 12
        with mock.patch.object(sweep, "_gone", return_value=False):
            self.assertEqual([p], sweep.status_updates([p]))


class ExtrasWrite(unittest.TestCase):
    def setUp(self):
        run.ROSTERS.clear(); run.SENT_BACK_NOTES.clear()
        run.ROSTERS[True] = (HEADS, {"Donnell Allen": _cells(c5=PILLS, c10=CORRECTABLE)})
        run.SENT_BACK_NOTES["Donnell Allen"] = "Please provide proof of SSN."
        self.addCleanup(run.ROSTERS.clear); self.addCleanup(run.SENT_BACK_NOTES.clear)
        self.ws = mock.MagicMock(id=7, title="D2D OBCL 11.30")
        self.ws.get_all_values.return_value = []
        mock.patch.object(run.sweep, "people",
                          return_value=[_p("Donnell Allen", 69)]).start()
        self.addCleanup(mock.patch.stopall)

    def test_live_ticks_and_writes_the_red_note(self):
        run._charter_extras(self.ws, [], live=True)
        ticks = self.ws.batch_update.call_args_list[0].args[0]
        self.assertTrue(all(t["values"] == [["TRUE"]] for t in ticks))
        reqs = self.ws.spreadsheet.batch_update.call_args.args[0]["requests"]
        self.assertEqual({"setDataValidation", "repeatCell"},
                         {k for r in reqs for k in r})
        self.assertEqual(config.SENT_BACK_RED,
                         reqs[1]["repeatCell"]["cell"]["userEnteredFormat"]["backgroundColor"])
        note = self.ws.batch_update.call_args_list[1]
        self.assertEqual([{"range": "L69", "values": [["Charter: Please provide proof of SSN."]]}],
                         note.args[0])
        self.assertEqual("RAW", note.kwargs["value_input_option"])

    def test_dry_writes_nothing(self):
        run._charter_extras(self.ws, [], live=False)
        self.ws.batch_update.assert_not_called()
        self.ws.spreadsheet.batch_update.assert_not_called()

    def test_no_charter_read_this_pass_does_nothing(self):
        run.ROSTERS.clear()
        everyone = ["kept"]
        self.assertIs(everyone, run._charter_extras(self.ws, everyone, live=True))


class NoteIsNotGone(unittest.TestCase):
    def test_a_note_with_a_gone_word_keeps_the_rep(self):
        self.assertFalse(sweep._gone("Charter: Background check failed review"))
        self.assertFalse(sweep._gone("Charter: Agent declined the grid, please resend"))
        self.assertTrue(sweep._gone("Terminated"))
        self.assertTrue(sweep._gone("Failed BGC"))


class TextLine(unittest.TestCase):
    def test_caption_counts_charter_requests(self):
        from automations.obcl_ov_sweep import snapshot as sn
        made = [(sn.GROUPS[0], "Spectrum", 2, None), (sn.GROUPS[2], "Spectrum", 4, None)]
        cap = sn.caption(made, campaigns=["Spectrum"], totals={"Spectrum": 6},
                         charter_requests=4)
        self.assertIn("🔴 4 reps have update requests from Charter", cap)
        self.assertIn("🔴 1 rep has an update request from Charter",
                      sn.caption(made, charter_requests=1))
        self.assertNotIn("Charter", sn.caption(made))

    def test_count_comes_from_the_red_final_statuses(self):
        from automations.obcl_ov_sweep import snapshot as sn
        recs = [{"Final Status": {"v": "Charter: Please provide proof of SSN."}},
                {"Final Status": {"v": "Showed Up To CR"}},
                {"Final Status": {"v": "charter: lower case too"}}]
        self.assertEqual(2, sn.charter_requests(recs))


class OvBgOnThePictures(unittest.TestCase):
    def test_both_pictures_show_ov_bg_as_text_after_bg_status(self):
        from automations.obcl_ov_sweep import snapshot as sn
        for cols in (sn.COLUMNS, sn.SPECTRUM_COLUMNS):
            i = cols.index("BG Status : Last Checked")
            self.assertEqual("OV BG Status", cols[i + 1])
        self.assertNotIn("OV BG Status", sn.CHECKBOXES)
        self.assertIn("Digi Docs", sn.CHECKBOXES)
        self.assertNotIn("BG Status : Last Checked", sn.CHECKBOXES)
        self.assertIn("OV BG Status", sn.READ)


if __name__ == "__main__":
    unittest.main()
