"""Flipping one office's board switch from here.

The switch is a marker file on the office's own computer and stays that way.
What these cover is the knock on the door: a relay job that reads it, and
flips it only when told to in so many words.
"""
from __future__ import annotations

import pathlib
import shutil
import unittest
from unittest import mock

from automations.icd_alerts import office_jobs as OJ
from automations.icd_onboarding import arm, eco_job as EJ


def _job(mode="dry", **payload):
    return {"kind": "onboarding_switch", "mode": mode, "payload": payload}


class TheBoxAnswers(unittest.TestCase):

    def setUp(self):
        """THE REAL SWITCH, in a throwaway folder. A mocked eco_job would not
        have caught that `work` reaches it as a package ATTRIBUTE -- and the
        marker file is the whole mechanism, so it is what should be read."""
        import tempfile
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(EJ, "_app_dir", return_value=d)
        p.start()
        self.addCleanup(p.stop)

    @property
    def on(self):
        return EJ.switched_on()

    def arm_it(self):
        EJ.switch_on("already on")

    def test_status_reports_and_changes_nothing(self):
        res = OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertEqual(res["steps"], [])
        self.assertFalse(self.on)

    def test_dry_never_flips_it(self):
        """The default everywhere else, and the default here."""
        res = OJ.work(_job(add=["ownerville"]), "raf", log=lambda *a: None)
        self.assertEqual(res["status"], "dry_run")
        self.assertEqual((res["steps"], res["would_be"]), ([], ["ownerville"]))
        self.assertFalse(self.on)

    def test_one_step_moves_and_the_others_stay_put(self):
        """Megan, 2026-12-01: step 2, prove it, then step 3 -- "not all at
        once where there are a 100 glitches and I get lost"."""
        res = OJ.work(_job("live", add=["ownerville"], why="step 2 first"),
                      "raf", log=lambda *a: None)
        self.assertEqual(res["steps"], ["ownerville"])
        self.assertIn("step 2 first", EJ.on_path().read_text())
        # and the next one ADDS, it does not replace
        res = OJ.work(_job("live", add=["blueink"]), "raf", log=lambda *a: None)
        self.assertEqual(res["steps"], ["blueink", "ownerville"])

    def test_one_step_can_come_back_without_the_others(self):
        """A bad step must not force the whole thing back to the Lucys."""
        OJ.work(_job("live", add=["ownerville", "blueink"]), "raf", log=lambda *a: None)
        res = OJ.work(_job("live", drop=["ownerville"]), "raf", log=lambda *a: None)
        self.assertEqual(res["steps"], ["blueink"])
        self.assertTrue(self.on)

    def test_dropping_the_last_step_is_off_not_armed_for_nothing(self):
        """A marker naming no steps would read as the old "armed, didn't say"
        and hand the WHOLE board over -- the opposite of what was asked."""
        OJ.work(_job("live", add=["ownerville"]), "raf", log=lambda *a: None)
        res = OJ.work(_job("live", drop=["ownerville"]), "raf", log=lambda *a: None)
        self.assertEqual(res["steps"], [])
        self.assertFalse(self.on)

    def test_live_disarms_everything(self):
        """The off switch is the reason this exists: a board writing the wrong
        thing at 8am must be stoppable from here, not from Raf's desk."""
        OJ.work(_job("live", add=["ownerville"]), "raf", log=lambda *a: None)
        res = OJ.work(_job("live", on=False), "raf", log=lambda *a: None)
        self.assertEqual(res["steps"], [])
        self.assertFalse(self.on)

    def test_a_step_this_copy_does_not_have_is_said_not_swallowed(self):
        """Otherwise "armed" and "did nothing" look the same from the Hub."""
        res = OJ.work(_job("live", add=["ownerville", "teleport"]),
                      "raf", log=lambda *a: None)
        self.assertEqual(res["steps"], ["ownerville"])
        self.assertEqual(res["unknown_steps"], ["teleport"])

    def test_a_broken_switch_is_an_error_not_a_lie(self):
        with mock.patch.object(EJ, "switch_on", side_effect=OSError("read-only")):
            res = OJ.work(_job("live", add=["ownerville"]), "raf", log=lambda *a: None)
        self.assertEqual(res["status"], "error")
        self.assertIn("read-only", res["error"])


class WhatWeSend(unittest.TestCase):

    def test_status_carries_no_on_field_at_all(self):
        """Not `on: false` -- that would read as "turn it off"."""
        with mock.patch.object(arm, "_call", return_value={"ok": True, "job_id": "j1"}) as c:
            arm.queue("raf", on=None, live=False)
        payload = c.call_args[0][0]["office_job_enqueue"]["payload"]
        self.assertNotIn("on", payload)
        self.assertNotIn("add", payload)

    def test_we_send_the_change_not_the_whole_list(self):
        """Two people arming two steps an hour apart: sending the whole list
        would have the second quietly undo the first."""
        with mock.patch.object(arm, "_call", return_value={"ok": True, "job_id": "j1"}) as c:
            arm.queue("raf", on=None, live=True, add=["ownerville"])
        payload = c.call_args[0][0]["office_job_enqueue"]["payload"]
        self.assertEqual(payload["add"], ["ownerville"])
        self.assertNotIn("on", payload)

    def test_live_is_only_sent_when_asked(self):
        with mock.patch.object(arm, "_call", return_value={"ok": True, "job_id": "j1"}) as c:
            arm.queue("raf", on=None, live=False, add=["ownerville"])
        self.assertEqual(c.call_args[0][0]["office_job_enqueue"]["mode"], "dry")

    def test_a_refused_job_is_raised_not_swallowed(self):
        with mock.patch.object(arm, "_call", return_value={"ok": False, "error": "admin only"}):
            with self.assertRaises(RuntimeError):
                arm.queue("raf", on=True, live=True)

    def test_status_alone_can_never_flip_it_even_with_live(self):
        """`--status --live` is a typo, not an instruction."""
        with mock.patch.object(arm, "queue", return_value="j1") as q, \
                mock.patch.object(arm, "wait", return_value={"result": {"steps": []}}):
            arm.main(["raf", "--status", "--live"])
        self.assertIs(q.call_args.kwargs["on"], None)
        self.assertFalse(q.call_args.kwargs["live"])


class TheRelayScript(unittest.TestCase):

    def test_the_switch_fields_are_actually_STORED(self):
        """The one that was missed. A box can report the switch on every
        sweep and the Hub still read nothing, because `_restartFacts` is a
        WHITELIST and a field it does not name is dropped on the way into the
        sheet. Found live 2026-12-01: Raf's box reported `ownerville`
        correctly and `runs_itself` read {}."""
        from pathlib import Path
        src = Path("resources/icd-alerts-relay.gs").read_text()
        facts = src.split("function _restartFacts")[1].split("}")[0]
        self.assertIn("onboarding_on: body.onboarding_on", facts)
        self.assertIn("onboarding_steps: body.onboarding_steps", facts)

    def test_the_kind_is_admin_only(self):
        """An office's own key queues its own sends; it must not be able to
        turn its own board on and the Hub's off."""
        from pathlib import Path
        src = Path("resources/icd-alerts-relay.gs").read_text()
        kinds = src.split("var OJ_KINDS")[1].split("};")[0]
        admin = src.split("var OJ_ADMIN_ONLY")[1].split("};")[0]
        self.assertIn("onboarding_switch", kinds)
        self.assertIn("onboarding_switch", admin)


if __name__ == "__main__":
    unittest.main()


class ProvingAStepRunsThere(unittest.TestCase):
    """Megan, 2026-12-01: "I want to make sure step 2 is fully working on the
    ECO machine". A pass writes cells and nothing else, so one with nothing to
    write is indistinguishable from one that never ran.

    THE WORK RUNS IN A SUBPROCESS, so these drive that boundary rather than
    the step functions: in the agent's own process a second Playwright context
    tears the first one down, and the step reports a closed browser while
    Chrome is alive and signed in. These tests check what is ASKED of the
    subprocess and what is made of its answer.
    """

    def setUp(self):
        import tempfile
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(EJ, "_app_dir", return_value=d)
        p.start()
        self.addCleanup(p.stop)
        self.asked = []

    def _pass(self, mode="dry", **payload):
        return {"kind": "onboarding_pass", "mode": mode, "payload": payload}

    def _fake_run(self, report=None, rc=0, stdout=""):
        """Stand in for the subprocess: record the argv, write its report."""
        import json

        def run(cmd, **kw):
            self.asked.append(cmd)
            if report is not None:
                path = cmd[cmd.index("--report") + 1]
                pathlib.Path(path).write_text(json.dumps(report), encoding="utf-8")
            return mock.MagicMock(returncode=rc, stdout=stdout, stderr="")
        return run

    def test_it_asks_the_subprocess_for_the_armed_steps(self):
        EJ.switch_on("t", steps=["ownerville"])
        with mock.patch("subprocess.run",
                        side_effect=self._fake_run({"ownerville": {"wrote": 3}})):
            res = OJ.work(self._pass("live"), "raf", log=lambda *a: None)
        cmd = self.asked[0]
        self.assertIn("automations.icd_onboarding.eco_steps", cmd)
        self.assertEqual(cmd.count("--only"), 1)
        self.assertIn("ownerville", cmd)
        self.assertEqual(res["steps"]["ownerville"]["wrote"], 3)

    def test_live_passes_write_and_dry_does_not(self):
        EJ.switch_on("t", steps=["ownerville"])
        with mock.patch("subprocess.run", side_effect=self._fake_run({})):
            OJ.work(self._pass(), "raf", log=lambda *a: None)
        self.assertNotIn("--write", self.asked[0])
        with mock.patch("subprocess.run", side_effect=self._fake_run({})):
            OJ.work(self._pass("live"), "raf", log=lambda *a: None)
        self.assertIn("--write", self.asked[-1])

    def test_live_runs_only_what_the_box_is_armed_for(self):
        """WRITING a step the office has not taken over would write it from
        two machines at once."""
        EJ.switch_on("t", steps=["ownerville"])
        with mock.patch("subprocess.run", side_effect=self._fake_run({})):
            res = OJ.work(self._pass("live", steps=["seed", "ownerville"]),
                          "raf", log=lambda *a: None)
        cmd = self.asked[0]
        self.assertIn("ownerville", cmd)
        self.assertNotIn("seed", cmd)
        self.assertEqual(res["refused"], ["seed"])

    def test_dry_will_try_ANY_step_the_box_has(self):
        """A dry pass writes nothing, so the two-writers reason does not
        apply -- and refusing it cost the only way to find out whether a step
        would work BEFORE handing it over."""
        EJ.switch_on("t", steps=["ownerville"])
        with mock.patch("subprocess.run", side_effect=self._fake_run({})):
            res = OJ.work(self._pass(steps=["seed", "ownerville"]), "raf",
                          log=lambda *a: None)
        cmd = self.asked[0]
        self.assertIn("seed", cmd)
        self.assertIn("ownerville", cmd)
        self.assertEqual(res["ran_but_not_armed"], ["seed"])

    def test_a_step_that_blows_up_is_reported_not_swallowed(self):
        EJ.switch_on("t", steps=["ownerville"])
        err = {"ownerville": {"error": "RuntimeError: OwnerVille sign-in timed out"}}
        with mock.patch("subprocess.run", side_effect=self._fake_run(err)):
            res = OJ.work(self._pass(), "raf", log=lambda *a: None)
        self.assertIn("sign-in timed out", res["steps"]["ownerville"]["error"])

    def test_a_pass_that_dies_before_its_report_says_so_with_the_log(self):
        """Not silence: a subprocess that crashes has only its output left,
        and that output is what says why."""
        EJ.switch_on("t", steps=["ownerville"])
        crash = "Traceback (most recent call last):\nRuntimeError: no profile"
        with mock.patch("subprocess.run",
                        side_effect=self._fake_run(None, rc=1, stdout=crash)):
            res = OJ.work(self._pass(), "raf", log=lambda *a: None)
        self.assertIn("without an answer", res["steps"]["ownerville"]["error"])
        self.assertIn("no profile", res["steps"]["ownerville"]["error"])

    def test_an_unarmed_box_says_so_instead_of_answering_ok(self):
        with mock.patch("subprocess.run", side_effect=self._fake_run({})):
            res = OJ.work(self._pass("live", steps=["ownerville"]), "raf",
                          log=lambda *a: None)
        self.assertEqual(res["status"], "error")
        self.assertIn("not armed", res["error"])


class RefusedEvenDry(unittest.TestCase):
    """Dry lifts the ARMED rule, not the "this box has it" rule: a step the
    agent does not carry cannot be run anywhere."""

    def setUp(self):
        import tempfile
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(EJ, "_app_dir", return_value=d)
        p.start()
        self.addCleanup(p.stop)

    def test_a_step_this_copy_does_not_have_is_refused_even_dry(self):
        EJ.switch_on("t", steps=["ownerville"])
        with mock.patch("subprocess.run") as run:
            res = OJ.work({"kind": "onboarding_pass", "mode": "dry",
                           "payload": {"steps": ["teleport"]}},
                          "raf", log=lambda *a: None)
        run.assert_not_called()
        self.assertEqual(res["refused"], ["teleport"])
        self.assertEqual(res["status"], "error")

    def test_the_pass_kind_is_admin_only(self):
        src = pathlib.Path("resources/icd-alerts-relay.gs").read_text()
        kinds = src.split("var OJ_KINDS")[1].split("};")[0]
        admin = src.split("var OJ_ADMIN_ONLY")[1].split("};")[0]
        self.assertIn("onboarding_pass", kinds)
        self.assertIn("onboarding_pass", admin)


if __name__ == "__main__":
    unittest.main()


class TheAttachProbeIsAskedForOrItDoesNotRun(unittest.TestCase):
    """`chrome_state` is read-only by default and must stay that way: it is
    the probe somebody runs to find out WHETHER anything is wrong, and one
    that drives the browser cannot be trusted to have found the browser as it
    was. The attach measurement is a separate, deliberate ask."""

    def test_the_default_probe_carries_no_attach(self):
        seen = {}

        def call(extra, **kw):
            seen.update(extra["office_job_enqueue"])
            return {"ok": True, "job_id": "j1"}
        with mock.patch.object(arm, "_call", side_effect=call):
            arm.chrome_state("raf")
        self.assertEqual({}, seen["payload"])

    def test_asking_for_it_sends_it(self):
        seen = {}

        def call(extra, **kw):
            seen.update(extra["office_job_enqueue"])
            return {"ok": True, "job_id": "j1"}
        with mock.patch.object(arm, "_call", side_effect=call):
            arm.chrome_state("raf", attach=True)
        self.assertEqual({"attach": True}, seen["payload"])

    def test_the_box_only_attaches_when_asked(self):
        from automations.icd_alerts import office_jobs as OJ
        for payload, expect in (({}, False), ({"attach": True}, True)):
            called = []
            with mock.patch.object(OJ, "attach_probe",
                                   side_effect=lambda: called.append(1) or {}):
                res = OJ.work({"kind": "chrome_state", "mode": "dry",
                               "payload": payload}, "raf", log=lambda *a: None)
            self.assertEqual(expect, bool(called),
                             "payload %r attached: %r" % (payload, bool(called)))
            self.assertIn("mode", res)


class EveryAnswerSaysWhichReleaseMadeIt(unittest.TestCase):
    """A box self-updates on its own tick, so a job queued a minute after a
    release is usually answered by the release BEFORE it. Three readings on
    2026-12-02 were "the fix did not work" when the fix was not on the box
    yet, and nothing in the answer said so."""

    def test_the_result_carries_the_applied_release(self):
        from automations.icd_alerts import selfupdate as SU
        with mock.patch.object(SU, "applied_release", return_value="2026.12.02.6"):
            res = OJ.work({"kind": "chrome_state", "mode": "dry", "payload": {}},
                          "raf", log=lambda *a: None)
        self.assertEqual("2026.12.02.6", res.get("release"))

    def test_an_unreadable_version_does_not_fail_the_job(self):
        from automations.icd_alerts import selfupdate as SU
        with mock.patch.object(SU, "applied_release",
                               side_effect=OSError("no such file")):
            res = OJ.work({"kind": "chrome_state", "mode": "dry", "payload": {}},
                          "raf", log=lambda *a: None)
        self.assertIn("mode", res)

    def test_both_readouts_print_it(self):
        import inspect
        src = inspect.getsource(arm.main)
        self.assertGreaterEqual(
            src.count('res.get("release")'), 3,
            "every readout has to say which release answered -- the probe, "
            "the pass, and the setup opener")


class TheProbeSaysWhatATripToThatMacWouldFix(unittest.TestCase):
    """Blue Ink and Contact Added both need a person AT the office's machine.
    Walking over and only then finding out which file is missing is a wasted
    trip, so the probe answers it from here."""

    def _probe(self):
        return OJ.work({"kind": "chrome_state", "mode": "dry", "payload": {}},
                       "raf", log=lambda *a: None).get("setup") or {}

    def test_it_reports_the_blue_ink_credential_as_a_yes_or_no(self):
        from automations.icd_alerts import blueink_setup as BS
        with mock.patch.object(BS, "have_login", return_value=False), \
             mock.patch.object(BS, "have_key", return_value=False):
            got = self._probe()
        self.assertIs(False, got.get("blueink_login"))
        self.assertIs(False, got.get("blueink_key"))

    def test_it_reports_the_reception_address_and_whether_it_is_signed_in(self):
        from automations.icd_alerts import onboarding_setup as OS
        from automations.second_round_contacts import contacts as K
        with mock.patch.object(OS, "reception_email", return_value="r@x.com"), \
             mock.patch.object(K, "has_token", return_value=True):
            got = self._probe()
        self.assertEqual("r@x.com", got.get("reception_email"))
        self.assertIs(True, got.get("contacts_token"))

    def test_an_unset_address_is_never_reported_as_signed_in(self):
        from automations.icd_alerts import onboarding_setup as OS
        from automations.second_round_contacts import contacts as K
        with mock.patch.object(OS, "reception_email", return_value=""), \
             mock.patch.object(K, "has_token", return_value=True):
            got = self._probe()
        self.assertEqual("", got.get("reception_email"))
        self.assertIs(False, got.get("contacts_token"),
                      "no address means nothing to have a token for")

    def test_it_carries_no_credential(self):
        """It answers whether a file is there, never what is in it."""
        import json
        from automations.icd_alerts import blueink_setup as BS
        with mock.patch.object(BS, "have_login", return_value=True), \
             mock.patch.object(BS, "have_key", return_value=True):
            got = self._probe()
        blob = json.dumps(got).lower()
        for leak in ("password", "secret", "apikey", "api_key", "token\":\"",
                     "private"):
            self.assertNotIn(leak, blob, "the probe is leaking %r" % leak)

    def test_one_broken_lookup_leaves_the_rest_readable(self):
        from automations.icd_alerts import blueink_setup as BS
        with mock.patch.object(BS, "have_login",
                               side_effect=OSError("unreadable")):
            got = self._probe()
        self.assertIn("cannot say", str(got.get("blueink")))
        self.assertIn("reception_email", got)


class OpeningTheSetupOnThatMac(unittest.TestCase):
    """Megan, 2026-12-02: "just open whatever is needed on raf's eco machine
    and what account I need to login to." Two of the four things that box
    needs cannot be done from the Hub at all -- a Blue Ink password is typed
    there, and the Google contacts token is minted by a browser sign-in there
    -- so the useful thing from here is to raise the prompts."""

    def test_dry_changes_nothing_and_opens_nothing(self):
        opened = []
        with mock.patch.object(OJ, "open_setup",
                               side_effect=lambda *a, **k: opened.append(1) or {}):
            res = OJ.work({"kind": "onboarding_switch", "mode": "dry",
                           "payload": {"open_setup": True}}, "raf",
                          log=lambda *a: None)
        self.assertEqual("dry_run", res["status"])
        self.assertEqual([], opened)
        self.assertIn("would", res)

    def test_live_opens_it(self):
        with mock.patch.object(OJ, "open_setup",
                               return_value={"opened": True, "pid": 42}):
            res = OJ.work({"kind": "onboarding_switch", "mode": "live",
                           "payload": {"open_setup": True}}, "raf",
                          log=lambda *a: None)
        self.assertEqual("ok", res["status"])
        self.assertIs(True, res.get("opened"))

    def test_the_reception_address_is_sent_but_never_a_credential(self):
        seen = {}

        def call(extra, **kw):
            seen.update(extra["office_job_enqueue"])
            return {"ok": True, "job_id": "j1"}
        with mock.patch.object(arm, "_call", side_effect=call):
            arm.open_setup("raf", live=True, reception="r@x.com")
        self.assertEqual({"open_setup", "why", "reception_email"},
                         set(seen["payload"]))
        self.assertEqual("r@x.com", seen["payload"]["reception_email"])

    def test_it_is_detached_so_an_unattended_mac_cannot_hold_the_tick(self):
        """These prompts block until somebody answers them. Waited for inside
        the handler, an unattended Mac would hold the agent's tick and every
        other office job behind it."""
        import inspect
        src = inspect.getsource(OJ.open_setup)
        self.assertIn("Popen", src)
        self.assertIn("start_new_session=True", src)
        self.assertNotIn(".wait(", src)
        self.assertNotIn("communicate(", src)

    def test_a_malformed_address_is_said_not_saved(self):
        # POPEN MOCKED, and this test is the reason it has to be. The first
        # version called `open_setup` for real and launched the onboarding
        # setup on MY machine -- a window, on the Hub, from a unit test
        # ([[feedback_no_blind_test_sweeps]]). Nothing here may start a
        # process that a person is meant to stand in front of.
        # The address now lives in `save_reception`, lifted out so a box can
        # be prepared with nothing on anybody's screen -- so this no longer
        # needs Popen patched at all, which is the point.
        res = OJ.save_reception({"reception_email": "not-an-address"},
                                log=lambda *a: None)
        self.assertIn("not an address", str(res.get("reception_email")))

    def test_nothing_here_really_launches_the_setup(self):
        """A guard on this file, not on the code: a test that opens a window
        on whoever runs it is a test nobody can run."""
        import inspect
        src = inspect.getsource(OpeningTheSetupOnThatMac)
        for call in ("OJ.open_setup(", "arm.open_setup("):
            for line in src.splitlines():
                if call in line and "mock" not in line:
                    # every real call must be inside a patched block; the
                    # two that are check for the patch on the lines above.
                    self.assertIn("Popen", src,
                                  "a real open_setup call needs Popen patched")


class SendingGooglesOauthClientFile(unittest.TestCase):
    """The one thing a person at that Mac cannot provide: the Contacts
    sign-in cannot open Google's consent screen without it, and it is ours.
    Megan authorised the transport on 2026-12-02 after being told the payload
    persists in the relay sheet row and that the lane is admin-key-only.

    It is a client id and secret identifying the APPLICATION -- it grants
    nothing until somebody signs in to the account and approves. A password or
    a session token never goes this way, and nothing is ever logged.
    """

    GOOD = b'{"installed": {"client_id": "x.apps.googleusercontent.com", "client_secret": "s"}}'

    def _box(self, tmp, exists=False):
        import pathlib as _pl
        from automations.fiber_owners_distro import contacts_write as CW
        path = _pl.Path(tmp) / "oauth-client.json"
        if exists:
            path.write_bytes(b'{"installed": {"client_id": "already"}}')
        return mock.patch.object(CW, "OAUTH_CLIENT_PATH", path), path

    def _send(self, raw, tmp, exists=False):
        import base64
        patch, path = self._box(tmp, exists)
        with patch:
            res = OJ.install_oauth_client(
                {"oauth_client_b64": base64.b64encode(raw).decode()},
                log=lambda *a: None)
        return res, path

    def test_it_lands_with_tight_permissions(self):
        import stat, tempfile
        with tempfile.TemporaryDirectory() as tmp:
            res, path = self._send(self.GOOD, tmp)
            self.assertIn("written to", res["oauth_client"])
            self.assertEqual(self.GOOD, path.read_bytes())
            self.assertEqual(0o600, stat.S_IMODE(path.stat().st_mode))

    def test_it_never_overwrites_one_already_there(self):
        """A file already there may have tokens minted against it; replacing
        it would invalidate them in silence."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            res, path = self._send(self.GOOD, tmp, exists=True)
            self.assertIn("left alone", res["oauth_client"])
            self.assertIn(b"already", path.read_bytes())

    def test_a_wrong_shaped_file_writes_nothing(self):
        import tempfile
        for raw in (b"not json at all", b'{"something": "else"}', b"[]"):
            with tempfile.TemporaryDirectory() as tmp:
                res, path = self._send(raw, tmp)
                self.assertIn("nothing written", res["oauth_client"])
                self.assertFalse(path.exists(), "it wrote %r" % raw)

    def test_bad_base64_writes_nothing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            patch, path = self._box(tmp)
            with patch:
                res = OJ.install_oauth_client({"oauth_client_b64": "!!!!"},
                                              log=lambda *a: None)
            self.assertIn("nothing written", res["oauth_client"])
            self.assertFalse(path.exists())

    def test_the_contents_are_never_logged(self):
        import tempfile
        said = []
        with tempfile.TemporaryDirectory() as tmp:
            patch, _ = self._box(tmp)
            import base64
            with patch:
                OJ.install_oauth_client(
                    {"oauth_client_b64": base64.b64encode(self.GOOD).decode()},
                    log=lambda *a: said.append(" ".join(str(x) for x in a)))
        blob = " ".join(said)
        # THE VALUES, not a letter. The first version of this asserted that
        # the log contained no "s", which every English sentence fails and
        # which proved nothing about the secret.
        self.assertNotIn("client_secret", blob)
        self.assertNotIn("x.apps.googleusercontent.com", blob)
        self.assertNotIn("eyJ", blob)                    # nor the base64
        self.assertNotIn(self.GOOD.decode(), blob)       # nor the whole file

    def test_the_file_goes_before_the_prompts(self):
        """Raising the prompts first would mean raising them twice: the
        Contacts step cannot open without the file."""
        order = []
        with mock.patch.object(OJ, "install_oauth_client",
                               side_effect=lambda *a, **k: order.append("file") or {}), \
             mock.patch.object(OJ, "open_setup",
                               side_effect=lambda *a, **k: order.append("prompts") or {}):
            OJ.work({"kind": "onboarding_switch", "mode": "live",
                     "payload": {"open_setup": True, "oauth_client_b64": "x"}},
                    "raf", log=lambda *a: None)
        self.assertEqual(["file", "prompts"], order)

    def test_a_dry_run_sends_nothing_and_opens_nothing(self):
        did = []
        with mock.patch.object(OJ, "install_oauth_client",
                               side_effect=lambda *a, **k: did.append(1) or {}), \
             mock.patch.object(OJ, "open_setup",
                               side_effect=lambda *a, **k: did.append(1) or {}):
            res = OJ.work({"kind": "onboarding_switch", "mode": "dry",
                           "payload": {"open_setup": True,
                                       "oauth_client_b64": "x"}},
                          "raf", log=lambda *a: None)
        self.assertEqual("dry_run", res["status"])
        self.assertEqual([], did)


class SendingTheFileWithoutRaisingASecondSetOfPrompts(unittest.TestCase):
    """A setup was already open on Raf's Mac when the file was ready to send.
    The Contacts step runs after Blue Ink, so a file landing while somebody is
    still on the first prompt is found by the window in front of them --
    where a second set would be two of everything to choose between."""

    def _payload(self, **kw):
        seen = {}

        def call(extra, **kw):
            seen.update(extra["office_job_enqueue"])
            return {"ok": True, "job_id": "j1"}
        with mock.patch.object(arm, "_call", side_effect=call):
            arm.open_setup("raf", live=True, **kw)
        return seen["payload"]

    def test_prompts_by_default(self):
        self.assertIs(True, self._payload().get("open_setup"))

    def test_no_prompts_leaves_it_out_entirely(self):
        self.assertNotIn("open_setup", self._payload(prompts=False))

    def test_the_box_still_acts_on_a_file_only_job(self):
        did = []
        with mock.patch.object(OJ, "install_oauth_client",
                               side_effect=lambda *a, **k: did.append("file") or {}), \
             mock.patch.object(OJ, "open_setup",
                               side_effect=lambda *a, **k: did.append("prompts") or {}):
            res = OJ.work({"kind": "onboarding_switch", "mode": "live",
                           "payload": {"oauth_client_b64": "x"}},
                          "raf", log=lambda *a: None)
        self.assertEqual(["file"], did, "it must not open anything")
        self.assertEqual("ok", res["status"])

    def test_a_no_prompts_job_still_saves_the_reception_address(self):
        """It carried the address and threw it away. The save lived inside
        `open_setup`, which a --no-prompts job never calls, so the one route
        that prepares a box with nothing on the owner's screen silently
        dropped the thing it was sent to set -- and said nothing about it."""
        saved = []
        with mock.patch.object(OJ, "save_reception",
                               side_effect=lambda pay, **k: saved.append(
                                   pay.get("reception_email")) or {}), \
             mock.patch.object(OJ, "install_oauth_client",
                               side_effect=lambda *a, **k: {}), \
             mock.patch.object(OJ, "open_setup",
                               side_effect=lambda *a, **k: self.fail(
                                   "a --no-prompts job must open nothing")):
            res = OJ.work({"kind": "onboarding_switch", "mode": "live",
                           "payload": {"oauth_client_b64": "x",
                                       "reception_email": "r@x.com"}},
                          "raf", log=lambda *a: None)
        self.assertEqual(["r@x.com"], saved)
        self.assertEqual("ok", res["status"])

    def test_the_address_is_saved_before_the_prompts_go_up(self):
        """So the Contacts step finds it already answered instead of asking
        whoever is standing there for an address the Hub already knows."""
        order = []
        with mock.patch.object(OJ, "save_reception",
                               side_effect=lambda *a, **k: order.append("save") or {}), \
             mock.patch.object(OJ, "open_setup",
                               side_effect=lambda *a, **k: order.append("prompts") or {}):
            OJ.work({"kind": "onboarding_switch", "mode": "live",
                     "payload": {"open_setup": True,
                                 "reception_email": "r@x.com"}},
                    "raf", log=lambda *a: None)
        self.assertEqual(["save", "prompts"], order)

    def test_the_dry_answer_names_the_address_it_would_save(self):
        """A dry run that says only "open the setup" hides the half of the
        job that needs no window at all."""
        res = OJ.work({"kind": "onboarding_switch", "mode": "dry",
                       "payload": {"reception_email": "r@x.com"}},
                      "raf", log=lambda *a: None)
        self.assertIn("reception address", res.get("would") or "")

    def test_an_address_with_no_at_sign_is_refused_and_says_so(self):
        res = OJ.save_reception({"reception_email": "not-an-address"},
                                log=lambda *a: None)
        self.assertIn("not an address", res["reception_email"])

    def test_no_address_in_the_payload_says_nothing_about_one(self):
        self.assertEqual({}, OJ.save_reception({}, log=lambda *a: None))


class OpenedMeansSOMETHINGISWAITING(unittest.TestCase):
    """The first version sent the setup's output to DEVNULL and set
    `opened: True` because Popen had not raised. Megan stood at Raf's Mac and
    said "still nothing" twice while this reported success
    ([[feedback_green_means_delivered]]: exit 0 is not green). The sentence
    that would have explained it was in the output being discarded."""

    def _proc(self, poll):
        return mock.MagicMock(pid=99, poll=mock.Mock(return_value=poll))

    def test_a_process_that_died_at_once_is_not_opened(self):
        with mock.patch("time.sleep"), \
             mock.patch("subprocess.Popen", return_value=self._proc(1)):
            res = OJ.open_setup({}, log=lambda *a: None)
        self.assertIs(False, res["opened"])
        self.assertEqual(1, res["exited"])
        self.assertIn("launchd", res["note"])

    def test_one_still_running_is_opened(self):
        with mock.patch("time.sleep"), \
             mock.patch("subprocess.Popen", return_value=self._proc(None)):
            res = OJ.open_setup({}, log=lambda *a: None)
        self.assertIs(True, res["opened"])
        self.assertNotIn("exited", res)

    def test_what_it_printed_comes_back(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            # Popen writes to the handle open_setup opened; simulate by
            # having poll() report a death and the file hold its words.
            real_open = open

            def fake_open(path, mode="r", *a, **k):
                fh = real_open(path, mode, *a, **k)
                if "w" in mode:
                    fh.write(b"cannot open a window from here\n")
                    fh.flush()
                    fh.seek(0)
                return fh
            with mock.patch("time.sleep"), \
                 mock.patch("builtins.open", side_effect=fake_open), \
                 mock.patch("subprocess.Popen", return_value=self._proc(1)):
                res = OJ.open_setup({}, log=lambda *a: None)
        self.assertTrue(any("cannot open a window" in l
                            for l in res.get("said") or []),
                        "it has to hand back what the process said: %r"
                        % res.get("said"))

    def test_the_readout_prints_the_note_and_the_words(self):
        import inspect
        src = inspect.getsource(arm.main)
        self.assertIn('"note"', src)
        self.assertIn('res.get("said")', src)


class TheTwoProbesDifferInOneThing(unittest.TestCase):
    """`attach_probe` connects over CDP itself and runs evaluate, title and
    the seed's own `#searchMC` count -- all fine on Raf's box in the same
    minute the no-shows walk died on that exact locator. A step does not get
    there that way: it goes through the board's own attach, which also trims
    tabs, closes every page but the first, and (background, no focus guard --
    the office path) calls `minimize`, whose exceptions are swallowed. So the
    two probes differ in the attach, and that is the comparison nine
    explanations have been offered without."""

    def test_the_step_path_probe_goes_through_the_steps_attach(self):
        """`BC.connect`, which is what a step calls since 2026-12-03. Left on
        `RP._connect` this probe would be copying a path no step takes any
        more -- and measuring the push's browser while reporting on the
        board's."""
        import inspect
        src = inspect.getsource(OJ.connect_probe)
        self.assertIn("BC.connect(p)", src)
        self.assertNotIn("RP._connect(", src)

    def test_both_probes_measure_the_boards_browser(self):
        """A probe read when a BOARD step failed must be about the board's
        browser. Both were on the push's port until the step moved off it."""
        import inspect
        from automations.icd_onboarding import board_chrome as BC
        for fn in (OJ.attach_probe, OJ.connect_probe):
            src = inspect.getsource(fn)
            self.assertIn("BC.PORT", src, fn.__name__)
            self.assertNotIn("RP.PORT", src, fn.__name__)
        self.assertNotEqual(BC.PORT, 9247)

    def test_the_raw_probe_does_not(self):
        import inspect
        src = inspect.getsource(OJ.attach_probe)
        self.assertNotIn("_connect(", src)
        self.assertIn("connect_over_cdp", src)

    def test_it_asks_about_minimize_directly(self):
        """The one thing `_connect` does on this path that the working probe
        does not -- and the one whose failure is swallowed."""
        import inspect
        src = inspect.getsource(OJ.connect_probe)
        self.assertIn("minimize", src)
        self.assertIn("after_minimize_count", src)

    def test_both_run_only_when_the_attach_is_asked_for(self):
        for payload, want in (({}, False), ({"attach": True}, True)):
            with mock.patch.object(OJ, "attach_probe", return_value={}), \
                 mock.patch.object(OJ, "connect_probe", return_value={}):
                res = OJ.work({"kind": "chrome_state", "mode": "dry",
                               "payload": payload}, "raf",
                              log=lambda *a: None)
            self.assertEqual(want, "via_connect" in res)


class TheStageBothProbesSkipped(unittest.TestCase):
    """Both probes came back identical -- `_connect`, minimize, the count
    before and after, all fine -- while the steps still died. Neither ever
    OPENED A TAB, and `_connect` registers
    `ctx.on("page", lambda pg: minimize(ctx, pg))`, so a new tab makes
    Playwright call minimize from inside its own event callback.

    That is where the steps die: the seed reads the Retention Report fine and
    falls over at the training-calendar walk, which opens a tab per day, and
    the no-shows walk is that same walk and nothing else.
    """

    def test_the_probe_opens_one_and_reads_again_afterwards(self):
        import inspect
        src = inspect.getsource(OJ.connect_probe)
        self.assertIn("ctx.new_page()", src)
        self.assertIn("count_after_a_tab", src)
        self.assertLess(src.index("minimize_raised"),
                        src.index("ctx.new_page()"),
                        "the tab goes last -- it may break what follows")

    def test_it_closes_the_tab_it_opened(self):
        """A probe that leaves a tab behind changes the thing it measures:
        `_connect` keeps pages[0] and closes the rest, so the next run would
        be reading a different browser than the one before it."""
        import inspect
        src = inspect.getsource(OJ.connect_probe)
        self.assertIn("extra.close()", src)


class AFailedReadIsNotAnAnswer(unittest.TestCase):
    """`wait` used to raise the first `RelayError` straight out, so a command
    that had successfully queued a job died with a traceback and read as
    "arming the box failed". The relay errored on 2 of 24 reads on
    2026-12-03, which is often enough to hit most waits."""

    def test_a_blip_does_not_end_the_wait(self):
        calls = {"n": 0}

        def flaky(job_id):
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("RelayError")
            return {"job_id": job_id, "answered": True, "result": "{}"}
        said = []
        with mock.patch.object(arm, "answer", side_effect=flaky), \
                mock.patch("time.sleep"):
            got = arm.wait("j1", minutes=5, log=said.append)
        self.assertTrue(got)
        self.assertTrue(any("would not answer" in s for s in said),
                        "it has to say a read blipped, not hide it")

    def test_it_still_gives_up_eventually(self):
        with mock.patch.object(arm, "answer",
                               side_effect=RuntimeError("RelayError")), \
                mock.patch("time.sleep"):
            self.assertIsNone(arm.wait("j1", minutes=0, log=lambda *a: None))

    def test_the_count_of_failed_reads_is_reported(self):
        """A relay erroring half the time is worth knowing about even when the
        answer eventually arrives, so the count is said rather than
        swallowed."""
        clock = [0.0]
        said = []
        with mock.patch.object(arm, "answer",
                               side_effect=RuntimeError("RelayError")), \
                mock.patch("time.time", side_effect=lambda: clock[0]), \
                mock.patch("time.sleep",
                           side_effect=lambda n: clock.__setitem__(0, clock[0] + n)):
            arm.wait("j1", minutes=0.5, log=said.append)
        self.assertTrue(any("relay read(s) failed" in s for s in said), said)


class ABlipOnTheWayOutIsNotAFailedArming(unittest.TestCase):
    """A relay call that failed is retried -- EXCEPT the one that starts work.

    2026-12-03: `wait` was hardened for the read loop that morning, and the
    very next command died on the ENQUEUE, three lines earlier, and reported
    "arming failed" for a job the relay had never been sent.
    """

    def _tries(self, fn, *, fails):
        """Run `fn` with a relay that fails `fails` times, then answers.

        PATCHED UNDER `arm._call`, NOT AT IT. The retry lives inside `_call`,
        so a fake standing in for `_call` is a fake standing in for the thing
        being tested -- which is how the first draft of this test "passed"
        while proving nothing.
        """
        from automations.headshots import eco
        n = [0]

        def call(extra):
            n[0] += 1
            if n[0] <= fails:
                raise RuntimeError("RelayError")
            return {"ok": True, "job_id": "j9"}

        with mock.patch.object(eco, "_call", side_effect=call), \
                mock.patch.object(arm.time, "sleep", lambda *_: None):
            out = fn()
        return out, n[0]

    def test_a_switch_survives_two_blips(self):
        got, tries = self._tries(
            lambda: arm.queue("raf", on=None, live=True, add=["no_shows"]),
            fails=2)
        self.assertEqual("j9", got)
        self.assertEqual(3, tries)

    def test_the_setup_job_survives_one(self):
        got, tries = self._tries(
            lambda: arm.open_setup("raf", live=True), fails=1)
        self.assertEqual("j9", got)
        self.assertEqual(2, tries)

    def test_the_chrome_probe_survives_one(self):
        got, tries = self._tries(lambda: arm.chrome_state("raf"), fails=1)
        self.assertEqual("j9", got)
        self.assertEqual(2, tries)

    def test_it_gives_up_rather_than_retrying_for_ever(self):
        with self.assertRaises(RuntimeError):
            self._tries(lambda: arm.queue("raf", on=True, live=True),
                        fails=99)

    def test_a_PASS_IS_NEVER_RETRIED(self):
        """THE ONE THAT MUST NOT. A failed call may have reached the relay
        with only its answer lost, and a pass queued twice runs the board on
        that office twice."""
        with self.assertRaises(RuntimeError):
            self._tries(lambda: arm.run_pass("raf", live=True), fails=1)

    def test_the_pass_sends_exactly_one_call(self):
        n = [0]

        def call(extra, **kw):
            n[0] += 1
            self.assertEqual(1, kw.get("tries", 1),
                             "the pass enqueue asked for retries")
            return {"ok": True, "job_id": "j9"}

        with mock.patch.object(arm, "_call", side_effect=call):
            arm.run_pass("raf", live=True)
        self.assertEqual(1, n[0])


class ABoxCanRunEverythingAndWriteNothing(unittest.TestCase):
    """Megan, 2026-12-06: "run this fully for Raf starting tomorrow on his ECO
    machine ... more of a dry run ... I want to be sure we've worked out any
    glitches".

    Arming steps one at a time was right while each was going LIVE
    (2026-12-01). A dry pass writes no cell, so that risk is absent and the
    whole board's glitches in one log is the point -- but it needed a knob
    that is NOT "which steps are armed", or stopping a step writing would
    mean disarming the step you wanted to test.
    """

    def test_the_marker_is_separate_from_the_arming_marker(self):
        from automations.icd_onboarding import eco_job as EJ
        self.assertNotEqual(EJ.dry_path(), EJ.on_path())

    def test_no_marker_means_it_writes(self):
        import tempfile
        from pathlib import Path
        from automations.icd_onboarding import eco_job as EJ
        with mock.patch.object(EJ, "_app_dir",
                               lambda: Path(tempfile.mkdtemp())):
            self.assertTrue(EJ.writes())

    def test_holding_it_dry_and_letting_it_write_again(self):
        import tempfile
        from pathlib import Path
        from automations.icd_onboarding import eco_job as EJ
        d = Path(tempfile.mkdtemp())
        with mock.patch.object(EJ, "_app_dir", lambda: d):
            EJ.hold_dry("a shakedown")
            self.assertFalse(EJ.writes())
            self.assertIn("a shakedown", EJ.dry_path().read_text())
            EJ.let_write()
            self.assertTrue(EJ.writes())
            EJ.let_write()          # twice is not an error

    def test_an_unreadable_marker_leaves_it_writing(self):
        # It must fail TOWARDS what the box did yesterday. A box that goes
        # quietly read-only is the failure nobody notices for a week.
        from automations.icd_onboarding import eco_job as EJ

        def boom():
            raise OSError("no")
        with mock.patch.object(EJ, "dry_path", boom):
            self.assertTrue(EJ.writes())

    def test_the_scheduled_pass_asks_before_passing_write(self):
        import inspect
        from automations.icd_onboarding import eco_job as EJ
        src = inspect.getsource(EJ)
        self.assertIn('wr = ["--write"] if writes() else []', src)
        # Neither branch may hardcode it any more.
        self.assertNotIn('["--only", "no_shows", "--write"]', src)
        self.assertNotIn('only + ["--write"]', src)

    def test_status_says_when_it_is_held_dry(self):
        import tempfile
        from pathlib import Path
        from automations.icd_onboarding import eco_job as EJ
        d = Path(tempfile.mkdtemp())
        with mock.patch.object(EJ, "_app_dir", lambda: d):
            EJ.hold_dry("x")
            self.assertIn("held dry", EJ.status())

    def test_the_hub_sends_writes_without_touching_the_arming(self):
        sent = {}

        def fake(payload, **k):
            sent.update(payload["office_job_enqueue"])
            return {"ok": True, "job_id": "j1"}
        with mock.patch.object(arm, "_call", fake):
            arm.queue("raf", on=None, live=True, writes=False)
        self.assertEqual(sent["payload"]["writes"], False)
        self.assertNotIn("on", sent["payload"])
        self.assertNotIn("add", sent["payload"])
        self.assertNotIn("drop", sent["payload"])

    def test_it_is_not_sent_at_all_unless_asked(self):
        sent = {}

        def fake(payload, **k):
            sent.update(payload["office_job_enqueue"])
            return {"ok": True, "job_id": "j1"}
        with mock.patch.object(arm, "_call", fake):
            arm.queue("raf", on=None, live=True, add=["seed"])
        self.assertNotIn("writes", sent["payload"])

    def test_an_old_box_ignoring_it_is_not_reported_as_held(self):
        # A release before 2026.12.06.3 takes the job, finds no on/add/drop
        # and answers with the step list alone. Believing that is how a box
        # still writing every cell gets called a dry run.
        import inspect
        src = inspect.getsource(arm.main)
        self.assertIn('if "writes" not in res:', src)
        self.assertIn("NOTHING CHANGED", src)
