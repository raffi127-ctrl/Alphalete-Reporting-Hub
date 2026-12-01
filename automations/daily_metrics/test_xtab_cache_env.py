"""Every daily_metrics step gets the same-day crosstab cache (lucy-cleanup 3.3).

Before 2026-12-01 only the office_metrics runner set METRICS_XTAB_CACHE, so on
Lucy 1 Canceled Orders and Disconnects each downloaded the same 60-day Order
Log, and churn logged in to Tableau for views it already had.

  python -m automations.daily_metrics.test_xtab_cache_env

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import sys
import unittest
from unittest import mock

from automations.daily_metrics import run as DM


class XtabCacheEnv(unittest.TestCase):
    def _envs(self, only):
        seen = {}

        def fake_run_one(label, module, base_args, env=None):
            seen[module] = env
            return True, "0s"

        with mock.patch.object(DM, "_run_one", fake_run_one), \
             mock.patch.object(DM, "_mark_done", lambda *a, **k: None), \
             mock.patch.object(DM, "_record_outcome", lambda *a, **k: None), \
             mock.patch.object(sys, "stdout", new=mock.MagicMock()):
            try:
                DM.main(["--only", only, "--no-header"])
            except SystemExit:
                pass
        return seen

    def test_every_metric_reads_the_cache(self):
        seen = self._envs("cancels,disconnects,churn")
        self.assertEqual(len(seen), 3)
        for module, env in seen.items():
            self.assertIsNotNone(env, module)
            self.assertTrue(env.get("METRICS_XTAB_CACHE", "").endswith(
                "metrics_xtab_cache"), module)

    def test_only_churn_reads_the_harvest(self):
        seen = self._envs("cancels,churn")
        self.assertEqual(seen["automations.churn.run"].get("HARVEST_MODE"), "on")
        self.assertNotEqual(
            seen["automations.canceled_orders.run"].get("HARVEST_MODE"), "on")


if __name__ == "__main__":
    unittest.main(verbosity=2)
