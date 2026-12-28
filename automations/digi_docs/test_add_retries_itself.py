"""A crashed 10:30 add starts itself again instead of waiting in the queue.

Runs the real wrapper against a fake python, so nothing is added or sent.
Run: python -m unittest automations.digi_docs.test_add_retries_itself
"""
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FAKE = """#!/bin/bash
case "$*" in
  *"-m automations.digi_docs.run"*)
    echo "$*" >> calls.txt
    n=$(wc -l < calls.txt)
    [ "$n" -ge "$(cat good_on.txt)" ] && exit 0
    exit 1 ;;
esac
exit 0
"""


@unittest.skipIf(os.name == "nt", "bash wrapper, Mac only")
class AddRetries(unittest.TestCase):
    def _run(self, *args, good_on):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "deploy").mkdir()
            shutil.copy(ROOT / "deploy" / "digi_docs.sh", d / "deploy")
            py = d / ".venv" / "bin" / "python"
            py.parent.mkdir(parents=True)
            py.write_text(FAKE)
            py.chmod(py.stat().st_mode | stat.S_IEXEC)
            (d / "good_on.txt").write_text(str(good_on))
            subprocess.run(["bash", str(d / "deploy" / "digi_docs.sh"), *args],
                           check=True, timeout=30,
                           env={**os.environ, "DIGI_ADD_RETRY_WAIT": "0"})
            calls = (d / "calls.txt").read_text().splitlines()
            log = next((d / "output" / "logs").glob("digi-docs-2*.log"))
            return calls, log.read_text()

    def test_a_good_add_runs_once(self):
        calls, _ = self._run("--add", good_on=1)
        self.assertEqual(len(calls), 1)

    def test_a_crashed_add_runs_again_the_same_way(self):
        calls, log = self._run("--add", good_on=2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertIn("--add-only --today --live", calls[1])
        self.assertIn("finished exit=0", log)

    def test_it_gives_up_after_three(self):
        calls, log = self._run("--add", good_on=99)
        self.assertEqual(len(calls), 3)
        self.assertIn("finished exit=1", log)

    def test_a_dry_run_is_not_repeated(self):
        calls, _ = self._run("--add", "--dry-run", good_on=99)
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
