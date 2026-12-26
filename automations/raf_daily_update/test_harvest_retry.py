"""One retry for a slow AppStream page or a login that didn't go through."""
import datetime as dt
import unittest
from unittest import mock

from automations.raf_daily_update import run as R

DAY = dt.date(2026, 12, 25)
LOGIN = RuntimeError("AppStream console never rendered #searchMC after login — "
                     "the login didn't complete")


class Retry(unittest.TestCase):
    def go(self, *results):
        with mock.patch.object(R, "harvest", side_effect=list(results)) as h, \
                mock.patch("time.sleep"):
            try:
                return R._harvest_with_retry(DAY, "24332"), h.call_count
            except Exception as e:  # noqa: BLE001
                return e, h.call_count

    def test_failed_login_is_tried_again(self):
        self.assertEqual(self.go(LOGIN, ["row"]), (["row"], 2))

    def test_only_once(self):
        got, n = self.go(LOGIN, LOGIN, ["row"])
        self.assertIsInstance(got, RuntimeError)
        self.assertEqual(n, 2)

    def test_slow_page_still_is(self):
        self.assertEqual(self.go(TimeoutError("x"), []), ([], 2))

    def test_anything_else_is_not(self):
        got, n = self.go(RuntimeError("Retention Details would not open"), [])
        self.assertIsInstance(got, RuntimeError)
        self.assertEqual(n, 1)


if __name__ == "__main__":
    unittest.main()
