"""A blank page mid-walk reopens the queue instead of ending the walk.

THE BUG THIS PINS (Carlos 2026-12-13, 18:44 pass): 49 in the queue, 28 read,
then the panel stopped rendering ("extract failed ... null"). Three blank reads
ended the walk with 21 people never looked at.

Run:  PYTHONPATH=. python -m unittest automations.oat_processing.test_walk_reopen
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.oat_processing import config, run
from automations.oat_processing.classify import Action, Applicant, Decision


class FakeQueue:
    """A queue of people; `blank_after` reads come back blank (panel gone)
    once the walk has read that many, until the page is reopened."""

    def __init__(self, people, keep, blank_after=None):
        self.q = list(people)          # still in the queue, in order
        self.keep = set(keep)          # these stay (flagged); the rest are sent
        self.pos = 0
        self.reads = 0
        self.blank_after = blank_after
        self.broken = False
        self.reopened = 0
        self.total0 = len(people)

    def read(self, page, today=None):
        if self.broken or self.pos >= len(self.q):
            a = Applicant()
            a._total = None
            return a
        name = self.q[self.pos]
        a = Applicant(first_name=name, last_name="Test", email=name + "@x.test")
        a._total = len(self.q)
        return a

    def handle(self, a):
        self.reads += 1
        name = a.first_name
        if name in self.keep:
            out = "flag_no_phone"
        else:
            self.q.remove(name)        # sent: leaves its slot, next one shows
            out = "sent"
        if self.blank_after is not None and self.reads == self.blank_after:
            self.broken = True
        return out

    def next(self, page):
        if self.broken:
            return True               # the pager is still there; panel is not
        if self.pos + 1 >= len(self.q):
            return False
        self.pos += 1
        return True

    def reopen(self, page, tries=3):
        self.broken = False
        self.pos = 0
        self.reopened += 1
        return True


class FakePage:
    url = "https://applicantstream.com/index.cfm?p=604"

    def wait_for_timeout(self, ms):
        pass

    def __getattr__(self, name):          # anything else the walk touches
        return lambda *a, **k: None


def walk(fq, live=False):
    d = tempfile.mkdtemp()
    disp = {act: (lambda page, a, live, _fq=fq: _fq.handle(a)) for act in Action}
    with mock.patch.object(run, "open_oat", lambda page: True), \
         mock.patch.object(run, "_select_indeed_job_board", lambda page: None), \
         mock.patch.object(run, "assert_on_expected_office", lambda page, tries=3: True), \
         mock.patch.object(run, "read_current_applicant", fq.read), \
         mock.patch.object(run, "advance_to_next", fq.next), \
         mock.patch.object(run, "_open_oat_ready", fq.reopen), \
         mock.patch.object(run, "classify",
                           lambda a, today, *x, **k: Decision(Action.FLAG_NO_PHONE, "t", a)), \
         mock.patch.object(run, "_DISPATCH", disp), \
         mock.patch.object(run, "_log", lambda *x, **k: None), \
         mock.patch.object(run, "_write_walk_diag", lambda *x, **k: None), \
         mock.patch.object(config, "OUTPUT_DIR", Path(d), create=True), \
         mock.patch.object(config, "MAX_WALK_SECONDS", 0, create=True), \
         mock.patch.object(config, "WALK_DEADLINE_EPOCH", 0, create=True), \
         mock.patch.object(config, "PREFILL_ONLY", False, create=True):
        try:
            run.run_walk(FakePage(), live=live, limit=100)
        except Exception:  # noqa: BLE001 -- post-walk filing is not under test
            pass
    return fq


class Reopen(unittest.TestCase):
    def test_blank_page_mid_walk_reopens_and_finishes(self):
        people = ["p%02d" % i for i in range(49)]
        keep = people[::7]             # 7 stay, 42 are sent
        fq = walk(FakeQueue(people, keep, blank_after=28))
        self.assertEqual(fq.reopened, 1)
        self.assertEqual(sorted(fq.q), sorted(keep))   # everyone sendable went

    def test_real_end_does_not_reopen(self):
        people = ["p%02d" % i for i in range(10)]
        fq = walk(FakeQueue(people, people[:3]))
        self.assertEqual(fq.reopened, 0)
        self.assertEqual(sorted(fq.q), people[:3])

    def test_reopens_at_most_twice(self):
        class Stuck(FakeQueue):
            def reopen(self, page, tries=3):
                self.reopened += 1
                return True            # page comes back, panel stays blank
        people = ["p%02d" % i for i in range(20)]
        fq = walk(Stuck(people, [], blank_after=5))
        self.assertEqual(fq.reopened, 2)


if __name__ == "__main__":
    unittest.main()
