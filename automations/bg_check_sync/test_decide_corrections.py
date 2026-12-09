"""The BG Status cell must say what Sterling's emails say (2026-12-07).

The 12/7 start week had six rows Sterling disagreed with on start morning:
three typed in as Passed with no Score PASS, one stuck at Unperformable after
Sterling passed them, and one whose pass was older than the 30-day scan.
Names below are made up -- this repo is public. These
pin the two corrections in match.decide; run.py's 90-day status window is the
third fix.

    python -m unittest automations.bg_check_sync.test_decide_corrections
"""
import unittest

from automations.bg_check_sync import match, parse
from automations.bg_check_sync.parse import BGEvent


def person(current, first="Sam", last="Rivera"):
    return match.Person(first, last, match._norm_key(first, last), current,
                        [("D2D OBCL 12.7", 68)])


def ev(status, date, subject="", adj=False, first="Sam", last="Rivera"):
    return BGEvent(last=last, first=first, status=status, date=date,
                   subject=subject or status, needs_adjudication=adj)


class PassedWithoutAScorePass(unittest.TestCase):
    def test_review_email_takes_a_typed_pass_back_to_review(self):
        # 12/7 week: e-invite 12/3, moved to Review 12/7, sheet said Passed.
        d = match.decide(person("Passed"), [
            ev(parse.TAKEN_PENDING, "2026-12-03T10:00:00+00:00"),
            ev(parse.REVIEW, "2026-12-07T09:40:50+00:00")])
        self.assertEqual(d.new_status, parse.REVIEW)

    def test_eta_updates_only_take_a_typed_pass_back_to_pending(self):
        # 12/7 week: e-invite + four ETA slips, last one to 12/16.
        d = match.decide(person("Passed", "Dana", "Brooks"), [
            ev(parse.TAKEN_PENDING, "2026-11-23T19:43:36+00:00"),
            ev(parse.TAKEN_PENDING, "2026-12-04T17:20:05+00:00")])
        self.assertEqual(d.new_status, parse.TAKEN_PENDING)

    def test_a_real_score_pass_is_left_alone(self):
        d = match.decide(person("Passed"), [
            ev(parse.TAKEN_PENDING, "2026-12-01T10:00:00+00:00"),
            ev(parse.PASSED, "2026-12-02T10:00:00+00:00")])
        self.assertIsNone(d.new_status)

    def test_no_email_at_all_is_a_flag_not_a_write(self):
        # Could be a name Sterling spells differently (a middle name used as
        # the first); a human looks, the sync doesn't guess.
        d = match.decide(person("Passed"), [])
        self.assertIsNone(d.new_status)
        self.assertIn("no result email matched", d.flag)

    def test_a_pass_beats_a_later_unperformable_alert(self):
        # Both on the same day; the pass is the final word.
        d = match.decide(person("Passed", "Lee", "Park"), [
            ev(parse.PASSED, "2026-12-03T10:00:00+00:00"),
            ev(parse.UNPERFORMABLE, "2026-12-03T11:00:00+00:00")])
        self.assertIsNone(d.new_status)


class ScorePassClearsAnEarlierTerminal(unittest.TestCase):
    def test_unperformable_then_pass_becomes_passed(self):
        # 12/7 week: Unperformable 12/4, Score PASS 12/6.
        d = match.decide(person("Unperformable", "Jo", "Reyes"), [
            ev(parse.TAKEN_PENDING, "2026-12-04T10:00:00+00:00"),
            ev(parse.UNPERFORMABLE, "2026-12-04T11:00:00+00:00"),
            ev(parse.PASSED, "2026-12-06T10:00:00+00:00")])
        self.assertEqual(d.new_status, parse.PASSED)

    def test_unperformable_with_no_pass_stays(self):
        d = match.decide(person("Unperformable"), [
            ev(parse.UNPERFORMABLE, "2026-12-04T11:00:00+00:00")])
        self.assertIsNone(d.new_status)


class StillForwardOnly(unittest.TestCase):
    def test_a_late_eta_ping_never_undoes_review(self):
        d = match.decide(person("Review"), [
            ev(parse.REVIEW, "2026-12-01T10:00:00+00:00"),
            ev(parse.TAKEN_PENDING, "2026-12-05T10:00:00+00:00")])
        self.assertIsNone(d.new_status)

    def test_sent_advances_to_passed(self):
        # Sent on the sheet, Score PASS the morning of the start.
        d = match.decide(person("Sent", "Max", "Cole"), [
            ev(parse.PASSED, "2026-12-07T10:00:00+00:00")])
        self.assertEqual(d.new_status, parse.PASSED)


class ApostropheAndSpaceNames(unittest.TestCase):
    def setUp(self):
        self.roster = [person("Passed", "Pat", "O'Brien"),
                       person("Passed", "Ana", "De La Cruz")]
        self.events = [ev(parse.PASSED, "2026-12-04T10:00:00+00:00",
                          first="Pat", last="Obrien"),
                       ev(parse.PASSED, "2026-11-20T10:00:00+00:00",
                          first="Ana", last="Delacruz")]

    def test_status_read_matches_them(self):
        got = match.match_events_to_people(self.roster, self.events, squash=True)
        self.assertTrue(all(len(v) == 1 for v in got.values()))

    def test_name_work_does_not(self):
        got = match.match_events_to_people(self.roster, self.events)
        self.assertTrue(all(len(v) == 0 for v in got.values()))

    def test_two_people_squashing_alike_get_neither(self):
        roster = [person("Sent", "Ann", "De Leon"), person("Sent", "Ann", "Deleon")]
        got = match.match_events_to_people(
            roster, [ev(parse.PASSED, "2026-12-01T10:00:00+00:00",
                        first="Ann", last="De-Leon")], squash=True)
        # "De-Leon" norms to 'de leon' = exact match for the first; the
        # squash tier never runs. Neither must ever get it by squash alone:
        self.assertEqual(sum(len(v) for v in got.values()), 1)


class ScoreFailIsItsOwnStatus(unittest.TestCase):
    """Megan 2026-12-09: "there should also be a FAIL status". A Score FAIL
    email reads "Score FAIL" on the OBCL (red), not "Review" -- and still never
    "Failed", the false-fail Raf ruled out on 2026-07-20."""

    def test_the_email_classifies_as_score_fail_for_a_human_to_confirm(self):
        e = parse.classify("noreply@fadv.co",
                           "Background Check Complete - Score FAIL",
                           "Applicant: Rivera, Sam Score: Review/Adverse Action",
                           date="2026-12-08T10:00:00+00:00")
        self.assertEqual(e.status, parse.SCORE_FAIL)
        self.assertTrue(e.needs_adjudication)

    def test_review_on_the_sheet_moves_up_to_score_fail(self):
        d = match.decide(person(parse.REVIEW), [
            ev(parse.SCORE_FAIL, "2026-12-08T10:00:00+00:00", adj=True)])
        self.assertEqual(d.new_status, parse.SCORE_FAIL)

    def test_a_plain_complete_after_it_does_not_hide_the_fail(self):
        d = match.decide(person(parse.SCORE_FAIL), [
            ev(parse.SCORE_FAIL, "2026-12-08T10:00:00+00:00", adj=True),
            ev(parse.COMPLETE, "2026-12-09T10:00:00+00:00")])
        self.assertIsNone(d.new_status)

    def test_a_score_pass_after_adjudication_still_wins(self):
        d = match.decide(person(parse.SCORE_FAIL), [
            ev(parse.SCORE_FAIL, "2026-12-08T10:00:00+00:00", adj=True),
            ev(parse.PASSED, "2026-12-12T10:00:00+00:00")])
        self.assertEqual(d.new_status, parse.PASSED)


if __name__ == "__main__":
    unittest.main()
