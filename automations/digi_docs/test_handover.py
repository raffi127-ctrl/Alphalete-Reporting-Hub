"""The add pass hands over to the send tick, and the tick holds OwnerVille
for a send that is minutes away (2026-11-30, D2D OBCL 11.30: 95 new starts,
the 10:30 add pass still running at 12:19, nobody's bundle sent).

    python -m unittest automations.digi_docs.test_handover
"""
from __future__ import annotations

import datetime as dt
import tempfile
import types
import unittest
from unittest import mock

from automations.digi_docs import roster
from automations.digi_docs import run as R


def _c(name: str, start: str) -> roster.Candidate:
    return roster.Candidate(person=types.SimpleNamespace(name=name, row=3),
                            start_time=start, start_col=3)


class _Ledger(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        self.path = f"{d}/.digi-docs-sent"
        p = mock.patch.object(R, "sent_ledger_path", lambda: self.path)
        p.start()
        self.addCleanup(p.stop)

    def _sent(self, *names):
        with open(self.path, "w") as fh:
            fh.write("\n".join(R._ledger_key(n) for n in names) + "\n")


class EarliestStartIsAddedFirst(unittest.TestCase):
    def test_sorted_by_send_time_blank_last(self):
        people = [_c("C One", "1:30"), _c("A Blank", ""), _c("B Noon", "12:00"),
                  _c("D Half", "12:30")]
        people.sort(key=R._by_send_time)
        self.assertEqual([p.name for p in people],
                         ["B Noon", "D Half", "C One", "A Blank"])

    def test_the_add_list_is_sorted_where_it_is_built(self):
        import inspect
        src = inspect.getsource(R._phases)
        self.assertIn("add_list.sort(key=_by_send_time)", src)


class AddPassHandsOver(_Ledger):
    def _due(self, due):
        return mock.patch.object(R.roster, "due_now",
                                 lambda s, now=None, office_key="": (due, [], []))

    def test_yields_when_a_bundle_is_due_and_unsent(self):
        a, b = _c("Ann Due", "12:00"), _c("Bo Later", "1:30")
        with self._due([a]):
            self.assertEqual(R._add_pass_should_yield([a, b]), [a])

    def test_does_not_yield_for_someone_this_machine_already_sent(self):
        a = _c("Ann Due", "12:00")
        self._sent("Ann Due")
        with self._due([a]):
            self.assertEqual(R._add_pass_should_yield([a]), [])

    def test_nobody_due_keeps_adding(self):
        with self._due([]):
            self.assertEqual(R._add_pass_should_yield([_c("X Y", "1:00")]), [])

    def test_a_handed_over_pass_posts_no_n_of_n_summary(self):
        import inspect
        src = inspect.getsource(R._work)
        i = src.index("if do_add and handed_over:")
        self.assertLess(i, src.index("slack_post.post_add_summary("))
        self.assertIn("handed_over = True", src)

    def test_only_an_add_only_pass_yields(self):
        import inspect
        src = inspect.getsource(R._work)
        i = src.index("_add_pass_should_yield(")
        self.assertIn("if not do_send:", src[max(0, i - 400):i])


class TickHoldsOwnervilleForASendMinutesAway(_Ledger):
    def test_due_within_uses_a_shifted_clock(self):
        seen = {}

        def fake(s, now=None, office_key=""):
            seen["now"] = now
            return (list(s), [], [])

        c = _c("Soon Person", "12:00")
        with mock.patch.object(R.roster, "due_now", fake):
            got = R._due_within([c], 10)
        self.assertEqual(got, [c])
        self.assertGreater(seen["now"], dt.datetime.now()
                           + dt.timedelta(minutes=9))

    def test_due_within_skips_the_already_sent(self):
        c = _c("Done Person", "12:00")
        self._sent("Done Person")
        with mock.patch.object(R.roster, "due_now",
                               lambda s, now=None, office_key="": (list(s), [], [])):
            self.assertEqual(R._due_within([c], 10), [])

    def test_wait_until_due_moves_them_onto_send_in_place(self):
        c = _c("Hold Me", "12:00")
        calls = {"n": 0}

        def fake(s, now=None, office_key=""):
            calls["n"] += 1
            return ((list(s), [], []) if calls["n"] >= 3 else ([], list(s), []))

        send = []
        with mock.patch.object(R.roster, "due_now", fake):
            R._wait_until_due([c], send, _sleep=lambda s: None)
        self.assertEqual(send, [c])
        self.assertEqual(calls["n"], 3)

    def test_wait_until_due_gives_up_after_its_cap(self):
        c = _c("Never Due", "11:00")
        slept = []
        send = []
        with mock.patch.object(R.roster, "due_now",
                               lambda s, now=None, office_key="": ([], list(s), [])):
            R._wait_until_due([c], send, max_wait_s=60, _sleep=slept.append)
        self.assertEqual(send, [])
        self.assertEqual(len(slept), 3)

    def test_the_no_browser_shortcut_is_skipped_while_holding(self):
        import inspect
        src = inspect.getsource(R._phases)
        self.assertIn("and not hold_for:", src)
        self.assertIn("hold_for=hold_for", src)


class SalesRepsSearchWaitsForTheAnswer(unittest.TestCase):
    def test_search_rows_waits_for_the_table_not_a_fixed_pause(self):
        import inspect
        from automations.bg_check_sync import ov_name_sync as ovn
        src = inspect.getsource(ovn._search_rows)
        self.assertIn("wait_table_answer(page, term, before", src)
        self.assertLess(src.index("before = _table_state(page)"),
                        src.index("press_sequentially(term"))


if __name__ == "__main__":
    unittest.main()
