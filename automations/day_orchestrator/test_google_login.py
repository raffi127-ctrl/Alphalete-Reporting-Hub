"""google_login -- fake Google, fake homes, no network, no SSH.

    python -m unittest automations.day_orchestrator.test_google_login
"""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from automations.day_orchestrator import google_login as GL
from automations.day_orchestrator import peer_rescue as PR


def alive(tok):
    return tok["refresh_token"].startswith("good")


def tok(v):
    return {"refresh_token": v, "client_id": "c", "client_secret": "s"}


class Install(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.c = Path(self.d.name)

    def tearDown(self):
        self.d.cleanup()

    def put(self, name, v):
        (self.c / name).write_text(json.dumps(tok(v)))

    def got(self, name):
        return json.loads((self.c / name).read_text())["refresh_token"]

    def test_dead_and_missing_are_replaced_and_the_old_one_kept(self):
        self.put("oauth-token.json", "bad-old")
        ok, msg = GL.install({"oauth-token.json": tok("good-1"),
                              "drive-token.json": tok("good-2")}, self.c, alive)
        self.assertTrue(ok, msg)
        self.assertEqual(self.got("oauth-token.json"), "good-1")
        self.assertEqual(self.got("drive-token.json"), "good-2")
        self.assertEqual((self.c / "oauth-token.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(list(self.c.glob("oauth-token.json.dead-*"))), 1)
        self.assertNotIn("good-1", msg)

    def test_a_working_login_is_never_replaced(self):
        self.put("oauth-token.json", "good-raf")
        ok, _ = GL.install({"oauth-token.json": tok("good-new")}, self.c, alive)
        self.assertTrue(ok)
        self.assertEqual(self.got("oauth-token.json"), "good-raf")

    def test_a_dead_new_login_is_not_installed(self):
        self.put("oauth-token.json", "bad-old")
        ok, _ = GL.install({"oauth-token.json": tok("bad-new")}, self.c, alive)
        self.assertFalse(ok)
        self.assertEqual(self.got("oauth-token.json"), "bad-old")

    def test_no_answer_from_google_changes_nothing(self):
        self.put("oauth-token.json", "bad-old")

        def down(_):
            raise RuntimeError("503")
        ok, _ = GL.install({"oauth-token.json": tok("good-1")}, self.c, down)
        self.assertFalse(ok)
        self.assertEqual(self.got("oauth-token.json"), "bad-old")

    def test_any_other_file_is_refused(self):
        for n in ("../../.ssh/authorized_keys", "slack-user-token"):
            ok, msg = GL.install({n: tok("good")}, self.c, alive)
            self.assertFalse(ok)
            self.assertIn("refused", msg)
        self.assertEqual(list(self.c.iterdir()), [])


class Lock(unittest.TestCase):
    def test_round_trip_and_unreadable_in_between(self):
        with tempfile.TemporaryDirectory() as d:
            k, other = Path(d) / "a.pem", Path(d) / "b.pem"
            b = {"oauth-token.json": tok("good-secret" * 90)}
            self.assertLess(len(GL.pubkey(k)), 480)   # fits a queue result
            blob = GL.lock(b, GL.pubkey(k))
            GL.pubkey(other)
            self.assertEqual(GL.unlock(blob, k), b)
            self.assertNotIn("good-secret", blob)
            self.assertEqual(k.stat().st_mode & 0o777, 0o600)
            with self.assertRaises(Exception):
                GL.unlock(blob, other)


class Passing(unittest.TestCase):
    def test_bundle_goes_on_stdin_with_the_peer_key(self):
        calls, saved = [], PR._ssh
        PR._ssh = lambda u, h, remote, **k: (calls.append((remote, k)) or
                                             (0, "x: replaced\n" + GL.DONE))
        try:
            ok, _ = PR.google_login("Lucy 3", GL.INSTALL_VERB, "SECRET")
            bad, _ = PR.google_login("Lucy 3", "bash", "SECRET")
        finally:
            PR._ssh = saved
        self.assertTrue(ok)
        self.assertFalse(bad)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0], GL.INSTALL_VERB)
        self.assertEqual(calls[0][1]["stdin"], "SECRET")
        self.assertTrue(calls[0][1]["peer_key"])

    def test_remote_script_refuses_other_files(self):
        """The real script end to end, in a fake home."""
        root = Path(PR.REPO_ROOT)
        if not (root / ".venv/bin/python").exists():
            self.skipTest("no .venv here")
        with tempfile.TemporaryDirectory() as home:
            r = subprocess.run(["/bin/bash", str(root / PR.REMOTE_SCRIPT)],
                               env=dict(os.environ, HOME=home,
                                        SSH_ORIGINAL_COMMAND="google-login"),
                               input=json.dumps({"evil": tok("good")}),
                               capture_output=True, text=True, timeout=60)
            self.assertIn("refused", r.stdout)
            self.assertIn(GL.FAILED, r.stdout)

    def test_registered_fast_and_blanked(self):
        from automations.day_orchestrator import mini_control as mc
        self.assertIn("google_login", mc.ACTIONS)
        self.assertIn("google_login", mc.SECRET_ACTIONS)
        self.assertTrue(mc._lane_owns("google_login", mc.LANE_READ))


if __name__ == "__main__":
    unittest.main()
