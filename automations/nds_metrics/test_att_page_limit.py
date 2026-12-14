"""One page that stops answering must not eat the whole run.

Run: python -m unittest automations.nds_metrics.test_att_page_limit
"""
import time
import unittest

from automations.nds_metrics import att_order_status as A

QUIET = lambda *_a: None  # noqa: E731

PS = """\
  100     1 /usr/bin/python3 -m automations.nds_metrics.att_order_status
  101   100 /repo/driver/node cli.js run-driver
  102   101 /Apps/Google Chrome --user-data-dir=/repo/.att_profile --headless
  103   102 /Apps/Google Chrome Helper --type=renderer
  200     1 /Apps/Google Chrome --user-data-dir=/tmp/rp_cdp_11580
  201   200 /Apps/Google Chrome Helper --type=renderer
  300     1 /Apps/Google Chrome
"""


class PageLimit(unittest.TestCase):
    def test_only_this_runs_browsers(self):
        self.assertEqual(sorted(A.own_browser_pids(PS, 100)), [102, 103])

    def test_quick_step_is_untouched(self):
        closed = []
        with A.page_limit(5, "x", QUIET, close=lambda: closed.append(1) or 1):
            pass
        time.sleep(0.05)
        self.assertEqual(closed, [])

    def test_own_error_passes_through(self):
        with self.assertRaises(ValueError):
            with A.page_limit(5, "x", QUIET, close=lambda: 1):
                raise ValueError("not a hang")

    def _hang(self, swallow):
        closed = []
        with self.assertRaises(A.StuckPage):
            with A.page_limit(0.05, "x", QUIET, close=lambda: closed.append(1) or 1):
                while not closed:
                    time.sleep(0.01)
                if not swallow:
                    raise RuntimeError("target closed")
        self.assertEqual(closed, [1])

    def test_hang_that_raises(self):
        self._hang(swallow=False)

    def test_hang_the_step_swallowed(self):
        self._hang(swallow=True)


if __name__ == "__main__":
    unittest.main()
