"""People never looked at are read before the ones already tried.

THE CASE THIS PINS (Atef's 23467, 2026-12-29): the weekly re-read of ~31
no-number applicants came due, each pass spent its time on 10 of them, and the
four who applied that day were never opened.

No browser, no Sheet, no sends: everything lives in a temp folder.
Run:  python -m unittest automations.oat_processing.test_new_first
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.oat_processing import config, run
from automations.oat_processing.classify import Action, Applicant, Decision
from automations.oat_processing.test_walk_reopen import FakePage, FakeQueue


class Queue(FakeQueue):
    def __init__(self, people, keep, budget=999, **k):
        super().__init__(people, keep, **k)
        self.budget, self.order = budget, []

    def handle(self, a):
        self.order.append(a.first_name)
        self.budget -= 1
        out = super().handle(a)
        if out == "flag_no_phone":
            run._why_left("indeed")
        return out


def walk(fq, tried, live=True, found=(), blocked=None, checked=()):
    tmp = Path(tempfile.mkdtemp())
    today = dt.date.today()
    old = (today - dt.timedelta(days=7)).isoformat()

    def f(kind, day):
        return tmp / ("oat-nophone-%s-%s-t.json" % (kind, day))
    f("checked", old).write_text(json.dumps(["%s test" % n for n in tried]))
    f("blocked", today.isoformat()).write_text(json.dumps(blocked or {}))
    f("checked", today.isoformat()).write_text(json.dumps(list(checked)))
    disp = {act: (lambda page, a, live: fq.handle(a)) for act in Action}
    snap = {}

    def keep_snap(flagged, end, day, **k):
        snap.update(flagged=flagged, **k)
    P = mock.patch.object
    patches = [
        P(run, "open_oat", lambda page: True),
        P(run, "_select_indeed_job_board", lambda page: None),
        P(run, "assert_on_expected_office", lambda page, tries=3: True),
        P(run, "read_current_applicant", fq.read),
        P(run, "advance_to_next", fq.next),
        P(run, "_open_oat_ready", fq.reopen),
        P(run, "classify", lambda a, today, *x, **k: Decision(Action.FLAG_NO_PHONE, "t", a)),
        P(run, "_DISPATCH", disp), P(run, "_log", lambda *x, **k: None),
        P(run, "_write_walk_diag", lambda *x, **k: None),
        P(run, "_flush_queues", lambda: None),
        P(run, "_write_flagged_snapshot", keep_snap),
        P(run, "_skip_unsent", lambda a: ""),
        P(run, "_looked_up_number", lambda a: {"phone": "1"} if a.first_name in found else None),
        P(run, "_time_for_a_resume_read", lambda: fq.budget > 0),
        P(run, "_nophone_checked_path", lambda: f("checked", today.isoformat())),
        P(run, "_nophone_blocked_path", lambda: f("blocked", today.isoformat())),
        P(run, "_nophone_settled_path", lambda: tmp / "settled.json"),
        P(run, "_NOPHONE_CHECKED", None), P(run, "_NOPHONE_BLOCKED", None),
        P(run, "_ACTIVITY_ROWS", []), P(run, "LAST_WALK", {}),
        P(config, "MAX_WALK_SECONDS", 0, create=True),
        P(config, "WALK_DEADLINE_EPOCH", 0, create=True),
        P(config, "AUTOMATE_PHONE_LOOKUP", True, create=True),
        P(config, "PREFILL_ONLY", False, create=True)]
    with contextlib.ExitStack() as st:
        for x in patches:
            st.enter_context(x)
        rc = run.run_walk(FakePage(), live=live, limit=100)
        return rc, snap, dict(run.LAST_WALK)


OLD = ["old%02d" % i for i in range(31)]
NEW = ["new%d" % i for i in range(4)]


class NewFirst(unittest.TestCase):
    def test_atefs_morning_new_ones_go_out_in_the_first_pass(self):
        fq = Queue(OLD + NEW, OLD, budget=10)
        rc, snap, last = walk(fq, OLD)
        self.assertEqual(rc, 0)
        self.assertEqual(fq.order[:4], NEW)
        self.assertEqual(fq.q, OLD)                    # nobody else left it
        self.assertEqual(len(fq.order), 10)            # time still used on the old
        self.assertEqual(last["processed"], 35)
        self.assertEqual(last["why_left"], {"indeed": 6, "time": 25})
        names = [e["name"] for e in snap["flagged"]["nophone"]]
        self.assertEqual(sorted(names), ["%s Test" % n for n in OLD])
        self.assertTrue(snap["complete"])

    def test_mixed_order_everyone_handled_once(self):
        people = [x for p in zip(OLD[:8], ["n%d" % i for i in range(8)]) for x in p]
        fq = Queue(people, OLD[:8] + ["n3"])
        walk(fq, OLD)
        self.assertEqual(sorted(fq.order), sorted(people))
        self.assertTrue(all(n.startswith("n") for n in fq.order[:8]))

    def test_old_ones_far_apart_are_still_found_in_the_second_round(self):
        people = ["old00"] + ["k%02d" % i for i in range(20)] + ["old01"]
        fq = Queue(people, people)
        walk(fq, OLD)
        self.assertEqual(fq.order[-2:], ["old00", "old01"])
        self.assertEqual(len(fq.order), 22)

    def test_a_number_a_person_found_does_not_wait(self):
        fq = Queue(["old00", "new0"], [])
        walk(fq, OLD, found=("old00",))
        self.assertEqual(fq.order, ["old00", "new0"])

    def test_already_settled_today_is_left_as_it_was(self):
        fq = Queue(["old00", "new0"], ["old00"])
        walk(fq, OLD, checked=["old00 test"])
        self.assertEqual(fq.order, ["old00", "new0"])
        self.assertEqual(fq.reopened, 0)

    def test_blocked_earlier_today_and_due_again_waits_too(self):
        ago = (dt.datetime.now() - dt.timedelta(minutes=60)).isoformat()
        fq = Queue(["b", "new0"], ["b"])
        walk(fq, [], blocked={"b test": {"n": 1, "last": ago}})
        self.assertEqual(fq.order, ["new0", "b"])

    def test_nobody_tried_before_changes_nothing(self):
        fq = Queue(NEW, NEW[:1])
        walk(fq, [])
        self.assertEqual((fq.order, fq.reopened), (NEW, 0))

    def test_test_run_keeps_queue_order(self):
        fq = Queue(OLD[:3] + NEW, OLD[:3] + NEW)
        walk(fq, OLD, live=False)
        self.assertEqual(fq.order, OLD[:3] + NEW)

    def test_blank_page_still_recovers(self):
        fq = Queue(OLD[:10] + ["m%02d" % i for i in range(20)], OLD[:10], blank_after=6)
        walk(fq, OLD)
        self.assertEqual(fq.q, OLD[:10])
        self.assertEqual(len(fq.order), 30)


if __name__ == "__main__":
    unittest.main()
