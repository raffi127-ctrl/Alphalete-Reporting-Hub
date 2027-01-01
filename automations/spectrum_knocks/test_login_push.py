"""Moving the Spectrum login to another Lucy must carry ONLY that login.

python -m unittest automations.spectrum_knocks.test_login_push
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.day_orchestrator import mini_control as M


class SpectrumLoginPush(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.file = self.root / "ownerville-creds.json"
        p = mock.patch.object(M, "REPO_ROOT", self.root)
        p.start()
        self.addCleanup(p.stop)

    def test_push_then_set_keeps_the_other_logins(self):
        self.file.write_text(json.dumps({
            "ownerville_username": "lucy4", "ownerville_password": "x4",
            "spectrum_username": "sp", "spectrum_password": "pw"}))
        sent = []
        with mock.patch.object(M, "enqueue",
                               lambda a, args, **k: sent.append((a, args, k))), \
                mock.patch.object(M, "_this_box", return_value="Lucy 4"):
            ok, msg = M._action_push_cred_file("spectrum-creds Lucy 1")
        self.assertTrue(ok, msg)
        action, args, kw = sent[0]
        self.assertEqual((action, kw["machine"]), ("set_cred_file", "Lucy 1"))
        self.assertNotIn("ownerville", args)
        self.file.write_text(json.dumps({
            "ownerville_username": "lucy1", "ownerville_password": "x1"}))
        ok, msg = M._action_set_cred_file(args)
        self.assertTrue(ok, msg)
        self.assertEqual(json.loads(self.file.read_text()), {
            "ownerville_username": "lucy1", "ownerville_password": "x1",
            "spectrum_username": "sp", "spectrum_password": "pw"})


if __name__ == "__main__":
    unittest.main()
