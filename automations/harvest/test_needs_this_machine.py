"""The 4am prime pulls only for reports on ITS OWN box (lucy-cleanup 3.1).

The harvest cache is a folder on the machine that pulled it, so a need whose
report runs on another Lucy is a Tableau pull nobody can read. Until 2026-12-01
the prime unioned every machine and Lucy 1 downloaded Rashad's and Aya's churn
views each morning for two reports that run on Lucy 4.

Run:  python -m automations.harvest.test_needs_this_machine   (or via pytest)

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.harvest import needs as N

DAY = dt.date(2026, 12, 2)          # a Wednesday; every one of these is daily


def _views(needs):
    return {n.view_url.split("/")[-1].split("?")[0] for n in needs}


class TestNeedsFollowTheBox(unittest.TestCase):
    def test_default_is_this_machine(self):
        from automations.day_orchestrator import registry
        with mock.patch.object(registry, "this_machine", return_value="Lucy 1"):
            here = N.scheduled_data_needs(DAY)
        self.assertEqual(_views(here),
                         _views(N.scheduled_data_needs(DAY, machine="Lucy 1")))

    def test_lucy1_prime_skips_lucy4_reports_views(self):
        lucy1 = _views(N.scheduled_data_needs(DAY, machine="Lucy 1"))
        for v in ("INTRashad", "WirelessRashad", "INTAYA", "WirelessAYA"):
            self.assertNotIn(v, lucy1)

    def test_lucy1_keeps_its_own_readers(self):
        # daily_metrics + captainship_churn + owners_metrics_churn run on Lucy 1.
        lucy1 = N.scheduled_data_needs(DAY, machine="Lucy 1")
        mine = {N.cache_key(n) for rid in ("daily_metrics", "captainship_churn",
                                           "owners_metrics_churn")
                for n in N.needs_for_report(rid)}
        self.assertTrue(mine)
        self.assertTrue(mine <= {N.cache_key(n) for n in lucy1})

    def test_none_still_means_every_machine(self):
        self.assertGreater(len(N.scheduled_data_needs(DAY, machine=None)),
                           len(N.scheduled_data_needs(DAY, machine="Lucy 1")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
