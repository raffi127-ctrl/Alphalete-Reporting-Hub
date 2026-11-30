"""The headshot post says uploaded or not, and nothing else (Megan
2026-11-30: "too much being posted - just needs to say uploaded or not with
no link"). No OBCL line, no campaign list, no photo link, no second
"needs doing by hand" sentence.

    python -m unittest automations.headshots.test_post_wording
"""
import unittest
from unittest import mock

from automations.headshots import config
from automations.headshots import fix_note
from automations.headshots import run as R


def _note(res=None, exc=None):
    act = {}
    up = mock.Mock(side_effect=exc) if exc else mock.Mock(return_value=res)
    with mock.patch("automations.headshots.ov_upload.upload", up), \
            mock.patch.object(config, "OV_UPLOAD_ENABLED", True), \
            mock.patch.object(R, "_sheet_note",
                              return_value="\nOBCL Sheet: Headshot Photo ✅ ticked") as sn, \
            mock.patch("time.sleep"):
        out = R._ov_upload_note("Ana Diaz", "x.png", act)
    return out, sn


class OneLineUploadedOrNot(unittest.TestCase):

    def test_uploaded(self):
        out, sn = _note({"status": "uploaded", "verified": True})
        self.assertEqual(out, "\nOwnerVille: uploaded ✅")
        sn.assert_called_once()          # the box is still ticked ...
        self.assertNotIn("OBCL", out)    # ... just not reported

    def test_already_uploaded(self):
        out, _ = _note({"status": "already_uploaded"})
        self.assertEqual(out, "\nOwnerVille: already uploaded ✅")

    def test_a_forgiven_typo_stays_visible(self):
        out, _ = _note({"status": "uploaded", "verified": True,
                        "matched_as": "Anna Diaz"})
        self.assertIn("*Anna Diaz*", out)

    def test_not_found_is_one_line_without_the_campaigns(self):
        out, _ = _note({"status": "not_found", "tried": ["RES-AT&T", "Water"]})
        self.assertEqual(out, R.NOT_UPLOADED)
        self.assertNotIn("RES-AT&T", out)

    def test_a_crash_is_the_same_line(self):
        out, _ = _note(exc=RuntimeError("OwnervilleBusy"))
        self.assertEqual(out, R.NOT_UPLOADED)

    def test_the_admin_tag_rides_on_that_line(self):
        line = R.NOT_UPLOADED + R.by_hand_tags(R.NOT_UPLOADED, "UREP", "UADM",
                                               already=("UREP",))
        self.assertEqual(line.strip().count("\n"), 0, line)
        self.assertTrue(line.endswith("please upload by hand, <@UADM>"), line)


class FixNoteReadsTodaysPosts(unittest.TestCase):

    OLD = ("<@U045Z8N0ZQC> *Maibeth Labanino* — headshot ready ⤵\n"
           "⚠ OwnerVille: upload didn't go through — please upload this one manually\n"
           "<@U0BBG374GE9> this one needs doing by hand in OwnerVille.\n"
           "↳ their photo: https://slack/p1")

    def test_finds_a_post_that_opens_with_a_mention(self):
        cl = mock.Mock()
        cl.conversations_replies.return_value = {"messages": [
            {"ts": "1"}, {"ts": "2", "bot_id": "B", "text": self.OLD}]}
        self.assertEqual(fix_note.find_post(cl, "C", "1", "Maibeth Labanino")["ts"], "2")

    def test_corrected_post_is_the_new_short_shape(self):
        self.assertEqual(
            fix_note.corrected(self.OLD),
            "<@U045Z8N0ZQC> *Maibeth Labanino* — headshot ready ⤵\n"
            "OwnerVille: uploaded :white_check_mark:")


if __name__ == "__main__":
    unittest.main()
