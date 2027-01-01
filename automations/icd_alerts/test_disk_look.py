"""Looks, never touches: python -m unittest automations.icd_alerts.test_disk_look"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.icd_alerts import disk_look as D
from automations.icd_alerts import selfupdate


class DiskLook(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)

    def test_never_a_folder_that_makes_the_mac_ask(self):
        home = self.d / "home"
        (home / "Library" / "Caches" / "Google").mkdir(parents=True)
        for n in D.NEVER:
            (home / n).mkdir(exist_ok=True)
        for _name, folders in D.places(home, self.d / "T"):
            for f in folders:
                self.assertFalse(set(f.parts[len(home.parts):]) & set(D.NEVER), f)
                self.assertNotIn(f, (home, home / "Library"))

    def test_it_adds_up_and_deletes_nothing(self):
        (self.d / "a" / "b").mkdir(parents=True)
        (self.d / "a" / "b" / "x").write_bytes(b"1" * 300_000)
        self.assertGreaterEqual(D.size_bytes([self.d / "a"]), 300_000)
        self.assertTrue((self.d / "a" / "b" / "x").exists())
        src = Path(D.__file__).read_text(encoding="utf-8")
        for word in ("rmtree", "unlink", ".remove(", "os.remove", "rmdir"):
            self.assertNotIn(word, src)

    def test_chrome_copies_are_not_counted_at_their_face_size(self):
        """They share space with Chrome: 60 GB on Megan's Mac was under 1."""
        big = [(D.CLONES, [Path("/Applications")] * 100)]
        with mock.patch.object(D, "places", return_value=big):
            self.assertLess(D.look()["sizes"][0][1], 1)

    def test_out_of_time_says_so(self):
        with mock.patch.object(D, "BUDGET_S", -1):
            res = D.look()
        self.assertTrue(res["not_finished"])
        self.assertIn("ran out of time", "\n".join(D.lines(res)))

    def test_the_job_answers_with_it_and_opens_no_browser(self):
        src = Path("automations/icd_alerts/office_jobs.py").read_text(encoding="utf-8")
        self.assertLess(src.index('.get("disk"):'), src.index('elif kind == "chrome_state":\n'))

    def test_an_update_no_longer_leaves_its_copy_behind(self):
        src = Path(selfupdate.__file__).read_text(encoding="utf-8")
        ok = src.index('log("self-update: updated %d file(s)')
        self.assertIn("shutil.rmtree(backup", src[src.index("rolled back"):ok])


if __name__ == "__main__":
    unittest.main()
