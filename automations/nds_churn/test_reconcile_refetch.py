"""reconcile() re-pulls a cached CHURNRATES view once on mismatch (2026-11-12:
the 06:08 pull caught the view mid-refresh and the per-day cache made every
re-run compare against the same bad snapshot)."""
import datetime as dt
import unittest
from unittest import mock

from automations.nds_churn import run as R

TODAY = dt.date(2026, 11, 12)
SUMMARY = {"base": {"Wireless": 160}, "disc": {"Wireless": 20},
           "base_total": 166, "disc_total": 21}
BAD = {"disc": 8, "base": 85, "reps": 15, "detail": {}}
GOOD = {"disc": 20, "base": 160, "reps": 24, "detail": {}}


class ReconcileRefetch(unittest.TestCase):
    def _run(self, views):
        calls = []

        def fake(today, log=print, fresh=False):
            calls.append(fresh)
            v = views[len(calls) - 1]
            if isinstance(v, Exception):
                raise v
            return v

        with mock.patch.object(R, "view_counts", side_effect=fake), \
             mock.patch.object(R.C, "churn_summary", return_value=SUMMARY), \
             mock.patch.object(R, "_rep_diff", return_value=""):
            ok, _ = R.reconcile([], TODAY, SUMMARY, log=lambda *a: None)
        return ok, calls

    def test_stale_cache_then_fresh_match_passes(self):
        ok, calls = self._run([BAD, GOOD])
        self.assertTrue(ok)
        self.assertEqual(calls, [False, True])

    def test_match_on_cache_does_not_refetch(self):
        ok, calls = self._run([GOOD])
        self.assertTrue(ok)
        self.assertEqual(calls, [False])

    def test_still_wrong_after_refetch_fails(self):
        ok, _ = self._run([BAD, BAD])
        self.assertIs(ok, False)

    def test_failed_refetch_keeps_the_mismatch(self):
        ok, _ = self._run([BAD, RuntimeError("tableau down")])
        self.assertIs(ok, False)


class TableauADayAhead(unittest.TestCase):
    """2026-12-31, 1pm: the view had dropped 12/1, our window still held it."""
    DAY = dt.date(2026, 12, 31)

    @staticmethod
    def _sum(base, disc):
        return {"base": {"Wireless": base}, "disc": {"Wireless": disc},
                "base_total": base + 1, "disc_total": disc}

    def _run(self, view_disc, view_base, ahead=(432, 17)):
        today, by_day = self._sum(444, 17), {
            self.DAY - dt.timedelta(days=1): self._sum(458, 20),
            self.DAY + dt.timedelta(days=1): self._sum(*ahead)}
        view = {"disc": view_disc, "base": view_base, "reps": 33, "detail": {}}
        with mock.patch.object(R, "view_counts", return_value=view), \
             mock.patch.object(R.C, "churn_summary",
                               side_effect=lambda _l, day: by_day[day]), \
             mock.patch.object(R, "_rep_diff", return_value=""):
            return R.reconcile([], self.DAY, today, log=lambda *a: None)

    def test_the_live_case_passes_and_says_why(self):
        ok, detail = self._run(17, 435)
        self.assertTrue(ok)
        self.assertIn("tomorrow's window", detail)

    def test_a_different_disconnect_count_still_fails(self):
        self.assertIs(self._run(16, 435)[0], False)

    def test_past_the_slack_still_fails(self):
        self.assertIs(self._run(17, 437)[0], False)

    def test_the_extra_line_is_for_tomorrow_only(self):
        self.assertIs(self._run(17, 441)[0], False)   # 3 off today's 444
        self.assertIs(self._run(20, 455)[0], False)   # 3 off yesterday's 458


if __name__ == "__main__":
    unittest.main()
