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
        self.assertIn("AppStream account", res["error"])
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

    def test_a_contacts_only_pass_runs_while_the_push_holds_the_lock(self):
        """The lock guards the office's ONE AppStream login. `contacts` is a
        Google People read and a Sheets write -- no browser, nothing shared.
        On Raf's box the resume push holds that lock 05:30-22:00, so without
        this, proving the Contacts step on that box meant waiting for ten at
        night (2026-12-07)."""
        import json
        EJ.take_board_lock(owner="the resume push, walking Indeed")
        ran = []

        def run(cmd, **kw):
            ran.append(cmd)
            path = cmd[cmd.index("--report") + 1]
            pathlib.Path(path).write_text(
                json.dumps({"contacts": {"wrote": 3}}), encoding="utf-8")
            return mock.MagicMock(returncode=0, stdout="", stderr="")
        with mock.patch("subprocess.run", side_effect=run):
            res = OJ.work(_job(steps=["contacts"]), "raf", log=lambda *a: None)
        self.assertEqual("ok", res["status"], res)
        self.assertFalse(res.get("busy"))
        self.assertEqual(1, len(ran), "it should actually have run")

    def test_a_contacts_only_pass_leaves_the_pushs_lock_alone(self):
        """It must not take the lock, and must not give back one it never
        took -- dropping the push's lock would put two sessions on the
        office's AppStream account, which is the whole thing this guards."""
        import json
        EJ.take_board_lock(owner="the resume push, walking Indeed")

        def run(cmd, **kw):
            path = cmd[cmd.index("--report") + 1]
            pathlib.Path(path).write_text(
                json.dumps({"contacts": {"wrote": 0}}), encoding="utf-8")
            return mock.MagicMock(returncode=0, stdout="", stderr="")
        with mock.patch("subprocess.run", side_effect=run):
            OJ.work(_job(steps=["contacts"]), "raf", log=lambda *a: None)
        self.assertTrue(EJ.board_lock_held(),
                        "the push still has its walk to finish")

    def test_a_pass_naming_no_steps_still_waits(self):
        """No steps means every step the box is armed for, which includes the
        AppStream ones."""
        EJ.take_board_lock()
        with mock.patch("subprocess.run", side_effect=self.fake_run):
            res = OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertTrue(res.get("busy"))

    def test_contacts_beside_an_appstream_step_still_waits(self):
        EJ.take_board_lock()
        with mock.patch("subprocess.run", side_effect=self.fake_run):
            res = OJ.work(_job(steps=["contacts", "seed"]), "raf",
                          log=lambda *a: None)
        self.assertTrue(res.get("busy"))

    def test_the_exempt_list_holds_only_steps_that_open_no_browser(self):
        """A step added here by mistake would run beside the scheduled pass on
        the same profile -- the collision the lock exists for. `ownerville`,
        `owner_submit` and `blueink` each drive their own browser."""
        from automations.icd_onboarding import eco_steps as ES
        self.assertEqual(("contacts",), ES.NO_BROWSER_STEPS)
        for name in ES.APPSTREAM_STEPS:
            self.assertNotIn(name, ES.NO_BROWSER_STEPS)
        for name in ("ownerville", "owner_submit", "blueink"):
            self.assertNotIn(name, ES.NO_BROWSER_STEPS,
                             "%s drives a browser on its own profile" % name)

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


class TheOnDemandPassRefusesAtOnce(unittest.TestCase):
    """IT USED TO WAIT SIX MINUTES, and the wait was the mistake.

    The reasoning was that a person is waiting for an on-demand pass while
    the push that holds the lock is routine, so waiting its turn beat
    refusing. What that missed is in the comment the wait carried: the wait
    blocks the AGENT'S JOB LOOP, so every other office job on the box queues
    behind it. On the busiest pushing machine the push holds the lock most of
    the afternoon, so the wait never once succeeded and took the box's whole
    job lane with it -- on 2026-12-03 that lane went silent for most of an
    hour, 22 clean reads of the relay with no answer to a job the box had
    already taken.

    "Ask again in a few minutes", delivered at once, is worth more than the
    same sentence six minutes later, and it leaves the other jobs answerable.
    """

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

    def test_it_refuses_without_sleeping_at_all(self):
        """THE WHOLE POINT. A held lock must cost the job loop nothing."""
        EJ.take_board_lock(owner="the resume push, walking Indeed")
        res = self._run()
        self.assertTrue(res.get("busy"))
        self.assertIn("resume push", res["error"])
        self.assertEqual([], self.slept,
                         "a held lock must not hold the agent's job loop")

    def test_the_refusal_names_the_account_not_the_browser(self):
        """They have a browser each since 2026-12-03, so a refusal that blamed
        the browser would be describing a collision that cannot happen. What
        they still share is the office's one AppStream login."""
        EJ.take_board_lock(owner="the resume push, walking Indeed")
        res = self._run()
        self.assertIn("AppStream account", res["error"])
        self.assertNotIn("close each other", res["error"])

    def test_a_free_chrome_is_not_waited_for_at_all(self):
        res = self._run()
        self.assertEqual("ok", res["status"])
        self.assertEqual([], self.slept)


class APassStoppedByTheClockStillAnswers(unittest.TestCase):
    """The on-demand pass runs BLOCKING inside the agent tick, and that tick is
    ended at `watchdog.HARD_CEILING_SECONDS` with `os._exit` after every child
    is SIGKILLed.

    Until 2026-12-03 `PASS_TIMEOUT_S` was 1800 s against a 1200 s ceiling, so
    the timeout could never fire: the ceiling killed the pass first, the job
    was never answered, and the `finally` that drops the board lock never ran
    either -- so the lock stayed held and blocked the SCHEDULED pass too. From
    the Hub it looked like a box that took a job and went quiet (Raf's box).
    """

    def test_the_pass_timeout_is_under_the_tick_ceiling(self):
        from automations.icd_alerts import office_jobs as OJ, watchdog as W
        self.assertLess(
            OJ.PASS_TIMEOUT_S, W.HARD_CEILING_SECONDS,
            "a pass that outlives the tick is killed without answering")

    def test_it_leaves_room_for_the_rest_of_the_tick(self):
        from automations.icd_alerts import office_jobs as OJ, watchdog as W
        self.assertLessEqual(
            OJ.PASS_TIMEOUT_S + OJ.PASS_TIMEOUT_MARGIN_S,
            W.HARD_CEILING_SECONDS,
            "the update check, the close-outs and the other job kinds have to "
            "fit in what is left of the tick")

    def test_a_timeout_is_answered_and_not_raised(self):
        """TimeoutExpired must not leave `work` -- run.py would log 'office
        jobs skipped' and the Hub would wait on a box that had given up."""
        import inspect
        from automations.icd_alerts import office_jobs as OJ
        src = inspect.getsource(OJ)
        self.assertIn("except _sp.TimeoutExpired:", src)
        self.assertIn("answered just below, not raised", src)

    def test_a_timeout_never_touches_the_dead_handle(self):
        """`done` is None after a timeout, so the report-tail branch -- which
        reads done.stdout / done.returncode -- must not be the one that runs."""
        import inspect
        from automations.icd_alerts import office_jobs as OJ
        src = inspect.getsource(OJ)
        _, _, tail = src.partition("if done is None:")
        after, _, _ = tail.partition("else:")
        self.assertTrue(after.strip(), "the timeout branch went missing")
        for attr in ("done.stdout", "done.stderr", "done.returncode"):
            self.assertNotIn(
                attr, after,
                "the timeout branch reads %s, which is None there" % attr)

    def test_the_steps_that_finished_keep_their_answers(self):
        """A pass that wrote four steps and ran long on the fifth must not
        report all five as stopped."""
        import inspect
        from automations.icd_alerts import office_jobs as OJ
        src = inspect.getsource(OJ)
        _, _, tail = src.partition("if done is None:")
        after, _, _ = tail.partition("else:")
        self.assertIn("out.setdefault(", after,
                      "a finished step's answer is overwritten by the "
                      "stopped message")


class AFailedPassSendsItsBrowserLines(unittest.TestCase):
    """A step error comes back WITH the lines that say which browser it was.

    THE WHOLE POINT. Four releases were spent guessing at "Target page,
    context or browser has been closed" because the answer carried that line
    and nothing else, while the pass's own stdout -- which says whether the
    board's Chrome was started fresh, and which processes were alive -- was
    read only when the pass crashed without a report. A pass that reports a
    failed step is the case that matters and was the one case throwing it away.
    """

    def test_the_words_it_keeps_name_the_browser(self):
        from automations.icd_alerts import office_jobs as OJ
        for w in ("board's own Chrome", "SAME CHROME", "chrome pids"):
            self.assertIn(w, OJ.BROWSER_LOG_WORDS)

    def test_it_keeps_a_bounded_number_of_lines(self):
        from automations.icd_alerts import office_jobs as OJ
        self.assertGreater(OJ.BROWSER_LOG_LINES, 0)
        # A relay answer is a Google Sheet cell, so this cannot be "the log".
        self.assertLessEqual(OJ.BROWSER_LOG_LINES, 40)

    def test_a_clean_pass_sends_nothing(self):
        import inspect
        from automations.icd_alerts import office_jobs as OJ
        src = inspect.getsource(OJ)
        # Guarded on a step actually having an error.
        self.assertIn('v.get("error")', src)
        self.assertIn('res["browser_log"] = browser_log', src)

    def test_the_name_exists_on_every_path(self):
        """Initialised beside `out`, not inside the subprocess branch.

        A pass that refuses, or one armed for nothing, never reaches the
        branch that fills it -- and the answer reads it unconditionally, so a
        deeper init is a NameError on exactly the paths that already failed.
        """
        import inspect
        from automations.icd_alerts import office_jobs as OJ
        src = inspect.getsource(OJ).splitlines()
        init = next(i for i, ln in enumerate(src)
                    if ln.strip() == "browser_log: list = []")
        fill = next(i for i, ln in enumerate(src)
                    if ln.strip().startswith("browser_log = "))
        read = next(i for i, ln in enumerate(src)
                    if 'res["browser_log"]' in ln)
        self.assertLess(init, fill)
        self.assertLess(init, read)
        # And shallower than the branch that fills it.
        self.assertLess(len(src[init]) - len(src[init].lstrip()),
                        len(src[fill]) - len(src[fill].lstrip()))


class TheDumpUnderAHeaderComesBackToo(unittest.TestCase):
    """`describe_page`'s measurements, not just the header promising them.

    Raf's box, 2026-12-07: the seed answered "signing in again did not take"
    and the browser lines ended at "What her Chrome showed:" -- the keyword
    filter kept the header and dropped every line under it, which is where
    the url, the `#searchMC` count, the Cloudflare frame and the cookie count
    live. The failure that needed diagnosing arrived with its diagnosis
    removed.
    """

    def _dump(self):
        from automations.icd_alerts import resume_push as RP
        return ("signing in to AppStream as LucyECORaf\n"
                "Lucy could not confirm the AppStream office page. What her "
                "Chrome showed:\n"
                "  url: https://app.applicantstream.com/console\n"
                "  title: Sign in\n"
                "  office switcher #searchMC: 0\n"
                "  password box: 1\n"
                "  security check frame: 1\n"
                "  session cookies (rqst_): 0\n"
                "  text: Verify you are human\n")

    def test_every_measurement_under_the_header_is_kept(self):
        from automations.icd_alerts import office_jobs as OJ
        got = OJ.browser_lines(self._dump())
        for want in ("office switcher #searchMC: 0", "security check frame: 1",
                     "session cookies (rqst_): 0",
                     "text: Verify you are human"):
            self.assertIn(want, got, "%r was dropped" % want)

    def test_the_header_still_comes_with_them(self):
        from automations.icd_alerts import office_jobs as OJ
        got = OJ.browser_lines(self._dump())
        self.assertTrue(any("What her Chrome showed:" in ln for ln in got))

    def test_an_unindented_line_with_no_keyword_is_still_dropped(self):
        """The filter did not become "keep everything"."""
        from automations.icd_alerts import office_jobs as OJ
        got = OJ.browser_lines(
            "AppStream is signed in\n"
            "read 81 rows off the board\n"
            "wrote 4 cells\n")
        self.assertIn("AppStream is signed in", got)
        self.assertNotIn("read 81 rows off the board", got)
        self.assertNotIn("wrote 4 cells", got)

    def test_a_blank_line_ends_the_dump(self):
        from automations.icd_alerts import office_jobs as OJ
        got = OJ.browser_lines(
            "could not confirm the AppStream office page. What her Chrome "
            "showed:\n"
            "  url: x\n"
            "\n"
            "  some later indented line nobody asked for\n")
        self.assertIn("url: x", got)
        self.assertNotIn("some later indented line nobody asked for", got)

    def test_it_is_capped(self):
        from automations.icd_alerts import office_jobs as OJ
        many = "\n".join(["AppStream line %d" % i for i in range(200)])
        self.assertLessEqual(len(OJ.browser_lines(many)),
                             OJ.BROWSER_LOG_LINES)

    def test_the_cap_leaves_room_for_a_whole_describe_page(self):
        """A dump that does not fit is a dump that still cannot be read.

        `describe_page` emits nine lines; the sign-in path emits several of
        its own before it. The cap takes the LAST N, so one set too small
        pushes the other out.
        """
        from automations.icd_alerts import office_jobs as OJ
        from automations.icd_alerts import resume_push as RP
        import inspect
        emitted = inspect.getsource(RP.describe_page).count('add("')
        self.assertGreaterEqual(OJ.BROWSER_LOG_LINES, emitted + 8)
