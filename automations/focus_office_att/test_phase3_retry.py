"""One bad Tableau load gets a second try; a stopped or timed-out step doesn't.

    python -m unittest automations.focus_office_att.test_phase3_retry
"""
import unittest
from unittest import mock

from automations.focus_office_att import daily as D


class Phase3Retry(unittest.TestCase):
    def go(self, codes, took=60):
        calls, clock = [], [0.0]

        def phase(_module, _args, _log, timeout_s=None):
            calls.append(timeout_s)
            clock[0] += took
            return codes[len(calls) - 1]

        with mock.patch.object(D, "_run_phase", phase), \
             mock.patch.object(D.time, "monotonic", lambda: clock[0]), \
             mock.patch.object(D.time, "sleep", lambda s: None):
            return D._run_phase3([], None, lambda s: None), calls

    def test_second_try_saves_it_inside_the_same_limit(self):
        rc, calls = self.go([1, 0])
        self.assertEqual((rc, len(calls)), (0, 2))
        self.assertEqual(calls[1], D.PHASE3_TIMEOUT_S - 60 - D.PHASE3_RETRY_PAUSE_S)

    def test_two_misses_still_fail(self):
        self.assertEqual(self.go([1, 1])[0], 1)

    def test_not_retried(self):
        for rc in (0, -15, D.PHASE_TIMEOUT_EXIT):
            self.assertEqual(self.go([rc]), (rc, [D.PHASE3_TIMEOUT_S]))
        self.assertEqual(len(self.go([1], took=30 * 60)[1]), 1)


if __name__ == "__main__":
    unittest.main()
