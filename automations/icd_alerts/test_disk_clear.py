"""Only Lucy's own leftovers: python -m unittest automations.icd_alerts.test_disk_clear"""
import tempfile
import time
import unittest
from pathlib import Path

from automations.icd_alerts import disk_clear as X


class DiskClear(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp, self.app = Path(t.name) / "T", Path(t.name) / "app"
        self.go = [self.tmp / "lucy-backup-ab12cd_9", self.tmp / "lucy-update-zzzzzzzz",
                   self.app / "chrome-profile.stuck"]
        self.stay = [self.tmp / n for n in (
            "lucy-social-ab12cd34", "lucy-headshots-ab12cd34", "lucy-backup-",
            "lucy-backup-ab12cd34-mine", "my-lucy-backup-ab12cd34", "photos")]
        self.stay += [self.app / n for n in (
            "chrome-profile", "chrome-profile-ov", "chrome-profile-as",
            "chrome-profile-ov.stuck")]
        for d in self.go + self.stay:
            d.mkdir(parents=True)
            (d / "x").write_bytes(b"1" * 5000)
        self.tomorrow = time.time() + 2 * X.DAY_S

    def run_it(self, live, now=None):
        return X.run(live, log=lambda *_: None, tmp=self.tmp, app=self.app,
                     now=now or self.tomorrow)

    def test_listing_deletes_nothing(self):
        res = self.run_it(False)
        self.assertEqual([r[1] for r in res["cleared"]], [2, 1])
        self.assertTrue(all(d.exists() for d in self.go + self.stay))

    def test_only_the_leftovers_go(self):
        res = self.run_it(True)
        self.assertEqual((sum(r[1] for r in res["cleared"]), res["left"]), (3, 0))
        self.assertFalse(any(d.exists() for d in self.go))
        self.assertTrue(all((d / "x").exists() for d in self.stay))

    def test_anything_from_today_stays(self):
        """An update may be half way through its own copy."""
        self.run_it(True, now=time.time() + 3600)
        self.assertTrue(all(d.exists() for d in self.go))

    def test_a_link_is_never_followed(self):
        own = self.tmp / "photos"
        try:
            (self.tmp / "lucy-backup-linklink").symlink_to(own, target_is_directory=True)
            (self.go[0] / "inside").symlink_to(own, target_is_directory=True)
        except OSError:
            self.skipTest("no links here")
        self.run_it(True)
        self.assertTrue((own / "x").exists())
        self.assertTrue((self.tmp / "lucy-backup-linklink").is_symlink())

    def test_nothing_runs_it_by_itself(self):
        hits = [p.name for p in Path("automations").rglob("*.py")
                if "disk_clear" in p.read_text(encoding="utf-8", errors="ignore")]
        self.assertEqual(sorted(hits), ["arm.py", "office_jobs.py",
                                        "package.py", "test_disk_clear.py"])


if __name__ == "__main__":
    unittest.main()
