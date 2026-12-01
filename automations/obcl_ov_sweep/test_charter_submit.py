"""Owner Submit for Charter (Spectrum) reps -- Megan 2026-11-30: "we need to
make sure you can owner submit the charter people".

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.obcl_ov_sweep.test_charter_submit
"""
from __future__ import annotations

import types
import unittest
from unittest import mock

from automations.obcl_ov_sweep import config, ov_table, owner_submit, run

HEADS = ["ID", "FIRST", "LAST", "4B COMPLIANCE", "BACKGROUND CHECK",
         "UPLOAD DOCUMENTS", "PHONE VERIFY", "EMAIL VERIFY",
         "CHARTER COMMUNICATIONS – D2D",
         "DATA SECURITY AND INTEGRITY TRAINING", "OWNER SUBMIT", "BADGE",
         "PROGRESS"]
DONE = {"text": "11/30/26 9:33 AM", "html": "<i class='fa fa-check text-success'></i>"}
BLANK = {"text": "", "html": ""}
UP_OK = {"text": "Photo Background Check Government ID Privacy Notice Proof of SSN",
         "html": "<div class='label label-success label-document'>Photo</div>"
                 "<div class='label label-default label-document'>Proof of SSN</div>"}
UP_RED = {"text": "Photo Background Check Government ID Privacy Notice",
          "html": "<div class='label label-success label-document'>Photo</div>"
                  "<div class='label label-danger label-document'>Privacy Notice</div>"}


def _cells(**over):
    c = [BLANK, BLANK, BLANK, DONE, DONE, UP_OK, DONE, DONE, DONE, DONE,
         BLANK, BLANK, BLANK]
    for i, v in over.items():
        c[int(i[1:])] = v
    return c


class CharterReady(unittest.TestCase):
    def test_everything_but_badge_is_ready(self):
        self.assertEqual(("ready", []), ov_table.charter_ready(HEADS, _cells()))

    def test_a_red_required_pill_blocks(self):
        state, gaps = ov_table.charter_ready(HEADS, _cells(c5=UP_RED))
        self.assertEqual("not_ready", state)
        self.assertEqual(["UPLOAD DOCUMENTS"], gaps)

    def test_an_open_course_blocks(self):
        state, gaps = ov_table.charter_ready(HEADS, _cells(c9=BLANK))
        self.assertEqual("not_ready", state)
        self.assertIn("DATA SECURITY AND INTEGRITY TRAINING", gaps)

    def test_review_in_progress_is_already(self):
        os_cell = {"text": "Review in Progress", "html": ""}
        self.assertEqual("already",
                         ov_table.charter_ready(HEADS, _cells(c10=os_cell))[0])

    def test_rejected_is_never_ready(self):
        os_cell = {"text": "Rejected", "html": "<span class='danger'>"}
        self.assertEqual("rejected",
                         ov_table.charter_ready(HEADS, _cells(c10=os_cell))[0])

    def test_missing_column_has_no_opinion(self):
        heads = [h for h in HEADS if not h.startswith("PHONE")]
        cells = _cells()
        del cells[6]
        self.assertEqual("unknown", ov_table.charter_ready(heads, cells)[0])


class CharterSections(unittest.TestCase):
    MODAL = "\n".join([
        "4B Compliance", "Completed", "Background Check", "Completed",
        "Upload Documents", "Completed", "Phone Verify", "Completed",
        "Email Verify", "Completed", "Charter Communications – D2D",
        "Completed", "Data Security and Integrity Training", "Completed",
        "Owner Submit", "Required Action", "NOT SUBMITTED",
        "Badge", "Required Action"])

    def _modal(self, text):
        return types.SimpleNamespace(inner_text=lambda: text)

    def test_charter_modal_has_no_blockers_on_its_own_list(self):
        st = owner_submit.section_states(self._modal(self.MODAL))
        self.assertEqual([], owner_submit.blockers(
            st, owner_submit.CHARTER_REQUIRED))

    def test_att_list_would_wrongly_block_it(self):
        st = owner_submit.section_states(self._modal(self.MODAL))
        self.assertTrue(owner_submit.blockers(st))     # Login Created etc.

    def test_rejected_is_refused_never_resubmitted(self):
        text = self.MODAL.replace("Required Action\nNOT SUBMITTED",
                                  "Rejected\nResubmit Note: Telecom D2D – "
                                  "Commission Grid compliance document required")
        modal = self._modal(text)
        with mock.patch.object(owner_submit.ov, "open_set_status",
                               return_value=(modal, "Yashica Brown")):
            outcome, detail = owner_submit.submit_one(
                object(), "Yashica Brown", dry_run=False,
                campaign=config.CHARTER_CAMPAIGN,
                required=owner_submit.CHARTER_REQUIRED)
        self.assertEqual("refused", outcome)
        self.assertIn("REJECTED", detail)
        self.assertIn("Commission Grid", detail)


class WhoTheSweepPresses(unittest.TestCase):
    def _p(self, **kw):
        base = dict(charter=True, cols={"Owner Submit": 27},
                    ticked={"Owner Submit": False}, final_status="Showed Up To CR",
                    bg_status="Passed", name="X")
        base.update(kw)
        return types.SimpleNamespace(**base)

    def test_only_spectrum_open_passed(self):
        with mock.patch.object(run.sweep, "no_show", return_value=False):
            got = run._charter_candidates([
                self._p(name="ok"),
                self._p(name="att", charter=False),
                self._p(name="done", ticked={"Owner Submit": True}),
                self._p(name="bg", bg_status="Taken - Pending"),
                self._p(name="sent", bg_status="Sent"),
                self._p(name="quit", final_status="Quit")])
        self.assertEqual(["ok"], [p.name for p in got])

    def test_charter_gates_are_their_own_switches(self):
        # Live since Megan's "Commit, live" (2026-11-30); both are separate
        # from OWNER_SUBMIT_LIVE so Spectrum can be paused on its own.
        self.assertIsInstance(config.CHARTER_OWNER_SUBMIT_LIVE, bool)
        self.assertIsInstance(config.CHARTER_VERIFY_LIVE, bool)


if __name__ == "__main__":
    unittest.main()
