"""Just Energy (JE) retail production pull for the Alphalete ORG Sales Board.

Source: the JE 'Weekly Metrics by ICD' Tableau view, worksheet
'Daily Sales by ICD' — per-ICD daily sale counts (the LEFT table on the
dashboard), measure 'Total Sales'. We read each ICD's per-day values + the
weekly Total ("overall production per ICD", per Megan 2026-06-07).

WEEK SELECTION (resolved 2026-06-07): the view's week control can NOT be
driven by a URL param (ISO blanks the sheet, M/D is ignored) and the viz is
canvas (no DOM dropdown). The reliable path is the SAVED CUSTOM VIEW:
  .../WeeklyMetricsbyICD/4d55c69f-.../Thisweek
That custom view filters on the calculated field 'Sales Weekending Selected'
with limit "Top 1 by MAX(...)" — i.e. it auto-selects the MOST RECENT week
ending (confirmed in Tableau's bootstrap). So it AUTO-ROLLS to the current
week on every pull — no weekly re-save needed.

Staleness guard (belt + suspenders, also handles JE's 1-day lag): parse()
returns the week-ending it actually shows + whether that's the current
week. At a week's start, the latest posted week can still be last week
(JE runs a day behind) — when shown week != current week, the caller
(orchestrate) SKIPS the fill and flags rather than writing last week's
numbers into this week. Blank day cells mean "not posted yet" — leave
empty, never write 0.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
import tempfile
from pathlib import Path
from typing import Optional

from automations.shared.tableau_patchright import download_crosstab_patchright

# Saved custom view "ThisWeek". WEEK SELECTION IS NOW DRIVEN EXPLICITLY (2026-07-09):
# the view was ASSUMED to auto-roll ("Top 1 by MAX(Sales Weekending Selected)"),
# but a re-save baked in a FIXED 'Sales Week Ending' filter, so it silently stuck
# on a stale week (found 2026-07-09: pinned to 7/5 while the board was on the 7/12
# week → JE section blank all week). Rather than depend on the saved view's pinned
# week, fetch() now drives the 'Sales Week Ending' multi-select dropdown to the
# CURRENT reporting week every run (see _drive_week_selection). The custom view is
# still used only for its stable layout/GUID; its saved week no longer matters.
# When JE has NOT yet posted the current week, the dropdown simply lacks that date
# and the selection is a no-op — parse() then reports is_current_week=False and the
# caller skips (unchanged staleness behaviour).
#
# The view PERIODICALLY corrupts / stops rendering (Download button never appears →
# 120s timeout) and gets rebuilt with a NEW GUID: 4d55c69f → 828a12c2 → 41cac48e
# (last re-saved by Megan 2026-06-30). When it breaks again, re-save + update the
# GUID below. NOTE: this view puts the per-day labels ('6/08 Mon' …) on the row
# ABOVE the 'ICD Office Name' row and repeats the week-ending date ('6/14/2026') on
# it — parse() handles both layouts.
CV_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "JustEnergyRTL-SalesStaffingProductivityWorkbook/WeeklyMetricsbyICD/"
    "41cac48e-7b4d-4b27-b595-8b01b1e80948/ThisWeek?:iid=1"
)
WORKSHEET = "Daily Sales by ICD"

_DAY_RE = re.compile(r"(\d{1,2})/(\d{1,2})\s+(Mon|Tue|Wed|Thu|Fri|Sat|Sun)")
_WE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")   # week-ending M/D/YYYY
# A dropdown OPTION that is a week — 'M/D/YYYY' and nothing else. Everything
# that is not this shape ('(All)', '(Multiple values)', 'Null', and every
# option belonging to some OTHER filter card on the dashboard) is never
# clicked: see _drive_week_selection.
_WEEK_TXT = re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")
# What the combobox reads when the filter is NOT on a single week.
_MULTI_TXT = re.compile(r"^\((All|Multiple values|None)\)$", re.I)
# weekday name -> Python weekday() index (Mon=0 .. Sun=6)
_WD = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}

# JE board section metric key (matches sources.py Source(label="Retail JE")).
METRIC = "Closed Won"


def _row_on(row) -> bool:
    """Is this menu row ticked, whichever way Tableau says it? aria-checked on
    the old role=checkbox rows; the row's own checkbox, then aria-selected, on
    the role=option rows of 2026-12-14."""
    v = row.get_attribute("aria-checked")
    if v is not None:
        return v == "true"
    try:
        box = row.locator("input").first
        if box.count():
            return bool(box.is_checked())
    except Exception:  # noqa: BLE001 — fall through to the row's own attribute
        pass
    return row.get_attribute("aria-selected") == "true"


def _row_text(row) -> str:
    """The row's label without the tick mark some menus draw in the text."""
    return (row.inner_text() or "").strip().lstrip("✓").strip()


def _infer_date(mo: int, da: int, today: dt.date) -> Optional[dt.date]:
    """A m/d (no year) header -> dt.date, inferring the year from `today`
    (handles a Dec/Jan rollover so a late-December week read in January
    doesn't land a year off)."""
    for yr in (today.year, today.year - 1, today.year + 1):
        try:
            d = dt.date(yr, mo, da)
        except ValueError:
            continue
        if abs((d - today).days) <= 200:
            return d
    return None


def _week_label(today: dt.date) -> str:
    """The 'Sales Week Ending' dropdown label for the board's current
    reporting week (M/D/YYYY, no zero-pad — matches Tableau's rendering)."""
    from automations.org_sales_board import week as _wk
    s = _wk.reporting_sunday(today)
    return f"{s.month}/{s.day}/{s.year}"


def _drive_week_selection(label: str, verbose: bool = False):
    """Build a pre_export hook that drives the JE 'Sales Week Ending'
    multi-select dropdown to exactly `label` (the current reporting week).

    The saved custom view's pinned week is unreliable (it silently sticks on
    a stale week), so we set the week ourselves every run. The dropdown is a
    Tableau categorical (multi-value) quick filter: each option is a
    `div.FIItem[role=checkbox]` toggled by clicking its `.FICheckRadio` glyph
    (clicking the label anchor does NOT toggle); filters apply immediately (no
    Apply button). We check the target week, uncheck every other still-checked
    week, then collapse the dropdown so it can't overlay the Download button.

    ONLY WEEK-SHAPED OPTIONS ARE EVER CLICKED (2026-08-16). The uncheck pass
    used to walk EVERY checked `div.FIItem` in the viz and untick anything that
    wasn't the target — which is not the same set as "the other weeks". It also
    picks up the dropdown's own '(All)' tri-state row (unticking that re-selects
    the whole list) and the options of any other filter card rendered on the
    dashboard. The loop then fought itself for six passes, gave up SILENTLY, and
    the run died on the final check with box='(Multiple values)'. Retail JE was
    dropped from the board that day (Sunday board-catchup, 14:30). Every click
    below is now gated on `_WEEK_TXT`, so nothing outside this filter's week
    list can be touched.

    Clicks are STATE-AWARE, not blind toggles: `_set(week, want)` reads
    aria-checked and clicks only when the state has to change. A blind toggle
    unticks a target that was already ticked — which is how a run that started
    with several weeks selected could end with the target OFF.

    Convergence is measured against the COMBOBOX, not against our own idea of
    the state, and a run that can't get there raises with the full option dump
    in the message (the old failure said only what the box read, so diagnosing
    it needed a second trip to the mini).

    Idempotent: if the box already shows the target, it's a no-op. If JE
    hasn't posted the target week yet, that date is absent from the list — we
    leave the selection as-is and let parse()'s staleness guard handle it."""
    import re as _re

    def _close_dropdown(page, viz):
        """Collapse the open quick-filter dropdown — WITHOUT clicking the combobox.

        While the menu is open Tableau lays a `div.tab-glass` outside-click catcher
        over the whole viz, so clicking the combobox a second time to collapse it is
        intercepted ("tab-glass intercepts pointer events") and Locator.click burns
        its full 30s actionability timeout, then raises. That turned the benign
        "JE hasn't posted this week yet" bail-out into a hard pull FAILURE — the
        section got marked missing, the fill manifest went INCOMPLETE and the Sales
        Board email was gated off (2026-07-14, first Tuesday of a new week).

        Escape closes the menu without touching the glass; clicking the glass itself
        is the fallback. Best-effort by design: a dropdown left open is cosmetic, but
        a raised timeout kills the whole JE pull.

        THE GLASS HAS TO BE GONE, NOT JUST CLICKED AT (Sat 2026-10-31). The week
        was set to 11/1 on both attempts, then the toolbar's Download button
        timed out — "<div class="tab-glass clear-glass tab-widget"> intercepts
        pointer events" — and Retail JE dropped all day. The old single
        `.first` glass click could itself be intercepted (a second glass on
        top) and failed silently, leaving the cover over the toolbar. Now every
        glass is force-clicked (no hit-test, so a stacked glass can't block it),
        and anything still there after that is removed from the DOM: the week
        is already applied by this point, so a stray menu is cosmetic, while
        the cover kills the download."""
        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(600)
        except Exception:  # noqa: BLE001
            pass
        for _ in range(2):
            try:
                glasses = viz.locator("div.tab-glass")
                n = glasses.count()
            except Exception:  # noqa: BLE001
                return
            if not n:
                return
            for i in reversed(range(n)):       # topmost (last) first
                try:
                    glasses.nth(i).click(timeout=3000, force=True)
                except Exception:  # noqa: BLE001
                    pass
            page.wait_for_timeout(400)
        try:
            glasses = viz.locator("div.tab-glass")
            n = glasses.count()
            for i in reversed(range(n)):
                glasses.nth(i).evaluate("el => el.remove()")
            if n and verbose:
                print(f"  [je] ⚠ removed {n} leftover menu cover(s) so "
                      "Download can be clicked")
        except Exception:  # noqa: BLE001
            pass

    def _apply(page, viz):
        """Press the menu's 'Apply' button, if the filter has one.

        2026-09-28: the menu's last look had ONLY the target week ticked, yet
        the box read '(None)' after the menu closed — on all three attempts,
        and Retail JE was dropped. That is a filter in apply-on-button mode:
        the ticks in the menu are pending, the box shows what was committed,
        and the Escape in _close_dropdown is Cancel, so every tick was thrown
        away. Clicking Apply first commits them; on a filter without the
        button this finds nothing and does nothing. Bounded, never raises."""
        try:
            btn = viz.locator("button, [role=button], .tab-button").filter(
                has_text=_re.compile(r"^\s*(Apply|Aplicar)\s*$", _re.I)).first
            if not btn.count():
                return False
            btn.click(timeout=5000)
            page.wait_for_timeout(1500)
            if verbose:
                print("  [je] pressed the week menu's Apply button")
            return True
        except Exception:  # noqa: BLE001 — the box check below is the verdict
            return False

    # role="option" since 2026-12-14 (was role="checkbox"): with the old
    # selector alone the open menu read as empty, the view stayed on its saved
    # 7/5/2026 week and Retail JE dropped on both runs that morning.
    _ROWS = ('div.FIItem[role="checkbox"]', 'div.FIItem[role="option"]',
             '[role="option"]')

    def _log_menu(viz):
        """Name what IS on screen when no week row was found, for the next fix."""
        for sel in ('.FIItem', '[role="option"]', '[role="listbox"]',
                    '[role="menuitemcheckbox"]', '[role="checkbox"]'):
            try:
                loc = viz.locator(sel)
                n = loc.count()
                html = loc.nth(n - 1).evaluate("e => e.outerHTML") if n else ""
                print(f"  [je] menu probe {sel}: {n} {str(html)[:400]}")
            except Exception as e:  # noqa: BLE001 — a probe never fails the pull
                print(f"  [je] menu probe {sel}: {type(e).__name__}")

    def _rows(viz):
        """The dropdown's option rows, preferring the VISIBLE ones: Tableau
        keeps hidden copies of menu markup in the DOM, and a click that lands
        on one of those changes nothing while reading as a success. Falls back
        to the unfiltered set so a Playwright without `:visible` still works."""
        for tail in (":visible", ""):
            for sel in _ROWS:
                try:
                    loc = viz.locator(sel + tail)
                    if loc.count():
                        return loc
                except Exception:  # noqa: BLE001
                    continue
        return viz.locator(_ROWS[0])

    def _item(viz, week):
        """The dropdown row for one week. Weeks are unique, so text is a safe key."""
        return _rows(viz).filter(
            has_text=_re.compile(rf"^\s*✓?\s*{_re.escape(week)}\s*$")).first

    def _weeks(viz):
        """[(week, checked)] for the WEEK-SHAPED options only — '(All)' and
        anything belonging to another filter card are deliberately invisible
        here, so no later step can click them."""
        items = _rows(viz)
        out = []
        try:
            n = items.count()
        except Exception:  # noqa: BLE001 — menu closed under us
            return out
        for j in range(n):
            it = items.nth(j)
            try:
                txt = _row_text(it)
                if not _WEEK_TXT.match(txt):
                    continue
                out.append((txt, _row_on(it)))
            except Exception:  # noqa: BLE001 — a row re-rendered mid-read
                continue
        return out

    def _set(viz, page, week, want):
        """Tick/untick ONE week — only if it isn't already in that state."""
        item = _item(viz, week)
        try:
            now = _row_on(item)
        except Exception:  # noqa: BLE001
            now = not want          # unreadable → attempt the click
        if now == want:
            return False
        glyph = item.locator(".FICheckRadio").first
        if not glyph.count():
            glyph = item             # a row without the old glyph: click the row
        glyph.scroll_into_view_if_needed()
        glyph.click(timeout=10000)   # bounded: 3 retries x 30s default = a 90s
                                     # hang on a glass-intercept regression
        page.wait_for_timeout(900)
        return True

    def _only(page, viz, week):
        """Tableau's per-row 'Only' link — one click selects just this week,
        with none of the untick dance. Revealed on hover and not present in
        every Tableau version, so this is best-effort: False falls through to
        the tick/untick loop, which is checked against the combobox anyway."""
        try:
            item = _item(viz, week)
            item.scroll_into_view_if_needed()
            item.hover(timeout=5000)
            page.wait_for_timeout(400)
            link = item.locator("a, button, span").filter(
                has_text=_re.compile(r"^\s*Only\s*$", _re.I)).first
            if link.count() == 0:
                return False
            link.click(timeout=5000)
            page.wait_for_timeout(1500)
            return True
        except Exception:  # noqa: BLE001 — never let the fast path fail the pull
            return False

    def _box_text(tbox):
        try:
            return (tbox.inner_text() or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    def _find_box(page, viz):
        """The 'Sales Week Ending' combobox + what it currently reads.

        Normally it reads a single week ('8/9/2026'). It can also read
        '(Multiple values)' / '(All)' — the state a re-saved view or an
        interrupted run leaves behind, and the exact state the old code could
        not recover from: it matched a DATE only, so it declared the dropdown
        'not found' and pulled whatever weeks happened to be ticked.

        ANY role (2026-10-18): Tableau Cloud's 10/12-10/13 update re-tagged the
        filter boxes role="button" (was role="combobox"). The old
        `[role="combobox"]` selector then matched NOTHING, every run logged
        "dropdown not found", the view stayed on its saved 7/5/2026 week and
        Retail JE was skipped all week of WE 10.18 — which the freshness gate
        read as "JE frozen 6 days". The text checks below already reject any
        box that is not a week / (All) / (Multiple values) / (None)."""
        boxes = viz.locator("span.tabComboBox")
        for _ in range(20):   # poll ~20s for the filter control to hydrate
            dated = multi = None
            try:
                n = boxes.count()
            except Exception:  # noqa: BLE001
                n = 0
            for i in range(n):
                t = _box_text(boxes.nth(i))
                if _WEEK_TXT.match(t) and dated is None:
                    dated = (boxes.nth(i), t)
                elif _MULTI_TXT.match(t) and multi is None:
                    multi = (boxes.nth(i), t)
            if dated is not None:
                return dated
            if multi is not None:
                return multi      # week list is confirmed once we open it
            page.wait_for_timeout(1000)
        return None, None

    def _open_dropdown(page, viz, tbox):
        """Open the week menu — bounded and retried, never a 30s hang.

        This replaces a bare `tbox.click()`, the ONE unguarded click left in
        this function (every other one carries an explicit timeout). A cover
        over the combobox does not REFUSE a click, it INTERCEPTS it, so
        Playwright waits out its full 30s default and then raises. The usual
        cover is the same `div.tab-glass` outside-click catcher _close_dropdown
        already documents — left up by another filter card's menu — and the
        other is Tableau's own loading overlay on a slow viz. Nothing cleared
        it, so all three of download_crosstab_patchright's attempts hit the
        identical wall and ~95s later Retail JE was dropped off the board
        (2026-09-20, `Locator.click: Timeout 30000ms exceeded`).

        So: take the glass down first, then click bounded, three passes. The
        return value is whether week options are actually ON SCREEN, not
        whether a click was dispatched — a click that lands on the glass reads
        as a perfectly good click.

        Never raises. A menu that won't open leaves the view on its own week,
        which parse()'s staleness guard vets before anything is written."""
        for i in range(3):
            if _weeks(viz):
                return True                   # already open
            if i:
                _close_dropdown(page, viz)    # whatever covered it, take it down
            try:
                tbox.click(timeout=8000)      # bounded — never the 30s default
            except Exception:  # noqa: BLE001 — the next pass clears the cover
                if verbose:
                    print("  [je] week dropdown click intercepted — clearing "
                          f"the overlay and retrying ({i + 1}/3)")
            page.wait_for_timeout(1200)
        return bool(_weeks(viz))

    def pre_export(page, viz):
        pre_export.left_view_week = False   # reset: the download retry re-runs us
        pre_export.week_not_posted = False
        tbox, cur = _find_box(page, viz)
        if tbox is None:
            if verbose:
                print("  [je] ⚠ 'Sales Week Ending' dropdown not found — "
                      "leaving whatever week the view shows")
            pre_export.left_view_week = True
            return
        if cur == label:
            return   # already on the target week

        _open_dropdown(page, viz, tbox)
        weeks = _weeks(viz)
        if not weeks:
            # Two ways to land here and ONE right answer to both: the menu
            # never opened (something covered the combobox for all three
            # passes), or the combobox we found belongs to a different filter
            # card. Either way there is nothing week-shaped to click, so leave
            # the view on its own week rather than click blindly in there.
            # parse() reports is_current_week off what the crosstab actually
            # shows, so a week we failed to drive is caught before a single
            # cell is written — and a section that pulls is worth more than a
            # section dropped over a 30s timeout.
            if verbose:
                print(f"  [je] ⚠ no week options under {cur!r} — not touching "
                      "it; leaving the view's own week")
                _log_menu(viz)
            _close_dropdown(page, viz)
            pre_export.left_view_week = True
            return
        if label not in [w for w, _ in weeks]:
            # JE hasn't posted this week yet — nothing to select. Close + bail;
            # parse() will report is_current_week=False and the caller skips.
            if verbose:
                print(f"  [je] week {label} not in the dropdown yet "
                      "(JE hasn't posted it) — leaving selection unchanged")
            _close_dropdown(page, viz)
            pre_export.left_view_week = True
            pre_export.week_not_posted = True
            return

        _only(page, viz, label)    # fast path; the loop below verifies it
        for _ in range(4):
            weeks = _weeks(viz)
            wrong = [w for w, ch in weeks if ch and w != label]
            on = any(w == label and ch for w, ch in weeks)
            if on and not wrong:
                break
            # Tick the target FIRST: Tableau re-selects everything when a
            # categorical filter would be left with nothing selected, so the
            # target has to be on before the others come off.
            if not on:
                _set(viz, page, label, True)
                continue
            for w in wrong:
                _set(viz, page, w, False)

        weeks = _weeks(viz)        # last look while the menu is still open
        _apply(page, viz)          # commit BEFORE Escape — Escape is Cancel
        _close_dropdown(page, viz)  # collapse (never via the combobox — see above)
        page.wait_for_timeout(2500)
        final = _box_text(tbox)
        if final != label:         # the box lags the clicks on a slow viz
            page.wait_for_timeout(2500)
            final = _box_text(tbox)
        if final != label:
            # `tbox` is the Nth combobox of the viz, picked BEFORE the menu
            # opened. Tableau re-renders the filter cards when a week is
            # applied, so the Nth box can now be a different card — look again.
            again, txt = _find_box(page, viz)
            if again is not None:
                final = txt
        if verbose:
            print(f"  [je] Sales Week Ending set to {final}")
        ticked = [w for w, ch in weeks if ch]
        if final != label and ticked == [label]:
            # 2026-09-28, twice (the 06:xx fill AND the 14:30 catch-up): the
            # menu's last look had ONLY the target ticked, yet the box read
            # '(None)' — and the 09:07 re-run of the very same view was clean.
            # The Apply-button fix (d7be0057) didn't stop it. The ticks are the filter's real state; the box text is the
            # part that lies. So don't drop the section over it: download, and
            # let fetch() check that the crosstab shows this week and ONLY
            # this week — the data is the verdict, not the label.
            if verbose:
                print(f"  [je] ⚠ box reads {final!r} but the menu had only "
                      f"{label} ticked — downloading; the crosstab is checked")
            return
        if final != label:
            # raise so download_crosstab_patchright's retry re-navigates and
            # re-applies the selection on a fresh load. The option dump rides
            # along: a box reading '(Multiple values)' says nothing about WHICH
            # weeks are stuck on, and the menu is gone by the time anyone looks.
            raise RuntimeError(
                f"JE week select failed: box={final!r} expected {label!r}; "
                f"ticked weeks: {', '.join(ticked or ['(none)'])} "
                f"(of {len(weeks)} week option(s))")

    pre_export.left_view_week = False
    pre_export.week_not_posted = False
    return pre_export


class WeekNotPosted(RuntimeError):
    """JE's dropdown has no option for the current week yet — JE simply has
    not posted it (every Tuesday morning: Monday lands ~13:53). The crosstab
    then shows the saved view's OWN week (7/5/2026), which is not last week, so
    the adapter's stuck-filter check (WE 10.18) read it as a broken pull and
    dropped Retail JE every Tuesday (2026-10-27). Raised so the caller can tell
    'not posted' apart from 'filter never driven'."""


# The sheets JE's view still renders when the week has no rows. 'Total Raw
# Sales by RTL' joined 'Latest Update' by Wed 2026-12-09: the week WAS in the
# dropdown (set to 12/13/2026) but 'Daily Sales by ICD' had no rows, so it was
# left out of the dialog; Retail JE dropped at 05:34 and 07:59 and held the
# Org email over a board that already read JE 0/0.
_EMPTY_VIEW_THUMBS = ("latest update", "total raw sales by rtl")


def empty_week_dialog(err: BaseException, today: Optional[dt.date] = None) -> bool:
    """True when the crosstab failed because JE's view is EMPTY on the week's
    first completed day — JE hasn't posted it, same as a week missing from the
    dropdown, so it is a wait, not a failure.

    Tue 2026-09-29, all day: "Couldn't find the 'Daily Sales by ICD' sheet in
    the Crosstab dialog — saw 1 thumb(s): ['Latest Update']". The dropdown path
    (left_view_week) never ran: the view rendered with nothing but its
    'Latest Update' sheet, and Retail JE dropped at 07:53 and again at 14:30.

    Narrow on purpose: only while the reporting week has at most TWO completed
    days (Tue and Wed — the same window WeekNotPosted waits through: JE is a
    day behind, so Wednesday morning it has posted Monday only, and a Monday
    with no JE sales is an empty table), and only when the dialog listed
    nothing or just _EMPTY_VIEW_THUMBS — a dialog naming any other sheet is a
    renamed/changed view and still raises. From Thursday an empty view fails
    loud: three days with no JE rows is a frozen feed, not a slow week."""
    from automations.org_sales_board import section_pull, week as _wk
    if len(_wk.completed_days(today or dt.date.today())) > 2:
        return False
    thumbs = section_pull._thumbs_listed(str(err))
    if thumbs is None:
        return False
    return all(t.strip().lower() in _EMPTY_VIEW_THUMBS for t in thumbs)


def view_is_empty(err: BaseException) -> bool:
    """JE's view has no rows for the week, whatever the day: the dropdown has
    no such week, or the crosstab dialog lists only _EMPTY_VIEW_THUMBS. A dialog
    with NOTHING in it does not count: that can be a page that never loaded."""
    from automations.org_sales_board import section_pull
    if isinstance(err, WeekNotPosted):
        return True
    thumbs = section_pull._thumbs_listed(str(err))
    return bool(thumbs) and all(
        t.strip().lower() in _EMPTY_VIEW_THUMBS for t in thumbs)


# "JE IS EMPTY TODAY", FOR THE EMAIL GATE (Eve 2026-12-12). From Thursday an
# empty JE fails the section, which is right for the ticket — but it also held
# the Org and Country emails four days running over a campaign nobody had loaded.
# The pull leaves this note and board_emails.auto_send lets those emails go. Only
# an EMPTY view leaves it; every live pull clears it first, so a later JE failure
# of any other kind still holds.
_EMPTY_NOTE = (Path(__file__).resolve().parents[2] / "output" / "state"
               / "je_empty.json")


def clear_empty() -> None:
    try:
        _EMPTY_NOTE.unlink()
    except FileNotFoundError:
        pass


def note_empty(day: dt.date) -> None:
    _EMPTY_NOTE.parent.mkdir(parents=True, exist_ok=True)
    _EMPTY_NOTE.write_text(json.dumps({"day": day.isoformat()}),
                           encoding="utf-8")


def empty_on(day: dt.date) -> bool:
    """Did the last live pull find JE's view empty on `day`? Unreadable = no."""
    try:
        return (json.loads(_EMPTY_NOTE.read_text(encoding="utf-8"))["day"]
                == day.isoformat())
    except (OSError, ValueError, KeyError, TypeError):
        return False


def fetch(out_path: Optional[Path] = None, verbose: bool = False, page=None,
          today: Optional[dt.date] = None) -> Path:
    """Download the JE 'Daily Sales by ICD' crosstab, driving the
    'Sales Week Ending' filter to the current reporting week (the saved
    view's pinned week is unreliable — see module docstring)."""
    out_path = out_path or Path(tempfile.gettempdir()) / "je_daily_sales.csv"
    label = _week_label(today or dt.date.today())
    hook = _drive_week_selection(label, verbose)
    download_crosstab_patchright(CV_URL, WORKSHEET, out_path, verbose=verbose,
                                 page=page, pre_export=hook)
    # When the hook LEFT the view on its own week (JE hasn't posted this week —
    # every Tuesday — or the filter card wasn't there), the crosstab is SUPPOSED
    # to show another week: parse() flags it not-current and the adapter fills
    # nothing. Checking it here raised instead and dropped Retail JE on
    # Tue 2026-09-29 ("shows week(s) 7/5/2026, expected only 10/4/2026").
    if hook.week_not_posted:
        raise WeekNotPosted(f"JE hasn't posted week {label} yet (not in the "
                            f"'Sales Week Ending' dropdown)")
    if not hook.left_view_week:
        _check_one_week(out_path, label)
    return out_path


def _check_one_week(csv_path: Path, label: str) -> None:
    """Raise unless the crosstab shows week `label` and no other week.

    The pre-export hook lets a download through when the menu's ticks were
    right but the combobox text disagreed (see pre_export). This is what makes
    that safe: a (None) selection exports no header, an (All)/(Multiple
    values) one repeats several week-ending dates on the 'ICD Office Name'
    row — either way the section is dropped instead of filled wrong."""
    rows = _read_rows(csv_path)
    hdr = next((r for r in rows
                if any(c.strip() == "ICD Office Name" for c in r)), None)
    if hdr is None:
        raise RuntimeError(f"JE crosstab has no 'ICD Office Name' header "
                           f"({len(rows)} row(s)) — expected week {label}")
    shown = {m.group(0) for c in hdr for m in [_WE_RE.search(c.strip())] if m}
    if shown and shown != {label}:
        raise RuntimeError(f"JE crosstab shows week(s) "
                           f"{', '.join(sorted(shown))}, expected only {label}")


def _read_rows(csv_path: Path) -> list[list[str]]:
    for enc in ("utf-16-le", "utf-8-sig", "utf-8"):
        try:
            rows = list(csv.reader(open(csv_path, encoding=enc), delimiter="\t"))
            if rows and len(rows[0]) > 1:
                return rows
        except Exception:
            continue
    return []


def parse(csv_path: Path, today: Optional[dt.date] = None) -> dict:
    """Parse the JE crosstab.

    Returns:
      {
        "week_ending": date | None,   # the Sunday the view shows
        "is_current_week": bool,      # week_ending == this week's Sunday
        "reps": { "<office> | <name>": {
                    "office": str, "name": str,
                    "days": {weekday_idx: int},   # only days with data
                    "total": int | None } },
        "office_total": {"days": {...}, "total": int|None},
      }
    Blank day cells are omitted (not 0) — JE posts a day behind.
    """
    rows = _read_rows(csv_path)
    if not rows:
        return {"week_ending": None, "is_current_week": False,
                "reps": {}, "office_total": {}}

    # Find the header row (has 'ICD Office Name'). The per-day labels
    # ('6/08 Mon' …) may sit ON this row OR on a row just above it — the
    # 'ThisWeek' view puts them one row up and repeats the week-ending date
    # ('6/14/2026') on the 'ICD Office Name' row.
    hdr_i = next((i for i, r in enumerate(rows)
                  if any(c.strip() == "ICD Office Name" for c in r)), None)
    if hdr_i is None:
        return {"week_ending": None, "is_current_week": False,
                "reps": {}, "office_total": {}}
    header = [c.strip() for c in rows[hdr_i]]
    office_i = header.index("ICD Office Name")
    name_i = header.index("ICD Name") if "ICD Name" in header else office_i + 1
    total_i = header.index("Total") if "Total" in header else None

    today = today or dt.date.today()
    # Day columns: take each column's 'm/d Mon' label from the header row OR
    # the rows just above it (whichever carries it).
    col_date: dict[int, dt.date] = {}   # column index -> actual date
    sun_date: Optional[dt.date] = None
    hdr_rows = [r for r in (hdr_i, hdr_i - 1, hdr_i - 2) if 0 <= r < len(rows)]
    ncols = max((len(rows[r]) for r in hdr_rows), default=0)
    for ci in range(ncols):
        for hr in hdr_rows:
            if ci >= len(rows[hr]):
                continue
            m = _DAY_RE.search((rows[hr][ci] or "").strip())
            if m:
                d = _infer_date(int(m.group(1)), int(m.group(2)), today)
                if d is not None:
                    col_date[ci] = d
                    if m.group(3) == "Sun":
                        sun_date = d
                break

    # Week-ending: prefer an explicit M/D/YYYY on the header row (the view
    # repeats the week-ending Sunday across the day columns, e.g. '6/14/2026');
    # else the Sunday column's date; else latest day rolled forward to Sunday.
    week_ending: Optional[dt.date] = None
    for cell in header:
        m = _WE_RE.search(cell)
        if m:
            try:
                week_ending = dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
            except ValueError:
                week_ending = None
            if week_ending:
                break
    if week_ending is None:
        week_ending = sun_date
    if week_ending is None and col_date:
        latest = max(col_date.values())
        week_ending = latest + dt.timedelta(days=(6 - latest.weekday()))
    # The board's active reporting week-ending Sunday (rolls Tuesday — on
    # Monday this is last week's Sunday, so JE fills the just-finished week).
    from automations.org_sales_board import week as _wk
    cur_sunday = _wk.reporting_sunday(today)
    is_current = (week_ending == cur_sunday)

    def _num(s: str):
        s = (s or "").strip().replace(",", "")
        if not s:
            return None
        try:
            return int(float(s))
        except ValueError:
            return None

    reps: dict = {}
    office_total: dict = {"days": {}, "total": None}
    for r in rows[hdr_i + 1:]:
        if len(r) <= office_i:
            continue
        office = r[office_i].strip()
        name = r[name_i].strip() if name_i < len(r) else ""
        if not office and not name:
            continue
        is_grand = office == "Grand Total" or name == "Total"
        days = {}
        for ci, d in col_date.items():
            if ci < len(r):
                v = _num(r[ci])
                if v is not None:
                    days[d] = v
        total = _num(r[total_i]) if (total_i is not None and total_i < len(r)) else None
        if is_grand:
            office_total = {"days": days, "total": total}
        else:
            reps[f"{office} | {name}"] = {
                "office": office, "name": name, "days": days, "total": total,
            }

    return {
        "week_ending": week_ending,
        "is_current_week": is_current,
        "reps": reps,
        "office_total": office_total,
    }


def to_board_pull(parsed: dict, metric: str = METRIC) -> dict:
    """Convert parse() output to the board adapter shape the section-fill
    engine consumes: {owner_norm: {metric: {date: value}}}. Keyed by the
    ICD owner NAME (the JE 'ICD Name'), normalized the same way the board
    matches its rows."""
    from automations.alphalete_org_report.tableau_http import _norm_owner
    out: dict = {}
    for rec in parsed.get("reps", {}).values():
        name = rec.get("name") or ""
        days = rec.get("days") or {}
        if not name or not days:
            continue
        out.setdefault(_norm_owner(name), {})[metric] = dict(days)
    return out
