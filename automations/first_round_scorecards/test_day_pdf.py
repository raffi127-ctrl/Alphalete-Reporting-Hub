"""day_pdf: one PDF per interviewer per day (HTML only here: no browser, no sends)."""
import datetime as dt
import unittest

from automations.first_round_scorecards import day_pdf, grade
from automations.first_round_scorecards import test_run as t


def meeting(rid, start):
    return {**t.MEETING, "recording_id": rid, "recording_start_time": start,
            "recording_end_time": start.replace("T15", "T16"), "owner": "Jamis Garay"}


ROWS = [
    (meeting(2, "2026-12-08T15:47:15Z"), t.result(office_job=True, wrap_up=False), ""),
    (meeting(1, "2026-12-08T14:10:00Z"), t.result(), ""),
    (meeting(3, "2026-12-08T15:55:00Z"), None, "empty"),
]


class SummaryTest(unittest.TestCase):
    def test_overall_grade_is_the_average_of_scored_interviews(self):
        s = day_pdf.summary(ROWS)
        self.assertEqual((s["n"], s["not_scored"]), (2, 1))
        a, b = (grade.score(r)["score"] for _, r, _ in ROWS[:2])
        self.assertEqual(s["avg"], round((a + b) / 2))
        self.assertEqual(s["red_hit"], 1)
        self.assertEqual(s["clean"], 1)
        self.assertEqual(dict(s["misses"]), {"office_job": 1, "wrap_up": 1})

    def test_nothing_scored(self):
        self.assertIsNone(day_pdf.summary([ROWS[2]])["avg"])


class ColourTest(unittest.TestCase):
    """Tiles use the same scale as the scores: a 64% tile is yellow like a 64."""

    def test_must_dos_box(self):
        self.assertIn("#1d6b3d", day_pdf._must_style(65, 72))     # 90%: green
        self.assertIn("#7a5c00", day_pdf._must_style(46, 72))     # 64%: yellow
        self.assertIn("#a14f00", day_pdf._must_style(36, 72))     # 50%: orange
        self.assertIn("#b3261e", day_pdf._must_style(35, 72))     # under 50%: red

    def test_90_plus_tile_on_the_same_scale(self):
        col = lambda part: day_pdf._scale_style(part, 12)  # noqa: E731
        self.assertIn("#b3261e", col(0))                          # none: red
        self.assertIn("#a14f00", col(6))                          # half: orange
        self.assertIn("#7a5c00", col(8))                          # 67%: yellow
        self.assertIn("#1d6b3d", col(11))                         # 92%: green
        self.assertIn("#1d6b3d", col(12))


class BreakdownTest(unittest.TestCase):
    def test_wrong_and_right_lines(self):
        bad, good = day_pdf._breakdown(day_pdf._you(
            'She asked about the schedule @08:38, but never asked "Overall, is this a comfortable '
            'compensation rate for you?". The script says "Overall, is this..."'))
        self.assertEqual(bad, ['You never asked "Overall, is this a comfortable compensation rate for you?".'])
        self.assertEqual(good, ["You asked about the schedule @08:38."])

    def test_none_asked_is_a_miss(self):
        bad, good = day_pdf._breakdown("None of the three check-in questions were asked. "
                                       "The interview ended before those sections.")
        self.assertEqual((len(bad), good), (2, []))


class HeatTest(unittest.TestCase):
    def test_fix_first_bars_run_yellow_to_red(self):
        self.assertEqual(day_pdf._heat(12, 12), "#c62f22")          # every interview: red
        self.assertEqual(day_pdf._heat(0, 12), "#e8c23a")           # rare: yellow, never green
        red = lambda c: int(c[1:3], 16) - int(c[3:5], 16)         # how much redder than yellow
        self.assertGreater(red(day_pdf._heat(12, 12)), red(day_pdf._heat(10, 12)))
        self.assertGreater(red(day_pdf._heat(10, 12)), red(day_pdf._heat(2, 12)))
        self.assertGreater(red(day_pdf._heat(2, 12)), red(day_pdf._heat(1, 12)))


class TabColourTest(unittest.TestCase):
    def test_tabs_run_red_orange_yellow_green(self):
        real = day_pdf.grade.score
        try:
            for score, bg in ((49, "#d63a2f"), (50, "#ff9a2e"), (59, "#ff9a2e"), (60, "#e8b923"),
                              (89, "#e8b923"), (90, "#2f9e5f"), (100, "#2f9e5f")):    # green only at 90+
                day_pdf.grade.score = lambda _r, s=score: {"score": s}
                self.assertIn(bg, day_pdf._tab_style({"items": {}}, ""), score)
        finally:
            day_pdf.grade.score = real


class Top3Test(unittest.TestCase):
    KIND = {"pay": "must", "management": "must", "off_script_pay": "red", "wrap_up": "must",
            "schedule": "must", "cancel_ok": "red", "mon_fri": "red", "commute": "must"}

    def top(self, per):
        return day_pdf._top3([{"missed": m} for m in per], self.KIND)

    def test_one_point_per_part_of_the_script(self):
        # 10 calls skip the pay, 2 others quote it off script: ONE pay point, 12 of 12
        per = [["wrap_up", "pay"]] * 10 + [["wrap_up", "off_script_pay", "management"]] * 2
        self.assertEqual(self.top(per), [(["wrap_up"], 12), (["pay", "off_script_pay"], 12),
                                         (["management"], 2)])

    def test_show_up_items_first_then_most_missed_red_wins_tie(self):
        per = [["commute"]] * 5 + [["cancel_ok"], ["mon_fri"], ["management"]]
        self.assertEqual(self.top(per), [(["cancel_ok"], 1), (["commute"], 5), (["mon_fri"], 1)])

    def test_friday_says_monday(self):
        self.assertEqual(day_pdf._next_day(dt.date(2026, 12, 10)), "tomorrow")   # Thursday
        self.assertEqual(day_pdf._next_day(dt.date(2026, 12, 11)), "Monday")     # Friday

    def test_every_item_has_a_focus_line(self):
        self.assertEqual({k for k, _, _ in day_pdf.grade.ITEMS} - set(day_pdf.FOCUS), set())

    def test_every_focus_point_has_a_why(self):
        self.assertEqual(set(day_pdf.FOCUS) - set(day_pdf.WHY), set())


class SectionTest(unittest.TestCase):
    def test_parts_in_script_order_counting_interviews_right(self):
        per = [{"missed": ["wrap_up", "pay"], "na": []}, {"missed": ["management"], "na": []},
               {"missed": [], "na": ["pay", "schedule", "commute"]}]
        got = day_pdf._section_scores(per)
        self.assertEqual([n for n, _, _ in got], ["Intro", "Q&A", "Company background",
                                                  "Pay structure", "Schedule", "Wrap up"])
        self.assertEqual(got[0][1:], (0, 0))                       # intro: not graded
        self.assertEqual(got[1][1:], (0, 0))                       # Q&A: not graded
        self.assertEqual(got[2][1:], (2, 3))                       # company: 1 missed management
        # the 3rd's script leaves the pay and schedule for later, but its red flags
        # (quoting pay, saying 9-5) still count, so the part still applies
        self.assertEqual(got[3][1:], (2, 3))
        self.assertEqual(got[4][1:], (3, 3))
        self.assertEqual(got[5][1:], (2, 3))


class ShortCallTest(unittest.TestCase):
    """Megan, 2026-12-09: a short interview = no time taken to build a relationship.
    On from 12/14 at 20 minutes or less; a flag only, never in the score."""

    def setUp(self):
        self._was, day_pdf.SHORT_ON = day_pdf.SHORT_ON, True

    def tearDown(self):
        day_pdf.SHORT_ON = self._was

    def test_on(self):
        self.assertTrue(self._was)       # Megan 12/14: on, at 20 minutes or less

    def _m(self, mins):
        return {"recording_start_time": "2026-12-08T15:00:00Z",
                "recording_end_time": f"2026-12-08T15:{mins:02d}:00Z"}

    def test_20_or_less_is_flagged(self):
        self.assertTrue(day_pdf._short(self._m(19), {"items": {}}))
        self.assertTrue(day_pdf._short(self._m(20), {"items": {}}))
        self.assertFalse(day_pdf._short(self._m(21), {"items": {}}))

    def test_no_length_is_not_flagged(self):
        self.assertFalse(day_pdf._short({}, {"items": {}}))

    def test_average_length_on_the_overall_page(self):
        # Megan 12/14: average interview length, to watch them get to 20+.
        # A late-started recording or one with no length is left out.
        scored = [(self._m(10), {"items": {}}, ""), (self._m(15), {"items": {}}, ""),
                  (self._m(5), {"items": {}, "missed_start": True}, ""), ({}, {"items": {}}, "")]
        self.assertEqual(day_pdf._avg_minutes(scored), 12)          # (10 + 15) / 2, rounded
        self.assertIn("Average interview: 12 min", day_pdf._length(12))
        self.assertIn('class="len low"', day_pdf._length(12))
        self.assertIn('class="len ok"', day_pdf._length(24))
        self.assertEqual(day_pdf._length(None), "")

    def test_late_recording_or_no_grade_is_not_flagged(self):
        self.assertFalse(day_pdf._short(self._m(12), {"items": {}, "missed_start": True}))
        self.assertFalse(day_pdf._short(self._m(12), None))


class ScriptOrderTest(unittest.TestCase):
    def test_the_script_order_the_team_uses_today(self):
        from automations.first_round_scorecards import script_doc
        heads = [segs[0][0] for kind, segs in script_doc.blocks("") if kind == "h"]
        self.assertEqual(heads, ["Introduction", "Q&A", "Company background - what we do",
                                 "Pay structure", "Schedule", "Wrap up"])


class YouTest(unittest.TestCase):
    """Megan, 2026-12-09: the interviewer reads it herself -- "you", not "she"."""
    def test_she_becomes_you_but_quotes_stay(self):
        self.assertEqual(day_pdf._you('She said "she will call" @10:02 and she was clear. The script has her explain pay on her own.'),
                         'You said "she will call" @10:02 and you were clear. The script has you explain pay on your own.')


class ScriptDocTest(unittest.TestCase):
    def test_whole_script_with_the_offices_own_lines(self):
        from automations.first_round_scorecards import grade, script_doc
        # Atef: Rafael's shape with his own pay (Jamis's office skips the pay
        # since Camila's office sheet, 2026-12-16)
        lines = dict(grade.build("Atef Choudhury")["portions"])
        text = " ".join(t for _, segs in script_doc.blocks("Atef Choudhury") for t, _ in segs)
        self.assertIn("Hey everyone, hope you're doing great", text)
        self.assertIn(lines["pay_entry"], text)
        self.assertIn(lines["wrap_up"], text)
        # Atef's PDF goes from the pay straight to the schedule (12/16)
        self.assertNotIn("comfortable compensation rate", text)
        rafael = " ".join(t for _, segs in script_doc.blocks("Rafael Hidalgo") for t, _ in segs)
        self.assertIn("Overall, is this a comfortable compensation rate for you?", rafael)

    def test_other_shaped_script_shows_its_graded_lines(self):
        from automations.first_round_scorecards import grade, script_doc
        self.assertFalse(script_doc.full("Roshan Ahmad"))
        keys = [segs[0][1] for _, segs in script_doc.blocks("Roshan Ahmad")]
        self.assertEqual(keys, [k for k, _ in grade.build("Roshan Ahmad")["portions"]])


class PageTest(unittest.TestCase):
    def setUp(self):
        self.html = day_pdf.build_html("Valentina", dt.date(2026, 12, 8), ROWS,
                                       {"2": "https://docs.google.com/d/AUDIT2"})

    def test_overall_first_then_a_tab_per_interview_by_time(self):
        h = self.html
        self.assertLess(h.index('id="overall"'), h.index('id="call-1"'))
        self.assertIn('id="call-3"', h)
        # sorted by start time (CT): 8:10 AM is tab 1, the 9:47 AM one is tab 2
        self.assertLess(h.index('href="#call-1" class="">8:10 AM'), h.index('href="#call-2" class="">9:47 AM'))
        # every page carries the tab row
        self.assertEqual(h.count('<div class="page" id="call-'), 3)

    def test_links_work(self):
        h = self.html
        self.assertIn('href="#call-2"', h)
        self.assertNotIn("Full audit doc", h)                       # the page is the audit (Megan, 12/9)
        self.assertIn("https://fathom.video/share/x", h)

    def test_script_lines_are_cards_in_what_went_wrong(self):
        # Megan, 2026-12-09: no separate "Other script lines"; "Correct verbiage"
        import copy
        r = copy.deepcopy(next(r for _, r, why in ROWS if r and not why))
        r["skipped_portions"] = [{"portion": "management", "kind": "incorrect_verbiage",
                                  "note": '"within six months" @08:07'}]
        h = day_pdf.build_html("Valentina", dt.date(2026, 12, 8), [(ROWS[0][0], r, "")])
        self.assertNotIn("Other script lines", h)
        self.assertNotIn("Different words", h)
        self.assertIn("Correct verbiage: management", h)

    def test_not_scored_interview_still_has_a_tab(self):
        self.assertIn("Not scored — empty", self.html)

    def test_one_script_each_part_in_the_colour_of_its_link(self):
        h = self.html
        self.assertNotIn("Coaching", h)
        self.assertEqual(h.count('class="page doc"'), 1)                     # one script
        wrap = day_pdf.PART_COLORS["wrap_up"]
        self.assertIn(f'style="background:{wrap}" href="#script-std-wrap_up">View the script →</a>', h)
        self.assertIn(f'<mark id="script-std-wrap_up" style="background:{wrap}">', h)
        self.assertIn("Hey everyone, hope you", h)                            # the whole script
        self.assertIn('<span id="script-std-commute">', h)                    # done: not highlighted

    def test_file_name(self):
        self.assertEqual(day_pdf.file_name("Ludmila Abril", dt.date(2026, 12, 8)),
                         "Ludmila-Abril-1st-round-scorecard-2026-12-08.pdf")


if __name__ == "__main__":
    unittest.main()


class StrengthTest(unittest.TestCase):
    """Megan, 2026-12-14: 'Your biggest strength' above the top 3, to focus on
    progression: her best must-do, and what jumped most since her last day."""
    KIND = {"pay": "must", "commute": "must", "check_ins": "must", "wrap_up": "must",
            "nine_to_five": "red"}

    def _per(self, done):
        """done = [{key: did it}] per interview."""
        return [{"counted": list(d), "missed": [k for k, ok in d.items() if not ok]} for d in done]

    def test_best_must_do_that_isnt_on_her_fix_list(self):
        per = self._per([{"pay": True, "commute": True, "check_ins": False},
                         {"pay": True, "commute": False, "check_ins": False},
                         {"pay": True, "commute": True, "check_ins": True}])
        self.assertEqual(day_pdf._strength(per, self.KIND), ("pay", 3, 3))
        self.assertEqual(day_pdf._strength(per, self.KIND, fixing={"pay"}), ("commute", 2, 3))
        self.assertIsNone(day_pdf._strength(self._per([{"pay": False}]), self.KIND))
        # a red flag avoided is not a "strength"
        self.assertIsNone(day_pdf._strength(self._per([{"nine_to_five": False}]), self.KIND))

    def test_most_improved_needs_a_real_jump(self):
        now = self._per([{"commute": True, "pay": True}] * 3 + [{"commute": False, "pay": True}])
        before = self._per([{"commute": False, "pay": True}] * 3 + [{"commute": True, "pay": True}])
        self.assertEqual(day_pdf._jump(now, before, self.KIND), ("commute", 3, 4, 1, 4))
        self.assertIsNone(day_pdf._jump(before, now, self.KIND))      # went down: nothing

    def test_on_the_overall_page_above_the_top_3(self):
        rows = [(dict(t.MEETING, recording_id=i), t.result(), "") for i in (1, 2)]
        page = day_pdf.build_html("Valentina", dt.date(2026, 9, 29), rows)
        self.assertIn("Your biggest strength", page)
        if "Your top 3" in page:
            self.assertLess(page.index("Your biggest strength"), page.index("Your top 3"))
        self.assertNotIn("Most improved", page)                         # no earlier day given

    def test_when_says_the_weekday_or_the_date(self):
        fri = dt.date(2026, 12, 11)
        self.assertEqual(day_pdf._when(dt.date(2026, 12, 10), fri), "on Thursday")
        self.assertEqual(day_pdf._when(dt.date(2026, 12, 1), fri), "on Dec 1")
