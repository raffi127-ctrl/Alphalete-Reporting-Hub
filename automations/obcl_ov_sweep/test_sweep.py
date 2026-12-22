"""Offline tests — no OwnerVille, no Sheets.

    python -m unittest automations.obcl_ov_sweep.test_sweep
"""
import unittest

from automations.obcl_ov_sweep import config, ov_table, sweep

HEAD = ["#", "2ND Round Interviewer", "Start Time", "Name", "Last Name",
        "Email", "Final Status", "Digi Docs", "Onboarding Quizzes",
        "Blue Ink", "Headshot Photo", "UID Request", "Owner Submit"]


def _row(first, last, fs="", dd="FALSE", oq="FALSE", uid="FALSE",
         own="FALSE"):
    return ["1", "Leader", "1:00", first, last, f"{first}@x.com", fs,
            dd, oq, "TRUE", "TRUE", uid, own]


def _tab():
    return [
        ["9/14/2026"], HEAD,
        _row("Ann", "Old", dd="TRUE", oq="TRUE", uid="TRUE", own="TRUE"),
        _row("Ben", "Carried", dd="TRUE"),
        [],
        ["9/21/2026"], HEAD,
        _row("Cara", "New"),
        _row("Dan", "Quit", fs="Quit before classroom"),
        _row("Eve", "Owner", fs="Owner submitted"),
    ]


ALL_DONE = {c: True for c in config.COLUMNS}


class Roster(unittest.TestCase):
    def test_reads_every_chart_including_last_weeks(self):
        names = [p.name for p in sweep.people(_tab())]
        self.assertEqual(names, ["Ann Old", "Ben Carried", "Cara New",
                                 "Dan Quit", "Eve Owner"])

    def test_columns_found_by_label_and_blue_ink_not_mapped(self):
        p = sweep.people(_tab())[0]
        self.assertEqual(p.cols["Digi Docs"], 8)
        self.assertEqual(p.cols["Owner Submit"], 13)
        self.assertNotIn("Blue Ink", p.cols)
        self.assertEqual(p.cols["Headshot Photo"], 11)

    def test_to_check_skips_finished_and_gone(self):
        # Eve's Final Status says "Owner submitted" but her Owner Submit and
        # UID boxes are still open, so she IS looked up (Heather Calisto,
        # 2026-11-30: submitted by hand, box red, UID Requested unseen).
        names = [p.name for p in sweep.to_check(sweep.people(_tab()))]
        self.assertEqual(names, ["Ben Carried", "Cara New", "Eve Owner"])

    def test_submitted_with_uid_back_is_skipped(self):
        tab = _tab()
        tab[7] = _row("Cara", "New", own="TRUE", uid="TRUE")
        names = [p.name for p in sweep.to_check(sweep.people(tab))]
        self.assertNotIn("Cara New", names)

    def test_submitted_but_uid_still_out_is_looked_up(self):
        # The UID comes back from AT&T after the submit; only a lookup can
        # turn its orange RQ green.
        tab = _tab()
        tab[7] = _row("Cara", "New", own="TRUE", uid="RQ")
        names = [p.name for p in sweep.to_check(sweep.people(tab))]
        self.assertIn("Cara New", names)


class UidRequested(unittest.TestCase):
    def _cara(self, uid="FALSE"):
        tab = _tab()
        tab[7] = _row("Cara", "New", uid=uid)
        return [p for p in sweep.people(tab) if p.first == "Cara"][0]

    def test_requested_is_an_rq_not_a_tick(self):
        done = dict(ALL_DONE, **{"UID Request": ov_table.UID_REQUESTED})
        p = self._cara()
        self.assertNotIn("UID Request", sweep.earned(p, done))
        self.assertTrue(sweep.uid_requested(p, done))

    def test_rq_is_not_rewritten_and_paints_orange(self):
        done = {"UID Request": ov_table.UID_REQUESTED}
        p = self._cara(uid="RQ")
        self.assertFalse(sweep.uid_requested(p, done))
        plan = {(q.name, c): col for q, c, col in sweep.paint_plan([p])}
        self.assertIs(plan[("Cara New", "UID Request")], config.UID_RQ_GREEN)

    def test_the_uid_number_turns_rq_into_a_green_tick(self):
        p = self._cara(uid="RQ")
        self.assertIn("UID Request",
                      sweep.earned(p, {"UID Request": True}))


class Earned(unittest.TestCase):
    def _cara(self):
        return [p for p in sweep.people(_tab()) if p.first == "Cara"][0]

    def test_everything_done_ticks_every_open_column(self):
        # Cara's Headshot is already ticked on the sheet, so it isn't re-ticked.
        self.assertEqual(sorted(sweep.earned(self._cara(), ALL_DONE)),
                         sorted(set(config.COLUMNS) - {"Headshot Photo"}))

    def test_only_true_ticks_false_and_unread_do_not(self):
        st = dict(ALL_DONE, **{"Digi Docs": False, "UID Request": None})
        self.assertEqual(sorted(sweep.earned(self._cara(), st)),
                         ["Onboarding Quizzes", "Owner Submit"])

    def test_already_ticked_is_not_rewritten(self):
        ben = [p for p in sweep.people(_tab()) if p.first == "Ben"][0]
        self.assertNotIn("Digi Docs", sweep.earned(ben, ALL_DONE))


class Paint(unittest.TestCase):
    def test_every_box_green_or_red_hand_ticks_green_gone_untouched(self):
        plan = sweep.paint_plan(sweep.people(_tab()),
                                ticked_now=[(8, "Digi Docs")],
                                ready_rows=[8])
        got = {(p.name, c): col for p, c, col in plan}
        self.assertEqual(got[("Ann Old", "Owner Submit")], config.DONE_GREEN)
        self.assertEqual(got[("Ben Carried", "Digi Docs")], config.DONE_GREEN)
        self.assertEqual(got[("Ben Carried", "UID Request")],
                         config.NOT_FOUND_RED)
        self.assertEqual(got[("Cara New", "Digi Docs")], config.DONE_GREEN)
        self.assertEqual(got[("Cara New", "Owner Submit")], config.READY_BLUE)
        self.assertEqual(got[("Cara New", "UID Request")], config.NOT_FOUND_RED)
        self.assertFalse(any(n == "Dan Quit" for n, _ in got))

    def test_unsigned_digi_docs_keeps_its_colour(self):
        # Sent-but-unsigned is green on the sheet (painted at send time); the
        # sweep only knows "signed", so it must not paint the cell red.
        plan = sweep.paint_plan(sweep.people(_tab()))
        got = {(p.name, c): col for p, c, col in plan}
        self.assertNotIn(("Cara New", "Digi Docs"), got)
        self.assertEqual(got[("Ben Carried", "Digi Docs")], config.DONE_GREEN)

    def test_bg_pending_owner_submit_is_yellow(self):
        plan = sweep.paint_plan(sweep.people(_tab()), bg_pending_rows=[8])
        got = {(p.name, c): col for p, c, col in plan}
        self.assertEqual(got[("Cara New", "Owner Submit")],
                         config.BG_PENDING_YELLOW)


class SheetBgPending(unittest.TestCase):
    def _person(self, fs="", bg="Taken - Pending", own="FALSE", dd="TRUE"):
        head = HEAD + ["BG Status : Last Checked"]
        row = _row("Quincy", "Williams", fs=fs, dd=dd, oq="TRUE", uid="TRUE",
                   own=own) + [bg]
        return sweep.people([["9/21/2026"], head, row])

    def _owner_colour(self, **kw):
        plan = sweep.paint_plan(self._person(**kw))
        return [col for _, c, col in plan if c == "Owner Submit"][0]

    def test_taken_pending_all_else_done_is_yellow(self):
        self.assertEqual(self._owner_colour(), config.BG_PENDING_YELLOW)

    def test_pending_on_ov_final_status_is_yellow(self):
        self.assertEqual(self._owner_colour(fs="Pending on OV", bg="Passed"),
                         config.BG_PENDING_YELLOW)

    def test_unperformable_all_else_done_is_yellow(self):
        self.assertEqual(self._owner_colour(bg="Unperformable"),
                         config.BG_PENDING_YELLOW)

    def test_blue_ink_open_does_not_block_yellow(self):
        head = HEAD + ["BG Status : Last Checked"]
        row = _row("David", "Dean", dd="TRUE", oq="TRUE", uid="TRUE") + [
            "Taken - Pending"]
        row[HEAD.index("Blue Ink")] = "FALSE"
        plan = sweep.paint_plan(sweep.people([["9/21/2026"], head, row]))
        self.assertEqual([col for _, c, col in plan if c == "Owner Submit"],
                         [config.BG_PENDING_YELLOW])

    def test_failed_bg_stays_red(self):
        self.assertEqual(self._owner_colour(bg="Failed"), config.NOT_FOUND_RED)

    def test_another_box_open_stays_red(self):
        self.assertEqual(self._owner_colour(dd="FALSE"), config.NOT_FOUND_RED)

    def test_sheet_only_never_reds_owner_submit(self):
        plan = sweep.paint_plan(self._person(dd="FALSE"), sheet_only=True)
        self.assertEqual([c for _, c, _ in plan if c == "Owner Submit"], [])

    def test_ticked_is_green(self):
        self.assertEqual(self._owner_colour(own="TRUE"), config.DONE_GREEN)


class NoShowAndStatus(unittest.TestCase):
    HEAD2 = HEAD[:6] + ["Location"] + HEAD[6:]

    def _p(self, fs="", loc="", own="FALSE", blue="TRUE", date="9/14/2026",
           dd="FALSE"):
        row = _row("Sung", "Par", fs=fs, own=own, dd=dd)
        row = row[:6] + [loc] + row[6:]
        row[self.HEAD2.index("Blue Ink")] = blue
        return sweep.people([[date], self.HEAD2, row])[0]

    def test_blank_status_and_location_after_start_is_a_no_show(self):
        import datetime as d
        p = self._p(blue="FALSE")
        for c in p.ticked:
            p.ticked[c] = False
        self.assertTrue(sweep.no_show(p, d.date(2026, 9, 21)))
        self.assertEqual(sweep.to_check([p]), [])
        self.assertEqual(sweep.paint_plan([p]), [])

    def test_something_ticked_is_not_a_no_show(self):
        import datetime as d
        head = self.HEAD2
        row = _row("Govany", "Torres", dd="TRUE", oq="TRUE", uid="TRUE")
        row = row[:6] + [""] + row[6:]
        p = sweep.people([["9/14/2026"], head, row])[0]
        self.assertFalse(sweep.no_show(p, d.date(2026, 9, 21)))

    def test_start_day_itself_is_not_a_no_show(self):
        import datetime as d
        self.assertFalse(sweep.no_show(self._p(date="9/21/2026"),
                                       d.date(2026, 9, 21)))

    def test_owner_submit_and_blue_ink_sets_owner_submitted(self):
        p = self._p(fs="Showed Up To CR", loc="Dallas", own="TRUE")
        self.assertEqual(sweep.status_updates([p]), [p])

    def test_the_dropdowns_own_wording_moves_on(self):
        """2026-12-22: the tab says "Pending on OV (Email Sent)", never the
        bare "Pending on OV", so nobody holding it was ever moved."""
        for fs in ("Pending on OV (Email Sent)", "UNPERFORMABLE",
                   "Waiting on BGC", "Needs BlueInk"):
            p = self._p(fs=fs, loc="Dallas", own="TRUE")
            self.assertEqual(sweep.status_updates([p]), [p], fs)
            waiting = self._p(fs=fs, loc="Dallas", own="FALSE")
            self.assertEqual(sweep.status_updates([waiting]), [], fs)

    def test_missing_blue_ink_keeps_status(self):
        p = self._p(fs="Needs BlueInk", loc="Dallas", own="TRUE", blue="FALSE")
        self.assertEqual(sweep.status_updates([p]), [])

    def test_later_statuses_never_overwritten(self):
        for fs in ("Activations Email sent", "MISSING ID", "Owner submitted",
                   "Sara+ Received"):
            p = self._p(fs=fs, loc="Dallas", own="TRUE")
            self.assertEqual(sweep.status_updates([p]), [], fs)

    def test_ticked_this_pass_counts(self):
        p = self._p(fs="Pending on OV", loc="Dallas")
        self.assertEqual(sweep.status_updates([p], [(p.row, "Owner Submit")]),
                         [p])


VP_HEADS = ["Name", "Contact", "Login Created", "Onboarding Documents",
            "Background Check", "Drug Test", "FTC DIRECTV Compliance Training",
            "AT&T Protective Advantage Course", "AT&T Broadband Facts",
            "AT&T Protecting CPNI", "AT&T Compliance \u2013 2023",
            "2024 Consent Decree Manual CPNI/SPI", "Upload Documents",
            "AT&T UID Request", "Service", "Supplement", "Owner Submit",
            "Badge", "SARA Plus", "Progress"]
DONE = {"text": "09/21/26\n11:00 AM", "html": '<span class="badge bg-success">'}


def _marqoun():
    """Megan's screenshot row, 2026-09-21: docs + all six courses green, UID
    Requested, Owner Submit blank."""
    c = [{"text": "", "html": ""} for _ in VP_HEADS]
    for i in range(6, 12):
        c[i] = dict(DONE)
    c[3] = dict(DONE)
    c[4] = {"text": "Pending", "html": '<span class="badge bg-warning">'}
    c[13] = {"text": "Requested\n09/21/26\n11:12 AM", "html": ""}
    return c


class TableRead(unittest.TestCase):
    def test_megans_screenshot_row(self):
        # UID reads "Requested" with a date -- submitted to the portal, no
        # number back from AT&T. RQ, not a tick (Megan 2026-11-20).
        #
        # And the three GATES are the reason this row is the case that made
        # the columns worth adding (2026-11-24): docs and all six courses are
        # green, and Login Created, Drug Test and Service are blank. Owner
        # Submit cannot go, and before these columns existed the board showed
        # nothing at all about why.
        self.assertEqual(ov_table.done_columns(VP_HEADS, _marqoun()),
                         {"Digi Docs": True, "Onboarding Quizzes": True,
                          "UID Request": ov_table.UID_REQUESTED,
                          "Owner Submit": False, "Headshot Photo": False,
                          "Login Created": False, "Drug Test": False,
                          "Service": False})

    def test_a_blank_gate_is_false_and_a_missing_header_is_none(self):
        """False is "read it, not green". None is "could not read it" -- never
        the same answer ([[feedback_empty_means_proven_zero]])."""
        got = ov_table.done_columns(VP_HEADS, _marqoun())
        self.assertIs(got["Drug Test"], False)
        short = [h for h in VP_HEADS if h != "Drug Test"]
        cells = _marqoun()[:len(short)]
        self.assertIsNone(ov_table.done_columns(short, cells)["Drug Test"])

    def test_a_granted_uid_number_is_a_tick(self):
        # Alexandria Mccrobie, 2026-11-20: "AN9948" is the UID itself
        c = _marqoun()
        c[13] = {"text": "AN9948\n11/14/26\n07:30 AM", "html": ""}
        self.assertIs(ov_table.done_columns(VP_HEADS, c)["UID Request"], True)

    def test_requested_never_reads_as_done(self):
        # the whole point: RQ is truthy, so anything testing it as a boolean
        # would call it finished. It must not equal True.
        self.assertNotEqual(ov_table.uid_cell("Requested\n11/17/26"), True)
        self.assertEqual(ov_table.uid_cell("Requested\n11/17/26"), "RQ")

    def test_a_red_uid_cell_is_not_requested(self):
        self.assertIs(ov_table.uid_cell("Requested",
                                        '<span class="badge-danger">'), False)

    def test_one_open_course_blocks_quizzes(self):
        c = _marqoun()
        c[9] = {"text": "", "html": '<i class="fa fa-times text-danger">'}
        self.assertFalse(ov_table.done_columns(VP_HEADS, c)["Onboarding Quizzes"])

    def test_pending_and_red_are_not_done(self):
        self.assertFalse(ov_table.cell_done("Pending 09/21/26"))
        self.assertFalse(ov_table.cell_done("09/21/26", '<span class="badge-danger">'))
        self.assertFalse(ov_table.cell_done(""))

    def test_missing_header_is_unread_not_false(self):
        heads = [h for h in VP_HEADS if h != "Owner Submit"]
        c = _marqoun()[:len(heads)]
        self.assertIsNone(ov_table.done_columns(heads, c)["Owner Submit"])


def _all_but_submit():
    c = _marqoun()
    c[2] = dict(DONE)                                   # Login Created
    c[4] = dict(DONE)                                   # Background Check
    c[5] = dict(DONE)                                   # Drug Test
    c[12] = {"text": "Photo", "html": '<span class="badge bg-success">'}
    c[14] = {"text": "RES-ATT\n09/21/26\n2:32 PM", "html": ""}
    return c


class OwnerSubmitGate(unittest.TestCase):

    def test_section_states_and_blockers(self):
        from automations.obcl_ov_sweep import owner_submit as os_
        full = "\n".join(f" {s}\nCOMPLETED" for s in os_.REQUIRED)

        class M:
            def __init__(self, txt):
                self.txt = txt

            def inner_text(self):
                return self.txt
        # Marqoun Holland, 2026-09-22: everything done, Owner Submit shows the
        # words NOT SUBMITTED — which must NOT read as an unfinished section.
        st = os_.section_states(M(full + "\n SUPPLEMENT\nCOMPLETED\n OWNER "
                                  "SUBMIT\nNOT SUBMITTED\nREQUIRED ACTION\n"
                                  " BADGE\nREQUIRED ACTION\n SARA PLUS\n"
                                  "OPTIONAL\nSave Changes"))
        self.assertEqual(st["OWNER SUBMIT"], "NOT SUBMITTED")
        self.assertEqual(os_.blockers(st), [])
        # A real blocker still blocks, and a section never shown is not "done".
        part = full.replace(" DRUG TEST\nCOMPLETED", " DRUG TEST\nPENDING")
        self.assertEqual(os_.blockers(os_.section_states(M(part))),
                         ["DRUG TEST=PENDING"])
        thin = " LOGIN CREATED\nCOMPLETED"
        self.assertIn("SERVICE=not shown",
                      os_.blockers(os_.section_states(M(thin))))

    def test_closed_gate_walks_dry_even_on_a_live_pass(self):
        from unittest import mock
        from automations.obcl_ov_sweep import run as r
        calls = []

        def fake_submit(page, name, *, dry_run):
            calls.append(dry_run)
            return "would submit", name

        class Ctx:
            def __enter__(self):
                return object()

            def __exit__(self, *a):
                return False
        p = sweep.people(_tab())[2]
        ready, writes = [p], []
        with mock.patch("automations.obcl_ov_sweep.owner_submit.submit_one",
                        fake_submit), \
             mock.patch("automations.shared.tableau_patchright."
                        "ownerville_session", lambda **k: Ctx()):
            with mock.patch.object(config, "OWNER_SUBMIT_LIVE", False):
                r._submit(ready, writes, live=True)
        self.assertEqual(calls, [True])        # dry, despite live=True
        self.assertEqual(writes, [])           # nothing ticked
        self.assertEqual(ready, [p])           # still blue


class FailureCaption(unittest.TestCase):
    def test_failed_submit_is_named_in_the_text(self):
        from automations.obcl_ov_sweep import snapshot as sn
        made = [(sn.GROUPS[0], "AT&T", 21, None), (sn.GROUPS[1], "AT&T", 4, None)]
        cap = sn.caption(made, [("Jane Doe", "confirm box would not tick")])
        self.assertIn("❌ 1 need owner submit by hand: Jane Doe", cap)
        self.assertNotIn("confirm box", cap)          # reason -> alerts channel
        told = sn.caption(made, [("Jane Doe", "confirm box would not tick")],
                          alerted=True)
        self.assertIn("❌ 1 need owner submit by hand: Jane Doe "
                      "(Eve & Megan notified)", told)
        self.assertTrue(cap.startswith("OBCL update\n✅ 21/21 owner submitted For At&t\n"
                                       "➡️ 4 New Lucy Owner Submitted"))

    def test_lucy_new_are_counted_in_owner_submitted_too(self):
        from automations.obcl_ov_sweep import snapshot as sn
        def rec(first, last, own):
            r = {c: {"v": "", "bg": None} for c in sn.COLUMNS}
            r["Name"]["v"], r["Last Name"]["v"] = first, last
            r["Owner Submit"]["v"] = own
            return r
        recs = [rec("Ann", "A", "TRUE"), rec("Bo", "B", "TRUE"),
                rec("Cy", "C", "FALSE")]
        groups = dict(sn.split(recs, lucy_new=["Bo B"]))
        self.assertEqual(len(groups[sn.GROUPS[0]]), 2)   # includes Lucy's
        self.assertEqual(len(groups[sn.GROUPS[1]]), 1)   # just Lucy's
        self.assertEqual(len(groups[sn.GROUPS[2]]), 1)

    def test_no_failures_no_extra_line(self):
        from automations.obcl_ov_sweep import snapshot as sn
        self.assertNotIn("❌", sn.caption([(sn.GROUPS[0], "AT&T", 3, None)]))


class OwnerSubmitReview(unittest.TestCase):
    def test_review_in_progress_counts_as_submitted(self):
        c = _all_but_submit()
        c[16] = {"text": " Review in Progress",
                 "html": '<div class="label label-default"><i class="fa fa-check">'}
        self.assertTrue(ov_table.done_columns(VP_HEADS, c)["Owner Submit"])


class Photo(unittest.TestCase):
    def test_green_pill_uploaded_red_or_orange_missing(self):
        self.assertTrue(ov_table.photo_uploaded(
            "Photo", '<span class="badge bg-success"><i class="fa fa-check">'))
        self.assertFalse(ov_table.photo_uploaded(
            "Photo", '<span class="badge bg-danger">'))
        self.assertFalse(ov_table.photo_uploaded(
            "Photo", '<span class="badge bg-warning">'))
        self.assertFalse(ov_table.photo_uploaded("", ""))

    def test_uploaded_photo_ticks_headshot(self):
        c = _marqoun()
        c[12] = {"text": "Photo", "html": '<span class="badge bg-success">'}
        self.assertTrue(ov_table.done_columns(VP_HEADS, c)["Headshot Photo"])


class ReadyForOwnerSubmit(unittest.TestCase):
    def test_megans_row_is_not_ready_background_check_pending(self):
        self.assertFalse(ov_table.ready_for_owner_submit(VP_HEADS, _marqoun()))

    def test_everything_green_is_ready_photo_needs_no_date(self):
        self.assertTrue(ov_table.ready_for_owner_submit(VP_HEADS,
                                                        _all_but_submit()))

    def test_supplement_blank_does_not_block(self):
        c = _all_but_submit()
        c[15] = {"text": "", "html": ""}
        self.assertTrue(ov_table.ready_for_owner_submit(VP_HEADS, c))

    def test_background_check_must_be_passed(self):
        for bad in ({"text": "Pending", "html": ""},
                    {"text": "Failed", "html": ""},                 # no date
                    {"text": "09/21/26", "html": '<i class="text-danger">'},
                    {"text": "", "html": ""}):
            c = _all_but_submit()
            c[4] = bad
            self.assertFalse(ov_table.ready_for_owner_submit(VP_HEADS, c), bad)

    def test_bg_pending_everything_else_done_is_yellow_state(self):
        c = _all_but_submit()
        c[4] = {"text": "Pending", "html": '<span class="badge bg-warning">'}
        self.assertEqual(ov_table.owner_submit_state(VP_HEADS, c), "bg_pending")
        c[5] = {"text": "", "html": ""}          # drug test open too
        self.assertEqual(ov_table.owner_submit_state(VP_HEADS, c), "")

    def test_ready_state(self):
        self.assertEqual(ov_table.owner_submit_state(VP_HEADS,
                                                     _all_but_submit()), "ready")

    def test_missing_header_is_unread(self):
        heads = [h for h in VP_HEADS if h != "Drug Test"]
        self.assertIsNone(ov_table.ready_for_owner_submit(heads,
                                                          _all_but_submit()))


class FullyOnboarded(unittest.TestCase):
    """Da'ryan Stringer, Megan's screenshot 2026-09-21 — the finished shape."""

    def _row(self):
        c = _all_but_submit()
        c[16] = {"text": "\u2713 Approved\n09/21/26\n12:00 AM",
                 "html": '<span class="badge bg-success">'}
        return c

    def test_all_four_columns_done(self):
        # His UID cell still says "Requested": a person is owner-submitted and
        # APPROVED without the number, because the request only goes to AT&T
        # after SaraPlus activation and can take 30 days (uid_request). So the
        # finished shape is every column ticked EXCEPT a UID still outstanding.
        # `config.COLUMNS` is the OBCL TAB's tick columns; `done_columns`
        # answers for everything the View Progress read covers, which since
        # 2026-11-24 includes the three gates that have no column on that tab.
        want = {c: True for c in config.COLUMNS}
        want.update({g: True for g in ov_table.TABLE_COLUMNS
                     if g not in config.COLUMNS})
        want["UID Request"] = ov_table.UID_REQUESTED
        self.assertEqual(ov_table.done_columns(VP_HEADS, self._row()), want)
        for gate in ("Login Created", "Drug Test", "Service"):
            self.assertIs(want[gate], True, gate)

    def test_ready_too_but_run_ticks_green_instead_of_blue(self):
        # ready is True; run.py only paints blue when Owner Submit is NOT
        # being ticked in the same pass.
        self.assertTrue(ov_table.ready_for_owner_submit(VP_HEADS, self._row()))


if __name__ == "__main__":
    unittest.main()


class WhyNotOwnerSubmitted(unittest.TestCase):
    """The sweep has to say what a person is WAITING ON, not just that they
    aren't ready. Before 2026-09-28 the log said "nothing new" and the question
    could only be answered by opening OwnerVille by hand."""

    HEADS = ["Login Created", "Onboarding Documents", "Background Check",
             "Drug Test", "FTC DirecTV Compliance Training",
             "AT&T Protective Advantage Course", "AT&T Broadband Facts",
             "AT&T Protecting CPNI", "AT&T Compliance", "2024 Consent Decree",
             "Upload Documents", "AT&T UID Request", "Service"]
    DONE = {"text": "09/28/26 11:00 AM", "html": ""}
    PHOTO = {"text": "✓ Photo", "html": "text-green"}

    def _cells(self, **over):
        cells = []
        for h in self.HEADS:
            cells.append(dict(self.PHOTO if h == "Upload Documents" else self.DONE))
        for label, val in over.items():
            i = [h.lower().replace(" ", "_").replace("&", "").replace("'", "")
                 for h in self.HEADS]
            for n, h in enumerate(self.HEADS):
                if h.lower().startswith(label.replace("_", " ")):
                    cells[n] = val
        return cells

    def test_nothing_missing_means_ready(self):
        from automations.obcl_ov_sweep import ov_table
        self.assertEqual(
            ov_table.missing_for_owner_submit(self.HEADS, self._cells()), [])

    def test_it_names_the_step_that_is_blocking(self):
        from automations.obcl_ov_sweep import ov_table
        cells = self._cells(drug={"text": "Pending", "html": ""})
        self.assertEqual(
            ov_table.missing_for_owner_submit(self.HEADS, cells), ["drug test"])

    def test_a_step_with_no_obcl_column_still_blocks(self):
        """login created / background check / drug test / service have NO column
        on the tab, which is why an all-TRUE row can be correctly held back."""
        from automations.obcl_ov_sweep import ov_table
        for label, step in (("login", "login created"), ("service", "service"),
                            ("background", "background check")):
            cells = self._cells(**{label: {"text": "", "html": ""}})
            self.assertIn(step,
                          ov_table.missing_for_owner_submit(self.HEADS, cells))

    def test_an_unread_column_is_none_not_an_empty_list(self):
        """None must not read as 'ready' — never paint on a short read."""
        from automations.obcl_ov_sweep import ov_table
        self.assertIsNone(
            ov_table.missing_for_owner_submit(self.HEADS[:4], self._cells()[:4]))


class UnTickingStaleBoxes(unittest.TestCase):
    """Ticking a box that was already true costs nothing. Clearing one erases
    somebody's work, so stale_ticks is deliberately much more cautious than
    `earned`. Megan 2026-09-28: "you can uncheck if it's not true"."""

    def _person(self, ticked, cols=None):
        from automations.obcl_ov_sweep.sweep import Person
        cols = cols or {c: i + 5 for i, c in enumerate(config.COLUMNS)}
        return Person(first="Ammi", last="Rojas", row=9, cols=cols,
                      ticked=dict(ticked))

    def test_it_clears_a_box_ownerville_says_is_not_done(self):
        """The Ammi Rojas case: UID Request TRUE on the tab, never granted in
        OwnerVille, so she sat unsubmitted with a fully green row."""
        p = self._person({"UID Request": True})
        self.assertEqual(sweep.stale_ticks(p, {"UID Request": False}),
                         ["UID Request"])

    def test_an_unread_column_never_unticks(self):
        """done_columns answers None when the header was not read. None is not
        evidence of anything."""
        p = self._person({"UID Request": True})
        self.assertEqual(sweep.stale_ticks(p, {"UID Request": None}), [])

    def test_a_box_ownerville_agrees_with_is_left_alone(self):
        p = self._person({"UID Request": True})
        self.assertEqual(sweep.stale_ticks(p, {"UID Request": True}), [])

    def test_an_untickedbox_is_not_an_untick(self):
        p = self._person({"UID Request": False})
        self.assertEqual(sweep.stale_ticks(p, {"UID Request": False}), [])

    def test_owner_submit_is_never_cleared(self):
        """Un-ticking it puts the person back in the submit queue, and that
        attestation cannot be withdrawn."""
        p = self._person({"Owner Submit": True})
        self.assertEqual(sweep.stale_ticks(p, {"Owner Submit": False}), [])
        self.assertIn("Owner Submit", config.NEVER_UNTICK)

    def test_headshot_photo_is_clearable(self):
        """Megan 2026-09-28: "Yes, headshots included". It is the one clearable
        column with a SECOND writer (the Headshot Bot, every 5 min), so a box it
        ticks without the upload landing in OwnerVille will FLIP on a 5-minute
        cycle. That is a real disagreement to look at, not a reason to skip the
        column -- see config.NEVER_UNTICK."""
        p = self._person({"Headshot Photo": True})
        self.assertEqual(sweep.stale_ticks(p, {"Headshot Photo": False}),
                         ["Headshot Photo"])
        self.assertNotIn("Headshot Photo", config.NEVER_UNTICK)

    def test_owner_submit_is_the_only_thing_never_cleared(self):
        self.assertEqual(config.NEVER_UNTICK, ("Owner Submit",))

    def test_a_column_not_on_this_chart_is_skipped(self):
        p = self._person({"UID Request": True}, cols={"Digi Docs": 5})
        self.assertEqual(sweep.stale_ticks(p, {"UID Request": False}), [])

    def test_un_ticking_is_live(self):
        """Gated while it was built, live from 2026-10-05 (Megan: "flip the
        untick gate on"). Owner Submit stays out of it whatever this says."""
        self.assertTrue(config.UNTICK_STALE_LIVE)
        self.assertEqual(config.NEVER_UNTICK, ("Owner Submit",))


class SearchBudgetTest(unittest.TestCase):
    """2026-10-24: 57 people OwnerVille didn't have yet were searched every
    hour (33 min on the one session) and knocks_intraday timed out behind it.
    A capped run must hand the next run the people it didn't reach."""

    def test_never_searched_first_then_oldest(self):
        from types import SimpleNamespace as P
        from automations.obcl_ov_sweep.run import search_order
        people = [P(name="Old"), P(name="New"), P(name="Older")]
        last = {"Old": "2026-10-24T15:00:00", "Older": "2026-10-24T14:00:00"}
        self.assertEqual([p.name for p in search_order(people, last)],
                         ["New", "Older", "Old"])

    def test_budget_frees_the_session_well_inside_knocks_wait(self):
        # knocks_intraday waits 30 min for the session; one more ~35s miss
        # can land after the budget check.
        self.assertLessEqual(config.SEARCH_BUDGET_S + 60, 15 * 60)


class CharterClassrooms(unittest.TestCase):
    """Megan, 2026-11-30: Tiffani/MJ/Bas are Charter THAT WEEK; JD is AT&T;
    "this should only apply for this week"."""

    HEAD_C = HEAD[:5] + ["Classroom"] + HEAD[5:]

    def setUp(self):
        old = dict(config.CHARTER_CLASSROOMS)
        config.CHARTER_CLASSROOMS.clear()
        config.CHARTER_CLASSROOMS["2026-11-30"] = ("Tiffani", "MJ", "Bas")
        self.addCleanup(lambda: (config.CHARTER_CLASSROOMS.clear(),
                                 config.CHARTER_CLASSROOMS.update(old)))

    def _row(self, room, first="Cara"):
        r = _row(first, "New", fs="Showed Up To CR")
        return r[:5] + [room] + r[5:]

    def _cara(self, room, date="11/30/2026"):
        return sweep.people([[date], self.HEAD_C, self._row(room)])[0]

    def test_listed_classroom_is_charter_case_insensitive(self):
        self.assertTrue(self._cara("bas ").charter)
        self.assertFalse(self._cara("JD").charter)

    def test_same_room_next_week_is_att(self):
        self.assertFalse(self._cara("Bas", date="12/7/2026").charter)

    def test_carried_chart_keeps_its_own_week(self):
        # Next week's tab carrying this week's chart above its own.
        values = [["11/30/2026"], self.HEAD_C, self._row("Bas", "Old"), [],
                  ["12/7/2026"], self.HEAD_C, self._row("Bas", "New")]
        got = {p.first: p.charter for p in sweep.people(values)}
        self.assertEqual(got, {"Old": True, "New": False})

    def test_unreadable_chart_date_is_never_charter(self):
        self.assertFalse(config.is_charter(None, "Bas"))

    def test_charter_never_ticks_quizzes_uid_or_owner_submit(self):
        # Nor Digi Docs: on a Charter row that box is Charter's 4B (the OBCL's
        # merged "Digi Doc / 4 B", 2026-11-30), ticked by the Charter pass.
        p = self._cara("MJ")
        self.assertEqual(sorted(sweep.earned(p, ALL_DONE)), [])
        self.assertNotIn("Owner Submit", p.open_columns)
        self.assertNotIn("Digi Docs", p.open_columns)

    def test_charter_never_unticks_its_skipped_columns(self):
        p = self._cara("MJ")
        p.ticked.update({"Onboarding Quizzes": True, "UID Request": True})
        stale = sweep.stale_ticks(p, {c: False for c in config.COLUMNS})
        self.assertNotIn("Onboarding Quizzes", stale)
        self.assertNotIn("UID Request", stale)

    def test_charter_paints_grey_and_leaves_owner_submit_alone(self):
        p = self._cara("Tiffani")
        plan = {c: col for _, c, col in sweep.paint_plan([p], ready_rows=[p.row])}
        self.assertIs(plan["Onboarding Quizzes"], config.NOT_APPLICABLE_GREY)
        self.assertIs(plan["UID Request"], config.NOT_APPLICABLE_GREY)
        self.assertNotIn("Owner Submit", plan)       # not blue, even if "ready"
        self.assertNotIn("Digi Docs", plan)          # unsigned: colour kept

    def test_hand_tick_on_charter_row_stays_green(self):
        p = self._cara("Bas")
        p.ticked["Onboarding Quizzes"] = True
        plan = {c: col for _, c, col in sweep.paint_plan([p])}
        self.assertIs(plan["Onboarding Quizzes"], config.DONE_GREEN)

    def test_att_classroom_unchanged(self):
        p = self._cara("JD")
        plan = {c: col for _, c, col in sweep.paint_plan([p])}
        self.assertIs(plan["Onboarding Quizzes"], config.NOT_FOUND_RED)
        self.assertIn("Owner Submit", p.open_columns)


class CampaignColumn(unittest.TestCase):
    """Megan, 2026-11-30: read the Campaign column, not the hand-kept
    classroom list -- so nobody has to tell the sweep each week."""

    HEAD_CC = HEAD[:5] + ["Classroom", "Campaign"] + HEAD[5:]

    def setUp(self):
        old = dict(config.CHARTER_CLASSROOMS)
        config.CHARTER_CLASSROOMS.clear()
        config.CHARTER_CLASSROOMS["2026-11-30"] = ("Bas",)
        self.addCleanup(lambda: (config.CHARTER_CLASSROOMS.clear(),
                                 config.CHARTER_CLASSROOMS.update(old)))

    def _p(self, room, campaign, date="12/7/2026"):
        r = _row("Cara", "New", fs="Showed Up To CR")
        return sweep.people([[date], self.HEAD_CC,
                             r[:5] + [room, campaign] + r[5:]])[0]

    def test_spectrum_in_the_column_is_charter_any_week_any_room(self):
        self.assertTrue(self._p("JD", "Spectrum").charter)
        self.assertTrue(self._p("", " spectrum ").charter)

    def test_att_in_the_column_beats_the_classroom_list(self):
        self.assertFalse(self._p("Bas", "AT&T", date="11/30/2026").charter)

    def test_blank_campaign_falls_back_to_the_list(self):
        self.assertTrue(self._p("Bas", "", date="11/30/2026").charter)
        self.assertFalse(self._p("Bas", "", date="12/7/2026").charter)

    def test_spectrum_row_never_ticks_quizzes_uid_or_owner_submit(self):
        p = self._p("JD", "Spectrum")
        self.assertEqual(sorted(sweep.earned(p, ALL_DONE)), [])
        self.assertNotIn("Owner Submit", p.open_columns)

    def test_spectrum_digi_doc_is_never_unticked_off_the_att_read(self):
        # The merged Digi Doc / 4 B box on a Spectrum row says Charter's 4B is
        # signed; RES-AT&T's Onboarding Documents saying otherwise must not
        # clear it.
        p = self._p("JD", "Spectrum")
        p.ticked["Digi Docs"] = True
        stale = sweep.stale_ticks(p, {c: False for c in config.COLUMNS})
        self.assertNotIn("Digi Docs", stale)


class OvBgStatus(unittest.TestCase):
    """The OBCL's "OV BG Status" column (Megan 2026-12-01), right of BG."""
    HEAD_OV = HEAD[:7] + ["BG Status", "OV BG Status"] + HEAD[7:]

    def _tab(self, ov_ann="", ov_ben="Pending"):
        def r(first, last, ov):
            row = _row(first, last)
            return row[:7] + ["Passed", ov] + row[7:]
        return [["11/30/2026"], self.HEAD_OV,
                r("Ann", "Same", ov_ann), r("Ben", "Moved", ov_ben),
                r("Cy", "Unread", "")]

    def test_the_column_is_found_by_label(self):
        p = sweep.people(self._tab(ov_ben="Pending"))[1]
        self.assertEqual(p.ov_bg_col, 9)
        self.assertEqual(p.ov_bg, "Pending")
        # never a checkbox column: the sweep neither ticks nor unticks it
        self.assertNotIn(config.OV_BG_COL, p.cols)

    def test_only_cells_that_changed_are_written(self):
        everyone = sweep.people(self._tab(ov_ann="Passed", ov_ben="Pending"))
        key = lambda p: p.name
        said = {"Ann Same": "Passed", "Ben Moved": "Passed"}
        ups = sweep.ov_bg_updates(everyone, said, key)
        self.assertEqual([(p.name, w) for p, w in ups], [("Ben Moved", "Passed")])

    def test_somebody_nobody_read_keeps_their_cell(self):
        everyone = sweep.people(self._tab())
        ups = sweep.ov_bg_updates(everyone, {}, lambda p: p.name)
        self.assertEqual(ups, [])

    def test_owner_submitted_is_passed_read_or_not(self):
        """Megan 2026-12-01: can't be Pending once owner submitted. Old weeks'
        reps are off OwnerVille's roster, so the sheet's own submit decides."""
        tab = self._tab(ov_ann="NA", ov_ben="Pending")
        tab[2][6] = "Owner submitted"          # Ann: Final Status
        tab[3][-1] = "TRUE"                    # Ben: Owner Submit box
        tab[4][6] = "Sara+ Received"           # Cy: past owner submit
        everyone = sweep.people(tab)
        ups = sweep.ov_bg_updates(everyone, {"Ben Moved": "Pending"},
                                  lambda p: p.name)
        self.assertEqual(sorted((p.name, w) for p, w in ups),
                         [("Ann Same", "Passed"), ("Ben Moved", "Passed"),
                          ("Cy Unread", "Passed")])

    def test_a_chart_without_the_column_is_left_alone(self):
        everyone = sweep.people(_tab())
        self.assertTrue(all(p.ov_bg_col == 0 for p in everyone))
        ups = sweep.ov_bg_updates(everyone, {"Cara New": "Passed"},
                                  lambda p: p.name)
        self.assertEqual(ups, [])

    def test_bg_status_is_still_sterlings_column(self):
        p = sweep.people(self._tab(ov_ann="NA"))[0]
        self.assertEqual(p.bg_status, "Passed")
