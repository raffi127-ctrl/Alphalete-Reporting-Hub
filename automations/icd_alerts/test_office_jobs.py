import json
import pathlib
import unittest
from unittest import mock

def test_the_apex_job_builds_its_command_with_one_name_for_the_list():
    """A flag appended to a list that does not exist is a run lost.

    `--ssn-i9-ok` was appended to `cmd` in a block where the list is called
    `args`: UnboundLocalError, the whole job dead, 2026-12-18. Nothing in the
    apex_week branch may name a list other than the one it builds.

    THIS TEST ITSELF WENT BLIND, which is worse than not having it. It looked
    for the literal `kind == "apex_week"`; the branch was later reworded to
    `kind in ("apex_week", "apex_status")` and `.index` raised ValueError, so
    it failed on every run instead of checking anything (found 2026-12-29).
    Two guards against a repeat: the anchor is a regex that accepts either
    wording and says plainly when it matches nothing, and the branch's END is
    found rather than assumed -- a fixed 6000-character window stops covering
    the branch as it grows, and would have gone quiet the same way.
    """
    import inspect
    import re
    from automations.icd_alerts import office_jobs as OJ

    body = inspect.getsource(OJ)
    opens = re.search(r'kind\s*(?:==\s*"apex_week"|in\s*\(\s*"apex_week")',
                      body)
    assert opens, (
        "could not find where office_jobs handles apex_week -- this test has "
        "gone blind again; fix the anchor, do not delete the check")
    start = opens.start()
    # WHERE THE BRANCH ENDS, not a guessed number of characters. The next
    # `elif kind`/`else` at the same indent closes it; failing that, read to
    # the end, which over-reads and can only make this stricter.
    after = re.search(r"\n(\s*)(?:elif kind|else:)", body[start:])
    chunk = body[start:start + after.start()] if after else body[start:]
    stray = sorted(set(re.findall(r"\b(cmd)\s*\+?=", chunk)))
    assert not stray, (
        "the apex_week branch builds `args`; it must not name %s" % stray)


class AskHealthProbeTests(unittest.TestCase):
    """A box that is not asking for work has to SAY so (2026-12-26)."""

    def test_a_tick_that_did_not_ask_files_a_probe(self):
        from automations.icd_alerts import office_jobs as OJ
        filed = []
        with mock.patch.object(OJ, "_save"), \
             mock.patch.object(OJ, "_load", return_value={}), \
             mock.patch.object(OJ, "due", return_value=False), \
             mock.patch.object(OJ, "_agent_log_tail", return_value=["a line"]), \
             mock.patch("automations.icd_alerts.relay.report_fault",
                        side_effect=lambda *a, **k: filed.append(a) or True):
            self.assertFalse(OJ.maybe_run(log=lambda *_a, **_k: None))
        self.assertTrue(filed, "a tick that skipped the ask said nothing")
        body = json.loads(filed[0][2])
        self.assertFalse(body["asked"])
        self.assertEqual(body["log_tail"], ["a line"])

    def test_a_crash_in_the_ask_is_reported_and_still_raised(self):
        from automations.icd_alerts import office_jobs as OJ
        filed = []
        with mock.patch.object(OJ, "_save"), \
             mock.patch.object(OJ, "_load", return_value={}), \
             mock.patch.object(OJ, "due", return_value=True), \
             mock.patch.object(OJ, "_agent_log_tail", return_value=[]), \
             mock.patch.object(OJ, "run_once", side_effect=RuntimeError("boom")), \
             mock.patch("automations.icd_alerts.relay.report_fault",
                        side_effect=lambda *a, **k: filed.append(a) or True):
            with self.assertRaises(RuntimeError):
                OJ.maybe_run(log=lambda *_a, **_k: None)
        self.assertTrue(filed, "the crash was swallowed with no probe")
        self.assertIn("boom", json.loads(filed[0][2])["error"])

    def test_the_log_tail_never_raises_on_a_missing_log(self):
        from automations.icd_alerts import office_jobs as OJ
        with mock.patch.object(OJ.C, "LOG_PATH",
                               pathlib.Path("/nope/not/here/agent.log")):
            self.assertEqual(OJ._agent_log_tail(), [])


class PayloadNameListTests(unittest.TestCase):
    """The shapes a payload's name keys actually arrive in. 2026-12-26: a
    whole week of new starts was lost to `list(True)`."""

    def test_a_list_comes_back_as_names(self):
        from automations.icd_alerts import office_jobs as OJ
        self.assertEqual(OJ._names(["Ann Lee", " Bo Ray "]),
                         ["Ann Lee", "Bo Ray"])

    def test_yes_means_the_names_this_run_was_scoped_to(self):
        from automations.icd_alerts import office_jobs as OJ
        self.assertEqual(OJ._names(True, yes_means=["Ann Lee"], log=lambda *a: None),
                         ["Ann Lee"])

    def test_yes_with_nothing_to_apply_it_to_is_not_everybody(self):
        from automations.icd_alerts import office_jobs as OJ
        said = []
        self.assertEqual(OJ._names(True, log=said.append), [])
        self.assertTrue(said, "it should say so rather than go quiet")

    def test_one_string_splits_on_commas(self):
        from automations.icd_alerts import office_jobs as OJ
        self.assertEqual(OJ._names("Ann Lee, Bo Ray"), ["Ann Lee", "Bo Ray"])

    def test_nothing_shapes_are_empty(self):
        from automations.icd_alerts import office_jobs as OJ
        for v in (None, False, "", [], 0):
            self.assertEqual(OJ._names(v), [], repr(v))

    def test_a_shape_it_cannot_read_is_said_out_loud_not_raised(self):
        from automations.icd_alerts import office_jobs as OJ
        said = []
        self.assertEqual(OJ._names(12, log=said.append), [])
        self.assertTrue(said)


class RelaySizeTests(unittest.TestCase):
    """A run that worked must never report nothing. 2026-12-27: a clean
    two-hour run on 25 people came back `filled` with an empty result."""

    def test_a_small_answer_is_untouched(self):
        from automations.icd_alerts import office_jobs as OJ
        res = {"status": "filled", "added": ["Ann Lee"], "log_tail": ["a"]}
        self.assertEqual(OJ._fit_to_relay(dict(res)), res)

    def test_a_huge_log_is_trimmed_to_fit(self):
        from automations.icd_alerts import office_jobs as OJ
        res = {"status": "filled", "added": ["Ann Lee"],
               "needs_hand": [{"name": "Bo Ray", "why": "no gender"}],
               "log_tail": ["x" * 600 for _ in range(1500)]}
        out = OJ._fit_to_relay(dict(res))
        self.assertLessEqual(len(json.dumps(out)), OJ.RESULT_MAX_CHARS)
        self.assertEqual(out["status"], "filled")
        self.assertEqual(out["added"], ["Ann Lee"])
        self.assertEqual(out["needs_hand"], res["needs_hand"])
        self.assertTrue(out["log_tail"], "it should still carry something")
        self.assertIn("left out", " ".join(out["log_tail"][:1]))

    def test_the_verdict_survives_even_when_nothing_else_can(self):
        from automations.icd_alerts import office_jobs as OJ
        res = {"status": "filled", "counted": 40, "mode": "live",
               "added": ["Ann Lee"],
               "needs_hand": [{"name": "n" * 4000, "why": "w" * 4000}
                              for _ in range(40)]}
        out = OJ._fit_to_relay(dict(res))
        self.assertLessEqual(len(json.dumps(out)), OJ.RESULT_MAX_CHARS)
        self.assertEqual(out["status"], "filled")
        self.assertEqual(out["added"], ["Ann Lee"])
        self.assertIn("truncated", out)

    def test_an_unserialisable_answer_is_handed_back_unchanged(self):
        from automations.icd_alerts import office_jobs as OJ
        res = {"status": "filled", "odd": object()}
        self.assertIs(OJ._fit_to_relay(res), res)


class ReadOnlyApexAskTests(unittest.TestCase):
    """A status read must be a READ, whichever door it came in by.

    The `apex_status` kind shipped on both ends on 2026-12-27 and every ask
    for it came back "missing office or unknown kind": the relay keeps its own
    OJ_KINDS list and that file is pasted into Apps Script by hand. So the
    same read also rides in on `apex_week` with `status_only` in the payload,
    and the two must build the SAME read-only command -- no --live, no genders,
    nothing that saves (2026-12-28).
    """

    def _run(self, kind, payload):
        from automations.icd_alerts import office_jobs as OJ
        seen = {}

        class _Office:
            # "live", not "on": work() narrows `live` to `live and apex_mode
            # == "live"`, so an office set any other way types nothing.
            apex_mode = "live"

        class _Proc:
            pid = 4242

        def _popen(cmd, *a, **kw):
            seen["cmd"] = list(cmd)
            return _Proc()

        tmp = pathlib.Path(self.tmp.name) / "apex.log"
        with mock.patch.object(OJ, "_appstream_id", lambda k: 11280), \
             mock.patch.object(OJ, "_load", lambda: {}), \
             mock.patch.object(OJ, "_save", lambda st: None), \
             mock.patch.object(OJ, "_apex_run_alive", lambda v: None), \
             mock.patch.object(OJ, "APEX_LOG", tmp), \
             mock.patch("automations.office_admin.config.office",
                        lambda k: _Office()), \
             mock.patch("subprocess.Popen", _popen):
            res = OJ.work({"kind": kind, "job_id": "j1", "mode": "live",
                           "payload": payload}, office_key="raf",
                          log=lambda *a, **k: None)
        return seen.get("cmd") or [], res

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_the_payload_flag_reads_and_never_saves(self):
        cmd, _ = self._run("apex_week", {"week_start": "2026-12-14",
                                         "only": ["A One", "B Two"],
                                         "status_only": True})
        self.assertIn("--roster-status", cmd)
        self.assertNotIn("--live", cmd)
        self.assertNotIn("--genders", cmd)
        names = json.loads(cmd[cmd.index("--roster-status") + 1])
        self.assertEqual(names, ["A One", "B Two"])

    def test_the_kind_and_the_flag_build_the_same_command(self):
        a, _ = self._run("apex_status", {"week_start": "2026-12-14",
                                         "only": ["A One"]})
        b, _ = self._run("apex_week", {"week_start": "2026-12-14",
                                       "only": ["A One"],
                                       "status_only": True})
        self.assertEqual(a, b)

    def test_a_plain_week_still_saves(self):
        cmd, _ = self._run("apex_week", {"week_start": "2026-12-14"})
        self.assertIn("--live", cmd)
        self.assertNotIn("--roster-status", cmd)


class SameDayAddTests(ReadOnlyApexAskTests):
    """The start day travels WITH the job, not off the box's clock.

    Megan, 2026-12-28: "we need to just get it where they get added the same
    day they show up".
    A run that starts at 23:58, or a box an hour off, must still mean the
    day that was asked for.
    """

    def test_the_day_is_carried_to_the_box(self):
        cmd, _ = self._run("apex_week", {"week_start": "2026-12-14",
                                         "showed_up_on": "2026-12-16"})
        self.assertIn("--showed-up-on", cmd)
        self.assertEqual(cmd[cmd.index("--showed-up-on") + 1], "2026-12-16")

    def test_today_is_passed_through_for_a_daily_timer(self):
        cmd, _ = self._run("apex_week", {"week_start": "2026-12-14",
                                         "showed_up_on": "today"})
        self.assertEqual(cmd[cmd.index("--showed-up-on") + 1], "today")

    def test_no_day_asked_for_leaves_the_whole_week_alone(self):
        cmd, _ = self._run("apex_week", {"week_start": "2026-12-14"})
        self.assertNotIn("--showed-up-on", cmd)
