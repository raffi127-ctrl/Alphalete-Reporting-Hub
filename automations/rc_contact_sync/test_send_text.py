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

    def _run(self, daily, rep="Pat Seller"):
        from automations.rc_contact_sync import wrapup
        sent = []
        with mock.patch.object(S.C, "rc_creds", lambda: {"contacts_extension_id": 1}), \
                mock.patch.object(S.RC, "token_info", lambda c: {"access_token": "t"}), \
                mock.patch.object(S.RC, "identity", lambda i: "x"), \
                mock.patch.object(S.RC, "assert_identity", lambda *a: None), \
                mock.patch.object(S.RC, "address_book", lambda *a: BOOK), \
                mock.patch.object(S.RC, "sender_number", lambda t: "+19450000000"), \
                mock.patch.object(S.RC, "send_group_mms", lambda t, f, to, x, **k: sent.append(to) or {}), \
                mock.patch.object(wrapup, "resolve_reps_google", lambda n, log=print: {}), \
                mock.patch.object(wrapup, "resolve_reps_daily_update", lambda n, log=print: daily):
            rc = S.run("John Coward", "hi", live=True, rep=rep, log=lambda *a: None)
        return rc, sent

    def test_rep_found_on_the_daily_update_is_on_the_thread(self):
        rc, sent = self._run({"Pat Seller": "+12145557777"})
        self.assertEqual(rc, 0)
        self.assertEqual(sent[0][1], "+12145557777")

    def test_rep_found_nowhere_sends_nothing(self):
        self.assertEqual(self._run({}), (1, []))

    def test_rep_only_texts_just_the_rep(self):
        from automations.rc_contact_sync import wrapup
        sent = []
        with mock.patch.object(S.C, "rc_creds", lambda: {"contacts_extension_id": 1}), \
                mock.patch.object(S.RC, "token_info", lambda c: {"access_token": "t"}), \
                mock.patch.object(S.RC, "identity", lambda i: "x"), \
                mock.patch.object(S.RC, "assert_identity", lambda *a: None), \
                mock.patch.object(S.RC, "address_book", lambda *a: BOOK), \
                mock.patch.object(S.RC, "sender_number", lambda t: "+19450000000"), \
                mock.patch.object(S.RC, "send_group_mms", lambda t, f, to, x, **k: sent.append(to) or {}), \
                mock.patch.object(wrapup, "resolve_reps_google", lambda n, log=print: {}), \
                mock.patch.object(wrapup, "resolve_reps_daily_update",
                                  lambda n, log=print: {"Pat Seller": "+12145557777"}):
            rc = S.run("", "hi", live=True, rep="Pat Seller", rep_only=True, log=lambda *a: None)
        self.assertEqual((rc, sent), (0, [["+12145557777"]]))

    def test_two_reps_both_land_on_the_thread(self):
        rc, sent = self._run({"Pat Seller": "+12145557777", "Sam Lead": "+12145558888"}, rep="Pat Seller, Sam Lead")
        self.assertEqual(rc, 0)
        self.assertEqual(sent[0][1:], ["+12145557777", "+12145558888"])

    def test_one_of_two_reps_missing_sends_nothing(self):
        self.assertEqual(self._run({"Pat Seller": "+12145557777"}, rep="Pat Seller,Sam Lead"), (1, []))

    def test_rep_only_without_a_rep_sends_nothing(self):
        self.assertEqual(S.run("", "hi", rep_only=True, log=lambda *a: None), 2)


class AttachDrop(unittest.TestCase):
    """12/22: Carlos wanted a screenshot sent to a rep -- the file in the drop
    tab rides along as MMS and the tab is cleared after a live send."""

    def _run(self, live):
        from automations.shared import lucy_send_file as L
        sent, ws = [], mock.Mock()
        ws.get_all_values.return_value = L.to_rows("chat.png", "", b"PNGDATA")
        with mock.patch.object(S.C, "rc_creds", lambda: {"contacts_extension_id": 1}), \
                mock.patch.object(S.RC, "token_info", lambda c: {"access_token": "t"}), \
                mock.patch.object(S.RC, "identity", lambda i: "x"), \
                mock.patch.object(S.RC, "assert_identity", lambda *a: None), \
                mock.patch.object(S.RC, "address_book", lambda *a: BOOK), \
                mock.patch.object(S.RC, "sender_number", lambda t: "+19450000000"), \
                mock.patch.object(S.RC, "send_group_mms",
                                  lambda t, f, to, x, attachment=None: sent.append(attachment) or {}), \
                mock.patch.object(L, "_tab", lambda: ws):
            rc = S.run("John Coward", "hi", live=live, attach_drop=True, log=lambda *a: None)
        return rc, sent, ws

    def test_live_send_carries_the_file_and_clears_the_tab(self):
        rc, sent, ws = self._run(True)
        self.assertEqual(rc, 0)
        self.assertEqual(sent, [("chat.png", b"PNGDATA", "image/png")])
        ws.clear.assert_called_once()

    def test_dry_run_sends_nothing_and_keeps_the_tab(self):
        rc, sent, ws = self._run(False)
        self.assertEqual((rc, sent), (0, []))
        ws.clear.assert_not_called()


if __name__ == "__main__":
    unittest.main()
