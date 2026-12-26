import json
import pathlib
import unittest
from unittest import mock

def test_the_apex_job_builds_its_command_with_one_name_for_the_list():
    """A flag appended to a list that does not exist is a run lost.

    `--ssn-i9-ok` was appended to `cmd` in a block where the list is called
    `args`: UnboundLocalError, the whole job dead, 2026-12-18. Nothing in the
    apex_week branch may name a list other than the one it builds.
    """
    import inspect
    import re
    from automations.icd_alerts import office_jobs as OJ

    body = inspect.getsource(OJ)
    start = body.index('kind == "apex_week"')
    chunk = body[start:start + 6000]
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
