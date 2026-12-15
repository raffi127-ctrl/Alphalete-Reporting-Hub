"""Carlos 2026-12-14: a re-applicant he has looked at and wants sent anyway
(here a former rep inside the 9-month wait) goes on his office's push list; the
walk then overwrites and sends them, from the list's date on, once.

Run:  PYTHONPATH=. python -m unittest automations.oat_processing.test_push_ok_list
"""
from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.oat_processing import run as R
from automations.oat_processing.classify import Applicant

RETIRED = [{"status": "Brought On Board (Retired) ()", "entered": "March 17, 2026",
            "phone": "15555550142", "cell": "", "email": "old@example.com"}]


class _P:
    def wait_for_timeout(self, _ms):
        pass


class Matching(unittest.TestCase):
    def setUp(self):
        self.a = Applicant(first_name="Pat", last_name="Sample", phone="")
        self.today = dt.date(2026, 12, 15)

    def test_matches_on_the_duplicate_tables_number(self):
        rows = [{"phone": "555-555-0142", "from": "2026-12-15"}]
        self.assertEqual(R.push_ok_index(self.a, RETIRED, self.today, rows), 0)

    def test_matches_on_email(self):
        rows = [{"email": "OLD@example.com", "from": "2026-12-15"}]
        self.assertEqual(R.push_ok_index(self.a, RETIRED, self.today, rows), 0)

    def test_not_before_its_date(self):
        rows = [{"phone": "5555550142", "from": "2026-12-15"}]
        self.assertIsNone(R.push_ok_index(self.a, RETIRED, dt.date(2026, 12, 14), rows))

    def test_done_entries_and_undated_entries_never_match(self):
        self.assertIsNone(R.push_ok_index(
            self.a, RETIRED, self.today,
            [{"phone": "5555550142", "from": "2026-12-15", "done": "2026-12-15T05:31:00"},
             {"phone": "5555550142"}]))

    def test_other_numbers_do_not_match(self):
        rows = [{"phone": "5555550199", "from": "2026-12-01"}]
        self.assertIsNone(R.push_ok_index(self.a, RETIRED, self.today, rows))


class Walk(unittest.TestCase):
    def _send(self, rows, ok=True):
        tmp = Path(tempfile.mkdtemp()) / "push-ok.json"
        tmp.write_text(json.dumps(rows))
        tried = []
        a = Applicant(first_name="Pat", last_name="Sample", phone="15555550142")
        with mock.patch.object(R, "_push_ok_path", lambda: tmp), \
             mock.patch.object(R, "read_current_applicant", lambda p, *x: a), \
             mock.patch.object(R, "_guard_office_now", lambda p, w: True), \
             mock.patch.object(R, "untick_send_boxes", lambda p, live: ""), \
             mock.patch.object(R, "_pad_short_last_name", lambda *x, **k: False), \
             mock.patch.object(R, "_queue_total", lambda p: 10), \
             mock.patch.object(R, "read_dup_rows", lambda p: RETIRED), \
             mock.patch.object(R, "_click_first", lambda *x, **k: True), \
             mock.patch.object(R, "_send_landed", lambda *x, **k: "unknown"), \
             mock.patch.object(R, "_why_not_landed", lambda *x: None), \
             mock.patch.object(R, "_try_overwrite_send", lambda p: tried.append(1) or ok), \
             mock.patch.object(R, "_log", lambda *x: None):
            out = R.do_send_ai(_P(), a, live=True)
        return out, tried, json.loads(tmp.read_text())

    def test_listed_former_rep_is_overwritten_and_marked_done(self):
        out, tried, rows = self._send([{"phone": "5555550142", "from": "2000-01-01"}])
        self.assertEqual(out, "sent_override")
        self.assertEqual(tried, [1])
        self.assertTrue(rows[0].get("done"))

    def test_unlisted_former_rep_inside_9_months_still_waits(self):
        out, tried, _ = self._send([])
        self.assertEqual(out, "send_unconfirmed")
        self.assertEqual(tried, [])

    def test_failed_overwrite_is_not_marked_done(self):
        out, tried, rows = self._send([{"phone": "5555550142", "from": "2000-01-01"}], ok=False)
        self.assertNotEqual(out, "sent_override")
        self.assertFalse(rows[0].get("done"))


if __name__ == "__main__":
    unittest.main()
