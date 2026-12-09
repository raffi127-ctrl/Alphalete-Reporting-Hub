"""Salik sells AT&T only some weeks (Eve 2026-12-09): a week with no sales
pauses ABP + the Tableau Metrics shot instead of raising the drop alarm. Every
other office keeps failing loudly when the owner is missing from the view.

    python -m unittest automations.office_metrics.test_pause_when_no_sales
"""
import unittest

from automations.office_metrics import offices, runner


def _env(o, slug):
    m = next(m for m in runner.metrics_for(o) if m["slug"] == slug)
    return m.get("env") or {}


class PauseWhenNoSales(unittest.TestCase):
    def test_salik_is_paused_on_no_sales(self):
        o = offices.OFFICES["salik"]
        self.assertTrue(o.pause_when_no_sales)
        for slug in ("abp", "tableau_shot"):
            self.assertEqual(_env(o, slug).get("PAUSE_WHEN_NO_SALES"), "1", slug)

    def test_other_offices_still_fail_loudly(self):
        for key in ("rashad", "kash", "cody"):
            o = offices.OFFICES[key]
            self.assertFalse(o.pause_when_no_sales, key)
            for slug in ("abp", "tableau_shot"):
                self.assertNotEqual(
                    _env(o, slug).get("PAUSE_WHEN_NO_SALES"), "1", (key, slug))


if __name__ == "__main__":
    unittest.main()
