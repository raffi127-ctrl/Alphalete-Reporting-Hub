"""Raf is off the leader texts (Raf, #admin-staff-local-office, 2026-12-12:
"can we remove me from the group text of these LUCY text messages to leaders
that need to reach out to new starts please").

Pins three things while pair_chat.RAF_IN_GROUP is False:
  1. deliver() texts ONLY the leader — Raf's number is never even looked up,
     no group is found or opened, no Shortcut runs.
  2. A 1:1 is the normal route, so it is never reported or failed as a gap.
  3. A fallback marker left from a week he was still in them can't turn the
     run red.

Run: python -m unittest automations.new_start_followup.test_raf_off_texts
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.new_start_followup import pair_chat, texts
from automations.new_start_followup.test_fallback_is_a_failure import (
    _Monday, _outcome)

LEADER = "+12145551212"


class RafOffDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.assertFalse(pair_chat.RAF_IN_GROUP,
                         "Raf asked off these texts on 2026-12-12 — the "
                         "switch must stay off unless he asks back in")

    def _no_group_machinery(self):
        boom = mock.Mock(side_effect=AssertionError("group path touched"))
        return [mock.patch.object(pair_chat, name, boom) for name in
                ("raf_phone", "find_pair", "list_chats",
                 "_create_via_shortcut", "_send_to_chat")]

    def test_live_send_goes_to_the_leader_alone(self):
        patches = self._no_group_machinery()
        for p in patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in patches])
        with mock.patch("automations.swag_welcome.imessage.send",
                        return_value={"sent": True}) as send:
            res = pair_chat.deliver(LEADER, "hi", dry_run=False, chats=[])
        send.assert_called_once_with(LEADER, "hi", dry_run=False)
        self.assertTrue(res["sent"])
        self.assertEqual(res["recipients"], [LEADER])
        self.assertEqual(res["mode"], "direct")
        self.assertIsNone(res["note"])  # intended route, not a fallback
        self.assertEqual(pair_chat.describe(res), "1:1")

    def test_dry_run_sends_nothing(self):
        with mock.patch("automations.swag_welcome.imessage.send") as send:
            res = pair_chat.deliver(LEADER, "hi", dry_run=True, chats=[])
        send.assert_not_called()
        self.assertEqual(res["recipients"], [LEADER])

    def test_readiness_says_off(self):
        lines = pair_chat.readiness([LEADER])
        self.assertIn("OFF", "\n".join(lines))


class RafOffIsNotAFailureTests(unittest.TestCase):
    def setUp(self):
        self._orig = texts.MARKER_DIR
        texts.MARKER_DIR = Path(tempfile.mkdtemp())
        self.monday = _Monday()

    def tearDown(self):
        texts.MARKER_DIR = self._orig

    def test_a_1to1_send_is_not_a_fallback(self):
        outs = [_outcome("Willvim", "1:1")]
        self.assertEqual(texts.solo_fallbacks(outs), [])
        self.assertNotIn("NOT IN A GROUP WITH RAF",
                         texts.render(outs, send=True, terminated_note=None))

    def test_an_old_marker_does_not_turn_the_week_red(self):
        with mock.patch.object(pair_chat, "RAF_IN_GROUP", True):
            texts.note_fallbacks(self.monday, [_outcome("Willvim", "1:1")])
            self.assertEqual(texts.had_fallback(self.monday), ["Willvim"])
        self.assertEqual(texts.had_fallback(self.monday), [])


if __name__ == "__main__":
    unittest.main()
