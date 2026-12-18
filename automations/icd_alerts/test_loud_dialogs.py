"""The code-forward boxes that must not be skipped (Eve 2026-12-11)."""
import unittest
from unittest import mock

from automations.icd_alerts import dialogs as D


class LoudButtonsTest(unittest.TestCase):
    def test_mac_box_has_no_cancel_and_returns_the_button(self):
        seen = []

        def fake(script):
            seen.append(script)
            return "" if script == "beep" else "No, a different address"

        with mock.patch.object(D, "IS_MAC", True), \
                mock.patch.object(D, "_osascript", side_effect=fake):
            got = D.buttons("Q?", ["Yes, that one", "No, a different address"])
        self.assertEqual(got, "No, a different address")
        box = seen[-1]
        self.assertIn("with icon caution", box)
        self.assertIn(D.LOUD_TITLE, box)
        self.assertNotIn("Cancel", box)

    def test_mac_box_that_fails_falls_back_to_the_list(self):
        def fake(script):
            if script == "beep":
                return ""
            raise RuntimeError("no System Events")

        with mock.patch.object(D, "IS_MAC", True), \
                mock.patch.object(D, "_osascript", side_effect=fake), \
                mock.patch.object(D, "choose", return_value="Yes, that one") as ch:
            self.assertEqual(D.buttons("Q?", ["Yes, that one", "No"]), "Yes, that one")
        ch.assert_called_once()

    def test_off_a_mac_it_is_the_list(self):
        with mock.patch.object(D, "IS_MAC", False), \
                mock.patch.object(D, "choose", return_value="No") as ch:
            self.assertEqual(D.buttons("Q?", ["Yes", "No"]), "No")
        ch.assert_called_once()

    def test_nudge_closes_by_itself(self):
        for out, want in (("Open Gmail", "Open Gmail"), ("", "")):
            with mock.patch.object(D, "IS_MAC", True), \
                    mock.patch.object(D, "_osascript", return_value=out) as osa:
                self.assertEqual(D.nudge("Q?", ["Open Gmail"], 300), want)
            self.assertIn("giving up after 300", osa.call_args[0][0])

    def test_nudge_that_cannot_show_says_so(self):
        with mock.patch.object(D, "IS_MAC", False):
            self.assertIsNone(D.nudge("Q?", ["Open Gmail"], 300))
        with mock.patch.object(D, "IS_MAC", True), \
                mock.patch.object(D, "_osascript", side_effect=RuntimeError("x")):
            self.assertIsNone(D.nudge("Q?", ["Open Gmail"], 300))

    def test_offer_text_starts_short(self):
        from automations.icd_alerts import code_forward as CF
        self.assertTrue(CF.OFFER.startswith("One last thing.\n\nThis lets Lucy"))


if __name__ == "__main__":
    unittest.main()
