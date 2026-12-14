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


class RafsUploadsRunOnHisComputer(unittest.TestCase):
    """Megan 2026-11-30: "we want these photos getting uploaded asap -
    shouldn't this be running on Raf's eco machine"."""

    def test_his_redos_stay_on_lucy_3_until_computers_can_redo(self):
        raf, omar = config.OFFICES["raf"], config.OFFICES["omar"]
        with mock.patch.object(config, "ECO_REDO_READY", False):
            self.assertTrue(R._redo_on_lucy(raf))
            self.assertFalse(R._redo_on_lucy(omar))
        with mock.patch.object(config, "ECO_REDO_READY", True):
            self.assertFalse(R._redo_on_lucy(raf))


def _post(results, *, edit_ok=True):
    from automations.headshots import eco
    cl = mock.Mock()
    edit = mock.Mock(return_value=edit_ok)
    on_result = mock.Mock()
    with mock.patch.object(eco, "results", return_value=results), \
            mock.patch.object(eco, "mark_posted"):
        n = eco.post_results(cl, dry_run=False, edit=edit, on_result=on_result,
                             tags=lambda r: R.by_hand_tags(eco.result_line(r),
                                                           "UREP", "UADM"))
    return cl, edit, on_result, n


def _r(status, **kw):
    return {"job_id": "j", "office": "raf", "name": "Ana Diaz",
            "channel": "C", "thread_ts": "1",
            "result": dict(status=status, mode="live", **kw)}


class OneMessagePerPerson(unittest.TestCase):

    def test_a_good_upload_edits_the_photo_post_and_adds_nothing(self):
        cl, edit, on_result, n = _post([_r("uploaded", verified=True)])
        edit.assert_called_once()
        self.assertEqual(edit.call_args.args[1], "OwnerVille: uploaded ✅")
        cl.chat_postMessage.assert_not_called()
        on_result.assert_called_once()
        self.assertEqual(n, 1)

    def test_a_miss_still_replies_so_the_tag_notifies(self):
        cl, edit, _, _ = _post([_r("not_found")])
        edit.assert_called_once()        # the post stops saying "uploading…"
        text = cl.chat_postMessage.call_args.kwargs["text"]
        self.assertIn("not uploaded", text)
        self.assertIn("<@UADM>", text)

    def test_when_the_edit_fails_it_replies_instead(self):
        cl, _, _, _ = _post([_r("uploaded", verified=True)], edit_ok=False)
        cl.chat_postMessage.assert_called_once()

    def test_the_edit_swaps_the_ownerville_line_and_drops_the_link(self):
        cl = mock.Mock()
        cl.conversations_replies.return_value = {"messages": [
            {"ts": "1"},
            {"ts": "2", "bot_id": "B", "text":
             "<@UREP> *Ana Diaz* — headshot ready ⤵\n"
             "OwnerVille: uploading from your office computer…\n"
             "↳ their photo: https://slack/p1"}]}
        ok = R._edit_photo_post(cl, _r("uploaded"), "OwnerVille: uploaded ✅")
        self.assertTrue(ok)
        self.assertEqual(cl.chat_update.call_args.kwargs["text"],
                         "<@UREP> *Ana Diaz* — headshot ready ⤵\n"
                         "OwnerVille: uploaded ✅")


class RafsObclTickFollowsHisComputer(unittest.TestCase):

    def _scan(self, results):
        from automations.headshots import eco
        cl = mock.Mock()
        cl.auth_test.return_value = {"user_id": "UBOT"}
        with mock.patch.object(R, "_client", return_value=cl), \
                mock.patch.object(R, "_load_state", return_value={}), \
                mock.patch.object(R, "_scan_office"), \
                mock.patch.object(R, "_edit_photo_post", return_value=True), \
                mock.patch.object(R, "_tick_obcl") as tick, \
                mock.patch.object(eco, "results", side_effect=[results, []]), \
                mock.patch.object(eco, "mark_posted"):
            R.scan(dry_run=False)
        return tick

    def test_ticked_when_his_computer_uploads(self):
        self._scan([_r("uploaded", verified=True)]).assert_called_once_with(
            "Ana Diaz", {})

    def test_not_ticked_for_a_miss_a_test_or_another_office(self):
        dry = _r("uploaded")
        dry["result"]["mode"] = "dry"
        omar = dict(_r("uploaded"), office="omar")
        self._scan([_r("not_found"), dry, omar]).assert_not_called()


class AnswersGoUpBeforeNewPhotos(unittest.TestCase):
    """12/14: Bas's five were uploaded by 3:47 but read "uploading…" until
    4:02 -- answers were posted only after the tick's new photos."""

    def test_answers_posted_before_the_scan_and_after(self):
        from automations.headshots import eco
        cl = mock.Mock()
        cl.auth_test.return_value = {"user_id": "UBOT"}
        order = []
        with mock.patch.object(R, "_client", return_value=cl), \
                mock.patch.object(R, "_load_state", return_value={}), \
                mock.patch.object(R, "_scan_office",
                                  side_effect=lambda *a, **k: order.append("scan")), \
                mock.patch.object(eco, "post_results",
                                  side_effect=lambda *a, **k: order.append("answers")):
            R.scan(dry_run=False)
        self.assertEqual(order[0], "answers")
        self.assertIn("scan", order)
        self.assertEqual(order[-1], "answers")

    def test_a_relay_fault_does_not_stop_the_photos(self):
        from automations.headshots import eco
        cl = mock.Mock()
        cl.auth_test.return_value = {"user_id": "UBOT"}
        with mock.patch.object(R, "_client", return_value=cl), \
                mock.patch.object(R, "_load_state", return_value={}), \
                mock.patch.object(R, "_scan_office") as scan, \
                mock.patch.object(eco, "post_results",
                                  side_effect=RuntimeError("relay down")):
            R.scan(dry_run=False)
        self.assertTrue(scan.called)


if __name__ == "__main__":
    unittest.main()
