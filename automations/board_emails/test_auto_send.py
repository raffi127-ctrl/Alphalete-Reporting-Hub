"""The Org / Country board emails' auto-send (Eve 2026-10-07).

Pins the decisions, not the Slack wording:
  * a clean weekday goes out with nothing posted;
  * a NEW OWNER holds a weekday for the ✅ and names who; on a weekend it goes
    out anyway with a heads-up;
  * a visual blocker is rebuilt once, then held; a visual check that can't run
    holds (fail closed);
  * a dirty chain holds, and once it clears the email is rebuilt once before
    it goes;
  * not built yet = wait quietly; already sent = do nothing;
  * Tableau behind = wait quietly (no link, no tag); when it loads, rebuild and
    send; still behind at the cutoff (Org 8:00 CT, Country 12:00 CT), rebuild
    once and send anyway.

    python -m unittest automations.board_emails.test_auto_send
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.board_emails import auto_send as A

THU = dt.date(2026, 10, 8)
SAT = dt.date(2026, 10, 10)

GRID = [["", "Owner"], ["1", "Chan Park"], ["2", "Wayne Rude"],
        ["TOTALS", ""], ["WE 10.4", "Sahil Multani"]]


class Fake:
    """A board, its hooks, and every call they got."""

    def __init__(self, tmp: Path, day: dt.date, built: bool = True):
        self.calls = []
        self.dir = tmp / "imgs"
        self.dir.mkdir(exist_ok=True)
        self.built = built
        self.day = day
        if built:
            self.write_images()
        self.post = False
        self.target = A.Target("t", "Test Board", "test_report",
                               self.images, lambda: GRID)

    def write_images(self, payload: bytes = b"x" * 500):
        for n in ("board", "daily"):
            p = self.dir / f"{n}.png"
            p.write_bytes(payload)
            noon = time.mktime(dt.datetime.combine(
                self.day, dt.time(12)).timetuple())
            os.utime(p, (noon, noon))

    def images(self, day):
        if not self.built:
            raise RuntimeError("no manifest")
        return [(n, self.dir / f"{n}.png") for n in ("board", "daily")]

    def hooks(self, rc: int = 0) -> A.Hooks:
        def post_link(fyi):
            self.post = True
            self.calls.append(("post", fyi))

        def reply(text, mark):
            self.calls.append(("reply", text))
            return True

        def rebuild():
            self.calls.append(("rebuild",))
            self.write_images(b"y" * 500)        # new images, new hash

        return A.Hooks(
            has_post=lambda: self.post, post_link=post_link, reply=reply,
            rebuild=rebuild,
            send=lambda: self.calls.append(("send",)) or rc,
            confirm=lambda who: self.calls.append(("confirm", who)),
            record=lambda who: self.calls.append(("record", who)),
            mentions="<@EVE>")

    def kinds(self):
        return [c[0] for c in self.calls]


def ok_visual(new, prior):
    return {"ok": True, "issues": []}


def bad_visual(new, prior):
    return {"ok": False, "issues": [{"image": 1, "section": "Daily Sales",
                                     "problem": "10/7 column empty",
                                     "severity": "blocker"}]}


class AutoSendTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        p = mock.patch.object(A, "STATE_DIR", self.tmp / "state")
        p.start()
        self.addCleanup(p.stop)
        a = mock.patch.object(A, "_alert")
        self.alert = a.start()
        self.addCleanup(a.stop)
        c = mock.patch.object(A, "_close")
        c.start()
        self.addCleanup(c.stop)

    def run_once(self, fake, day, *, names=None, visual=ok_visual,
                 clean=(True, "clean"), tableau=(), **kw):
        return A.run(fake.target, day, fake.hooks(), **kw,
                     clean=lambda: clean, tableau=lambda: list(tableau),
                     names=names or (lambda: {"Chan Park", "Wayne Rude"}),
                     visual=visual, verbose=False)

    def seed_roster(self, fake, names=("Chan Park", "Wayne Rude")):
        A.new_owners(fake.target, THU - dt.timedelta(days=3), set(names))

    # ---- the clean day ----------------------------------------------------
    def test_clean_weekday_sends_without_posting(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        self.assertEqual(self.run_once(f, THU), 0)
        self.assertEqual(f.kinds(), ["record", "send"])
        self.assertTrue(A.local_sent(f.target, THU))
        # the next pass does nothing at all
        f.calls.clear()
        self.assertEqual(self.run_once(f, THU), 0)
        self.assertEqual(f.calls, [])

    def test_first_day_is_the_baseline_nobody_is_new(self):
        f = Fake(self.tmp, THU)
        self.assertEqual(self.run_once(f, THU), 0)
        self.assertNotIn("post", f.kinds())

    # ---- new owners --------------------------------------------------------
    def test_new_owner_holds_a_weekday_and_names_them(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        rc = self.run_once(f, THU, names=lambda: {"Chan Park", "Wayne Rude",
                                                  "Samuel Acay"})
        self.assertEqual(rc, 1)
        self.assertNotIn("send", f.kinds())
        self.assertIn(("post", False), f.calls)
        text = [c[1] for c in f.calls if c[0] == "reply"][0]
        self.assertIn("Samuel Acay", text)
        self.assertIn(A.NEW_OWNER_MARK, text)

    def test_new_owner_stays_new_all_day(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        names = lambda: {"Chan Park", "Wayne Rude", "Samuel Acay"}  # noqa: E731
        self.run_once(f, THU, names=names)
        f.calls.clear()
        self.assertEqual(self.run_once(f, THU, names=names), 1)
        self.assertNotIn("send", f.kinds())

    def test_new_owner_on_a_weekend_goes_out_with_a_heads_up(self):
        f = Fake(self.tmp, SAT)
        self.seed_roster(f)
        rc = self.run_once(f, SAT, names=lambda: {"Chan Park", "Wayne Rude",
                                                  "Samuel Acay"})
        self.assertEqual(rc, 0)
        self.assertIn("send", f.kinds())
        self.assertIn(("post", True), f.calls)          # FYI, not "approve"
        self.assertTrue(any("Samuel Acay" in c[1] for c in f.calls
                            if c[0] == "reply"))

    def test_the_visual_check_is_told_who_is_new(self):
        f = Fake(self.tmp, SAT)
        self.seed_roster(f)
        seen = []
        self.run_once(f, SAT, names=lambda: {"Chan Park", "Wayne Rude",
                                             "Samuel Acay"},
                      visual=lambda new, prior: seen.append(new) or
                      {"ok": True, "issues": []})
        self.assertEqual(seen, [["Samuel Acay"]])

    # ---- the visual check ---------------------------------------------------
    def test_visual_blocker_rebuilds_once_then_holds(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        self.assertEqual(self.run_once(f, THU, visual=bad_visual), 1)
        self.assertEqual(f.kinds(), ["rebuild"])
        f.calls.clear()
        self.assertEqual(self.run_once(f, THU, visual=bad_visual), 1)
        self.assertNotIn("send", f.kinds())
        self.assertNotIn("rebuild", f.kinds())
        self.assertIn(("post", False), f.calls)
        self.assertTrue(self.alert.called)

    def test_rebuild_that_fixes_it_sends_with_the_link(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        self.run_once(f, THU, visual=bad_visual)
        f.calls.clear()
        self.assertEqual(self.run_once(f, THU), 0)
        self.assertIn("send", f.kinds())
        self.assertIn(("post", True), f.calls)
        self.assertTrue(any(A.REBUILT_MARK in c[1] for c in f.calls
                            if c[0] == "reply"))

    def test_visual_check_that_cannot_run_holds(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)

        def boom(new, prior):
            raise RuntimeError("no API key")
        self.assertEqual(self.run_once(f, THU, visual=boom), 1)
        self.assertNotIn("send", f.kinds())
        self.assertNotIn("rebuild", f.kinds())

    def test_minor_issues_do_not_hold(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        minor = lambda new, prior: {"ok": True, "issues": [  # noqa: E731
            {"image": 1, "section": "x", "problem": "y", "severity": "minor"}]}
        self.assertEqual(self.run_once(f, THU, visual=minor), 0)

    # ---- the chain and Tableau ---------------------------------------------
    def test_dirty_chain_holds_then_rebuilds_once_when_it_clears(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        rc = self.run_once(f, THU, clean=(False, "org_sales_board (FAILED)"))
        self.assertEqual(rc, 1)
        self.assertNotIn("send", f.kinds())
        self.assertIn(("post", False), f.calls)
        f.calls.clear()
        self.assertEqual(self.run_once(f, THU), 1)
        self.assertEqual(f.kinds(), ["rebuild"])
        f.calls.clear()
        self.assertEqual(self.run_once(f, THU), 0)
        self.assertIn("send", f.kinds())

    def _at(self, day, hour):
        return mock.patch.object(
            A, "_ct_now", lambda: dt.datetime.combine(day, dt.time(hour)))

    def test_stale_tableau_waits_quietly(self):
        f = Fake(self.tmp, SAT)
        self.seed_roster(f)
        with self._at(SAT, 9):
            rc = self.run_once(f, SAT, tableau=["D2D1-PAGERV4 (data only "
                                                "through 2026-10-08)"])
        self.assertEqual(rc, 1)
        self.assertEqual(f.calls, [])           # no link, no tag, no send
        self.assertFalse(self.alert.called)

    def test_tableau_loads_later_rebuilds_and_sends(self):
        """Eve 2026-10-21: the JE view held these four days running."""
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        with self._at(THU, 9):
            self.run_once(f, THU, tableau=["JE Daily Sales by ICD"])
        with self._at(THU, 10):
            self.assertEqual(self.run_once(f, THU), 1)
            self.assertEqual(f.kinds(), ["rebuild"])
            f.calls.clear()
            self.assertEqual(self.run_once(f, THU), 0)
        self.assertEqual(f.kinds(), ["record", "send"])
        self.assertFalse(self.alert.called)

    def test_waits_for_verizon_then_rebuilds_and_sends(self):
        """Eve 2026-10-28: wait for Verizon (~9:31), then go."""
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        waiting = ["Verizon scorecard not in yet"]
        f.target.wait_for = lambda day: waiting[0] if waiting else None
        self.assertEqual(self.run_once(f, THU), 1)
        self.assertEqual(f.calls, [])           # quiet: no link, no tag
        waiting.clear()
        self.assertEqual(self.run_once(f, THU), 1)
        self.assertEqual(f.kinds(), ["rebuild"])
        f.calls.clear()
        self.assertEqual(self.run_once(f, THU), 0)
        self.assertEqual(f.kinds(), ["record", "send"])
        self.assertFalse(self.alert.called)

    def test_still_behind_at_noon_rebuilds_once_and_sends(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        late = ["JE Daily Sales by ICD"]
        with self._at(THU, 12):
            self.assertEqual(self.run_once(f, THU, tableau=late), 1)
            self.assertEqual(f.kinds(), ["rebuild"])
            f.calls.clear()
            self.assertEqual(self.run_once(f, THU, tableau=late), 0)
        self.assertEqual(f.kinds(), ["record", "send"])
        self.assertFalse(self.alert.called)
        st = A.load_state(f.target, THU)
        self.assertEqual(st.get("rebuilds", 0), 0)  # the real rebuild is intact

    def test_org_email_stops_waiting_for_tableau_at_8_am(self):
        """Eve 2026-11-09: "esto debe salir a la mañana siempre"."""
        self.assertEqual(A.ORG.tableau_deadline, dt.time(8, 0))
        self.assertEqual(A.COUNTRY.tableau_deadline, dt.time(12, 0))
        f = Fake(self.tmp, THU)
        f.target.tableau_deadline = A.ORG.tableau_deadline
        self.seed_roster(f)
        late = ["JE Daily Sales by ICD"]
        with self._at(THU, 7):
            self.assertEqual(self.run_once(f, THU, tableau=late), 1)
            self.assertEqual(f.calls, [])
        with self._at(THU, 8):
            self.assertEqual(self.run_once(f, THU, tableau=late), 1)
            self.assertEqual(f.kinds(), ["rebuild"])
            f.calls.clear()
            self.assertEqual(self.run_once(f, THU, tableau=late), 0)
        self.assertEqual(f.kinds(), ["record", "send"])

    def _org_rules(self, f):
        f.target.tableau_deadline = A.ORG.tableau_deadline
        f.target.no_wait_sources = A.ORG.no_wait_sources

    def test_late_je_never_delays_the_org_email(self):
        """Eve 2026-11-09: JE always publishes behind the other campaigns."""
        f = Fake(self.tmp, THU)
        self._org_rules(f)
        self.seed_roster(f)
        je = ["JustEnergyRTL-SalesStaffingProductivityWorkbook/WeeklyMetricsbyICD"
              "/ThisWeek → Daily Sales by ICD (same numbers several days)"]
        with self._at(THU, 7):
            self.assertEqual(self.run_once(f, THU, tableau=je), 0)
        self.assertEqual(f.kinds(), ["record", "send"])
        self.assertFalse(self.alert.called)

    def test_blank_je_days_cannot_hold_the_org_email(self):
        f = Fake(self.tmp, THU)
        self._org_rules(f)
        self.seed_roster(f)
        blank_je = lambda new, prior: {"issues": [  # noqa: E731
            {"section": "Retail JE", "problem": "Friday column all zeros",
             "severity": "blocker"}]}
        with self._at(THU, 7):
            rc = self.run_once(f, THU, visual=blank_je, tableau=[
                "JustEnergyRTL-SalesStaffingProductivityWorkbook → Daily Sales"])
        self.assertEqual(rc, 0)
        self.assertIn("send", f.kinds())

    def test_another_late_source_still_waits_until_the_org_cutoff(self):
        f = Fake(self.tmp, THU)
        self._org_rules(f)
        self.seed_roster(f)
        with self._at(THU, 7):
            self.assertEqual(self.run_once(
                f, THU, tableau=["D2D1-PAGERV4 (data only through 10-06)"]), 1)
        self.assertEqual(f.calls, [])

    def test_je_clearing_a_morning_wait_rebuilds_once_then_sends(self):
        """Today's case: a pass already waiting when this rule went live."""
        f = Fake(self.tmp, THU)
        self._org_rules(f)
        self.seed_roster(f)
        A.save_state(f.target, THU, {"held_upstream": True})
        je = ["JustEnergyRTL-SalesStaffingProductivityWorkbook → Daily Sales"]
        with self._at(THU, 9):
            self.assertEqual(self.run_once(f, THU, tableau=je), 1)
            self.assertEqual(f.kinds(), ["rebuild"])
            f.calls.clear()
            self.assertEqual(self.run_once(f, THU, tableau=je), 0)
        self.assertEqual(f.kinds(), ["record", "send"])

    def test_a_real_problem_still_holds_after_the_noon_rebuild(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        late = ["JE Daily Sales by ICD"]
        with self._at(THU, 12):
            self.run_once(f, THU, tableau=late)               # noon rebuild
            self.run_once(f, THU, tableau=late, visual=bad_visual)  # rebuild
            f.calls.clear()
            rc = self.run_once(f, THU, tableau=late, visual=bad_visual)
        self.assertEqual(rc, 1)
        self.assertNotIn("send", f.kinds())
        self.assertTrue(self.alert.called)

    # ---- waiting / errors ---------------------------------------------------
    def test_not_built_yet_waits_quietly(self):
        f = Fake(self.tmp, THU, built=False)
        self.assertEqual(self.run_once(f, THU), 1)
        self.assertEqual(f.calls, [])

    def test_failed_send_is_not_recorded_as_sent(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        rc = A.run(f.target, THU, f.hooks(rc=3), clean=lambda: (True, ""),
                   tableau=lambda: [], names=lambda: {"Chan Park", "Wayne Rude"},
                   visual=ok_visual, verbose=False)
        self.assertEqual(rc, 3)
        self.assertFalse(A.local_sent(f.target, THU))

    def test_totals_that_disagree_rebuild_once_then_hold(self):
        # 2026-10-08: Org 1886 beside All Units 1841 went out unnoticed.
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        f.target.totals = lambda day: ["All Units total (1841) doesn't match"]
        self.assertEqual(self.run_once(f, THU), 1)
        self.assertEqual(f.kinds(), ["rebuild"])
        f.calls.clear()
        self.assertEqual(self.run_once(f, THU), 1)
        self.assertNotIn("send", f.kinds())
        self.assertTrue(self.alert.called)

    def test_totals_that_agree_after_the_rebuild_send(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        state = {"bad": True}
        f.target.totals = lambda day: (["mismatch"] if state["bad"] else [])
        self.run_once(f, THU)
        state["bad"] = False
        f.calls.clear()
        self.assertEqual(self.run_once(f, THU), 0)
        self.assertIn("send", f.kinds())

    def test_image_from_yesterday_is_a_problem(self):
        f = Fake(self.tmp, THU)
        old = time.mktime(dt.datetime(2026, 10, 7, 9).timetuple())
        os.utime(f.dir / "board.png", (old, old))
        self.assertIn("image(s) not built today: board",
                      A.structural_issues(f.target, THU))


class PureTest(unittest.TestCase):
    def test_owner_names_only_ranked_rows(self):
        self.assertEqual(A.owner_names(GRID), {"Chan Park", "Wayne Rude"})

    def test_grand_total_found_by_header_and_label(self):
        from automations.org_sales_board import screenshot_email as se
        org = [["", "Product Summary"],
               ["", "Product Type", "Monday", "Grand Total"],
               ["", "BOX", "31", "114"], ["", "Grand Total", "631", "1,886"]]
        acb = [["", "Product Type", "Monday", "Grand\nTotal"],
               ["", "All Units", "631", "1841"]]
        self.assertEqual(se.grand_total(org, "Grand Total"), 1886)
        self.assertEqual(se.grand_total(acb, "All Units"), 1841)
        self.assertIsNone(se.grand_total(acb, "Nope"))

    def test_org_totals_unreadable_or_missing_holds(self):
        from automations.org_sales_board import screenshot_email as se
        for got, want in ((None, "not recorded"),
                          ({"org": 1886, "all_units": None}, "All Units"),
                          ({"org": 1886, "all_units": 1841}, "1841"),
                          ({"org": 1886, "all_units": 1886}, None)):
            with mock.patch.object(se, "captured_totals", return_value=got):
                out = A._org_totals(THU)
            if want is None:
                self.assertEqual(out, [])
            else:
                self.assertTrue(out and want in out[0], (got, out))

    def _country(self, delta_total="2206", delta_last="2427"):
        return [
            ["", "Product Summary - This Week"],
            ["", "Product Type", "Monday", "Grand Total"],
            ["", "Fiber - All Units", "1013", "2206"],
            ["", "Sales (Last Week)", "1276", "2427"],
            ["TOTALS", "", "2206", "4779"],
            ["Fiber - All Units", "", "Monday", "RUNNING WEEK TOTALS"],
            ["1", "Chan Park", "1013", "2206"],
            ["Totals", "", "1013", "2206"],
            ["", "AT&T FIBER TEAM", "Total for week"],
            ["", "", "Total this week", "Last week", "Delta",
             "This week", "Last week", "Delta"],
            ["", "Aaron Nimako", "41", "38", "", "20", "25", ""],
            ["", "Chan Park", "2165", "2389", "", "993", "1251", ""],
            ["", "", delta_total, delta_last, "", "1013", "1276", ""],
        ]

    def test_country_totals_agree(self):
        self.assertEqual(A.country_totals_issues(self._country()), [])

    def test_country_delta_box_short_a_rep_holds(self):
        # 2026-10-21: the delta totals row skipped its first rep.
        out = A.country_totals_issues(self._country("2165", "2610"))
        self.assertEqual(len(out), 2, out)
        self.assertIn("delta box total (2165)", out[0])
        self.assertIn("2206", out[0])
        self.assertIn("'Last week' total (2610)", out[1])

    def test_country_totals_unreadable_holds(self):
        g = self._country()
        g[2][3] = ""
        self.assertIn("could not read", A.country_totals_issues(g)[0])

    def test_off_before_the_start_date(self):
        self.assertFalse(A.is_on(dt.date(2026, 10, 7)))
        self.assertTrue(A.is_on(THU))
        self.assertFalse(A.is_on(THU, enabled=False))


SUN = dt.date(2026, 10, 25)
BOX_LATE = ("B2BBOXEnergyTracker/BoxDailyTracker → Daily Tracker Sales (data "
            "only through 2026-10-22) [board section: BOX]")


def box_blank_visual(new, prior):
    """What the visual check said on 10/25."""
    return {"ok": False, "issues": [{
        "image": 1, "section": "BOX",
        "problem": "Saturday 10/24 column blank for every owner; Friday all "
                   "zeros too", "severity": "blocker"}]}


class LateBoxTest(unittest.TestCase):
    """2026-10-25: the Org email for 10/24 was HELD because SCI's Box extract
    stopped at Thu 10/22. Late Tableau never holds (Eve 2026-10-21) — and
    after the noon rebuild the visual check must not hold it for Box either."""

    # AutoSendTest's fixtures, without re-running its tests.
    setUp = AutoSendTest.setUp
    run_once = AutoSendTest.run_once
    seed_roster = AutoSendTest.seed_roster
    _at = AutoSendTest._at

    def test_box_behind_waits_then_sends_at_noon(self):
        f = Fake(self.tmp, SUN)
        self.seed_roster(f)
        with self._at(SUN, 8):
            self.assertEqual(self.run_once(f, SUN, tableau=[BOX_LATE],
                                           visual=box_blank_visual), 1)
            self.assertEqual(f.calls, [])           # quiet wait
        with self._at(SUN, 12):
            self.assertEqual(self.run_once(f, SUN, tableau=[BOX_LATE],
                                           visual=box_blank_visual), 1)
            self.assertEqual(f.kinds(), ["rebuild"])
            f.calls.clear()
            rc = self.run_once(f, SUN, tableau=[BOX_LATE],
                               visual=box_blank_visual)
        self.assertEqual(rc, 0)
        self.assertIn("send", f.kinds())
        self.assertNotIn("reply", f.kinds())         # no hold, no ✅ request
        self.assertFalse(self.alert.called)

    def test_other_faults_in_a_late_section_still_hold(self):
        f = Fake(self.tmp, SUN)
        self.seed_roster(f)

        def style(new, prior):
            return {"ok": False, "issues": [{
                "image": 1, "section": "BOX", "problem": "#REF! in Grand Total",
                "severity": "blocker"}]}
        with self._at(SUN, 12):
            self.run_once(f, SUN, tableau=[BOX_LATE], visual=style)  # noon
            self.run_once(f, SUN, tableau=[BOX_LATE], visual=style)  # rebuild
            f.calls.clear()
            rc = self.run_once(f, SUN, tableau=[BOX_LATE], visual=style)
        self.assertEqual(rc, 1)
        self.assertNotIn("send", f.kinds())

    def test_excuse_is_only_for_the_late_section(self):
        issues = [
            {"image": 1, "section": "BOX", "problem": "Sat column blank",
             "severity": "blocker"},
            {"image": 2, "section": "ATT Fiber Team",
             "problem": "Sat column blank", "severity": "blocker"},
            {"image": 1, "section": "BOX", "problem": "font differs",
             "severity": "blocker"}]
        out = A.excuse_late(issues, ["BOX"])
        self.assertEqual([i["severity"] for i in out],
                         ["minor", "blocker", "blocker"])
        self.assertEqual(A.excuse_late(issues, []), issues)

    def test_visual_prompt_names_the_late_section(self):
        f = Fake(self.tmp, SUN)
        txt = A._visual_content(f.target, SUN, [], [BOX_LATE])[0]["text"]
        self.assertIn("LATE_SOURCES: BOX", txt)
        txt = A._visual_content(f.target, SUN, [])[0]["text"]
        # Spectrum is always late (days behind), BOX only when flagged
        self.assertIn("LATE_SOURCES: Spectrum", txt)
        self.assertIn("LATE_SOURCES", A._SYSTEM)
        # 2026-10-28: Nico's blank Verizon Tuesday held the org email
        self.assertIn("Verizon", A._visual_content(f.target, SUN, [])[0]["text"].split("DAY_BEHIND:")[1])
        self.assertIn("DAY_BEHIND", A._SYSTEM)


class StaleSourcesSectionTest(unittest.TestCase):
    """stale_sources reads the BOX state the org board pull writes, tags its
    section, and leaves it out of an email that doesn't show that section."""

    def test_box_state_reaches_org_not_country(self):
        import json
        from automations.shared import tableau_freshness as tf
        with tempfile.TemporaryDirectory() as d:
            sd = Path(d)
            (sd / f"box-org-board-days-{SUN.isoformat()}.json").write_text(
                json.dumps({"alerted": True, "reports": ["org_sales_board"],
                            "newest": "2026-10-22", "section": "BOX",
                            "view": "B2BBOXEnergyTracker/BoxDailyTracker → "
                                    "Daily Tracker Sales"}),
                encoding="utf-8")
            with mock.patch.object(tf, "STATE_DIR", sd), \
                    mock.patch.object(A.wr, "dependency_closure",
                                      lambda ids: list(ids) + [
                                          "org_sales_board"]):
                org = A.stale_sources(A.ORG, SUN)
                country = A.stale_sources(A.COUNTRY, SUN)
        self.assertEqual(len(org), 1)
        self.assertIn("2026-10-22", org[0])
        self.assertEqual(A.late_sections(org), ["BOX"])
        self.assertEqual(country, [])


class CloseOlderHolds(unittest.TestCase):
    """A clean send closes EARLIER days' held threads too (Megan 2026-10-19:
    10/17 + 10/18 sat open after the 10/19 email went out clean)."""

    def test_closes_today_and_older_not_newer(self):
        from unittest import mock
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "org").mkdir()
            for day in ("2026-10-17", "2026-10-18", "2026-10-19", "2026-10-20"):
                (root / "org" / f"{day}.alerted").write_text("")
            closed = []
            from automations.shared import incident_thread as it
            with mock.patch.object(A, "STATE_DIR", root), \
                    mock.patch.object(it, "ensure_closed",
                                      side_effect=lambda k, **kw: closed.append(k) or True):
                A._close(A.ORG, dt.date(2026, 10, 19))
            self.assertEqual(closed, ["board-autosend-org-2026-10-17",
                                      "board-autosend-org-2026-10-18",
                                      "board-autosend-org-2026-10-19"])
            left = sorted(p.name for p in (root / "org").iterdir())
            self.assertEqual(left, ["2026-10-20.alerted"])


class CaptainOnlyNames(unittest.TestCase):
    def test_a_name_only_in_a_captain_box_is_not_a_new_owner(self):
        grid = [["", "Owner"], ["1", "Chan Park"],
                ["", "BLAKE'S CAPTAIN TEAM"], ["CAPTAIN TEAM", ""],
                ["1", "Blake Welle"],
                ["BLAKE CAPTAINSHIP", "", "Total for week"],
                ["1", "Blake Welle"],
                ["TRANG'S ORG", "", "Total for week"],
                ["1", "Trang Canavan"]]
        self.assertEqual(A.owner_names(grid),
                         {A._norm("Chan Park"), A._norm("Trang Canavan")})


if __name__ == "__main__":
    unittest.main()


class OwnJobPendingTest(unittest.TestCase):
    """2026-11-11: the Country email was held with
    "country_sales_board_email (PENDING)" — the --check tick ran between the
    --post run building the images and the orchestrator marking that same run
    DONE. The email's own job is judged by its images (checked later in judge),
    never by its status; a FAILED own run still holds."""

    def judge_clean(self, own_status):
        rid = "country_sales_board_email"
        state = {"reports": {"country_sales_board": {"status": "DONE"},
                             rid: {"status": own_status}}}
        t = A.Target(key="country", name="Country Sales Board",
                     report_id="country-sales-board-email",
                     images=lambda d: [], grid=lambda: [])
        seen = {}

        def visual(new, prior):
            raise AssertionError("not reached")

        with mock.patch.object(A.wr, "_state", return_value=state), \
                mock.patch.object(A.wr, "dependency_closure",
                                  return_value=["country_sales_board", rid]), \
                mock.patch.object(A.wr, "_scheduled_today",
                                  return_value={"country_sales_board", rid}), \
                mock.patch.object(A.wr, "is_travel_day", return_value=False):
            v = A.judge(t, THU, {}, tableau=lambda: [], names=lambda: set(),
                        visual=visual, verbose=False)
        return [r for r in v.blocked if "not clean" in r]

    def test_own_job_still_pending_does_not_hold(self):
        self.assertEqual(self.judge_clean("PENDING"), [])

    def test_own_job_failed_still_holds(self):
        self.assertTrue(self.judge_clean("FAILED"))


class EmptyJeTest(unittest.TestCase):
    """Eve 2026-12-12: JE empty in Tableau held the Org and Country emails four
    days running. It no longer does; anything else missing still holds."""

    JE = ["section: Retail JE"]

    def judge(self, target, *, missing=None, manifest=None, empty=True,
              status="INCOMPLETE", alerts=(), other="DONE"):
        missing = self.JE if missing is None else missing
        manifest = missing if manifest is None else manifest
        state = {"reports": {
            "org_sales_board": {"status": status, "missing": missing},
            "other_board": {"status": other},
            target.report_id: {"status": "PENDING"}},
            "failure_alerts_sent": list(alerts)}
        seen = {}

        def visual(t, day, new, *, prior=(), late=()):
            seen["late"] = A.late_sections(late)
            return {"ok": True, "issues": []}

        with tempfile.TemporaryDirectory() as tmp:
            f = Fake(Path(tmp), SAT)
            t = dataclasses.replace(target, images=f.images, grid=lambda: GRID,
                                    totals=lambda d: [], short_sections=None)
            chain = ["org_sales_board", "other_board", t.report_id]
            with mock.patch.object(A.wr, "_state", return_value=state), \
                    mock.patch.object(A, "STATE_DIR", Path(tmp) / "st"), \
                    mock.patch.object(A.wr, "dependency_closure",
                                      return_value=chain), \
                    mock.patch.object(A.wr, "_scheduled_today",
                                      return_value=set(chain)), \
                    mock.patch.object(A.wr, "is_travel_day",
                                      return_value=False), \
                    mock.patch.object(A.wr, "_healed", return_value=False), \
                    mock.patch.object(A, "visual_review", visual), \
                    mock.patch("automations.shared.run_manifest.read_manifest",
                               return_value={"failed": manifest, "run_ts":
                                             f"{SAT}T05:34:00"}), \
                    mock.patch("automations.org_sales_board.je_pull.empty_on",
                               return_value=empty):
                v = A.judge(t, SAT, {}, tableau=lambda: [], verbose=False)
        return v, seen

    def test_empty_je_does_not_hold_org_or_country(self):
        for t in (A.ORG, A.COUNTRY):
            v, seen = self.judge(t, alerts=["org_sales_board"])
            self.assertTrue(v.send, v.reasons())
            self.assertEqual(seen["late"], ["Retail JE"])

    def test_je_broken_some_other_way_still_holds(self):
        self.assertFalse(self.judge(A.ORG, empty=False)[0].send)

    def test_another_section_missing_still_holds(self):
        two = self.JE + ["section: B2B"]
        self.assertFalse(self.judge(A.ORG, missing=two)[0].send)
        self.assertFalse(self.judge(A.ORG, manifest=two)[0].send)

    def test_a_failed_board_still_holds(self):
        self.assertFalse(self.judge(A.ORG, status="FAILED")[0].send)

    def test_another_report_failing_still_holds(self):
        self.assertFalse(self.judge(A.COUNTRY, other="FAILED")[0].send)

    def test_headcount_is_unchanged(self):
        self.assertFalse(A.HEADCOUNT.skip_empty_je)


class HeadcountTargetTest(unittest.TestCase):
    """Org Active Headcount joined the auto-send 2026-11-18 (Eve: no gate, same
    rules — something wrong or suspicious does not go out on its own)."""

    def test_headcount_is_owned_by_the_auto_check(self):
        self.assertIs(A.TARGETS["headcount"], A.HEADCOUNT)
        self.assertEqual(A.HEADCOUNT.report_id, "org_active_headcount_email")
        # JE is behind every morning and the fill carries its last number.
        self.assertIn("justenergyrtl", [m for m, _ in A.HEADCOUNT.no_wait_sources])
        self.assertEqual(A.HEADCOUNT.sections, ())

    def test_owners_come_off_the_daily_block(self):
        g = [["Ongoing", "", "monday", "tuesday", "wednesday", "thursday",
              "friday", "saturday", "sunday"],
             ["", "", "11/16", "11/17"],
             ["", "Chan Park", "5", "6"],
             ["", "Wayne Rude", "3", "3"],
             ["Totals", "", "8", "9"]]
        self.assertEqual(A.headcount_owners(g), {"Chan Park", "Wayne Rude"})
        # the sales-board reader needs a rank in col A — it would see nobody
        self.assertEqual(A.owner_names(g), set())

    def test_totals_mismatch_becomes_a_reason(self):
        with mock.patch("automations.org_active_headcount.email_send."
                        "totals_mismatch", return_value=["Monday: 457 vs 516"]), \
                mock.patch.object(A, "_headcount_grid", return_value=[]):
            self.assertEqual(A._headcount_totals(THU),
                             ["totals disagree — Monday: 457 vs 516"])

    def test_visual_check_is_told_it_is_a_headcount_board(self):
        tmp = Path(tempfile.mkdtemp())
        p = tmp / "b.png"
        p.write_bytes(b"x" * 500)
        t = A.Target("headcount", "Org Active Headcount", "x",
                     lambda d: [("board", p)], lambda: [],
                     notes=A.HEADCOUNT_NOTES, day_behind=False)
        text = A._visual_content(t, THU, [])[0]["text"]
        self.assertIn("HEADCOUNT BOARD", text)
        self.assertIn("DAY_BEHIND: (none)", text)


class UpstreamStillRunningTest(unittest.TestCase):
    """2026-11-20: org_sales_board was STILL_TRYING (waiting on Tableau) at
    9:15 CT and the Org email held + tagged Eve. An upstream board that has
    not finished is a late source: wait quietly, rebuild once at the cutoff.
    A FAILED upstream still holds."""

    def judge_at(self, up_status, hour):
        rid = "org_sales_board_email"
        state = {"reports": {"org_sales_board": {"status": up_status},
                             "all_campaigns_board": {"status": "PENDING"},
                             rid: {"status": "PENDING"}}}
        t = A.Target(key="org", name="Org Sales Board", report_id=rid,
                     images=lambda d: [], grid=lambda: [],
                     tableau_deadline=A.ORG_TABLEAU_DEADLINE)
        chain = ["org_sales_board", "all_campaigns_board", rid]

        def visual(new, prior):
            raise AssertionError("not reached")

        with mock.patch.object(A.wr, "_state", return_value=state), \
                mock.patch.object(A.wr, "dependency_closure",
                                  return_value=chain), \
                mock.patch.object(A.wr, "_scheduled_today",
                                  return_value=set(chain)), \
                mock.patch.object(A.wr, "is_travel_day", return_value=False), \
                mock.patch.object(A, "_ct_now", lambda: dt.datetime.combine(
                    THU, dt.time(hour))):
            return A.judge(t, THU, {}, tableau=lambda: [],
                           names=lambda: set(), visual=visual, verbose=False)

    def test_still_trying_before_cutoff_waits_quietly(self):
        v = self.judge_at("STILL_TRYING", 7)
        self.assertTrue(v.waiting)
        self.assertEqual(v.blocked, [])

    def test_still_trying_after_cutoff_rebuilds_once(self):
        v = self.judge_at("STILL_TRYING", 9)
        self.assertEqual(v.blocked, [])
        self.assertEqual(v.fixable, [A.TABLEAU_DEADLINE_REBUILD])

    def test_failed_upstream_still_holds(self):
        v = self.judge_at("FAILED", 9)
        self.assertTrue(any("not clean" in r for r in v.blocked))


class LateAskTest(unittest.TestCase):
    """Eve 2026-12-08: the 12/7 Org email went out at the cutoff on a
    half-loaded Monday ("This is off" — Rafael, to the whole distro). Still
    late at the cutoff = ask her (link + tag); wait = it goes by itself once
    the numbers are in; ✅ = it goes now and an update follows once they are."""

    LATE = ["D2D1-PAGERV4 (data only through 2026-10-06)"]
    setUp = AutoSendTest.setUp
    run_once = AutoSendTest.run_once
    seed_roster = AutoSendTest.seed_roster
    _at = AutoSendTest._at

    def _org(self, f):
        f.target.tableau_deadline = A.ORG.tableau_deadline
        f.target.no_wait_sources = A.ORG.no_wait_sources
        f.target.ask_when_late = True

    def _to_ask(self, f, **kw):
        with self._at(THU, 7):
            self.assertEqual(self.run_once(f, THU, **kw), 1)
            self.assertEqual(f.calls, [])          # before the cutoff: quiet
        with self._at(THU, 8):
            self.assertEqual(self.run_once(f, THU, **kw), 1)
            self.assertEqual(f.kinds(), ["rebuild"])   # latest numbers first
            f.calls.clear()
            self.assertEqual(self.run_once(f, THU, **kw), 1)

    def test_org_is_the_one_that_asks(self):
        self.assertTrue(A.ORG.ask_when_late)
        self.assertFalse(A.COUNTRY.ask_when_late)

    def test_still_late_at_the_cutoff_asks_and_does_not_send(self):
        f = Fake(self.tmp, THU)
        self._org(f)
        self.seed_roster(f)
        self._to_ask(f, tableau=self.LATE)
        self.assertEqual(f.kinds(), ["post", "reply"])
        self.assertIn(A.LATE_ASK_MARK, f.calls[1][1])
        self.assertIn("<@EVE>", f.calls[1][1])
        self.assertNotIn("send", f.kinds())
        self.assertFalse(self.alert.called)       # no corrections ticket

    def test_wait_numbers_come_in_rebuilds_and_sends_on_its_own(self):
        f = Fake(self.tmp, THU)
        self._org(f)
        self.seed_roster(f)
        self._to_ask(f, tableau=self.LATE)
        f.calls.clear()
        with self._at(THU, 10):
            self.assertEqual(self.run_once(f, THU), 1)
            self.assertEqual(f.kinds(), ["rebuild"])
            f.calls.clear()
            self.assertEqual(self.run_once(f, THU), 0)
        self.assertIn("send", f.kinds())

    def test_a_short_section_counts_as_late(self):
        f = Fake(self.tmp, THU)
        self._org(f)
        self.seed_roster(f)
        short = ["Retail NL looks half-loaded: 8 on Monday vs 69"]
        self._to_ask(f, short=lambda: list(short))
        self.assertIn("Retail NL", f.calls[-1][1])
        self.assertNotIn("send", f.kinds())

    def test_without_ask_the_old_rule_still_sends_at_the_cutoff(self):
        f = Fake(self.tmp, THU)
        self._org(f)
        f.target.ask_when_late = False
        self.seed_roster(f)
        with self._at(THU, 8):
            self.run_once(f, THU, tableau=self.LATE)
            f.calls.clear()
            self.assertEqual(self.run_once(f, THU, tableau=self.LATE), 0)
        self.assertIn("send", f.kinds())

    # ---- ✅ while late -> one update once the numbers are in ----------------
    def _update(self, f, late=(), short=(), visual=None):
        return A.send_update_when_caught_up(
            f.target, THU, self.hooks_with_resend(f),
            clean=lambda: (True, "clean"), tableau=lambda: list(late),
            short=lambda: list(short),
            visual=visual or (lambda: {"ok": True, "issues": []}),
            verbose=False)

    def hooks_with_resend(self, f):
        h = f.hooks()
        h.resend = lambda: f.calls.append(("resend",)) or 0
        return h

    def test_checkmark_while_late_sends_one_update_when_caught_up(self):
        f = Fake(self.tmp, THU)
        self._org(f)
        self.seed_roster(f)
        self._to_ask(f, tableau=self.LATE)
        A.record_manual_send(f.target, THU)          # Eve's ✅ path
        self.assertTrue(A.load_state(f.target, THU).get("sent_while_late"))
        f.calls.clear()
        self.assertEqual(self._update(f, late=self.LATE), 1)
        self.assertEqual(f.calls, [])                # still late: quiet
        self.assertEqual(self._update(f), 1)
        self.assertEqual(f.kinds(), ["rebuild"])
        f.calls.clear()
        self.assertEqual(self._update(f), 0)
        self.assertEqual(f.kinds(), ["resend", "reply"])
        self.assertIn(A.UPDATE_SENT_MARK, f.calls[1][1])
        f.calls.clear()
        self.assertEqual(self._update(f), 0)         # once
        self.assertEqual(f.calls, [])

    def test_a_clean_send_never_sends_an_update(self):
        f = Fake(self.tmp, THU)
        self.seed_roster(f)
        self.assertEqual(self.run_once(f, THU), 0)
        f.calls.clear()
        self.assertEqual(self._update(f), 0)
        self.assertEqual(f.calls, [])

    def test_update_with_a_real_problem_is_held_and_says_so(self):
        f = Fake(self.tmp, THU)
        A.expect_update(f.target, THU, "by hand")
        self._update(f)                              # rebuild
        f.calls.clear()
        bad = lambda: {"issues": [{"image": 1, "section": "BOX",
                                   "problem": "#REF!", "severity": "blocker"}]}
        self.assertEqual(self._update(f, visual=bad), 1)
        self.assertEqual(f.kinds(), ["reply"])
        self.assertIn(A.UPDATE_HELD_MARK, f.calls[0][1])
        f.calls.clear()
        self.assertEqual(self._update(f), 0)         # said once, not resent
        self.assertEqual(f.calls, [])

    # ---- the short-section reader ------------------------------------------
    def test_short_sections_compares_the_same_weekday(self):
        g = [["Retail NL", "", "Monday", "Tuesday", "RUNNING WEEK TOTALS"],
             ["1", "Ann", "8", "0", "8"],
             ["Totals", "", "8", "0", "8"],
             ["Last Week", "", "69", "8", "77"],
             ["ATT Fiber Team", "", "Monday", "Tuesday", "RUNNING WEEK TOTALS"],
             ["Totals", "", "191", "0", "191"],
             ["Last Week", "", "220", "225", "445"],
             ["Verizon", "", "Monday", "Tuesday", "RUNNING WEEK TOTALS"],
             ["Totals", "", "0", "0", "0"],
             ["Last Week", "", "23", "24", "47"],
             ["B2B", "", "Monday", "Tuesday", "RUNNING WEEK TOTALS"],
             ["Totals", "", "2", "0", "2"],
             ["Last Week", "", "9", "4", "13"]]
        ranges = [("s1", "A1:E4"), ("s2", "A5:E7"), ("s3", "A8:E10"),
                  ("s4", "A11:E13")]
        from automations.org_sales_board import screenshot_email as se
        with mock.patch.object(se, "_daily_section_ranges", lambda g: ranges):
            out = A.short_sections(g, dt.date(2026, 12, 7), skip=("verizon",))
        self.assertEqual(len(out), 1)                # Fiber fine, Verizon
        self.assertIn("Retail NL", out[0])           # skipped, B2B too small
        self.assertIn("8", out[0])
        self.assertIn("69", out[0])



class HoldUpdateTest(unittest.TestCase):
    setUp = AutoSendTest.setUp

    def test_hold_pauses_the_update_until_released(self):
        f = Fake(self.tmp, THU)
        A.expect_update(f.target, THU, "by hand")
        A.hold_update(f.target, THU, "paused")
        h = f.hooks()
        h.resend = lambda: f.calls.append(("resend",)) or 0
        kw = dict(clean=lambda: (True, ""), tableau=lambda: [],
                  short=lambda: [], visual=lambda: {"issues": []},
                  verbose=False)
        self.assertEqual(A.send_update_when_caught_up(f.target, THU, h, **kw), 0)
        self.assertEqual(f.calls, [])
        A.expect_update(f.target, THU, "released")
        A.send_update_when_caught_up(f.target, THU, h, **kw)
        self.assertEqual(f.kinds(), ["rebuild"])
