"""The Sterling reader reads each message ONCE, then answers from disk.

2026-11-30: every pass downloaded the whole 30-day window one message at a
time — 945 emails in raffi127. BG Check Sync took 2h15m and Lucy 1's hourly
onboarding pass was killed at its 60-minute cap all day. These pin the fix:
only new UIDs are fetched, in batches, and the events are the same either way.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.bg_check_sync import email_source as ES


def _raw(uid: int) -> bytes:
    date = email.utils.format_datetime(
        dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1))
    return (
        "From: NoReply@us.fadv.co\r\n"
        "Subject: Background check for Person%d Tester is Complete\r\n"
        "Date: %s\r\n"
        "X-Forwarded-For: office%d@gmail.com lucysterlingreports@gmail.com\r\n"
        "Content-Type: text/plain\r\n\r\nbody %d\r\n" % (uid, date, uid, uid)
    ).encode()


class FakeIMAP:
    def __init__(self, uids, validity=b"7"):
        self.uids = list(uids)
        self.validity = validity
        self.fetched = []      # one entry per FETCH round trip

    def response(self, code):
        return code, [self.validity]

    def uid(self, cmd, *args):
        if cmd == "SEARCH":
            return "OK", [b" ".join(str(u).encode() for u in self.uids)]
        if cmd == "FETCH":
            ids = [int(x) for x in args[0].split(b",")]
            self.fetched.append(ids)
            data = []
            for i in ids:
                data.append((b"%d (UID %d BODY[] {99}" % (i, i), _raw(i)))
                data.append(b")")
            return "OK", data
        raise AssertionError(cmd)

    def logout(self):
        pass


def _classify(sender, subject, body, date="", source_id=""):
    return mock.Mock(subject=subject, source_id=source_id, forwarded_to="")


class ReadsEachMessageOnce(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(ES, "CACHE_DIR", Path(self.tmp.name))
        p.start()
        self.addCleanup(p.stop)
        c = mock.patch.object(ES.parse, "classify", side_effect=_classify)
        c.start()
        self.addCleanup(c.stop)

    def _run(self, imap):
        with mock.patch.object(ES, "_connect", return_value=imap):
            return ES.fetch_events(since_days=30, verbose=False)

    def test_first_pass_fetches_in_batches_not_one_by_one(self):
        imap = FakeIMAP(range(1, 121))
        evs = self._run(imap)
        self.assertEqual(len(evs), 120)
        self.assertEqual([len(b) for b in imap.fetched], [50, 50, 20])

    def test_second_pass_fetches_only_the_new_mail(self):
        self._run(FakeIMAP(range(1, 101)))
        imap = FakeIMAP(range(1, 104))
        evs = self._run(imap)
        self.assertEqual(imap.fetched, [[101, 102, 103]])
        self.assertEqual(len(evs), 103)

    def test_same_events_from_cache_as_from_the_wire(self):
        a = [(e.subject, e.forwarded_to) for e in self._run(FakeIMAP(range(1, 6)))]
        b = [(e.subject, e.forwarded_to) for e in self._run(FakeIMAP(range(1, 6)))]
        self.assertEqual(a, b)
        self.assertEqual(a[0][1], "office1@gmail.com")

    def test_a_rebuilt_folder_throws_the_cache_away(self):
        self._run(FakeIMAP(range(1, 6), validity=b"7"))
        imap = FakeIMAP(range(1, 6), validity=b"8")
        self._run(imap)
        self.assertEqual(imap.fetched, [[1, 2, 3, 4, 5]])

    def test_events_stay_in_arrival_order(self):
        evs = self._run(FakeIMAP([10, 2, 33]))
        self.assertEqual([e.source_id for e in evs], ["2", "10", "33"])


if __name__ == "__main__":
    unittest.main()
