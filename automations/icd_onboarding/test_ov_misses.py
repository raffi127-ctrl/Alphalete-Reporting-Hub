"""Not asking OwnerVille the same question every hour.

Measured on Lucy 3, 2026-11-19: `ownerville` took 10m19s of a 19m19s run,
because 21 of this week's 29 people are not in OwnerVille at all and each
search costs ~27 seconds. The budget then ran out with 10 names never asked
about -- so the wasted time was also crowding out the searches that might
have found somebody.

    python -m unittest automations.icd_onboarding.test_ov_misses
"""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path


# The body lives in `eco_steps` since 2026-11-24 so it can run on the
# office's own computer; `R.from_ownerville` is a delegate. Read the
# real body, or this passes on a two-line delegation.
def _ES():
    from automations.icd_onboarding import eco_steps
    return eco_steps


from automations.icd_onboarding import ov_misses as M

WEEK = dt.date(2026, 11, 15)
PEOPLE = ["Jade Starkes", "Angel Cruz", "Penina Heather-Leao"]


class RememberingWhoIsNotThere(unittest.TestCase):

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self._path = M.PATH
        M.PATH = Path(self.dir.name) / "ov_misses.json"
        self.addCleanup(lambda: setattr(M, "PATH", self._path))

    def test_a_name_nobody_has_asked_about_is_always_searched(self):
        self.assertEqual(M.fresh("raf", WEEK, PEOPLE), PEOPLE)

    def test_a_name_just_missed_is_not_asked_again(self):
        M.remember("raf", WEEK, PEOPLE)
        self.assertEqual(M.fresh("raf", WEEK, PEOPLE), [])

    def test_it_is_asked_again_once_the_miss_goes_stale(self):
        # The point of the cooldown: somebody added at 2pm still gets picked
        # up the same day.
        M.remember("raf", WEEK, PEOPLE)
        later = dt.datetime.now() + dt.timedelta(minutes=M.COOLDOWN_MIN + 1)
        self.assertEqual(M.fresh("raf", WEEK, PEOPLE, now=later), PEOPLE)

    def test_the_cooldown_is_longer_than_the_gap_between_runs(self):
        # Hourly today, every 15 minutes next. A cooldown shorter than the
        # tick saves nothing at all.
        self.assertGreaterEqual(M.COOLDOWN_MIN, 60)

    def test_somebody_who_turns_up_stops_being_treated_as_absent(self):
        M.remember("raf", WEEK, PEOPLE)
        M.forget("raf", WEEK, ["Angel Cruz"])
        self.assertEqual(M.fresh("raf", WEEK, PEOPLE), ["Angel Cruz"])

    def test_one_office_does_not_answer_for_another(self):
        M.remember("raf", WEEK, PEOPLE)
        self.assertEqual(M.fresh("cyrus", WEEK, PEOPLE), PEOPLE)

    def test_a_new_week_is_a_new_question(self):
        M.remember("raf", WEEK, PEOPLE)
        nextweek = WEEK + dt.timedelta(days=7)
        self.assertEqual(M.fresh("raf", nextweek, PEOPLE), PEOPLE)

    def test_the_same_person_spelled_differently_is_the_same_person(self):
        M.remember("raf", WEEK, ["Angel Cruz"])
        self.assertEqual(M.fresh("raf", WEEK, ["  ANGEL   cruz "]), [])

    def test_an_unreadable_cache_asks_rather_than_skips(self):
        M.PATH.parent.mkdir(parents=True, exist_ok=True)
        M.PATH.write_text("{not json", encoding="utf-8")
        self.assertEqual(M.fresh("raf", WEEK, PEOPLE), PEOPLE)

    def test_an_unreadable_timestamp_asks_rather_than_skips(self):
        M.PATH.parent.mkdir(parents=True, exist_ok=True)
        M.PATH.write_text(json.dumps(
            {M._key("raf", WEEK, "Angel Cruz"): "whenever"}), encoding="utf-8")
        self.assertEqual(M.fresh("raf", WEEK, ["Angel Cruz"]), ["Angel Cruz"])

    def test_a_cache_it_cannot_write_never_fails_the_run(self):
        M.PATH = Path("/no/such/place/ov_misses.json")
        self.assertEqual(M.remember("raf", WEEK, PEOPLE), len(PEOPLE))


class WhatTheRunDoesWithIt(unittest.TestCase):

    def test_only_names_actually_searched_are_remembered(self):
        # A name the budget never reached has NOT been answered. Recording it
        # would stop it being asked next run either -- the same starvation,
        # made permanent.
        import inspect
        from automations.icd_onboarding import run as R
        src = inspect.getsource(_ES().from_ownerville)
        self.assertIn("asked = ask[:got]", src)

    def test_a_remembered_miss_never_ticks_anything(self):
        import inspect
        from automations.icd_onboarding import run as R
        src = inspect.getsource(_ES().from_ownerville)
        self.assertIn("not ticked", src)


class ACompleteReadIsNotACompleteRoster(unittest.TestCase):
    """The search must run on a COMPLETE read too.

    `complete` means every ROW the table claims was read. It says nothing
    about whether a name we hold folds to one of those rows -- and the bulk
    read matches by exact folded name while `lookup_person` probes the
    surname, a four-letter prefix and the first name through OwnerVille's
    own search. Gating the search on `not complete` reported 14 of Raf's 31
    Spectrum reps as "not in the Charter roster" without ever looking one of
    them up (2026-12-06).
    """

    def _src(self):
        import inspect
        return inspect.getsource(_ES().from_ownerville)

    def test_the_search_is_not_gated_on_an_incomplete_read(self):
        src = self._src()
        self.assertNotIn("if missing and complete:", src)
        self.assertNotIn("if missing and not complete:", src)
        # ...and it still searches.
        self.assertIn("ov_table.lookup_person(page, name, heads, reps)", src)

    def test_it_no_longer_claims_a_complete_read_cannot_be_searched(self):
        # The old line asserted the inference outright, which is how it
        # survived review: "read was complete, so the search cannot find them".
        self.assertNotIn("the search cannot find them", self._src())

    def test_a_miss_is_reported_as_a_non_match_not_an_absence(self):
        # Until the search has run, "not in the roster" is a conclusion we
        # have not earned -- it is a name that did not match.
        src = self._src()
        self.assertIn("did not match", src)

    def test_the_budget_and_the_cooldown_still_guard_the_search(self):
        # Searching every unmatched name is ~27s each, so widening WHEN it
        # runs must not widen how much it may spend.
        src = self._src()
        self.assertIn("OVM.fresh(office_key, week_start, missing)", src)
        self.assertIn("if time.monotonic() - t0 >= budget:", src)


class PairingTheBoardToOwnerville(unittest.TestCase):
    """`_pair_ov`: the matcher that decides a board row IS an OwnerVille row.

    It used to be an exact fold on both sides -- the reason a search could
    find somebody and the answer be discarded one line later, and the reason
    14 of Raf's 31 Spectrum reps were called "not in the Charter roster" on
    2026-12-06 while the sweep, reading the same table through namematch, had
    all seven of their Charter boxes TRUE.
    """

    def pair(self, wanted, ov_names, log=None):
        from automations.icd_onboarding import eco_steps as E
        return E._pair_ov(wanted, {n: [] for n in ov_names}, log=log)

    def test_an_exact_name_pairs(self):
        self.assertEqual(self.pair(["Justin Garcia"], ["Justin Garcia"]),
                         {"Justin Garcia": "Justin Garcia"})

    def test_a_middle_initial_on_the_board_still_pairs(self):
        # The exact fold made justinagarcia and justingarcia two people.
        self.assertEqual(self.pair(["Justin A Garcia"], ["Justin Garcia"]),
                         {"Justin A Garcia": "Justin Garcia"})

    def test_an_accent_or_an_apostrophe_is_not_a_different_person(self):
        self.assertEqual(self.pair(["Jose Quinones"], ["Jose Quiñones"]),
                         {"Jose Quinones": "Jose Quiñones"})
        self.assertEqual(self.pair(["Lederius Arnold"], ["Le'derius Arnold"]),
                         {"Lederius Arnold": "Le'derius Arnold"})

    def test_a_near_miss_first_name_pairs_when_the_surname_is_unique(self):
        self.assertEqual(self.pair(["Courtney Smith"], ["Cortney Smith"]),
                         {"Courtney Smith": "Cortney Smith"})

    def test_two_people_sharing_a_surname_refuse(self):
        # The Julian/Juliet case: whichever is right, ticking both is wrong.
        self.assertEqual(
            self.pair(["Julian Rodriguez"],
                      ["Juliet Rodriguez", "Julio Rodriguez"]),
            {})

    def test_a_nickname_is_not_paired(self):
        # Deliberate: Billy/William belongs in the ICD Aliases sheet, which is
        # a fact somebody asserted, not a resemblance a ratio measured.
        self.assertEqual(self.pair(["Billy Osei"], ["William Osei"]), {})

    def test_somebody_genuinely_absent_is_still_absent(self):
        self.assertEqual(self.pair(["Dana Whitfield"], ["Justin Garcia"]), {})

    def test_two_board_rows_claiming_one_ov_row_refuse_and_say_so(self):
        said = []
        got = self.pair(["Justin Garcia", "Justin A Garcia"],
                        ["Justin Garcia"], log=said.append)
        self.assertEqual(got, {})
        self.assertTrue(any("both match this one OwnerVille row" in s
                            for s in said), said)

    def test_the_key_is_the_boards_spelling(self):
        # `fillers.plan` looks a verdict up by the folded BOARD name, so the
        # key has to be the board's -- not OwnerVille's.
        got = self.pair(["Justin A Garcia"], ["Justin Garcia"])
        self.assertEqual(list(got), ["Justin A Garcia"])

    def test_a_suffix_does_not_make_a_second_person(self):
        self.assertEqual(self.pair(["Donnell Allen Jr"], ["Donnell Allen"]),
                         {"Donnell Allen Jr": "Donnell Allen"})

    def test_a_compound_surname_pairs(self):
        # Measured on Raf's board 2026-12-06: the board carries the short form
        # and OwnerVille the full one.
        self.assertEqual(
            self.pair(["Rayner Ramirez"], ["Rayner Ramirez Delgado"]),
            {"Rayner Ramirez": "Rayner Ramirez Delgado"})

    def test_a_near_but_refused_name_is_named_not_counted_as_absent(self):
        # Katie Harvey / Katelin Harvey, 2026-12-06. namematch is right to
        # refuse a nickname; reporting her as simply "not in the roster" is
        # what made her indistinguishable from somebody nobody enrolled.
        said = []
        got = self.pair(["Katie Harvey"], ["Katelin Harvey"], log=said.append)
        self.assertEqual(got, {})
        self.assertTrue(any("Katelin Harvey is the only Harvey" in s
                            for s in said), said)

    def test_somebody_with_no_surname_mate_is_not_flagged(self):
        # Otherwise the line fires for every genuinely unenrolled person and
        # stops meaning anything.
        said = []
        self.pair(["Dana Whitfield"], ["Justin Garcia"], log=said.append)
        self.assertEqual(said, [])

    def test_it_is_the_same_judge_the_sweep_uses(self):
        from automations.icd_onboarding import eco_steps as E
        import inspect
        src = inspect.getsource(E._pair_ov)
        self.assertIn("namematch", src)
        self.assertIn("namematch.resolve(n, options)", src)


if __name__ == "__main__":
    unittest.main()
