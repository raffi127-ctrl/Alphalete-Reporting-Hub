"""A hung BG Check Sync run must end itself, not block every run after it.

12/16 1 PM: the run hung after a Sheets "too many requests" wait and was still
alive at noon on 12/17. launchd never starts a job that is still running, so
the 4 PM run and every 12/17 run silently never happened.

    python -m unittest automations.bg_check_sync.test_launcher_time_cap
"""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WRAPPER = REPO / "deploy" / "bg_check_sync.sh"


class LauncherTimeCap(unittest.TestCase):
    def _fake_repo(self, body: str) -> Path:
        """A throwaway copy of the launcher whose 'python' is a stub."""
        root = Path(tempfile.mkdtemp())
        (root / "deploy").mkdir()
        (root / "deploy" / "bg_check_sync.sh").write_text(WRAPPER.read_text())
        venv = root / ".venv" / "bin"
        venv.mkdir(parents=True)
        py = venv / "python"
        py.write_text("#!/bin/bash\n" + body + "\n")
        py.chmod(0o755)
        return root

    def _run(self, root: Path, cap: str):
        env = dict(os.environ, BG_SYNC_MAX_S=cap)
        t0 = time.time()
        subprocess.run(["bash", str(root / "deploy" / "bg_check_sync.sh"), "--dry-run"],
                       env=env, timeout=30, capture_output=True)
        log = next((root / "output" / "logs").glob("bg-check-sync-*.log")).read_text()
        return time.time() - t0, log

    def test_a_hung_run_is_ended_at_the_cap(self):
        took, log = self._run(self._fake_repo("sleep 60"), "2")
        self.assertLess(took, 20)
        self.assertIn("ENDED at the 2s cap", log)

    def test_a_normal_run_is_untouched(self):
        took, log = self._run(self._fake_repo('echo "ran $*"'), "20")
        self.assertIn("ran -m automations.bg_check_sync.run --dry-run", log)
        self.assertIn("finished exit=0", log)
        self.assertNotIn("cap", log.split("finished")[0].split("starting")[-1])


if __name__ == "__main__":
    unittest.main()
