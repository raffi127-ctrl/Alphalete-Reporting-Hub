"""A sweep that stops gets restarted without anybody visiting the machine.

Megan, 2026-12-21: "we need to be able to fix it from here. nothing has
changed." Raf's MacBook went quiet at 10:59, powered on and logged in. The
relay is pull-only, so with nothing on the box polling there was no route
to it from anywhere.

The failure is written down in our own code: sweep_cadence._ensure_mac
explains that `launchctl unload` kills the process doing the unloading, so
the reload never runs and the agent is left unloaded with no error -- "a
desktop that simply stopped".

Pinned here:
  * a sweep agent that is not loaded gets loaded back;
  * one that is loaded but has not fired in STALE_MINUTES gets kicked;
  * a box with NO tick stamp yet is left alone, so the helper never causes
    the outage it exists to prevent;
  * the keepalive is its own LaunchAgent, not part of the sweep, because a
    guard inside the job cannot see the job not running;
  * nothing here touches the network, Sheets or a browser.
"""
from __future__ import annotations

import datetime as dt
import inspect
import os
import unittest
from unittest import mock

from automations.icd_alerts import keepalive as K

NOW = dt.datetime(2026, 12, 21, 13, 30)


class WhatItHeals(unittest.TestCase):

    def test_an_agent_that_is_not_loaded_is_loaded_back(self):
        said = []
        with mock.patch.object(K.platform, "system", return_value="Darwin"), \
             mock.patch.object(K, "agent_is_loaded", return_value=False), \
             mock.patch.object(K, "_load", side_effect=lambda log: True) as ld:
            got = K.check(log=said.append, now=NOW)
        self.assertTrue(ld.called)
        self.assertEqual(got["did"], "loaded")

    def test_a_loaded_agent_that_stopped_firing_is_kicked(self):
        with mock.patch.object(K.platform, "system", return_value="Darwin"), \
             mock.patch.object(K, "agent_is_loaded", return_value=True), \
             mock.patch.object(K, "_age_minutes", return_value=40.0), \
             mock.patch.object(K, "_kick", return_value=True) as kick:
            got = K.check(log=lambda *_a: None, now=NOW)
        self.assertTrue(kick.called)
        self.assertEqual(got["did"], "kicked")

    def test_a_sweep_that_ran_a_moment_ago_is_left_alone(self):
        with mock.patch.object(K.platform, "system", return_value="Darwin"), \
             mock.patch.object(K, "agent_is_loaded", return_value=True), \
             mock.patch.object(K, "_age_minutes", return_value=2.0), \
             mock.patch.object(K, "_kick") as kick:
            got = K.check(log=lambda *_a: None, now=NOW)
        self.assertFalse(kick.called)
        self.assertEqual(got["did"], "nothing")

    def test_a_box_with_no_stamp_yet_is_never_kicked(self):
        """An install that predates the stamp is healthy, not stuck."""
        with mock.patch.object(K.platform, "system", return_value="Darwin"), \
             mock.patch.object(K, "agent_is_loaded", return_value=True), \
             mock.patch.object(K, "_age_minutes", return_value=None), \
             mock.patch.object(K, "_kick") as kick:
            got = K.check(log=lambda *_a: None, now=NOW)
        self.assertFalse(kick.called)
        self.assertEqual(got["did"], "nothing")

    def test_windows_does_nothing_rather_than_raising(self):
        with mock.patch.object(K.platform, "system", return_value="Windows"):
            got = K.check(log=lambda *_a: None, now=NOW)
        self.assertEqual(got["did"], "nothing")
        self.assertIsNone(got["loaded"])
        self.assertFalse(K.ensure(log=lambda *_a: None))


class HowItIsWired(unittest.TestCase):

    def test_it_is_its_own_launch_agent_on_its_own_interval(self):
        text = K._plist_text("/usr/bin/python3")
        self.assertIn(K.LABEL, text)
        self.assertNotIn("<key>Label</key><string>%s</string>" % K.SWEEP_LABEL,
                         text)
        self.assertIn("<integer>%d</integer>" % K.EVERY_SECONDS, text)
        self.assertIn("<key>RunAtLoad</key><true/>", text)
        self.assertIn("automations.icd_alerts.keepalive", text)

    def test_its_own_install_never_unloads_the_sweep_it_runs_inside(self):
        """sweep_cadence paid for this: the reload is detached and delayed."""
        body = inspect.getsource(K.ensure)
        self.assertIn("start_new_session", body)
        self.assertIn("sleep 20", body)

    def test_the_sweep_stamps_its_tick_before_anything_can_fail(self):
        from automations.icd_alerts import run as R
        body = inspect.getsource(R.main)
        self.assertIn("touch_tick", body)
        self.assertLess(body.index("touch_tick"), body.index("_main(argv)"))

    def test_self_update_installs_it_on_every_box_that_still_updates(self):
        from automations.icd_alerts import selfupdate as SU
        src = inspect.getsource(SU)
        self.assertIn("keepalive.ensure", src)

    def test_it_ships_with_the_agent(self):
        here = os.path.dirname(os.path.abspath(K.__file__))
        files = open(os.path.join(here, "agent_files.txt")).read()
        self.assertIn("automations/icd_alerts/keepalive.py", files)
        from automations.icd_alerts import package as P
        self.assertIn("automations/icd_alerts/keepalive.py", P.AGENT_FILES)

    def test_it_touches_no_network_sheet_or_browser(self):
        """A helper that can hang dies with the thing it was to rescue.

        Read off the IMPORT lines, not the prose: the docstring explains
        the relay, and a word in a comment is not a dependency.
        """
        imports = [l.strip() for l in inspect.getsource(K).splitlines()
                   if l.strip().startswith(("import ", "from "))]
        joined = " ".join(imports)
        for forbidden in ("requests", "gspread", "playwright", "relay",
                          "webbrowser", "urllib", "selenium"):
            self.assertNotIn(forbidden, joined, imports)


if __name__ == "__main__":
    unittest.main()
