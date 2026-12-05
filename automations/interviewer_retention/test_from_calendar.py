"""Pure tests for from_calendar.py (the rules proven on 11280, 2026-11-24).

    python -m unittest automations.interviewer_retention.test_from_calendar
"""
import unittest

from automations.interviewer_retention import boxes as bx
from automations.interviewer_retention import from_calendar as fc


class Names(unittest.TestCase):
    def setUp(self):
        self.names = fc.load_names("11280")

    def test_full_name_to_ars_name_ignoring_accents_and_case(self):
        self.assertEqual(fc.interviewer("Gabriela Munoz Toro", self.names), "Gabriela MT")
        self.assertEqual(fc.interviewer("maria victoria ferrero", self.names), "Mavi")

    def test_blank_done_by_is_flagged_not_guessed(self):
        self.assertEqual(fc.interviewer("None", self.names), fc.NOT_MARKED)
        self.assertEqual(fc.interviewer("", self.names), fc.NOT_MARKED)

    def test_raf_in_done_by_is_owner(self):
        # Camila 12/4: hopped off during the welcoming, no interviewer yet -> Owner
        self.assertEqual(fc.interviewer("Raf Hidalgo", self.names), "Owner")

    def test_unknown_name_is_flagged_never_guessed(self):
        with self.assertRaises(fc.UnknownInterviewer):
            fc.interviewer("Victoria Gomez", self.names)


class FirstRound(unittest.TestCase):
    def test_outcomes(self):
        self.assertEqual(fc.first_round("radio1", "Disqualified (11-24)", ""), (bx.DISQUALIFY, "", ""))
        self.assertEqual(fc.first_round("radio1", "Declined (11-24)", "Declined Next Round"),
                         (bx.DECLINED, "", ""))
        self.assertIsNone(fc.first_round("radio2", "Reschedule 1st Pause", "Left Message"))

    def test_invite_call(self):
        self.assertEqual(fc.first_round("2nd On Nov 25", "Assigned 2nd", "Invite to next – Booked"),
                         (bx.QUALIFY, bx.ANSWERED, bx.BOOKED))
        self.assertEqual(fc.first_round("radio1", "Schedule 2nd", "Declined Next Round"),
                         (bx.QUALIFY, bx.ANSWERED, "Not Booked"))
        self.assertEqual(fc.first_round("radio1", "Schedule 2nd", "Invite to next – SMS sent"),
                         (bx.QUALIFY, bx.NO_ANSWER, ""))

    def test_reschedule_requested_is_not_an_interview(self):
        # Camila 12/4: a reschedule is interviewed for real another day; a row now duplicates it
        self.assertIsNone(fc.first_round("radio1", "Schedule 2nd | Disqualify", "Rescheduled Requested"))
        self.assertEqual(fc.first_round("radio1", "Declined (12-03)", "Rescheduled Requested"),
                         (bx.DECLINED, "", ""))     # a Decline click still wins

    def test_show_up_not_marked_yet_is_not_counted(self):
        self.assertIsNone(fc.first_round("", "Schedule 2nd | Disqualify", "Invite to next – Booked"))

    def test_no_invite_status_is_left_blank_like_the_sheet(self):
        self.assertEqual(fc.first_round("radio1", "Schedule 2nd", ""), (bx.QUALIFY, "", ""))


class OfferedBob(unittest.TestCase):
    def test_rules_proven_on_six_weeks(self):
        self.assertEqual(fc.offered_bob("Brought on Board (Nov 30) | Pause", "BOB - Booked"), ("YES", "BOB"))
        self.assertEqual(fc.offered_bob("Disqualified (11-24) | Undisqualify", "Rejected or Not qualified"), ("NO", ""))
        self.assertEqual(fc.offered_bob("Declined (11-24) | Undecline", "Rejected or Not qualified"), ("YES", "Declined"))
        self.assertEqual(fc.offered_bob("First Day of Sales | Disqualify", "BOB - Called – SMS Sent"), ("YES", "No Answer"))
        self.assertEqual(fc.offered_bob("Reschedule 2nd | Pause", "Cancelled"), ("", ""))


class SecondRound(unittest.TestCase):
    def test_offer_dropdown_means_showed_even_when_leader_said_no(self):
        self.assertEqual(fc.second_round(True, "Rejected or Not qualified"), bx.SHOWED)

    def test_no_show_split_by_follow_up_status(self):
        self.assertEqual(fc.second_round(False, "Rescheduled Requested"), bx.RESCHEDULE)
        self.assertEqual(fc.second_round(False, "Cancelled"), bx.CANCELLED)
        self.assertEqual(fc.second_round(False, "Called"), bx.NO_SHOW)


if __name__ == "__main__":
    unittest.main()
