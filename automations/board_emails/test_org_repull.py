"""The Org email re-pulls its own half-loaded section (Megan 2027-01-01).
Offline: queue, Slack, Sheets and the send are all mocked.

    python -m unittest automations.board_emails.test_org_repull
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.board_emails import auto_send as A
from automations.board_emails.test_auto_send import THU, AutoSendTest, Fake
from automations.captainship_drafts import board_repull as R

LOW = ["Retail NL looks half-loaded: 23 on Thursday vs 52 the Thursday before"]


class OrgRepull(unittest.TestCase):
    run_once = AutoSendTest.run_once
    seed_roster = AutoSendTest.seed_roster
    _at = AutoSendTest._at

    def setUp(self):
        AutoSendTest.setUp(self)
        self.rows = []
        for p in (mock.patch.object(R, "_queue_rows", lambda: self.rows),
                  mock.patch("automations.day_orchestrator.mini_control."
                             "enqueue", self._enqueue)):
            p.start()
            self.addCleanup(p.stop)

    def _enqueue(self, action, args, **kw):
        self.rows.append([A._ct_now().isoformat(), action, args, kw["by"],
                          "queued"])

    def _fake(self, plausible=LOW):
        f = Fake(self.tmp, THU)
        f.target.tableau_deadline = A.ORG.tableau_deadline
        f.target.ask_when_late = True
        f.target.plausible_short = lambda d: list(plausible)
        self.seed_roster(f)
        return f

    def _go(self, f, h, m=0, short=()):
        f.calls.clear()
        with self._at(THU, h, m) if m else self._at(THU, h):
            return self.run_once(f, THU, short=lambda: list(short))

    def test_only_the_org_email_does_it(self):
        self.assertTrue(A.ORG.plausible_short)
        self.assertIsNone(A.COUNTRY.plausible_short)

    def test_same_number_after_the_repull_is_a_real_low_day(self):
        f = self._fake()
        self._go(f, 7, short=LOW)
        self.assertEqual([r[2] for r in self.rows],
                         [R.args_for(["Retail NL"])])
        self.assertIn("'Retail NL,Retail Internet'", self.rows[0][2])
        self.assertEqual(self._go(f, 7, short=LOW), 1)      # still pulling
        self.assertEqual(len(self.rows), 1)                 # asked once
        self.assertEqual(f.calls, [])
        self.rows[0][4] = "done"
        self.assertEqual(self._go(f, 7, short=LOW), 1)
        self.assertEqual(f.kinds(), ["rebuild"])            # from the new board
        self.assertEqual(self._go(f, 7, short=LOW), 0)
        self.assertEqual(f.kinds().count("send"), 1)

    def test_a_number_that_is_not_normal_still_asks_a_person(self):
        f = self._fake(plausible=[])
        self._go(f, 7, short=LOW)
        self.rows[0][4] = "done"
        self._go(f, 8, short=LOW)
        self._go(f, 8, short=LOW)
        self.assertIn("reply", f.kinds())
        self.assertNotIn("send", f.kinds())

    def test_a_failed_repull_confirms_nothing(self):
        f = self._fake()
        self._go(f, 7, short=LOW)
        self.rows[0][4] = "failed"
        self._go(f, 7, short=LOW)
        self.assertEqual(f.calls, [])

    def test_no_rebuild_while_the_board_is_still_filling(self):
        f = self._fake()
        self._go(f, 7, short=LOW)
        self.rows[0][4] = "running"
        self.assertEqual(self._go(f, 7), 1)     # the section itself came in
        self.assertEqual(f.calls, [])
        self.rows[0][4] = "done"
        self._go(f, 7)
        self.assertEqual(f.kinds(), ["rebuild"])

    def test_nothing_is_pulled_after_noon(self):
        f = self._fake()
        self._go(f, 13, short=LOW)
        self.assertEqual(self.rows, [])


class Plausible(unittest.TestCase):
    def _read(self, tot, last, prior, **kw):
        from automations.org_sales_board import screenshot_email as se
        g = [["Retail NL", "", "Thursday"], ["Totals", "", str(tot)],
             ["Last Week", "", str(last)], ["Prior Week", "", str(prior)]]
        with mock.patch.object(se, "_daily_section_ranges",
                               lambda g: [("s", "A1:C3")]):
            return A.short_sections(g, dt.date(2026, 12, 31),
                                    slow_day=lambda *a: False, **kw)

    def test_new_years_eve(self):
        self.assertEqual(len(self._read(23, 52, 10)), 1)
        self.assertEqual(len(self._read(23, 52, 10, only_plausible=True)), 1)

    def test_what_is_never_waved_through(self):
        for tot, last, prior in ((8, 220, 10),      # a big section
                                 (8, 69, 60),       # low next to both weeks
                                 (0, 52, 10), (23, 52, 0)):
            self.assertEqual(self._read(tot, last, prior,
                                        only_plausible=True), [], tot)


if __name__ == "__main__":
    unittest.main()
