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


class Obcl(unittest.TestCase):
    def fields(self, o, *stream):
        return [d["field"] for d in R.obcl_diffs([o], list(stream))[0]]

    def p(self, name="Dana Reyes", phone="2145550101", email="dana@example.com"):
        return dict(person(name, phone), email=email)

    def test_agrees_or_not_found(self):
        self.assertEqual(self.fields(self.p(), self.p(email="old@example.com"), self.p()), [])
        self.assertEqual(R.obcl_diffs([self.p()], [self.p("Al Po", "2145550199", "al@example.com")]),
                         ([], 0))

    def test_each_field(self):
        self.assertEqual(self.fields(self.p(email="dnaa@example.com"), self.p()), ["email"])
        self.assertEqual(self.fields(self.p(phone="2145550110"), self.p()), ["phone"])
        self.assertEqual(self.fields(self.p("Dana Whitfield"), self.p()), ["name"])
        self.assertEqual(self.fields(self.p(phone=""), self.p()), ["phone"])

    def test_found_by_name(self):
        self.assertEqual(self.fields(self.p(phone="2145550110", email="x@example.com"), self.p()),
                         ["phone", "email"])

    def test_shared_phone_takes_the_right_person(self):
        self.assertEqual(self.fields(self.p(), self.p("Oscar Reyes", email="o@example.com"), self.p()), [])


class Noise(unittest.TestCase):
    def test_initial_and_placeholder(self):
        self.assertTrue(R.same_name("Dana Reyes", "Dana R."))
        c = R.to_card({"names": [{"displayName": "Oscar Whitfield"}],
                       "phoneNumbers": [{"value": "1111111111"}, {"value": "9155550102"}]}, {})
        self.assertEqual(c["phones"], ["9155550102"])


class NoPhone(unittest.TestCase):
    def test_only_imported(self):
        cards = [card("A", imported="Imported on 1/2", id="a"), card("B", id="b"),
                 card("C", ["2145550101"], imported="Imported on 1/2", id="c")]
        self.assertEqual([e["name"] for e in R.no_phone_cards(cards)], ["A"])

    def test_number_found_by_email_and_name(self):
        c = card("Dana Reyes", imported="Imported on 1/2", emails=["dana@example.com"])
        p = dict(person("Dana Reyes"), email="Dana@example.com")
        self.assertEqual(R.no_phone_cards([c], [p])[0]["phone"], "2145550101")
        self.assertIn("(214) 555-0101", R.message([], R.no_phone_cards([c], [p])))
        other = dict(p, name="Oscar Whitfield")
        self.assertEqual(R.no_phone_cards([c], [other])[0]["phone"], "")


class Phones(unittest.TestCase):
    P = dict(person("Dana Reyes"), email="dana@example.com")

    def test_differs(self):
        c = card("Dana Reyes", ["2145550188"], emails=["dana@example.com"])
        got = R.wrong_phones([self.P], [c])
        self.assertEqual([(g["phone"], g["has"]) for g in got], [("2145550101", ["2145550188"])])
        self.assertIn("(214) 555-0188", R.message([], [], phones=got))

    def test_quiet(self):
        ok = card("Dana Reyes", ["2145550101"], emails=["dana@example.com"])
        other = card("Oscar Whitfield", ["2145550188"], emails=["dana@example.com"])
        old = card("Dana Reyes", ["2145550188"], emails=["dana@example.com"])
        for cards, people in (([ok], [self.P]), ([other], [self.P]), ([ok, old], [self.P]),
                              ([old], [self.P, dict(self.P, phone="2145550188")])):
            self.assertEqual(R.wrong_phones(people, cards), [])


class NoCard(unittest.TestCase):
    A = dict(person("Dana Reyes"), email="Dana@example.com", when="12/27")

    def test_saved_by_phone_or_email_is_quiet(self):
        self.assertEqual(R.no_card([self.A], [card("D", ["2145550101"])]), [])
        self.assertEqual(R.no_card([self.A], [card("D", emails=["dana@example.com"])]), [])

    def test_told_once(self):
        got = R.no_card([self.A, self.A], [])
        self.assertEqual(len(got), 1)
        self.assertIn("2nd round 12/27", R.message([], [], missing=got))

    def test_evening_starts_tomorrow(self):
        import datetime as dt
        from unittest import mock
        from automations.second_round_contacts import run as RUN
        today, asked = dt.date(2026, 12, 23), []
        with mock.patch.object(RUN, "read_lists", lambda a, o, l, days: asked.append(days) or []):
            R.read_coming(None, ["1"], today, today)
            R.read_coming(None, ["1"], today + dt.timedelta(days=1), today)
        self.assertEqual([d[0].day for d in asked], [23, 24])
        self.assertEqual([d[-1].day for d in asked], [26, 26])


if __name__ == "__main__":
    unittest.main()
