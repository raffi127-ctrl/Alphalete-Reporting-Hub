"""A chat that moved to Slack is posted to Slack and never texted.

Raf 2026-12-10 (#alphalete-sales-knocking-data): "end all the text messages
that come through here in this iMessage chat and just move it to the Slack
channel". Megan 2026-12-11: "functioning the exact same - just removed from
text". text_post.SLACK_INSTEAD is the one switch every sender passes through.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.b2b_dispositions import text_post as tp

KNOCKING = "Knocking Chat A-Players"
CHANNEL = "C0C8KBT065D"


class _FakeSlack:
    def __init__(self):
        self.posts = []
        self.uploads = []

    def chat_postMessage(self, **kw):
        self.posts.append(kw)
        return {"ok": True, "ts": "1.0"}

    def files_upload_v2(self, **kw):
        self.uploads.append(kw)
        return {"ok": True}


def _no_texting(*_a, **_k):
    raise AssertionError("Messages must never be touched for a Slack room")


class SlackInsteadTest(unittest.TestCase):
    def setUp(self):
        self.slack = _FakeSlack()
        patches = [
            mock.patch.object(tp, "_osascript", side_effect=_no_texting),
            mock.patch.object(tp, "find_groups", side_effect=_no_texting),
            mock.patch("automations.shared.slack_metrics_post._client",
                       return_value=self.slack),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_the_knocking_chat_is_a_slack_room(self):
        self.assertEqual(tp.slack_instead_for(KNOCKING), CHANNEL)
        self.assertEqual(tp.slack_instead_for(" knocking chat a-players "), CHANNEL)
        self.assertEqual(tp.slack_instead_for("", {"group": KNOCKING}), CHANNEL)

    def test_other_chats_are_still_texted(self):
        self.assertEqual(tp.slack_instead_for("Alphalete Owners"), "")
        self.assertIsNone(tp._to_slack("SOUTHSHORE ORG", "hi", [], True))

    def test_a_text_posts_word_for_word(self):
        body = "Alphalete Owner Sales Today - 7:15 PM CT\n\n1. Jairo Ruiz 89\n🏆 TOTAL: 254"
        r = tp.send_text_to_group(KNOCKING, body, dry_run=False)
        self.assertTrue(r["ok"])
        self.assertEqual(r["slack_instead"], CHANNEL)
        self.assertEqual(self.slack.posts, [{"channel": CHANNEL, "text": body}])

    def test_slack_markup_characters_arrive_as_typed(self):
        tp.send_text_to_group(KNOCKING, "Int <3 & DTV > 2", dry_run=False)
        self.assertEqual(self.slack.posts[0]["text"], "Int &lt;3 &amp; DTV &gt; 2")

    def test_a_pinned_destination_moves_too(self):
        dest = {"group": KNOCKING, "require_handles": ["+15555550100"]}
        tp.send_text_to_group(KNOCKING, "x", dry_run=False, dest=dest)
        self.assertEqual(len(self.slack.posts), 1)

    def test_a_picture_post_uploads_with_its_words(self):
        with tempfile.TemporaryDirectory() as d:
            png = Path(d) / "board.png"
            png.write_bytes(b"\x89PNG")
            r = tp.send_to_group(KNOCKING, "Line Up", [png], dry_run=False)
        self.assertEqual(r["sent_images"], [str(png)])
        up = self.slack.uploads[0]
        self.assertEqual(up["channel"], CHANNEL)
        self.assertEqual(up["initial_comment"], "Line Up")
        self.assertEqual(up["file_uploads"][0]["filename"], "board.png")
        self.assertEqual(self.slack.posts, [])

    def test_a_picture_post_without_its_picture_still_refuses(self):
        with self.assertRaises(tp.GroupTextError):
            tp.send_to_group(KNOCKING, "Line Up", ["/nope/missing.png"],
                             dry_run=False)
        self.assertEqual(self.slack.uploads + self.slack.posts, [])

    def test_text_only_allowed_sends_text(self):
        tp.send_to_group(KNOCKING, "15 min of gaps", [], dry_run=False,
                         allow_textonly=True)
        self.assertEqual(self.slack.posts[0]["text"], "15 min of gaps")

    def test_an_empty_post_refuses(self):
        with self.assertRaises(tp.GroupTextError):
            tp.send_to_group(KNOCKING, "  ", [], dry_run=False,
                             allow_textonly=True)

    def test_a_dry_run_posts_nothing(self):
        r = tp.send_text_to_group(KNOCKING, "x", dry_run=True)
        self.assertTrue(r["ok"])
        self.assertEqual(self.slack.posts, [])


class SpectrumBoardTest(unittest.TestCase):
    def test_spectrum_does_not_post_its_picture_twice(self):
        """Its own hourly Slack post already lands in the same channel."""
        from automations.spectrum_knocks import board
        with mock.patch.object(tp, "send_to_group", side_effect=_no_texting):
            r = board.send_text(Path("x.png"), "cap", live=True)
        self.assertTrue(r["ok"])
        self.assertEqual(r["skipped"], "same channel")


if __name__ == "__main__":
    unittest.main()
