"""Somebody moved between AT&T and Spectrum on the OBCL AFTER their bundle went
out gets the new campaign put right by Lucy (Megan 2026-12-14: four people that
day -- Alisia Caldwell, Ingrid Mills, Claudia Appel, Isabel Medina -- all fixed
by hand).

    python -m unittest automations.digi_docs.test_campaign_moves
"""
from __future__ import annotations

import dataclasses
import tempfile
import types
import unittest
from unittest import mock

from automations.digi_docs import config
from automations.digi_docs import run as R


def _c(name: str, kind: str) -> types.SimpleNamespace:
    return types.SimpleNamespace(name=name, campaign_kind=kind,
                                 start_time="12:00")


@dataclasses.dataclass
class _Settings:
    campaign: str = "RES-AT&T"
    commission: tuple = ()


class FakeOV:
    """Records every OwnerVille step; no browser."""
    Refused = RuntimeError

    def __init__(self, *, on_old=True, grid="added"):
        self.calls, self.on_old, self.grid = [], on_old, grid

    def bundle_settings(self, settings=None):
        return _Settings()

    def add_sales_rep(self, page, name, **kw):
        self.calls.append(("add", name, kw["settings"]))
        return "exists"

    def add_commission_grid(self, page, name, grid, *, dry_run):
        self.calls.append(("grid", name, grid))
        return self.grid

    def open_set_status(self, page, name, **kw):
        self.calls.append(("status", name))
        return "modal", name

    def tick_missing_attestations(self, page, modal, *, dry_run):
        self.calls.append(("tick",))
        return {"ticked": ["x"], "already": [], "unread": []}

    def campaign_active(self, page, name, bid):
        self.calls.append(("active?", name, bid))
        return self.on_old

    def deactivate_campaign(self, page, name, bid, *, dry_run):
        self.calls.append(("off", name, bid))
        return "off"

    def steps(self):
        return [c[0] for c in self.calls]


class Ledgers(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        for fn, path in (("campaign_ledger_path", f"{d}/logs/.camp"),
                         ("moves_ledger_path", f"{d}/logs/.moves"),
                         ("sent_ledger_path", f"{d}/logs/.sent"),
                         ("retired_ledger_path", f"{d}/logs/.retired")):
            p = mock.patch.object(R, fn, lambda path=path: path)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(R, "_charter_attest",
                              side_effect=lambda page, c, dry: ["bg"])
        self.charter = p.start()
        self.addCleanup(p.stop)


class FindMoves(Ledgers):
    def test_nobody_sent_means_no_moves(self):
        self.assertEqual(R._find_moves([_c("Alisia Caldwell", "att")]), [])

    def test_same_campaign_is_not_a_move(self):
        R._record_campaign("Alisia Caldwell", "att")
        self.assertEqual(R._find_moves([_c("Alisia Caldwell", "att")]), [])

    def test_sent_spectrum_now_att_is_a_move(self):
        R._record_campaign("Alisia  CALDWELL", "spectrum")
        moves = R._find_moves([_c("Alisia Caldwell", "att"),
                               _c("Somebody Else", "att")])
        self.assertEqual([(c.name, old) for c, old in moves],
                         [("Alisia Caldwell", "spectrum")])

    def test_blank_campaign_is_never_a_move(self):
        R._record_campaign("Alisia Caldwell", "spectrum")
        self.assertEqual(R._find_moves([_c("Alisia Caldwell", "blank")]), [])

    def test_a_finished_move_is_not_seen_again(self):
        R._record_campaign("Alisia Caldwell", "spectrum")
        R._record_campaign("Alisia Caldwell", "att")
        self.assertEqual(R._find_moves([_c("Alisia Caldwell", "att")]), [])

    def test_after_max_tries_it_is_left_for_a_person(self):
        R._record_campaign("Alisia Caldwell", "spectrum")
        for _ in range(R.MOVE_MAX_TRIES):
            R._record_move_event("Alisia Caldwell", "att", "try")
        self.assertEqual(R._find_moves([_c("Alisia Caldwell", "att")]), [])

    def test_record_campaign_ignores_a_blank_kind(self):
        R._record_campaign("Alisia Caldwell", "")
        R._record_campaign("Alisia Caldwell", "other")
        self.assertEqual(R._campaign_history(), {})


class MoveOne(Ledgers):
    def test_to_att_adds_grid_and_ticks_boxes_once(self):
        ov = FakeOV()
        c = _c("Alisia Caldwell", "att")
        line = R._move_one(ov, None, c, "spectrum", settings=None, dry=False)
        self.assertEqual(ov.steps(), ["add", "grid", "status", "tick",
                                      "active?"])
        self.assertIn(("grid", "Alisia Caldwell",
                       config.COMMISSION_GRID["att"]), ov.calls)
        self.assertEqual(ov.calls[-1][2], config.CAMPAIGN_BID["spectrum"])
        self.assertIn("Alisia Caldwell → AT&T", line)
        self.assertIn("Still on Spectrum", line)
        # Done = never seen as a move again.
        self.assertEqual(R._find_moves([c]), [])

    def test_att_boxes_go_through_the_read_first_ticker(self):
        # Never the click-everything tick_attestations: a click on a box
        # somebody already ticked would UN-tick it.
        ov = FakeOV()
        ov.tick_attestations = mock.Mock(side_effect=AssertionError("toggles"))
        R._move_one(ov, None, _c("Alisia Caldwell", "att"), "spectrum",
                    settings=None, dry=False)
        self.assertIn("tick", ov.steps())
        ov.tick_attestations.assert_not_called()

    def test_to_spectrum_uses_the_charter_boxes(self):
        ov = FakeOV(on_old=False)
        line = R._move_one(ov, None, _c("Claudia Appel", "spectrum"), "att",
                           settings=None, dry=False)
        self.assertIn(("grid", "Claudia Appel",
                       config.COMMISSION_GRID["spectrum"]), ov.calls)
        self.assertNotIn("tick", ov.steps())
        self.charter.assert_called_once()
        self.assertNotIn("Still on", line)
        # Added on Charter, not RES-AT&T.
        self.assertEqual(ov.calls[0][2].campaign, config.SPECTRUM_CAMPAIGN)

    def test_off_the_old_campaign_only_when_switched_on(self):
        ov = FakeOV()
        R._move_one(ov, None, _c("Alisia Caldwell", "att"), "spectrum",
                    settings=None, dry=False)
        self.assertNotIn("off", ov.steps())
        with mock.patch.object(config, "MOVE_TAKE_OFF_OLD", True):
            ov = FakeOV()
            R._record_campaign("Ingrid Mills", "spectrum")
            R._move_one(ov, None, _c("Ingrid Mills", "att"), "spectrum",
                        settings=None, dry=False)
        self.assertIn(("off", "Ingrid Mills", config.CAMPAIGN_BID["spectrum"]),
                      ov.calls)

    def test_already_had_the_grid_says_so(self):
        ov = FakeOV(grid="already")
        line = R._move_one(ov, None, _c("Alisia Caldwell", "att"), "spectrum",
                           settings=None, dry=False)
        self.assertIn("already had the AT&T documents", line)

    def test_dry_run_writes_no_ledger(self):
        ov = FakeOV()
        R._record_campaign("Alisia Caldwell", "spectrum")
        R._move_one(ov, None, _c("Alisia Caldwell", "att"), "spectrum",
                    settings=None, dry=True)
        self.assertEqual(len(R._find_moves([_c("Alisia Caldwell", "att")])), 1)


class MovePass(Ledgers):
    def setUp(self):
        super().setUp()
        self.refused = []
        p = mock.patch.object(R, "_refuse",
                              side_effect=lambda r, line, dry, **k: r.append(line))
        p.start()
        self.addCleanup(p.stop)
        from automations.digi_docs import slack_post
        p = mock.patch.object(slack_post, "post_moves")
        self.posted = p.start()
        self.addCleanup(p.stop)

    def _pass(self, moves, ov=None, **kw):
        return R._move_pass(ov or FakeOV(), None, moves, add_list=[], send=[],
                            settings=None, refused=self.refused, dry=False,
                            **kw)

    def test_a_due_send_stops_the_moves(self):
        with mock.patch.object(R, "_someone_waiting",
                               return_value=[_c("Due Person", "att")]), \
                mock.patch.object(R, "_move_one") as one:
            self._pass([(_c("Alisia Caldwell", "att"), "spectrum")])
        one.assert_not_called()
        self.posted.assert_not_called()

    def test_at_most_max_per_tick(self):
        moves = [(_c(f"P{i} X", "att"), "spectrum")
                 for i in range(config.MOVE_MAX_PER_TICK + 2)]
        with mock.patch.object(R, "_someone_waiting", return_value=[]), \
                mock.patch.object(R, "_move_one", return_value="ok") as one:
            self._pass(moves)
        self.assertEqual(one.call_count, config.MOVE_MAX_PER_TICK)
        self.posted.assert_called_once()

    def test_a_failure_costs_only_that_person_and_says_retry(self):
        def one(ov, page, c, old, **kw):
            if c.name == "Bad One":
                R._record_move_event(c.name, c.campaign_kind, "try")
                raise RuntimeError("no single grid choice")
            return f"{c.name} ok"
        with mock.patch.object(R, "_someone_waiting", return_value=[]), \
                mock.patch.object(R, "_move_one", side_effect=one):
            lines = self._pass([(_c("Bad One", "att"), "spectrum"),
                                (_c("Good One", "att"), "spectrum")])
        self.assertEqual(lines, ["Good One ok"])
        self.assertEqual(len(self.refused), 1)
        self.assertIn("Bad One: moved to AT&T", self.refused[0])
        self.assertIn("tries again", self.refused[0])

    def test_the_last_try_asks_for_a_person(self):
        for _ in range(R.MOVE_MAX_TRIES - 1):
            R._record_move_event("Bad One", "att", "try")

        def one(ov, page, c, old, **kw):
            R._record_move_event(c.name, c.campaign_kind, "try")
            raise RuntimeError("boom")
        with mock.patch.object(R, "_someone_waiting", return_value=[]), \
                mock.patch.object(R, "_move_one", side_effect=one):
            self._pass([(_c("Bad One", "att"), "spectrum")])
        self.assertIn("Needs a person now", self.refused[0])


class SomeoneWaiting(Ledgers):
    def test_sent_retired_and_tried_people_are_not_waiting(self):
        people = [_c(n, "att") for n in ("Sent One", "Retired One",
                                         "Tried One", "Due One")]
        R._record_sent("Sent One")
        R._record_retired("Retired One", "x is RETIRED in OwnerVille, not")
        with mock.patch.object(R.roster, "due_now",
                               return_value=(people, [], [])):
            waiting = R._someone_waiting(people,
                                         {R._ledger_key("Tried One")})
        self.assertEqual([c.name for c in waiting], ["Due One"])


if __name__ == "__main__":
    unittest.main()
