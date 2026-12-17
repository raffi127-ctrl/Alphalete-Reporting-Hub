"""A slow SaraPlus reload is one failed try, not the end of the run (12/17:
the panel failed once, then the reload for try 2 hit Page.goto's 60s timeout
outside the retry, and nds_customer_email exited 1)."""
import unittest

from automations.nds_metrics import customer_email as CE


class FakePage:
    def __init__(self, goto_fails=()):
        self.goto_fails = set(goto_fails)     # which goto calls (1-based) time out
        self.gotos = 0
        self.waits = 0

    def goto(self, url, wait_until=None, timeout=None):
        self.gotos += 1
        if self.gotos in self.goto_fails:
            raise TimeoutError("Page.goto: Timeout 60000ms exceeded.")

    def wait_for_timeout(self, ms):
        self.waits += 1


def panel(fail_times):
    calls = {"n": 0}

    def open_panel(page, log=None):
        calls["n"] += 1
        if calls["n"] <= fail_times:
            raise RuntimeError("SaraError")
    return open_panel, calls


class OpenHubPanel(unittest.TestCase):
    def test_12_17_panel_fails_then_reload_times_out_then_works(self):
        page = FakePage(goto_fails={2})
        open_panel, calls = panel(fail_times=1)
        lines = []
        CE.open_hub_panel(page, "u", open_panel, nav_timeout=60000, log=lines.append)
        self.assertEqual(page.gotos, 3)
        self.assertEqual(calls["n"], 2)          # try 2 never reached the panel
        self.assertEqual(len(lines), 2)

    def test_first_try_works(self):
        page = FakePage()
        open_panel, calls = panel(fail_times=0)
        CE.open_hub_panel(page, "u", open_panel, nav_timeout=1, log=lambda m: None)
        self.assertEqual((page.gotos, calls["n"], page.waits), (1, 1, 0))

    def test_still_failing_after_every_try_raises(self):
        page = FakePage(goto_fails={1, 2, 3})
        open_panel, calls = panel(fail_times=0)
        with self.assertRaises(TimeoutError):
            CE.open_hub_panel(page, "u", open_panel, nav_timeout=1, log=lambda m: None)
        self.assertEqual(page.gotos, CE.HUB_TRIES)


if __name__ == "__main__":
    unittest.main()
