"""Carlos 2026-12-30: title + picture land as ONE message in his two chats."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.b2b_dispositions import text_post as tp


class OneMessage(unittest.TestCase):
    def _png(self, d):
        from PIL import Image
        p = Path(d) / "board.png"
        Image.new("RGB", (1200, 400), "orange").save(p)
        return p

    def test_band_adds_height_and_keeps_width(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as d:
            src = self._png(d)
            out = tp.caption_on_image("NDS Knocks Board — 3:00 PM", src, Path(d) / "o.png")
            im = Image.open(out)
            self.assertEqual(im.width, 1200)
            self.assertGreater(im.height, 400)

    def test_only_his_two_chats(self):
        self.assertTrue(tp._one_message_chat("NEW A Players"))
        self.assertTrue(tp._one_message_chat("x", "ATT B2B Leaders "))
        self.assertFalse(tp._one_message_chat("Box B2B"))

    def _send(self, group, text):
        calls = []
        with tempfile.TemporaryDirectory() as d:
            src = self._png(d)
            with mock.patch.object(tp, "resolve_group",
                                   return_value={"id": "c1", "name": group, "participants": []}), \
                 mock.patch.object(tp, "_osascript", side_effect=lambda s, timeout=300: calls.append(s)), \
                 mock.patch.object(tp, "STAGING_DIR", Path(d) / "stage"), \
                 mock.patch.object(tp.cfg, "IMAGE_SEND_DELAY_S", 0), \
                 mock.patch.object(tp, "_record_delivery"):
                tp.send_to_group(group, "NDS Knocks Board — 3:00 PM", [src], dry_run=False)
        return calls

    def test_a_players_gets_one_send(self):
        calls = self._send("NEW A Players", "t")
        self.assertEqual(len(calls), 1)
        self.assertIn("POSIX file", calls[0])
        self.assertIn("captioned_", calls[0])

    def test_other_chat_still_two(self):
        self.assertEqual(len(self._send("Box B2B", "t")), 2)


if __name__ == "__main__":
    unittest.main()
