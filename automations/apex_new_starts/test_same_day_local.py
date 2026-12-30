"""The same-day Apex add, run on the office's own computer.

    python -m unittest automations.apex_new_starts.test_same_day_local
"""
import datetime as dt
import inspect
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from automations.apex_new_starts import same_day_local as SDL


def _rows(*names):
    return [{"name": n} for n in names]


def _showed(*names):
    return lambda rows, today, log=print: list(names)


class RememberingTheOfficesAnswers(unittest.TestCase):

    def test_it_keeps_what_a_job_carried(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            SDL.remember({"pay_state": "Texas", "rate": "10.00"}, path=p)
            self.assertEqual(SDL.known_settings(path=p),
                             {"pay_state": "Texas", "rate": "10.00"})

    def test_an_empty_delivery_does_not_erase_what_is_known(self):
        """A job sent without them is not the office withdrawing them."""
        with TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            SDL.remember({"pay_state": "Texas"}, path=p)
            SDL.remember({}, path=p)
            SDL.remember({"pay_state": "  "}, path=p)
            self.assertEqual(SDL.known_settings(path=p),
                             {"pay_state": "Texas"})


class ItHoldsRatherThanGuesses(unittest.TestCase):

    def test_with_no_remembered_answers_it_types_nothing(self):
        """A state this office never answered must not reach a tax record."""
        with TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            calls = []
            res = SDL.tick(
                log=lambda *a: None,
                now=dt.datetime(2026, 12, 30, 10, 0),
                today=dt.date(2026, 12, 30), path=p, office='raf',
                board_rows=lambda *a, **k: _rows("Ada Byron"),
                showed_up=_showed("Ada Byron"),
                run_week=lambda *a, **k: calls.append(k) or {},
            )
            self.assertEqual(res["status"], "held")
            self.assertEqual(res["waiting_for"], "office_settings")
            self.assertEqual(calls, [], "it typed with no answers to type")


class WhatItRuns(unittest.TestCase):

    def _tick(self, path, **kw):
        seen = {}

        def runner(*a, **k):
            seen["args"], seen["kw"] = a, k
            return {"added": [{"name": "Ada Byron"}], "needs_hand": []}

        res = SDL.tick(log=lambda *a: None,
                       now=dt.datetime(2026, 12, 30, 10, 0),
                       today=dt.date(2026, 12, 30), path=path, office='raf',
                       board_rows=lambda *a, **k: _rows("Ada Byron"),
                showed_up=_showed("Ada Byron"),
                       run_week=runner, **kw)
        return res, seen

    def test_it_runs_live_and_not_as_a_dry_run(self):
        """run_week defaults to live=False -- a pass that leaves it off
        reports success and types nothing, which is the quietest way to miss
        a payroll week."""
        with TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            SDL.remember({"pay_state": "Texas"}, path=p)
            res, seen = self._tick(p)
            self.assertEqual(res["status"], "ran")
            self.assertIs(seen["kw"].get("live"), True)

    def test_it_carries_the_day_and_the_names(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            SDL.remember({"pay_state": "Texas"}, path=p)
            _, seen = self._tick(p)
            self.assertEqual(list(seen["kw"]["only"]), ["Ada Byron"])
            self.assertEqual(seen["kw"]["showed_up_on"], dt.date(2026, 12, 30))
            self.assertEqual(seen["kw"]["office_settings"],
                             {"pay_state": "Texas"})

    def test_somebody_held_is_tried_again_next_pass(self):
        """Only who actually went in is written down."""
        with TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            SDL.remember({"pay_state": "Texas"}, path=p)
            SDL.tick(log=lambda *a: None,
                     now=dt.datetime(2026, 12, 30, 10, 0),
                     today=dt.date(2026, 12, 30), path=p, office='raf',
                     board_rows=lambda *a, **k: _rows("Ada Byron"),
                showed_up=_showed("Ada Byron"),
                     run_week=lambda *a, **k: {
                         "added": [], "needs_hand": [{"name": "Ada Byron"}]})
            day = "raf/2026-12-30"
            kept = (SDL._load(p).get("added") or {}).get(day) or []
            self.assertNotIn("Ada Byron", kept)


class WhenItRuns(unittest.TestCase):

    def test_it_sleeps_outside_the_window(self):
        self.assertFalse(SDL.due(dt.datetime(2026, 12, 30, 4, 0), {}))
        self.assertFalse(SDL.due(dt.datetime(2026, 12, 30, 20, 0), {}))
        self.assertTrue(SDL.due(dt.datetime(2026, 12, 30, 9, 30), {}))

    def test_a_board_that_cannot_be_read_is_not_a_day_with_nobody(self):
        def boom(*a, **k):
            raise RuntimeError("relay down")
        with TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            SDL.remember({"pay_state": "Texas"}, path=p)
            res = SDL.tick(log=lambda *a: None,
                           now=dt.datetime(2026, 12, 30, 10, 0),
                           today=dt.date(2026, 12, 30), path=p, office='raf',
                           board_rows=boom, run_week=lambda *a, **k: {})
            self.assertEqual(res["status"], "error")
            self.assertNotIn(res["status"], ("none", "ran"))


class TheAgentTickSurvivesIt(unittest.TestCase):

    def test_a_payroll_pass_that_raises_does_not_stop_the_box_answering(self):
        from automations.icd_alerts import office_jobs as OJ
        src = inspect.getsource(OJ.maybe_run)
        self.assertIn("same_day_local", src,
                      "the box no longer runs the same-day add itself")
        after = src[src.index("same_day_local"):]
        self.assertIn("except BaseException", after,
                      "an exception in the payroll pass would take the whole "
                      "tick down and the box would stop answering the relay")


if __name__ == "__main__":
    unittest.main()
