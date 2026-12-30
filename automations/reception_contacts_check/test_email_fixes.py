"""Made-up people only: this repo is public."""
import unittest
from unittest import mock

from automations.reception_contacts_check import run as R


def card(name="Dana Reyes", emails=("old@example.com",), phones=("2145550101",), id="c1"):
    return {"id": id, "name": name, "phones": list(phones), "raw_phone": True,
            "imported": "", "emails": list(emails)}


def row(email, day="2026-12-30", name="Dana Reyes", where="ApplicantStream"):
    return {"name": name, "phone": "2145550101", "email": email, "where": where, "day": day}


def plan(people, cards, told=()):
    latest = R.newest_only(people)
    mails = R.wrong_emails(latest, cards)
    return mails, R.email_fixes(mails, latest, cards, set(told))


class Fixes(unittest.TestCase):
    def test_edited_on_applicantstream(self):
        _, fixes = plan([row("new@example.com")], [card()])
        self.assertEqual([(f["id"], f["has"], f["email"]) for f in fixes],
                         [("c1", "old@example.com", "new@example.com")])

    def test_empty_card_is_filled(self):
        self.assertEqual(len(plan([row("new@example.com")], [card(emails=())])[1]), 1)

    def test_already_told_is_never_touched(self):
        mails, _ = plan([row("typo@example.com")], [card()])
        self.assertEqual(plan([row("typo@example.com")], [card()], [mails[0]["key"]])[1], [])

    def test_applied_twice_newest_wins_and_does_not_flip(self):
        rows = [row("first@example.com", "2026-12-05"), row("second@example.com")]
        self.assertEqual([f["email"] for f in plan(rows, [card(emails=["first@example.com"])])[1]],
                         ["second@example.com"])
        self.assertEqual(plan(rows, [card(emails=["second@example.com"])]), ([], []))

    def test_two_emails_on_the_same_day_is_only_told(self):
        mails, fixes = plan([row("a@example.com"), row("b@example.com")], [card()])
        self.assertTrue(mails)
        self.assertEqual(fixes, [])

    def test_unclear_cards_are_only_told(self):
        new = [row("new@example.com")]
        self.assertEqual(plan(new, [card(emails=["a@example.com", "b@example.com"])])[1], [])
        self.assertEqual(plan(new, [card(), card(id="c2")])[1], [])
        self.assertEqual(plan(new, [card("Oscar Whitfield")])[1], [])
        self.assertEqual(plan([row("not-an-email")], [card()])[1], [])

    def test_obcl_never_corrects(self):
        self.assertEqual(plan([row("new@example.com", where="the OBCL")], [card()])[1], [])

    def test_message(self):
        _, fixes = plan([row("new@example.com")], [card()])
        text = R.message([], [], fixed=fixes)
        self.assertIn("ApplicantStream: new@example.com (saved now)\n    Contact had: old@example.com", text)
        self.assertIn("Nothing else was changed", text)


class When(unittest.TestCase):
    M = {"name": "Dana Reyes", "phone": "2145550101", "email": "new@example.com",
         "has": "old@example.com", "where": "ApplicantStream", "kind": "differs"}

    def test_edited_since_the_last_run(self):
        seen = R.note_emails({}, [row("old@example.com")], "2026-12-29T11:33")
        self.assertEqual(R.when_changed(self.M, seen, [row("new@example.com")]),
                         "changed in ApplicantStream after 12/29 11:33 AM CT")

    def test_edited_between_two_runs(self):
        seen = R.note_emails({}, [row("old@example.com")], "2026-12-29T11:33")
        seen = R.note_emails(seen, [row("new@example.com")], "2026-12-29T19:45")
        self.assertEqual(R.when_changed(self.M, seen, [row("new@example.com")]),
                         "changed in ApplicantStream between 12/29 11:33 AM CT and 12/29 7:45 PM CT")

    def test_applied_twice(self):
        rows = [row("old@example.com", "2026-12-05"), row("new@example.com")]
        self.assertIn("applied more than once", R.when_changed(self.M, {}, rows))

    def test_never_seen_says_so(self):
        self.assertEqual(R.when_changed(self.M, {}, [row("new@example.com")]), "change date unknown")


class Write(unittest.TestCase):
    FIX = {"id": "c1", "has": "old@example.com", "email": "new@example.com"}

    def svc(self, email):
        svc = mock.MagicMock()
        svc.people().get().execute.return_value = {"etag": "e", "emailAddresses": [{"value": email}]}
        return svc, mock.Mock(_retry=lambda f: f())

    def test_replaces(self):
        svc, cw = self.svc("old@example.com")
        R.set_email(svc, cw, self.FIX)
        body = svc.people().updateContact.call_args[1]
        self.assertEqual(body["updatePersonFields"], "emailAddresses")
        self.assertEqual(body["body"]["emailAddresses"], [{"value": "new@example.com"}])

    def test_card_changed_meanwhile(self):
        svc, cw = self.svc("hand@example.com")
        with self.assertRaises(RuntimeError):
            R.set_email(svc, cw, self.FIX)
        svc.people().updateContact.assert_not_called()


if __name__ == "__main__":
    unittest.main()
