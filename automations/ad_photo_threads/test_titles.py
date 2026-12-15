"""python -m unittest automations.ad_photo_threads.test_titles"""
import unittest

from automations.ad_photo_threads.titles import TitleBook, norm, pretty

# Real spellings off Raf's tab, 2026-09-21.
SHEET = (
    ["AT&T Sales Agent, Arlington, TX,"] * 4
    + ["AT&T Sales Agent ? Arlington TX"] * 3
    + ["AT&T Sales Agent, McKinney, TX,"] * 5
    + ["AT&T Wireless Associate (Spanish), 2 locations"] * 6
    + ["AT&T Wireless Associate (Spanish) ? Frisco TX"] * 3
    + ["AT&T Enrollment Associate, Denton, TX,"] * 5
    + ["Client Solutions Specialist - AT&T Services (Spanish Required), Dallas, TX"] * 15
    + ["AT&T Services (Spanish Required) ? Dallas TX"] * 4
)


class TitleTests(unittest.TestCase):
    def setUp(self):
        self.book = TitleBook(SHEET)

    def test_separators_and_paste_junk_are_one_ad(self):
        a = self.book.resolve("AT&T Sales Agent, Arlington, TX,")
        self.assertEqual(a, self.book.resolve("AT&T Sales Agent ? Arlington TX"))
        self.assertEqual(a, self.book.resolve("New application for AT&T Sales Agent, Arlington, TX,"))
        self.assertEqual(a, self.book.resolve("AT&amp;T Sales Agent ? Arlington TX"))
        # Colten 10/11: the whole Indeed email subject pasted as the title
        self.assertEqual(a, self.book.resolve(
            "[Action required] New application for AT&T Sales Agent, Arlington, TX,"))

    def test_cut_off_paste_folds_onto_its_one_ad(self):
        self.assertEqual(self.book.resolve("AT&T Sales Agent, Arlington, T"),
                         norm("AT&T Sales Agent, Arlington, TX"))

    def test_front_cut_folds_onto_its_one_ad(self):
        # 9/22: the ad's first words left off made a second thread for one ad.
        self.assertEqual(self.book.resolve("AT&T Services (Spanish Required) ? Dallas TX"),
                         norm("Client Solutions Specialist - AT&T Services (Spanish Required), Dallas, TX"))
        self.assertNotIn(norm("AT&T Services (Spanish Required) Dallas TX"), self.book.ads)

    def test_typo_folds(self):
        self.assertEqual(self.book.resolve("AT&T Erollment Associate, Denton, TX"),
                         norm("AT&T Enrollment Associate, Denton, TX"))

    def test_cut_off_of_two_ads_is_not_guessed(self):
        self.assertIsNone(self.book.resolve("AT&T Wireless Associate (Spanish)"))

    def test_different_city_is_a_different_ad(self):
        self.assertNotEqual(self.book.resolve("AT&T Sales Agent ? McKinney TX"),
                            self.book.resolve("AT&T Sales Agent ? Arlington TX"))

    def test_blank_is_none(self):
        self.assertIsNone(self.book.resolve("   "))

    def test_find_in_slack_line(self):
        line = ("Meghan Warnock: Arlington, customer service :white_check_mark: "
                "3 :star:, AT&amp;T Sales Agent ? Arlington TX")
        self.assertEqual(self.book.find_in_text(line), norm("AT&T Sales Agent Arlington TX"))

    def test_pretty(self):
        self.assertEqual(pretty("New application for AT&T Sales Agent ? Arlington TX,"),
                         "AT&T Sales Agent – Arlington TX")


class FirstNameFallbackTests(unittest.TestCase):
    def _c(self, name, ad="entry level assistant manager farmers branch tx"):
        from automations.ad_photo_threads import collect
        return collect.Candidate(name, "", "", "Qualify", "", "x", ad=ad)

    def setUp(self):
        from automations.ad_photo_threads.titles import TitleBook
        self.book = TitleBook(["Entry Level Assistant Manager – Farmers Branch TX"] * 3
                              + ["AT&T Sales Agent – Arlington TX"] * 3)
        self.ad = self.book.resolve("Entry Level Assistant Manager – Farmers Branch TX")
        self.msgs = [{"text": "3.15\nPedro Moreno - teacher - Entry Level Assistant "
                              "Manager – Farmers Branch TX\nStarla Kennedy - "
                              "AT&T Sales Agent – Arlington TX"}]

    def test_pedro_menendez_found_as_pedro_moreno(self):
        from automations.ad_photo_threads import collect
        pedro = self._c("Pedro Menendez", self.ad)
        starla = self._c("Starla Kennedy", self.book.resolve("AT&T Sales Agent – Arlington TX"))
        got = collect.first_name_matches(self.msgs, [pedro, starla], self.book)
        self.assertEqual([c.name for _, c in got[0]], ["Pedro Menendez"])
        self.assertEqual(pedro.alt_names, ["Pedro Moreno"])

    def test_breija_found_by_last_name_as_breia(self):
        from automations.ad_photo_threads import collect
        msgs = [{"text": "• Breia Smith: Dallas tx - Entry Level Assistant "
                         "Manager – Farmers Branch TX"}]
        b = self._c("Breija Smith", self.ad)
        got = collect.first_name_matches(msgs, [b], self.book)
        self.assertEqual([c.name for _, c in got[0]], ["Breija Smith"])
        self.assertEqual(b.alt_names, ["Breia Smith"])

    def test_not_taken_when_the_line_is_another_ad(self):
        from automations.ad_photo_threads import collect
        pedro = self._c("Pedro Menendez", self.book.resolve("AT&T Sales Agent – Arlington TX"))
        self.assertEqual(collect.first_name_matches(self.msgs, [pedro], self.book), {})

    def test_not_taken_when_two_pedros_share_the_ad(self):
        from automations.ad_photo_threads import collect
        two = [self._c("Pedro Menendez", self.ad), self._c("Pedro Alvarez", self.ad)]
        self.assertEqual(collect.first_name_matches(self.msgs, two, self.book), {})


class NoAdNameTests(unittest.TestCase):
    """Drew 12/14: replies with a photo that never name the ad, and only a
    first name or a misspelled full name."""
    IMG = [{"mimetype": "image/png"}]

    def _c(self, name):
        from automations.ad_photo_threads import collect
        return collect.Candidate(name, "", "", "Qualify", "", "x", ad=None)

    def _book(self):
        from automations.ad_photo_threads.titles import TitleBook
        return TitleBook([])

    def test_drew_first_names_and_typos(self):
        from automations.ad_photo_threads import collect
        msgs = [{"text": "9:15AM No Shows", "files": self.IMG},
                {"text": "Ana 2:45\nhighly motivated", "files": self.IMG},
                {"text": "3:15 JOSEF Okafor\nreally sharp", "files": self.IMG},
                {"text": "415 Mark Tolen\ninvite to next", "files": self.IMG}]
        ppl = [self._c(n) for n in ("Ana Ruiz", "Joseph Okafor", "Mark Tolan", "Rita Moss")]
        got = collect.first_name_matches(msgs, ppl, self._book())
        self.assertEqual({i: [c.name for _, c in v] for i, v in got.items()},
                         {1: ["Ana Ruiz"], 2: ["Joseph Okafor"], 3: ["Mark Tolan"]})

    def test_not_when_two_people_share_the_name(self):
        from automations.ad_photo_threads import collect
        msgs = [{"text": "Ana 2:45", "files": self.IMG}]
        two = [self._c("Ana Ruiz"), self._c("Ana Vega")]
        self.assertEqual(collect.first_name_matches(msgs, two, self._book()), {})

    def test_not_when_two_replies_carry_the_name(self):
        from automations.ad_photo_threads import collect
        msgs = [{"text": "Ana 2:45", "files": self.IMG},
                {"text": "Ana again", "files": self.IMG}]
        self.assertEqual(collect.first_name_matches(msgs, [self._c("Ana Ruiz")],
                                                    self._book()), {})

    def test_not_without_a_photo_or_when_the_reply_names_someone(self):
        from automations.ad_photo_threads import collect
        ppl = [self._c("Ana Ruiz"), self._c("Joseph Okafor")]
        msgs = [{"text": "Ana 2:45"},
                {"text": "Joseph Okafor and Ana", "files": self.IMG}]
        got = collect.first_name_matches(msgs, ppl, self._book())
        self.assertEqual(got, {})


    def test_not_when_the_reply_holds_two_slots(self):
        from automations.ad_photo_threads import collect
        msgs = [{"text": "3:45\nlena hours did not work\n\nzoe: 3:45\nlooks good",
                 "files": self.IMG}]
        self.assertEqual(collect.first_name_matches(msgs, [self._c("Zoe Park")],
                                                    self._book()), {})


class CityOfARoleAd(unittest.TestCase):
    """Kash 11/2: a real city next to the same title's "... role" spelling."""
    ROLE = "Entry Level AT&T Retail Associate (Spanish Needed) role"
    BENBROOK = "Entry Level AT&T Retail Associate (Spanish Needed) ? Benbrook TX"

    def setUp(self):
        self.book = TitleBook([self.ROLE] * 13 + [self.BENBROOK] * 2)

    def test_the_city_gets_its_own_ad(self):
        self.assertEqual(self.book.resolve(self.BENBROOK), norm(self.BENBROOK))

    def test_a_typo_of_the_role_ad_still_folds_onto_it(self):
        self.assertEqual(self.book.resolve("Entry Level AT&T Retail Asociate (Spanish Needed) roles"),
                         norm(self.ROLE))


if __name__ == "__main__":
    unittest.main()


class CompanyTailTests(unittest.TestCase):
    def test_company_at_the_end_is_the_same_ad(self):
        # Carlos 9/23: these two got separate threads.
        a = "Event Marketing & Sales Assistant (Spanish Needed) – 2 locations – Vantura Acquisition"
        b = "Event Marketing & Sales Assistant (Spanish Needed), 2 locations"
        self.assertEqual(norm(a), norm(b))
        self.assertEqual(norm("Entry Level Assistant Manager (Spanish Needed) – Ft Worth TX – Vantura Acquisitions Inc"),
                         norm("Entry Level Assistant Manager (Spanish Needed), Ft Worth, TX"))

    def test_company_name_cut_short(self):
        self.assertEqual(norm("Entry Level Assistant Manager (Spanish Needed) – Ft Worth TX – Vantura"),
                         norm("Entry Level Assistant Manager (Spanish Needed), Ft Worth, TX"))

    def test_khalil_company_tails(self):
        self.assertEqual(norm("AT&T Retail Associate (Spanish Required) – 3 locations – Everforward Management"),
                         norm("AT&T Retail Associate (Spanish Required), 3 locations"))
        self.assertEqual(norm("Entry Level Sales Manager – 2 locations – Everforward"),
                         norm("Entry Level Sales Manager, 2 locations"))
        self.assertEqual(norm("Event Marketing and Sales Assistant (Spanish required) – 2 locations – Confidential"),
                         norm("Event Marketing and Sales Assistant (Spanish required), 2 locations"))

    def test_marketing_or_management_endings_stay(self):
        self.assertTrue(norm("Entry Level at Alphalete Marketing").endswith("alphalete marketing"))
        self.assertIn("management", norm("Highline Management"))

    def test_old_state_keys_fold_onto_the_ad(self):
        # A key saved before 9/23 (already normalized, tail and all) resolves
        # to the ad, so --merge-dups can fold the old thread into it.
        book = TitleBook(["Event Marketing & Sales Assistant (Spanish Needed), 2 locations"] * 3)
        self.assertEqual(book.resolve("event marketing & sales assistant (spanish needed) 2 locations vantura acquisition"),
                         "event marketing & sales assistant (spanish needed) 2 locations")


class AliasTests(unittest.TestCase):
    def test_office_confirmed_alias_folds_the_city_less_copy(self):
        book = TitleBook(["AT&T Sales Agent"] * 5 + ["AT&T Sales Agent – Miami FL"] * 3,
                         aliases={"AT&T Sales Agent": "AT&T Sales Agent – Miami FL"})
        self.assertEqual(book.ads, [norm("AT&T Sales Agent – Miami FL")])
        self.assertEqual(book.resolve("AT&T Sales Agent"), norm("AT&T Sales Agent – Miami FL"))
        # an old state key (the city-less ad's key) resolves too -> merge-dups folds it
        self.assertEqual(book.resolve(norm("AT&T Sales Agent")), norm("AT&T Sales Agent – Miami FL"))
        self.assertEqual(book.display(book.ads[0]), "AT&T Sales Agent – Miami FL")

    def test_no_alias_no_change(self):
        book = TitleBook(["Entry Level Assistant Manager"] * 5 + ["Entry Level Assistant Manager – Doral FL"] * 3)
        self.assertEqual(len(book.ads), 2)

    def test_another_city_is_another_ad_not_a_typo(self):
        # 9/25 Isaiah: Irving scored 0.93 against Garland and was merged into it.
        g = "AT&T Retail Associate (Bilingual Spanish Required) – Garland TX"
        i = "AT&T Retail Associate (Bilingual Spanish Required) – Irving TX"
        book = TitleBook([g] * 9 + [i] * 5)
        self.assertEqual(len(book.ads), 2)
        self.assertEqual(book.resolve(i), norm(i))

    def test_a_mistyped_city_still_folds(self):
        a = "AT&T Retail Associate (Bilingual Spanish Required) – Arlington TX"
        book = TitleBook([a] * 9 + [a.replace("Arlington", "Arlingotn")] * 3)
        self.assertEqual(len(book.ads), 1)


class TitleOnlyTests(unittest.TestCase):
    """Carlos 10/2 (Khalil): one thread per title, city left out, only the
    listed ads."""
    ONLY = {
        "Entry Level Sales Manager": ["entry level sales manager"],
        "AT&T Sales Representative (Spanish Required)": ["at&t sales representative spanish required"],
        "Outside Sales Representative (Spanish Required)": ["outside sales representative spanish required"],
        "AT&T Wireless Associate (Spanish)": ["at&t wireless associate spanish"],
        "Entry Level Account Manager (Spanish Required)": ["entry level account manager"],
    }
    G = "AT&T Wireless Associate (Spanish), Garland, TX"

    def setUp(self):
        self.book = TitleBook(["Entry Level Sales Manager, Denton, TX"] * 3 + [self.G] * 3
                              + ["AT&T Sales Representative (Spanish Required), 2 locations"] * 3,
                              aliases={"AT&T Wireless Associate, Garland, TX": self.G},
                              only=self.ONLY)

    def test_cities_and_company_fold_onto_one_title(self):
        keys = {self.book.resolve(t) for t in (
            "Entry Level Sales Manager, 2 locations",
            "Entry Level Sales Manager ? Lewisville TX ? Everforward Management",
            "Entry-Level Sales Manager, Denton, TX.",
            "Full time. Entry Level Sales Manager ? Lewisville TX")}
        self.assertEqual(len(keys), 1)
        self.assertEqual(self.book.display(keys.pop()), "Entry Level Sales Manager")

    def test_khalil_retail_representative_dallas_and_frisco_one_thread(self):
        # Maddie 10/21: the Dallas + Frisco ad had no thread (not on the list).
        from automations.ad_photo_threads import config
        only = config._TITLE_ONLY["khalil"]
        book = TitleBook(["AT&T Retail Representative, Dallas, TX"] * 3, only=only)
        keys = {book.resolve(t) for t in (
            "AT&T Retail Representative, Dallas, TX.",
            "AT&T Retail Representative ? Frisco TX",
            "Available ASAP.AT&T Retail Representative, Dallas, TX")}
        self.assertEqual(len(keys), 1)
        self.assertEqual(book.display(keys.pop()), "AT&T Retail Representative")

    def test_khalil_sales_rep_denton_apart_from_spanish_required(self):
        # Carlos 10/21: Denton (no "Spanish") had no thread.
        from automations.ad_photo_threads import config
        book = TitleBook([], only=config._TITLE_ONLY["khalil"])
        d = book.display
        self.assertEqual(d(book.resolve("AT&T Sales Representative, Denton, TX.")),
                         "AT&T Sales Representative")
        self.assertEqual(d(book.resolve("AT&T Sales Representative ? Denton TX ? Everforward Management")),
                         "AT&T Sales Representative")
        self.assertEqual(d(book.resolve("AT&T sales representative (Spanish required)? Duncanville TX.")),
                         "AT&T Sales Representative (Spanish Required)")
        for t in ("Wireless Associate (Spanish Required), Garland, TX",
                  "T&T Wireless Associate (Spanish Required), Garland, TX."):
            self.assertEqual(d(book.resolve(t)), "AT&T Wireless Associate (Spanish)")
        self.assertEqual(d(book.resolve("AT&T Wireless Associate (Bilingual Spanish Required), Euless, TX")),
                         "AT&T Wireless Associate (Bilingual Spanish Required)")
        self.assertEqual(d(book.resolve("Wireless Service Associate (Spanish Needed)")),
                         "Wireless Service Associate (Spanish Needed)")

    def test_off_list_title_gets_its_own_thread(self):
        # Eve 10/21: a new ad never waits for someone to add it to the list.
        keys = {self.book.resolve(t) for t in (
            "AT&T Account Representative, Carrollton, TX",
            "AT&T Account Representative ? Sherman TX",
            "AT&T Account Representative? Dallas TX.",
            "AT&T Acount Representative, Dallas, TX")}          # typo
        self.assertEqual(len(keys), 1)
        self.assertEqual(self.book.display(keys.pop()), "AT&T Account Representative")
        euless = self.book.resolve("AT&T Wireless Associate (Bilingual Spanish Required), Euless, TX")
        self.assertNotEqual(euless, self.book.resolve(self.G))
        self.assertEqual(self.book.display(euless), "AT&T Wireless Associate (Bilingual Spanish Required)")

    def test_new_ad_is_not_a_listed_ad_by_prefix(self):
        self.assertNotEqual(self.book.resolve("Entry Level Sales, Denton, TX"),
                            self.book.resolve("Entry Level Sales Manager, Denton, TX"))

    def test_new_application_with_its_first_letter_lost(self):
        self.assertEqual(norm("ew application for AT&T Sales Agent, Arlington, TX"),
                         norm("AT&T Sales Agent, Arlington, TX"))

    def test_blank_title_still_no_thread(self):
        self.assertIsNone(self.book.resolve("   "))

    def test_outside_sales_is_not_att_sales(self):
        self.assertNotEqual(self.book.resolve("Outside Sales Representative (Spanish Required), Dallas, TX"),
                            self.book.resolve("AT&T sales representative (Spanish required), Duncanville, TX"))

    def test_alias_and_typo_still_reach_the_listed_ad(self):
        want = self.book.resolve(self.G)
        self.assertEqual(self.book.resolve("AT&T Wireless Associate, Garland, TX"), want)
        self.assertEqual(self.book.resolve("T&T Sales Representative (Spanish Required), 2 locations"),
                         self.book.resolve("AT&T Sales Representative (Spanish Required), 2 locations"))

    def test_bracket_cut_short(self):
        self.assertEqual(self.book.display(self.book.resolve("Entry-level account manager (Spanish required")),
                         "Entry Level Account Manager (Spanish Required)")

    def test_find_in_text(self):
        self.assertEqual(self.book.display(self.book.find_in_text(
            "Ana Ruiz :white_check_mark: 3 :star: Entry Level Sales Manager ? Denton TX")),
            "Entry Level Sales Manager")


class NewAdEveryOfficeTests(unittest.TestCase):
    """Eve 10/21: in every office a new ad gets its thread from its first
    interview, not after MIN_SEEN; a cut-off or near-typo stays unthreaded."""

    def setUp(self):
        self.book = TitleBook(["AT&T Wireless Associate (Spanish), Frisco, TX"] * 5
                              + ["AT&T Wireless Associate (Spanish), 2 locations"] * 5
                              + ["AT&T Sales Agent, Arlington, TX"] * 5)

    def test_brand_new_ad_once(self):
        k = self.book.resolve("AT&T Retail Representative, Dallas, TX")
        self.assertEqual(k, norm("AT&T Retail Representative, Dallas, TX"))
        self.assertEqual(self.book.display(k), "AT&T Retail Representative, Dallas, TX")

    def test_new_city_of_a_running_ad_is_its_own_ad(self):
        self.assertNotEqual(self.book.resolve("AT&T Sales Agent, McKinney, TX"),
                            self.book.resolve("AT&T Sales Agent, Arlington, TX"))
        self.assertIsNotNone(self.book.resolve("AT&T Sales Agent, McKinney, TX"))

    def test_new_ad_cut_short_joins_it_either_order(self):
        fl, f = "Bilingual AT&T Representative ? Orlando FL", "Bilingual AT&T Representative ? Orlando F"
        self.assertEqual(self.book.resolve(f), self.book.resolve(fl))
        other = TitleBook(["AT&T Sales Agent, Arlington, TX"] * 5)
        self.assertEqual(other.resolve(fl), other.resolve(f))

    def test_note_after_title_is_cut_and_sentence_is_no_ad(self):
        k = self.book.resolve("AT&T Sales Representative, Wylie TX. Overqualified")
        self.assertEqual(self.book.display(k), "AT&T Sales Representative, Wylie TX")
        self.assertIsNone(self.book.resolve(
            "The position he applied for is not specified in the calendar notes."))

    def test_cut_off_of_two_ads_still_none(self):
        self.assertIsNone(self.book.resolve("AT&T Wireless Associate (Spanish)"))

    def test_near_typo_not_a_new_thread(self):
        for t in ("AT&T Sales Agnt, Arlngton, TX", "AT&T Sles Agnt, Arlngtn, TX"):
            self.assertIn(self.book.resolve(t), (None, norm("AT&T Sales Agent, Arlington, TX")), t)


class UnbracketTests(unittest.TestCase):
    """Colten 10/21: brackets typed wrong still find the ad."""

    def test_wrapped_stray_and_unclosed(self):
        book = TitleBook(["AT&T Sales Agent", "Customer Associate (AT&T)"] * 3)
        for t, want in (("(AT&T Sales Agent)", "AT&T Sales Agent"),
                        ("AT&T Sales Agent)", "AT&T Sales Agent"),
                        ("Customer Associate (AT&T", "Customer Associate (AT&T)"),
                        ("(Customer Associate (AT&T) )", "Customer Associate (AT&T)")):
            self.assertEqual(book.resolve(t), norm(want), t)


class SlackPasteTests(unittest.TestCase):
    """Eveliz 10/30: titles copied out of Slack carry "image.png" / "(edited)"."""

    def test_slack_tail_dropped(self):
        book = TitleBook(["AT&T Agent- Spanish/English Speaking",
                          "AT&T Assistant (Immediate Hire)"] * 3)
        for t, want in (("AT&T Agent- Spanish/English Speakingimage.png",
                         "AT&T Agent- Spanish/English Speaking"),
                        ("AT&T Assistant (Immediate Hire) (edited)",
                         "AT&T Assistant (Immediate Hire)"),
                        ("AT&T Assistant (Immediate Hire) image (2).png (edited)",
                         "AT&T Assistant (Immediate Hire)")):
            self.assertEqual(book.resolve(t), norm(want), t)
            self.assertEqual(pretty(t), want, t)
