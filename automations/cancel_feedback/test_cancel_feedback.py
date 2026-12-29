"""Phone normalization, name handling, and cancel/disconnect dedup. Offline."""
from __future__ import annotations

import unittest

from automations.cancel_feedback import config as C
from automations.cancel_feedback import source as S


def _cx(name, phone, owner="Aya Al-Khafaji", rep="Rep A"):
    return {"Customer Name": name, "Customer Phone": phone, "_owner": owner,
            "Rep": rep, "Status Date": "11/16/2026"}


def _dx(name, phone, owner="Aya Al-Khafaji", rep="Rep A", reason="Non-payment"):
    d = _cx(name, phone, owner, rep)
    d["Eligibility Reason"] = reason
    return d


class TestPhone(unittest.TestCase):
    def test_ten_digits(self):
        self.assertEqual(S.normalize_phone("214-845-6450"), "+12148456450")

    def test_leading_one(self):
        self.assertEqual(S.normalize_phone("1 (214) 845-6450"), "+12148456450")

    def test_blank_and_bad(self):
        for bad in ("", "   ", "555-1234", "abc", "0123456789", "211-555-0000"):
            self.assertIsNone(S.normalize_phone(bad), bad)


class TestName(unittest.TestCase):
    def test_first_token_titlecased(self):
        self.assertEqual(S.first_name("JOHN DOE"), "John")
        self.assertEqual(S.first_name("maria-elena cruz"), "Maria-elena")

    def test_empty(self):
        self.assertEqual(S.first_name(""), "there")

    def test_render_uses_first(self):
        msg = C.render(S.first_name("John Doe"))
        self.assertIn("Hi John,", msg)
        self.assertNotIn("Reply STOP", msg)   # no opt-out line, by request


class TestUnify(unittest.TestCase):
    def test_dedup_by_phone_merges_kind(self):
        out = S.unify([_cx("John Doe", "214-555-0001")],
                      [_dx("John Doe", "(214) 555-0001", reason="Price")])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["kind"], "cancel+disconnect")
        self.assertEqual(out[0]["reason"], "Price")   # disconnect reason kept

    def test_separate_numbers_separate_rows(self):
        out = S.unify([_cx("A", "214-555-0001")], [_dx("B", "214-555-0002")])
        self.assertEqual(len(out), 2)

    def test_unusable_phone_dropped(self):
        out = S.unify([_cx("No Phone", "")],
                      [_dx("Bad", "12")])
        self.assertEqual(out, [])

    def test_cancel_only_has_no_reason(self):
        out = S.unify([_cx("Solo", "214-555-0009")], [])
        self.assertEqual(out[0]["kind"], "cancel")
        self.assertEqual(out[0]["reason"], "")
        self.assertEqual(out[0]["first"], "Solo")


class TestScope(unittest.TestCase):
    def test_test_scope_is_rafael_only(self):
        self.assertEqual(C.owners_for_scope("test"), {"Rafael Hidalgo"})

    def test_full_scope_is_captainship_without_starr(self):
        try:
            full = C.owners_for_scope("full")
        except ModuleNotFoundError as e:   # Tableau browser dep (Lucy-only)
            self.skipTest("source roster dep not installed locally: %s" % e)
        self.assertIn("Rafael Hidalgo", full)
        self.assertIn("Aya Al-Khafaji", full)
        self.assertGreater(len(full), 20)
        self.assertNotIn("Jason Strid", full)     # Starr is a different captainship
        self.assertNotIn("Sahil Multani", full)

    def test_sahil_scope_is_sahil_only(self):
        try:
            sahil = C.owners_for_scope("sahil")
        except ModuleNotFoundError as e:   # Tableau browser dep (Lucy-only)
            self.skipTest("source roster dep not installed locally: %s" % e)
        self.assertEqual(sahil, {"Sahil Multani"})

    def test_omar_scope_is_omar_only(self):
        self.assertEqual(C.owners_for_scope("omar"), {"Omar Mohamad", "Omar Mohammad"})

    def test_new_offices_scope(self):
        self.assertEqual(C.owners_for_scope("new-offices"),
                         {"Ryan Mcspadden", "Vincent Dodson", "Hasan Salame"})

    def test_all_scope_is_captainship_plus_sahil_and_omar(self):
        try:
            full, allo = C.owners_for_scope("full"), C.owners_for_scope("all")
        except ModuleNotFoundError as e:   # Tableau browser dep (Lucy-only)
            self.skipTest("source roster dep not installed locally: %s" % e)
        self.assertEqual(allo, full | C.NEW_OFFICE_OWNERS | {
            "Sahil Multani", "Omar Mohamad", "Omar Mohammad"})
        self.assertNotIn("Jason Strid", allo)     # Starr still out


class TestSelect(unittest.TestCase):
    def _c(self, phone, name="Cust"):
        return {"phone": phone, "customer_name": name, "first": name, "rep": "",
                "owner": "Rafael Hidalgo", "kind": "cancel", "reason": ""}

    def test_skips_already_texted_and_opted_out(self):
        from automations.cancel_feedback import run as R
        customers = [self._c("+12148450001", "A"), self._c("+12148450002", "B"),
                     self._c("+12148450003", "C")]
        to_text, skipped = R.select_recipients(
            customers, texted={"+12148450002"}, opted={"+12148450003"})
        self.assertEqual([c["customer_name"] for c in to_text], ["A"])
        self.assertEqual({why for _, why in skipped}, {"already-texted", "opted-out"})


class TestQuietHours(unittest.TestCase):
    def test_window(self):
        import datetime as dt
        from automations.cancel_feedback import run as R
        base = dt.datetime(2026, 11, 17)
        self.assertFalse(R._within_quiet_hours(base.replace(hour=7)))
        self.assertTrue(R._within_quiet_hours(base.replace(hour=8)))
        self.assertTrue(R._within_quiet_hours(base.replace(hour=20)))
        self.assertFalse(R._within_quiet_hours(base.replace(hour=21)))


class TestOptOut(unittest.TestCase):
    def test_keywords(self):
        from automations.cancel_feedback import ringcentral as rc
        for yes in ("STOP", "stop.", "Stop", "unsubscribe", "Cancel", "quit"):
            self.assertTrue(rc.is_opt_out(yes), yes)
        for no in ("The install never showed", "price was too high", ""):
            self.assertFalse(rc.is_opt_out(no), no)


class TestConfusedClassifier(unittest.TestCase):
    def test_confused_questions_match(self):
        from automations.cancel_feedback import classify
        for yes in (
            "what do you mean it didn't go as planned",
            "What does that mean?",
            "wdym",
            "I didn't cancel anything",
            "we never disconnected our service",
            "huh?",
            "who is this",
            "I'm confused, what order?",
            "I don't understand this text",
        ):
            self.assertTrue(classify.looks_confused(yes), yes)

    def test_sorted_out_or_just_has_service_does_not_match(self):
        # Dylan 2026-12-29: only when they don't know what happened or ask.
        from automations.cancel_feedback import classify
        for no in (
            "The reps when to fast explain everything once he was done I was "
            "confused. I call to cancel but the reps that call me back explain "
            "everything so I could understand it so now I'm good.",
            "Everything is good now", "I\u2019m all set thanks",
            "my wifi is working fine", "I still have internet though",
            "Yes I have service but I have had many issues with it",
            "So what happened is a sales rep came to my door",
            "Yeah I cancelled it..", "I didn't cancel, it's all fixed now",
        ):
            self.assertFalse(classify.should_explain(no), no)

    def test_asking_wins_over_working(self):
        from automations.cancel_feedback import classify
        for yes in (
            "it is working fine. I don\u2019t understand why you said something "
            "is wrong with my order. Explain to me.",
            "Can you elaborate more. What do you mean?",
            "Is it canceled ?", "Is there an issue with the order?",
            "What are you talking about. As far as I know it went through.",
        ):
            self.assertTrue(classify.should_explain(yes), yes)

    def test_real_feedback_does_not_match(self):
        from automations.cancel_feedback import classify
        for no in (
            "the price was too high",
            "found a better deal with spectrum",
            "nobody ever came to install it",
            "too expensive for what you get",
            "",
            "   ",
            "thanks for checking in",
        ):
            self.assertFalse(classify.looks_confused(no), no)


class TestReasonGuard(unittest.TestCase):
    """A reply that gives a reason is feedback, never an explanation trigger —
    even when it also contains a confused-sounding phrase."""

    def test_gives_reason_true(self):
        from automations.cancel_feedback import classify
        for yes in (
            "I switched to spectrum",
            "it was too expensive",
            "nobody showed up to install it",
            "I changed my mind",
            "we moved to a new place",
            "found a cheaper plan",
            "cancelled because the price went up",
            "the installer never showed",
        ):
            self.assertTrue(classify.gives_reason(yes), yes)

    def test_gives_reason_false_for_pure_confusion(self):
        from automations.cancel_feedback import classify
        for no in (
            "what do you mean it didn't go as planned",
            "I didn't cancel anything",
            "I'm confused",
            "who is this",
            "",
        ):
            self.assertFalse(classify.gives_reason(no), no)

    def test_should_explain_blocks_mixed_reason_messages(self):
        from automations.cancel_feedback import classify
        # confused phrase + a reason in the same message -> do NOT explain
        for no in (
            "nobody showed up, what do you mean?",
            "I switched to spectrum, not sure what you mean",
            "what happened was the price was too high",
            "I'm confused but honestly I just changed my mind",
        ):
            self.assertFalse(classify.should_explain(no), no)

    def test_should_explain_true_for_genuine_confusion(self):
        from automations.cancel_feedback import classify
        for yes in (
            "what do you mean it didn't go as planned",
            "I didn't cancel the order. Not sure what you mean?",
            "I'm confused, I thought I had an appointment today",
            "wdym?",
        ):
            self.assertTrue(classify.should_explain(yes), yes)


class TestExplanationWording(unittest.TestCase):
    def test_status_phrase_by_kind(self):
        self.assertEqual(C._status_phrase("cancel"), "cancelled")
        self.assertEqual(C._status_phrase("disconnect"), "disconnected")
        self.assertEqual(C._status_phrase("cancel+disconnect"),
                         "cancelled and then disconnected")
        self.assertEqual(C._status_phrase(""), "cancelled or disconnected")

    def test_cancel_wording_asks_about_existing_service(self):
        msg = C.render_explanation("cancel", "Maurice")
        self.assertIn("Hi Maurice,", msg)
        self.assertIn("cancelled", msg)
        self.assertIn("existing", msg)          # the "already existing service" cause
        self.assertIn("{first}", C.EXPLAIN_TEMPLATE_CANCEL)  # template still a template
        self.assertNotIn("{first}", msg)        # ...but rendered has no placeholder

    def test_disconnect_wording_is_the_simpler_one(self):
        msg = C.render_explanation("disconnect", "Maria")
        self.assertIn("Hi Maria,", msg)
        self.assertIn("disconnected", msg)
        self.assertNotIn("existing AT&T", msg)  # no cancel-specific cause

    def test_cancel_plus_disconnect_uses_cancel_wording(self):
        msg = C.render_explanation("cancel+disconnect", "Sam")
        self.assertIn("existing", msg)          # a cancel present -> cancel wording

    def test_unknown_kind_falls_back_to_cancel(self):
        msg = C.render_explanation("", "Dana")
        self.assertIn("existing", msg)

    def test_render_explanation_blank_name(self):
        msg = C.render_explanation("cancel", "")
        self.assertIn("Hi there,", msg)


class TestSelectExplanations(unittest.TestCase):
    def _reply(self, phone, text, mid, t="2026-12-10T10:00:00.000Z"):
        return {"phone": phone, "text": text, "id": mid, "time": t, "read": False}

    def _meta(self):
        return {
            "+12148450001": {"customer": "Ann A", "owner": "Rafael Hidalgo",
                             "kind": "cancel", "rep": "R"},
            "+12148450002": {"customer": "Bob B", "owner": "Rafael Hidalgo",
                             "kind": "disconnect", "rep": "R"},
        }

    def test_picks_only_confused_texted_not_opted_not_explained(self):
        from automations.cancel_feedback import run as R
        replies = [
            self._reply("+12148450001", "what do you mean?", "m1"),      # confused -> yes
            self._reply("+12148450002", "price was too high", "m2"),     # feedback  -> no
            self._reply("+19999999999", "what do you mean?", "m3"),      # not texted -> no
        ]
        out = R.select_explanations(replies, self._meta(), opted=set(), explained=set())
        self.assertEqual([r["phone"] for r in out], ["+12148450001"])

    def test_skips_when_a_later_reply_says_sorted(self):
        from automations.cancel_feedback import run as R
        replies = [
            self._reply("+12148450001", "I'm confused, what do you mean?", "m1"),
            self._reply("+12148450001", "Got it, all good now", "m2"),
        ]
        self.assertEqual(R.select_explanations(
            replies, self._meta(), opted=set(), explained=set()), [])

    def test_skips_opted_and_already_explained(self):
        from automations.cancel_feedback import run as R
        replies = [self._reply("+12148450001", "huh? I didn't cancel", "m1"),
                   self._reply("+12148450002", "what does that mean", "m2")]
        out = R.select_explanations(replies, self._meta(),
                                    opted={"+12148450001"},
                                    explained={"+12148450002"})
        self.assertEqual(out, [])

    def test_skips_phone_that_gave_a_reason_in_any_message(self):
        from automations.cancel_feedback import run as R
        # Same phone: an earlier message gives a reason, a later one looks confused.
        replies = [
            self._reply("+12148450001", "I switched to spectrum", "m1",
                        "2026-12-10T09:00:00.000Z"),
            self._reply("+12148450001", "wait what do you mean though", "m2",
                        "2026-12-10T10:00:00.000Z"),
            self._reply("+12148450002", "what do you mean?", "m3"),
        ]
        out = R.select_explanations(replies, self._meta(), opted=set(), explained=set())
        self.assertEqual([r["phone"] for r in out], ["+12148450002"])

    def test_skips_phones_dylan_already_replied_to(self):
        from automations.cancel_feedback import run as R
        replies = [self._reply("+12148450001", "what do you mean", "m1"),
                   self._reply("+12148450002", "huh? I didn't cancel", "m2")]
        responded = {"+12148450001"}   # Dylan already texted this one back
        out = R.select_explanations(replies, self._meta(), opted=set(),
                                    explained=set(), responded=responded)
        self.assertEqual([r["phone"] for r in out], ["+12148450002"])

    def test_one_per_phone_latest_wins(self):
        from automations.cancel_feedback import run as R
        replies = [
            self._reply("+12148450001", "what do you mean", "m1", "2026-12-10T09:00:00.000Z"),
            self._reply("+12148450001", "no really I'm confused", "m2", "2026-12-10T12:00:00.000Z"),
        ]
        out = R.select_explanations(replies, self._meta(), opted=set(), explained=set())
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["id"], "m2")   # latest confused reply kept


class TestAlreadyResponded(unittest.TestCase):
    def _in(self, phone, t):
        return {"phone": phone, "text": "x", "id": "i"+t, "time": t, "read": False}

    def _out(self, phone, t):
        return {"phone": phone, "text": "y", "id": "o"+t, "time": t}

    def test_last_message_outbound_means_responded(self):
        from automations.cancel_feedback import run as R
        replies = [self._in("+12148450001", "2026-12-10T09:00:00.000Z")]
        outbound = [self._out("+12148450001", "2026-12-10T10:00:00.000Z")]
        self.assertEqual(R.already_responded(replies, outbound), {"+12148450001"})

    def test_newer_inbound_than_reply_means_not_responded(self):
        from automations.cancel_feedback import run as R
        replies = [self._in("+12148450001", "2026-12-10T11:00:00.000Z")]   # after his reply
        outbound = [self._out("+12148450001", "2026-12-10T10:00:00.000Z")]
        self.assertEqual(R.already_responded(replies, outbound), set())

    def test_no_outbound_means_not_responded(self):
        from automations.cancel_feedback import run as R
        replies = [self._in("+12148450001", "2026-12-10T09:00:00.000Z")]
        self.assertEqual(R.already_responded(replies, []), set())



class OfficeSheetsTest(unittest.TestCase):
    def setUp(self):
        from automations.cancel_feedback import office_sheets as O
        self.O = O
        self.vals = [
            ["Rep", "Customer Name", "Status Date", "Customer Phone", "Feedback"],
            ["A", "X", "11/20/2026", "919-222-3333", ""],
            ["B", "X", "12/10/2026", "(919) 222-3333", ""],       # newer row, same phone
            ["C", "Y", "12/01/2026", "919-444-5555", "typed by hand"],
            ["D", "Z", "12/01/2026", "919-666-7777", ""],
        ]

    def test_fills_newest_row_and_keeps_typed_text(self):
        reps = {"+19192223333": ["Text reply 12/17: too pricey"],
                "+19194445555": ["Text reply 12/17: moved"]}
        got = {(r, c): t for r, c, t in self.O.plan_updates(self.vals, reps)}
        self.assertEqual(got, {(3, 5): "Text reply 12/17: too pricey",
                               (4, 5): "typed by hand\nText reply 12/17: moved"})

    def test_rerun_changes_nothing(self):
        self.vals[2][4] = "Text reply 12/17: too pricey"
        reps = {"+19192223333": ["Text reply 12/17: too pricey"]}
        self.assertEqual(self.O.plan_updates(self.vals, reps), [])

    def test_replies_by_owner_skips_optouts_and_other_offices(self):
        rows = [
            {"Owner": "Sahil Multani", "Phone": "919-222-3333", "Feedback": "STOP",
             "Opted Out": "yes", "Received At": "2026-12-17T10:00:00"},
            {"Owner": "Sahil Multani", "Phone": "919-222-3333", "Feedback": "too  pricey",
             "Opted Out": "", "Received At": "2026-12-17T11:00:00"},
            {"Owner": "Rafael Hidalgo", "Phone": "919-888-2222", "Feedback": "meh",
             "Opted Out": "", "Received At": "2026-12-17T11:00:00"},
        ]
        got = self.O.replies_by_owner(rows)
        self.assertEqual(got, {"Sahil Multani": {"+19192223333": ["Text reply 12/17: too pricey"]}})


class TestBadNumber(unittest.TestCase):
    """2026-12-20: +13228640455 (area code 322 doesn't exist) failed the run
    every time — a bad number is order data, not a failed run, and never retried."""
    ERR = {"errorCode": "InvalidParameter",
           "message": "Parameter [to.phoneNumber] value has invalid value: "
                      "PstnPhoneNumber{original='+13228640455', countryCode='1'}"}

    def test_recognised(self):
        from automations.cancel_feedback import ringcentral as rc
        self.assertTrue(rc.is_bad_number(self.ERR))

    def test_other_errors_still_fail(self):
        from automations.cancel_feedback import ringcentral as rc
        self.assertFalse(rc.is_bad_number(None))
        self.assertFalse(rc.is_bad_number({"errorCode": "CMN-401", "message": "token"}))
        self.assertFalse(rc.is_bad_number({"errorCode": "InvalidParameter",
                                           "message": "Parameter [from.phoneNumber] bad"}))

    def test_run_stays_green_and_logs_bad_number(self):
        from unittest import mock
        from automations.cancel_feedback import run as R
        from automations.cancel_feedback import ringcentral as rc
        cust = {"phone": "+13228640455", "first": "Ana", "customer_name": "Ana X",
                "kind": "cancel", "reason": "", "rep": "Rep A", "owner": "O"}
        logged = []
        with mock.patch.object(R.source, "gather", return_value=[cust]), \
             mock.patch.object(R.flog, "already_texted_phones", return_value=set()), \
             mock.patch.object(R.flog, "opted_out_phones", return_value=set()), \
             mock.patch.object(R.flog, "record_outreach",
                               side_effect=lambda e, log=None: logged.extend(e)), \
             mock.patch.object(R, "_within_quiet_hours", return_value=True), \
             mock.patch.object(R.C, "rc_creds", return_value={"send_from": "+1"}), \
             mock.patch.object(rc, "get_access_token", return_value="t"), \
             mock.patch.object(rc, "send", return_value=(False, None, self.ERR)), \
             mock.patch.object(R.time, "sleep"):
            code = R.run("test", dry_run=False, log=lambda *a: None)
        self.assertEqual(code, 0)
        self.assertEqual(logged[0]["status"], "bad number")


if __name__ == "__main__":
    unittest.main()
