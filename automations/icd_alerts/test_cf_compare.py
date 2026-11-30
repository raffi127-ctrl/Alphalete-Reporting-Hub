"""Office-computer comparison of Indeed's check (Megan 2026-11-04)."""
import unittest

from automations.icd_alerts import resume_push as RP
from automations.oat_processing import run as OAT


class CfCompare(unittest.TestCase):
    def test_etime(self):
        self.assertEqual(RP._etime_min("05:09"), 5)
        self.assertEqual(RP._etime_min("02:05:09"), 125)
        self.assertEqual(RP._etime_min("1-02:05:09"), 1565)
        self.assertIsNone(RP._etime_min("junk"))

    def test_cf_stats_reset_with_the_session(self):
        OAT.CF_STATS.update({"opens": 3, "first": "auto"})
        OAT.reset_cf_session()
        self.assertEqual(OAT.CF_STATS, {})


class StuckChrome(unittest.TestCase):
    def test_raf_1105_errors_count_as_stuck(self):
        self.assertTrue(RP._is_stuck_chrome(TimeoutError(
            "BrowserType.connect_over_cdp: Timeout 180000ms exceeded.")))
        self.assertTrue(RP._is_stuck_chrome(RuntimeError(
            "Protocol error (Network.setCacheDisabled): Internal server "
            "error, session closed.")))

    def test_other_crashes_do_not_kill_chrome(self):
        self.assertFalse(RP._is_stuck_chrome(ValueError("bad office id")))
        self.assertFalse(RP._is_stuck_chrome(KeyError("start")))


class ChromeAge(unittest.TestCase):
    """Raf 11/5: the age read ~41h after a fresh Chrome took over."""
    PARENT = {500: 400, 400: 1, 777: 1, 501: 400}   # 400 = live Chrome

    def setUp(self):
        from unittest import mock
        self.mock = mock
        self.p = [mock.patch.object(RP, "_ppid", lambda pid: self.PARENT.get(pid, 0)),
                  mock.patch.object(RP, "_port_owner_pid", lambda: 400),
                  mock.patch.object(RP, "_lucy_pids", lambda: [400, 500, 501, 777])]
        for x in self.p:
            x.start()

    def tearDown(self):
        for x in self.p:
            x.stop()

    def test_helpers_belong_to_the_live_chrome(self):
        self.assertTrue(RP._belongs_to(500, 400))
        self.assertTrue(RP._belongs_to(400, 400))
        self.assertFalse(RP._belongs_to(777, 400))

    def test_only_the_leftover_is_quit(self):
        killed = []
        with self.mock.patch.object(RP.os, "kill", lambda pid, sig: killed.append(pid)):
            self.assertEqual(RP._reap_stray_chrome(), 1)
        self.assertEqual(killed, [777])

    def test_nothing_quit_when_the_live_chrome_is_unknown(self):
        with self.mock.patch.object(RP, "_port_owner_pid", lambda: None), \
             self.mock.patch.object(RP.os, "kill") as k:
            self.assertEqual(RP._reap_stray_chrome(), 0)
            k.assert_not_called()


class WalledChromeRestarts(unittest.TestCase):
    """Raf 11/24-25: a week-old Chrome walled every run with no box shown."""
    def test_every_fourth_walled_run_on_a_day_old_chrome(self):
        old = 25 * 60
        self.assertEqual([n for n in range(1, 13) if RP.restart_due(n, old)], [4, 8, 12])
        self.assertFalse(RP.restart_due(0, old))

    def test_a_young_or_unknown_chrome_is_never_restarted(self):
        # 11/25 evening: restarts were throwing away fresh human ticks
        self.assertFalse(RP.restart_due(4, 21))
        self.assertFalse(RP.restart_due(8, 23 * 60))
        self.assertFalse(RP.restart_due(4, None))


class TrimTabs(unittest.TestCase):
    def test_keeps_first_and_newest_indeed_closes_rest(self):
        import json as _j
        from unittest import mock
        pages = [{"id": "a", "type": "page", "url": "https://applicantstream.com/x"},
                 {"id": "b", "type": "page", "url": "https://employers.indeed.com/1"},
                 {"id": "c", "type": "page", "url": "https://employers.indeed.com/2"},
                 {"id": "d", "type": "page", "url": "about:blank"},
                 {"id": "e", "type": "page", "url": "chrome-extension://x"},
                 {"id": "f", "type": "service_worker", "url": "x"}]
        closed = []

        class R:
            def __init__(self, body=b""): self.body = body
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return self.body

        def fake(url, timeout=5):
            if url.endswith("/json/list"):
                return R(_j.dumps(pages).encode())
            closed.append(url.rsplit("/", 1)[-1]); return R()
        with mock.patch.object(RP.urllib.request, "urlopen", fake):
            self.assertEqual(RP._trim_tabs(keep=4), 3)
        self.assertEqual(sorted(closed), ["c", "d", "e"])


class HangSnapshot(unittest.TestCase):
    def test_never_raises_with_nothing_running(self):
        from unittest import mock
        with mock.patch.object(RP, "_lucy_pids", lambda: []), \
             mock.patch.object(RP, "_port_owner_pid", lambda: None):
            s = RP._hang_snapshot()
        self.assertIn("tabs=", s)


if __name__ == "__main__":
    unittest.main()
