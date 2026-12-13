"""Speed fixes for a deep queue (Carlos 2026-12-13: "we need to speed this up").

1. The panel is asked for an attachment ONCE per applicant, not twice.
2. "Left Message" with the overwrite button on screen is overwritten and sent,
   not left for a person and retried every pass.
3. A send that will not stick is tried on two passes a day, then skipped.

Run:  PYTHONPATH=. python -m unittest automations.oat_processing.test_push_speed
"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.oat_processing import run as R
from automations.oat_processing.classify import Applicant


class AttachmentOnce(unittest.TestCase):
    def test_no_second_attachment_wait(self):
        calls = []

        class RD:
            def phone_from_attachment(self, _p):
                calls.append(1)
                return None, "no attachment on the panel"

        with mock.patch.object(R, "_rd_mod", lambda: RD()), \
             mock.patch.object(R, "_view_resume_link", lambda p: (None, None)), \
             mock.patch.object(R, "_view_resume_href", lambda p: ""), \
             mock.patch.object(R, "_log", lambda *a: None):
            ph, why = R.lookup_resume_phone(object(), attachment_tried=True)
            self.assertEqual(calls, [])
            self.assertIsNone(ph)
            R.lookup_resume_phone(object())          # every other caller unchanged
            self.assertEqual(calls, [1])


class _P:
    def wait_for_timeout(self, _ms):
        pass


def _send(dups, overwrite_ok=True):
    tried = []
    a = Applicant(first_name="Pat", last_name="Sample", phone="8175550142")
    with mock.patch.object(R, "read_current_applicant", lambda p, *x: a), \
         mock.patch.object(R, "_guard_office_now", lambda p, w: True), \
         mock.patch.object(R, "untick_send_boxes", lambda p, live: ""), \
         mock.patch.object(R, "_pad_short_last_name", lambda *x, **k: False), \
         mock.patch.object(R, "_queue_total", lambda p: 10), \
         mock.patch.object(R, "read_dup_rows", lambda p: dups), \
         mock.patch.object(R, "_click_first", lambda *x, **k: True), \
         mock.patch.object(R, "_send_landed", lambda *x, **k: "unknown"), \
         mock.patch.object(R, "_why_not_landed", lambda *x: None), \
         mock.patch.object(R, "_try_overwrite_send", lambda p: tried.append(1) or overwrite_ok), \
         mock.patch.object(R, "_log", lambda *x: None):
        return R.do_send_ai(_P(), a, live=True), tried


class LeftMessage(unittest.TestCase):
    def test_left_message_is_overwritten_and_sent(self):
        out, tried = _send([{"status": "Left Message", "entered": "December 2, 2026"}])
        self.assertEqual(out, "sent_override")
        self.assertEqual(tried, [1])

    def test_recent_former_rep_is_still_left_for_a_person(self):
        out, tried = _send([{"status": "Brought On Board (Retired) ()",
                             "entered": "November 17, 2026"}])
        self.assertEqual(out, "send_unconfirmed")
        self.assertEqual(tried, [])


class TwoPassesADay(unittest.TestCase):
    def test_skipped_after_two_failed_passes(self):
        d = tempfile.mkdtemp()
        a = Applicant(first_name="Pat", last_name="Sample")
        with mock.patch.object(R, "_unsent_path", lambda: Path(d) / "u.json"), \
             mock.patch.object(R, "_UNSENT", None), \
             mock.patch.object(R, "_log", lambda *x: None):
            self.assertEqual(R._skip_unsent(a), "")
            R._mark_unsent("pat sample")
            self.assertEqual(R._skip_unsent(a), "")
            R._mark_unsent("pat sample")
            before = R._SETTLED_SKIPS
            self.assertEqual(R._skip_unsent(a), "unsent_skip")
            self.assertEqual(R._SETTLED_SKIPS, before + 1)   # a page-turn, not a slot
            self.assertTrue((Path(d) / "u.json").exists())


if __name__ == "__main__":
    unittest.main()
