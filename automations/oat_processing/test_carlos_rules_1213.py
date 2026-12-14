"""Carlos's three rules of 2026-12-13 for his own office's resume push.

1. "if resume or indeed account doesnt have it then yes youre good to remove for
   no contact. these should be rare. more than one in a week dont do it and let
   me check."
2. "once basically everything is done you can keep trying to send"
3. "every pass remove google and indeed no reply notices if you read through it
   and can see its not an applicant applying"

Run:  PYTHONPATH=. python -m unittest automations.oat_processing.test_carlos_rules_1213
"""
from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.oat_processing import config, octo_lookup as O, phone_lookups as PL, run
from automations.oat_processing.classify import Applicant


class IndeedNoNumberRecord(unittest.TestCase):
    def setUp(self):
        self.p = Path(tempfile.mkdtemp()) / O.MISSING_NAME
        self.today = dt.date(2026, 12, 13)

    def test_only_opened_profile_statuses_count(self):
        O.save_missing([
            {"name": "Pat Sample", "account": "a@kineticmarketingpartners.com", "status": "no_call_button"},
            {"name": "Lee Other", "domain": "peaksalesstrategiestx.com", "status": "popup_no_number"},
            {"name": "Sam Away", "domain": "peaksalesstrategiestx.com", "status": "not_in_list"},
            {"name": "Kim Out", "domain": "peaksalesstrategiestx.com", "status": "signed_out"},
        ], self.today, self.p)
        self.assertEqual(O.says_no_number("Pat Sample", "x@kineticmarketingpartners.com", self.p, self.today),
                         "no_call_button")
        self.assertEqual(O.says_no_number("lee other", "peaksalesstrategiestx.com", self.p, self.today),
                         "popup_no_number")
        self.assertEqual(O.says_no_number("Sam Away", "peaksalesstrategiestx.com", self.p, self.today), "")
        self.assertEqual(O.says_no_number("Kim Out", "peaksalesstrategiestx.com", self.p, self.today), "")
        self.assertEqual(O.says_no_number("Pat Sample", "x@otherdomain.com", self.p, self.today), "")

    def test_found_later_clears_and_old_rows_expire(self):
        O.save_missing([{"name": "Pat Sample", "domain": "k.com", "status": "no_call_button"}], self.today, self.p)
        O.save_missing([{"name": "Pat Sample", "domain": "k.com", "status": "found"}], self.today, self.p)
        self.assertEqual(O.says_no_number("Pat Sample", "k.com", self.p, self.today), "")
        O.save_missing([{"name": "Pat Sample", "domain": "k.com", "status": "no_call_button"}], self.today, self.p)
        self.assertEqual(O.says_no_number("Pat Sample", "k.com", self.p, self.today + dt.timedelta(days=8)), "")


class NoContactRemoval(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.a = Applicant(first_name="Pat", last_name="Sample",
                           account="team@kineticmarketingpartners.com")
        self.removed = []
        self.patches = [
            mock.patch.object(run, "_nocontact_path", lambda: self.d / "nocontact.json"),
            mock.patch.object(run, "_load_nophone_settled", lambda: {"pat sample": "2026-12-13"}),
            mock.patch.object(run, "_load_nophone_blocked", lambda: {}),
            mock.patch.object(PL, "_csv_path", lambda: self.d / "phone-lookups.csv"),
            mock.patch.object(run, "_perform_remove",
                              lambda page, pat=None: self.removed.append(pat) or True),
            mock.patch.object(run, "_log", lambda *x, **k: None),
            mock.patch.object(config, "REMOVE_NO_CONTACT_CONFIRMED", True, create=True),
            mock.patch.object(config, "PREFILL_ONLY", False, create=True),
        ]
        for p in self.patches:
            p.start()
        O.save_missing([{"name": "Pat Sample", "domain": "kineticmarketingpartners.com",
                         "status": "no_call_button"}], None, self.d / O.MISSING_NAME)

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def go(self, live=True):
        return run._maybe_remove_no_contact(object(), self.a, live, "pat sample")

    def test_both_halves_proven_removes_once_a_week(self):
        self.assertEqual(self.go(), "removed")
        self.assertEqual(self.removed, [run.NO_CONTACT_REASON])
        # a second person the same week is left for Carlos
        self.a = Applicant(first_name="Pat", last_name="Sample",
                           account="team@kineticmarketingpartners.com")
        self.assertEqual(self.go(), "")
        self.assertEqual(len(self.removed), 1)

    def test_last_weeks_removal_does_not_count(self):
        (self.d / "nocontact.json").write_text(json.dumps(
            [{"at": (dt.datetime.now() - dt.timedelta(days=8)).isoformat()}]))
        self.assertEqual(self.go(), "removed")

    def test_indeed_unproven_keeps_them(self):
        (self.d / O.MISSING_NAME).write_text("{}")
        self.assertEqual(self.go(), "")
        self.assertEqual(self.removed, [])

    def test_resume_unproven_keeps_them(self):
        with mock.patch.object(run, "_load_nophone_settled", lambda: {}), \
             mock.patch.object(run, "_load_nophone_blocked", lambda: {"pat sample": {"n": 2}}):
            self.assertEqual(self.go(), "")
        with mock.patch.object(run, "_load_nophone_settled", lambda: {}), \
             mock.patch.object(run, "_load_nophone_blocked", lambda: {"pat sample": {"n": 2, "dl_empty": True}}):
            self.assertEqual(self.go(), "removed")

    def test_never_in_prefill_dry_run_or_other_offices(self):
        with mock.patch.object(config, "PREFILL_ONLY", True):
            self.assertEqual(self.go(), "")
        self.assertEqual(self.go(live=False), "")
        with mock.patch.object(config, "REMOVE_NO_CONTACT_CONFIRMED", False):
            self.assertEqual(self.go(), "")
        self.assertEqual(self.removed, [])

    def test_a_number_on_the_record_is_never_removed(self):
        self.a.phone = "2145550100"
        self.assertEqual(self.go(), "")


class DownloadedResumeFlag(unittest.TestCase):
    def test_blocked_note_keeps_the_download_verdict(self):
        state = {}
        with mock.patch.object(run, "_load_nophone_blocked", lambda: state), \
             mock.patch.object(run, "_save_nophone_blocked", lambda: None), \
             mock.patch.object(run, "_mark_nophone_checked", lambda *a, **k: None):
            run._mark_nophone_blocked("pat sample", "blank viewer; download attempted (downloaded "
                                      "ResumeLONGFILENAMEHERE.pdf (28327B) but no phone in it)")
            self.assertTrue(state["pat sample"]["dl_empty"])
            run._mark_nophone_blocked("lee other", "blank viewer; download failed (click: Timeout)")
            self.assertFalse(state["lee other"]["dl_empty"])


class RetryWhenQueueSmall(unittest.TestCase):
    def test_skip_on_a_deep_queue_retry_on_a_small_one(self):
        a = Applicant(first_name="Pat", last_name="Sample")
        with mock.patch.object(run, "_load_unsent", lambda: {"pat sample": 2}), \
             mock.patch.object(run, "_log", lambda *x, **k: None):
            with mock.patch.object(run, "_QUEUE_AT_START", 140):
                self.assertEqual(run._skip_unsent(a), "unsent_skip")
            with mock.patch.object(run, "_QUEUE_AT_START", 4):
                self.assertEqual(run._skip_unsent(a), "")
            with mock.patch.object(run, "_QUEUE_AT_START", None):
                self.assertEqual(run._skip_unsent(a), "unsent_skip")


class NoReplyNotices(unittest.TestCase):
    def rec(self, **k):
        d = {"email": "", "fname": "", "lname": "", "phone": "", "cell": "", "subject": ""}
        d.update(k)
        return d

    def test_the_three_kinds_carlos_sent(self):
        self.assertTrue(run.is_noreply_notice(self.rec(
            email="workspace-noreply@google.com",
            subject="[Action Advised] Update privacy setting for Google Search services before Jan 12, 2027")))
        self.assertTrue(run.is_noreply_notice(self.rec(
            email="employers-noreply@mc.indeed.com", subject="2026 Hiring Insights. Ready when you are.")))
        # the unpaid-wages email: a real person, gmail -- never touched
        self.assertFalse(run.is_noreply_notice(self.rec(
            email="someone@gmail.com", fname="Robert", lname="M", phone="16785550100",
            subject="Urgent: Unpaid Wages for Work Performed")))

    def test_applicants_are_never_notices(self):
        self.assertFalse(run.is_noreply_notice(self.rec(
            email="conversation-abc@indeedemail.com",
            subject="[Action required] New application for Verizon Sales Representative")))
        self.assertFalse(run.is_noreply_notice(self.rec(
            email="no-reply@indeed.com", subject="New application for AT&T Sales Representative")))
        self.assertFalse(run.is_noreply_notice(self.rec(
            email="no-reply@indeed.com", subject="Your job update"),
            body="Jordan has applied to your AT&T Sales Representative job"))
        self.assertFalse(run.is_noreply_notice(self.rec(
            email="no-reply@indeed.com", fname="Jordan", subject="Update")))
        self.assertFalse(run.is_noreply_notice(self.rec(
            email="rep.name@indeed.com", subject="Boost your jobs this week")))
        self.assertFalse(run.is_noreply_notice(self.rec(
            email="noreply@notgoogle.com", subject="hello")))
        self.assertTrue(run.is_noreply_notice(self.rec(
            email="googleplay-noreply@google.com", subject="Policy update for your developer account")))


if __name__ == "__main__":
    unittest.main()


class EmailTypos(unittest.TestCase):
    def test_obvious_slips_are_fixed_and_bad_ones_skipped(self):
        self.assertEqual(run._clean_email("pat.sample7@gmail..com"), "pat.sample7@gmail.com")
        self.assertEqual(run._clean_email(" pat.sample@gmail.com. "), "pat.sample@gmail.com")
        self.assertEqual(run._clean_email("pat..sample@yahoo.com"), "pat.sample@yahoo.com")
        self.assertEqual(run._clean_email("pat sample@gmail.com"), "patsample@gmail.com")
        self.assertEqual(run._clean_email("pat@gmail"), "")
        self.assertEqual(run._clean_email("pat@@gmail.com"), "")
        self.assertEqual(run._clean_email("not an email"), "")

    def test_a_bad_address_is_never_typed(self):
        typed = []

        class Loc:
            def count(self): return 1
            def input_value(self): return "conversation-x@indeedemail.com"
            def click(self, **k): pass
            def fill(self, v): pass
            def press_sequentially(self, v, **k): typed.append(v)

        class Page:
            keyboard = mock.Mock()
            def locator(self, s): return mock.Mock(first=Loc())

        with mock.patch.object(run, "_log", lambda *x, **k: None):
            self.assertFalse(run._fill_email_field(Page(), "pat@gmail"))
            self.assertEqual(typed, [])
            self.assertTrue(run._fill_email_field(Page(), "pat.sample7@gmail..com"))
            self.assertEqual(typed, ["pat.sample7@gmail.com"])
