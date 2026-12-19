import unittest
from unittest import mock

from automations.rc_contact_sync import send_text as S

BOOK = [{"firstName": "John", "lastName": "Coward", "mobilePhone": "+12147739399"},
        {"firstName": "John", "lastName": "Coward - Line 2", "mobilePhone": "+19722225000"},
        {"firstName": "JOHN", "lastName": "COWARD", "mobilePhone": "+12147739399"},
        {"firstName": "John", "lastName": "Smith", "mobilePhone": "+12145550000"}]


class Pick(unittest.TestCase):
    def test_main_contact_not_the_line_contacts(self):
        found = S.main_contacts(BOOK, ["John", "Coward"])
        self.assertEqual(list(found), ["John Coward"])          # the two spellings are one person
        self.assertEqual(len(found["John Coward"]), 1)
        self.assertTrue(S.pick_number(found).endswith("2147739399"))

    def test_ambiguous_or_missing_sends_nothing(self):
        self.assertIsNone(S.pick_number(S.main_contacts(BOOK, ["John"])))      # Coward and Smith
        self.assertIsNone(S.pick_number(S.main_contacts(BOOK, ["Nobody"])))

    def test_to_must_be_one_of_the_customers_own_numbers(self):
        self.assertTrue(S.own_number(BOOK, ["John", "Coward"], "972-222-5000").endswith("9722225000"))
        self.assertIsNone(S.own_number(BOOK, ["John", "Coward"], "214-555-0000"))   # John Smith's
        self.assertIsNone(S.own_number(BOOK, ["John", "Coward"], ""))


class WithRep(unittest.TestCase):
    """12/19: a rep who is only on the Daily Update was "no number", while the
    wrap-up and delivered texts reach the same rep every day."""

    def _run(self, daily):
        from automations.rc_contact_sync import wrapup
        sent = []
        with mock.patch.object(S.C, "rc_creds", lambda: {"contacts_extension_id": 1}), \
                mock.patch.object(S.RC, "token_info", lambda c: {"access_token": "t"}), \
                mock.patch.object(S.RC, "identity", lambda i: "x"), \
                mock.patch.object(S.RC, "assert_identity", lambda *a: None), \
                mock.patch.object(S.RC, "address_book", lambda *a: BOOK), \
                mock.patch.object(S.RC, "sender_number", lambda t: "+19450000000"), \
                mock.patch.object(S.RC, "send_group_mms", lambda t, f, to, x: sent.append(to) or {}), \
                mock.patch.object(wrapup, "resolve_reps_google", lambda n, log=print: {}), \
                mock.patch.object(wrapup, "resolve_reps_daily_update", lambda n, log=print: daily):
            rc = S.run("John Coward", "hi", live=True, rep="Pat Seller", log=lambda *a: None)
        return rc, sent

    def test_rep_found_on_the_daily_update_is_on_the_thread(self):
        rc, sent = self._run({"Pat Seller": "+12145557777"})
        self.assertEqual(rc, 0)
        self.assertEqual(sent[0][1], "+12145557777")

    def test_rep_found_nowhere_sends_nothing(self):
        self.assertEqual(self._run({}), (1, []))


if __name__ == "__main__":
    unittest.main()
