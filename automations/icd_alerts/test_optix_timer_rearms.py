"""Lucy Optix re-arms its own 10-minute timer.

2026-12-05 (Saturday): Nico's reps knocked from 10:49 AM and nothing reached
Lucy until he pressed "Send my knocks now" at 2:25 PM. The add-on only made
its alarm when it was installed or when Chrome started, and Chrome does not
promise to keep one. The button worked; the timer was not there; nothing said
so. These read the add-on's source (comments stripped, so a sentence ABOUT
the fix can never satisfy them).
"""
import json
import re
import unittest
from pathlib import Path

EXT = Path(__file__).with_name("optix_extension")


def _code(name: str) -> str:
    src = (EXT / name).read_text()
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return "\n".join(re.sub(r"(^|\s)//.*$", "", line) for line in src.splitlines())


class TheTimerLooksAfterItself(unittest.TestCase):
    def setUp(self):
        self.bg = _code("background.js")

    def test_the_alarm_is_checked_every_time_the_worker_wakes(self):
        # a bare top-level call, not only inside an event listener
        self.assertRegex(self.bg, r"(?m)^ensureAlarm\(\);")
        body = self.bg.split("function ensureAlarm()", 1)[1].split("\n}\n", 1)[0]
        self.assertIn('chrome.alarms.get("read"', body)
        self.assertIn("if (!a)", body)
        self.assertIn("periodInMinutes: EVERY_MIN", body)
        self.assertIn("delayInMinutes: 1", body)      # a missed morning is caught up at once

    def test_install_start_and_the_button_all_re_arm_it(self):
        self.assertIn("chrome.runtime.onInstalled.addListener(ensureAlarm)", self.bg)
        self.assertIn("chrome.runtime.onStartup.addListener(ensureAlarm)", self.bg)
        msg = self.bg.split("chrome.runtime.onMessage.addListener", 1)[1][:200]
        self.assertIn("ensureAlarm()", msg)

    def test_it_never_makes_a_second_alarm_blindly(self):
        # every create sits behind the "is it missing?" check
        self.assertEqual(self.bg.count("chrome.alarms.create("), 1)

    def test_a_failed_timer_read_is_reported_not_just_shown(self):
        self.assertIn('stage: "probe-optix-read"', self.bg)
        self.assertIn('else if (why === "timer") await reportReadFailed(', self.bg)

    def test_the_popup_says_whether_the_timer_is_on(self):
        pop = _code("popup.js")
        self.assertIn('chrome.alarms.get("read"', pop)
        self.assertIn("Automatic reads: ON", pop)
        self.assertIn("Automatic reads: OFF", pop)
        self.assertIn('id="auto"', (EXT / "popup.html").read_text())

    def test_the_version_is_the_same_in_both_places(self):
        version = json.loads((EXT / "manifest.json").read_text())["version"]
        self.assertIn('const AGENT = "lucy-optix-ext/%s"' % version, self.bg)
        self.assertEqual(version, "1.0.4")


if __name__ == "__main__":
    unittest.main()
