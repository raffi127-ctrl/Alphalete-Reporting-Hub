# -*- coding: utf-8 -*-
"""Per-office house rules: the Zoom link and the pay range.

Megan 2026-10-06: "the house rules will need to adapt per office".
Run: python -m unittest automations.sms_audit.test_rebuttals_office
"""
import unittest

from automations.sms_audit import rebuttals as RB


class Zoom(unittest.TestCase):
    def setUp(self):
        RB.OFFICE_ZOOM.clear()
        RB.set_zoom("11280", ["https://us02web.zoom.us/j/2935077152",
                              "2935077152"])

    def test_the_office_own_link_is_fine(self):
        self.assertIsNone(RB.wrong_zoom(
            "11280", "Zoom: https://us02web.zoom.us/j/2935077152"))

    def test_another_office_link_is_caught(self):
        self.assertTrue(RB.wrong_zoom(
            "11280", "Zoom: https://us05web.zoom.us/j/3106023771"))

    def test_a_wrong_meeting_id_is_caught(self):
        self.assertTrue(RB.wrong_zoom("11280", "Meeting ID: 310 602 3771"))

    def test_the_right_id_with_zoom_spacing_is_fine(self):
        self.assertIsNone(RB.wrong_zoom("11280", "Meeting ID: 293 507 7152"))

    def test_an_office_with_no_link_on_file_is_never_flagged(self):
        """A fact nobody supplied is a gap, not a fault."""
        self.assertIsNone(RB.wrong_zoom(
            "99999", "Zoom: https://us05web.zoom.us/j/3106023771"))

    def test_a_message_with_no_zoom_at_all_is_fine(self):
        self.assertIsNone(RB.wrong_zoom("11280", "See you at 9:15 tomorrow."))

    def test_a_link_alone_on_file_does_not_flag_itself(self):
        """Office 23132 had only its link on file, and the 06 in "us06web"
        was read as part of the meeting number: every correct link it sent
        came back as the wrong room (Megan 2026-12-07)."""
        RB.set_zoom("23132", ["https://us06web.zoom.us/j/2359226159"])
        self.assertIsNone(RB.wrong_zoom(
            "23132", "https://us06web.zoom.us/j/2359226159"))
        self.assertIsNone(RB.wrong_zoom(
            "23132", "Meeting ID: 235 922 6159"))
        self.assertTrue(RB.wrong_zoom(
            "23132", "Zoom: https://us05web.zoom.us/j/3106023771"))

    def test_numbers_after_the_link_are_not_part_of_it(self):
        self.assertIsNone(RB.wrong_zoom(
            "11280", "Join https://us02web.zoom.us/j/2935077152 10 minutes "
                     "early please"))

    def test_a_link_with_a_passcode_is_still_the_office_room(self):
        self.assertIsNone(RB.wrong_zoom(
            "11280", "https://us02web.zoom.us/j/2935077152?pwd=abc123"))

    def test_clearing_the_links_turns_the_check_off(self):
        RB.set_zoom("11280", [])
        self.assertIsNone(RB.wrong_zoom(
            "11280", "Zoom: https://us05web.zoom.us/j/3106023771"))


class Pay(unittest.TestCase):
    def setUp(self):
        RB.OFFICE_PAY.clear()
        RB.set_pay("11280", 1000, 1500)

    def test_a_figure_inside_the_range_is_fine(self):
        self.assertIsNone(RB.pay_outside_range(
            "11280", "You'd earn $1,200 a week plus commission."))

    def test_a_figure_under_the_floor_is_caught(self):
        self.assertTrue(RB.pay_outside_range(
            "11280", "It's about $600 per week to start."))

    def test_a_figure_over_the_ceiling_is_caught(self):
        self.assertTrue(RB.pay_outside_range(
            "11280", "Reps make $4,000 a week here."))

    def test_a_range_inside_the_range_is_fine(self):
        self.assertIsNone(RB.pay_outside_range(
            "11280", "Weekly pay is $1,000 - $1,500."))

    def test_an_office_with_no_range_on_file_is_never_flagged(self):
        self.assertIsNone(RB.pay_outside_range(
            "99999", "It's about $600 per week."))

    def test_a_price_that_is_not_weekly_pay_is_ignored(self):
        self.assertIsNone(RB.pay_outside_range(
            "11280", "The plan is $60 a month."))

    def test_the_word_base_is_still_global(self):
        """Ruling 1 applies to every office, range or no range."""
        self.assertTrue(RB.says_base_pay("There is a base pay of $1,200."))


if __name__ == "__main__":
    unittest.main()


class StreetBoundary(unittest.TestCase):
    """A street suffix has to be a word, not the end of one.

    Megan 2026-10-06, shown a Zoom confirmation flagged as a wrong
    address: "last one isn't an address". "Rd" was matching the "rd" in
    "forward", so a meeting id plus a sentence read as a street."""

    def setUp(self):
        RB.ADDRESS_HISTORY.clear()
        RB.set_address_history(
            "11280", "5217 Tennyson Pkwy, Suite 100, Plano, Texas 75024",
            "3100 Premier Drive, Suite 207, Irving, Texas 75063")

    def test_a_meeting_id_is_not_an_address(self):
        self.assertIsNone(RB.wrong_address(
            "11280", "Meeting ID: 293 507 7152 We look forward to "
                     "speaking with you!"))

    def test_forward_does_not_become_a_road(self):
        self.assertIsNone(RB.wrong_address(
            "11280", "I look forward to it, 1234 is my code"))

    def test_the_temporary_windcrest_spot_only_passes_while_used(self):
        # Megan 2026-11-16: Windcrest was temporary; now fully Tennyson.
        import datetime as dt
        txt = "We are at 6865 Windcrest Dr Ste 200 Plano, TX 75024"
        self.assertIsNone(RB.wrong_address("11280", txt, dt.date(2026, 11, 10)))
        self.assertTrue(RB.wrong_address("11280", txt, dt.date(2026, 11, 16)))
        self.assertTrue(RB.wrong_address("11280", txt))
        self.assertTrue(RB.wrong_address(
            "11280", "We are at 6865 Windcrest Dr Ste 210 Plano, TX 75024",
            dt.date(2026, 11, 10)))

    def test_a_suite_passes_when_the_address_on_file_has_none(self):
        # Megan 2026-11-16, 19833: AI Settings have no suite, the emails
        # say Suite 106 — the right building, not a wrong address.
        RB.set_address_history("TESTNOSUITE",
                               "12727 Featherwood Dr, Houston, TX 77034")
        try:
            self.assertIsNone(RB.wrong_address(
                "TESTNOSUITE", "12727 Featherwood Drive Suite 106, Houston"))
            self.assertTrue(RB.wrong_address(
                "TESTNOSUITE", "1650 E Sand Lake Rd Suite 212, Orlando, FL"))
        finally:
            RB.ADDRESS_HISTORY.pop("TESTNOSUITE", None)

    def test_a_genuinely_wrong_address_still_fires(self):
        self.assertTrue(RB.wrong_address(
            "11280", "Our office is at 3100 Premier Drive, Suite 232 "
                     "Irving, TX 75063"))

    def test_the_old_street_after_the_move_still_fires(self):
        self.assertTrue(RB.wrong_address(
            "11280", "Come to 3100 Premier Dr, Irving TX"))

    def test_the_current_address_is_clean(self):
        self.assertIsNone(RB.wrong_address(
            "11280", "We are at 5217 Tennyson Pkwy Suite 100 Plano, TX"))

    def test_a_street_named_in_full_is_not_split(self):
        self.assertTrue(RB.wrong_address(
            "11280", "We're at 1901 N Highway 360, Grand Prairie"))


class UnitBoundary(unittest.TestCase):
    """A suite keyword has to be a word of its own.

    Megan 2026-10-06, shown September texts carrying the September
    address: "this address was correct on this week". "Ste" was matching
    inside "yesterday" and capturing "rday" as the suite number, so a
    correct address failed the suite check."""

    SEP = __import__("datetime").date(2026, 9, 22)
    OCT = __import__("datetime").date(2026, 10, 3)

    def setUp(self):
        RB.ADDRESS_HISTORY.clear()
        RB.set_address_history(
            "11280", "5217 Tennyson Pkwy, Suite 100, Plano, Texas 75024",
            "3100 Premier Drive, Suite 207, Irving, Texas 75063",
            self.OCT.replace(day=2))

    YESTERDAY = ("The text and email I sent yesterday has 3100 Premier "
                 "Drive Suite 207 Irving, Texas 75063")

    def test_yesterday_is_not_a_suite(self):
        self.assertIsNone(RB.wrong_address("11280", self.YESTERDAY, self.SEP))

    def test_the_same_text_after_the_move_is_wrong(self):
        self.assertTrue(RB.wrong_address("11280", self.YESTERDAY, self.OCT))

    def test_the_right_address_in_its_own_week_is_clean(self):
        self.assertIsNone(RB.wrong_address(
            "11280", "Our office is at 3100 Premier Drive, Suite 207, "
                     "Irving, TX", self.SEP))

    def test_a_genuinely_wrong_suite_still_fires_in_that_week(self):
        self.assertTrue(RB.wrong_address(
            "11280", "Our office is at 3100 Premier Drive, Suite 232 "
                     "Irving, TX", self.SEP))


class RetailTest(unittest.TestCase):
    """Megan 2026-11-17: a door-to-door job is never 'retail'."""

    def tearDown(self):
        RB.OFFICE_CAMPAIGN.pop("TESTRETAIL", None)

    def test_flags_what_the_ai_sent_jakiya(self):
        self.assertEqual(RB.says_retail(
            "TESTRETAIL", "the full-time, on-site AT&T Retail Associate, "
                          "Plano, TX position"), "Retail")
        self.assertTrue(RB.says_retail(
            "TESTRETAIL", "Yes, this is an in-store position with AT&T."))
        self.assertTrue(RB.says_retail(
            "TESTRETAIL", "You'd be working at an AT&T store"))

    def test_saying_it_is_not_retail_is_fine(self):
        self.assertIsNone(RB.says_retail(
            "TESTRETAIL", "This is not a retail or in-store job."))
        self.assertIsNone(RB.says_retail(
            "TESTRETAIL", "See you at the office tomorrow!"))
        self.assertIsNone(RB.says_retail(
            "TESTRETAIL", "this position is not an MLM program and is not "
                          "based inside Costco, Sam's Club, Walmart, or "
                          "other retail stores"))

    def test_the_ad_title_counts_once_not_per_sender(self):
        t = ("Congrats on being invited to a second interview for the AT&T "
             "Retail Associate (Spanish Needed), Carrollton, TX role!")
        self.assertIsNone(RB.says_retail("TESTRETAIL", t, titles_too=False))
        self.assertTrue(RB.says_retail(
            "TESTRETAIL", t + " Yes, it's an in-store job.", titles_too=False))
        self.assertEqual(RB.retail_titles([t, t]),
                         {"AT&T Retail Associate (Spanish Needed)": 2})

    def test_a_retail_campaign_is_left_alone(self):
        RB.set_campaign("TESTRETAIL", "Retail")
        self.assertIsNone(RB.says_retail("TESTRETAIL", "AT&T Retail Associate"))
        RB.set_campaign("TESTRETAIL", "D2D")
        self.assertTrue(RB.says_retail("TESTRETAIL", "AT&T Retail Associate"))


class HashSuite(unittest.TestCase):
    """A suite written "#100" is a suite.

    22992 (Aya Al-Khafaji) has "6535 E 82nd St #100" on file and its
    recruiters send "6535 E 82nd St, #100, Indianapolis, IN 46250" — every
    one of those read as "left the suite off" (Megan 2026-12-08)."""

    def setUp(self):
        RB.set_address_history("TESTHASH",
                               "6535 E 82nd St #100, Indianapolis, IN 46250")

    def tearDown(self):
        RB.ADDRESS_HISTORY.pop("TESTHASH", None)

    def test_the_hash_suite_is_not_left_off(self):
        from automations.sms_audit import analyze as A
        txt = "Our office address: 6535 E 82nd St, #100, Indianapolis, IN 46250"
        self.assertIsNone(RB.wrong_address("TESTHASH", txt))
        self.assertIsNone(A.address_no_suite("TESTHASH", txt))

    def test_suite_100_matches_hash_100(self):
        self.assertIsNone(RB.wrong_address(
            "TESTHASH", "We are at 6535 E 82nd St Suite 100, Indianapolis"))

    def test_no_suite_at_all_still_fires(self):
        from automations.sms_audit import analyze as A
        self.assertTrue(A.address_no_suite(
            "TESTHASH", "We are at 6535 E 82nd St, Indianapolis, IN 46250"))

    def test_a_wrong_hash_suite_fires(self):
        self.assertTrue(RB.wrong_address(
            "TESTHASH", "We are at 6535 E 82nd St #210, Indianapolis"))

    def test_a_hash_outside_the_address_is_not_a_suite(self):
        from automations.sms_audit import analyze as A
        self.assertTrue(A.address_no_suite(
            "TESTHASH", "You're #1 on our list! We are at 6535 E 82nd St. See you"))
