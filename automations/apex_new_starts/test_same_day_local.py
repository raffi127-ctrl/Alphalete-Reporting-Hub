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


class FiveAtATime(unittest.TestCase):
    """One run of forty people answers once, at the end. In batches a fault
    costs one batch and progress is visible while it goes."""

    def _many(self, n):
        return ["Person%02d" % i for i in range(n)]

    def test_it_hands_over_five_at_a_time(self):
        with TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            SDL.remember({"pay_state": "Texas"}, path=p)
            sizes = []

            def runner(*a, **k):
                only = list(k["only"])
                sizes.append(len(only))
                return {"added": [{"name": n} for n in only], "needs_hand": []}

            names = self._many(12)
            res = SDL.tick(log=lambda *a: None,
                           now=dt.datetime(2026, 12, 30, 10, 0),
                           today=dt.date(2026, 12, 30), path=p, office='raf',
                           board_rows=lambda *a, **k: _rows(*names),
                           showed_up=_showed(*names), run_week=runner)
            self.assertEqual(sizes, [5, 5, 2], "did not go five at a time")
            self.assertEqual(len(res["added"]), 12)

    def test_one_bad_batch_does_not_strand_the_rest(self):
        """A fault in the first five is not a reason to leave the others
        unpaid."""
        with TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            SDL.remember({"pay_state": "Texas"}, path=p)

            calls = []

            def runner(*a, **k):
                only = list(k["only"])
                calls.append(only)
                if len(calls) == 1:
                    raise RuntimeError("apex refused the tax page")
                return {"added": [{"name": n} for n in only], "needs_hand": []}

            names = self._many(10)
            res = SDL.tick(log=lambda *a: None,
                           now=dt.datetime(2026, 12, 30, 10, 0),
                           today=dt.date(2026, 12, 30), path=p, office='raf',
                           board_rows=lambda *a, **k: _rows(*names),
                           showed_up=_showed(*names), run_week=runner)
            self.assertEqual(len(calls), 2, "it stopped after the bad batch")
            self.assertEqual(len(res["added"]), 5, "the good batch went in")
            self.assertEqual(len(res["held"]), 5, "the bad batch is held")

    def test_each_batch_is_written_down_as_it_goes(self):
        """If the box is shut mid-way, what went in is not handed over twice."""
        with TemporaryDirectory() as d:
            p = Path(d) / "s.json"
            SDL.remember({"pay_state": "Texas"}, path=p)
            seen = []

            def runner(*a, **k):
                only = list(k["only"])
                # what the state file holds BEFORE this batch is recorded
                seen.append(len((SDL._load(p).get("added") or {}
                                 ).get("raf/2026-12-30") or []))
                return {"added": [{"name": n} for n in only],
                        "needs_hand": []}

            names = self._many(10)
            SDL.tick(log=lambda *a: None,
                     now=dt.datetime(2026, 12, 30, 10, 0),
                     today=dt.date(2026, 12, 30), path=p, office='raf',
                     board_rows=lambda *a, **k: _rows(*names),
                     showed_up=_showed(*names), run_week=runner)
            self.assertEqual(seen, [0, 5],
                             "the first batch was not recorded before the "
                             "second ran")


if __name__ == "__main__":
    unittest.main()
