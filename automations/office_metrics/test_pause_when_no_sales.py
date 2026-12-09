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


class AbpPausedRunsClean(unittest.TestCase):
    """Walk new_internet_abp.main() down the owner-not-in-view path with an
    empty Order Log (Salik 12/9). The first ship crashed right here on a
    shadowed `import os` -- only running the path catches that."""

    def _run(self, pause: str) -> int:
        import os
        from unittest import mock
        from automations.new_internet_abp import run as abp, pull
        empty = {"office_total": {}, "reps": {}}
        with mock.patch.object(pull, "fetch_crosstab", return_value="x.csv"), \
             mock.patch.object(pull, "parse", return_value=empty), \
             mock.patch.object(pull, "owner_in_view", return_value=False), \
             mock.patch.object(pull, "fetch_order_log", return_value="ol.csv"), \
             mock.patch.object(pull, "parse_order_log", return_value=empty), \
             mock.patch.dict(os.environ, {"PAUSE_WHEN_NO_SALES": pause}):
            return abp.main(["--date", "2026-12-09"])

    def test_paused_office_exits_ok(self):
        self.assertEqual(self._run("1"), 0)

    def test_unpaused_office_still_fails(self):
        self.assertEqual(self._run(""), 1)
