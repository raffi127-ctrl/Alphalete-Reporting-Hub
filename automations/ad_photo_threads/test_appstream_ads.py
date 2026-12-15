import datetime as dt
import unittest
from unittest import mock

from automations.ad_photo_threads import appstream_ads as aa


class ReportRowsTests(unittest.TestCase):
    """Eve 10/24: the ad off AppStream's "Sent to Call List" detail rows
    (First, Last, Email, Phone, Rating, Job Board, Date and Time, Ad)."""

    def row(self, first, last, ad):
        return [first, last, "x@y.com", "555", "", "Indeed", "10/13/2026 6:19 AM", ad]

    def test_one_ad_for_the_name(self):
        rows = [self.row("Antoinette", "Proveaux", "AT&T Sales Agent, McKinney, TX"),
                self.row("Bob", "Proveaux", "Customer Sales Associate, Plano, TX")]
        self.assertEqual(aa.ad_of(rows, "Antoinette Proveaux"), ["AT&T Sales Agent, McKinney, TX"])

    def test_wrapper_comes_off_and_repeats_fold(self):
        rows = [self.row("Carlo", "Palacio", "[Action required] New application for AT&T Team Member, Frisco, TX"),
                self.row("Carlo", "Palacio", "AT&T Team Member, Frisco, TX")]
        self.assertEqual(aa.ad_of(rows, "Carlo Palacio"), ["AT&T Team Member, Frisco, TX"])

    def test_two_ads_and_middle_names_and_accents(self):
        rows = [self.row("José Luis", "De la Cruz", "A, Dallas, TX"),
                self.row("Jose", "Cruz", "B, Irving, TX")]
        self.assertEqual(aa.ad_of(rows, "Jose Cruz"), ["A, Dallas, TX", "B, Irving, TX"])

    def test_two_last_names_either_side(self):
        rows = [self.row("Carmelo", "Alduen", "AT&T Assistant, Tampa, FL"),
                self.row("Yanuleidy", "Acuna Perez", "AT&T Team Member, Brandon, FL")]
        self.assertEqual(aa.ad_of(rows, "Carmelo Alduen Arias"), ["AT&T Assistant, Tampa, FL"])
        self.assertEqual(aa.ad_of(rows, "Yanuleidy Acuna"), ["AT&T Team Member, Brandon, FL"])
        self.assertEqual(aa.ad_of(rows, "Carmelo Arias"), [])

    def test_close_spelling_only_one_part_off(self):
        rows = [["Jodens", "Hyacinthe", "", "", "", "", "", "AT&T Team Member"]]
        self.assertEqual(aa.ad_of(rows, "Jodens Hyacinthie"), [])
        self.assertEqual(aa.ad_of_close(rows, "Jodens Hyacinthie"), ["AT&T Team Member"])
        self.assertEqual(aa.ad_of_close(rows, "Jordan Hyacinthie"), [])

    def test_close_spelling_doubled_letters_nicknames_two_last_names(self):
        """Eve 12/15: spellings AppStream had and ad_of_close missed."""
        rows = [self.row("Kellie", "Sample", "AT&T Sales Rep, Houston, TX"),
                self.row("Tom", "Sample", "Other, Houston, TX"),
                self.row("Phillip", "Testone-Exampla", "AT&T Team Member, Katy, TX"),
                self.row("Ana", "Testone", "Other, Katy, TX"),
                self.row("Seifeldin", "Placeholder", "AT&T Retail, Houston, TX")]
        self.assertEqual(aa.ad_of_close(rows, "Kelly Sample"), ["AT&T Sales Rep, Houston, TX"])
        self.assertEqual(aa.ad_of_close(rows, "Philipp Testone"), ["AT&T Team Member, Katy, TX"])
        self.assertEqual(aa.ad_of_close(rows, "Saif Placeholder"), ["AT&T Retail, Houston, TX"])
        self.assertEqual(aa.ad_of_close(rows, "Karen Sample"), [])
        self.assertEqual(aa.ad_of_close(rows, "Saif Testone"), [])

    def test_interview_table_ad_column(self):
        head = ["", "First Name", "Last Name", "Email", "Phone", "Rating", "Job Board",
                "Date and Time", "Ad (Subject Line)", ""]
        self.assertEqual(aa.interview_cols(head), (1, 2, 8))
        self.assertIsNone(aa.interview_cols(["", "First Name", "Last Name", "Email"]))

    def test_rejected_match_is_not_used(self):
        from types import SimpleNamespace
        from automations.ad_photo_threads import collect, config
        book = SimpleNamespace(resolve=lambda t: "manager")
        day = dt.date(2026, 10, 29)
        found = {"2026-10-29|juan rodriguez": "Entry Level Manager", "2026-10-29|ana diaz": "Entry Level Manager"}
        with mock.patch.object(config, "APPSTREAM_AD_REJECTED", {"2026-10-29|juan rodriguez"}):
            self.assertIsNone(collect.appstream_ad(SimpleNamespace(name="Juan Rodriguez"), day, book, found))
        self.assertEqual(collect.appstream_ad(SimpleNamespace(name="Ana Diaz"), day, book, found), "manager")

    def test_near_names(self):
        rows = [self.row("Howard", "Barbour", "A"), self.row("Jim", "Barber", "B"),
                self.row("Ann", "Lee", "C")]
        self.assertEqual(aa.near(rows, "Howard Barber"), ["Howard Barbour", "Jim Barber"])

    def test_one_word_name_or_short_row_is_nothing(self):
        self.assertEqual(aa.ad_of([self.row("Krystal", "Lee", "A")], "Krystal"), [])
        self.assertEqual(aa.ad_of([["Ana", "Lee"]], "Ana Lee"), [])

    def test_report_week_starts_sunday(self):
        self.assertEqual(aa.sunday_of(dt.date(2026, 10, 27)), dt.date(2026, 10, 25))
        self.assertEqual(aa.sunday_of(dt.date(2026, 10, 25)), dt.date(2026, 10, 25))
        self.assertEqual(aa.sunday_of(dt.date(2026, 10, 24)), dt.date(2026, 10, 18))

    def test_header_and_key(self):
        self.assertEqual(aa.header(dt.date(2026, 10, 3)), "Oct 3, 2026")
        self.assertEqual(aa.key(dt.date(2026, 10, 22), " Carlo Palacio "), "2026-10-22|carlo palacio")


class CollectUsesItTests(unittest.TestCase):
    """What a lookup kept puts the candidate on the ad's thread."""

    def test_found_ad_resolves(self):
        from automations.ad_photo_threads import collect
        from automations.ad_photo_threads.titles import TitleBook
        book = TitleBook(["AT&T Sales Agent, McKinney, TX"] * 3)
        c = collect.Candidate(name="Carlo Palacio", title_raw="", interviewer="", qualify="",
                              stars="", source="")
        d = dt.date(2026, 10, 22)
        found = {"2026-10-22|carlo palacio": "AT&T Sales Agent, McKinney, TX"}
        self.assertEqual(collect.appstream_ad(c, d, book, found=found),
                         book.resolve("AT&T Sales Agent, McKinney, TX"))
        self.assertIsNone(collect.appstream_ad(c, d, book, found={"2026-10-22|carlo palacio": ""}))
        self.assertIsNone(collect.appstream_ad(c, dt.date(2026, 10, 21), book, found=found))



class TriesTests(unittest.TestCase):
    """Eve 10/29: a "" is looked up again, MAX_TRIES evenings in all."""
    K = "2026-10-19|jamar gray"

    def test_old_blank_counts_as_one_try(self):
        self.assertEqual(aa.tries({"appstream_ads": {self.K: ""}}, self.K), 1)

    def test_gives_up_after_max_tries(self):
        st = {"appstream_ads": {self.K: ""}, "appstream_ads_tries": {self.K: ["a"]}}
        self.assertFalse(aa.gave_up(st, self.K))
        st["appstream_ads_tries"][self.K].append("b")
        self.assertTrue(aa.gave_up(st, self.K))

    def test_found_is_never_given_up(self):
        st = {"appstream_ads": {self.K: "Sales Rep"}, "appstream_ads_tries": {self.K: list("abc")}}
        self.assertFalse(aa.gave_up(st, self.K))


class JobBoardTests(unittest.TestCase):
    """Eve 12/14: the ad only the day calendar's Job Board has."""

    def test_board_ad(self):
        self.assertEqual(aa.board_ad("Handshake / Entry Level\n Business Management"),
                         "Handshake / Entry Level Business Management")
        self.assertEqual(aa.board_ad("Indeed / Wireless Sales Rep | Training Provided"),
                         "Wireless Sales Rep | Training Provided")
        for t in ("", "Indeed", "LinkedIn", "Handshake / ", "Appointment Setter 1 / Indeed",
                  "Indeed / Indeed"):
            self.assertEqual(aa.board_ad(t), "", t)

    def test_only_first_interviews_by_header(self):
        head = ["Time", "First Name", "Last Name", "Phone", "Booked by", "Job Board", "Show Up"]
        row = ["4:45 PM", "Ana", "Test Diaz", "555", "AI Messaging", "Handshake / Trainee", "x"]
        table = [["SECTION", "SECOND INTERVIEWS First Day of Sales: 2", *head],
                 ["ROW", "SECOND INTERVIEWS", "1:00 PM", "Bo", "Test", "", "", "Handshake / Other One", ""],
                 ["SECTION", "FIRST INTERVIEWS First Day of Sales: 2", *head],
                 ["ROW", "FIRST INTERVIEWS", *row],
                 ["ROW", "FIRST INTERVIEWS", "5:00 PM", "Cy", "Test", "", "", "Indeed", ""],
                 ["ROW", "FIRST INTERVIEWS", "short"]]
        got = aa.calendar_rows(table)
        self.assertEqual(aa.ad_of(got, "Ana Test Diaz"), ["Handshake / Trainee"])
        self.assertEqual(len(got), 1)


if __name__ == "__main__":
    unittest.main()
