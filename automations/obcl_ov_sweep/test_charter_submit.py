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



class BackgroundCheckStart(unittest.TestCase):
    """Megan 2026-11-30: "each time someone is added to charter - that this BG
    check gets ticked - that let's OV know to start 'scanning' sterling"."""

    def _p(self, **kw):
        base = dict(charter=True, final_status="Showed Up To CR",
                    bg_status="Sent", name="X", row=5)
        base.update(kw)
        return types.SimpleNamespace(**base)

    def test_every_open_spectrum_row_whatever_sterling_says(self):
        with mock.patch.object(run.sweep, "no_show", return_value=False):
            got = run._charter_bg_candidates([
                self._p(name="sent"), self._p(name="pending",
                                              bg_status="Taken - Pending"),
                self._p(name="att", charter=False),
                self._p(name="quit", final_status="Quit during CR")])
        self.assertEqual(["sent", "pending"], [p.name for p in got])

    def _run(self, cell, *, live=True, gate=True):
        people = [self._p(name="Ann A", row=7)]
        cells = _cells(c4=cell)
        reps = {"Ann A": cells}
        with mock.patch.object(run, "match",
                               return_value=({7: "Ann A"}, [])), \
             mock.patch.object(config, "CHARTER_BG_START_LIVE", gate), \
             mock.patch.object(owner_submit, "start_bg_check",
                               return_value=("started", "Ann A: ok")) as sb:
            run._charter_bg_start(object(), people, HEADS, reps, live=live)
        return sb

    def test_a_started_check_opens_nothing(self):
        self.assertFalse(self._run(DONE).called)

    def test_a_blank_check_gets_ticked_live(self):
        sb = self._run(BLANK)
        sb.assert_called_once()
        self.assertEqual(config.CHARTER_CAMPAIGN, sb.call_args.kwargs["campaign"])
        self.assertFalse(sb.call_args.kwargs["dry_run"])

    def test_gate_off_or_dry_pass_only_says_would(self):
        self.assertTrue(self._run(BLANK, gate=False).call_args.kwargs["dry_run"])
        self.assertTrue(self._run(BLANK, live=False).call_args.kwargs["dry_run"])


class StartBgCheckClicks(unittest.TestCase):
    def _go(self, checked_before, *, dry=False, checked_after=True):
        modal = mock.MagicMock()
        modal.locator.return_value.first.count.return_value = 1
        opens = [(modal, "Ann A"), (modal, "Ann A")]
        state = iter([checked_before, checked_after])
        with mock.patch.object(owner_submit.ov, "open_set_status",
                               side_effect=opens), \
             mock.patch.object(owner_submit.ov, "_click_any") as save, \
             mock.patch.object(owner_submit, "_checked",
                               side_effect=lambda b: next(state)), \
             mock.patch.object(owner_submit, "_shown", return_value=True), \
             mock.patch.object(owner_submit, "_tick", return_value=True) as tk:
            out = owner_submit.start_bg_check(mock.MagicMock(), "Ann A",
                                              campaign="C", dry_run=dry)
        return out, tk, save

    def test_already_ticked_is_never_clicked(self):
        (o, _d), tk, save = self._go(True)
        self.assertEqual("already", o)
        self.assertFalse(tk.called or save.called)

    def test_dry_never_clicks(self):
        (o, _d), tk, save = self._go(False, dry=True)
        self.assertEqual("would start", o)
        self.assertFalse(tk.called or save.called)

    def test_live_ticks_saves_and_confirms(self):
        (o, _d), tk, save = self._go(False)
        self.assertEqual("started", o)
        self.assertTrue(tk.called and save.called)

    def test_saved_but_not_ticked_says_check_by_hand(self):
        (o, d), _tk, _save = self._go(False, checked_after=False)
        self.assertEqual("refused", o)
        self.assertIn("CHECK BY HAND", d)

class CharterVerifyAll(unittest.TestCase):
    """Megan 2026-12-07: every Spectrum rep on Charter gets Phone + Email
    Verify ticked, not only the ones Sterling passed; the OBCL boxes only
    for a rep OwnerVille shows done."""

    def _go(self, phone_done, email_done, outcome=("verified", "A: ok")):
        import types
        from unittest import mock
        from automations.obcl_ov_sweep import run as R, owner_submit
        heads = ["Name", "Phone Verify", "Email Verify"]
        def cell(done):
            return {"text": "✓ 12/7" if done else "Required Action",
                    "html": '<i class="fa-check"></i>' if done else ""}
        reps = {"Ann A": [{"text": "Ann A"}, cell(phone_done), cell(email_done)]}
        p = types.SimpleNamespace(row=5, name="Ann A")
        with mock.patch.object(R, "match", return_value=({5: "Ann A"}, [])), \
             mock.patch.object(R.ov_table, "cell_done",
                               side_effect=lambda t, h="": t.startswith("✓")), \
             mock.patch.object(owner_submit, "verify_contact",
                               return_value=outcome) as vc:
            out = R._charter_verify_all(object(), [p], heads, reps, live=True)
        return vc, out

    def test_open_verify_is_ticked_and_obcl_marked(self):
        vc, out = self._go(False, True)
        vc.assert_called_once()
        self.assertEqual(["Phone Verify", "Email Verify"], [c for _p, c in out])

    def test_both_done_opens_nothing(self):
        vc, out = self._go(True, True)
        self.assertFalse(vc.called)
        self.assertEqual([], out)

    def test_refused_marks_nothing_on_the_obcl(self):
        _vc, out = self._go(False, False, outcome=("refused", "A: no box"))
        self.assertEqual([], out)


if __name__ == "__main__":
    unittest.main()


class OvBgStatusWiring(unittest.TestCase):
    """The OBCL's "OV BG Status" column (Megan 2026-12-01): NA / Pending /
    Passed off either programme's read, and only a changed cell is written."""

    def _p(self, **kw):
        base = dict(charter=True, name="Ann A", row=7, ov_bg_col=14, ov_bg="")
        base.update(kw)
        return types.SimpleNamespace(**base)

    def setUp(self):
        run.OV_BG_SAID.clear()
        self.addCleanup(run.OV_BG_SAID.clear)

    def _read(self, cell, *, charter, **kw):
        # an AT&T read is only ever handed AT&T rows, a Charter read Charter rows
        p = self._p(**{"charter": charter, **kw})
        with mock.patch.object(run, "match", return_value=({7: "Ann A"}, [])):
            run._ov_bg_read([p], HEADS, {"Ann A": _cells(c4=cell)},
                            charter=charter)
        return run.OV_BG_SAID.get((p.charter, "ann a"))

    def test_charter_green_is_pending_until_the_report_is_uploaded(self):
        # Anthony Johnson 2026-12-01: Started box ticked, Sterling still Sent.
        self.assertEqual("Pending", self._read(DONE, charter=True))
        run.OV_BG_SAID.clear()
        self.assertEqual("Passed", self._read(DONE, charter=False))

    def test_charter_green_with_the_report_uploaded_is_passed(self):
        up = {"text": "Photo Background Check",
              "html": "<div class='label label-success label-document'>Photo</div>"
                      "<div class='label label-success label-document'>"
                      "Background Check</div>"}
        p = self._p(charter=True)
        with mock.patch.object(run, "match", return_value=({7: "Ann A"}, [])):
            run._ov_bg_read([p], HEADS, {"Ann A": _cells(c4=DONE, c5=up)},
                            charter=True)
        self.assertEqual("Passed", run.OV_BG_SAID.get((True, "ann a")))

    def test_blank_is_na(self):
        self.assertEqual("NA", self._read(BLANK, charter=False))

    def _absent(self, *, complete):
        p = self._p(charter=False)
        with mock.patch.object(run, "match", return_value=({}, [p])):
            run._ov_bg_read([p], HEADS, {}, charter=False, complete=complete)
        return run.OV_BG_SAID.get((False, "ann a"))

    def test_not_on_the_roster_is_left_alone_even_off_a_complete_read(self):
        # 2026-12-01 13:27: Lucy 3's RES-AT&T read came back 60 of 203 while
        # calling itself complete. "Not found" is never written as NA hourly.
        self.assertIsNone(self._absent(complete=True))
        run.OV_BG_SAID.clear()
        self.assertIsNone(self._absent(complete=False))

    def test_a_row_with_no_column_is_not_read(self):
        self.assertIsNone(self._read(DONE, charter=True, ov_bg_col=0))

    def test_write_only_when_live_and_changed(self):
        ws = mock.MagicMock()
        run.OV_BG_SAID[(True, "ann a")] = "Passed"
        same = self._p(ov_bg="Passed")
        moved = self._p(name="Bo B", row=9, ov_bg="NA")
        run.OV_BG_SAID[(True, "bo b")] = "Passed"
        with mock.patch.object(run.sweep, "ov_bg_updates",
                               wraps=run.sweep.ov_bg_updates):
            run._ov_bg_write(ws, [same, moved], live=False)
            ws.batch_update.assert_not_called()
            run._ov_bg_write(ws, [same, moved], live=True)
        ws.batch_update.assert_called_once()
        self.assertEqual([{"range": "N9", "values": [["Passed"]]}],
                         ws.batch_update.call_args.args[0])

    def test_same_name_on_both_programmes_gets_its_own_answer(self):
        # Two Justin Garcias on 11.30: one Spectrum, one AT&T.
        run.OV_BG_SAID[(True, "ann a")] = "Passed"
        run.OV_BG_SAID[(False, "ann a")] = "NA"
        spec = self._p(charter=True, row=7, ov_bg="")
        att = self._p(charter=False, row=8, ov_bg="")
        ws = mock.MagicMock()
        run._ov_bg_write(ws, [spec, att], live=True)
        self.assertEqual([{"range": "N7", "values": [["Passed"]]},
                          {"range": "N8", "values": [["NA"]]}],
                         ws.batch_update.call_args.args[0])
