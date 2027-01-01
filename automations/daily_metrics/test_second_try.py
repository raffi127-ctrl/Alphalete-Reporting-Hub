"""A metric that failed before sending anything gets one more try, at the end.

    python -m unittest automations.daily_metrics.test_second_try
"""
import contextlib
import datetime as dt
import io
import unittest
from unittest import mock

from automations.daily_metrics import run as DM
from automations.shared import delivery_ledger as DL

SIX = "automations.scheduled_6_days_out.run"


class SecondTry(unittest.TestCase):
    def _go(self, results, *, sent=False, argv=(), clock=None):
        """Run main() with _run_one faked. `results` = {module: [(ok, note)..]}"""
        calls, outcome, done = [], {}, []

        def fake(label, module, base, env=None, max_s=None):
            calls.append((module, max_s))
            left = results.get(module)
            return left.pop(0) if left else (True, "1s")

        patches = [
            mock.patch.object(DM, "_run_one", fake),
            mock.patch.object(DM, "_sent_anything", lambda *a: sent),
            mock.patch.object(DM, "_mark_done", done.append),
            mock.patch.object(DM, "_read_progress", set),
            mock.patch.object(DM, "_record_outcome",
                              lambda sel, failed, **k: outcome.update(f=failed)),
        ]
        if clock:
            patches.append(mock.patch.object(DM.time, "monotonic", clock))
        for p in patches:
            p.start()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                DM.main(["--no-header", *argv])
        finally:
            for p in patches:
                p.stop()
        return calls, outcome["f"], done

    def test_fails_then_works_is_not_a_miss(self):
        calls, failed, done = self._go({SIX: [(False, "exit 1 after 362s"),
                                              (True, "90s")]})
        self.assertEqual(failed, [])
        self.assertIn("sales_6plus", done)
        self.assertEqual(calls[-1][0], SIX)       # after everything else
        self.assertEqual(len(calls), len(DM.METRICS) + 1)

    def test_fails_twice_still_alerts(self):
        calls, failed, _ = self._go({SIX: [(False, "exit 1 after 1s")] * 2})
        self.assertEqual(len(failed), 1)
        self.assertEqual(len(calls), len(DM.METRICS) + 1)

    def test_never_repeats_something_that_sent(self):
        calls, failed, _ = self._go({SIX: [(False, "exit 1 after 1s")]},
                                    sent=True)
        self.assertEqual((len(calls), len(failed)), (len(DM.METRICS), 1))

    def test_never_repeats_a_timeout(self):
        calls, failed, _ = self._go({SIX: [(False, "TIMED OUT after 20m")]})
        self.assertEqual((len(calls), len(failed)), (len(DM.METRICS), 1))

    def test_a_hand_repair_runs_once(self):
        calls, failed, _ = self._go({SIX: [(False, "exit 1 after 1s")]},
                                    argv=["--only", "sales_6plus"])
        self.assertEqual((len(calls), len(failed)), (1, 1))

    def test_no_second_try_without_time_for_it(self):
        ticks = iter([0.0] + [DM.RUN_BUDGET_S - 60.0] * 9)
        calls, failed, _ = self._go({SIX: [(False, "exit 1 after 1s")]},
                                    clock=lambda: next(ticks))
        self.assertEqual((len(calls), len(failed)), (len(DM.METRICS), 1))


class SentAnything(unittest.TestCase):
    T = dt.datetime.now().replace(microsecond=0)

    def _ask(self, rows):
        with mock.patch.object(DL, "deliveries", lambda ids, day: rows):
            return DM._sent_anything(SIX, self.T)

    def test_an_earlier_metric_only(self):
        old = self.T.replace(hour=0, minute=0, second=0)
        if old == self.T:
            self.skipTest("midnight")
        self.assertFalse(self._ask([{"at": old.isoformat()}]))

    def test_something_went_out(self):
        self.assertTrue(self._ask([{"at": self.T.isoformat()}]))

    def test_an_empty_or_broken_ledger_means_unknown(self):
        self.assertTrue(self._ask([]))
        self.assertTrue(self._ask([{"nope": 1}]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
