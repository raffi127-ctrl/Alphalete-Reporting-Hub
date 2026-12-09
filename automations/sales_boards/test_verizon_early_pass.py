"""The passes before 6:10 leave quietly when Verizon is the only board left.

2026-12-09: they used to hold Verizon on purpose, close the Hub card as
"partial", and open a "ran partial on Lucy 2" ticket every morning."""
import datetime as dt
import unittest
from unittest import mock

from automations.sales_boards import run as S


class _Clock(dt.datetime):
    at = dt.time(5, 10)

    @classmethod
    def now(cls, tz=None):
        return dt.datetime.combine(dt.date(2026, 12, 9), cls.at)


class EarlyPass(unittest.TestCase):
    def _main(self, at, argv):
        _Clock.at = at
        with mock.patch.object(S.dt, "datetime", _Clock), \
             mock.patch.object(S, "PROGRAMS", ["BOX", "Verizon"]), \
             mock.patch.object(S, "board_on", lambda p: p != "BOX"), \
             mock.patch.object(S, "open_by_key",
                               side_effect=RuntimeError("got past the gate")) as ob, \
             mock.patch.object(S, "_publish_hub") as hub:
            try:
                rc = S.main(argv)
            except RuntimeError:
                rc = "ran"
        return rc, ob.called, hub.called

    def test_before_610_leaves_without_touching_the_hub(self):
        rc, opened, hub = self._main(dt.time(5, 10), ["--post"])
        self.assertEqual(rc, 0)
        self.assertFalse(opened)
        self.assertFalse(hub)

    def test_after_610_runs(self):
        rc, opened, _ = self._main(dt.time(6, 25), ["--post"])
        self.assertEqual(rc, "ran")
        self.assertTrue(opened)

    def test_dry_run_and_dm_test_still_run_early(self):
        self.assertEqual(self._main(dt.time(5, 10), [])[0], "ran")
        self.assertEqual(self._main(dt.time(5, 10),
                                    ["--post", "--dm", "U088E2KJEV8"])[0], "ran")


if __name__ == "__main__":
    unittest.main()
