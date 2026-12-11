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


if __name__ == "__main__":
    unittest.main()
