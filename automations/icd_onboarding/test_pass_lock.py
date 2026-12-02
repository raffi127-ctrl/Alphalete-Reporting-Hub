"""Two processes must not drive this box's one Chrome.

Raf's box kept answering the seed and the no-shows walk with

    TargetClosedError: Locator.count: Target page, context or browser has
    been closed

while a probe showed Chrome alive on its port with one page open, on
applicantstream.com, holding a live session. Not a dead browser and not the
two steps closing each other's session: a second PROCESS -- the scheduled pass
`eco_job.maybe_run` starts on an agent tick -- and
`resume_push._connect` keeps `pages[0]` and closes every other tab, so
whichever connects second closes the first one's page.
"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import shutil
import tempfile
import unittest
from unittest import mock

from automations.icd_alerts import office_jobs as OJ
from automations.icd_onboarding import eco_job as EJ


def _job(mode="dry", **payload):
    return {"kind": "onboarding_pass", "mode": mode, "payload": payload}


class TheOnDemandPassWaitsItsTurn(unittest.TestCase):

    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(EJ, "_app_dir", return_value=d)
        p.start()
        self.addCleanup(p.stop)
        # NO REAL WAITING IN A TEST ABOUT THE REFUSAL. `work` now waits up to
        # WAIT_FOR_CHROME_S for the Chrome before giving a job back as busy,
        # so every test here that holds the lock and expects a refusal sat
        # through six real minutes -- the whole module went from 0.07s to
        # minutes and looked hung.
        w = mock.patch.object(OJ, "WAIT_FOR_CHROME_S", 0)
        w.start()
        self.addCleanup(w.stop)
        EJ.switch_on("t", steps=["ownerville"])
        self.ran = []

        def run(cmd, **kw):
            import json
            self.ran.append(cmd)
            path = cmd[cmd.index("--report") + 1]
            pathlib.Path(path).write_text(json.dumps({"ownerville": {"wrote": 1}}),
                                          encoding="utf-8")
            return mock.MagicMock(returncode=0, stdout="", stderr="")
        self.fake_run = run

    def test_it_refuses_while_a_scheduled_pass_holds_the_lock(self):
        EJ.take_board_lock()
        with mock.patch("subprocess.run", side_effect=self.fake_run):
            res = OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertTrue(res.get("busy"))
        self.assertIn("this box's Chrome", res["error"])
        self.assertIn("onboarding board", res["error"])
        self.assertNotIn("-0 min", res["error"],
                         "a lock taken a moment ago is 0 minutes old, not -0")
        self.assertEqual(self.ran, [])

    def test_it_runs_and_takes_the_lock_while_the_subprocess_works(self):
        import json
        held = []

        def run(cmd, **kw):
            held.append(EJ.board_lock_held())
            path = cmd[cmd.index("--report") + 1]
            pathlib.Path(path).write_text(json.dumps({"ownerville": {"wrote": 1}}),
                                          encoding="utf-8")
            return mock.MagicMock(returncode=0, stdout="", stderr="")
        with mock.patch("subprocess.run", side_effect=run):
            res = OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(held, [True], "the lock should be held while it runs")

    def test_the_lock_is_given_back_afterwards(self):
        with mock.patch("subprocess.run", side_effect=self.fake_run):
            OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertFalse(EJ.board_lock_held())

    def test_the_lock_is_given_back_even_if_the_pass_blows_up(self):
        """Otherwise it blocks the scheduled pass until the lock goes stale."""
        with mock.patch("subprocess.run", side_effect=KeyboardInterrupt("pulled")):
            with self.assertRaises(KeyboardInterrupt):
                OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertFalse(EJ.board_lock_held())

    def test_a_stale_lock_does_not_block_forever(self):
        import time
        EJ.take_board_lock()
        old = time.time() - (EJ.STALE_LOCK_MINUTES + 1) * 60
        EJ.lock_path().write_text("%.0f" % old, encoding="utf-8")
        with mock.patch("subprocess.run", side_effect=self.fake_run):
            res = OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertEqual(res["status"], "ok")


class ALockIsOnlyHeldWhileThePassIsALIVE(unittest.TestCase):
    """Nothing clears this lock when the detached pass finishes, so "held"
    used to mean only "written less than ninety minutes ago". Harmless while
    `maybe_run` was its only reader; the moment the on-demand pass asked too,
    every scheduled pass blocked it for an hour and a half (2026-12-01)."""

    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(EJ, "_app_dir", return_value=d)
        p.start()
        self.addCleanup(p.stop)

    def test_a_finished_pass_does_not_hold_it(self):
        import time
        # a pid that cannot be running: the kernel's max is far below this
        EJ.lock_path().parent.mkdir(parents=True, exist_ok=True)
        EJ.lock_path().write_text("%.0f 999999" % time.time(), encoding="utf-8")
        with mock.patch.object(EJ, "_pid_alive", return_value=False):
            self.assertFalse(EJ.board_lock_held())

    def test_a_running_pass_does_hold_it(self):
        EJ.take_board_lock()            # records this process, which is alive
        self.assertTrue(EJ.board_lock_held())

    def test_an_old_lock_from_before_the_pid_still_goes_stale(self):
        import time
        old = time.time() - (EJ.STALE_LOCK_MINUTES + 1) * 60
        EJ.lock_path().parent.mkdir(parents=True, exist_ok=True)
        EJ.lock_path().write_text("%.0f" % old, encoding="utf-8")
        self.assertFalse(EJ.board_lock_held())

    def test_an_old_lock_from_before_the_pid_is_still_honoured_while_fresh(self):
        import time
        EJ.lock_path().parent.mkdir(parents=True, exist_ok=True)
        EJ.lock_path().write_text("%.0f" % time.time(), encoding="utf-8")
        self.assertTrue(EJ.board_lock_held())

    def test_a_pid_we_cannot_ask_about_counts_as_alive(self):
        """A lock wrongly dropped lets two passes drive one Chrome, which is
        the failure this is here to prevent."""
        import time
        EJ.lock_path().parent.mkdir(parents=True, exist_ok=True)
        EJ.lock_path().write_text("%.0f 4242" % time.time(), encoding="utf-8")
        with mock.patch("os.kill", side_effect=PermissionError):
            self.assertTrue(EJ.board_lock_held())


class TheHelpersAreNamed(unittest.TestCase):

    def test_office_jobs_does_not_reach_for_the_underscores(self):
        import inspect
        src = inspect.getsource(OJ.work)
        self.assertIn("EJ.board_lock_held", src)
        self.assertNotIn("EJ._lock_held", src)
        self.assertNotIn("EJ._take_lock", src)


if __name__ == "__main__":
    unittest.main()


class EveryExitIsStamped(unittest.TestCase):
    """`work` has more than one exit, and the busy one -- the single answer
    whose whole job is "ask again later" -- was the one that could not say
    which code it came from (2026-12-02)."""

    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(EJ, "_app_dir", return_value=d)
        p.start()
        self.addCleanup(p.stop)
        # NO REAL WAITING IN A TEST ABOUT THE REFUSAL. `work` now waits up to
        # WAIT_FOR_CHROME_S for the Chrome before giving a job back as busy,
        # so every test here that holds the lock and expects a refusal sat
        # through six real minutes -- the whole module went from 0.07s to
        # minutes and looked hung.
        w = mock.patch.object(OJ, "WAIT_FOR_CHROME_S", 0)
        w.start()
        self.addCleanup(w.stop)
        EJ.switch_on("t", steps=["ownerville"])
        from automations.icd_alerts import selfupdate as SU
        q = mock.patch.object(SU, "applied_release", return_value="2026.12.02.8")
        q.start()
        self.addCleanup(q.stop)

    def test_the_busy_answer_says_its_release(self):
        EJ.take_board_lock()
        res = OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertTrue(res.get("busy"))
        self.assertEqual("2026.12.02.8", res.get("release"))
        self.assertEqual("dry", res.get("mode"))

    def test_an_unknown_kind_says_its_release_too(self):
        res = OJ.work({"kind": "teleport", "mode": "dry", "payload": {}},
                      "raf", log=lambda *a: None)
        self.assertEqual("2026.12.02.8", res.get("release"))

    def test_work_has_no_unstamped_return(self):
        import inspect
        src = inspect.getsource(OJ.work)
        bad = [l.strip() for l in src.splitlines()
               if l.strip().startswith("return ") and "_stamp(" not in l]
        self.assertEqual([], bad, "every exit goes through _stamp: %s" % bad)


class TheRefusalNamesTheJobThatHasIt(unittest.TestCase):
    """This lock began as the board pass's own, so a refusal could safely say
    "this box is running its scheduled board pass". Then the resume push took
    the same lock -- rightly, it drives the same Chrome -- and its Indeed walk
    is minutes long. Six on-demand passes in half an hour were then refused
    with a reason that may have been true of none of them, and nothing here
    could tell ([[feedback_busy_is_not_frozen]])."""

    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(EJ, "_app_dir", return_value=d)
        p.start()
        self.addCleanup(p.stop)
        # NO REAL WAITING IN A TEST ABOUT THE REFUSAL. `work` now waits up to
        # WAIT_FOR_CHROME_S for the Chrome before giving a job back as busy,
        # so every test here that holds the lock and expects a refusal sat
        # through six real minutes -- the whole module went from 0.07s to
        # minutes and looked hung.
        w = mock.patch.object(OJ, "WAIT_FOR_CHROME_S", 0)
        w.start()
        self.addCleanup(w.stop)
        EJ.switch_on("t", steps=["ownerville"])

    def test_nobody_holding_it_has_no_owner(self):
        self.assertEqual("", EJ.lock_owner())

    def test_the_push_is_named_as_the_push(self):
        from automations.icd_alerts import resume_push as RP
        RP._take_chrome_lock()
        said = EJ.lock_owner()
        self.assertIn("resume push", said)
        self.assertIn("min in", said, "how long it has had it, too")

    def test_the_board_is_named_as_the_board(self):
        EJ.take_board_lock()
        self.assertIn("onboarding board", EJ.lock_owner())

    def test_a_lock_from_before_owners_existed_does_not_guess(self):
        import time
        EJ.lock_path().write_text("%.0f %d" % (time.time(), os.getpid()),
                                  encoding="utf-8")
        said = EJ.lock_owner()
        self.assertIn("did not say which", said)

    def test_the_refusal_quotes_it(self):
        from automations.icd_alerts import resume_push as RP
        RP._take_chrome_lock()
        res = OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertTrue(res.get("busy"))
        self.assertIn("resume push", res["error"])
        self.assertNotIn("scheduled board pass", res["error"],
                         "it must not name the board pass for a push's lock")

    def test_the_liveness_check_still_works_with_an_owner_appended(self):
        import time
        EJ.lock_path().write_text("%.0f 999999 the resume push\n" % time.time(),
                                  encoding="utf-8")
        with mock.patch.object(EJ, "_pid_alive", return_value=False):
            self.assertFalse(EJ.board_lock_held())
            self.assertEqual("", EJ.lock_owner())


class TheOnDemandPassWaitsBeforeItRefuses(unittest.TestCase):
    """Eight on-demand passes in a row were refused, and once the refusal
    named the holder it was never the board pass -- it was the resume push,
    walking Indeed, which runs many times a day and holds that Chrome for
    minutes. A person is waiting for an on-demand pass; the push is routine.
    So it waits its turn."""

    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(EJ, "_app_dir", return_value=d)
        p.start()
        self.addCleanup(p.stop)
        EJ.switch_on("t", steps=["ownerville"])
        self.slept = []
        q = mock.patch("time.sleep", side_effect=self.slept.append)
        q.start()
        self.addCleanup(q.stop)

    def _run(self):
        import json

        def run(cmd, **kw):
            path = cmd[cmd.index("--report") + 1]
            pathlib.Path(path).write_text(json.dumps({"ownerville": {"wrote": 1}}),
                                          encoding="utf-8")
            return mock.MagicMock(returncode=0, stdout="", stderr="")
        with mock.patch("subprocess.run", side_effect=run):
            return OJ.work(_job(), "raf", log=lambda *a: None)

    def test_a_lock_that_clears_while_it_waits_lets_the_pass_run(self):
        EJ.take_board_lock(owner="the resume push, walking Indeed")
        calls = {"n": 0}
        real = EJ.board_lock_held

        def held(*a, **k):
            calls["n"] += 1
            if calls["n"] > 3:          # the walk finishes
                EJ.drop_board_lock()
            return real(*a, **k)
        with mock.patch.object(EJ, "board_lock_held", side_effect=held):
            res = self._run()
        self.assertEqual("ok", res["status"])
        self.assertTrue(self.slept, "it has to actually wait")

    def test_it_gives_up_rather_than_holding_the_tick_for_ever(self):
        EJ.take_board_lock(owner="the resume push, walking Indeed")
        res = self._run()
        self.assertTrue(res.get("busy"))
        self.assertIn("resume push", res["error"])
        self.assertLessEqual(sum(self.slept), OJ.WAIT_FOR_CHROME_S,
                             "a stuck lock must not take the job loop with it")

    def test_a_free_chrome_is_not_waited_for_at_all(self):
        res = self._run()
        self.assertEqual("ok", res["status"])
        self.assertEqual([], self.slept)
