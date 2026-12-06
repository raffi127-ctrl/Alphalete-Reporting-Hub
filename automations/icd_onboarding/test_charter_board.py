"""Charter's own boxes, its BG word and its send-back, on the ECO board.

Every one of these is a way a Spectrum rep could be read off the WRONG
programme and quietly reported as behind -- which is the whole failure this
closes: RES-AT&T holds Charter reps too (Digi Docs adds them), so the old
single read FOUND them and judged them on AT&T's checklist.
"""
import unittest

from automations.icd_onboarding import board as B
from automations.icd_onboarding import fillers as F
from automations.obcl_ov_sweep import config as OVC
from automations.obcl_ov_sweep import ov_table as T
from automations.shared import campaign as CAMP


def cells(**by_header):
    """(headers, cells) for one View Progress row."""
    heads = list(by_header)
    out = []
    for h in heads:
        v = by_header[h]
        out.append(v if isinstance(v, dict) else {"text": v, "html": ""})
    return heads, out


GREEN = {"text": "11/30/2026", "html": "<i class='fa-check'></i>"}
PILLS = ("<div class='label label-success'>Photo</div>"
         "<div class='label label-success'>Government ID</div>"
         "<div class='label label-danger'>Privacy Notice</div>")


class CharterAnswersForItsOwnColumns(unittest.TestCase):
    def test_every_charter_step_has_a_read(self):
        for step in B.CHARTER_STEPS:
            self.assertIn(step, T.CHARTER_TABLE_COLUMNS, step)

    def test_the_map_is_charters_own_boxes_not_a_second_copy(self):
        # Two lists of the same eight boxes drift the first time Charter
        # renames one, so the map is built FROM the sweep's.
        for label, how in OVC.CHARTER_BOXES.items():
            self.assertEqual(T.CHARTER_TABLE_COLUMNS[label], how, label)

    def test_digi_docs_is_charters_4b_never_atandts_documents(self):
        self.assertEqual(T.CHARTER_TABLE_COLUMNS["Digi Docs"],
                         ("col", "4b compliance"))
        self.assertEqual(T.TABLE_COLUMNS["Digi Docs"],
                         ("onboarding documents",))

    def test_atandt_only_steps_have_no_charter_read(self):
        for step in CAMP.NA_STEPS:
            self.assertNotIn(step, T.CHARTER_TABLE_COLUMNS, step)

    def test_a_column_charter_has_not_got_reads_none_not_false(self):
        # The safety of the whole pass: None leaves the cell alone, False
        # would say "not done" about a question nobody asked.
        heads, cs = cells(**{"Owner Submit": ""})
        got = T.charter_done_columns(heads, cs)
        self.assertIsNone(got["Phone Verify"])
        self.assertIsNone(got["Digi Docs"])
        self.assertIsNone(got["ID Uploaded"])

    def test_a_green_column_and_a_green_pill_both_tick(self):
        heads, cs = cells(**{"4B Compliance": GREEN,
                             "Phone Verify": GREEN,
                             "Upload Documents": {"text": "Photo",
                                                  "html": PILLS}})
        got = T.charter_done_columns(heads, cs)
        self.assertIs(got["Digi Docs"], True)
        self.assertIs(got["Phone Verify"], True)
        self.assertIs(got["ID Uploaded"], True)
        self.assertIs(got["Privacy Notice Signed"], False)   # red pill

    def test_the_gates_charter_has_no_table_for_are_left_alone(self):
        # Login Created / Drug Test / Service are AT&T's. They must not be
        # named in Charter's map at all, or a Spectrum row would read them as
        # outstanding for ever.
        for gate in B.OV_GATES:
            self.assertNotIn(gate, T.CHARTER_TABLE_COLUMNS, gate)


class CharterSGreenCheckIsOnlyStarted(unittest.TestCase):
    """Megan, 2026-12-01: "Ownerville will not pass if there's no Sterling
    report". Charter's BG cell goes green when the check is STARTED."""

    def test_green_with_no_report_uploaded_is_pending(self):
        heads, cs = cells(**{"Background Check": GREEN,
                             "Upload Documents": {"text": "Photo",
                                                  "html": PILLS}})
        self.assertEqual(
            T.bg_status_text(heads, cs, charter=True), "Taken - Pending")

    def test_green_with_the_report_in_is_passed(self):
        up = PILLS + "<div class='label label-success'>Background Check</div>"
        heads, cs = cells(**{"Background Check": GREEN,
                             "Upload Documents": {"text": "Photo", "html": up}})
        self.assertEqual(T.bg_status_text(heads, cs, charter=True), "Passed")

    def test_on_atandt_the_same_row_is_passed(self):
        heads, cs = cells(**{"Background Check": GREEN})
        self.assertEqual(T.bg_status_text(heads, cs), "Passed")
        # ...and the charter read of that same row says Pending, because the
        # report pill is not there at all.
        self.assertEqual(
            T.bg_status_text(heads, cs, charter=True), "Taken - Pending")

    def test_pending_and_unreadable_are_unchanged_either_way(self):
        heads, cs = cells(**{"Background Check": "Pending"})
        for charter in (False, True):
            self.assertEqual(
                T.bg_status_text(heads, cs, charter=charter), "Taken - Pending")
        heads, cs = cells(**{"Name": "Ana"})
        self.assertEqual(T.bg_status_text(heads, cs, charter=True), "")


class TheSendBack(unittest.TestCase):
    def test_a_rejected_cell_carries_charters_words(self):
        heads, cs = cells(**{"Owner Submit": {
            "text": "Rejected - needs a clearer ID",
            "html": "<span class='label label-danger'>Rejected</span>"}})
        self.assertEqual(T.sent_back_note(heads, cs),
                         "Rejected - needs a clearer ID")

    def test_a_row_in_review_or_never_submitted_says_nothing(self):
        for text, html in (("Review in Progress", ""), ("", ""),
                           ("Approved", "")):
            heads, cs = cells(**{"Owner Submit": {"text": text, "html": html}})
            self.assertEqual(T.sent_back_note(heads, cs), "", text)

    def test_an_unreadable_table_says_nothing(self):
        heads, cs = cells(**{"Name": "Ana"})
        self.assertEqual(T.sent_back_note(heads, cs), "")

    def test_a_rejected_row_is_never_ticked_as_submitted(self):
        heads, cs = cells(**{"Owner Submit": {
            "text": "Rejected", "html": "<span class='label label-danger'>x</span>"}})
        self.assertIs(T.charter_done_columns(heads, cs)["Owner Submit"], False)

    def test_the_note_goes_in_owner_submit_as_an_ask(self):
        # The board has NO Final Status column and is not getting one (Megan,
        # 2026-11-08). An ask is the right shape: it blocks that step, a later
        # note replaces it, and the real date writes over it.
        cell = B.ASK_PREFIX + CAMP.SENT_BACK_PREFIX + "needs a clearer ID"
        self.assertNotIn("Final Status", B.COLUMNS)
        self.assertTrue(B.is_ask(cell))
        self.assertFalse(B.answered(cell))
        # ...and `plan` writes the real date straight over it.
        rows = [{"Name": "Ana", "Last Name": "Ruiz", "Owner Submit": cell}]
        got = F.plan(rows, "ownerville", {"Ana Ruiz": {"Owner Submit": True}})
        self.assertIn("Ana Ruiz", got["Owner Submit"])

    def test_any_OTHER_ask_still_does_not_replace_an_ask(self):
        # The general rule is untouched -- only a send-back replaces a
        # send-back (`fillers._is_send_back`).
        rows = [{"Name": "Ana", "Last Name": "Ruiz",
                 "Owner Submit": B.ASK_PREFIX + "approve the surname"}]
        got = F.plan(rows, "ownerville",
                     {"Ana Ruiz": {"Owner Submit": B.ASK_PREFIX + "other"}})
        self.assertEqual(got, {})

    def test_an_identical_note_is_not_rewritten_every_pass(self):
        same = B.ASK_PREFIX + CAMP.SENT_BACK_PREFIX + "needs an ID"
        rows = [{"Name": "Ana", "Last Name": "Ruiz", "Owner Submit": same}]
        got = F.plan(rows, "ownerville", {"Ana Ruiz": {"Owner Submit": same}})
        self.assertEqual(got, {})

    def test_a_later_note_replaces_an_earlier_one(self):
        first = B.ASK_PREFIX + CAMP.SENT_BACK_PREFIX + "needs an ID"
        second = B.ASK_PREFIX + CAMP.SENT_BACK_PREFIX + "needs the privacy form"
        rows = [{"Name": "Ana", "Last Name": "Ruiz", "Owner Submit": first}]
        got = F.plan(rows, "ownerville", {"Ana Ruiz": {"Owner Submit": second}})
        self.assertEqual(got["Owner Submit"]["Ana Ruiz"], second)


class TheBoardCountsEachCampaignsOwnList(unittest.TestCase):
    def test_an_att_rep_owes_none_of_charters_boxes(self):
        row = {"Campaign": "AT&T"}
        for box in B.CHARTER_STEPS:
            self.assertNotIn(box, B.remaining(row), box)
        self.assertEqual(len(B.steps_for(row)), 10)

    def test_a_spectrum_rep_owes_charters_boxes_and_not_atandts(self):
        row = {"Campaign": "Spectrum"}
        left = B.remaining(row)
        for box in B.CHARTER_STEPS:
            self.assertIn(box, left, box)
        for step in CAMP.NA_STEPS:
            self.assertNotIn(step, left, step)

    def test_a_blank_campaign_is_exactly_what_it_always_was(self):
        self.assertEqual(B.steps_for({}), B.steps_for({"Campaign": "AT&T"}))
        self.assertEqual(len(B.steps_for({})), 10)

    def test_the_printed_sheet_says_NA_rather_than_leaving_a_box_to_tick(self):
        att = B.sheets([{"Name": "Bo", "Last Name": "P", "Campaign": "AT&T",
                         "Classroom": "JD"}])[0]["people"][0]
        for box in B.CHARTER_STEPS:
            self.assertEqual(att["steps"][box], CAMP.NA, box)
        spec = B.sheets([{"Name": "Ana", "Last Name": "R",
                          "Campaign": "Spectrum",
                          "Classroom": "Bas"}])[0]["people"][0]
        for step in CAMP.NA_STEPS:
            self.assertEqual(spec["steps"][step], CAMP.NA, step)
        # Every step still has a key, so a mixed classroom stays a grid.
        self.assertEqual(sorted(att["steps"]), sorted(B.STEPS))
        self.assertEqual(sorted(spec["steps"]), sorted(B.STEPS))

    def test_a_hand_tick_on_a_step_that_does_not_apply_is_left_as_it_is(self):
        row = {"Name": "Bo", "Last Name": "P", "Campaign": "AT&T",
               "Classroom": "JD", "Phone Verify": "11/30"}
        got = B.sheets([row])[0]["people"][0]
        self.assertEqual(got["steps"]["Phone Verify"], "11/30")


class TheOwnervilleSourceMayWriteThem(unittest.TestCase):
    def test_charters_boxes_belong_to_the_ownerville_source(self):
        allowed = set(F.columns_for("ownerville"))
        for box in B.CHARTER_STEPS:
            self.assertIn(box, allowed, box)

    def test_no_other_source_claims_them(self):
        for name, cols in F.SOURCES.items():
            if name == "ownerville":
                continue
            for box in B.CHARTER_STEPS:
                self.assertNotIn(box, cols, "%s claims %s" % (name, box))

    def test_they_are_machine_written_and_not_a_persons(self):
        for box in B.CHARTER_STEPS:
            self.assertIn(box, B.TICKS, box)
            self.assertNotIn(box, B.BY_HAND, box)
            self.assertIn(box, B.COLUMNS, box)


class TheReadIsTwoPassesOneCampaignEach(unittest.TestCase):
    """Read off the SOURCE, the way `test_run` and `test_ov_misses` already
    check this function: it opens a browser, so the shape is pinned here and
    the behaviour is proved by the pieces it calls (above)."""

    def src(self):
        import inspect
        from automations.icd_onboarding import eco_steps as ES
        return inspect.getsource(ES.from_ownerville)

    def test_each_campaign_gets_its_own_pass(self):
        src = self.src()
        self.assertIn("def _pass(", src)
        self.assertIn("_pass(programme,", src)
        self.assertIn("_pass(charter,", src)

    def test_the_charter_pass_judges_on_charters_columns(self):
        src = self.src()
        self.assertIn("charter_done_columns", src)
        self.assertIn("done_columns(heads, cells)", src)
        self.assertIn("charter=charter", src)

    def test_a_spectrum_row_is_not_in_the_att_pass(self):
        # The bug this closes: RES-AT&T holds Charter reps too, so the single
        # read FOUND them and judged them on AT&T's checklist.
        src = self.src()
        self.assertIn("B.is_spectrum(r) is True", src)
        self.assertIn("(spectrum if B.is_spectrum(r) is True else att)", src)

    def test_an_office_with_no_spectrum_row_pays_nothing(self):
        self.assertIn("if spectrum and charter:", self.src())

    def test_the_att_pass_does_not_wait_on_charters_columns(self):
        # Handing it the whole ownerville list would make every AT&T row look
        # unfinished for ever, and the "don't search for people with nothing
        # left to learn" saving would silently stop working.
        src = self.src()
        self.assertIn("if c not in B.CHARTER_STEPS", src)

    def test_a_spectrum_row_is_left_alone_when_no_charter_campaign_is_set(self):
        src = self.src()
        self.assertIn("no CHARTER_CAMPAIGN set", src)

    def test_a_pass_answers_only_for_the_people_it_asked_about(self):
        # `read_table` returns the WHOLE roster, and a verdict used to land on
        # any board row whose name matched. Charter's roster holds people whose
        # own Campaign cell says AT&T, and on 2026-12-05 two of them got
        # Charter's seven boxes written onto an AT&T row.
        #
        # Since 2026-12-06 this is the SHAPE of the loop, not a filter inside
        # it: the verdict loop walks `paired`, which is built from `wanted`,
        # so a row nobody asked about cannot reach a verdict. Pinned that way
        # round because a filter can be removed and still look right.
        src = self.src()
        self.assertIn("for name, ov_name in paired.items():", src)
        self.assertIn("_pair_ov(wanted, reps", src)
        self.assertNotIn("for name, cells in reps.items():", src)

    def test_the_verdict_is_filed_under_the_boards_own_spelling(self):
        # `fillers.plan` pairs a verdict to a row by the folded BOARD name, so
        # a verdict keyed by OwnerVille's spelling is dropped at the write even
        # when the read found the person.
        src = self.src()
        self.assertIn("for name, ov_name in paired.items():", src)
        self.assertIn("cells = reps[ov_name]", src)
        self.assertIn("verdicts[name] = v", src)

    def test_the_campaign_it_reads_is_charters_own(self):
        self.assertEqual(OVC.CHARTER_CAMPAIGN,
                         "Charter Communications D2D - SCI")


if __name__ == "__main__":
    unittest.main()
