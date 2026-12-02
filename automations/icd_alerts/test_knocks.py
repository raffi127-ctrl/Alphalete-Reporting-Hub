"""Offline tests for the OwnerVille grid read. No browser, no network.

The stub page returns what the real one returns -- a header list and a list of
cell lists -- so these pin the part that turns a DataTables grid into rows: the
bit that has silently published 2 reps of 22 elsewhere in this repo.
"""
from __future__ import annotations

import datetime as dt
import re
import unittest

from automations.shared import ownerville_knocks as K


class _Page:
    """The two evaluate() shapes read_rows depends on, and nothing else."""

    def __init__(self, headers, rows):
        self.headers, self.rows = headers, rows

    def wait_for_function(self, *a, **kw):
        return None

    def wait_for_timeout(self, *a, **kw):
        return None

    def evaluate(self, script, *args):
        if "thead" in script:
            return list(self.headers)
        if "_processing" in script:
            return len(self.rows)
        if "tbody tr" in script:
            return [list(r) for r in self.rows]
        return []


class ReadRowsTests(unittest.TestCase):
    HEADERS = ["Rep", "Total Knocks", "No answer", "Sale"]

    def test_rows_are_keyed_by_the_grids_own_headers(self):
        page = _Page(self.HEADERS, [["Ana Griffin", "42", "30", "2"]])
        rows = K.read_rows(page, log=lambda *_: None)
        self.assertEqual(rows, [{"rep": "Ana Griffin", "total knocks": "42",
                                 "no answer": "30", "sale": "2"}])

    def test_blank_rows_are_dropped(self):
        """DataTables renders a 'no data available' row that is not a rep."""
        page = _Page(self.HEADERS, [["", "", "", ""],
                                    ["Ian Rodriguez", "10", "8", "1"]])
        rows = K.read_rows(page, log=lambda *_: None)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["rep"], "Ian Rodriguez")

    def test_an_empty_day_is_rows_not_an_error(self):
        """Nobody has knocked yet is a real answer every single morning."""
        page = _Page(self.HEADERS, [])
        self.assertEqual(K.read_rows(page, log=lambda *_: None), [])

    def test_a_grid_that_never_built_is_an_error_not_an_empty_day(self):
        """No headers means the page is not the grid -- almost always a
        sign-in that did not go through. Reporting it as a quiet day is how an
        office silently stops having a board."""
        page = _Page([], [])
        with self.assertRaises(K.OwnervilleError):
            K.read_rows(page, log=lambda *_: None)

    def test_extra_cells_beyond_the_headers_do_not_crash(self):
        page = _Page(self.HEADERS, [["Ana", "1", "2", "3", "surprise"]])
        rows = K.read_rows(page, log=lambda *_: None)
        self.assertEqual(rows[0]["sale"], "3")

    def test_short_rows_do_not_crash(self):
        page = _Page(self.HEADERS, [["Ana", "1"]])
        rows = K.read_rows(page, log=lambda *_: None)
        self.assertEqual(rows[0], {"rep": "Ana", "total knocks": "1"})

    def test_headers_are_normalised_so_spacing_changes_do_not_break_us(self):
        page = _Page(["Rep", "Total   Knocks "], [["Ana", "5"]])
        rows = K.read_rows(page, log=lambda *_: None)
        self.assertIn("total knocks", rows[0])


class HeaderIndexTests(unittest.TestCase):
    def test_index_maps_normalised_header_to_position(self):
        page = _Page(["Rep", "Total Knocks", "Sale"], [])
        self.assertEqual(K.header_index(page),
                         {"rep": 0, "total knocks": 1, "sale": 2})

    def test_missing_table_yields_an_empty_index(self):
        self.assertEqual(K.header_index(_Page([], [])), {})


if __name__ == "__main__":
    unittest.main()


class CadenceTests(unittest.TestCase):
    """Per-destination cadence: the owners' room every 15 minutes and the rep
    channel once an hour is a normal answer, so 'is this due?' is a question
    about ONE room and its own last post."""

    def setUp(self):
        from automations.icd_alerts import knocks_post as KP
        self.KP = KP
        self.now = dt.datetime(2026, 9, 11, 15, 0)

    def test_never_posted_is_due(self):
        """So an approval takes effect on the next tick, not an hour later."""
        self.assertTrue(self.KP.is_due({"cadence_min": 60}, None, self.now))

    def test_interval_waits_its_full_cadence(self):
        last = self.now - dt.timedelta(minutes=45)
        self.assertFalse(self.KP.is_due({"cadence_min": 60}, last, self.now))
        self.assertTrue(self.KP.is_due({"cadence_min": 30}, last, self.now))

    def test_two_rooms_on_one_office_are_judged_separately(self):
        last_hourly = self.now - dt.timedelta(minutes=20)
        self.assertTrue(self.KP.is_due({"cadence_min": 15}, last_hourly, self.now))
        self.assertFalse(self.KP.is_due({"cadence_min": 60}, last_hourly, self.now))

    def test_fixed_times_fire_just_after_a_slot(self):
        at_slot = dt.datetime(2026, 9, 11, 14, 5)
        self.assertTrue(self.KP.is_due({"cadence_min": 0}, None, at_slot))

    def test_fixed_times_do_not_fire_twice_for_one_slot(self):
        at_slot = dt.datetime(2026, 9, 11, 14, 5)
        already = dt.datetime(2026, 9, 11, 14, 1)
        self.assertFalse(self.KP.is_due({"cadence_min": 0}, already, at_slot))

    def test_fixed_times_are_quiet_between_slots(self):
        between = dt.datetime(2026, 9, 11, 16, 0)
        self.assertFalse(self.KP.is_due({"cadence_min": 0}, None, between))


class FieldHoursTests(unittest.TestCase):
    def setUp(self):
        from automations.icd_alerts import knocks_post as KP
        from automations.icd_alerts import offices as O
        self.KP, self.office = KP, O.get("kash")

    def test_sunday_is_off_for_everyone(self):
        self.assertFalse(self.KP.in_field_hours(
            self.office, dt.datetime(2026, 9, 13, 15, 0)))

    def test_a_weekday_afternoon_is_in(self):
        self.assertTrue(self.KP.in_field_hours(
            self.office, dt.datetime(2026, 9, 11, 15, 0)))

    def test_a_weekday_morning_is_out(self):
        self.assertFalse(self.KP.in_field_hours(
            self.office, dt.datetime(2026, 9, 11, 9, 0)))

    def test_saturday_ends_earlier_than_a_weekday(self):
        self.assertTrue(self.KP.in_field_hours(
            self.office, dt.datetime(2026, 9, 12, 17, 0)))
        self.assertFalse(self.KP.in_field_hours(
            self.office, dt.datetime(2026, 9, 12, 21, 0)))


class ClockTests(unittest.TestCase):
    def test_twelve_hour_clock_without_a_gnu_extension(self):
        from automations.icd_alerts.knocks_post import _clock
        self.assertEqual(_clock(dt.datetime(2026, 9, 11, 20, 5)), "8:05 PM")
        self.assertEqual(_clock(dt.datetime(2026, 9, 11, 0, 30)), "12:30 AM")
        self.assertEqual(_clock(dt.datetime(2026, 9, 11, 12, 0)), "12:00 PM")


class MapTests(unittest.TestCase):
    """The re-key is the part that decides WHICH BOARD gets drawn, because
    knocks_shape() reads the row's KEYS. Flattening every office onto one
    fixed set of fields would draw a plausible-looking board with every
    disposition blank."""

    FIBER = {"id": "101", "rep": "Ana Griffin", "total knocks": "42",
             "no answer": "30", "talk to - not interested": "5",
             "presentation – not interested": "2", "come back": "3",
             "sale": "2", "do not knock": "0", "first knock": "1:35 PM",
             "last knock": "7:42 PM"}
    WIRELESS = {"id": "201", "rep": "Ian", "total knocks": "20",
                "no answer": "10", "not interested": "4", "come back": "2",
                "first knock": "2:00 PM", "last knock": "8:00 PM"}

    def setUp(self):
        from automations.icd_alerts import knocks_map as M
        from automations.total_knocks import pull as TP
        self.M, self.TP = M, TP

    def test_a_fiber_office_reads_as_the_house_board(self):
        self.assertEqual(self.M.shape_of(self.M.to_rows([self.FIBER])), "house")

    def test_a_wireless_office_keeps_its_own_shape(self):
        self.assertEqual(self.M.shape_of(self.M.to_rows([self.WIRELESS])),
                         "wireless")

    def test_total_talk_to_is_calculated_for_the_split(self):
        row = self.M.to_rows([self.FIBER])[0]
        self.assertEqual(row[self.TP.COL_TOTAL_TALK_TO], 12)

    def test_total_talk_to_is_NOT_invented_without_the_split(self):
        """A wireless grid has Come Back and none of the other four. Summing
        'the parts that happen to be here' publishes a number that is wrong in
        the believable direction."""
        row = self.M.to_rows([self.WIRELESS])[0]
        self.assertNotIn(self.TP.COL_TOTAL_TALK_TO, row)

    def test_counts_become_ints_and_times_stay_text(self):
        row = self.M.to_rows([self.FIBER])[0]
        self.assertEqual(row[self.TP.COL_TOTAL_KNOCKS], 42)
        self.assertEqual(row[self.TP.COL_FIRST_KNOCK], "1:35 PM")

    def test_gaps_merge_by_badge_id(self):
        rows = self.M.to_rows(
            [self.FIBER], [{"id": "101", "gaps": "3", "totalGapMinutes": 47}])
        self.assertEqual(rows[0][self.TP.COL_GAPS], 3)
        self.assertEqual(rows[0][self.TP.COL_TOTAL_GAPS], 47)

    def test_a_rep_with_no_tracker_row_keeps_gaps_BLANK_not_zero(self):
        """'Did not clock in' and 'stood still for zero minutes' are different
        facts, and the board draws them differently."""
        rows = self.M.to_rows([self.FIBER], [{"id": "999", "gaps": "1"}])
        self.assertNotIn(self.TP.COL_GAPS, rows[0])

    def test_a_totals_line_is_not_a_person(self):
        rows = self.M.to_rows([self.FIBER, {"rep": "TOTAL", "total knocks": "42"}])
        self.assertEqual(len(rows), 1)

    def test_gaps_phrase_is_parsed_as_a_count(self):
        self.assertEqual(self.M._gaps_count("3 gaps"), 3)
        self.assertEqual(self.M._gaps_count(""), 0)


class TalkToEveryCampaignTests(unittest.TestCase):
    """Total Talk To must be computed for EVERY shape whose board draws the
    column -- not just fiber's.

    THE BUG THIS PINS (2026-09-15). to_rows() tested for fiber's
    'Talk To - Not Interested' and nothing else, so on the relay path a B2B
    Box / B2B AT&T / Energy Wells office drew a blank 'Total Talk to', a blank
    "Talk To's per Rep", and an OFFICE TOTAL line reading 0 and 0.0% -- the
    believable-wrong number, on Ryan's board, whose knocks board is his
    office's entire product.
    """

    BOX = {"id": "101", "rep": "Jane Doe", "total leads knocked": "120",
           "total knocks": "140", "first knock": "9:05 AM",
           "last knock": "6:40 PM", "talked to": "18",
           "owner talked to": "7", "not interested": "9",
           "contract signed": "2", "bill collected - no sale": "1",
           "come back": "4", "am come back": "3", "corp - no opp": "11",
           "do not disturb": "2", "inaccessible": "6", "inaccurate lead": "5"}

    def setUp(self):
        from automations.icd_alerts import knocks_map as M
        from automations.total_knocks import pull as TP
        from automations.total_knocks import render as R
        self.M, self.TP, self.R = M, TP, R

    def test_box_totals_its_own_nine_buckets(self):
        row = self.M.to_rows([self.BOX])[0]
        self.assertEqual(self.M.shape_of([row]), self.R.SHAPE_B2B_BOX)
        # 18 + 7 + 9 + 2 + 1 + 4 + 3 + 11 + 2. Inaccessible and Inaccurate
        # Lead are NOT in it -- nobody was talked to at either.
        self.assertEqual(row[self.TP.COL_TOTAL_TALK_TO], 57)

    def test_talk_to_excludes_the_no_contact_buckets(self):
        """The three Ryan asked to subtract are the ones already left out."""
        parts = self.M.talk_to_parts(self.M.to_rows([self.BOX])[0])
        for absent in (self.TP.COL_INACCESSIBLE,
                       self.TP.COL_B2B_INACCURATE_LEAD):
            self.assertNotIn(absent, parts)
        # Corp - No Opp IS counted today: someone answered the door.
        self.assertIn(self.TP.COL_BOX_CORP_NO_OPP, parts)

    def test_every_board_that_draws_the_column_can_fill_it(self):
        """The invariant. A shape whose HEADERS carry 'Total Talk to' and
        whose rows cannot produce it is a blank column waiting to happen."""
        draws = {
            self.R.SHAPE_HOUSE:      self.R.COMBINED_KNOCKS_HEADERS,
            self.R.SHAPE_ENERGYWELL: self.R.ENERGYWELL_KNOCKS_HEADERS,
            self.R.SHAPE_B2B_ATT:    self.R.B2B_ATT_KNOCKS_HEADERS,
            self.R.SHAPE_B2B_BOX:    self.R.B2B_BOX_KNOCKS_HEADERS,
            self.R.SHAPE_WIRELESS:   self.R.WIRELESS_KNOCKS_HEADERS,
        }
        parts = self.M._parts_by_shape()
        for shape, headers in draws.items():
            with self.subTest(shape=shape):
                self.assertEqual(self.TP.COL_TOTAL_TALK_TO in headers,
                                 shape in parts)


class EmptyGridTests(unittest.TestCase):
    """DataTables' empty state is ONE cell spanning the table, carrying real
    text. An all-cells-blank test misses it and it arrives looking exactly
    like a rep whose name is that sentence -- read off the live grid on a
    legitimately quiet morning, 2026-09-11."""

    HEADERS = ["ID", "Rep", "Total Knocks", "No answer", "Sale", "Come Back"]

    def test_the_empty_state_row_is_not_a_rep(self):
        page = _Page(self.HEADERS, [["No data available in table"]])
        self.assertEqual(K.read_rows(page, log=lambda *_: None), [])

    def test_other_empty_state_wordings_too(self):
        for text in ("No matching records found", "No records found",
                     "Nothing found"):
            page = _Page(self.HEADERS, [[text]])
            self.assertEqual(K.read_rows(page, log=lambda *_: None), [], text)

    def test_a_real_short_row_is_still_kept(self):
        """A genuine rep row that happens to be short must survive."""
        page = _Page(self.HEADERS, [["7", "Ana Griffin", "12"]])
        rows = K.read_rows(page, log=lambda *_: None)
        self.assertEqual(rows[0]["rep"], "Ana Griffin")

    def test_a_full_width_row_is_never_second_guessed(self):
        page = _Page(self.HEADERS, [["7", "No answer", "1", "2", "3", "4"]])
        self.assertEqual(len(K.read_rows(page, log=lambda *_: None)), 1)


class PerOfficeHoursTests(unittest.TestCase):
    """Each office carries its own window. A single org-wide one posted into
    both of these offices' quiet time (Megan supplied the real hours
    2026-09-12): Kash's Saturday starts 45 minutes earlier than Cyrus's and
    ends an hour later."""

    def setUp(self):
        from automations.icd_alerts import offices as O
        self.O, self.kash, self.cyrus = O, O.get("kash"), O.get("cyrus")

    # DERIVED FROM THE ROW, NOT TYPED IN AGAIN. These used to assert the
    # literal 13:30-20:30 Megan relayed on 2026-09-12, so correcting an
    # office's hours to what its reps actually work broke four tests that
    # were not about the change at all. The behaviour worth pinning is that
    # each office's OWN window is the one honoured -- that survives every
    # legitimate correction, which is the point.
    @staticmethod
    def _at(day: dt.date, hhmm: str, plus: int = 0):
        h, m = (int(x) for x in hhmm.split(":"))
        return dt.datetime.combine(day, dt.time(h, m)) + dt.timedelta(minutes=plus)

    def test_each_office_gets_its_own_weekday_window(self):
        friday = dt.date(2026, 9, 11)
        for o in (self.kash, self.cyrus):
            self.assertTrue(self.O.in_field_hours(o, self._at(friday, o.day_start)),
                            "%s is out at its own start" % o.key)
            self.assertTrue(self.O.in_field_hours(o, self._at(friday, o.day_end)),
                            "%s is out at its own end" % o.key)
            self.assertFalse(self.O.in_field_hours(o, self._at(friday, o.day_end, 1)))
            self.assertFalse(self.O.in_field_hours(o, self._at(friday, o.day_start, -1)))

    def test_each_office_gets_its_own_saturday_window(self):
        sat = dt.date(2026, 9, 12)
        for o in (self.kash, self.cyrus):
            self.assertTrue(self.O.in_field_hours(o, self._at(sat, o.sat_start)))
            self.assertTrue(self.O.in_field_hours(o, self._at(sat, o.sat_end)))
            self.assertFalse(self.O.in_field_hours(o, self._at(sat, o.sat_end, 1)))
            self.assertFalse(self.O.in_field_hours(o, self._at(sat, o.sat_start, -1)))

    def test_saturdays_genuinely_differ(self):
        """The reason the window is per-office at all. If these ever converge,
        one shared Saturday would do and this whole field is overhead."""
        self.assertNotEqual((self.kash.sat_start, self.kash.sat_end),
                            (self.cyrus.sat_start, self.cyrus.sat_end))
        # And the difference is real at the boundary, not just on paper.
        sat = dt.date(2026, 9, 12)
        earliest = min(self.kash.sat_start, self.cyrus.sat_start)
        first_out = (self.cyrus if self.kash.sat_start == earliest else self.kash)
        first_in = self.kash if first_out is self.cyrus else self.cyrus
        self.assertTrue(self.O.in_field_hours(first_in, self._at(sat, earliest)))
        self.assertFalse(self.O.in_field_hours(first_out, self._at(sat, earliest)))

    def test_sunday_is_off_for_everyone(self):
        for o in (self.kash, self.cyrus):
            self.assertFalse(self.O.in_field_hours(o, dt.datetime(2026, 9, 13, 15, 0)))

    def test_the_board_asks_the_same_question_as_the_roster(self):
        """knocks_post must not keep its own idea of when an office is out."""
        from automations.icd_alerts import knocks_post as KP
        when = dt.datetime(2026, 9, 12, 16, 30)
        self.assertEqual(KP.in_field_hours(self.cyrus, when),
                         self.O.in_field_hours(self.cyrus, when))


class FirstKnockGreenTests(unittest.TestCase):
    """First knock goes green against the OFFICE's start, on THAT day.

    A flat 1:30 PM target greened every Saturday first-knock on every board,
    because no office starts at 1:30 on a Saturday (Megan 2026-09-12: "if the
    office is set to start at 10:15 then first knock being green at 10:15 or
    sooner")."""

    def setUp(self):
        from automations.total_knocks import render as R
        from automations.icd_alerts import offices as O
        self.R, self.O = R, O
        self.sat, self.fri = dt.date(2026, 9, 12), dt.date(2026, 9, 11)

    @staticmethod
    def _minutes(hhmm: str) -> int:
        h, m = (int(x) for x in hhmm.split(":"))
        return h * 60 + m

    def test_saturday_uses_the_saturday_start(self):
        for key in ("kash", "cyrus"):
            o = self.O.get(key)
            self.assertEqual(self.R.first_knock_target(o, self.sat),
                             self._minutes(o.sat_start),
                             "%s's Saturday target is not its Saturday start"
                             % key)

    def test_weekdays_use_the_weekday_start(self):
        for key in ("kash", "cyrus"):
            o = self.O.get(key)
            self.assertEqual(self.R.first_knock_target(o, self.fri),
                             self._minutes(o.day_start))

    def test_saturday_and_weekday_targets_are_not_the_same(self):
        """The bug this class exists for: a flat 1:30pm target greened every
        Saturday first knock on every board."""
        for key in ("kash", "cyrus"):
            o = self.O.get(key)
            self.assertNotEqual(self.R.first_knock_target(o, self.sat),
                                self.R.first_knock_target(o, self.fri))

    def test_an_office_with_no_hours_keeps_the_old_flat_target(self):
        """Every board we do not hold hours for must be unchanged."""
        self.assertEqual(self.R.first_knock_target(None, self.sat),
                         self.R.FIRST_KNOCK_TARGET_MIN)

    def test_a_malformed_start_falls_back_rather_than_crashing(self):
        from automations.icd_alerts.offices import AlertOffice, Channel
        bad = AlertOffice(key="x", owner="O", label="X", channels=(),
                          timezone="America/Chicago", sat_start="not a time")
        self.assertEqual(self.R.first_knock_target(bad, self.sat),
                         self.R.FIRST_KNOCK_TARGET_MIN)


class DoubleBoardTests(unittest.TestCase):
    """An office posting its own board from its own laptop must drop off the
    9 PM end-of-day roster, or its channel gets two boards -- the collision
    that put two in #alphalete-lvl1-chat four minutes apart on 9/3."""

    def test_an_approved_icd_channel_counts_as_already_served(self):
        from automations.knocks_intraday import roster
        from automations.icd_alerts import offices as O
        taken = roster.disposition_channels()
        for key in ("kash", "cyrus"):
            # Only meaningful once that office has been approved somewhere.
            from automations.icd_alerts import post as P
            dests = (P.approved_knocks() or {}).get(key) or []
            for d in dests:
                self.assertIn(d["channel_id"], taken, key)

    def test_the_eod_roster_excludes_them(self):
        from automations.knocks_intraday import roster
        from automations.icd_alerts import post as P
        keys = [getattr(o, "key", o) for o in roster.enrolled("eod")]
        for key in ("kash", "cyrus"):
            if (P.approved_knocks() or {}).get(key):
                self.assertNotIn(key, keys, key)


class ShippedClosureTests(unittest.TestCase):
    """Every module the agent imports must actually be in the package.

    sale_hype.py was not, and it imports LAZILY inside read_day -- so the
    package imported cleanly and would have failed at sweep time on someone
    else's laptop, which is the worst place to find out (2026-09-12)."""

    def test_every_import_the_agent_makes_is_shipped(self):
        import ast
        from pathlib import Path
        from automations.icd_alerts.package import AGENT_FILES
        shipped = set(AGENT_FILES)
        # The builder writes these two itself rather than copying them.
        shipped |= {"automations/__init__.py",
                    "automations/shared/__init__.py"}
        repo = Path(__file__).resolve().parents[2]

        def wanted(module, names):
            """Every repo path an import statement could be reaching for.

            `from pkg import name` is satisfied by the PACKAGE here, on
            purpose: `name` may be an attribute of its `__init__.py` and this
            test cannot tell. The stricter reading -- that a `name` with a
            matching `pkg/name.py` in the repo is a module and must ship --
            is `test_from_package_import_module_is_really_shipped` below,
            which carries the baseline of what that reading already finds.
            """
            out = []
            if module and module.startswith("automations"):
                base = module.replace(".", "/")
                out.append(base + ".py")                  # a module
                out.append(base + "/__init__.py")         # a package
                for n in names:                           # from pkg import mod
                    out.append("%s/%s.py" % (base, n))
            return out

        from automations.icd_alerts.package import HUB_ONLY_IMPORTS

        def nodes_with_function(tree):
            """(node, name of the function it sits in, or None)."""
            stack = [(tree, None)]
            while stack:
                n, fn = stack.pop()
                for c in ast.iter_child_nodes(n):
                    f2 = c.name if isinstance(
                        c, (ast.FunctionDef, ast.AsyncFunctionDef)) else fn
                    yield c, fn
                    stack.append((c, f2))

        missing = []
        for rel in AGENT_FILES:
            if not rel.endswith(".py"):     # ocr_screen.js ships as data
                continue
            tree = ast.parse((repo / rel).read_text())
            for node, fn in nodes_with_function(tree):
                # Named, guarded Hub-only extras: test_resume_walk_ships.
                #
                # EITHER SPELLING. An entry may name the package the `from`
                # clause mentions (`automations.icd_alerts`) or the module it
                # lands on (`automations.icd_alerts.post`), and since this
                # guard started checking submodules the second is the useful
                # one -- it says WHICH module is the Hub's, where the package
                # spelling exempts every import from that package in the same
                # function. Checking only one spelling silently ignored the
                # entries written the other way (2026-12-02).
                if isinstance(node, ast.ImportFrom) and node.module:
                    spellings = {node.module}
                    spellings |= {"%s.%s" % (node.module, a.name)
                                  for a in node.names if a.name != "*"}
                    if any((rel, m, fn) in HUB_ONLY_IMPORTS for m in spellings):
                        continue
                if isinstance(node, ast.ImportFrom):
                    paths = wanted(node.module or "",
                                   [a.name for a in node.names])
                elif isinstance(node, ast.Import):
                    paths = []
                    for a in node.names:
                        paths += wanted(a.name, [])
                else:
                    continue
                if paths and not any(q in shipped for q in paths):
                    missing.append((rel, paths[0]))
        self.assertEqual(sorted(set(missing)), [],
                         "shipped code imports something not in the package")

    def test_nothing_shipped_imports_an_unshipped_module_at_its_TOP_LEVEL(self):
        """The gap the other closure test leaves, found the hard way.

        `test_every_import_the_agent_makes_is_shipped` allows a guarded,
        Hub-only import by (file, module, enclosing function) -- which is
        right for an import inside a branch an office machine never takes.
        A MODULE-LEVEL import has no such escape: the moment anything imports
        that file the import runs, on every machine, and an office box gets
        an ImportError before a line of the step executes.

        Raf's box answered two on-demand passes in a row with exactly that
        (`icd_onboarding.sessions`, then `b2b_dispositions.config`), and
        neither could be seen from the Hub: a step that dies on import writes
        no cell, which is indistinguishable from a step with nothing to
        write. This walks the whole graph instead of waiting for the next
        error, and no entry in HUB_ONLY_IMPORTS excuses a top-level import.
        """
        import ast
        from pathlib import Path
        from automations.icd_alerts.package import AGENT_FILES
        repo = Path(__file__).resolve().parents[2]
        shipped = set(AGENT_FILES)
        bad = []
        for rel in sorted(f for f in shipped if f.endswith(".py")):
            for node in ast.parse((repo / rel).read_text()).body:
                mods = []
                if isinstance(node, ast.ImportFrom) and node.level:
                    # RELATIVE IMPORTS COUNT. `from . import sheets` names no
                    # package and so slipped past the first version of this
                    # test -- which is exactly how `applicant_tracker.sheets`
                    # reached an office box as a module-level import and took
                    # the seed and the no-shows walk down with it.
                    pkg = str(Path(rel).parent).replace("/", ".")
                    base = pkg.rsplit(".", node.level - 1)[0] if node.level > 1 else pkg
                    m0 = "%s.%s" % (base, node.module) if node.module else base
                    mods.append(m0)
                    mods += ["%s.%s" % (m0, a.name) for a in node.names]
                elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("automations"):
                    mods.append(node.module)
                    mods += ["%s.%s" % (node.module, a.name) for a in node.names]
                elif isinstance(node, ast.Import):
                    mods += [a.name for a in node.names if a.name.startswith("automations")]
                for m in mods:
                    cand = m.replace(".", "/") + ".py"
                    if (repo / cand).exists() and cand not in shipped:
                        bad.append((rel, cand))
        self.assertEqual(sorted(set(bad)), [],
                         "a shipped file imports an unshipped module at module "
                         "level -- an office machine cannot get past that")

    def test_the_sale_module_specifically_is_shipped(self):
        from automations.icd_alerts.package import AGENT_FILES
        self.assertIn("automations/shared/sale_hype.py", AGENT_FILES)


class UpdateScriptTests(unittest.TestCase):
    """update.sh carries a HARDCODED file list, generated from AGENT_FILES.
    It went stale the moment a file was added to the package and not to it --
    the update ran, said "up to date", and left the machine without the module
    it needed (2026-09-12)."""

    def _script(self):
        from pathlib import Path
        return (Path(__file__).resolve().parent / "update.sh").read_text()

    def test_the_manifest_matches_what_the_package_ships(self):
        from pathlib import Path
        from automations.icd_alerts.package import AGENT_FILES
        txt = (Path(__file__).resolve().parent / "agent_files.txt").read_text()
        listed = [l.strip() for l in txt.splitlines()
                  if l.strip() and not l.startswith("#")]
        self.assertEqual(set(listed), set(AGENT_FILES),
                         "agent_files.txt has drifted from the package")

    def test_the_script_carries_no_baked_in_list(self):
        """A list inside the script goes stale behind GitHub's CDN cache, and
        a stale update reports success while installing the wrong thing."""
        self.assertNotIn('FILES=(', self._script())
        self.assertIn("agent_files.txt", self._script())

    def test_every_fetch_busts_the_cache(self):
        self.assertIn("?t=$BUST", self._script())

    def test_it_refuses_when_lucy_is_not_installed(self):
        self.assertIn("is not installed on this computer", self._script())

    def test_it_proves_the_agent_still_starts(self):
        """A syntax error in a file we just replaced would otherwise show up
        as silence at the next tick."""
        self.assertIn("import automations.icd_alerts.run", self._script())

    def test_a_failed_download_does_not_half_replace_a_file(self):
        self.assertIn(".new", self._script())


class RafsBoardUnchangedTests(unittest.TestCase):
    """Raf's reports must not change (Megan 2026-09-12). Everything the ICD
    boards needed was added as an opt-in with the old behaviour as default, so
    a caller that passes nothing gets exactly what it got before."""

    def test_the_first_knock_target_is_unchanged_without_an_office(self):
        from automations.total_knocks import render as R
        self.assertEqual(R.first_knock_target(None, dt.date(2026, 9, 12)),
                         R.FIRST_KNOCK_TARGET_MIN)

    def test_the_new_render_argument_defaults_to_off(self):
        import inspect
        from automations.total_knocks import render as R
        for fn in (R.render_knocks_boards, R.render_total_knocks):
            self.assertIsNone(
                inspect.signature(fn).parameters["first_knock_green_at"].default,
                fn.__name__)

    def test_rafs_first_knock_follows_his_own_saturday(self):
        """The ONE change his board gets (Megan 2026-09-12): first knock, not
        the knock count. A flat 1:30 PM greened every Saturday first-knock,
        because his Saturday starts at 10:45."""
        import datetime as dt
        from automations.gap_alerts.run import _first_knock_goal
        self.assertEqual(_first_knock_goal(dt.date(2026, 9, 11)), 13 * 60 + 30)
        self.assertEqual(_first_knock_goal(dt.date(2026, 9, 12)), 10 * 60 + 45)

    def test_rafs_saturday_first_knock_is_915_and_945_today(self):
        """Raf 2026-10-24: 9:45 that day, 9:15 every Saturday after. His
        office only -- the org Saturday (and every other office) stays."""
        import datetime as dt
        from automations.gap_alerts import config as C
        from automations.gap_alerts.run import _first_knock_goal
        self.assertEqual(_first_knock_goal(dt.date(2026, 10, 24), C.RAF),
                         9 * 60 + 45)
        self.assertEqual(_first_knock_goal(dt.date(2026, 10, 31), C.RAF),
                         9 * 60 + 15)
        self.assertEqual(_first_knock_goal(dt.date(2026, 10, 30), C.RAF),
                         13 * 60 + 30)
        self.assertEqual(_first_knock_goal(dt.date(2026, 10, 31)),
                         10 * 60 + 45)
        self.assertEqual(C.office_window_on(C.RAF, dt.date(2026, 10, 24)),
                         ((9, 45), C.SATURDAY_END_HHMM))
        self.assertEqual(C.office_window_on(C.RAF, dt.date(2026, 10, 31)),
                         ((9, 15), C.SATURDAY_END_HHMM))
        other = {"key": "someone-else"}
        self.assertEqual(C.office_window_on(other, dt.date(2026, 10, 24)),
                         ((10, 45), C.SATURDAY_END_HHMM))

    def test_a_day_with_no_window_invents_no_target(self):
        import datetime as dt
        from automations.gap_alerts.run import _first_knock_goal
        self.assertIsNone(_first_knock_goal(dt.date(2026, 9, 13)))

    def test_the_board_and_the_capture_read_the_same_window(self):
        """They must not disagree about when Saturday starts."""
        import datetime as dt
        from automations.gap_alerts import config as C
        from automations.gap_alerts.run import _first_knock_goal
        (h, m), _ = C.window_for(5)
        self.assertEqual(_first_knock_goal(dt.date(2026, 9, 12)), h * 60 + m)

    def test_rafs_knock_target_is_a_flat_140(self):
        """Megan 2026-09-12: "knock count stays the same". The renderer's
        default varies by day; this explicit value overrides it on purpose,
        and was briefly changed to None on the mistaken belief that the flat
        number was a leftover."""
        from automations.gap_alerts import config as C
        self.assertEqual(C.KNOCKS_GREEN_AT, 140)

    def test_raf_keeps_his_9pm_board(self):
        """The dedupe drops offices that post their OWN board. Raf does not."""
        from automations.knocks_intraday import roster
        keys = [getattr(o, "key", o) for o in roster.enrolled("eod")]
        self.assertIn("raf", keys)


class ChanComparisonTests(unittest.TestCase):
    """Chan's LAST week on an ICD board. His same-day line is impossible
    there: the numbers come off the office's own laptop, which cannot see his
    office at all. Raf set the shape (via Megan 2026-09-12): "Saturday to
    Saturday. And then Monday - Friday it can just be chans avg for Monday -
    Friday." """

    def setUp(self):
        from automations.icd_alerts import chan
        self.chan = chan

    def test_a_week_runs_monday_to_saturday(self):
        # Any day this week compares to the week that ended the prior Saturday.
        for d in (dt.date(2026, 9, 7), dt.date(2026, 9, 11), dt.date(2026, 9, 12)):
            self.assertEqual(self.chan.last_week_saturday(d), dt.date(2026, 9, 5))

    def test_sunday_belongs_to_the_week_that_just_ended(self):
        self.assertEqual(self.chan.last_week_saturday(dt.date(2026, 9, 13)),
                         dt.date(2026, 9, 5))

    def test_monday_moves_on_to_the_new_week(self):
        self.assertEqual(self.chan.last_week_saturday(dt.date(2026, 9, 14)),
                         dt.date(2026, 9, 12))

    def test_the_weekday_average_divides_by_the_days_actually_pulled(self):
        """A week missing Wednesday must average over four days, not five --
        dividing by five would quietly report Chan 20% slower than he was."""
        from automations.total_knocks import pull as TP
        by_day = {"2026-08-31": [{TP.COL_TOTAL_KNOCKS: 100}],
                  "2026-09-01": [{TP.COL_TOTAL_KNOCKS: 200}],
                  "2026-09-03": [{TP.COL_TOTAL_KNOCKS: 300}]}
        days = ["2026-08-31", "2026-09-01", "2026-09-02",
                "2026-09-03", "2026-09-04"]
        rows = self.chan._average_rows(by_day, days)
        self.assertEqual(rows[0][TP.COL_TOTAL_KNOCKS], 200)   # 600 / 3

    def test_an_empty_week_averages_to_nothing_rather_than_zero(self):
        """A zero line would read as 'Chan knocked nothing', which is a claim.
        No line at all is the truth: we do not have his week."""
        self.assertEqual(self.chan._average_rows({}, ["2026-09-01"]), [])

    def test_the_label_says_which_period_it_is(self):
        """A comparison whose period is ambiguous is read as today's."""
        self.assertIn("Sat", self.chan.LABEL_SAT)
        self.assertIn("M-F", self.chan.LABEL_WEEK)

    def test_the_posting_path_never_pulls(self):
        """The poster holds a lock and the boards queue behind it. A cold
        cache must cost the comparison line, not a twenty-minute-late board --
        and the first tick after a deploy is exactly when it is cold."""
        import inspect
        from automations.icd_alerts import chan
        src = inspect.getsource(chan.comparison_for)
        self.assertNotIn("pull=True", src)
        # _week only pulls when explicitly asked.
        self.assertIn("if not pull:", inspect.getsource(chan._week))

    def test_warming_is_its_own_command(self):
        from automations.icd_alerts import chan
        self.assertTrue(callable(chan.warm))


class AFrozenBoardMustNotKeepPosting(unittest.TestCase):
    """Khalil Mansour, 2026-09-16: his agent died at 16:58 and his 5:12 board
    and 5:20 text both went out carrying 16:58's knocks, with a fresh
    timestamp in the title. Nobody reading them could have known.

    Nothing here ever asked how old the relayed row was.
    """

    def _stamp(self, minutes_ago, fmt="%m/%d/%Y %H:%M:%S"):
        import datetime as _dt
        return (_dt.datetime.now()
                - _dt.timedelta(minutes=minutes_ago)).strftime(fmt)

    def test_a_fresh_reading_draws_a_board(self):
        from automations.icd_alerts import knocks_post as K
        self.assertFalse(K._too_old(self._stamp(3)))

    def test_a_reading_from_a_stopped_machine_does_not(self):
        from automations.icd_alerts import knocks_post as K
        self.assertTrue(K._too_old(self._stamp(40)))

    def test_the_sheets_date_format_is_the_one_it_parses(self):
        """THE BUG THIS TEST EXISTS FOR. The first version read ISO only, so
        every 'Received At' came back unparseable -- and with the check
        below that silenced EVERY office's board at once, not just a stale
        one. Caught by asking what the column actually contains."""
        from automations.icd_alerts import knocks_post as K
        self.assertIsNotNone(K._received_at("9/16/2026 16:58:01"))

    def test_the_machines_own_iso_clock_also_parses(self):
        from automations.icd_alerts import knocks_post as K
        self.assertIsNotNone(K._received_at("2026-09-16T16:57:58"))

    def test_an_unreadable_stamp_carries_on_rather_than_silencing(self):
        """The costs are not symmetric: a board that might be slightly old is
        recoverable, and silencing every office because of a date format is
        not. The quiet-machine nudge still reports a machine that stopped."""
        from automations.icd_alerts import knocks_post as K
        for bad in ("", "garbage", "not a date"):
            self.assertFalse(K._too_old(bad), bad)

    def test_the_threshold_is_below_the_quiet_office_one(self):
        """The board should go silent BEFORE we start telling people an
        office is down, not after."""
        from automations.icd_alerts import knocks_post as K, post as P
        self.assertLess(K.STALE_MINUTES, P.STALE_MINUTES)
