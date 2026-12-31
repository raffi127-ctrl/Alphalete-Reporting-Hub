"""A rejected owner submit goes to recruiting with its reason. Nothing posts.

    python -m unittest automations.obcl_ov_sweep.test_sent_back_ask
"""
import base64
import unittest
from unittest import mock

from automations.icd_onboarding import press_hiccups, presses
from automations.obcl_ov_sweep import owner_submit as OS
from automations.obcl_ov_sweep import run as R
from automations.obcl_ov_sweep import sent_back_ask as A

NOTE = ("Rep photo must be taken professionally with blank or colored solid "
        "background and remove headwear. Please retake and resubmit.")
SHUT = "\n".join(f"{s}\nCOMPLETED" for s in OS.REQUIRED) + \
    "\nOWNER SUBMIT\nAction Required\nBadge\nPENDING"
FULL = SHUT.replace("Action Required",
                    "Action Required Resubmit Reason: Other Note: *" + NOTE)
NAME = "Myrathal Hernandez"


class Slack:
    def __init__(self, fail=False):
        self.msgs, self.fail = [], fail
        self.files, self.fail_photo = [], False

    def chat_postMessage(self, channel, text, thread_ts=None):
        if self.fail:
            raise RuntimeError("down")
        ts = str(len(self.msgs) + 1)
        self.msgs.append({"channel": channel, "text": text, "ts": ts,
                          "thread": thread_ts})
        return {"ts": ts}

    def files_upload_v2(self, **kw):
        if self.fail_photo:
            raise RuntimeError("upload down")
        self.files.append(kw)

    def conversations_history(self, **kw):
        return {"messages": [m for m in self.msgs if not m["thread"]]}

    def conversations_replies(self, channel, ts, limit):
        return {"messages": [m for m in self.msgs if ts in (m["ts"], m["thread"])]}


def refusal(full=FULL, page=None):
    modal = mock.MagicMock()
    modal.locator.return_value.filter.return_value.first.evaluate\
        .return_value = "https://ov/photo"
    modal.inner_text.return_value = SHUT
    modal.text_content.return_value = full
    with mock.patch.object(OS.ov, "open_set_status", return_value=(modal, NAME)), \
            mock.patch.object(OS, "_open_owner_submit",
                              return_value=(None, None, False)), \
            mock.patch.object(OS, "_tick", side_effect=AssertionError), \
            mock.patch.object(OS.ov, "_click_any", side_effect=AssertionError):
        return OS.submit_one(page or mock.MagicMock(), NAME, dry_run=False)


def refusal_detail():
    return f"Owner Submit was Action Required — {OS.SENT_BACK_MARK}{NOTE}"


class Rejections(unittest.TestCase):
    def test_the_reason_is_read_and_nothing_pressed(self):
        out, detail = refusal()
        self.assertEqual(out, "refused")
        self.assertEqual(A.reason_of(detail), NOTE)
        self.assertFalse(press_hiccups.is_hiccup(detail))
        self.assertFalse(presses.is_not_ready(detail))

    def test_no_resubmit_is_still_a_missing_box(self):
        self.assertIsNone(A.reason_of(refusal(SHUT)[1]))

    def test_text_run_together(self):
        m = mock.MagicMock()
        m.text_content.return_value = \
            "Owner SubmitAction RequiredResubmitReason: OtherNote: *No hats.Badge"
        self.assertEqual(OS.rejection_reason(m), "No hats.")

    def test_posts_once_and_again_for_a_new_reason(self):
        c = Slack()
        for _ in range(2):
            self.assertTrue(A.ask(NAME, NOTE, client=c, log=lambda *a: None))
        self.assertEqual([(m["channel"], m["thread"]) for m in c.msgs],
                         [(A.CHANNEL, None), (A.CHANNEL, "1")])
        A.ask(NAME, "Other thing", client=c, log=lambda *a: None)
        self.assertEqual(len(c.msgs), 4)

    def _photo(self, data, full=FULL):
        page = mock.MagicMock()
        page.evaluate.return_value = base64.b64encode(data).decode()
        refusal(full, page)
        self.addCleanup(OS.SENT_BACK_PHOTOS.clear)
        got = OS.SENT_BACK_PHOTOS.get(NAME)
        if got:
            self.addCleanup(got.unlink, missing_ok=True)
        return got

    def test_the_submitted_photo_goes_in_the_thread(self):
        jpg = b"\xff\xd8\xffabc"
        f = self._photo(jpg)
        self.assertEqual(f.read_bytes(), jpg)
        c = Slack()
        self.assertEqual(A.hand_over([(NAME, refusal_detail())], "raf", client=c,
                                     log=lambda *a: None), [])
        self.assertEqual((c.files[0]["thread_ts"], c.files[0]["file"]),
                         ("1", str(f)))

    def test_only_a_real_photo_and_only_for_a_photo_rejection(self):
        self.assertIsNone(self._photo(b"<html>login"))
        self.assertIsNone(self._photo(b"\xff\xd8\xffabc", FULL.replace(
            NOTE, "Please provide proof of SSN.")))

    def test_a_failed_photo_does_not_lose_the_post(self):
        c = Slack()
        c.fail_photo = True
        self.assertTrue(A.ask(NAME, NOTE, photo="x.jpg", client=c,
                              log=lambda *a: None))
        self.assertEqual(len(c.msgs), 2)

    def test_what_stays_with_megan_and_eve(self):
        fails = [(NAME, refusal()[1]), ("Ada", "Save Changes failed")]
        q = {"log": lambda *a: None}
        self.assertEqual(A.hand_over(fails, "raf", client=Slack(), **q), fails[1:])
        self.assertEqual(A.hand_over(fails, "raf", client=Slack(True), **q), fails)
        c = Slack()
        self.assertEqual(A.hand_over(fails, "carlos", client=c, **q), fails)
        self.assertEqual(c.msgs, [])

    def test_both_alerts_hand_over_first(self):
        one = [(NAME, refusal()[1])]
        with mock.patch.object(A, "ask", return_value=True) as ask, \
                mock.patch("automations.shared.incident_thread.open_or_followup",
                           side_effect=AssertionError("corrections")):
            presses._alert("raf", "owner submit", one, log=lambda *a: None)
            with mock.patch.object(R, "SUBMIT_FAILURES", one):
                R._alert_failures(True)
        self.assertEqual(ask.call_count, 2)


if __name__ == "__main__":
    unittest.main()
