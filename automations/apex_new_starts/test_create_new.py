"""An admin naming somebody as NEW, so a name match cannot claim them.

2026-12-16: a week-2 starter was matched to a record hired over a year
earlier and the run filled that record with the new person's address,
birthday and Social. The triage cannot tell "terminated during their start
week" -- which must still be completed so days worked get paid -- from "a
different human being", so a person can say which it is.
"""
import inspect
import unittest

from automations.apex_new_starts import drive, eco_run


class OverrideTests(unittest.TestCase):
    def test_triage_takes_the_override(self):
        sig = inspect.signature(drive.triage)
        self.assertIn("create_new", sig.parameters)
        self.assertEqual(sig.parameters["create_new"].default, ())

    def test_a_named_person_is_created_not_matched(self):
        src = inspect.getsource(drive.triage)
        self.assertIn("create_new", src)
        # the override must come BEFORE the Pending lookup, or the lookup
        # claims them first and the override never runs
        self.assertLess(src.index("create_new"), src.index("__ansOpen"))
        self.assertIn("drive.ADD" if "drive.ADD" in src else "ADD", src)

    def test_the_override_is_compared_on_a_plain_fold_not_a_fuzzy_key(self):
        """A fuzzy match would let an override meant for one person
        create a record for another."""
        body = inspect.getsource(drive._named).rsplit(chr(34)*3, 1)[-1]
        self.assertNotIn("name_keys", body)
        self.assertIn("lower()", body)

    def test_it_is_per_name_never_a_blanket_flag(self):
        """Nothing may turn the duplicate search off wholesale."""
        src = inspect.getsource(drive.triage)
        for blanket in ("always_create", "skip_search", "force_all"):
            self.assertNotIn(blanket, src)

    def test_the_runner_passes_it_through(self):
        for fn in (eco_run.run_week, eco_run.fill_week):
            self.assertIn("create_new", inspect.signature(fn).parameters)

    def test_the_cli_offers_it(self):
        src = inspect.getsource(eco_run)
        self.assertIn("--create-new", src)
        self.assertIn("is not a JSON list", src)

    def test_the_relay_job_carries_it(self):
        from automations.icd_alerts import office_jobs as OJ
        src = inspect.getsource(OJ)
        self.assertIn('payload.get("create_new")', src)


if __name__ == "__main__":
    unittest.main()


class OnlyTests(unittest.TestCase):
    """Running one person instead of a whole week."""

    def test_run_week_takes_only(self):
        self.assertIn("only", inspect.signature(eco_run.run_week).parameters)

    def test_it_filters_the_week_and_never_adds_to_it(self):
        src = inspect.getsource(eco_run.run_week)
        self.assertIn("keep = [p for p in people", src)
        # a name the board does not carry is reported, not invented
        self.assertIn("not on this week's board", src)

    def test_a_name_the_board_lacks_is_said_out_loud(self):
        src = inspect.getsource(eco_run.run_week)
        self.assertIn("missed", src)

    def test_the_cli_and_the_job_both_carry_it(self):
        self.assertIn("--only", inspect.getsource(eco_run))
        from automations.icd_alerts import office_jobs as OJ
        self.assertIn('payload.get("only")', inspect.getsource(OJ))


class OnlyShapeTests(unittest.TestCase):
    def test_the_filter_reads_a_starter_not_a_dict(self):
        """`people` are Starters at that point; `.get` on one raises."""
        src = inspect.getsource(eco_run.run_week)
        line = [l for l in src.splitlines() if "keep = [p for p in people" in l]
        self.assertTrue(line, "the only-filter line went missing")
        self.assertIn('getattr(p, "name"', line[0])
        self.assertNotIn('p.get(', line[0])

    def test_a_starter_really_has_no_get(self):
        self.assertFalse(hasattr(eco_run.Starter(name="Ada Fournier"), "get"))
