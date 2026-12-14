"""The headshot bot rolled out to LucyEco offices (Megan 2026-10-26).

    python -m unittest automations.headshots.test_eco_rollout
"""
from __future__ import annotations

import datetime as dt
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.headshots import config, eco
from automations.headshots import run as R
from automations.icd_alerts import headshot_jobs as HJ


class FakeSlack:
    def __init__(self, replies):
        self.replies = replies
        self.posts, self.files = [], []

    def auth_test(self):
        return {"user_id": "ULUCY"}

    def conversations_replies(self, channel, ts, limit):
        return {"messages": self.replies}

    def chat_postMessage(self, **kw):
        self.posts.append(kw)
        return {"ts": "9"}

    def files_upload_v2(self, **kw):
        self.files.append(kw)
        return {}

    def reactions_add(self, **kw):
        return {}

    def chat_getPermalink(self, **kw):
        return {"permalink": "https://slack/p" + str(kw.get("message_ts"))}


ECO = config.Office(key="omar", owner="Omar", channel="CO", uploader="eco",
                    eco_key="omar", mode="live")


BUTTON = mock.Mock(return_value={"action": "posted"})


def _run_scan(cl, state, enqueue, offices=(ECO,)):
    BUTTON.reset_mock()
    with mock.patch.object(R, "_client", return_value=cl), \
            mock.patch.object(R.config, "live_offices",
                              return_value=list(offices)), \
            mock.patch.object(R, "_week_anchors",
                              return_value=[{"ts": "100"}]), \
            mock.patch.object(R, "_load_state", return_value=state), \
            mock.patch.object(R, "_save_state"), \
            mock.patch.object(R, "_download_image", return_value=b"x"), \
            mock.patch.object(R, "process_one",
                              return_value=Path(__file__)), \
            mock.patch.object(eco, "enqueue", enqueue), \
            mock.patch.object(eco, "post_results", return_value=0), \
            mock.patch.object(R.hs_form, "post_button", BUTTON), \
            mock.patch("automations.day_orchestrator.hub_publish.publish_done",
                       create=True):
        return R.scan(dry_run=False)


from automations.headshots import form as _F

# A plain reply -- photo + the person's name -- is the way in again (Megan
# 2026-11-17). REPLY is a post from the retired 📸 form, which is still
# read for a button left in an old thread; LOOSE is the plain reply.
REPLY = {"ts": "101", "user": _F.JIRAIYA, "bot_id": "BJIR",
         "text": _F.line("John", "Smith", "UREP", False),
         "files": [{"mimetype": "image/jpeg", "name": "photo.jpg"}]}
LOOSE = {"ts": "102", "user": "UREP", "text": "John Smith",
         "files": [{"mimetype": "image/jpeg", "name": "a.jpg"}]}


class AnEcoOfficeHandsTheUploadToItsComputer(unittest.TestCase):

    def test_queued_once_and_the_post_says_so(self):
        cl, state = FakeSlack([{"ts": "100"}, REPLY]), {}
        enq = mock.Mock(return_value="job-1")
        _run_scan(cl, state, enq)
        enq.assert_called_once()
        self.assertEqual(enq.call_args.kwargs["thread_ts"], "100")
        self.assertIn("office computer", cl.files[0]["initial_comment"])
        self.assertTrue(state["omar:101"]["done"])

    def test_a_failed_post_does_not_queue_it_twice(self):
        state = {"omar:101": {"job": "job-1"}}
        cl = FakeSlack([{"ts": "100"}, REPLY])
        enq = mock.Mock(return_value="job-2")
        _run_scan(cl, state, enq)
        enq.assert_not_called()

    def test_a_queue_failure_still_posts_the_photo(self):
        cl, state = FakeSlack([{"ts": "100"}, REPLY]), {}
        _run_scan(cl, state, mock.Mock(side_effect=eco.EcoError("down")))
        self.assertIn("by hand", cl.files[0]["initial_comment"])

    def test_raf_keeps_his_bare_state_keys(self):
        raf = config.OFFICES["raf"]
        self.assertEqual(R._state_key(raf, "5"), "5")
        self.assertEqual(R._state_key(ECO, "5"), "omar:5")


class TheOfficeList(unittest.TestCase):

    def test_a_live_office_before_enrollment_says_upload_by_hand(self):
        cl, state = FakeSlack([{"ts": "100"}, REPLY]), {}
        enq = mock.Mock()
        pre = config.Office(key="omar", owner="Omar", channel="CO",
                            uploader="eco", eco_key="", mode="live")
        with mock.patch.object(eco, "post_results") as pr:
            _run_scan(cl, state, enq, offices=(pre,))
        enq.assert_not_called()
        self.assertIn("by hand for now", cl.files[0]["initial_comment"])

    def test_every_office_uploads_from_its_own_computer(self):
        # Raf's too since 2026-11-30 ("uploaded asap"); only his ticks the
        # OBCL and keeps redos on Lucy 3.
        for o in config.OFFICES.values():
            self.assertEqual(o.uploader, "eco", o.key)
            self.assertEqual(o.sheet_log, o.key == "raf", o.key)
            self.assertEqual(o.lucy_redo, o.key == "raf", o.key)
        self.assertEqual(config.OFFICES["raf"].eco_key, "raf")

    def test_a_dry_office_gets_no_thread(self):
        live = {o.key for o in config.live_offices()}
        for o in config.OFFICES.values():
            self.assertEqual(o.key in live, o.mode == "live", o.key)


class TheThreadReplies(unittest.TestCase):

    def test_each_answer_reads_plainly(self):
        def line(**res):
            return eco.result_line({"name": "Ana Griffin", "result": res})
        self.assertIn("✅", line(status="uploaded", verified=True))
        self.assertIn("already", line(status="already_uploaded"))
        self.assertIn("by hand", line(status="not_found"))
        self.assertIn("by hand", line(status="error", error="x"))
        self.assertIn("nothing uploaded", line(status="dry_run_found",
                                               pill="missing"))
        self.assertIn("Anna", line(status="uploaded", verified=True,
                                   matched_as="Anna Griffin"))

    def test_a_test_job_is_never_replied_in_slack(self):
        cl = FakeSlack([])
        with mock.patch.object(eco, "results", return_value=[
                {"job_id": "j", "name": "X", "result": {"status": "uploaded"},
                 "channel": "", "thread_ts": ""}]), \
                mock.patch.object(eco, "mark_posted") as mp:
            eco.post_results(cl, dry_run=False)
        self.assertEqual(cl.posts, [])
        mp.assert_not_called()


class TheOfficeComputer(unittest.TestCase):

    def test_asks_only_in_office_hours_and_every_ten_minutes(self):
        noon = dt.datetime(2026, 10, 26, 12, 0)
        self.assertTrue(HJ.due(noon, {"last_ask": 0}))
        self.assertFalse(HJ.due(noon, {"last_ask": time.time()}))
        self.assertFalse(HJ.due(dt.datetime(2026, 10, 26, 3, 0),
                                {"last_ask": 0}))

    def test_no_ownerville_login_is_an_answer_not_a_crash(self):
        with mock.patch.object(HJ.C, "ownerville_creds",
                               side_effect=RuntimeError("none")), \
                mock.patch.dict("sys.modules", {"patchright": mock.Mock(),
                                                "patchright.sync_api": mock.Mock()}):
            out = HJ._work([{"job_id": "j", "name": "X"}])
        self.assertEqual(out[0]["result"]["status"], "error")

    def test_an_old_relay_means_no_jobs(self):
        with mock.patch.object(HJ, "_call",
                               return_value={"ok": False, "error": "bad day"}):
            self.assertEqual(HJ.fetch_jobs({"office_key": "k"}), [])


class BusyRelayIsTriedAgain(unittest.TestCase):
    """12/14: four photos went to "upload by hand" because ONE hand-over call
    met a busy relay; none of them ever reached Raf's computer."""

    def setUp(self):
        R._RELAY_DOWN_THIS_RUN["down"] = False

    def _go(self, side_effect):
        from automations.headshots import eco
        waits = []
        with mock.patch.object(eco, "enqueue", side_effect=side_effect) as enq:
            try:
                got = R._enqueue_with_retries(
                    ECO, "Ana Diaz", "/x.png", thread_ts="1.0", replace=False,
                    campaign="", sleep=waits.append)
            except Exception as e:  # noqa: BLE001
                got = e
        return got, enq.call_count, waits

    def test_a_busy_relay_is_asked_again(self):
        from automations.headshots import eco
        busy = eco.EcoError("relay refused: Lock timeout: another process")
        got, calls, waits = self._go([busy, "job-1"])
        self.assertEqual(got, "job-1")
        self.assertEqual(calls, 2)
        self.assertEqual(waits, [15])

    def test_gives_up_after_the_last_try_and_skips_waits_after(self):
        from automations.headshots import eco
        busy = eco.EcoError("relay didn't answer in 90s -- trying again")
        got, calls, _ = self._go([busy, busy, busy])
        self.assertIsInstance(got, eco.EcoError)
        self.assertEqual(calls, 3)
        got, calls, waits = self._go([busy])
        self.assertEqual((calls, waits), (1, []))

    def test_a_real_refusal_is_not_retried(self):
        from automations.headshots import eco
        got, calls, waits = self._go([eco.EcoError("relay refused: bad office")])
        self.assertEqual((calls, waits), (1, []))


if __name__ == "__main__":
    unittest.main()


class ARedoForAnEcoOfficeReplacesOnItsComputer(unittest.TestCase):

    def _redo(self, enqueue, office="omar"):
        cl = FakeSlack([{"ts": "100"}, REPLY])
        offices = dict(config.OFFICES, omar=ECO)
        with mock.patch.object(R, "_client", return_value=cl), \
                mock.patch.object(R.config, "OFFICES", offices), \
                mock.patch.object(R, "_week_anchors",
                                  return_value=[{"ts": "100"}]), \
                mock.patch.object(R, "_download_image", return_value=b"x"), \
                mock.patch.object(R, "process_one",
                                  return_value=Path(__file__)), \
                mock.patch.object(eco, "enqueue", enqueue), \
                mock.patch.object(R, "_ov_upload_note") as lucy_upload:
            res = R.redo("John Smith", dry_run=False, office=office)
        return cl, res, lucy_upload

    @mock.patch.object(config, "ECO_REDO_READY", True)
    def test_the_job_is_a_replace_and_lucy_never_uploads(self):
        enq = mock.Mock(return_value="job-9")
        cl, res, lucy_upload = self._redo(enq)
        self.assertEqual(res["status"], "redone")
        self.assertTrue(enq.call_args.kwargs["replace"])
        lucy_upload.assert_not_called()
        self.assertIn("replacing", cl.files[0]["initial_comment"])

    def test_an_unknown_office_is_refused(self):
        _, res, _ = self._redo(mock.Mock(), office="nobody")
        self.assertEqual(res["status"], "unknown_office")

    def test_a_replaced_answer_says_replaced(self):
        line = eco.result_line({"name": "X", "result": {
            "status": "uploaded", "verified": True, "replaced": True}})
        self.assertIn("replaced", line)


class APlainReplyIsTheWayIn(unittest.TestCase):
    """Megan 2026-11-17: "go back to the way that it was" — a reply with the
    photo and the person's name, no button."""

    def test_a_loose_photo_and_name_is_processed(self):
        cl, state = FakeSlack([{"ts": "100"}, LOOSE]), {}
        enq = mock.Mock(return_value="job-1")
        _run_scan(cl, state, enq)
        self.assertEqual(enq.call_args.args[1], "John Smith")
        self.assertIn("John Smith", cl.files[0]["initial_comment"])
        self.assertTrue(state["omar:102"]["done"])
        BUTTON.assert_not_called()

    def test_a_photo_with_no_name_is_asked_once_and_no_button(self):
        state = {}
        noname = {"ts": "103", "user": "UREP", "text": "here you go",
                  "files": [{"mimetype": "image/jpeg", "name": "a.jpg"}]}
        cl = FakeSlack([{"ts": "100"}, noname])
        _run_scan(cl, state, mock.Mock())
        self.assertEqual(len(cl.posts), 1)
        self.assertIn("who is it?", cl.posts[0]["text"])
        _run_scan(FakeSlack([{"ts": "100"}, noname]), state, mock.Mock())
        BUTTON.assert_not_called()

    def test_a_photo_plus_redo_replaces(self):
        msgs = [{"ts": "100"},
                {"ts": "106", "user": "ULEAD", "text": "redo Jane Doe",
                 "files": [{"mimetype": "image/jpeg", "name": "a.jpg"}]}]
        enq = mock.Mock(return_value="job-1")
        with mock.patch.object(config, "ECO_REDO_READY", True):
            _run_scan(FakeSlack(msgs), {}, enq)
        self.assertEqual(enq.call_args.args[1], "Jane Doe")
        self.assertTrue(enq.call_args.kwargs["replace"])

    def test_a_typed_redo_with_no_photo_asks_for_a_new_photo(self):
        msgs = [{"ts": "100"}, {"ts": "105", "user": "ULEAD", "text": "redo Jane Doe"}]
        cl, enq = FakeSlack(msgs), mock.Mock()
        _run_scan(cl, {}, enq)
        enq.assert_not_called()
        BUTTON.assert_not_called()
        self.assertIn("NEW photo", cl.posts[0]["text"])

    def test_a_form_post_from_an_old_button_still_works(self):
        enq = mock.Mock(return_value="job-1")
        _run_scan(FakeSlack([{"ts": "100"}, REPLY]), {}, enq)
        self.assertEqual(enq.call_args.args[1], "John Smith")
        self.assertFalse(enq.call_args.kwargs["replace"])

    def test_ordinary_chatter_gets_nothing(self):
        cl = FakeSlack([{"ts": "100"}, {"ts": "105", "text": "thanks Lucy!"}])
        _run_scan(cl, {}, mock.Mock())
        self.assertEqual(cl.posts, [])
        BUTTON.assert_not_called()


class AlreadyAnsweredInThisThread(unittest.TestCase):
    """Taking the 📸 form off (Megan 2026-11-17) made the plain replies it
    had brushed aside readable again -- and most of them had since gone
    through the form and been answered. A second headshot for the same person
    is not posted unless the reply asks for a redo."""

    def _answer(self, name, ts="104"):
        return {"ts": ts, "user": "ULUCY", "bot_id": "B9",
                "text": f"<@UREP> *{name}* \u2014 headshot ready \u2935\nOwnerVille: ok \u2705"}

    def test_a_second_copy_of_an_answered_name_is_skipped(self):
        cl = FakeSlack([{"ts": "100"}, LOOSE, self._answer("John Smith")])
        enq = mock.Mock()
        _run_scan(cl, {}, enq)
        enq.assert_not_called()
        self.assertEqual(cl.files, [])

    def test_a_middle_name_is_the_same_person(self):
        loose = dict(LOOSE, text="John Robert Smith")
        cl = FakeSlack([{"ts": "100"}, loose, self._answer("John Smith")])
        _run_scan(cl, {}, mock.Mock())
        self.assertEqual(cl.files, [])

    def test_a_redo_is_still_done(self):
        loose = dict(LOOSE, text="redo John Smith")
        cl = FakeSlack([{"ts": "100"}, loose, self._answer("John Smith")])
        enq = mock.Mock(return_value="j")
        with mock.patch.object(config, "ECO_REDO_READY", True):
            _run_scan(cl, {}, enq)
        self.assertTrue(enq.call_args.kwargs["replace"])

    def test_someone_else_is_unaffected(self):
        cl = FakeSlack([{"ts": "100"}, LOOSE, self._answer("Jane Doe")])
        enq = mock.Mock(return_value="j")
        _run_scan(cl, {}, enq)
        self.assertEqual(enq.call_args.args[1], "John Smith")


class LucyAnswersThePhotoShePickedUp(unittest.TestCase):
    """Megan 2026-11-17 wanted the answer ON the submission. Slack has no
    thread inside a thread, so the post names the person who sent the photo
    and links their message (which Slack quotes underneath)."""

    def test_the_post_opens_with_the_submitter_and_has_no_link(self):
        # Megan 2026-11-30: "too much being posted ... no link".
        cl = FakeSlack([{"ts": "100"}, LOOSE])
        _run_scan(cl, {}, mock.Mock(return_value="j"))
        c = cl.files[0]["initial_comment"]
        self.assertTrue(c.startswith("<@UREP> "), c)
        self.assertNotIn("https://slack/p102", c)
        self.assertNotIn("their photo", c)

    def test_a_form_post_credits_the_person_not_jiraiya(self):
        cl = FakeSlack([{"ts": "100"}, REPLY])
        _run_scan(cl, {}, mock.Mock(return_value="j"))
        self.assertTrue(cl.files[0]["initial_comment"].startswith("<@UREP> "))

    def test_nobody_is_tagged_twice_when_it_needs_doing_by_hand(self):
        cl = FakeSlack([{"ts": "100"}, LOOSE])
        _run_scan(cl, {}, mock.Mock(side_effect=eco.EcoError("down")))
        c = cl.files[0]["initial_comment"]
        self.assertEqual(c.count("<@UREP>"), 1, c)
        self.assertIn("by hand", c)


class TheAddHeadshotForm(unittest.TestCase):
    """Megan 2026-11-09: regulate headshot uploads like the New post form."""

    from automations.headshots import form as F

    def _post(self, line):
        return {"ts": "110", "user": self.F.JIRAIYA, "bot_id": "B1",
                "text": line,
                "files": [{"mimetype": "image/jpeg", "name": "photo.jpg"}]}

    def test_a_form_post_is_read_by_its_fixed_line(self):
        cl, state = FakeSlack([{"ts": "100"},
                               self._post(self.F.line("maria", "lopez", "U1", False))]), {}
        enq = mock.Mock(return_value="j")
        _run_scan(cl, state, enq)
        self.assertEqual(enq.call_args.args[1], "Maria Lopez")
        self.assertFalse(enq.call_args.kwargs["replace"])

    def test_until_the_release_an_office_redo_is_by_hand(self):
        cl, state = FakeSlack([{"ts": "100"},
                               self._post(self.F.line("Maria", "Lopez", "U1", True))]), {}
        enq = mock.Mock(return_value="j")
        with mock.patch.object(config, "ECO_REDO_READY", False):
            _run_scan(cl, state, enq)
        enq.assert_not_called()
        self.assertIn("Owner Submitted", cl.files[0]["initial_comment"])

    @mock.patch.object(config, "ECO_REDO_READY", True)
    def test_the_redo_box_replaces(self):
        cl, state = FakeSlack([{"ts": "100"},
                               self._post(self.F.line("Maria", "Lopez", "U1", True))]), {}
        enq = mock.Mock(return_value="j")
        _run_scan(cl, state, enq)
        self.assertTrue(enq.call_args.kwargs["replace"])

    def test_anyone_else_writing_the_line_is_not_the_form(self):
        msg = self._post(self.F.line("Maria", "Lopez", "U1", True))
        msg["user"] = "USOMEONE"
        self.assertIsNone(self.F.parse(msg))

    def test_the_form_refuses_two_photos_and_missing_names(self):
        img = {"mimetype": "image/jpeg"}
        errs = self.F.problems({"files": [img, img], "first": "", "last": "Lopez",
                                "redo": False})
        self.assertIn("photo", errs)
        self.assertIn("first", errs)
        self.assertEqual(self.F.problems({"files": [img], "first": "Maria",
                                          "last": "Lopez", "redo": False}), {})


class ByHandTagsWhoSubmittedAndTheAdmin(unittest.TestCase):
    """Megan 2026-11-10: a "do it by hand" line must tag the submitter and
    the office's headshot admin (Raf's = Alisson Rodriguez)."""

    def test_raf_admin_is_alisson(self):
        self.assertEqual(config.OFFICES["raf"].admin_slack_id, "U0BBG374GE9")

    def test_a_by_hand_note_tags_both_once(self):
        t = R.by_hand_tags(R.NOT_UPLOADED, "UREP", "UADMIN")
        self.assertIn("<@UREP> <@UADMIN>", t)
        self.assertEqual(R.by_hand_tags("x by hand", "UA", "UA").count("<@UA>"), 1)

    def test_the_tags_ride_on_the_same_line(self):
        # 2026-11-30: one line per outcome, no second sentence.
        t = R.by_hand_tags(R.NOT_UPLOADED, "UREP", "UADMIN", already=("UREP",))
        self.assertEqual(t, ", <@UADMIN>")
        self.assertEqual(R.by_hand_tags(R.NOT_UPLOADED, "UREP", "",
                                        already=("UREP",)), "")

    def test_a_good_upload_tags_nobody(self):
        self.assertEqual(R.by_hand_tags("\nOwnerVille: uploaded ✅", "U1", "U2"), "")

    def test_the_form_submitter_is_the_person_not_jiraiya(self):
        from automations.headshots import form as F
        msg = {"user": F.JIRAIYA, "text": F.line("Ana", "Diaz", "UREP", False)}
        self.assertEqual(F.submitter(msg), "UREP")

    def test_an_office_computer_failure_tags_the_submitter_and_admin(self):
        cl = FakeSlack([])
        r = {"job_id": "j1", "office": "omar", "name": "Ana Diaz",
             "channel": "CO", "thread_ts": "100",
             "result": {"status": "not_found"}}
        with mock.patch.object(eco, "results", return_value=[r]), \
                mock.patch.object(eco, "mark_posted"):
            eco.post_results(cl, dry_run=False,
                             tags=lambda x: R.by_hand_tags(eco.result_line(x),
                                                           "UREP", "UADM"))
        self.assertIn("<@UREP> <@UADM>", cl.posts[0]["text"])
