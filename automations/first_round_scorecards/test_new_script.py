"""Valentina is graded on the NEW 1st round script; everyone else is not
(Megan, 2026-12-14). No AI, no Drive, no Slack here: the grader is faked."""
import datetime as dt
import unittest
from unittest import mock

from automations.first_round_scorecards import board, day_pdf, doc, grade, run, script_doc
from automations.first_round_scorecards import test_run as t


def new_result(start="at_start", verbiage=(), skipped=(), **happened):
    items = {k: {"happened": kind == "must", "note": ""} for k, _, kind in grade.NEW_ITEMS}
    for k, v in happened.items():
        items[k]["happened"] = v
    gaps = [{"portion": k, "kind": "skipped", "note": "Never came up. @3:37"} for k in skipped]
    gaps += [{"portion": k, "kind": "incorrect_verbiage", "note": '"six months" @09:08'}
             for k in verbiage]
    return {"is_interview": True, "not_interview_reason": "", "interviewer_name": "Valentina",
            "applicants": ["Chloe Beckwith"], "items": items, "skipped_portions": gaps,
            "coaching": ["Ask each person about leading."], "applicant_questions": [],
            "recording_started": start, "script_office": "Rafael Hidalgo", "script": grade.NEW}


def meeting(rid, start):
    return {**t.MEETING, "recording_id": rid, "recording_start_time": start,
            "recording_end_time": start.replace("T15", "T16"), "owner": "Rafael Hidalgo"}


class ChecklistTest(unittest.TestCase):
    def test_everyones_red_flags_then_the_new_scripts_parts(self):
        reds = [k for k, _, kind in grade.ITEMS if kind == "red"]
        self.assertEqual([k for k, _, kind in grade.NEW_ITEMS if kind == "red"], reds)
        self.assertEqual([k for k, _, kind in grade.NEW_ITEMS if kind == "must"],
                         ["intro", "chit_chat", "management", "strengths", "looking_for", "pay",
                          "schedule", "commute", "check_ins", "start_date", "wrap_up"])

    def test_every_item_has_a_rule_and_a_short_name(self):
        rules = grade.build_new()["rules"]
        for k, _, _ in grade.NEW_ITEMS:
            self.assertIn(f"- {k}: ", rules)
            self.assertIn(k, grade.SHORT)

    def test_no_question_round(self):
        self.assertIn("NO question round", grade.build_new()["system"])
        self.assertNotIn("Tell me a little bit about yourself", grade.build_new()["system"])

    def test_the_offices_own_pay_numbers(self):
        raf = dict(grade.build_new("Rafael Hidalgo")["portions"])
        self.assertIn("$1,000 to $1,500 a week", raf["pay_entry"])
        self.assertIn("$65,000 and $80,000", raf["pay_manager"])
        self.assertIn("$250,000 or more", raf["pay_senior"])
        khalil = dict(grade.build_new("Khalil Mansour")["portions"])
        self.assertIn("$900 to $1,200 a week", khalil["pay_entry"])
        self.assertIn("$65,000 and $75,000", khalil["pay_manager"])

    def test_schema_has_her_items_and_portions(self):
        props = grade.NEW_SCHEMA["properties"]
        self.assertEqual(props["items"]["required"], [k for k, _, _ in grade.NEW_ITEMS])
        self.assertIn("recording_started", grade.NEW_SCHEMA["required"])
        self.assertEqual(props["skipped_portions"]["items"]["properties"]["portion"]["enum"],
                         [k for k, _ in grade.build_new()["portions"]])
        # the old scorecard's schema is untouched
        self.assertEqual(grade.SCHEMA["properties"]["items"]["required"],
                         [k for k, _, _ in grade.ITEMS])
        self.assertNotIn("recording_started", grade.SCHEMA["properties"])


class AnswerShapeTest(unittest.TestCase):
    """Her items come back as one "YES — note" string each (a smaller schema)."""

    def test_yes_no_lines_become_the_usual_items(self):
        got = grade._from_lines({"chit_chat": "NO — never asked about the best job @01:40",
                                 "intro": "YES - all three parts @00:05",
                                 "pay": {"happened": True, "note": "already a dict"}})
        self.assertEqual(got["chit_chat"], {"happened": False,
                                            "note": "never asked about the best job @01:40"})
        self.assertEqual(got["intro"], {"happened": True, "note": "all three parts @00:05"})
        self.assertTrue(got["pay"]["happened"])

    def test_an_answer_without_yes_or_no_is_a_failed_grade(self):
        with self.assertRaises(RuntimeError):
            grade._from_lines({"intro": "Maybe -- she sort of did"})

    def test_schema_asks_for_one_string_per_item(self):
        props = grade.NEW_SCHEMA["properties"]["items"]["properties"]
        self.assertEqual({v["type"] for v in props.values()}, {"string"})


class ScoreTest(unittest.TestCase):
    def test_counted_on_her_checklist(self):
        s = grade.score(new_result())
        self.assertEqual(s["score"], 100)
        self.assertEqual(len(s["counted"]), len(grade.NEW_ITEMS))
        self.assertEqual(s["script"], grade.NEW)

    def test_a_miss_and_a_red_flag(self):
        s = grade.score(new_result(chit_chat=False, office_job=True))
        self.assertEqual(s["missed"], ["office_job", "chit_chat"])
        self.assertEqual(s["score"], round(100 * 17 / 19))

    def test_wrong_words_cost_half_an_item(self):
        s = grade.score(new_result(verbiage=["management"]))
        self.assertEqual(s["score"], round(100 * 18.5 / 19))
        self.assertEqual([k for k, _, _ in grade.verbiage(new_result(verbiage=["management"]))],
                         ["management"])

    def test_a_late_recording_isnt_marked_down_for_what_it_missed(self):
        s = grade.score(new_result("during_chit_chat", intro=False, chit_chat=False))
        self.assertEqual(s["na"], ["chit_chat", "intro"])
        self.assertEqual(s["score"], 100)
        self.assertEqual(grade.score(new_result("during_intro", intro=False))["na"], ["intro"])

    def test_everyone_else_is_scored_as_before(self):
        s = grade.score(t.result(office_job=True))
        self.assertEqual(s["counted"], [k for k, _, _ in grade.ITEMS])
        self.assertEqual(s["missed"], ["office_job"])
        self.assertEqual(s["script"], "")


class WhoTest(unittest.TestCase):
    def test_only_valentina(self):
        self.assertEqual(grade.script_for("Valentina"), grade.NEW)
        self.assertEqual(grade.script_for("Valentina Rusconi"), grade.NEW)
        self.assertEqual(grade.script_for("Victoria Green"), "")
        self.assertEqual(grade.script_for(""), "")

    def test_the_name_she_gives(self):
        self.assertEqual(grade.named_in("[00:00:04] ARS ZOOM 12: Hi everyone! My name is "
                                        "Valentina. I'm one of the hiring managers"), "Valentina")
        self.assertEqual(grade.named_in("[00:00:04] ZOOM 4: my name's rafaela"), "Rafaela")
        self.assertEqual(grade.named_in("[00:00:04] ZOOM 4: hi everyone"), "")


class GradeCheckedTest(unittest.TestCase):
    """Picked before grading by the name in her intro, checked after it."""

    def _run(self, transcript, who, known=""):
        calls = []

        def fake(text, **kw):
            calls.append(kw["script"])
            return {"is_interview": True, "script": kw["script"]}
        with mock.patch.object(grade, "grade", side_effect=fake):
            grade.grade_checked(transcript, interviewer_speaker="ARS ZOOM 12", known=known,
                                who=lambda r: who)
        return calls

    def test_she_says_her_name_one_grade_on_the_new_script(self):
        self.assertEqual(self._run("My name is Valentina, I'm one of the hiring managers",
                                   "Valentina"), [grade.NEW])

    def test_someone_else_one_grade_on_their_script(self):
        self.assertEqual(self._run("My name is Rafaela", "Rafaela"), [""])

    def test_name_misheard_then_found_graded_again_on_hers(self):
        self.assertEqual(self._run("My name is Valentine", "Valentina"), ["", grade.NEW])

    def test_not_her_after_all_graded_again_on_theirs(self):
        self.assertEqual(self._run("My name is Valentina", "Victoria Green"), [grade.NEW, ""])

    def test_a_one_person_zoom_is_known_before_grading(self):
        self.assertEqual(self._run("hello", "Valentina", known="Valentina"), [grade.NEW])

    def test_not_an_interview_isnt_graded_twice(self):
        calls = []
        with mock.patch.object(grade, "grade", side_effect=lambda text, **kw: (
                calls.append(kw["script"]) or {"is_interview": False})):
            grade.grade_checked("My name is Valentine", interviewer_speaker="x",
                                who=lambda r: "Valentina")
        self.assertEqual(calls, [""])


class RunTest(unittest.TestCase):
    def test_grade_one_goes_through_the_check(self):
        m = {**t.MEETING, "transcript": [{}] * 30, "owner": "Rafael Hidalgo"}
        with mock.patch.object(grade, "grade_checked", return_value=new_result()) as gc, \
                mock.patch.object(run.fathom, "transcript_text", return_value="My name is Valentina"):
            name, (_, res, why) = run._grade_one(m, True)
        self.assertEqual((name, why), ("Valentina", ""))
        self.assertTrue(grade.is_new(res))
        self.assertEqual(gc.call_args.kwargs["owner"], "Rafael Hidalgo")
        self.assertEqual(gc.call_args.kwargs["who"]({"interviewer_name": "Valentina"}), "Valentina")

    def test_text_card_lists_her_misses(self):
        text = run.reply_text(meeting(1, "2026-12-11T15:00:00Z"),
                              new_result(strengths=False, start_date=False))
        self.assertIn("❌ Missed: strengths and leadership questions · asking everyone's start date",
                      text)
        self.assertIn("Red flags: 0 of 8", text)


class DocAndBoardTest(unittest.TestCase):
    def test_audit_doc_names_the_script_and_lists_her_items(self):
        page = doc.build_html(meeting(1, "2026-12-11T15:00:00Z"), "Valentina",
                              new_result(chit_chat=False))
        self.assertIn("New 1st round script (Valentina&#x27;s test)", page)
        self.assertIn("Did she do the chit-chat", page)
        self.assertNotIn("Did she cover the schedule (full time, in person, day shifts", page)

    def test_board_reads_her_questions_back(self):
        text = ("Scorecard: 89 / 100\n"
                "9. Did she do the chit-chat (where they're joining from, the weekend, best job, "
                "our website)? — NO\n"
                "2. Did she call it an office job? — YES\n")
        got = board.parse_doc(text)
        self.assertEqual(got["missed"], ["the chit-chat"])
        self.assertEqual(got["flags"], ["called it an office job"])


class DayPdfTest(unittest.TestCase):
    ROWS = [(meeting(1, "2026-12-11T15:00:00Z"), new_result(chit_chat=False, start_date=False), ""),
            (meeting(2, "2026-12-11T15:40:00Z"), new_result(chit_chat=False), "")]

    def test_chart_follows_the_new_script(self):
        per = [grade.score(r) for _, r, _ in self.ROWS]
        got = day_pdf._section_scores(per)
        self.assertEqual([n for n, _, _ in got],
                         ["Intro", "Chit-chat", "Company and growth", "What we look for", "Pay",
                          "Schedule", "Wrap up"])
        self.assertEqual(dict((n, (r, o)) for n, r, o in got)["Chit-chat"], (0, 2))
        self.assertEqual(dict((n, (r, o)) for n, r, o in got)["Wrap up"], (1, 2))

    def test_everyone_elses_chart_is_unchanged(self):
        got = day_pdf._section_scores([grade.score(t.result())])
        self.assertEqual([n for n, _, _ in got], ["Intro", "Q&A", "Company background",
                                                  "Pay structure", "Schedule", "Wrap up"])

    def test_every_new_part_has_a_focus_line_and_a_why(self):
        for k, _, _ in grade.NEW_ITEMS:
            self.assertIn(k, day_pdf.NEW_FOCUS)
        for k in ("intro", "chit_chat", "strengths", "looking_for", "start_date"):
            self.assertIn(k, day_pdf.WHY)

    def test_the_pdf_page(self):
        page = day_pdf.build_html("Valentina", dt.date(2026, 12, 11), self.ROWS)
        self.assertIn("Take 5-7 minutes to get to know them", page)        # her top focus point
        self.assertIn("New 1st Round Script", page)                         # the script page
        self.assertIn('id="script-new-chit_chat"', page)                    # the button lands there
        self.assertIn('href="#script-new-chit_chat"', page)
        self.assertNotIn("Q&amp;A", page)

    def test_her_script_page_in_order(self):
        heads = [segs[0][0] for kind, segs in script_doc.blocks(grade.NEW) if kind == "h"]
        self.assertEqual(heads, ["Intro", "Chit-Chat (5 to 7 Minutes)", "Company and Growth",
                                 "What We're Looking For", "Pay", "Schedule", "Wrap Up"])
        spots = {k for _, segs in script_doc.blocks(grade.NEW) for _, k in segs if k}
        self.assertEqual(spots, set(day_pdf.NEW_ORDER))

    def test_short_call_flag_skips_a_late_recording(self):
        m = {"recording_start_time": "2026-12-11T15:00:00Z",
             "recording_end_time": "2026-12-11T15:15:00Z"}
        self.assertTrue(day_pdf._short(m, new_result()))
        self.assertFalse(day_pdf._short(m, new_result("during_intro")))


if __name__ == "__main__":
    unittest.main()
