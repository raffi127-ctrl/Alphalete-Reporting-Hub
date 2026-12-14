"""Tests for je_pull's 'Sales Week Ending' selection.

WHY A FAKE VIZ: the selection logic is the part that broke (2026-08-16 — the
Sunday board-catchup dropped Retail JE with box='(Multiple values)'), and it
cannot be exercised anywhere else: driving the real view needs a warm
ownerville session, which only the mini has (a laptop run hits Cloudflare).
So the Tableau categorical quick filter is modelled here — its tri-state
'(All)' row, its refusal to be left with nothing selected, and the other
filter cards that render their own options into the same viz, and a cover
over the combobox that intercepts the click that opens it (2026-09-20) — and
the driver is run against it.

Run:  .venv/bin/python -m pytest automations/org_sales_board/test_je_pull.py
  or  .venv/bin/python -m unittest automations.org_sales_board.test_je_pull
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path
import unittest

from automations.org_sales_board import je_pull


# --------------------------------------------------------------- fake viz

class _Item:
    """One `div.FIItem[role=checkbox]` row."""

    def __init__(self, filt, text):
        self.filt = filt
        self.text = text

    # -- Playwright surface -------------------------------------------------
    def inner_text(self):
        return self.text

    def get_attribute(self, name):
        if name != "aria-checked":
            return None
        return "true" if self.filt.is_checked(self.text) else "false"

    def scroll_into_view_if_needed(self, **_kw):
        pass

    def hover(self, **_kw):
        self.filt.hovered = self.text

    def locator(self, selector):
        if ".FICheckRadio" in selector:
            return _Loc([_Glyph(self)])
        if "a, button, span" in selector:      # the hover-revealed 'Only' link
            if self.filt.has_only_link and self.filt.hovered == self.text:
                return _Loc([_OnlyLink(self)])
            return _Loc([])
        return _Loc([])


class _OptionItem(_Item):
    """One row as Tableau draws it since 2026-12-14: role=option, the state in
    aria-selected, no .FICheckRadio glyph, a tick mark in the text."""

    def inner_text(self):
        return ("✓" if self.filt.is_checked(self.text) else "") + self.text

    def get_attribute(self, name):
        if name != "aria-selected":
            return None
        return "true" if self.filt.is_checked(self.text) else "false"

    def locator(self, _selector):
        return _Loc([])

    def click(self, **_kw):
        self.filt.toggle(self.text)


class _Glyph:
    def __init__(self, item):
        self.item = item

    def count(self):
        return 1

    def scroll_into_view_if_needed(self, **_kw):
        pass

    def click(self, **_kw):
        self.item.filt.toggle(self.item.text)


class _OnlyLink:
    def __init__(self, item):
        self.item = item

    def inner_text(self):
        return "Only"

    def count(self):
        return 1        # `.first` is itself a Locator in Playwright

    def click(self, **_kw):
        self.item.filt.only(self.item.text)


class _Combo:
    """The 'Sales Week Ending' combobox.

    State lives on the filter, not here: `locator()` builds a fresh _Combo on
    every call, so a counter on the instance would reset between passes.
    """

    def __init__(self, filt):
        self.filt = filt

    def inner_text(self):
        return self.filt.box_text()

    def click(self, **kw):
        self.filt.combo_clicks += 1
        self.filt.combo_click_kwargs.append(kw)
        if self.filt.combo_fails:
            # What a cover over the combobox actually does: the click is
            # INTERCEPTED, not refused, so Playwright waits out its timeout
            # and raises. Verbatim shape of the 2026-09-20 board failure.
            self.filt.combo_fails -= 1
            raise TimeoutError(
                "Locator.click: Timeout 30000ms exceeded. "
                "<div class='tab-glass'> intercepts pointer events")
        self.filt.open = True


class _Loc:
    """A Playwright Locator over a fixed list of fake elements."""

    def __init__(self, els):
        self.els = list(els)

    def count(self):
        return len(self.els)

    def nth(self, i):
        return self.els[i]

    @property
    def first(self):
        return self.els[0] if self.els else _Missing()

    def filter(self, has_text=None):
        if has_text is None:
            return self
        keep = [e for e in self.els
                if has_text.search(e.inner_text() or "")]
        return _Loc(keep)


class _Missing:
    """`.first` on an empty locator — every call is a miss, never a crash."""

    def count(self):
        return 0

    def inner_text(self):
        return ""

    def get_attribute(self, _name):
        return None

    def scroll_into_view_if_needed(self, **_kw):
        pass

    def hover(self, **_kw):
        pass

    def click(self, **_kw):
        raise AssertionError("clicked an element that does not exist")

    def locator(self, _selector):
        return _Loc([])


class FakeFilter:
    """A Tableau 'Sales Week Ending' quick filter.

    weeks           every option, newest last
    checked         which are ticked to start
    has_only_link   does this Tableau render the per-row 'Only' link
    other_options   options belonging to a DIFFERENT filter card that renders
                    into the same viz — always ticked, must never be touched
    """

    def __init__(self, weeks, checked, has_only_link=False, other_options=(),
                 combo_fails=0, apply_mode=False):
        self.weeks = list(weeks)
        self.checked = set(checked)
        # apply_mode: ticks in the menu are PENDING until the Apply button;
        # the box shows what was committed and Escape cancels (2026-09-28).
        self.apply_mode = apply_mode
        self.committed = set(checked)
        self.applies = 0
        self.has_only_link = has_only_link
        self.other = {o: True for o in other_options}
        self.open = False
        self.hovered = None
        self.clicks = 0
        self.combo_fails = combo_fails    # how many opens get intercepted
        self.combo_clicks = 0
        self.combo_click_kwargs = []
        # box_lies: once the menu closes the combobox reads this, whatever is
        # ticked — box='(None)' with only the target ticked, 2026-09-28 x2.
        self.box_lies = None

    # -- the filter's own behaviour ----------------------------------------
    def is_checked(self, text):
        if text == "(All)":
            return len(self.checked) == len(self.weeks)
        if text in self.other:
            return self.other[text]
        return text in self.checked

    def toggle(self, text):
        self.clicks += 1
        if text == "(All)":
            # Tri-state row: anything short of everything selects everything.
            self.checked = set(self.weeks)
            return
        if text in self.other:
            self.other[text] = not self.other[text]
            return
        if text in self.checked:
            self.checked.discard(text)
        else:
            self.checked.add(text)
        if not self.checked:
            # Tableau will not leave a categorical filter empty — it reverts to
            # everything. This is what made the old blind-toggle loop thrash.
            self.checked = set(self.weeks)

    def only(self, text):
        self.clicks += 1
        self.checked = {text}

    def apply(self):
        self.applies += 1
        self.committed = set(self.checked)

    def box_text(self):
        if self.box_lies and not self.open:
            return self.box_lies
        shown = self.committed if self.apply_mode else self.checked
        if not shown:
            return "(None)"
        if len(shown) == len(self.weeks):
            return "(All)"
        if len(shown) == 1:
            return next(iter(shown))
        return "(Multiple values)"

    # -- Playwright surface -------------------------------------------------
    def locator(self, selector):
        if "tabComboBox" in selector:
            return _Loc([_Combo(self)])
        if "FIItem" in selector:
            if not self.open:
                return _Loc([])          # a closed menu renders no options
            rows = [_Item(self, "(All)")]
            rows += [_Item(self, w) for w in self.weeks]
            rows += [_Item(self, o) for o in self.other]   # other filter card
            if "aria-checked=" in selector:
                want = re.search(r'aria-checked="([^"]+)"', selector).group(1)
                rows = [r for r in rows
                        if r.get_attribute("aria-checked") == want]
            return _Loc(rows)
        if "tab-glass" in selector:
            return _Loc([])
        if "button" in selector:
            if self.open and self.apply_mode:
                return _Loc([_ApplyButton(self)])
            return _Loc([])
        return _Loc([])


class _ApplyButton:
    def __init__(self, filt):
        self.filt = filt

    def inner_text(self):
        return "Apply"

    def count(self):
        return 1

    def click(self, **_kw):
        self.filt.apply()


class FakePage:
    def __init__(self, filt):
        self.filt = filt
        self.keyboard = self

    def wait_for_timeout(self, _ms):
        pass

    def press(self, _key):
        self.filt.open = False           # Escape collapses the menu
        if self.filt.apply_mode:         # ...and cancels what wasn't applied
            self.filt.checked = set(self.filt.committed)


WEEKS = ["7/26/2026", "8/2/2026", "8/9/2026", "8/16/2026"]
TARGET = "8/16/2026"


def _drive(filt, verbose=False):
    je_pull._drive_week_selection(TARGET, verbose=verbose)(FakePage(filt), filt)


class OptionFilter(FakeFilter):
    """The same filter with role=option rows: the checkbox selector finds none."""

    def locator(self, selector):
        if 'role="option"' in selector:
            if not self.open:
                return _Loc([])
            return _Loc([_OptionItem(self, w) for w in
                         ["(All)"] + self.weeks + list(self.other)])
        if "FIItem" in selector or 'role="checkbox"' in selector:
            return _Loc([])
        return super().locator(selector)


# ------------------------------------------------------------------ tests

class OptionRowsTest(unittest.TestCase):
    """2026-12-14: the week rows stopped being checkboxes."""

    def test_switches_from_a_stale_week(self):
        f = OptionFilter(WEEKS, ["7/26/2026"], other_options=("ATT",))
        _drive(f)
        self.assertEqual(f.checked, {TARGET})
        self.assertTrue(all(f.other.values()))

    def test_applies_when_the_menu_has_a_button(self):
        f = OptionFilter(WEEKS, ["7/26/2026"], apply_mode=True)
        _drive(f)
        self.assertEqual(f.committed, {TARGET})

    def test_unposted_week_is_still_a_wait(self):
        f = OptionFilter(WEEKS[:-1], ["7/26/2026"])
        hook = je_pull._drive_week_selection(TARGET)
        hook(FakePage(f), f)
        self.assertTrue(hook.week_not_posted)
        self.assertEqual(f.checked, {"7/26/2026"})


class WeekSelectionTest(unittest.TestCase):

    def test_switches_from_last_week(self):
        """The ordinary case: one wrong week ticked."""
        f = FakeFilter(WEEKS, ["8/9/2026"])
        _drive(f)
        self.assertEqual(f.checked, {TARGET})

    def test_recovers_from_all_weeks_selected(self):
        """THE 2026-08-16 FAILURE. Every week ticked — the old loop blind-
        toggled the target OFF, then re-selected everything via '(All)', gave
        up after six passes and raised on '(Multiple values)'."""
        f = FakeFilter(WEEKS, WEEKS)
        _drive(f)
        self.assertEqual(f.checked, {TARGET})

    def test_recovers_from_several_weeks_selected(self):
        f = FakeFilter(WEEKS, ["7/26/2026", "8/2/2026", TARGET])
        _drive(f)
        self.assertEqual(f.checked, {TARGET})

    def test_never_touches_another_filter_card(self):
        """Options that are not week-shaped are invisible to the driver — the
        old code unticked them, quietly changing what the view returned."""
        f = FakeFilter(WEEKS, ["8/9/2026"],
                       other_options=("ATT", "Box", "(All Programs)"))
        _drive(f)
        self.assertEqual(f.checked, {TARGET})
        self.assertTrue(all(f.other.values()), "another filter was modified")

    def test_uses_the_only_link_when_present(self):
        f = FakeFilter(WEEKS, WEEKS, has_only_link=True)
        _drive(f)
        self.assertEqual(f.checked, {TARGET})
        self.assertEqual(f.clicks, 1, "the 'Only' link should be one click")

    def test_finds_the_box_whatever_its_aria_role(self):
        """2026-10-13..18: Tableau re-tagged the filter box role="button".
        A selector pinned to role="combobox" matched nothing, the view sat on
        its saved 7/5 week and Retail JE was skipped all week."""
        f = FakeFilter(WEEKS, ["8/9/2026"])
        orig = f.locator

        def button_role_only(selector):
            if 'role="combobox"' in selector:
                return _Loc([])          # what Tableau renders since 10/13
            return orig(selector)
        f.locator = button_role_only
        hook = je_pull._drive_week_selection(TARGET)
        hook(FakePage(f), f)
        self.assertFalse(hook.left_view_week, "the week box was not found")
        self.assertEqual(f.checked, {TARGET})

    def test_already_on_target_is_a_noop(self):
        f = FakeFilter(WEEKS, [TARGET])
        _drive(f)
        self.assertEqual(f.checked, {TARGET})
        self.assertEqual(f.clicks, 0)
        self.assertFalse(f.open, "the menu was opened for nothing")

    def test_week_not_posted_yet_leaves_the_selection_alone(self):
        """JE runs a day behind: at a week's start the date isn't in the list.
        Bail quietly — parse()'s staleness guard skips the fill."""
        f = FakeFilter(WEEKS[:-1], ["8/9/2026"])
        _drive(f)
        self.assertEqual(f.checked, {"8/9/2026"})
        self.assertEqual(f.clicks, 0)

    def test_wrong_dropdown_is_left_alone(self):
        """A combobox reading '(All)' that holds no weeks belongs to another
        filter — never click inside it."""
        f = FakeFilter([], [], other_options=("ATT", "Box"))
        f.box_text = lambda: "(All)"
        _drive(f)
        self.assertTrue(all(f.other.values()))

    def test_apply_button_commits_before_the_menu_closes(self):
        """THE 2026-09-28 FAILURE. Only the target was ticked in the menu, the
        box read '(None)' once it closed: the ticks were pending, and Escape
        cancelled them. Press Apply first."""
        f = FakeFilter(WEEKS, ["8/9/2026"], apply_mode=True)
        _drive(f)
        self.assertEqual(f.committed, {TARGET})
        self.assertEqual(f.box_text(), TARGET)
        self.assertEqual(f.applies, 1)

    def test_no_apply_button_means_no_apply_click(self):
        f = FakeFilter(WEEKS, ["8/9/2026"])
        _drive(f)
        self.assertEqual(f.checked, {TARGET})
        self.assertEqual(f.applies, 0)

    def test_raises_with_the_stuck_weeks_named(self):
        """A filter that refuses to converge must say WHICH weeks are stuck —
        the menu is gone by the time anyone reads the log."""
        f = FakeFilter(WEEKS, ["7/26/2026", "8/2/2026", TARGET])
        f.toggle = lambda _t: None          # every click is swallowed
        with self.assertRaises(RuntimeError) as cm:
            _drive(f)
        msg = str(cm.exception)
        self.assertIn("(Multiple values)", msg)
        self.assertIn(TARGET, msg)
        self.assertIn("7/26/2026", msg)     # the stuck weeks, by name
        self.assertIn("4 week option(s)", msg)

    def test_box_reading_none_with_only_the_target_ticked_downloads(self):
        """2026-09-28 (06:xx fill + 14:30 catch-up): the menu's last look had
        only the target ticked, the box read '(None)', and Retail JE was
        dropped. The ticks are the truth — go on to the download, where
        _check_one_week vets what actually came out."""
        f = FakeFilter(WEEKS, ["8/9/2026"])
        f.box_lies = "(None)"
        _drive(f)                       # must not raise
        self.assertEqual(f.checked, {TARGET})

    def test_box_lying_still_raises_when_the_ticks_are_wrong(self):
        f = FakeFilter(WEEKS, ["7/26/2026", TARGET])
        f.toggle = lambda _t: None          # the untick never lands
        f.box_lies = "(None)"
        with self.assertRaises(RuntimeError):
            _drive(f)


class UnpostedWeekFetchTest(unittest.TestCase):
    """Tue 2026-09-29: JE hadn't posted WE 10/4, the hook left the view on its
    own (old) week as designed, and fetch()'s one-week check then raised —
    Retail JE dropped every Tuesday. An unposted week must reach parse(),
    which flags it not-current so nothing is written."""

    def test_hook_flags_that_it_left_the_view_week(self):
        f = FakeFilter(WEEKS[:-1], ["8/9/2026"])     # target not posted yet
        hook = je_pull._drive_week_selection(TARGET)
        hook(FakePage(f), f)
        self.assertTrue(hook.left_view_week)

    def test_hook_does_not_flag_a_week_it_drove(self):
        f = FakeFilter(WEEKS, ["8/9/2026"])
        hook = je_pull._drive_week_selection(TARGET)
        hook(FakePage(f), f)
        self.assertFalse(hook.left_view_week)

    def test_fetch_skips_the_check_when_the_week_is_unposted(self):
        from unittest import mock
        f = FakeFilter(WEEKS[:-1], ["8/9/2026"])

        def fake_download(url, sheet, out, verbose=False, page=None,
                          pre_export=None):
            pre_export(FakePage(f), f)

        with mock.patch.object(je_pull, "download_crosstab_patchright",
                               fake_download),              mock.patch.object(je_pull, "_week_label", return_value=TARGET),              mock.patch.object(je_pull, "_check_one_week") as check:
            with self.assertRaises(je_pull.WeekNotPosted):
                je_pull.fetch(page=object())
        check.assert_not_called()

    def test_box_not_found_is_not_reported_as_unposted(self):
        # WE 10.18: no week box at all is a broken pull, not JE's wait.
        hook = je_pull._drive_week_selection(TARGET)
        hook.left_view_week = True
        self.assertFalse(hook.week_not_posted)


class UnpostedWeekAdapterTest(unittest.TestCase):
    """Tue 2026-10-27: JE hadn't posted WE 11/1, the view showed its saved
    7/5/2026 week, and the WE 10.18 stuck-filter check dropped Retail JE —
    holding the Org Sales Board email. Unposted early in the week = a wait."""

    def _run(self, today):
        import datetime as dt
        from unittest import mock
        from automations.org_sales_board import orchestrate
        ctx = mock.Mock(from_csv=None, page=object(), today=today)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(je_pull, "_EMPTY_NOTE",
                                  Path(tmp) / "je_empty.json"), \
                mock.patch.object(je_pull, "fetch",
                                  side_effect=je_pull.WeekNotPosted("x")):
            return orchestrate._adapter_je_retail(ctx)

    def test_tuesday_unposted_week_waits(self):
        import datetime as dt
        self.assertEqual(self._run(dt.date(2026, 10, 27)), {})

    def test_thursday_unposted_week_fails_loud(self):
        import datetime as dt
        with self.assertRaises(je_pull.WeekNotPosted):
            self._run(dt.date(2026, 10, 29))


class EmptyWeekDialogTest(unittest.TestCase):
    """Tue 2026-09-29: JE's view rendered only 'Latest Update' for the unposted
    week, the crosstab died, and Retail JE dropped at 07:53 and 14:30."""

    TUE = __import__("datetime").date(2026, 9, 29)
    WED = __import__("datetime").date(2026, 9, 30)
    THU = __import__("datetime").date(2026, 10, 1)
    EMPTY = RuntimeError("Couldn't find the 'Daily Sales by ICD' sheet in the "
                         "Crosstab dialog — saw 1 thumb(s): ['Latest Update']. "
                         "The view may have changed.")

    def test_tuesday_empty_view_is_a_wait(self):
        self.assertTrue(je_pull.empty_week_dialog(self.EMPTY, self.TUE))

    def test_zero_thumbs_on_tuesday_is_a_wait(self):
        e = RuntimeError("Couldn't find the 'Daily Sales by ICD' sheet — saw 0 thumb(s): []")
        self.assertTrue(je_pull.empty_week_dialog(e, self.TUE))

    def test_wednesday_empty_view_is_a_wait(self):
        # JE is a day behind: Wednesday morning only Monday is posted.
        self.assertTrue(je_pull.empty_week_dialog(self.EMPTY, self.WED))

    def test_thursday_empty_view_still_fails(self):
        self.assertFalse(je_pull.empty_week_dialog(self.EMPTY, self.THU))

    def test_total_raw_sales_sibling_is_still_an_empty_week(self):
        # Wed 2026-12-09: week 12/13 selected, 'Daily Sales by ICD' had no rows.
        e = RuntimeError("Couldn't find the 'Daily Sales by ICD' sheet in the "
                         "Crosstab dialog — saw 2 thumb(s): ['Latest Update', "
                         "'Total Raw Sales by RTL']. The view may have changed.")
        self.assertTrue(je_pull.empty_week_dialog(
            e, __import__("datetime").date(2026, 12, 9)))
        self.assertFalse(je_pull.empty_week_dialog(
            e, __import__("datetime").date(2026, 12, 10)))

    def test_another_sheet_listed_is_a_rename_and_fails(self):
        e = RuntimeError("Couldn't find the 'Daily Sales by ICD' sheet — saw 2 "
                         "thumb(s): ['Latest Update', 'Daily Sales by Rep']")
        self.assertFalse(je_pull.empty_week_dialog(e, self.TUE))

    def test_any_other_error_fails(self):
        e = TimeoutError("Locator.wait_for: Timeout 120000ms exceeded.")
        self.assertFalse(je_pull.empty_week_dialog(e, self.TUE))


class EmptyNoteTest(unittest.TestCase):
    """Eve 2026-12-12: an EMPTY JE must not hold the Org/Country emails. The
    pull still fails loud from Thursday, and leaves the note the gate reads."""

    SAT = __import__("datetime").date(2026, 12, 12)

    def after(self, err, before=False):
        from unittest import mock
        from automations.org_sales_board import orchestrate
        ctx = mock.Mock(from_csv=None, page=object(), today=self.SAT)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(je_pull, "_EMPTY_NOTE",
                                  Path(tmp) / "s" / "je_empty.json"), \
                mock.patch.object(je_pull, "fetch", side_effect=err):
            if before:
                je_pull.note_empty(self.SAT)
            with self.assertRaises(type(err)):
                orchestrate._adapter_je_retail(ctx)
            return je_pull.empty_on(self.SAT)

    def test_saturday_empty_view_leaves_the_note(self):
        self.assertTrue(self.after(RuntimeError(
            "Couldn't find the 'Daily Sales by ICD' sheet in the Crosstab "
            "dialog — saw 2 thumb(s): ['Latest Update', 'Total Raw Sales by "
            "RTL']. The view may have changed.")))

    def test_week_not_in_the_dropdown_leaves_the_note(self):
        self.assertTrue(self.after(je_pull.WeekNotPosted("x")))

    def test_another_failure_clears_an_earlier_note(self):
        for e in (TimeoutError("Timeout 120000ms exceeded."),
                  RuntimeError("saw 0 thumb(s): []"),
                  RuntimeError("saw 2 thumb(s): ['Latest Update', "
                               "'Daily Sales by Rep']")):
            self.assertFalse(self.after(e, before=True), e)

    def test_the_note_is_only_good_for_its_day(self):
        import datetime as dt
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(je_pull, "_EMPTY_NOTE",
                                  Path(tmp) / "je_empty.json"):
            je_pull.note_empty(self.SAT)
            self.assertFalse(je_pull.empty_on(self.SAT + dt.timedelta(days=1)))


class CheckOneWeekTest(unittest.TestCase):
    """The crosstab is the verdict when the combobox text can't be trusted."""

    def _csv(self, rows):
        import csv
        import tempfile
        from pathlib import Path
        # Tableau's crosstab shape: UTF-16, tab-separated.
        fd = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False,
                                         newline="", encoding="utf-16-le")
        with fd:
            csv.writer(fd, delimiter="	").writerows(rows)
        self.addCleanup(lambda: Path(fd.name).unlink())
        return Path(fd.name)

    def test_the_target_week_alone_passes(self):
        p = self._csv([["", "", "8/10 Mon", "8/11 Tue"],
                       ["ICD Office Name", "ICD Name", TARGET, TARGET],
                       ["Office A", "Ann", "3", "4"]])
        je_pull._check_one_week(p, TARGET)

    def test_several_weeks_raise(self):
        p = self._csv([["", "", "8/3 Mon", "8/10 Mon"],
                       ["ICD Office Name", "ICD Name", "8/9/2026", TARGET],
                       ["Office A", "Ann", "3", "4"]])
        with self.assertRaises(RuntimeError) as cm:
            je_pull._check_one_week(p, TARGET)
        self.assertIn("8/9/2026", str(cm.exception))

    def test_the_wrong_week_raises(self):
        p = self._csv([["ICD Office Name", "ICD Name", "8/9/2026"],
                       ["Office A", "Ann", "3"]])
        with self.assertRaises(RuntimeError):
            je_pull._check_one_week(p, TARGET)

    def test_an_empty_export_raises(self):
        p = self._csv([["No data"]])
        with self.assertRaises(RuntimeError):
            je_pull._check_one_week(p, TARGET)


class OpenDropdownTest(unittest.TestCase):
    """THE 2026-09-20 FAILURE. `tbox.click()` carried no timeout, so a cover
    over the combobox burned Playwright's full 30s default and raised. All
    three crosstab attempts hit the same cover and Retail JE was dropped off
    the board while the rest of it posted."""

    def test_the_open_click_is_bounded(self):
        """No timeout on this click is the whole bug — pin it shut."""
        f = FakeFilter(WEEKS, ["8/9/2026"])
        _drive(f)
        self.assertTrue(f.combo_click_kwargs, "the dropdown was never opened")
        for kw in f.combo_click_kwargs:
            self.assertTrue(kw.get("timeout"),
                            "the combobox click fell back to the 30s default")

    def test_an_intercepted_open_is_retried(self):
        """One intercepted click must not cost the section: clear the cover,
        click again, select the week."""
        f = FakeFilter(WEEKS, ["8/9/2026"], combo_fails=1)
        _drive(f)
        self.assertEqual(f.checked, {TARGET})
        self.assertGreater(f.combo_clicks, 1, "the open was never retried")

    def test_a_dropdown_that_never_opens_leaves_the_week_alone(self):
        """When every pass is intercepted, bail the way an unrecognised
        dropdown already does — quietly, on the view's own week, for parse()'s
        staleness guard to vet. A raised timeout here drops the section."""
        f = FakeFilter(WEEKS, ["8/9/2026"], combo_fails=99,
                       other_options=("ATT", "Box"))
        _drive(f)                       # must not raise
        self.assertEqual(f.checked, {"8/9/2026"}, "the week was changed blind")
        self.assertEqual(f.clicks, 0, "options were clicked in a closed menu")
        self.assertTrue(all(f.other.values()), "another filter was modified")

    def test_the_retry_is_bounded_too(self):
        """Three bounded passes, not an unbounded loop — the budget is what
        keeps a dead viz from eating the rest of the board's pulls."""
        f = FakeFilter(WEEKS, ["8/9/2026"], combo_fails=99)
        _drive(f)
        self.assertLessEqual(f.combo_clicks, 3)


class _StuckGlass:
    """A tab-glass that ignores clicks (a second glass sits on top of it)."""

    def __init__(self, filt):
        self.filt = filt

    def click(self, **kw):
        self.filt.glass_click_kwargs.append(kw)
        if not kw.get("force"):
            raise TimeoutError("<div class='tab-glass'> intercepts pointer events")

    def evaluate(self, _js):
        self.filt.glasses -= 1


class _GlassFilter(FakeFilter):
    def __init__(self, *a, glasses=2, **kw):
        super().__init__(*a, **kw)
        self.glasses = glasses
        self.glass_click_kwargs = []

    def locator(self, selector):
        if "tab-glass" in selector:
            return _Loc([_StuckGlass(self) for _ in range(self.glasses)])
        return super().locator(selector)


class LeftoverGlassTest(unittest.TestCase):
    """Sat 2026-10-31: week set to 11/1, then Download timed out under a
    'tab-glass clear-glass' cover and Retail JE dropped all day."""

    def test_a_glass_that_wont_close_is_removed(self):
        f = _GlassFilter(WEEKS, ["8/9/2026"], glasses=2)
        _drive(f)
        self.assertEqual(f.checked, {TARGET})
        self.assertEqual(f.glasses, 0)

    def test_glass_clicks_are_forced_and_bounded(self):
        f = _GlassFilter(WEEKS, ["8/9/2026"], glasses=1)
        _drive(f)
        self.assertTrue(f.glass_click_kwargs)
        for kw in f.glass_click_kwargs:
            self.assertTrue(kw.get("force"))
            self.assertLessEqual(kw.get("timeout", 30000), 3000)


class StaleWeekAdapterTest(unittest.TestCase):
    """WE 10.18: the view sat on its saved 7/5/2026 week for six days and the
    adapter skipped quietly each time ("JE hasn't posted this week yet") while
    the summary listed Retail JE as filled. Only last week at the week's start
    is JE being a day behind; anything else must fail the pull (loud)."""

    def _ctx(self, today, week_ending, first_day):
        import csv
        import datetime as dt
        import tempfile
        from pathlib import Path
        from automations.org_sales_board import orchestrate as O
        days = [first_day + dt.timedelta(days=i) for i in range(7)]
        we = f"{week_ending.month}/{week_ending.day}/{week_ending.year}"
        fd = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False,
                                         newline="", encoding="utf-16-le")
        with fd:
            csv.writer(fd, delimiter="\t").writerows([
                ["", ""] + [f"{d.month}/{d.day:02d} {d.strftime('%a')}"
                            for d in days] + ["Total"],
                ["ICD Office Name", "ICD Name "] + [we] * 7 + ["Total"],
                ["Grand Total", "Total"] + ["1"] * 7 + ["7"],
                ["Office A", "Ann"] + ["1"] * 7 + ["7"]])
        self.addCleanup(lambda: Path(fd.name).unlink())
        return O, O.AdapterContext(today=today, out_dir=Path(fd.name).parent,
                                   from_csv=Path(fd.name), page=None,
                                   logfn=lambda *_a: None)

    def test_a_months_old_week_fails_the_pull(self):
        import datetime as dt
        O, ctx = self._ctx(dt.date(2026, 10, 18), dt.date(2026, 7, 5),
                           dt.date(2026, 6, 29))
        with self.assertRaises(RuntimeError):
            O._adapter_je_retail(ctx)

    def test_last_week_on_tuesday_is_a_quiet_wait(self):
        import datetime as dt
        O, ctx = self._ctx(dt.date(2026, 10, 13), dt.date(2026, 10, 11),
                           dt.date(2026, 10, 5))
        self.assertEqual(O._adapter_je_retail(ctx), {})

    def test_last_week_on_friday_fails_the_pull(self):
        import datetime as dt
        O, ctx = self._ctx(dt.date(2026, 10, 16), dt.date(2026, 10, 11),
                           dt.date(2026, 10, 5))
        with self.assertRaises(RuntimeError):
            O._adapter_je_retail(ctx)


if __name__ == "__main__":
    unittest.main()
