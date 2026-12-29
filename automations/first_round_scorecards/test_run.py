"""python -m unittest automations.first_round_scorecards.test_run"""
import datetime as dt
import unittest

from automations.first_round_scorecards import appstream, day_pdf, doc, grade, run, zooms

# Camila's ZOOMS INFO tab, trimmed: tests never read the real Sheet
ZOOMS_TAB = [
    ["33", "ZOOM 1", "ZOOM 3", "ZOOM 8", "CARLOS' ZOOM"],
    ["", "504 877 4019", "711 240 6133", "660 341 8230", ""],
    ["MORNINGS", "Jamis Garay", "Joe Logan", "Jennifer Figueroa", "Carlos Hidalgo"],
    ["", "", "", "", ""],
    ["AFTERNOONS", "", "", "", ""],
    ["", "", "Cyrus Wade", "Mercy Ohiokhai", ""],
    ["", "ZOOM 1", "ZOOM 3 ", "ZOOM 8", "Carlos' Zoom"],
    ["", "arszooma@gmail.com", "arszoomc@gmail.com", "arszoomh@gmail.com", ""],
    ["", "pw", "pw", "pw", ""],
    ["", "KEY1", "KEY3", "whsec_abc", "CARLOSKEY0123456789"],
]
zooms._accounts = zooms.parse(ZOOMS_TAB)

MEETING = {"recording_id": 1, "recording_start_time": "2026-09-29T15:47:15Z",
           "recording_end_time": "2026-09-29T16:02:55Z",
           "share_url": "https://fathom.video/share/x",
           "recorded_by": {"name": "ARS ZOOM 12", "email": "arszoomp@gmail.com"}}


def result(said=None, verbiage=(), **happened):
    items = {k: {"happened": kind == "must", "note": ""} for k, _, kind in grade.ITEMS}
    for k, v in happened.items():
        items[k]["happened"] = v
    # the model names portions in any order; the post shows them in script order
    gaps = [{"portion": k, "kind": "skipped", "note": "Never came up. @3:37"}
            for k, v in reversed(list((said or {}).items())) if not v]
    gaps += [{"portion": k, "kind": "incorrect_verbiage", "note": '"six months" @09:08'}
             for k in verbiage]
    return {"is_interview": True, "skipped_portions": gaps, "not_interview_reason": "", "applicants": ["Nakechia"],
            "items": items, "coaching": ["Do the schedule section.", "Keep the pay on script."],
            "applicant_questions": [{"topic": "Door to door", "question": "Is this in the field? @4:10",
                                     "answer": "Yes, face to face with clients. @4:15"}]}


class ScoreTest(unittest.TestCase):
    def test_perfect_is_100(self):
        self.assertEqual(grade.score(result())["score"], 100)

    def test_red_flag_yes_loses_points(self):
        s = grade.score(result(retail=True))
        self.assertEqual((s["score"], s["red_hit"], s["missed"]), (93, 1, ["retail"]))

    def test_must_do_no_loses_points(self):
        # the pilot's usual shape: schedule, wrap-up, check-ins and commute missed = 71
        s = grade.score(result(schedule=False, wrap_up=False, check_ins=False, commute=False))
        self.assertEqual((s["score"], s["musts_done"]), (71, 2))


class OfficeJobTest(unittest.TestCase):
    """Megan 2026-12-09: calling it an office job is a red flag."""
    def test_office_job_is_a_red_flag(self):
        s = grade.score(result(office_job=True))
        self.assertEqual((s["score"], s["red_hit"], s["missed"]), (93, 1, ["office_job"]))
        self.assertIn("called it an office job", run.reply_text(MEETING, result(office_job=True)))

    def test_graded_before_it_existed_keeps_its_old_score(self):
        r = result(retail=True)
        del r["items"]["office_job"], r["items"]["cancel_ok"], r["items"]["pushed_to_2nd"]
        self.assertEqual(grade.score(r)["score"], 91)          # 10 of 11, as posted
        page = doc.build_html(MEETING, "Valentina", r)
        self.assertNotIn("office job", page)
        self.assertNotIn("fine to cancel", page)

    def test_rule_keeps_the_office_as_a_place(self):
        rules = grade.build()["rules"]
        self.assertIn("office_job: YES if she described the JOB itself as office work", rules)
        self.assertIn("the 2nd interview, training or morning meeting being at the office", rules)

    def test_coming_to_the_office_every_day_is_not_the_flag(self):
        # Camila 12/29: "it's not remote, you have to come to the office every
        # day" is the right answer, not calling it an office job -- both scripts
        for built in (grade.build(), grade.build_new("")):
            self.assertIn(grade._OFFICE_JOB, built["rules"])
        self.assertIn("NO if she only said they come to the office every day", grade._OFFICE_JOB)
        self.assertIn("is it remote, hybrid, retail or a call center?", grade._OFFICE_JOB)
        self.assertIn("If it could be read either way = NO", grade._OFFICE_JOB)


class CancelOkTest(unittest.TestCase):
    """Megan 2026-12-09: "it's fine to cancel or reschedule" is a red flag."""
    def test_fine_to_cancel_is_a_red_flag(self):
        s = grade.score(result(cancel_ok=True))
        self.assertEqual((s["score"], s["red_hit"], s["missed"]), (93, 1, ["cancel_ok"]))
        self.assertIn("said it's fine to cancel or reschedule",
                      run.reply_text(MEETING, result(cancel_ok=True)))

    def test_offering_another_time_on_request_is_not(self):
        rules = grade.build("Jairo Ruiz")["rules"]
        self.assertIn("cancel_ok: YES if she told applicants it's fine", rules)
        self.assertIn("only offered another day or time to an applicant who said", rules)


class NewWrapUpTest(unittest.TestCase):
    """Megan 2026-12-09: the ending books tomorrow and says what happens there."""
    def test_standard_offices_get_the_new_ending(self):
        for office in ("", "Rafael Hidalgo", "Joe Logan", "Drew Tepper", "Eveliz Wright"):
            b = grade.build(office)
            wrap = dict(b["portions"])["wrap_up"]
            self.assertIn("we'll aim for tomorrow. Is morning or afternoon better?", wrap, office)
            self.assertIn("meet the manager", wrap, office)
            self.assertIn("notebook and pen", wrap, office)
            self.assertIn("different direction", wrap, office)
            self.assertIn("The old ending", b["rules"], office)
        self.assertIn(grade.WRAP_UP, grade.SYSTEM)

    def test_offices_with_their_own_ending_keep_it(self):
        for office in ("Jairo Ruiz", "Tre Mitchell", "Carlos Hidalgo", "Roshan Ahmad"):
            self.assertNotIn("aim for tomorrow", dict(grade.build(office)["portions"])["wrap_up"],
                             office)


class PushedTo2ndTest(unittest.TestCase):
    """Megan, 2026-12-09: nothing gets pushed to the 2nd interview."""
    def test_pushing_is_a_red_flag(self):
        s = grade.score(result(pushed_to_2nd=True))
        self.assertEqual((s["red_hit"], s["missed"]), (1, ["pushed_to_2nd"]))
        self.assertIn("pushed something to the 2nd interview",
                      run.reply_text(MEETING, result(pushed_to_2nd=True)))

    def test_what_the_script_saves_for_later_is_not(self):
        std = grade.build("")["rules"]
        self.assertIn("pushed_to_2nd: YES if she put something off to the 2nd interview", std)
        self.assertNotIn("leaves these for the 2nd round", std)
        later = grade.build("Roshan Ahmad")["rules"]
        self.assertIn("leaves these for the 2nd round: everyday commute, schedule section, "
                      "explaining the pay", later)

    def test_old_grades_keep_their_score(self):
        r = result(retail=True)
        del r["items"]["pushed_to_2nd"]
        self.assertEqual(grade.score(r)["score"], 92)


class CheckInsLooseTest(unittest.TestCase):
    """Megan, 2026-12-09: any check-in wording counts; no pay check-in without pay."""
    def test_any_wording_counts_everywhere(self):
        for office in ("", "Colten Wright", "Roshan Ahmad", "Carlos Hidalgo", "Jairo Ruiz"):
            system = grade.build(office)["system"]
            line = next(x for x in system.split("\n") if x.startswith("- check_ins: "))
            self.assertIn("Any wording counts", line, office)
            self.assertNotIn("Missing any", line, office)

    def test_no_coaching_on_check_in_wording(self):
        self.assertIn("Never coach on the wording of a check-in question", grade.build("")["system"])

    def test_pay_check_in_only_after_the_pay(self):
        std = grade.build("")["system"]
        self.assertIn("If she never explained the pay, do NOT count the missing pay check-in", std)
        # an office whose 1st round has no pay never asks for a pay check-in
        self.assertNotIn("comfortable compensation rate", grade._check_ins_rule(False))
        self.assertIn("NO only if she never checked in at all.", grade._check_ins_rule(False))


class ReplyTest(unittest.TestCase):
    def test_reply_has_time_score_misses_and_link(self):
        text = run.reply_text(MEETING, result(schedule=False, off_script_pay=True))
        self.assertIn("10:47 AM CT", text)
        self.assertIn("16 min", text)
        self.assertIn("Nakechia", text)
        self.assertIn("Score: 86/100", text)
        self.assertIn("🚩 pay different from the script", text)
        self.assertIn("❌ Missed: schedule section", text)
        self.assertIn("<https://fathom.video/share/x|Watch the recording>", text)

    def test_skipped_recording_says_why(self):
        text = run.reply_text(MEETING, None, skipped="the recording has almost no transcript")
        self.assertIn("Not scored — the recording has almost no transcript", text)

    def test_interviewer_from_account(self):
        self.assertEqual(run.interviewer(MEETING), "Valentina")
        other = dict(MEETING, recorded_by={"name": "ARS ZOOM 7", "email": "x@y.com"})
        self.assertEqual(run.interviewer(other), "ARS ZOOM 7")

    def test_shared_account_splits_by_the_name_she_said(self):
        shared = dict(MEETING, recorded_by={"name": "Camila hk",
                                            "email": "camilahk@arsinterviewsservice.com"})
        self.assertEqual(run.interviewer(shared, {"interviewer_name": "perla."}), "Perla")
        # not in the trimmed tab here: its Zoom name
        self.assertEqual(run.interviewer(shared, {"interviewer_name": ""}), "Camila hk")
        # ZOOM 12 isn't only Valentina's anymore (10/1): the intro wins there too
        self.assertEqual(run.interviewer(MEETING, {"interviewer_name": "Nakechia"}), "Nakechia")
        self.assertEqual(run.interviewer(MEETING), "Valentina")

    def test_sheet_zoom_splits_by_name_falls_back_to_the_zoom(self):
        z3 = dict(MEETING, recorded_by={"name": "ARS ZOOM 3", "email": "arszoomc@gmail.com"})
        self.assertEqual(run.interviewer(z3, {"interviewer_name": "Camila"}), "Camila")
        self.assertEqual(run.interviewer(z3), "ZOOM 3")

    def test_room_camila_gave_a_person(self):
        # Camila 12/17: ZOOM 19 -> Victoria Green etc. (the trimmed tab has ZOOM 3)
        from unittest import mock
        z3 = dict(MEETING, recorded_by={"name": "ARS ZOOM 3", "email": "arszoomc@gmail.com"})
        with mock.patch.dict(run.ROOM_INTERVIEWER, {"ZOOM 3": "Victoria Green"}):
            self.assertEqual(run.interviewer(z3), "Victoria Green")              # no intro heard
            self.assertEqual(run.interviewer(z3, {"interviewer_name": ""}), "Victoria Green")
            self.assertEqual(run.interviewer(z3, {"interviewer_name": "Victoria"}), "Victoria Green")
            self.assertEqual(run.interviewer(z3, {"interviewer_name": "Vitoria"}), "Victoria Green")
            self.assertEqual(run.interviewer(z3, {"interviewer_name": "Vic"}), "Victoria Green")
            # someone else on the room still gets their own thread
            self.assertEqual(run.interviewer(z3, {"interviewer_name": "Lucia"}), "Lucia")
        with mock.patch.dict(run.ROOM_INTERVIEWER, {"ZOOM 3": "Evangelina"}):
            self.assertEqual(run.interviewer(z3, {"interviewer_name": "Eva"}), "Evangelina")
            self.assertEqual(run.interviewer(z3, {"interviewer_name": "Ev"}), "Ev")
        self.assertEqual(set(run.ROOM_INTERVIEWER),
                         {"ZOOM 15", "ZOOM 19", "ZOOM 4", "ZOOM 6"})

    def test_zoom_with_no_login_matched_by_its_key(self):
        # Carlos' Zoom (10/2): key in the tab, login cell empty
        m = dict(MEETING, recorded_by={"name": "Carlos", "email": "someone@carlos.com"},
                 fathom_key_tail="CARLOSKEY0123456789"[-12:])
        self.assertEqual(zooms.owner(m, dt.datetime(2026, 10, 2, 9, 0)), "Carlos Hidalgo")
        self.assertEqual(run.interviewer(m), "Carlos' Zoom")
        self.assertIn("CARLOSKEY0123456789", [z["key"] for z in zooms.accounts().values()])

    def test_thread_title(self):
        self.assertEqual(run.thread_title("Valentina"), "Valentina's 1st Round Scorecards")


# Nakechia's 9/29 interview as Rafael counted it by hand: 5 skipped portions
NAKECHIA = {"face_to_face": False, "schedule": False, "commute": False,
            "check_ins": False, "wrap_up": False}


class SkippedTest(unittest.TestCase):
    def test_reply_counts_skipped_portions_and_quotes_the_script(self):
        text = run.reply_text(MEETING, result(said=NAKECHIA))
        self.assertIn("⏭️ *Skipped portions: 5*", text)
        self.assertIn('• _"All interactions with them are face to face', text)
        self.assertIn("we went a different direction.\"_", text)
        # script order, not the order the model happened to answer in
        order = [text.index(line[:25]) for k, line in grade.PORTIONS if k in NAKECHIA]
        self.assertEqual(order, sorted(order))

    def test_nothing_skipped_no_line(self):
        self.assertNotIn("Skipped portions", run.reply_text(MEETING, result()))

    def test_old_result_without_portions_still_posts(self):
        r = result()
        del r["skipped_portions"]
        self.assertNotIn("Skipped portions", run.reply_text(MEETING, r))
        self.assertNotIn("Skipped portions", doc.build_html(MEETING, "Valentina", r))

    def test_doc_lists_each_with_the_note(self):
        page = doc.build_html(MEETING, "Valentina", result(said=NAKECHIA))
        self.assertIn("Skipped portions: 5", page)
        self.assertIn('?timestamp=217">@3:37</a>', page)


class KeyPiecesTest(unittest.TestCase):
    def test_every_portion_has_its_key_pieces_in_the_prompt(self):
        for k, _ in grade.PORTIONS:
            self.assertIn(f"- {k}: {grade.KEY_PIECES[k]}", grade.SYSTEM)


class OfficeScriptTest(unittest.TestCase):
    """Each office's own pay + schedule (Camila's scripts, 2026-10-06)."""

    def test_owner_as_zooms_info_writes_it(self):
        self.assertEqual(grade.office_for("Raf Hidalgo\n2nd funnel"), "Rafael Hidalgo")
        self.assertEqual(grade.office_for("Nii Tagoe"), "Nii Teiko")
        self.assertEqual(grade.office_for(" jacob  dover "), "Jacob Dover")
        self.assertEqual(grade.office_for("Salik Mallick"), "")  # no script of their own
        self.assertEqual(grade.office_for("Geoge Delgado"), "George Delgado")
        self.assertEqual(grade.office_for(""), "")

    def test_no_script_is_rafaels(self):
        self.assertEqual(grade.build("")["system"], grade.build("Salik Mallick")["system"])
        self.assertIn("$1000 - $1500", grade.SYSTEM)

    def test_office_numbers_and_schedule_in_its_prompt(self):
        system = grade.build("Jacob Dover")["system"]
        self.assertIn("Jacob Dover's office", system)
        self.assertIn("entry $900-1,200 average weekly paycheck, Assistant Manager $65-75k",
                      system)
        self.assertIn("Monday through Friday, from 9:00AM to 8:00PM", system)
        self.assertNotIn("$1000 - $1500", system)

    def test_monday_friday_not_a_flag_when_the_script_says_it(self):
        self.assertIn("mon_fri: NO", grade.build("Nii Teiko")["rules"])
        self.assertIn("mon_fri: YES", grade.build("Jacob Dover")["rules"])

    def test_skipped_line_quotes_the_offices_script(self):
        r = result(said={"pay_entry": False})
        r["script_office"] = "Rashad Reed"
        text = run.reply_text(MEETING, r)
        self.assertIn("$900 - $1200", text)
        self.assertNotIn("$1000 - $1500", text)
        self.assertIn("Script:</b> Rashad Reed's office", doc.build_html(MEETING, "V", r))


class ScriptFormatTest(unittest.TestCase):
    """Scripts not shaped like Rafael's (Camila's PDFs, 2026-10-07): the items
    they leave for the 2nd round aren't counted."""

    def r(self, office, **kw):
        r = result(**kw)
        r["script_office"] = office
        return r

    def test_profits_management_doesnt_count_the_pay(self):
        # Jairo's script has no pay in the 1st round: not explaining it is fine
        s = grade.score(self.r("Jairo Ruiz", pay=False))
        self.assertEqual((s["score"], s["n_must"], s["na"]), (100, 5, ["pay"]))
        self.assertEqual(grade.score(self.r("Jairo Ruiz", commute=False))["score"], 92)
        b = grade.build("Jairo Ruiz")
        self.assertNotIn("pay_entry", dict(b["portions"]))
        self.assertIn("send the address via zoom chat", b["system"])
        self.assertIn("quoted any pay number at all", b["rules"])

    def test_eveliz_wrap_up_no_longer_books_the_2nd_round(self):
        b = grade.build("Eveliz Wright")
        wrap = dict(b["portions"])["wrap_up"]
        self.assertIn("call before 5pm to book your final interview", wrap)
        self.assertNotIn("Which time works best", b["system"])
        self.assertIn("business professional attire", wrap)
        self.assertNotIn("booked a day and time", b["rules"])
        # the rest of her script is still Profits': no pay, 6 months, zoom address
        self.assertEqual(grade.score(self.r("Eveliz Wright", pay=False))["na"], ["pay"])
        self.assertIn("within 6 months", dict(b["portions"])["management"])
        self.assertIn("quoted any pay number at all", b["rules"])
        # the other Profits offices keep booking on the call
        self.assertIn("booked a day and time", grade.build("Jairo Ruiz")["rules"])

    def test_highline_leaves_pay_schedule_commute(self):
        s = grade.score(self.r("Ryan McSpadden", pay=False, schedule=False, commute=False))
        self.assertEqual((s["score"], s["n_red"] + s["n_must"]), (100, 11))
        self.assertEqual(grade.office_for("Roshan Ahmad"), "Roshan Ahmad")

    def test_carlos_own_pay_no_schedule(self):
        b = grade.build("Carlos Hidalgo")
        self.assertIn("$1200 to $2000 a week", b["system"])
        self.assertIn("Grand Prairie", b["system"])
        self.assertNotIn("schedule", dict(b["portions"]))
        self.assertEqual(grade.score(self.r("Carlos Hidalgo", schedule=False))["score"], 100)

    def test_na_item_in_the_doc_and_reply(self):
        r = self.r("Jairo Ruiz", pay=False)
        page = doc.build_html(MEETING, "Gonzalo", r)
        self.assertIn("Did you explain the pay? — N/A", page)
        self.assertIn("Must-dos: <b>5 of 5</b>", page)
        text = run.reply_text(MEETING, r)
        self.assertIn("Must-dos: 5 of 5", text)
        self.assertNotIn("explaining the pay", text)

    def test_tre_new_script_no_pay(self):
        # 2026-10-09: Tre's script leaves pay for the 2nd round, North Houston
        s = grade.score(self.r("Tre Mitchell", pay=False))
        self.assertEqual((s["score"], s["na"]), (100, ["pay"]))
        b = grade.build("Tre Mitchell")
        self.assertNotIn("pay_entry", dict(b["portions"]))
        self.assertIn("North Houston", b["system"])
        self.assertNotIn("notebook", dict(b["portions"])["wrap_up"])
        self.assertEqual(grade.office_for("Lamar Mitchell"), "Tre Mitchell")

    def test_standard_offices_unchanged(self):
        self.assertEqual(grade.build("Rashad Reed")["na"], set())
        self.assertIn("$900 - $1200", grade.build("Joe Logan")["system"])


class VerbiageTest(unittest.TestCase):
    def test_nakechia_as_rafael_counted_it(self):
        # 5 skipped + 2 in the wrong words: the 2 are NOT skips, and they cost
        # half an item each -> 9 of 13 items passed, minus 1 = 62
        r = result(said=NAKECHIA, verbiage=["management", "pay_executive"],
                   schedule=False, wrap_up=False, check_ins=False, commute=False)
        del r["items"]["pushed_to_2nd"]          # graded before that flag existed
        self.assertEqual(len(grade.skipped(r)), 5)
        self.assertEqual(grade.score(r)["score"], 62)
        text = run.reply_text(MEETING, r)
        self.assertIn("⏭️ *Skipped portions: 5*", text)
        self.assertIn("✏️ *Incorrect verbiage: 2* (-0.5 item each)", text)
        self.assertIn('• You said: "six months" @09:08', text)
        self.assertIn("Score: 62/100", text)
        page = doc.build_html(MEETING, "Valentina", r)
        self.assertIn("Incorrect verbiage: 2", page)
        self.assertIn('?timestamp=548">@09:08</a>', page)

    def test_no_verbiage_same_score_as_before(self):
        self.assertEqual(grade.score(result(schedule=False))["score"], 93)

    def test_old_skip_without_kind_is_a_skip(self):
        r = result()
        r["skipped_portions"] = [{"portion": "commute", "note": ""}]
        self.assertEqual(len(grade.skipped(r)), 1)
        self.assertEqual(grade.verbiage(r), [])

    def test_never_below_zero(self):
        everything = [k for k, _ in grade.PORTIONS]
        r = result(verbiage=everything, **{k: kind == "red" for k, _, kind in grade.ITEMS})
        self.assertEqual(grade.score(r)["score"], 0)


class ScheduledTest(unittest.TestCase):
    BOOKED = [{"office": "11280", "time": "10:45 AM", "name": "Nakechia Miller"},
              {"office": "11280", "time": "10:45 AM", "name": "Kevin Brown"},
              {"office": "11280", "time": "12:15 PM", "name": "Ana Julia Avina"}]
    STARTED = dt.datetime(2026, 9, 29, 10, 47, 15, tzinfo=run.fathom.CT)

    def test_matches_a_misheard_name(self):
        slot = appstream.scheduled_for(["Nakeshia Miller"], self.BOOKED, self.STARTED)
        self.assertEqual(slot.strftime("%H:%M"), "10:45")

    def test_other_person_same_first_name_no_match(self):
        self.assertIsNone(appstream.scheduled_for(["Nakechia Johnson"], self.BOOKED,
                                                  self.STARTED))

    def test_first_name_alone_only_counts_on_own_calendar(self):
        booked = [{"office": "111", "time": "03:15 PM", "name": "Destiny Other"},
                  {"office": "24279", "time": "02:15 PM", "name": "Destiny Caufield"}]
        started = dt.datetime(2026, 11, 3, 14, 9, tzinfo=run.fathom.CT)
        self.assertIsNone(appstream.scheduled_for(["Destiny"], booked[:1], started,
                                                  own={"24279"}))
        slot = appstream.scheduled_for(["Destiny"], booked, started, own={"24279"})
        self.assertEqual(slot.strftime("%H:%M"), "14:15")
        slot = appstream.scheduled_for(["Destiny Other"], booked[:1], started, own=set())
        self.assertEqual(slot.strftime("%H:%M"), "15:15")   # full name: any calendar

    def test_double_surname_still_matches(self):
        self.assertTrue(appstream._same_person("Francisco Vargas-reyes", "Francisco Vargas"))
        self.assertTrue(appstream._same_person("Luis Vazquez", "Luis Vazquez Garcia"))
        self.assertFalse(appstream._same_person("Luis Vargas", "Luis Vazquez Garcia"))

    def test_hasan_calendar_is_read(self):
        """His own AppStream since 11/29 (Megan 12/01), was Raf's funnel 24279."""
        self.assertIn("24337", appstream.other_offices())
        self.assertEqual(appstream.own_offices("Hasan Salame"), {"24337"})

    def test_one_interviewer_office_ignores_misheard_name(self):
        m = dict(MEETING, owner="Hasan Salame")
        self.assertEqual(run.interviewer(m, {"interviewer_name": "Gonzela"}), "Candela")

    def test_fix_day_reply_time_and_warning(self):
        from automations.first_round_scorecards import fix_day
        old = ("*Hasan Salame's office* · *Started 2:09 PM CT* · scheduled 3:15 PM · 10 min · D\n"
               ":warning: Started 65 min before the scheduled time\n*Score: 82/100*")
        new = fix_day.fixed_reply(old, {"2:09 PM": {"slot": "2:15 PM", "early": 6}})
        self.assertIn("scheduled 2:15 PM · 10 min", new)
        self.assertIn(":warning: Started 6 min", new)
        self.assertNotIn("65 min", new)
        self.assertIn("*Score: 82/100*", new)
        new = fix_day.fixed_reply(old, {"2:09 PM": {"slot": "2:15 PM", "early": 0}})
        self.assertNotIn(":warning:", new)
        self.assertIsNone(fix_day.fixed_reply(old, {"9:00 AM": {"slot": "x", "early": 0}}))

    def test_reply_shows_scheduled_and_started(self):
        m = dict(MEETING, scheduled_ct=self.STARTED.replace(minute=45, second=0))
        text = run.reply_text(m, result())
        self.assertIn("*Started 10:47 AM CT* · scheduled 10:45 AM · 16 min", text)
        self.assertNotIn("before the scheduled time", text)      # 2 min late is fine

    def test_started_early_is_flagged(self):
        m = dict(MEETING, scheduled_ct=self.STARTED.replace(hour=11, minute=0, second=0))
        text = run.reply_text(m, result())
        self.assertIn("⚠️ Started 12 min before the scheduled time", text)
        self.assertIn("Started 12 min before", doc.build_html(m, "Valentina", result()))

    def test_not_on_appstream_vs_not_read(self):
        self.assertIn("scheduled not on AppStream",
                      run.reply_text(dict(MEETING, scheduled_ct=""), result()))
        self.assertNotIn("scheduled", run.reply_text(MEETING, result()))


    def test_other_offices_only_for_the_unplaced(self):
        """Carlos' office books in 11580, not Raf's three funnels (Eve 10/7)."""
        from unittest import mock
        carlos = dict(MEETING, recording_id=1, recording_start_time="2026-09-29T15:47:15Z")
        raf = dict(MEETING, recording_id=2, recording_start_time="2026-09-29T15:47:15Z")
        graded = {"Isabella": [(carlos, dict(result(), applicants=["Keila Ruiz"]), "")],
                  "Valentina": [(raf, dict(result(), applicants=["Nakechia Miller"]), "")]}
        calls = []

        def booked(day, offices=appstream.OFFICES):
            calls.append(list(offices))
            if offices == appstream.OFFICES:
                return self.BOOKED
            return [{"office": "11580", "time": "10:45 AM", "name": "Keila Ruiz"}]
        with mock.patch.object(appstream, "booked", side_effect=booked),                 mock.patch.object(appstream, "other_offices", return_value=["11580"]):
            run._add_scheduled(dt.date(2026, 9, 29), graded)
        self.assertEqual(calls, [appstream.OFFICES, ["11580"]])
        self.assertEqual(carlos["scheduled_ct"].strftime("%H:%M"), "10:45")
        self.assertEqual(raf["scheduled_ct"].strftime("%H:%M"), "10:45")

    def test_all_placed_reads_no_other_office(self):
        from unittest import mock
        raf = dict(MEETING, recording_id=2, recording_start_time="2026-09-29T15:47:15Z")
        graded = {"Valentina": [(raf, dict(result(), applicants=["Nakechia Miller"]), "")]}
        with mock.patch.object(appstream, "booked", return_value=self.BOOKED) as b:
            run._add_scheduled(dt.date(2026, 9, 29), graded)
        self.assertEqual(b.call_count, 1)

    def test_other_offices_skip_the_funnels(self):
        others = appstream.other_offices()
        self.assertIn("11580", others)                        # Carlos Hidalgo
        self.assertFalse(set(others) & set(appstream.OFFICES))
        self.assertEqual(len(others), len(set(others)))

def setUpModule():
    # no Chromium in unit tests: the day PDF "can't be made" unless a test says so
    global _real_make
    _real_make, run.day_pdf.make = run.day_pdf.make, lambda *a, **k: None


def tearDownModule():
    run.day_pdf.make = _real_make


class _FakeSlack:
    """Swaps in a fake slack_metrics_post whose client records every call."""
    n = 0

    def __init__(self, calls):
        import types

        class Client:
            def chat_postMessage(self, **kw):
                calls.append(("post", kw))
                return {"ok": True, "ts": f"9.{len(calls)}"}

            def chat_update(self, **kw):
                calls.append(("update", kw))
                return {"ok": True}

            def files_upload_v2(self, **kw):
                calls.append(("pdf", kw))
                _FakeSlack.n += 1                  # a new id every upload, like Slack
                return {"ok": True, "files": [{"id": f"F{_FakeSlack.n}"}]}

            def files_delete(self, **kw):
                calls.append(("delete", kw))
                return {"ok": True}

            def conversations_open(self, **kw):
                return {"channel": {"id": "D1"}}

        self.fake = types.SimpleNamespace(
            _client=Client, _ordinal=str, _uploaded_file_id=lambda r: r["files"][0]["id"],
            ensure_named_thread=lambda *a, **k: {"thread_ts": "100.1"})

    def __enter__(self):
        import sys
        import automations.shared as shared_pkg
        self._mod = sys.modules.get("automations.shared.slack_metrics_post")
        self._attr = getattr(shared_pkg, "slack_metrics_post", None)
        sys.modules["automations.shared.slack_metrics_post"] = self.fake
        shared_pkg.slack_metrics_post = self.fake
        return self

    def __exit__(self, *exc):
        import sys
        import automations.shared as shared_pkg
        if self._mod is not None:
            sys.modules["automations.shared.slack_metrics_post"] = self._mod
        else:
            sys.modules.pop("automations.shared.slack_metrics_post", None)
        if self._attr is not None:
            shared_pkg.slack_metrics_post = self._attr
        else:
            delattr(shared_pkg, "slack_metrics_post")


class DayPdfPostTest(unittest.TestCase):
    """Megan, 2026-12-09: each interviewer's thread gets her day as one PDF."""
    DAY = dt.date(2026, 9, 29)

    def setUp(self):
        import tempfile
        from pathlib import Path
        self._saved = (run.LEDGER, run.OUT_DIR, run.doc.upload, run.day_pdf.make,
                       run.DAY_PDF_ONLY)
        run.OUT_DIR = Path(tempfile.mkdtemp())
        run.LEDGER = run.OUT_DIR / "posted.json"
        run.doc.upload = lambda *a, **k: "https://docs.google.com/d/1"
        self.made = []
        pdf = run.OUT_DIR / "x.pdf"
        pdf.write_bytes(b"%PDF")

        def make(name, day, rows, *a, **k):
            self.made.append(sorted(str(m["recording_id"]) for m, _, _ in rows))
            return pdf
        run.day_pdf.make = make

    def tearDown(self):
        (run.LEDGER, run.OUT_DIR, run.doc.upload, run.day_pdf.make,
         run.DAY_PDF_ONLY) = self._saved

    def _post(self, rows, **kw):
        calls = []
        with _FakeSlack(calls):
            rc = run.post(self.DAY, {"Valentina": rows}, preview=False,
                          **{"one_thread": False, **kw})       # the thread-per-person path
        return rc, calls

    def test_pdf_first_then_the_replies(self):
        run.DAY_PDF_ONLY = False
        rc, calls = self._post([(MEETING, result(), "")])
        self.assertEqual(rc, 0)
        self.assertEqual([c[0] for c in calls], ["pdf", "post"])
        self.assertEqual(calls[0][1]["thread_ts"], "100.1")
        self.assertEqual(calls[0][1]["initial_comment"],
                         "📄 *Review your top 3 focus points before tomorrow.*")
        self.assertIn("before Monday", run.pdf_comment(dt.date(2026, 10, 2)))   # a Friday

    def test_pdf_only_skips_the_replies_but_marks_them_posted(self):
        self.assertTrue(run.DAY_PDF_ONLY)                 # Megan, 12/9: "PDF only"
        docs = []
        run.doc.upload = lambda *a, **k: docs.append(a) or "https://docs.google.com/d/1"
        rc, calls = self._post([(MEETING, result(), "")])
        self.assertEqual([c[0] for c in calls], ["pdf"])
        self.assertIn(str(MEETING["recording_id"]), run._ledger())
        self.assertEqual(len(docs), 1)                    # the board reads the audit doc

    def test_no_pdf_means_the_replies_as_before(self):
        run.DAY_PDF_ONLY = True
        run.day_pdf.make = lambda *a, **k: None
        rc, calls = self._post([(MEETING, result(), "")])
        self.assertEqual([c[0] for c in calls], ["post"])

    def test_a_later_tick_swaps_in_the_whole_day(self):
        self._post([(MEETING, result(), "")])
        later = dict(MEETING, recording_id=2, recording_start_time="2026-09-29T17:47:00Z")
        rc, calls = self._post([(later, result(), "")])
        self.assertEqual(self.made[-1], ["1", "2"])             # the whole day, not just the new one
        self.assertEqual([c[0] for c in calls], ["pdf", "delete"])
        # nothing new: no second PDF
        rc, calls = self._post([])
        self.assertEqual([c[0] for c in calls], [])

    def test_nothing_graded_no_pdf(self):
        rc, calls = self._post([(MEETING, None, "the recording has almost no transcript")])
        self.assertEqual([c[0] for c in calls], ["post"])


class OneThreadTest(DayPdfPostTest):
    """Megan, 2026-12-11: the day as ONE thread, first reply = 'Tap your name'."""

    def _one(self, graded, **kw):
        calls = []
        with _FakeSlack(calls) as fs:
            Client = fs.fake._client

            class C(Client):
                def chat_getPermalink(self, channel, message_ts):
                    return {"permalink": f"https://slack/p{message_ts}"}

                def conversations_replies(self, **kw):
                    # the share message of the last upload (Slack makes it async)
                    return {"messages": [{"ts": f"7.{_FakeSlack.n}",
                                          "files": [{"id": f"F{_FakeSlack.n}"}]}]}
            fs.fake._client = C
            rc = run.post(self.DAY, graded, preview=False, one_thread=True, **kw)
        return rc, calls

    def test_on_since_megan_said_push_it(self):
        self.assertTrue(run.ONE_THREAD)                    # Megan 12/11: "no preview needed"

    def test_a_day_already_posted_per_person_stays_that_way(self):
        self.assertTrue(run._one_thread_day(self.DAY, False))          # a new day
        run._remember(1, self.DAY, "C0C42793AKS", "111.222")           # posted the old way
        self.assertFalse(run._one_thread_day(self.DAY, False))
        data = run._ledger()
        data["_day_thread"] = {self.DAY.isoformat(): {"ts": "9.1"}}
        run._save(data)
        self.assertTrue(run._one_thread_day(self.DAY, False))          # its own day thread

    def test_one_parent_then_the_list_then_a_pdf_each_a_to_z(self):
        zoom = dict(MEETING, recording_id=3)
        bea = dict(MEETING, recording_id=2)
        rc, calls = self._one({"ZOOM 6": [(zoom, result(), "")],
                               "Valentina": [(MEETING, result(), "")],
                               "Bea": [(bea, result(), "")]})
        self.assertEqual(rc, 0)
        kinds = [c[0] for c in calls]
        self.assertEqual(kinds, ["post", "post", "pdf", "pdf", "pdf", "update", "update"])
        parent, index = calls[0][1], calls[1][1]
        self.assertTrue(parent["text"].startswith("📋 *1st Round Scorecards — Tue 9/29*"))
        self.assertNotIn("thread_ts", parent)
        self.assertEqual(index["thread_ts"], "9.1")
        self.assertIn("Tap your name", index["text"])
        # every PDF in the same thread, A-Z, the unnamed Zoom last, name on top
        self.assertEqual({c[1]["thread_ts"] for c in calls if c[0] == "pdf"}, {"9.1"})
        self.assertEqual([c[1]["initial_comment"].split("\n")[0] for c in calls if c[0] == "pdf"],
                         ["*Bea*", "*Valentina*", "*ZOOM 6*"])
        filled = calls[5][1]
        self.assertEqual(filled["ts"], "9.2")
        lines = filled["text"].split("\n")[1:]
        self.assertEqual([ln.split("|")[1] for ln in lines], ["Bea>", "Valentina>", "ZOOM 6>"])
        self.assertTrue(all(ln.startswith("• <https://slack/p7.") for ln in lines))
        self.assertIn("Find your name here", calls[6][1]["text"])
        self.assertEqual(calls[6][1]["ts"], "9.1")

    def test_a_later_tick_reuses_the_day_thread(self):
        self._one({"Valentina": [(MEETING, result(), "")]})
        later = dict(MEETING, recording_id=2, recording_start_time="2026-09-29T17:47:00Z")
        rc, calls = self._one({"Bea": [(later, result(), "")]})
        kinds = [c[0] for c in calls]
        self.assertEqual(kinds, ["pdf", "update", "update"])       # no second parent
        names = [ln.split("|")[1] for ln in calls[1][1]["text"].split("\n")[1:]]
        self.assertEqual(names, ["Bea>", "Valentina>"])

    LONG = "https://ao-pbns.slack.com/archives/C0C42793AKS/p17970371{0:08d}?thread_ts=1797037107.190779&cid=C0C42793AKS"

    def _long_day(self, graded):
        """Real-length permalinks (Fri 12/11: 34 names = 4,208 characters)."""
        calls = []
        long = self.LONG
        with _FakeSlack(calls) as fs:
            Client = fs.fake._client

            class C(Client):
                def chat_getPermalink(self, channel, message_ts):
                    return {"permalink": long.format(int(message_ts.replace(".", "")))}

                def chat_delete(self, **kw):
                    calls.append(("del", kw))
                    return {"ok": True}

                def conversations_replies(self, **kw):
                    return {"messages": [{"ts": f"7.{_FakeSlack.n}",
                                          "files": [{"id": f"F{_FakeSlack.n}"}]}]}
            fs.fake._client = C
            rc = run.post(self.DAY, graded, preview=False, one_thread=True)
        return rc, calls

    def test_a_long_list_is_cut_under_slacks_cap(self):
        # Megan 12/14: Friday's list was over Slack's 4,000 characters and never filled
        names = {f"Interviewer {i:02d}": self.LONG.format(i) for i in range(34)}
        self.assertGreater(len("\n".join(f"• <{u}|{n}>" for n, u in names.items())), 4000)
        pieces = run.index_pieces(names)
        self.assertGreater(len(pieces), 1)
        self.assertTrue(all(len(p) <= run.INDEX_LIMIT for p in pieces))
        self.assertTrue(pieces[0].startswith("👉 *Tap your name:*"))
        listed = [ln.split("|")[1] for p in pieces for ln in p.split("\n") if ln.startswith("•")]
        self.assertEqual(listed, sorted(listed))
        self.assertEqual(len(listed), 34)
        self.assertNotIn("&cid=", "".join(pieces))

    def test_a_long_day_fills_both_held_replies(self):
        graded = {f"Interviewer {i:02d}": [(dict(MEETING, recording_id=100 + i), result(), "")]
                  for i in range(34)}
        rc, calls = self._long_day(graded)
        self.assertEqual(rc, 0)
        held = [c[1] for c in calls[:3] if c[0] == "post"]
        self.assertEqual(len(held), 3)                       # parent + 2 "loading" replies
        self.assertIn("more names loading", held[2]["text"])
        updates = [c[1] for c in calls if c[0] == "update"]
        self.assertEqual([u["ts"] for u in updates[:2]], ["9.2", "9.3"])
        self.assertTrue(all(len(u["text"]) <= 4000 for u in updates))
        self.assertIn("Find your name here", updates[-1]["text"])
        self.assertTrue(run._ledger()["_day_thread"][self.DAY.isoformat()]["filled"])

    def test_a_short_day_drops_the_spare_reply(self):
        names = {f"Interviewer {i:02d}": "" for i in range(30)}
        self.assertEqual(len(run.index_pieces(names)), 1)    # no links = it all fits
        graded = {f"Interviewer {i:02d}": [(dict(MEETING, recording_id=100 + i), result(), "")]
                  for i in range(30)}
        run.day_pdf.make = lambda *a, **k: None              # no PDF: text replies, short list
        calls = []
        with _FakeSlack(calls) as fs:
            Client = fs.fake._client

            class C(Client):
                def chat_getPermalink(self, channel, message_ts):
                    return {"permalink": f"https://slack/p{message_ts}"}

                def chat_delete(self, **kw):
                    calls.append(("del", kw))
                    return {"ok": True}
            fs.fake._client = C
            run.post(self.DAY, graded, preview=False, one_thread=True)
        self.assertEqual([c[1]["ts"] for c in calls if c[0] == "del"], ["9.3"])
        self.assertEqual(run._ledger()["_day_thread"][self.DAY.isoformat()]["index_more"], [])

    def test_a_list_that_never_filled_is_filled_on_the_next_tick(self):
        today = dt.date(2026, 12, 14)
        data = run._ledger()
        data["_day_thread"] = {
            "2026-12-11": {"ts": "9.1", "index": "9.2", "names": {"Ana": "9.5", "Bea": "9.6"}},
            "2026-12-10": {"ts": "8.1", "index": "8.2", "names": {"Ana": "8.5"}, "filled": True},
            "2026-11-20": {"ts": "5.1", "index": "5.2", "names": {"Ana": "5.5"}}}   # too old
        run._save(data)
        calls = []
        with _FakeSlack(calls) as fs:
            Client = fs.fake._client

            class C(Client):
                def chat_getPermalink(self, channel, message_ts):
                    return {"permalink": f"https://slack/p{message_ts}&cid=C1"}
            fs.fake._client = C
            run.heal_lists(today)
        self.assertEqual([(c[0], c[1]["ts"]) for c in calls], [("update", "9.2"), ("update", "9.1")])
        self.assertIn("<https://slack/p9.5|Ana>", calls[0][1]["text"])
        self.assertTrue(run._ledger()["_day_thread"]["2026-12-11"]["filled"])
        calls.clear()
        with _FakeSlack(calls):
            run.heal_lists(today)                            # filled: nothing more to do
        self.assertEqual(calls, [])

    def test_no_pdf_her_name_tops_her_first_reply(self):
        run.day_pdf.make = lambda *a, **k: None
        two = dict(MEETING, recording_id=2)
        rc, calls = self._one({"Valentina": [(MEETING, result(), ""), (two, result(), "")]})
        replies = [c[1]["text"] for c in calls if c[0] == "post" and "thread_ts" in c[1]][1:]
        self.assertTrue(replies[0].startswith("*Valentina*\n"))
        self.assertFalse(replies[1].startswith("*Valentina*"))


class RefreshTest(unittest.TestCase):
    """--refresh edits the reply already in the thread instead of adding one."""
    def setUp(self):
        import tempfile
        from pathlib import Path
        self._saved = (run.LEDGER, run.OUT_DIR, run.doc.upload)
        run.OUT_DIR = Path(tempfile.mkdtemp())
        run.LEDGER = run.OUT_DIR / "posted.json"
        run.doc.upload = lambda *a, **k: "https://docs.google.com/d/1"
        run._remember(1, dt.date(2026, 9, 29), "C0C42793AKS", "111.222")

    def tearDown(self):
        run.LEDGER, run.OUT_DIR, run.doc.upload = self._saved

    def test_refresh_edits_in_place(self):
        import sys
        import types
        calls = []

        class Client:
            def chat_update(self, **kw):
                calls.append(("update", kw))
                return {"ok": True}

            def chat_postMessage(self, **kw):
                calls.append(("post", kw))
                return {"ok": True, "ts": "999"}

        fake = types.SimpleNamespace(_client=Client, _ordinal=str,
                                     ensure_named_thread=lambda *a, **k: {"thread_ts": "100.1"})
        saved = sys.modules.get("automations.shared.slack_metrics_post")
        sys.modules["automations.shared.slack_metrics_post"] = fake
        import automations.shared as shared_pkg
        had = getattr(shared_pkg, "slack_metrics_post", None)
        shared_pkg.slack_metrics_post = fake
        try:
            rc = run.post(dt.date(2026, 9, 29), {"Valentina": [(MEETING, result(), "")]},
                          preview=False, refresh=True)
        finally:
            if saved is not None:
                sys.modules["automations.shared.slack_metrics_post"] = saved
            else:
                sys.modules.pop("automations.shared.slack_metrics_post", None)
            if had is not None:
                shared_pkg.slack_metrics_post = had
            else:
                delattr(shared_pkg, "slack_metrics_post")
        self.assertEqual(rc, 0)
        self.assertEqual([c[0] for c in calls], ["update"])
        self.assertEqual((calls[0][1]["channel"], calls[0][1]["ts"]), ("C0C42793AKS", "111.222"))


class FlagTest(unittest.TestCase):
    def test_low_score_flags_without_tagging(self):
        low = result(schedule=False, off_script_pay=True, retail=True, nine_to_five=True,
                     mon_fri=True, base_pay=True, office_job=True, cancel_ok=True)
        self.assertLessEqual(grade.score(low)["score"], run.FLAG_AT)
        text = run.reply_text(MEETING, low)
        self.assertIn("🔔", text)
        # Camila 10/8: no @ -- they read every thread anyway
        self.assertNotIn("<@", text)

    def test_exactly_50_is_flagged_51_is_not(self):
        from unittest import mock
        base = grade.score(result())
        for pts, flagged in ((50, True), (51, False)):
            with mock.patch.object(run.grade, "score", return_value=dict(base, score=pts)):
                text = run.reply_text(MEETING, result())
            self.assertEqual("🔔" in text, flagged, pts)


class DocTest(unittest.TestCase):
    def test_reply_links_the_full_audit(self):
        text = run.reply_text(MEETING, result(), doc_link="https://docs.google.com/d/1")
        self.assertIn("📄 <https://docs.google.com/d/1|Full audit>", text)

    def test_doc_has_every_item_and_timestamps_link_to_the_moment(self):
        page = doc.build_html(MEETING, "Valentina", result(schedule=False))
        for _, question, _ in grade.ITEMS:
            self.assertIn(day_pdf._you(question).split("(")[0][:30], page)
        self.assertIn("Scorecard: <span", page)
        self.assertIn('href="https://fathom.video/share/x?timestamp=250">@4:10</a>', page)
        self.assertIn("Door to door", page)

    def test_doc_name(self):
        self.assertEqual(doc.doc_name(MEETING, "Valentina"),
                         "Valentina — Sep 29 10:47 AM — 1st rd audit")


class DueTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self._saved = (run.LEDGER, run.OUT_DIR)
        run.OUT_DIR = Path(tempfile.mkdtemp())
        run.LEDGER = run.OUT_DIR / "posted.json"

    def tearDown(self):
        run.LEDGER, run.OUT_DIR = self._saved

    def test_gate(self):
        import datetime as dt
        at = lambda d, h: dt.datetime(2026, 9, d, h, 0, tzinfo=run.fathom.CT)
        self.assertFalse(run.due(at(29, 17)))          # Tuesday before 6 PM
        self.assertTrue(run.due(at(29, 18)))           # Tuesday 6 PM
        self.assertFalse(run.due(at(26, 19)))          # Saturday
        run._mark_day_done(dt.date(2026, 9, 29))
        self.assertFalse(run.due(at(29, 19)))          # already posted today


class WatchTest(unittest.TestCase):
    """Eve's one-day DM about a watched Zoom (Carlos' new one, 10/6)."""
    EMAIL = "carlosoffice@arsinterviewsservice.com"
    DAY = dt.date(2026, 10, 6)

    def setUp(self):
        import tempfile
        from pathlib import Path
        self._saved = (run.LEDGER, run.OUT_DIR, run.WATCH)
        run.OUT_DIR = Path(tempfile.mkdtemp())
        run.LEDGER = run.OUT_DIR / "posted.json"
        run.WATCH = {self.EMAIL: ("la Zoom nueva de Carlos", "2026-10-06")}

    def tearDown(self):
        run.LEDGER, run.OUT_DIR, run.WATCH = self._saved

    def _carlos(self, rid):
        return dict(MEETING, recording_id=rid, recorded_by={"name": "Carlos", "email": self.EMAIL})

    def test_counts_only_that_zoom(self):
        graded = {"Miroslava": [(self._carlos(1), result(), ""), (self._carlos(2), result(), ""),
                                (self._carlos(3), None, "empty")],
                  "Valentina": [(MEETING, result(), "")]}
        text = run.watch_text(self.DAY, graded, self.EMAIL, "la Zoom nueva de Carlos")
        self.assertIn("2 entrevista(s) auditada(s)", text)
        self.assertIn("10/6", text)

    def test_nothing_recorded_is_news(self):
        self.assertIn("0 entrevistas", run.watch_text(self.DAY, {}, self.EMAIL, "x"))
        ungraded = {"Carlos": [(self._carlos(1), None, "empty")]}
        self.assertIn("ninguna auditada", run.watch_text(self.DAY, ungraded, self.EMAIL, "x"))

    def test_a_later_tick_counts_what_an_earlier_one_posted(self):
        """10/6 21:39: the retry tick had none of Carlos' left (6 PM posted
        them) and DMed "0 entrevistas"."""
        from unittest import mock
        run._remember(1, self.DAY, "C1", "1.1")
        run._remember(2, self.DAY, "C1", "1.2")
        run._remember(9, dt.date(2026, 10, 5), "C1", "1.3")      # other day
        lines = [{}] * run.MIN_TRANSCRIPT_LINES
        day = [dict(self._carlos(1), transcript=lines), dict(self._carlos(2), transcript=lines),
               dict(self._carlos(9), transcript=lines), dict(MEETING, recording_id=3)]
        with mock.patch.object(run.fathom, "meetings_on", return_value=day):
            n = run._posted_earlier(self.DAY, {}, self.EMAIL)
        self.assertEqual(n, 2)
        self.assertIn("2 entrevista(s) auditada(s)",
                      run.watch_text(self.DAY, {}, self.EMAIL, "x", earlier=n))

    def test_sent_once_and_only_that_day(self):
        from unittest import mock
        from automations.shared import slack_metrics_post as smp
        client = mock.Mock()
        client.conversations_open.return_value = {"channel": {"id": "D1"}}
        with mock.patch.object(smp, "_client", return_value=client):
            run._watch_dm(dt.date(2026, 10, 5), {})           # not its day
            self.assertEqual(client.chat_postMessage.call_count, 0)
            run._watch_dm(self.DAY, {})
            run._watch_dm(self.DAY, {})                        # a later tick
        self.assertEqual(client.chat_postMessage.call_count, 1)
        self.assertEqual(client.chat_postMessage.call_args.kwargs["channel"], "D1")


class BoardPostTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self._saved = (run.LEDGER, run.OUT_DIR)
        run.OUT_DIR = Path(tempfile.mkdtemp())
        run.LEDGER = run.OUT_DIR / "posted.json"

    def tearDown(self):
        run.LEDGER, run.OUT_DIR = self._saved

    DAY = dt.date(2026, 10, 5)
    ROWS = [{"interviewer": "Valentina", "date": "2026-10-05", "score": 45},
            {"interviewer": "Valentina", "date": "2026-10-05", "score": 50},   # avg 48
            {"interviewer": "Elfina", "date": "2026-10-05", "score": 50},      # 50 = not low
            {"interviewer": "Nakechia", "date": "2026-10-05", "score": 36},
            {"interviewer": "Gabby", "date": "2026-10-02", "score": 20}]       # other day

    def test_low_scorers_by_day_average(self):
        self.assertEqual(run.low_scorers(self.ROWS, self.DAY),
                         [("Nakechia", 36, 1), ("Valentina", 48, 2)])

    def test_day_reply_lists_without_tagging(self):
        text = run.board_day_text(self.DAY, self.ROWS)
        self.assertNotIn("<@", text)
        self.assertIn("Mon 10/5", text)
        self.assertIn("49 pts or under", text)
        self.assertIn("• Nakechia — 36 pts (1 interview)", text)
        self.assertIn("• Valentina — 48 pts (2 interviews)", text)
        self.assertNotIn("Elfina", text)
        self.assertIn("Nobody", run.board_day_text(self.DAY, []))

    def test_one_pinned_thread_a_week_one_reply_a_day(self):
        from unittest import mock
        from automations.shared import slack_metrics_post as smp
        client = mock.Mock()
        n = iter(range(100))
        client.chat_postMessage.side_effect = lambda **kw: {"ok": True, "ts": f"1.{next(n)}"}
        with mock.patch.object(smp, "_client", return_value=client):
            run._board_post(self.DAY, "", self.ROWS)                  # board not written
            run._board_post(self.DAY, "https://sheet/x", self.ROWS)   # Mon: thread + reply
            run._board_post(self.DAY, "https://sheet/x", self.ROWS)   # a rerun: nothing
            run._board_post(dt.date(2026, 10, 6), "https://sheet/x", [])   # Tue: reply only
            run._board_post(dt.date(2026, 10, 12), "https://sheet/y", [])  # next week
        calls = [c.kwargs for c in client.chat_postMessage.call_args_list]
        self.assertEqual(len(calls), 5)
        self.assertNotIn("thread_ts", calls[0])
        self.assertIn("https://sheet/x", calls[0]["text"])
        self.assertEqual(calls[1]["thread_ts"], "1.0")
        self.assertEqual(calls[2]["thread_ts"], "1.0")                # Tue in Monday's thread
        self.assertNotIn("thread_ts", calls[3])                        # new week, new thread
        self.assertEqual(calls[4]["thread_ts"], "1.3")
        self.assertEqual([c.kwargs["timestamp"] for c in client.pins_add.call_args_list],
                         ["1.0", "1.3"])
        client.pins_remove.assert_called_with(channel=run.CHANNEL_ID, timestamp="1.0")

    def test_no_pin_permission_still_posts(self):
        from unittest import mock
        from automations.shared import slack_metrics_post as smp
        client = mock.Mock()
        client.chat_postMessage.return_value = {"ok": True, "ts": "1.0"}
        client.pins_add.side_effect = RuntimeError("missing_scope")
        with mock.patch.object(smp, "_client", return_value=client):
            run._board_post(self.DAY, "https://sheet/x", self.ROWS)
        self.assertEqual(client.chat_postMessage.call_count, 2)


class DocsOnlyTest(unittest.TestCase):
    def test_writes_docs_and_never_touches_slack(self):
        from unittest import mock
        graded = {"Valentina": [(MEETING, result(), ""), (MEETING, None, "empty")]}
        with mock.patch.object(run, "build", return_value=graded),                 mock.patch.object(doc, "upload", return_value="https://docs/x") as up,                 mock.patch.object(run, "post") as posted,                 mock.patch.object(run, "_mark_day_done") as marked:
            rc = run.main(["--date", "2026-09-22", "--post", "--docs-only"])
        self.assertEqual(rc, 0)
        self.assertEqual(up.call_count, 1)          # the ungraded one gets no doc
        posted.assert_not_called()
        marked.assert_not_called()                  # a past day stays un-posted


class ZoomsTest(unittest.TestCase):
    def test_tab_parsed_by_labels(self):
        z = zooms.parse(ZOOMS_TAB)
        self.assertEqual(z["arszooma@gmail.com"],
                         {"zoom": "ZOOM 1", "morning": "Jamis Garay",
                          "afternoon": "Jamis Garay", "key": "KEY1"})   # all day
        self.assertEqual(z["arszoomc@gmail.com"]["afternoon"], "Cyrus Wade")
        self.assertEqual(z["arszoomh@gmail.com"]["key"], "")            # a webhook secret

    def test_owner_by_time_of_day(self):
        z3 = dict(MEETING, recorded_by={"email": "ArsZoomC@gmail.com"})
        # 11:15 = last morning slot, 11:45 = first afternoon one (Camila)
        am = dt.datetime(2026, 10, 1, 11, 18, tzinfo=run.fathom.CT)
        self.assertEqual(zooms.owner(z3, am), "Joe Logan")
        self.assertEqual(zooms.owner(z3, am.replace(minute=41)), "Cyrus Wade")
        self.assertEqual(zooms.owner(dict(MEETING, recorded_by={"email": "x@y.com"}), am), "")

    def test_reply_and_doc_name_the_office(self):
        m = dict(MEETING, owner="Joe Logan")
        self.assertIn("*Joe Logan's office* · *Started", run.reply_text(m, None, skipped="x"))
        self.assertNotIn("office", run.reply_text(MEETING, None, skipped="x"))

    def test_sheet_keys_only_when_asked(self):
        from automations.first_round_scorecards import fathom
        real = fathom._file_keys
        fathom._file_keys = lambda: ["FILEKEY"]
        try:
            self.assertEqual(fathom.api_keys(with_sheet=False), ["FILEKEY"])
            self.assertEqual(fathom.api_keys(with_sheet=True), ["FILEKEY", "KEY1", "KEY3", "CARLOSKEY0123456789"])
        finally:
            fathom._file_keys = real
        self.assertTrue(fathom.SHEET_KEYS_LIVE)       # every Zoom in the channel (Eve 10/1)

    def test_tls13_refused_falls_back_to_curl(self):
        # Lucy 1's py3.9/LibreSSL can't do TLS 1.3, which Fathom requires (12/4)
        import ssl
        import urllib.error
        from unittest import mock
        from automations.first_round_scorecards import fathom
        refused = urllib.error.URLError(ssl.SSLError(1, "[SSL: TLSV1_ALERT_PROTOCOL_VERSION] x"))
        done = mock.Mock(returncode=0, stdout=b'{"items": [{"recording_id": 1}]}\n200', stderr=b"")
        with mock.patch.object(fathom, "_USE_CURL", False), \
                mock.patch.object(fathom.urllib.request, "urlopen", side_effect=refused), \
                mock.patch.object(fathom.subprocess, "run", return_value=done) as run_:
            self.assertEqual(fathom._get("SECRETKEY", {"a": "1"}), {"items": [{"recording_id": 1}]})
            argv, stdin = run_.call_args[0][0], run_.call_args[1]["input"].decode()
            self.assertNotIn("SECRETKEY", " ".join(argv))          # key never on the command line
            self.assertIn('header = "X-Api-Key: SECRETKEY"', stdin)
            run_.return_value = mock.Mock(returncode=0, stdout=b'{"x": 1}\n401', stderr=b"")
            with self.assertRaises(urllib.error.HTTPError) as err:
                fathom._get("BAD", {})
            self.assertEqual(err.exception.code, 401)               # meetings_on skips that key


if __name__ == "__main__":
    unittest.main()


class BoardTest(unittest.TestCase):
    def test_parse_doc(self):
        from automations.first_round_scorecards import board
        text = ("Interviewer: Amy (ARS ZOOM 4) · Office: Ellen Dent · Applicants: x\n"
                "Scorecard: 42 / 100 🔴")
        d = board.parse_doc(text)
        self.assertEqual((d["score"], d["office"]), (42, "Ellen Dent"))
        self.assertIsNone(board.parse_doc("nothing here")["score"])

    def test_table_averages_and_order(self):
        from automations.first_round_scorecards import board
        mon = dt.date(2026, 9, 28)
        rows = [{"interviewer": "Amy", "date": "2026-09-28", "score": 40, "office": "Ellen Dent"},
                {"interviewer": "Amy", "date": "2026-09-28", "score": 50, "office": "Ellen Dent"},
                {"interviewer": "Amy", "date": "2026-10-01", "score": 60, "office": "Ellen Dent"},
                {"interviewer": "ZOOM 4", "date": "2026-10-01", "score": 90, "office": ""},
                {"interviewer": "Eva", "date": "2026-10-02", "score": 70, "office": "Tre Mitchell"}]
        lines = board.table(mon, rows)
        # people by week average, an unnamed Zoom last even with a higher score
        self.assertEqual([p["name"] for p in lines], ["Eva", "Amy", "ZOOM 4"])
        amy = lines[1]
        self.assertEqual(amy["days"], [45, None, None, 60, None])
        self.assertEqual((amy["week"], amy["n"]), (50, 3))
        grid = board.values(mon, lines)
        self.assertEqual(grid[-1][1], "TEAM")
        self.assertEqual(grid[-1][8:10], [62, 5])     # (40+50+60+90+70)/5

    def test_monday(self):
        from automations.first_round_scorecards import board
        self.assertEqual(board.monday(dt.date(2026, 10, 2)), dt.date(2026, 9, 28))

    def test_tab_order_newest_first(self):
        from automations.first_round_scorecards import board
        tabs = ["WE 9.27", "WE 10.4", "Notes"]
        # an old week written last must not land in front of the newer one
        self.assertEqual(board.tab_index(dt.date(2026, 9, 21), tabs), 1)
        self.assertEqual(board.tab_index(dt.date(2026, 9, 28), tabs), 0)
        self.assertEqual(board.tab_name(dt.date(2026, 9, 28)), "WE 10.4")
        self.assertEqual(board.tab_week("WE 1.3", dt.date(2026, 12, 28)), dt.date(2026, 12, 28))

    def test_parse_flags_missed_coaching(self):
        from automations.first_round_scorecards import board
        text = ("Scorecard: 50 / 100 🔴\nCoaching points:\n"
                "* Do not skip the schedule. Say full time.\n* Use the exact wrap-up.\n"
                "⏭️ Skipped portions: 1\n1. \"All interactions...\"\n"
                "🚩 Red flags — should NOT happen\n"
                "5. Did she quote pay different from the script? — YES 🚩\n"
                "1. Did she say the job is inside a retail store? — NO\n"
                "✅ Must-dos — should happen\n"
                "8. Did she cover the schedule (full time, in person, day shifts, 40 hrs, Saturdays)? — NO\n"
                "9. Did she do the wrap-up script? — YES\n")
        d = board.parse_doc(text)
        self.assertEqual(d["flags"], ["pay different from the script"])
        self.assertEqual(d["missed"], ["schedule section"])
        # docs written since 12/14 say "Did you ..." (Megan: "we have guys")
        d2 = board.parse_doc(text.replace("Did she", "Did you"))
        self.assertEqual((d2["flags"], d2["missed"]), (d["flags"], d["missed"]))
        self.assertEqual(d["coaching"], ["Do not skip the schedule. Say full time.",
                                         "Use the exact wrap-up."])
        line = board.table(dt.date(2026, 9, 21), [
            {"interviewer": "Amy", "date": "2026-09-21", "time": "09:00", "score": 50,
             "office": "", **d},
            {"interviewer": "Amy", "date": "2026-09-22", "time": "09:00", "score": 60,
             "office": "", "flags": ["pay different from the script"], "missed": [],
             "coaching": ["Keep it up!"]}])[0]
        self.assertEqual(line["flags"], "pay different from the script ×2")
        self.assertEqual(line["missed"], "schedule section ×1")
        self.assertEqual(line["coaching"], "• Keep it up!")     # the latest interview's

    def test_same_person_candidates_and_merge(self):
        from automations.first_round_scorecards import board
        r = lambda who, office: {"interviewer": who, "date": "2026-10-01", "time": "", "score": 50,
                                 "office": office, "flags": [], "missed": [], "coaching": []}
        rows = [r("Eva", "Tre Mitchell")] * 3 + [r("Iva", "Tre Mitchell"), r("Amy", "Ellen Dent"),
                r("Ana", "Tre Mitchell"), r("ZOOM 4", "Tre Mitchell"), r("Eve", "Other Office")]
        c = board.candidates(rows, [])
        # same office + similar name; a Zoom row or another office never pairs
        self.assertIn(["Eva", "Iva", "Tre Mitchell", 3, 1, ""], c)
        self.assertFalse(any("ZOOM 4" in x[:2] or "Eve" in x[:2] for x in c))
        # already asked (either order) = not asked again
        self.assertNotIn("Iva", [x[1] for x in board.candidates(rows, [["Iva", "Eva", "", "", "", "NO"]])])
        m = board.merges([["Eva", "Iva", "", "", "", "YES"], ["Eva", "Ana", "", "", "", "no"],
                          ["Eve", "Eva", "", "", "", "yes"]])
        self.assertEqual(m, {"Iva": "Eve", "Eva": "Eve"})        # chains resolve
        merged = board.apply_merges(rows, {"Iva": "Eva"})
        self.assertEqual(sum(x["interviewer"] == "Eva" for x in merged), 4)

    def test_same_person_one_row_per_name_and_accents(self):
        from automations.first_round_scorecards import board
        r = lambda who: {"interviewer": who, "date": "2026-10-01", "time": "", "score": 50,
                         "office": "Salik Mallick", "flags": [], "missed": [], "coaching": []}
        rows = [r("Elfina")] * 9 + [r("Alfina"), r("Lucina"), r("Ulfina")]
        self.assertEqual([x[:2] for x in board.candidates(rows, [])],
                         [["Elfina", "Alfina"], ["Elfina", "Lucina"], ["Elfina", "Ulfina"]])
        got = board.apply_merges([r("Angela"), r("Angela"), r("Ángela")], {})
        self.assertEqual({x["interviewer"] for x in got}, {"Angela"})


class RegradeFirstReadTest(unittest.TestCase):
    """An office that just got its own script: its last two weeks re-graded in
    place, one run per posted day, then one DM to Eve (Eve, 2026-10-29)."""

    def test_regrades_posted_days_and_dms_eve(self):
        from unittest import mock
        from automations.shared import slack_metrics_post as smp
        ledger = {"r1": {"date": "2026-10-20"}, "r2": {"date": "2026-10-27"},
                  "r3": {"date": "2026-10-30"},          # today: already on the new script
                  "r4": {"date": "2026-10-01"},          # too old
                  "_days_done": ["2026-10-27"]}
        client = mock.MagicMock()
        calls = []
        with mock.patch.object(run, "_ledger", return_value=ledger), \
                mock.patch.object(run, "main", side_effect=lambda a: calls.append(a) or
                                  (1 if a[1] == "2026-10-27" else 0)), \
                mock.patch.object(run, "_dm_channel", return_value="D1"), \
                mock.patch.object(smp, "_client", return_value=client):
            run.regrade_first_read(dt.date(2026, 10, 30), ["Frank Matos"])
        self.assertEqual([c[1] for c in calls], ["2026-10-20", "2026-10-27"])
        self.assertEqual(calls[0][2:], ["--post", "--refresh", "--owner", "Frank Matos"])
        text = client.chat_postMessage.call_args.kwargs["text"]
        self.assertEqual(client.chat_postMessage.call_args.kwargs["channel"], "D1")
        self.assertIn("Frank Matos", text)
        self.assertIn("menos 2026-10-27", text)
