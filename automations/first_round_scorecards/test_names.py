"""names.py: who ran a 1st round, from the ARS Interview Tracker (fakes only, no reads)."""
import unittest

from automations.first_round_scorecards import board, names, run

DAY = "2026-12-08"
ROWS = [
    # id, office, Date 1st Rd, 1st Round Interviewer, Full Name
    ["1", "jamis-garay-new", DAY, "Naiara Ruiz Diaz", "Michael Bolden"],
    ["2", "jamis-garay-new", DAY, "Naiara Ruiz Diaz", "Tatiana Ramirez"],
    ["3", "jamis-garay-new", DAY, "Mavi", "Robert Cronk"],
    ["4", "rashad-reed", DAY, "Leny Menjivar", "Nick Duarte"],
    ["5", "rashad-reed", DAY, "Leny Menjivar", "Zoe Hutchings"],
    ["6", "rashad-reed", DAY, "Maru Soler", "Zoe Hutchings"],
    ["7", "isaiah-revelle", "2026-12-01", "Ludmila Abril", "Someone Else"],
    ["8", "raf-hidalgo-3rd-funnel", DAY, "Aldana Canosa", "Kat Cashion"],
]
ROSTER = ["Naiara Ruiz Diaz", "Mavi Ferrero", "Leny Menjivar", "Maru Soler", "Ludmila Abril",
          "Ludmila Alvarellos", "Aldana Canosa", "Evangelina Roca"]
ALIASES = [["algemar-kennel", "Mavi", "Mavi Ferrero"]]
OFFICES = [["jamis-garay-new", "Jamis Garay new"], ["rashad-reed", "Rashad Reed"],
           ["isaiah-revelle", "Isaiah Revelle"], ["raf-hidalgo-3rd-funnel", "Raf Hidalgo 3rd Funnel"],
           ["nii-teiko", "Nii Teiko"], ["joseph-logan", "Joseph Logan"]]


def tracker():
    return names.Tracker(ROWS, ROSTER, ALIASES, OFFICES)


class TrackerTest(unittest.TestCase):
    def test_tracker_names_the_person_behind_a_zoom(self):
        # the recording started after the intro: no name heard, the tracker knows
        self.assertEqual(tracker().resolve(DAY, "Jamis Garay", "", ["Mike (Michael Bolden)"]), "Naiara")

    def test_misheard_name_becomes_the_real_one(self):
        t = tracker()
        self.assertEqual(t.resolve(DAY, "Jamis Garay", "Nayara", ["Tatiana Ramirez"]), "Naiara")
        # no applicant found: the heard name, one letter off someone who works the office
        self.assertEqual(t.resolve(DAY, "Jamis Garay", "Nayara", ["Nobody Here"]), "Naiara")

    def test_short_name_from_name_matches(self):
        self.assertEqual(tracker().resolve(DAY, "Jamis Garay", "", ["Robert Cronk"]), "Mavi")

    def test_split_vote_is_not_used(self):
        # Zoe is typed under Leny AND Maru: half each -> no pick, the heard name wins
        t = tracker()
        self.assertIsNone(t.vote(DAY, "Rashad Reed", ["Zoe Hutchings"]))
        self.assertEqual(t.resolve(DAY, "Rashad Reed", "Maru", ["Zoe Hutchings"]), "Maru")
        # with a second applicant only Leny has, Leny carries 1.5 of 2 = 75%
        self.assertEqual(t.vote(DAY, "Rashad Reed", ["Zoe Hutchings", "Nick Duarte"]), "Leny Menjivar")

    def test_unknown_heard_name_is_left_to_run(self):
        self.assertIsNone(tracker().resolve(DAY, "Rashad Reed", "Venus", ["Nobody Here"]))

    def test_two_people_with_one_first_name_show_whole(self):
        t = tracker()
        self.assertEqual(t.display("Ludmila Abril"), "Ludmila Abril")
        self.assertEqual(t.display("Leny Menjivar"), "Leny")
        # 'Ludmila' heard on Isaiah's: the Ludmila who worked that office lately
        self.assertEqual(t.resolve(DAY, "Isaiah Revelle", "Ludmila", []), "Ludmila Abril")
        # on an office neither has worked lately: no guess
        self.assertIsNone(t.resolve(DAY, "Rashad Reed", "Ludmila", []))

    def test_office_spellings(self):
        t = tracker()
        self.assertEqual(t.office("Jamis Garay"), "jamis-garay-new")
        self.assertEqual(t.office("Nii Tagoe"), "nii-teiko")
        self.assertEqual(t.office("Joe Logan"), "joseph-logan")
        self.assertIsNone(t.office("Andre Burton"))

    def test_other_office_id_falls_back_to_the_whole_day(self):
        # typed under the 3rd funnel's id, recorded on Raf's own Zoom
        self.assertEqual(tracker().resolve(DAY, "Rafael Hidalgo", "", ["Kat Cashion (Catherine)"]), "Aldana")


class LoadSafeTest(unittest.TestCase):
    def test_busy_sheet_is_retried_then_given_up(self):
        import datetime as dt
        from unittest import mock
        calls = []
        def busy(day):
            calls.append(day)
            raise RuntimeError("HttpError 429 Quota exceeded")
        with mock.patch.object(names, "load", busy), mock.patch("time.sleep"):
            self.assertIsNone(names.load_safe(dt.date(2026, 12, 8)))
        self.assertEqual(len(calls), 4)

    def test_other_errors_are_not_retried(self):
        import datetime as dt
        from unittest import mock
        calls = []
        def broken(day):
            calls.append(day)
            raise RuntimeError("invalid_grant")
        with mock.patch.object(names, "load", broken), mock.patch("time.sleep"):
            self.assertIsNone(names.load_safe(dt.date(2026, 12, 8)))
        self.assertEqual(len(calls), 1)


class InterviewerTest(unittest.TestCase):
    def m(self):
        return {"recorded_by": {"email": "shared-zoom@example.com", "name": "ZOOM 26"},
                "recording_start_time": "2026-12-08T15:00:00Z", "owner": "Jamis Garay"}

    def test_tracker_first_then_heard_then_zoom(self):
        t = tracker()
        self.assertEqual(run.interviewer(self.m(), {"interviewer_name": "Nayara",
                                                    "applicants": ["Michael Bolden"]}, t), "Naiara")
        self.assertEqual(run.interviewer(self.m(), {"interviewer_name": "Venus",
                                                    "applicants": []}, t), "Venus")

    def test_no_tracker_is_the_old_way(self):
        self.assertEqual(run.interviewer(self.m(), {"interviewer_name": "Nayara",
                                                    "applicants": ["Michael Bolden"]}), "Nayara")


class SamePersonKnownTest(unittest.TestCase):
    def test_two_real_interviewers_are_never_asked(self):
        r = lambda who: {"interviewer": who, "date": DAY, "time": "", "score": 50,  # noqa: E731
                         "office": "Isaiah Revelle", "flags": [], "missed": [], "coaching": []}
        rows = [r("Ludmila Abril")] * 3 + [r("Ludmila Alvarellos")] + [r("Ludmilla")]
        got = [x[:2] for x in board.candidates(rows, [], {"Ludmila Abril", "Ludmila Alvarellos"})]
        self.assertNotIn(["Ludmila Abril", "Ludmila Alvarellos"], got)
        self.assertIn(["Ludmila Abril", "Ludmilla"], got)


if __name__ == "__main__":
    unittest.main()
