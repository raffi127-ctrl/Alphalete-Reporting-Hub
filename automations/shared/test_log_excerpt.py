"""An alert that is reliably unreadable is worse than no alert.

Omar's and Algemar's Daily Update failed on 2026-11-30 and the alert carried
patchright pid chatter and Python end-of-life warnings -- not one word of the
error, which sat 40 lines above the 15-line window.
"""
from __future__ import annotations

import unittest

from automations.shared import log_excerpt as LE

# Trimmed from the real omar-daily-update-post-2026-11-30-180910.log.
REAL = """\
[2026-11-30T18:10:52] === daily update | Omar Mohamad | office 24232 ===
[2026-11-30T18:12:01]   HELD - omar has not marked today's BOB calls done
[appstream_direct] browser profile is in use by another run - waiting 8s (1/4)
Traceback (most recent call last):
  File "automations/raf_daily_update/run.py", line 377, in harvest
    with session() as app:
  File "automations/shared/tableau_patchright.py", line 748, in _launch_persistent
    p.chromium.launch_persistent_context(
patchright._impl._errors.Error: BrowserType.launch_persistent_context: Opening in existing browser session. This usually means that the profile is already in use by another instance of Chrome.
Call log:
  - [pid=70606] <gracefully close start>
  - [pid=70606] <will force kill>
  - [pid=70606] exception while trying to kill process: Error: kill EPERM
  - [pid=70606] <process did exit: exitCode=0, signal=null>
  - [pid=70606] starting temporary directories cleanup
  - [pid=70606] <gracefully close end>
/x/google/auth/__init__.py:54: FutureWarning: You are using a Python version 3.9 past its end of life.
  warnings.warn(eol_message.format("3.9"), FutureWarning)
/x/urllib3/__init__.py:35: NotOpenSSLWarning: urllib3 v2 only supports OpenSSL 1.1.1+
  warnings.warn(
[incident] failure-daily_update_omar: opened 1796083981.450269
""".splitlines()


class TheRealLogFromThatNight(unittest.TestCase):

    def test_the_old_tail_missed_the_error_entirely(self):
        """What the alert actually posted. In the real 71-line log the
        exception sat at line 52 and the CALL LOG below it ran to line 64,
        so a 15-line window landed wholly underneath -- on patchright
        teardown and the warnings the alert's own interpreter prints."""
        deep = list(REAL)
        at = next(i for i, l in enumerate(deep) if "Call log:" in l) + 1
        # the call-log chatter the abridged sample shortens
        deep[at:at] = ["  - [pid=70606] <frame %d>" % i for i in range(12)]
        old = [l for l in deep if l.strip()][-15:]
        self.assertFalse(any("already in use by another instance" in l
                             for l in old), old)
        # and the new one finds it however much follows the exception
        self.assertIn("already in use by another instance",
                      "\n".join(LE.error_tail(deep, limit=25)))

    def test_the_new_excerpt_leads_with_the_error(self):
        got = LE.error_tail(REAL, limit=25)
        self.assertTrue(got[0].startswith("Traceback"), got[0])
        joined = "\n".join(got)
        self.assertIn("already in use by another instance", joined)

    def test_it_drops_the_teardown_chatter(self):
        joined = "\n".join(LE.error_tail(REAL, limit=25))
        for gone in ("kill EPERM", "gracefully close", "FutureWarning",
                     "NotOpenSSLWarning", "temporary directories"):
            self.assertNotIn(gone, joined, gone)


class WithoutATraceback(unittest.TestCase):

    def test_it_falls_back_to_the_tail_minus_noise(self):
        lines = (["real line %d" % i for i in range(5)]
                 + ["  warnings.warn(", "x: FutureWarning: blah"])
        got = LE.error_tail(lines, limit=3)
        self.assertEqual(got, ["real line 2", "real line 3", "real line 4"])

    def test_an_all_noise_log_still_returns_something(self):
        """A cluttered alert beats a silent one."""
        lines = ["x: FutureWarning: blah", "  warnings.warn("]
        self.assertTrue(LE.error_tail(lines, limit=5))

    def test_an_empty_log_is_empty_not_an_error(self):
        self.assertEqual(LE.error_tail([], limit=5), [])

    def test_the_last_traceback_wins_when_there_are_two(self):
        lines = ["Traceback (most recent call last):", "  first", "ValueError: one",
                 "noise", "Traceback (most recent call last):", "  second",
                 "KeyError: two"]
        got = LE.error_tail(lines, limit=25)
        self.assertIn("KeyError: two", got)
        self.assertNotIn("ValueError: one", got)


class ReadingAFile(unittest.TestCase):

    def test_a_missing_file_is_said_not_raised(self):
        got = LE.from_file("/nope/not/here.log")
        self.assertEqual(len(got), 1)
        self.assertIn("could not read", got[0])


if __name__ == "__main__":
    unittest.main()
