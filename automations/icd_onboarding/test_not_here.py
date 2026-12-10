"""A step that never read its source does not answer "nobody".

Raf's box reported

    blueink   ok  0 cell(s) it would write
    contacts  ok  0 cell(s) it would write

and both had read nothing at all: no Blue Ink login saved on that computer, no
reception account for that office. The log said so; the RESULT said "0", and
from the Hub a proven zero and a step that never ran look the same -- which is
how two steps got called moved on 2026-12-01 when neither had opened its
source ([[feedback_empty_means_proven_zero]]).

`StepNotHere` is its own answer: `{"skipped": why}` in the report, printed as
NOT HERE, and still nothing written.
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.icd_onboarding import eco_steps as ES

WEEK = dt.date(2026, 11, 29)


class ABoxWithNoBlueInkLoginSaysSo(unittest.TestCase):

    def test_it_raises_rather_than_answering_zero(self):
        """An office that uses its OWN Blue Ink account, on its own box.

        The example used to be "raf", who turned out to be the one office
        this cannot be asked of: his packets come from Alphalete's account,
        so his box is told the step is not its to do before it ever looks for
        a local login (2026-12-10). Any other office still gets the install
        instruction, which is what this is about.
        """
        import pathlib as _pl
        from automations.blueink_docs import config as BC
        from automations.icd_alerts import blueink_setup as BS
        with mock.patch.object(ES.F, "on_office_machine", return_value=True), \
             mock.patch.object(BS, "have_login", return_value=False), \
             mock.patch.object(BS, "have_key", return_value=False), \
             mock.patch.object(BC, "ECO_CREDS_PATH",
                               _pl.Path("/nonexistent/blueink-eco.json")):
            with self.assertRaises(ES.StepNotHere) as got:
                ES._has_blueink("own_account_office", log=lambda *a: None)
        said = str(got.exception)
        self.assertIn("no Blue Ink login", said)
        self.assertIn("blueink_setup", said,
                      "it has to say how to fix it, not just that it is wrong")

    def test_an_office_the_hub_says_has_none_is_still_a_real_zero(self):
        """Not every absence is unknown: an office recorded as having no Blue
        Ink account genuinely has nothing to read, and that stays a 0 so the
        column can be written n/a."""
        from automations.icd_onboarding import office_steps as OS
        with mock.patch.object(ES.F, "on_office_machine", return_value=False), \
             mock.patch.object(OS, "uses_blueink", return_value=False):
            self.assertFalse(ES._has_blueink("someone", log=lambda *a: None))


class AMachineWithoutTheContactsTokenSaysSo(unittest.TestCase):

    def test_no_reception_account_at_all(self):
        with mock.patch.object(ES, "reception_account", return_value=""):
            with self.assertRaises(ES.StepNotHere) as got:
                ES.contacts("raf", WEEK, log=lambda *a: None)
        self.assertIn("reception account", str(got.exception))

    def test_an_account_this_machine_has_no_token_for(self):
        from automations.second_round_contacts import contacts as K
        with mock.patch.object(ES, "reception_account", return_value="r@x.com"), \
             mock.patch.object(K, "has_token", return_value=False), \
             mock.patch.object(K, "token_file", return_value="/tmp/t.json"):
            with self.assertRaises(ES.StepNotHere) as got:
                ES.contacts("raf", WEEK, log=lambda *a: None)
        self.assertIn("token", str(got.exception))


class ThePassReportsItAsItself(unittest.TestCase):

    def test_run_once_records_skipped_not_wrote(self):
        out = {}
        with mock.patch.object(
                ES, "STEPS",
                (("teleport", lambda *a, **k: (_ for _ in ()).throw(
                    ES.StepNotHere("there is no teleport here"))),)):
            total = ES.run_once("raf", WEEK, dry_run=True,
                                log=lambda *a: None, results=out)
        self.assertEqual(0, total)
        self.assertEqual(["teleport"], list(out))
        self.assertIn("skipped", out["teleport"])
        self.assertNotIn("wrote", out["teleport"])
        self.assertNotIn("error", out["teleport"],
                         "not an error either -- nothing is broken")

    def test_a_real_failure_is_still_an_error(self):
        out = {}
        with mock.patch.object(
                ES, "STEPS",
                (("teleport", lambda *a, **k: (_ for _ in ()).throw(
                    RuntimeError("the source answered nonsense"))),)):
            ES.run_once("raf", WEEK, dry_run=True, log=lambda *a: None,
                        results=out)
        self.assertIn("error", out["teleport"])

    def test_the_prover_prints_not_here(self):
        import inspect
        from automations.icd_onboarding import arm as ARM
        src = inspect.getsource(ARM.main)
        self.assertIn("NOT HERE", src)
        self.assertIn('info.get("skipped")', src)


if __name__ == "__main__":
    unittest.main()


class AFailureCarriesItsFrames(unittest.TestCase):
    """Two days of wrong answers about this board all arrived as ONE LINE from
    a subprocess on somebody else's Mac. The frames were there the whole time
    and nothing carried them out."""

    def test_run_once_records_the_traceback(self):
        out = {}
        with mock.patch.object(
                ES, "STEPS",
                (("teleport", lambda *a, **k: (_ for _ in ()).throw(
                    RuntimeError("nonsense"))),)):
            ES.run_once("raf", WEEK, dry_run=True, log=lambda *a: None,
                        results=out)
        trace = out["teleport"].get("trace") or ""
        self.assertIn("RuntimeError", trace)
        self.assertIn("Traceback", trace)

    def test_a_skipped_step_carries_none(self):
        """Nothing is wrong, so there are no frames worth reading."""
        out = {}
        with mock.patch.object(
                ES, "STEPS",
                (("teleport", lambda *a, **k: (_ for _ in ()).throw(
                    ES.StepNotHere("not here"))),)):
            ES.run_once("raf", WEEK, dry_run=True, log=lambda *a: None,
                        results=out)
        self.assertNotIn("trace", out["teleport"])

    def test_it_is_trimmed_from_the_end_where_the_cause_is(self):
        def deep(n=60):
            if n:
                return deep(n - 1)
            raise RuntimeError("the actual cause, at the bottom")
        out = {}
        with mock.patch.object(ES, "STEPS",
                               (("teleport", lambda *a, **k: deep()),)):
            ES.run_once("raf", WEEK, dry_run=True, log=lambda *a: None,
                        results=out)
        trace = out["teleport"]["trace"]
        self.assertLessEqual(len(trace), 1800)
        self.assertIn("the actual cause", trace)

    def test_the_prover_prints_it(self):
        import inspect
        from automations.icd_onboarding import arm as ARM
        self.assertIn('info.get("trace")', inspect.getsource(ARM.main))
