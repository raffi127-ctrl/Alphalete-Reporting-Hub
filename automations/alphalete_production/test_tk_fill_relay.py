"""TK fill can read Raf's own machine first (lucy-cleanup 3.8, 2026-12-01).

Raf's MacBook relays his office's knocks through the day; on 11/23-11/30 they
matched this fill's ownerville scrape on every rep (172 rep-days, 0 diffs).
Pinned here:
  * OFF unless TK_FILL_RELAY=1 / --relay (Megan OKs going live separately)
  * a fresh relay row is used; a stale, missing or someone-else's row scrapes
  * only TODAY reads the relay -- a --date repair always scrapes
  * a broken relay read never fails the fill

  python -m automations.alphalete_production.test_tk_fill_relay

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import datetime as dt
import json
import unittest
from unittest import mock

from automations.alphalete_production import tk_fill as T
from automations.rashad_metrics import knocks_relay as K

NOW = dt.datetime(2026, 12, 1, 17, 0, 0)
HEADER = ["Office", "Day", "Rows JSON", "Tracker JSON", "Rep Count",
          "Received At", "Local Time", "Last Posted At"]
RAW = [{"id": "1", "rep": "Danneh Alpha", "first knock": "1:19 PM",
        "last knock": "4:50 PM", "no answer": "20", "already has at&t": "1",
        "talk to - not interested": "3", "presentation – not interested": "",
        "come back": "2", "sale": "5", "inaccessible": "", "do not knock": "",
        "total knocks": "31", "total leads knocked": "30"}]


def _values(received="12/1/2026 16:52:10", key="raf", day="2026-12-01"):
    return [HEADER, [key, day, json.dumps(RAW), "[]", "1", received, "", ""]]


class TodaysRows(unittest.TestCase):
    def setUp(self):
        office = mock.Mock(owner="Rafael Hidalgo", active=True, campaign="att")
        from automations.icd_alerts import offices as O
        from automations.icd_alerts import campaign_guard
        self.patches = [
            mock.patch.object(O, "get", return_value=office),
            mock.patch.object(O, "is_enrolled", return_value=True),
            mock.patch.object(campaign_guard, "check", return_value=""),
            mock.patch.object(K, "_rollout", return_value=None),
        ]
        for p in self.patches:
            p.start()
        self.log = []

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def _rows(self, **kw):
        return K.todays_rows("raf", "Rafael Hidalgo", now=NOW,
                             log=self.log.append, values=_values(**kw))

    def test_fresh_relay_is_used(self):
        rows = self._rows()
        self.assertTrue(rows)
        self.assertEqual(rows[0][T.COL_REP], "Danneh Alpha")
        self.assertEqual(T._as_int(rows[0][T.COL_TOTAL_KNOCKS]), 31)

    def test_stale_relay_scrapes(self):
        self.assertIsNone(self._rows(received="12/1/2026 15:59:00"))
        self.assertIn("min ago", self.log[-1])

    def test_no_row_for_today_scrapes(self):
        self.assertIsNone(self._rows(day="2026-11-30"))

    def test_someone_elses_office_scrapes(self):
        self.assertIsNone(K.todays_rows("raf", "Carlos Smith", now=NOW,
                                        log=self.log.append, values=_values()))


class FillHook(unittest.TestCase):
    def test_off_by_default(self):
        self.assertFalse(T.USE_RELAY)

    def test_only_today_reads_the_relay(self):
        with mock.patch.object(K, "todays_rows", return_value=[{"Rep": "x"}]) as tr:
            self.assertIsNone(T.relay_records(dt.date(2026, 11, 30),
                                              NOW.replace(tzinfo=T.CENTRAL)))
            tr.assert_not_called()
            self.assertEqual(T.relay_records(NOW.date(), NOW.replace(tzinfo=T.CENTRAL)),
                             [{"Rep": "x"}])

    def test_a_broken_relay_read_scrapes(self):
        with mock.patch.object(K, "todays_rows", side_effect=RuntimeError("boom")), \
             mock.patch.object(T, "_log"):
            self.assertIsNone(T.relay_records(NOW.date(), NOW.replace(tzinfo=T.CENTRAL)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
