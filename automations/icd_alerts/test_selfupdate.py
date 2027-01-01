"""The agent keeps itself current, and cannot brick itself doing it.

Megan 2026-09-13: "we need to get it where we update it and they get it
automatically without having to run anything on their ends." Kash ran a whole
day on the first agent with no sales, because getting a fix onto an office's
machine meant messaging a person and hoping they pasted a line.

THE DANGER IS THE POINT OF EVERY TEST HERE. These are computers we cannot
reach, and they all pull the same code. An update that breaks the agent does
not cost one office an afternoon -- it costs every office, until somebody
drives there. So a bad download, a broken push or a half-written file has to
leave the machine running yesterday's code, which works.
"""
from __future__ import annotations

import datetime as dt
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.icd_alerts import selfupdate as U

DAY = dt.date(2026, 9, 13)


class OnceADay(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()) / "stamp.txt"
        self.p = mock.patch.object(U, "STAMP", self.tmp)
        self.p.start()
        # due() ASKS GITHUB NOW, for the published release (2026-09-16).
        # Left live these tests would pass or fail on a network call and on
        # whatever is in main -- so the daily rule is tested on its own here,
        # and the release rule has its own tests.
        self.r = mock.patch.object(U, "published_release", lambda: None)
        self.r.start()

    def tearDown(self):
        self.p.stop()
        self.r.stop()

    def test_due_when_never_run(self):
        self.assertTrue(U.due(DAY))

    def test_not_due_twice_in_one_day(self):
        U._stamp(DAY)
        self.assertFalse(U.due(DAY))

    def test_due_again_tomorrow(self):
        U._stamp(DAY)
        self.assertTrue(U.due(DAY + dt.timedelta(days=1)))

    def test_a_stamp_it_cannot_write_still_lets_the_sweep_run(self):
        with mock.patch.object(U, "STAMP", Path("/nope/nope/stamp.txt")):
            U._stamp(DAY)          # must not raise


class NothingIsReplacedUntilItIsProven(unittest.TestCase):
    """The install is only touched after the new code imports somewhere else."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        live = self.root / "automations" / "icd_alerts"
        live.mkdir(parents=True)
        (live / "run.py").write_text("ORIGINAL")
        self.stamp = Path(tempfile.mkdtemp()) / "stamp.txt"
        # APPLIED TOO. _stamp() records the release beside the date, and left
        # unpatched these tests write into the real ~/.config/lucy-reports on
        # whoever's machine is running them.
        self.applied = Path(tempfile.mkdtemp()) / "release.txt"
        self.patches = [
            mock.patch.object(U, "STAMP", self.stamp),
            mock.patch.object(U, "APPLIED", self.applied),
            mock.patch.object(U, "_app_root", return_value=self.root),
            mock.patch.object(U, "_report"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.root, ignore_errors=True)

    def _live(self):
        return (self.root / "automations" / "icd_alerts" / "run.py").read_text()

    def _fetch(self, listing, body=b"NEW"):
        def fake(path, bust):
            if path == U.LIST_PATH:
                return listing.encode()
            return body
        return fake

    def test_an_empty_file_list_touches_nothing(self):
        # A half-pushed tree, or a CDN hiccup, must not empty an install.
        with mock.patch.object(U, "_fetch", self._fetch("")):
            self.assertFalse(U.run(log=lambda *a: None, today=DAY))
        self.assertEqual(self._live(), "ORIGINAL")

    def test_a_failed_download_leaves_the_old_code(self):
        def boom(path, bust):
            if path == U.LIST_PATH:
                return b"automations/icd_alerts/run.py\n"
            raise OSError("connection reset")
        with mock.patch.object(U, "_fetch", boom):
            self.assertFalse(U.run(log=lambda *a: None, today=DAY))
        self.assertEqual(self._live(), "ORIGINAL")

    def test_code_that_will_not_import_is_never_installed(self):
        with mock.patch.object(U, "_fetch",
                               self._fetch("automations/icd_alerts/run.py\n")), \
             mock.patch.object(U, "_verify", return_value=False):
            self.assertFalse(U.run(log=lambda *a: None, today=DAY))
        self.assertEqual(self._live(), "ORIGINAL",
                         "a broken push reached the install")

    def test_a_bad_push_is_not_retried_all_day(self):
        # Otherwise every machine hammers GitHub every few minutes for a file
        # that will not work. Now that a release can also make it due, the
        # rollback records the release too -- so this checks BOTH reasons are
        # settled, not just the stamp.
        with mock.patch.object(U, "_fetch",
                               self._fetch("automations/icd_alerts/run.py\n")), \
             mock.patch.object(U, "_verify", return_value=False), \
             mock.patch.object(U, "published_release", lambda: "r1"):
            U.run(log=lambda *a: None, today=DAY)
        with mock.patch.object(U, "published_release", lambda: "r1"):
            self.assertFalse(U.due(DAY))

    def test_a_bad_push_is_reported_upstream(self):
        # Silence would leave us believing every office is current.
        with mock.patch.object(U, "_fetch",
                               self._fetch("automations/icd_alerts/run.py\n")), \
             mock.patch.object(U, "_verify", return_value=False):
            U.run(log=lambda *a: None, today=DAY)
        U._report.assert_called()

    def test_good_code_is_installed(self):
        with mock.patch.object(U, "_fetch",
                               self._fetch("automations/icd_alerts/run.py\n")), \
             mock.patch.object(U, "_verify", return_value=True):
            self.assertTrue(U.run(log=lambda *a: None, today=DAY))
        self.assertEqual(self._live(), "NEW")

    # ---- a stale file list (2026-11-15: office_facebook.py never arrived) ----
    def test_a_list_for_an_older_release_installs_nothing_and_stamps_nothing(self):
        with mock.patch.object(U, "_fetch", self._fetch(
                "# release: r1\nautomations/icd_alerts/run.py\n")), \
             mock.patch.object(U, "_verify", return_value=True), \
             mock.patch.object(U, "published_release", lambda: "r2"):
            self.assertFalse(U.run(log=lambda *a: None, today=DAY))
        self.assertEqual(self._live(), "ORIGINAL")
        with mock.patch.object(U, "published_release", lambda: "r2"):
            self.assertTrue(U.due(DAY), "a stale list must be asked for again next sweep")

    def test_the_list_for_this_release_installs(self):
        with mock.patch.object(U, "_fetch", self._fetch(
                "# release: r2   <- note\nautomations/icd_alerts/run.py\n")), \
             mock.patch.object(U, "_verify", return_value=True), \
             mock.patch.object(U, "published_release", lambda: "r2"):
            self.assertTrue(U.run(log=lambda *a: None, today=DAY))
        self.assertEqual(self._live(), "NEW")

    def test_a_list_without_the_line_still_installs(self):
        with mock.patch.object(U, "_fetch", self._fetch("automations/icd_alerts/run.py\n")), \
             mock.patch.object(U, "_verify", return_value=True), \
             mock.patch.object(U, "published_release", lambda: "r2"):
            self.assertTrue(U.run(log=lambda *a: None, today=DAY))

    def test_code_that_breaks_ONCE_INSTALLED_is_put_back(self):
        """The case a staging check cannot catch on its own.

        Verified fine on one side, then broken in place -- a missing file the
        install had and the download did not, say. A machine nobody can reach
        has to be able to put itself back.
        """
        calls = []

        def verify(root):
            calls.append(root)
            return len(calls) == 1        # passes in staging, fails in place

        with mock.patch.object(U, "_fetch",
                               self._fetch("automations/icd_alerts/run.py\n")), \
             mock.patch.object(U, "_verify", verify):
            self.assertFalse(U.run(log=lambda *a: None, today=DAY))
        self.assertEqual(self._live(), "ORIGINAL", "it did not roll back")


if __name__ == "__main__":
    unittest.main()


class ReleaseLineMatches(unittest.TestCase):
    """Bumping agent_release.txt means bumping the "# release:" line in
    agent_files.txt too -- otherwise every office refuses the list forever."""

    def test_the_list_names_the_release_we_publish(self):
        here = Path(U.__file__).resolve().parent
        self.assertEqual(U.list_release((here / "agent_files.txt").read_text()),
                         (here / "agent_release.txt").read_text().strip(),
                         "bump the '# release:' line in agent_files.txt with agent_release.txt")


class TheTwoReleaseMarkersAgree(unittest.TestCase):
    """agent_release.txt and agent_files.txt's own "# release:" must match.

    WHAT A MISMATCH COSTS, measured 2026-12-11. `run` refuses a listing whose
    release is not the published one -- a stale GitHub cache serving an old
    file list is a real thing, and installing today's code against yesterday's
    list is how a release once went out missing a file. The refusal stamps
    NOTHING, so the box asks again next sweep. That is right for a cache, which
    catches up in minutes.

    But when the mismatch is in the REPO, it never catches up. On 2026-12-11 a
    release bump edited agent_release.txt alone and left the list header on the
    release before it: every office machine refused every sweep from 10:33 to
    16:08, installed nothing, stamped nothing, and said so only in its own log.
    Forty-two boxes, all healthy, all frozen, for five and a half hours -- and
    the fleet report showed them sitting on the old release with no reason why.

    A release bump is therefore TWO files, and this is the test that says so.
    """

    def test_a_release_bump_changes_both_files(self):
        root = Path(__file__).resolve().parents[2]
        release = (root / "automations/icd_alerts/agent_release.txt"
                   ).read_text().strip()
        listing = (root / "automations/icd_alerts/agent_files.txt").read_text()
        self.assertEqual(
            release, U.list_release(listing),
            "agent_release.txt says %r but agent_files.txt's '# release:' line "
            "says %r. Every office machine compares the two and installs "
            "nothing while they disagree -- bump both together."
            % (release, U.list_release(listing)))


def test_a_job_says_which_release_actually_ran():
    """applied_release() reads a file a self-update rewrites under a process
    that keeps running its old code, so a job answered "release .16" while
    its log showed .13's behaviour. A reading of "the fix did not work" was
    really "the fix is not in this process" (1/1)."""
    import inspect
    from automations.icd_alerts import office_jobs as OJ
    src = inspect.getsource(OJ)
    assert "_RELEASE_AT_IMPORT" in src, (
        "office_jobs does not record the release its own code came from")
    stamp = [ln for ln in src.splitlines()
             if ln.strip().startswith("_RELEASE_AT_IMPORT =")]
    assert any("applied_release()" in ln for ln in stamp), (
        "the import-time stamp is not read from applied_release")
    assert "HAS NOT " in src and "on disk" in src, (
        "a job does not say when the running code is older than the disk")


def test_the_restart_never_ends_a_test_run():
    """os._exit takes the process down with no unwinding, so under pytest it
    ends the SUITE. The run printed eight dots, no summary, exit code 0 -- a
    green that had not run two thirds of its tests (1/1)."""
    import inspect
    from automations.icd_alerts import selfupdate as SU
    src = inspect.getsource(SU._reload_this_process)
    assert "if False" not in src
    i = src.index('"pytest" in sys.modules')
    j = src.index("os._exit(0)")
    assert i < j, "the test guard comes after the exit, so a test still dies"
    # and it really returns rather than falling through to the exit
    out = SU._reload_this_process(log=lambda *a: None)
    assert out is False, "the restart did not stand down under pytest"
