"""Someone who joins a captainship today is IN that day's email (Eve 2026-12-01).

"cuando alguien se suma a una capitania, ese mail se tiene que rearmar con esa
persona, sino no se envia sin ella ese dia". That morning Vincent Dodson's ✅
line went up at 07:42 CT and Rafael's report went out at 08:06 CT without him.

  * ✅ line posted today, unticked          -> the email HOLDS;
  * added today after the draft was built   -> REBUILD, once;
  * added before the build / other days     -> nothing.

Offline: no Sheets, no Slack. 3.9-safe.
Run: python -m automations.captainship_drafts.test_newcomer_hold
"""
from __future__ import annotations

import datetime as dt
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.new_owners import captain_gate as G

DAY = dt.date(2026, 12, 1)


def _e(name, action, date="12/01/2026", scope="Raf", kind="Captainship"):
    return {"row": 1, "date": date, "kind": kind, "name": name,
            "scope": scope, "action": action, "notes": ""}


class JoinsToday(unittest.TestCase):
    def test_pending_today_counts(self):
        j = G.joins_today("rafael", DAY, entries=[
            _e("Vincent Dodson", f"{G.PENDING} (via Captainship Metrics)")])
        self.assertEqual(j["pending"], ["Vincent Dodson"])

    def test_pending_from_another_day_does_not_hold_forever(self):
        j = G.joins_today("rafael", DAY, entries=[
            _e("Old Rep", G.PENDING, date="11/28/2026")])
        self.assertEqual(j["pending"], [])

    def test_added_with_and_without_time(self):
        j = G.joins_today("rafael", DAY, entries=[
            _e("A", f"{G.ADDED} Evelyn 12/01/2026 14:10 UTC"),
            _e("B", f"{G.ADDED} Evelyn 12/01/2026"),
            _e("C", f"{G.ADDED} Evelyn 11/30/2026 14:10 UTC")])
        self.assertEqual([n for n, _ in j["added"]], ["A", "B"])
        self.assertEqual(j["added"][0][1],
                         dt.datetime(2026, 12, 1, 14, 10, tzinfo=dt.timezone.utc))
        self.assertIsNone(j["added"][1][1])

    def test_other_captainship_and_campaign_rows_ignored(self):
        j = G.joins_today("rafael", DAY, entries=[
            _e("X", G.PENDING, scope="Wayne"),
            _e("Y", "added to the daily block", kind="Campaign",
               scope="ATT Fiber Team")])
        self.assertEqual(j, {"pending": [], "added": []})


class NewcomerCheck(unittest.TestCase):
    def setUp(self):
        from automations.captainship_drafts import review_gate as rg
        from automations.captainship_drafts import auto_send as A
        self.rg, self.A = rg, A
        self.tmp = Path(tempfile.mkdtemp())
        self.eml = self.tmp / "rafael.eml"
        self.eml.write_text("x")
        self.built = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.timezone.utc)
        ts = self.built.timestamp()
        os.utime(self.eml, (ts, ts))
        self.entries = []
        self.resolved = []
        log = mock.Mock()
        for target, val in (
                ("automations.new_owners.bank.open_by_key", lambda *_: mock.Mock()),
                ("automations.new_owners.bank.open_log", lambda *_a, **_k: log),
                ("automations.new_owners.bank.log_entries",
                 lambda *_: list(self.entries)),
                ("automations.new_owners.captain_gate.resolve",
                 lambda *_a, **_k: self.resolved.append(1) or {"added": []}),
                ("automations.org_sales_board.run.open_by_key",
                 lambda *_: mock.MagicMock())):
            p = mock.patch(target, val)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(A, "_eml", lambda _d, _k: self.eml)
        p.start()
        self.addCleanup(p.stop)

    def _check(self, state=None, act=True):
        return self.rg.newcomer_check(DAY, ["rafael"], state=state or {},
                                      act=act, verbose=False)

    def test_unticked_line_holds_and_tries_to_apply(self):
        self.entries = [_e("Vincent Dodson", G.PENDING)]
        hold, stale = self._check()
        self.assertIn("rafael", hold)
        self.assertIn("Vincent Dodson", hold["rafael"])
        self.assertEqual(stale, {})
        self.assertEqual(self.resolved, [1])     # ✅ applied if it's there

    def test_no_resolve_without_act(self):
        self.entries = [_e("Vincent Dodson", G.PENDING)]
        self._check(act=False)
        self.assertEqual(self.resolved, [])

    def test_added_after_build_rebuilds(self):
        self.entries = [_e("Vincent Dodson",
                           f"{G.ADDED} Evelyn 12/01/2026 14:10 UTC")]
        hold, stale = self._check()
        self.assertEqual(hold, {})
        self.assertEqual(stale, {"rafael": ["Vincent Dodson"]})

    def test_added_before_build_is_already_in(self):
        self.entries = [_e("Vincent Dodson",
                           f"{G.ADDED} Evelyn 12/01/2026 10:05 UTC")]
        self.assertEqual(self._check(), ({}, {}))

    def test_rebuilt_once_is_not_rebuilt_again(self):
        self.entries = [_e("Vincent Dodson", f"{G.ADDED} Evelyn 12/01/2026")]
        st = {"newcomer_rebuilt": {"rafael": ["Vincent Dodson"]}}
        self.assertEqual(self._check(state=st), ({}, {}))

    def test_fails_open(self):
        with mock.patch("automations.new_owners.bank.log_entries",
                        side_effect=RuntimeError("sheets down")):
            self.assertEqual(self._check(), ({}, {}))


class SendGuard(unittest.TestCase):
    """run.py --send-reviewed refuses the captain — the last lock."""

    def _send(self, entries, built_utc):
        from automations.captainship_drafts import run as R, config
        tmp = Path(tempfile.mkdtemp())
        eml = tmp / "rafael.eml"
        eml.write_text("x")
        ts = built_utc.timestamp()
        os.utime(eml, (ts, ts))
        logs = []
        with mock.patch("automations.new_owners.bank.open_by_key"), \
                mock.patch("automations.new_owners.bank.open_log"), \
                mock.patch("automations.new_owners.bank.log_entries",
                           return_value=entries), \
                mock.patch.object(R, "_preview_eml", lambda _c, _d: eml), \
                mock.patch("automations.captainship_drafts.mailer.Mailer") as M:
            M.return_value.__enter__.return_value = mock.Mock()
            n = R._send_reviewed([config.BY_KEY["rafael"]], DAY,
                                 allow_unreviewed=True, logfn=logs.append)
        return n, logs

    def test_refuses_while_unticked(self):
        n, logs = self._send([_e("Vincent Dodson", G.PENDING)],
                             dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(n, 1)
        self.assertTrue(any("REFUSING TO SEND rafael" in l for l in logs))

    def test_refuses_draft_older_than_the_add(self):
        n, logs = self._send(
            [_e("Vincent Dodson", f"{G.ADDED} Evelyn 12/01/2026 14:10 UTC")],
            dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(n, 1)
        self.assertTrue(any("built before they were added" in l for l in logs))


if __name__ == "__main__":
    unittest.main()
