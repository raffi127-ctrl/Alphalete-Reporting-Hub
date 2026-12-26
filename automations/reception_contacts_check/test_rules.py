"""Made-up people only: this repo is public."""
import unittest

from automations.reception_contacts_check import run as R


def card(name, phones=(), imported="", id="c1", emails=()):
    return {"id": id, "name": name, "phones": list(phones), "raw_phone": bool(phones),
            "imported": imported, "emails": list(emails)}


def person(name, phone="2145550101"):
    return {"name": name, "phone": phone, "where": "ApplicantStream"}


class Names(unittest.TestCase):
    def test_same(self):
        for a, b in (("Dana Reyes", "Dana Reyes (2R 12/1)"), ("Nicholas Poe", "Nickolas Poe"),
                     ("José Paz", "Jose Paz"), ("Dana Reyes", "Reyes, Dana"),
                     ("Eric Moss", "Lionel (Eric) Moss"), ("D'Andre Fox", "Dandre Fox"),
                     ("Dana Reyes", "")):
            self.assertTrue(R.same_person(a, b), (a, b))

    def test_different(self):
        self.assertFalse(R.same_person("Dana Reyes", "Oscar Whitfield"))

    def test_shared_last_name_is_not_enough(self):
        self.assertFalse(R.same_person("Dana Reyes", "Oscar Reyes"))


class Wrong(unittest.TestCase):
    def test_joined_card(self):
        got = R.wrong_names([person("Dana Reyes")],
                            [card("Oscar Whitfield", ["9155550102", "2145550101"])])
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0]["joined"])

    def test_any_right_card_is_enough_and_unsaved_is_quiet(self):
        cards = [card("Oscar Whitfield", ["2145550101"]), card("Dana Reyes", ["2145550101"])]
        self.assertEqual(R.wrong_names([person("Dana Reyes"), person("Al Po", "2145550199")], cards), [])

    def test_listed_twice_told_once(self):
        got = R.wrong_names([person("Dana Reyes")] * 2, [card("Oscar Whitfield", ["2145550101"])])
        self.assertEqual(len(got), 1)


class Emails(unittest.TestCase):
    P = dict(person("Dana Reyes"), email="dana@example.com")

    def kinds(self, *cards):
        return [m["kind"] for m in R.wrong_emails([self.P, self.P], cards)]

    def test_match_or_unsaved_is_quiet(self):
        self.assertEqual(self.kinds(card("Dana Reyes", ["2145550101"],
                                         emails=["old@example.com", "dana@example.com"])), [])
        self.assertEqual(self.kinds(), [])

    def test_differs(self):
        self.assertEqual(self.kinds(card("Dana Reyes", ["2145550101"],
                                         emails=["dnaa@example.com"])), ["differs"])
        self.assertEqual(self.kinds(card("Dana Reyes", ["2145550101"])), ["differs"])

    def test_on_somebody_elses_card(self):
        self.assertEqual(self.kinds(card("Oscar Whitfield", ["9155550102"],
                                         emails=["dana@example.com"])), ["other"])


class Sources(unittest.TestCase):
    def test_applicantstream_rules(self):
        a = dict(person("Dana Reyes"), email="dana@example.com")
        same_phone = dict(person("Dana Reyes"), email="old@example.com")
        same_mail = dict(person("Dana Reyes", "2145550188"), email="Dana@example.com")
        new = dict(person("Al Po", "2145550199"), email="")
        self.assertEqual(R.fill_in([a], [same_phone, same_mail, new]), [a, new])


class NoPhone(unittest.TestCase):
    def test_only_imported(self):
        cards = [card("A", imported="Imported on 1/2", id="a"), card("B", id="b"),
                 card("C", ["2145550101"], imported="Imported on 1/2", id="c")]
        self.assertEqual([e["name"] for e in R.no_phone_cards(cards)], ["A"])


if __name__ == "__main__":
    unittest.main()
