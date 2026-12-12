"""disk_cleanup removes only Chrome copies no running Chrome can be using.

    python -m unittest automations.day_orchestrator.test_disk_cleanup
"""
import unittest
from pathlib import Path

from automations.day_orchestrator import disk_cleanup as C

NOW = 1_800_000_000.0
APP = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HELPER = ("/Applications/Google Chrome.app/Contents/Frameworks/Google Chrome "
          "Framework.framework/Helpers/Google Chrome Helper (Renderer).app/"
          "Contents/MacOS/Google Chrome Helper (Renderer) --type=renderer")


class ChromeStarts(unittest.TestCase):
    def test_only_main_chrome_processes_count(self):
        ps = "\n".join([
            f"   02:00:00 {APP} --user-data-dir=/x --headless=new",
            f"   02:00:00 {HELPER}",
            "   05:00 /usr/bin/python3 -m automations.x.run",
            f"1-00:00:00 {APP}",
        ])
        self.assertEqual(sorted(C.chrome_starts(ps, NOW)),
                         [NOW - 86400, NOW - 7200])

    def test_etime_shapes(self):
        self.assertEqual(C._etime_s("05:07"), 307)
        self.assertEqual(C._etime_s("01:02:03"), 3723)
        self.assertEqual(C._etime_s("2-01:00:00"), 2 * 86400 + 3600)
        self.assertIsNone(C._etime_s("junk"))


class Leftovers(unittest.TestCase):
    def copies(self, *ages_s):
        return [(Path(f"/x/code_sign_clone.{i}"), NOW - a)
                for i, a in enumerate(ages_s)]

    def test_old_copy_with_no_chrome_goes(self):
        self.assertEqual(C.leftovers(self.copies(5 * 3600), [], NOW),
                         [Path("/x/code_sign_clone.0")])

    def test_a_running_chromes_own_copy_stays(self):
        # Chrome started 3 h ago; its copy was made 20 s after.
        copies = self.copies(3 * 3600 - 20)
        self.assertEqual(C.leftovers(copies, [NOW - 3 * 3600], NOW), [])

    def test_young_copy_stays_even_with_no_chrome(self):
        self.assertEqual(C.leftovers(self.copies(10 * 60), [], NOW), [])

    def test_mix(self):
        copies = self.copies(9 * 3600, 3 * 3600, 5 * 60)
        gone = C.leftovers(copies, [NOW - 3 * 3600], NOW)
        self.assertEqual(gone, [Path("/x/code_sign_clone.0")])


class Sweep(unittest.TestCase):
    def test_touches_nothing_when_ps_is_unreadable(self):
        real = C._ps
        C._ps = lambda: ""
        try:
            self.assertEqual(C.sweep_chrome_copies(), (0, 0, 0))
        finally:
            C._ps = real


class TempDir(unittest.TestCase):
    @unittest.skipUnless(__import__("sys").platform == "darwin", "macOS only")
    def test_found_without_tmpdir_like_a_launchagent(self):
        import os
        saved = os.environ.pop("TMPDIR", None)
        try:
            self.assertIn("/var/folders/", C.user_temp_dir())
        finally:
            if saved is not None:
                os.environ["TMPDIR"] = saved


class Wiring(unittest.TestCase):
    def test_lucy_disk_cleanup_runs_in_the_read_lane(self):
        from automations.day_orchestrator import mini_control as M
        self.assertIn("disk_cleanup", M.READONLY_ACTIONS)
        self.assertIs(M.ACTIONS["disk_cleanup"], M._action_disk_cleanup)


class RestartMessagesWiring(unittest.TestCase):
    # Wiring only -- never RUN here: it would quit this Mac's own Messages.
    def test_queued_behind_texts(self):
        from automations.day_orchestrator import mini_control as M
        self.assertIn("restart_messages", M.ACTIONS)
        self.assertTrue(M._lane_owns("restart_messages", M.LANE_TEXT))
        self.assertFalse(M._lane_owns("restart_messages", M.LANE_READ))
        self.assertIn("restart_messages", M.PLUMBING_ACTIONS)


# --- old report files -----------------------------------------------------------
import datetime as _dt
import os as _os
import subprocess as _sp
import tempfile as _tf

TODAY = _dt.date(2026, 12, 12)
T_NOW = 1_800_000_000.0
OLD = T_NOW - 90 * 86400          # last written 90 days ago


def _put(root, rel, mtime=OLD, data=b"x"):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    _os.utime(p, (mtime, mtime))
    return p


class PathDate(unittest.TestCase):
    def test_latest_real_date_wins(self):
        self.assertEqual(C.path_date("x/orderlog_2026-10-01_2026-10-08.csv"),
                         _dt.date(2026, 10, 8))
        self.assertEqual(C.path_date("orderlog_20261001.csv"),
                         _dt.date(2026, 10, 1))
        self.assertEqual(C.path_date("2026-07-12/cap1317_summary.png"),
                         _dt.date(2026, 7, 12))

    def test_no_date_or_not_a_date(self):
        self.assertIsNone(C.path_date("board.png"))
        self.assertIsNone(C.path_date("x_2026-13-40.csv"))
        self.assertIsNone(C.path_date("id_20261212084604.json"))   # a timestamp


class OldOutputs(unittest.TestCase):
    def setUp(self):
        self.tmp = _tf.TemporaryDirectory()
        self.repo = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def picked(self, tracked=()):
        return sorted(p.relative_to(self.repo / "output").as_posix()
                      for p, _ in C.old_outputs(self.repo, TODAY, T_NOW,
                                                set(tracked)))

    def test_only_old_dated_data_in_a_report_folder_goes(self):
        o = "output/"
        _put(self.repo, o + "rep/orderlog_2026-01-01.csv")              # goes
        _put(self.repo, o + "rep/2026-01-02/board.png")                  # goes
        _put(self.repo, o + "rep/live_2026-01-01.csv", mtime=T_NOW)      # still written
        _put(self.repo, o + "rep/orderlog_2026-12-01.csv")               # recent date
        _put(self.repo, o + "rep/board.png")                             # no date
        _put(self.repo, o + "rep/fix_2026-01-01.py")                     # code
        _put(self.repo, o + "state/posted_2026-01-01.json")              # state
        _put(self.repo, o + "Showdown 2026-01-01.png")                   # loose deliverable
        _put(self.repo, o + "x_profile/Default/f_2026-01-01.json")       # a profile
        _put(self.repo, o + "rep/kept_2026-01-01.csv")                   # in git
        self.assertEqual(self.picked(tracked=["output/rep/kept_2026-01-01.csv"]),
                         ["rep/2026-01-02/board.png", "rep/orderlog_2026-01-01.csv"])

    def test_sweep_removes_them_and_their_emptied_day_folder(self):
        if _sp.run(["git", "init", "-q", str(self.repo)]).returncode:
            self.skipTest("no git")
        _put(self.repo, "output/rep/2026-01-02/board.png", data=b"x" * 10)
        keep = _put(self.repo, "output/rep/board.png")
        n, b = C.sweep_old_outputs(repo=self.repo, today=TODAY, now=T_NOW)
        self.assertEqual((n, b), (1, 10))
        self.assertFalse((self.repo / "output/rep/2026-01-02").exists())
        self.assertTrue(keep.exists())

    def test_dry_run_deletes_nothing(self):
        if _sp.run(["git", "init", "-q", str(self.repo)]).returncode:
            self.skipTest("no git")
        p = _put(self.repo, "output/rep/orderlog_2026-01-01.csv")
        self.assertEqual(C.sweep_old_outputs(True, repo=self.repo, today=TODAY,
                                             now=T_NOW)[0], 1)
        self.assertTrue(p.exists())

    def test_touches_nothing_when_git_cannot_say(self):
        p = _put(self.repo, "output/rep/orderlog_2026-01-01.csv")   # not a repo
        self.assertEqual(C.sweep_old_outputs(repo=self.repo, today=TODAY,
                                             now=T_NOW), (0, 0))
        self.assertTrue(p.exists())


# --- browser profile caches -----------------------------------------------------
class ProfileCaches(unittest.TestCase):
    def setUp(self):
        self.tmp = _tf.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.prof = self.make("automations/uploaded/.browser_profile")
        self.real_ps, self.real_limit = C._ps, C.CACHE_LIMIT_MB
        C._ps = lambda: "   01:00 /usr/bin/python3 -m automations.x.run"
        C.CACHE_LIMIT_MB = 0

    def tearDown(self):
        C._ps, C.CACHE_LIMIT_MB = self.real_ps, self.real_limit
        self.tmp.cleanup()

    def make(self, rel):
        prof = self.repo / rel
        _put(prof, "Local State")
        _put(prof, "Default/Preferences")
        _put(prof, "Default/Cookies")                       # the sign-in
        _put(prof, "Default/Local Storage/leveldb/000003.log")
        _put(prof, "Default/Cache/Cache_Data/data_1", data=b"x" * 100)
        _put(prof, "Default/Code Cache/js/abc", data=b"x" * 50)
        _put(prof, "GrShaderCache/data_0", data=b"x" * 7)
        return prof

    def test_finds_profiles_but_not_other_sessions_copies(self):
        self.make(".claude/worktrees/w1/automations/uploaded/.browser_profile")
        self.assertEqual(C.find_profiles(self.repo), [self.prof])

    def test_empties_caches_and_keeps_the_sign_in(self):
        self.assertEqual(C.sweep_profile_caches(repo=self.repo), (1, 0, 157))
        self.assertFalse((self.prof / "Default/Cache").exists())
        self.assertFalse((self.prof / "Default/Code Cache").exists())
        self.assertFalse((self.prof / "GrShaderCache").exists())
        self.assertTrue((self.prof / "Default/Cookies").exists())
        self.assertTrue((self.prof / "Default/Local Storage/leveldb/000003.log").exists())
        self.assertTrue((self.prof / "Local State").exists())

    def test_small_caches_are_left_warm(self):
        C.CACHE_LIMIT_MB = 1
        self.assertEqual(C.sweep_profile_caches(repo=self.repo), (0, 0, 0))
        self.assertTrue((self.prof / "Default/Cache").exists())

    def test_a_profile_chrome_has_open_is_left_alone(self):
        C._ps = lambda: "  01:00 %s --user-data-dir=%s" % (APP, self.prof)
        self.assertEqual(C.sweep_profile_caches(repo=self.repo), (0, 1, 0))
        self.assertTrue((self.prof / "Default/Cache").exists())

    def test_singleton_lock_of_a_live_chrome_counts_as_open(self):
        _os.symlink("lucys-mac-%d" % _os.getpid(), str(self.prof / "SingletonLock"))
        self.assertTrue(C.profile_in_use(self.prof, "nothing"))

    def test_singleton_lock_left_by_a_dead_chrome_does_not(self):
        _os.symlink("lucys-mac-999999", str(self.prof / "SingletonLock"))
        self.assertFalse(C.profile_in_use(self.prof, "nothing"))

    @unittest.skipIf(C._fcntl is None, "no flock here")
    def test_a_run_launching_on_it_keeps_it(self):
        lock = self.prof.parent / (self.prof.name + ".launchlock")
        fd = _os.open(str(lock), _os.O_CREAT | _os.O_RDWR)
        C._fcntl.flock(fd, C._fcntl.LOCK_EX)
        try:
            self.assertEqual(C.sweep_profile_caches(repo=self.repo), (0, 1, 0))
        finally:
            _os.close(fd)
        self.assertTrue((self.prof / "Default/Cache").exists())

    def test_touches_nothing_when_ps_is_unreadable(self):
        C._ps = lambda: ""
        self.assertEqual(C.sweep_profile_caches(repo=self.repo), (0, 0, 0))
        self.assertTrue((self.prof / "Default/Cache").exists())


if __name__ == "__main__":
    unittest.main()
