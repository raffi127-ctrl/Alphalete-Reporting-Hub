"""Carlos 2026-12-14, his own office: "if it gives you the option to override
then we should override unless the error says open and it was sent to ai that
day".

Run:  PYTHONPATH=. python -m unittest automations.oat_processing.test_override_offered
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.oat_processing import config, run as R
from automations.oat_processing.classify import Applicant

TODAY = dt.date.today()
D = lambda d: d.strftime("%B %d, %Y").replace(" 0", " ")


class _P:
    def wait_for_timeout(self, _ms):
        pass


def _send(dups, offered=True, flag=True):
    tried = []
    a = Applicant(first_name="Pat", last_name="Sample", phone="8175550142")
    empty = Path(tempfile.mkdtemp()) / "none.json"
    with mock.patch.object(config, "OVERRIDE_WHEN_OFFERED", flag), \
         mock.patch.object(R, "_push_ok_path", lambda: empty), \
         mock.patch.object(R, "read_current_applicant", lambda p, *x: a), \
         mock.patch.object(R, "_guard_office_now", lambda p, w: True), \
         mock.patch.object(R, "untick_send_boxes", lambda p, live: ""), \
         mock.patch.object(R, "_pad_short_last_name", lambda *x, **k: False), \
         mock.patch.object(R, "_queue_total", lambda p: 10), \
         mock.patch.object(R, "read_dup_rows", lambda p: dups), \
         mock.patch.object(R, "_click_first", lambda *x, **k: True), \
         mock.patch.object(R, "_send_landed", lambda *x, **k: "unknown"), \
         mock.patch.object(R, "_why_not_landed", lambda *x: None), \
         mock.patch.object(R, "_try_overwrite_send", lambda p: tried.append(1) or offered), \
         mock.patch.object(R, "_log", lambda *x: None):
        return R.do_send_ai(_P(), a, live=True), tried


class AfterSendClick(unittest.TestCase):
    def test_recent_former_rep_is_overwritten(self):
        out, tried = _send([{"status": "Brought On Board (Retired) ()",
                             "entered": D(TODAY - dt.timedelta(days=30))}])
        self.assertEqual((out, tried), ("sent_override", [1]))

    def test_any_status_is_overwritten_when_offered(self):
        for st in ("Removed from Call List (Incorrect Contact Info)", "No Answer",
                   "Open"):
            out, tried = _send([{"status": st,
                                 "entered": D(TODAY - dt.timedelta(days=3))}])
            self.assertEqual((out, tried), ("sent_override", [1]), st)

    def test_open_entered_today_is_not_overwritten(self):
        out, tried = _send([{"status": "Open", "entered": D(TODAY)}])
        self.assertEqual(tried, [])
        self.assertEqual(out, "send_unconfirmed")

    def test_no_overwrite_offered_is_left(self):
        out, tried = _send([{"status": "Left Message", "entered": D(TODAY)}],
                           offered=False)
        self.assertNotEqual(out, "sent_override")

    def test_other_offices_keep_the_9_month_wait(self):
        out, tried = _send([{"status": "Brought On Board (Retired) ()",
                             "entered": D(TODAY - dt.timedelta(days=30))}], flag=False)
        self.assertEqual((out, tried), ("send_unconfirmed", []))


class OverwriteSeenOnLoad(unittest.TestCase):
    def _go(self, dups):
        tried = []
        a = Applicant(first_name="Pat", last_name="Sample", phone="8175550142",
                      override_button=True)
        with mock.patch.object(config, "OVERRIDE_WHEN_OFFERED", True), \
             mock.patch.object(R, "read_dup_rows", lambda p: dups), \
             mock.patch.object(R, "_pad_short_last_name", lambda *x, **k: False), \
             mock.patch.object(R, "_try_overwrite_send", lambda p: tried.append(1) or True), \
             mock.patch.object(R, "_log", lambda *x: None):
            return R.do_override_send_ai(_P(), a, live=True), tried

    def test_open_today_left(self):
        self.assertEqual(self._go([{"status": "Open", "entered": D(TODAY)}]), ("left", []))

    def test_open_yesterday_overwritten(self):
        self.assertEqual(self._go([{"status": "Open",
                                    "entered": D(TODAY - dt.timedelta(days=1))}]),
                         ("sent_override", [1]))


class OnlyHisOffice(unittest.TestCase):
    def test_office_set(self):
        from automations.icd_alerts import resume_push as RP
        self.assertEqual(RP.OVERRIDE_OFFICES, {"11580"})
        self.assertFalse(config.OVERRIDE_WHEN_OFFERED)


if __name__ == "__main__":
    unittest.main()
