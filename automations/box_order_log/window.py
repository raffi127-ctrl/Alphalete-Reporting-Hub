"""Force the BOX Order Log's date window at pull time.

Why this exists (2026-08-01): the Smart Circle source view
`B2BBOXEnergyTracker → BoxOrderLog` carries **Start Date / End Date** filter
controls, and their saved value drifts — on 2026-08-01 it was pinned to a
two-day window (7/20–7/21) for EVERY office (Carlos, Roshan, Ryan, Abel), so
the raw crosstab came back with almost nothing and the Slack workbook/PNG
showed just two reps. The Google Sheet survived only because it MERGES each
pull with its existing rows; the daily workbook + payout image are built off
the raw pull, so they mirrored the truncated feed.

We don't own that Tableau workbook and can't stop the filter from drifting, so
we adapt: every pull DRIVES the Start/End Date textareas to a wide window,
overriding whatever SCI has saved. Same mechanism as
`automations/uploaded/order_log._set_order_log_dates_sync` — the AT&T order
log already does this for the same reason.

The hook runs after the viz hydrates and on every retry (a re-navigation
resets the view to its saved range), so the dates are re-applied each attempt.

SECOND DRIFTING CONTROL — the pinned ID filters (2026-08-07)
------------------------------------------------------------
Roshan reported her "accepted by supplier" count looked far too low (34 for the
week when her office had sold ~88). It was: the true count was 120. The cause
was NOT the dates — a probe confirmed the End Date textarea reads back
`8/7/2026` and the export still stopped at 7/30.

The view also carries **Contract ID** and **Account Id** categorical quick
filters whose saved state has `(All)` UNCHECKED, with tens of thousands of IDs
individually checked (44,356 checkbox nodes in the DOM on 2026-08-07). That
include-list is a frozen snapshot: every contract created after it was saved is
excluded, whatever date window we type. So the export's max Sale Date sat at
7/30 for eight straight days while Accepted Date kept advancing to 8/6 — the
same pinned contracts kept getting accepted, but no new sale ever entered.

So the hook now releases those two filters before setting the dates. Two
things make that fiddly and are load-bearing here:

  * The `(All)` item ignores mouse clicks — `.click()`, `.click(force=True)`,
    a click on the inner `<a>`, and `dispatch_event('click')` all leave
    aria-checked='false'. Only **focus + Space** flips it. (The date textareas
    need force=True for the same overlay; the checkboxes need the keyboard.)
  * We locate the item by its `id`, which embeds the field name, rather than
    walking the filter panels — enumerating a 44k-checkbox panel's inner_text
    is slow enough to matter on every pull.

Releasing the filters FIRST and setting the dates second is deliberate: the
saved range is narrow (7/20–7/21), so the expensive all-contracts requery runs
against a small window before we widen it.

THE CONTROL IS A DROPDOWN NOW (2026-08-17)
------------------------------------------
"SCI removed the filters" (below, 2026-08-13) was wrong, and it cost days. On
8/17 Eve opened the view by hand and saw `Contract ID` reading **"Multiple
values"** — the filter is still there, it just renders as a COLLAPSED dropdown
instead of an expanded checkbox list, and a collapsed dropdown has no items in
the DOM at all until you open it. That is why the probe counted zero nodes
carrying the field name: it was looking for the items, and the items don't exist
yet. Hidden ≠ removed.

So the release now has two paths, tried in order:

  1. EXPANDED list — `_all_item`, the original path, one locator and done.
  2. COLLAPSED dropdown — find the field's combo box, open it, tick `(All)`
     inside the menu it renders, close it. Same keyboard trick as path 1: the
     menu item ignores mouse clicks and only flips on Space.

Finding the combo is the fiddly half, because the collapsed control carries the
VALUE ("Multiple values"), not the field name — the name lives in a separate
title element. We try, in order: an `id`/`aria-label` that names the field, then
the title text walked up to the nearest ancestor holding a combo box. When none
of them match, the log prints every combo it DID see with its title and value,
so the next run tells us what the DOM looks like instead of just "not found" —
the same lesson as `describe_filters`.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from typing import Callable, Optional, Sequence, Tuple

# Where this module's own small state lives (the extract's high-water mark).
# Repo-relative so it follows the checkout on every machine.
OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output" / "box_order_log"

# Pull comfortably wider than the report's rolling 6-week (42-day) window so the
# merge and the payout "last week & this week" always have full data, with room
# to spare. ~10 weeks matches the old "full pull" scope.
WINDOW_DAYS = 70


def default_window(today: Optional[dt.date] = None,
                   days: int = WINDOW_DAYS) -> Tuple[dt.date, dt.date]:
    """(start, end) window ending today, `days` back. End=today keeps today's
    sales (Carlos counts by sale date)."""
    today = today or dt.date.today()
    return today - dt.timedelta(days=days), today


def _fmt(d: dt.date) -> str:
    """Tableau's date textareas accept M/D/YYYY with no leading zeros."""
    return "{}/{}/{}".format(d.month, d.day, d.year)


# Categorical quick filters on the view whose saved include-lists pin the
# result set to a stale snapshot of IDs. Releasing them to (All) is what lets
# sales newer than that snapshot into the export at all. See the module
# docstring for how this was found.
PINNED_ID_FILTERS = ("Contract ID", "Account Id")

# The owner dropdown SCI added to BoxOrderLog (found 2026-11-24). For Raf's
# login it opened on 'ROSHAN AHMAD [Sapphire Marketing, Inc]', so every
# all-owners pull came back with Roshan's rows only: Abel's email had nothing
# to send, on the base view AND the ALLEXPORDERLOG team view. Released ONLY for
# the pulls that pick their owner in code (run_owner, per_office, the campaign
# stamper) — Carlos's own post reads his CarlosOrderLog custom view, where this
# dropdown is what keeps it to his office, so it must stay as saved there.
OWNER_FILTERS = ("Owner & Office",)


def _all_item(viz, field: str):
    """The '(All)' checkbox for one categorical filter.

    Matched on the DOM id, which embeds the field name, e.g.
        FI_federated.0brn…,none:<BOM>Contract ID:nk98096…_(All)
    Walking the filter panels instead means reading the inner_text of a panel
    holding tens of thousands of checkboxes on every single pull.
    """
    return viz.locator(
        '[role="checkbox"][id*="{}"][id$="_(All)"]'.format(field)).first


# --- collapsed dropdown ("Multiple values") -----------------------------------
# A quick filter shown as a dropdown renders NOTHING of its item list until it is
# opened, so every selector that looks for the items comes back empty and reads
# exactly like "the filter was removed". These are the pieces of the open/tick
# dance; see the module docstring for how 2026-08-13 got this wrong.

# Which part of a .tabComboBox opens the menu differs by Tableau build (label /
# name container / arrow button), so we try each — same finding as the b2b_metrics
# week dropdown, 2026-08-17.
_COMBO = ".tabComboBox"
_COMBO_OPENERS = (".tabComboBox", ".tabComboBoxButton", ".tabComboBoxName")
# The item list, spelled a few ways depending on whether the filter is a plain
# list or a searchable one.
_MENU_ITEMS = (".QFCheckbox", '[role="checkbox"]', ".tabMenuItemName",
               ".tabComboBoxMenuItem", '[role="option"]', '[role="menuitem"]',
               ".tabMenuItem")
# NOT a title source: `.tabComboBoxNameContainer` holds the VALUE ('(All)',
# '(Multiple values)'), which is why describe_filters' "quick-filter titles" line
# printed six values and no field name. The name comes from _combo_label.


def _text(loc, timeout_ms: int = 4_000) -> str:
    """Squashed inner_text, or '' — never raises. Tableau prefixes a checked item
    with a ✓ glyph, which is state, not name."""
    try:
        return " ".join((loc.inner_text(timeout=timeout_ms) or "").split()
                        ).lstrip("✓").strip()
    except Exception:                                       # noqa: BLE001
        return ""


def _is_all(text: str) -> bool:
    """Does this menu item name the '(All)' entry? Tableau writes '(All)'; some
    builds and locales drop the parens."""
    return text.strip().strip("()").casefold() == "all"


def _combo_label(viz, combo) -> str:
    """The FIELD name behind a collapsed dropdown, e.g. 'Filter Contract ID
    Inclusive (All)'.

    Probed against the live view 2026-08-17: the combo's own text is the VALUE
    ('(All)', '(Multiple values)') and nothing about it names the field, but
    Tableau points `aria-labelledby` at a label node that does. The grandparent's
    text carries the same sentence and is the fallback for a build that drops the
    attribute — those two are the only places the name appears at all.
    """
    try:
        lab = combo.get_attribute("aria-labelledby")
    except Exception:                                       # noqa: BLE001
        lab = None
    if lab:
        # An id, not a class: match it exactly rather than through CSS escaping
        # (Tableau's ids carry dots and colons).
        got = _text(viz.locator('[id="{}"]'.format(lab)).first, timeout_ms=2_000)
        if got:
            return got
    return _text(combo.locator("xpath=../.."), timeout_ms=2_000)


def _fold(text: str) -> str:
    """Label text for COMPARISON only: casefolded, invisible characters and all
    whitespace dropped. On 2026-09-16 the live label read 'Filter \ufeffContract
    ID' after an SCI re-publish; a BOM / zero-width / no-break space anywhere in
    the name must not turn a present filter into an 'absent' one."""
    return re.sub(r"[\s\u200b-\u200f\u2060\ufeff\xa0]+", "",
                  text or "").casefold()


def _field_combo(viz, field: str):
    """(locator, how) for `field`'s collapsed dropdown, or (None, reason).

    Two ways in, cheapest first. An ATTRIBUTE naming the field is unambiguous
    when it's there (older builds put it in the id). Otherwise we read each
    dropdown's label — see _combo_label — which is what the live view actually
    offers.
    """
    for sel in ('{}[id*="{}"]'.format(_COMBO, field),
                '[aria-label*="{}"]{}'.format(field, _COMBO),
                '{}[aria-label*="{}"]'.format(_COMBO, field)):
        try:
            loc = viz.locator(sel).first
            if loc.count():
                return loc, "attribute"
        except Exception:                                   # noqa: BLE001
            continue
    try:
        combos = viz.locator(_COMBO)
        for i in range(min(combos.count(), 25)):
            combo = combos.nth(i)
            if _fold(field) in _fold(_combo_label(viz, combo)):
                return combo, "label"
    except Exception:                                       # noqa: BLE001
        pass
    return None, "no combo box carries or is labelled {!r}".format(field)


def _describe_combos(viz, limit: int = 12) -> str:
    """Every dropdown on the view as 'title=value', for the log. A release that
    can't find its field must say what it DID see, or the next run is another
    round of guessing."""
    out = []
    try:
        combos = viz.locator(_COMBO)
        for i in range(min(combos.count(), limit)):
            combo = combos.nth(i)
            out.append("{}={!r}".format(
                _combo_label(viz, combo) or "?", _text(combo)))
    except Exception as exc:                                # noqa: BLE001
        return "<combo probe failed: {!r}>".format(exc)
    # One per line: logtail cuts every line at 200 chars, and on 2026-09-17 the
    # one list that explained an 'absent' filter was past the cut.
    return "".join("\n       · " + o for o in out) or "(no dropdowns)"


def _text_filter(viz, field: str):
    """`field`'s TYPE-IN box (textarea/input), or None.

    2026-09-17 (Eve, on the live view): Contract ID and Account Id are no longer
    dropdowns but free-text boxes, like Start/End Date. An EMPTY box filters
    nothing, so it is as clean as (All) — but the release only knew checklists
    and dropdowns, called them 'absent', and aborted every BOX pull."""
    for sel in _TEXT_BOXES:
        try:
            boxes = viz.locator(sel)
            for i in range(min(boxes.count(), 25)):
                box = boxes.nth(i)
                if _bare_field(_box_label(box)) == _fold(field):
                    return box
        except Exception:                                   # noqa: BLE001
            continue
    return None


def _bare_field(label: str) -> str:
    """Folded field name with Tableau's quick-filter wrapper removed. The 09:25
    probe read the Account Id box as `textarea.QueryBox` labelled
    'Filter Account Id Inclusive' — an exact match on 'Account Id' missed it."""
    return re.sub(r"^filter|(?:in|ex)clusive$", "", _fold(label))


# The 09:16 probe found ONLY the two date textareas carrying an aria-label —
# the ID boxes Eve saw carry none, so they are named by the title above them.
_TEXT_BOXES = ("textarea",
               "input:not([type]), input[type=text], input[type=search]")


def _box_label(box) -> str:
    """A type-in box's field name: its aria-label, else the nearest ancestor's
    SHORT text (a long one is a container holding several filters)."""
    try:
        lab = box.get_attribute("aria-label")
    except Exception:                                       # noqa: BLE001
        lab = None
    if lab:
        return lab
    for up in ("..", "../..", "../../.."):
        got = _text(box.locator("xpath=" + up), timeout_ms=1_000)
        if got:
            return got if len(got) <= 40 else ""
    return ""


def _release_text(page, field: str, box, verbose: bool) -> str:
    """'already_all' if the box is empty, 'released' if we emptied it, else
    'stuck'. A typed value in an ID box is exactly a pin, so it is cleared."""
    try:
        value = (box.input_value(timeout=4_000) or "").strip()
        if not value:
            if verbose:
                print("  -> BOX filter {!r} is a text box and it is EMPTY — "
                      "nothing pinned".format(field), flush=True)
            return "already_all"
        if verbose:
            print("  -> BOX filter {!r} text box holds {!r} — clearing it".format(
                field, value), flush=True)
        box.fill("")
        box.press("Enter")
        page.wait_for_timeout(3_000)
        if not (box.input_value(timeout=4_000) or "").strip():
            return "released"
    except Exception:                                       # noqa: BLE001
        pass
    return "stuck"


def describe_text_boxes(viz, fields: Sequence = PINNED_ID_FILTERS) -> str:
    """Read-only, for --probe-filters: every type-in box on the view as
    label=value, then what the release would decide for each pinned field."""
    lines = ["--- text boxes ---"]
    for sel in ("textarea", "input"):
        try:
            boxes = viz.locator(sel)
            for i in range(min(boxes.count(), 25)):
                box = boxes.nth(i)
                lines.append("· {} type={} class={} label={!r} value={!r}".format(
                    sel, box.get_attribute("type"),
                    (box.get_attribute("class") or "")[:30],
                    _box_label(box)[:40], box.input_value(timeout=4_000)))
        except Exception as exc:                            # noqa: BLE001
            lines.append("· {} probe failed: {!r}".format(sel, exc))
    for field in fields:
        box = _text_filter(viz, field)
        if box is None:
            lines.append("{}: no text box".format(field))
            continue
        try:
            value = (box.input_value(timeout=4_000) or "").strip()
        except Exception as exc:                            # noqa: BLE001
            value = "<unreadable {!r}>".format(exc)
        lines.append("{}: text box, {}".format(
            field, "EMPTY — unpinned" if not value else "holds {!r}".format(value)))
    return "\n".join(lines)


def _apply_button(viz):
    """The open dropdown's 'Apply' button, or None when the filter applies on
    its own. Live markup (2026-11-24): `.tab-button` 'Cancel' / 'Apply' inside
    `.CFApplyButtonContainer`."""
    try:
        btns = viz.locator(".tab-button")
        for i in range(min(btns.count(), 10)):
            b = btns.nth(i)
            if _text(b, timeout_ms=2_000).strip().casefold() == "apply":
                return b
    except Exception:                                       # noqa: BLE001
        pass
    return None


def _clear_menu_cover(page, viz, verbose: bool = True) -> None:
    """Close an open filter menu and take down the cover it leaves behind.

    While a menu is open Tableau lays an invisible `div.tab-glass` over the
    whole view. Apply commits the filter but does not close the menu, so the
    next click, the toolbar's Download, was intercepted for its full 30s on all
    three tries: Ryan's Box thread failed twice on 2026-12-27, and on 12/26 the
    pull only landed on the try where the filter already read (All) and no menu
    was opened. Same cover, same cure as org_sales_board.je_pull's
    _close_dropdown: Escape, then force-click each cover, then remove what is
    left. ONLY call this once the filter is applied: on an unapplied menu
    Escape is Cancel. Best-effort, never raises."""
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
    except Exception:                                       # noqa: BLE001
        pass
    try:
        for _ in range(2):
            covers = viz.locator(".tab-glass")
            n = covers.count()
            if not n:
                return
            for i in reversed(range(n)):        # topmost (last) first
                try:
                    covers.nth(i).click(timeout=3_000, force=True)
                except Exception:                           # noqa: BLE001
                    pass
            page.wait_for_timeout(400)
        covers = viz.locator(".tab-glass")
        n = covers.count()
        for i in reversed(range(n)):
            covers.nth(i).evaluate("el => el.remove()")
        if n and verbose:
            print("  -> removed {} leftover menu cover(s) so Download can be "
                  "clicked".format(n), flush=True)
    except Exception:                                       # noqa: BLE001
        pass


def _release_dropdown(page, viz, field: str, verbose: bool,
                      settle_ms: int = 15_000) -> str:
    """Open `field`'s dropdown and tick '(All)'.

    Returns one of:
      'released' — it now reads (All), the export is uncapped for this field
      'stuck'    — the dropdown IS on the view but wouldn't go to (All): a real
                   problem, worth the retry pass
      'absent'   — no dropdown for this field, so this isn't the control shape
                   in play and the caller should keep looking

    Fail-soft like everything else here: any step that doesn't work logs what it
    saw, and the caller's send gate still refuses to ship a capped pull."""
    combo, how = _field_combo(viz, field)
    if combo is None:
        if verbose:
            print("  -> BOX filter {!r}: no dropdown either ({}). Saw: {}".format(
                field, how, _describe_combos(viz)), flush=True)
        return "absent"
    before = _text(combo)
    if _is_all(before):
        if verbose:
            print("  -> BOX filter {!r} dropdown already reads '(All)'".format(
                field), flush=True)
        return "released"
    if verbose:
        print("  -> BOX filter {!r} is a collapsed dropdown reading {!r} "
              "(found by {}) — opening it".format(field, before, how),
              flush=True)
    for opener in _COMBO_OPENERS:
        try:
            target = (combo if opener == _COMBO
                      else combo.locator(opener).first)
            if not target.count():
                continue
            try:
                target.click(timeout=15_000)
            except Exception:                               # noqa: BLE001
                target.focus()
                page.keyboard.press("Enter")
        except Exception:                                   # noqa: BLE001
            continue
        page.wait_for_timeout(2_500)
        for sel in _MENU_ITEMS:
            try:
                items = viz.locator(sel)
                n = min(items.count(), 300)
            except Exception:                               # noqa: BLE001
                continue
            for j in range(n):
                item = items.nth(j)
                if not _is_all(_text(item, timeout_ms=2_000)):
                    continue
                # Mouse clicks are swallowed by Tableau's click-capture overlay
                # on these items — verified 2026-08-07 against all four click
                # paths. Focus + Space is the only thing that flips them.
                try:
                    item.focus()
                    page.keyboard.press(" ")
                except Exception as exc:                    # noqa: BLE001
                    if verbose:
                        print("  ⚠ BOX filter {!r}: (All) found via {} but "
                              "wouldn't take the keypress ({!r})".format(
                                  field, sel, exc), flush=True)
                    continue
                # APPLY-BUTTON DROPDOWNS (Owner & Office, 2026-11-24): the tick
                # is only a draft until 'Apply' is pressed, and Escape CANCELS
                # it — the old path ticked (All), saw aria-checked=true, pressed
                # Escape and called it released while the view stayed on
                # Roshan. So press Apply when the menu has one, and judge by
                # the dropdown's own value, which an applied filter does update.
                apply_btn = _apply_button(viz)
                if apply_btn is not None:
                    try:
                        apply_btn.click(timeout=10_000)
                    except Exception as exc:                # noqa: BLE001
                        if verbose:
                            print("  ⚠ BOX filter {!r}: Apply wouldn't take "
                                  "the click ({!r})".format(field, exc),
                                  flush=True)
                        return "stuck"
                    page.wait_for_timeout(settle_ms)
                    # Close it BEFORE reading the value, so the verdict is
                    # about the view the download is going to see.
                    _clear_menu_cover(page, viz, verbose=verbose)
                    now = _text(combo)
                    ok = _is_all(now)
                    if verbose:
                        print("  -> BOX filter {!r} {} (Apply) — dropdown now "
                              "reads {!r}".format(
                                  field, "released to (All)" if ok
                                  else "did NOT flip", now), flush=True)
                    return "released" if ok else "stuck"
                # Un-pinning re-queries against every contract; give it room.
                page.wait_for_timeout(settle_ms)
                # Read the tick BEFORE Escape. Closing the menu detaches its
                # items, and Playwright's default get_attribute waits 30s for a
                # node that will never come back — 2026-09-15's rerun died
                # exactly there, turning a release into 'error'.
                checked = None
                try:
                    checked = item.get_attribute("aria-checked", timeout=2_000)
                except Exception:                           # noqa: BLE001
                    pass
                try:
                    page.keyboard.press("Escape")           # close the menu
                except Exception:                           # noqa: BLE001
                    pass
                now = _text(combo)
                ok = _is_all(now) or checked == "true"
                if verbose:
                    print("  -> BOX filter {!r} {} — dropdown now reads "
                          "{!r}".format(field,
                                        "released to (All)" if ok
                                        else "did NOT flip", now), flush=True)
                return "released" if ok else "stuck"
        if verbose:
            print("  -> BOX filter {!r}: {} opened no (All) item".format(
                field, opener), flush=True)
    try:
        page.keyboard.press("Escape")
    except Exception:                                       # noqa: BLE001
        pass
    if verbose:
        print("  ⚠ BOX filter {!r}: dropdown found but no '(All)' item in it — "
              "export stays capped to the saved ID list".format(field),
              flush=True)
    return "stuck"


def release_pinned_filters(page, viz, fields: Sequence = PINNED_ID_FILTERS,
                           verbose: bool = True,
                           hydrate_timeout_ms: int = 20_000) -> dict:
    """Check '(All)' on each pinned categorical filter that isn't already on.

    Returns {field: verdict}, verdict being one of:
      'released'   — we ticked (All) and read it back as checked. CONFIRMED clean.
      'already_all'— it was already (All) when we looked.      CONFIRMED clean.
      'stuck'      — the control is on the view and would NOT go to (All).
      'absent'     — nothing carrying the field name is in the DOM.
      'error'      — the attempt raised.
    Only the first two are positive confirmation. The rest are reported loudly by
    confirm_release() — see there for why 'absent' is not treated as good news.

    Fail-SOFT on purpose: a filter we can't reach must not kill the whole
    report (Carlos's daily Slack post rides this same hook). The runners
    compare the export's newest sale date against today and REFUSE to
    email/post a clearly-capped pull (see should_block_send), so a regression
    here can't silently ship a third of the numbers.

    WAIT FOR HYDRATION (2026-08-12): the viz loads the filter panel async, and
    `_all_item(...).count()` reads 0 the instant it's called if the checkbox
    hasn't rendered yet. That made the release SILENTLY skip on a slow load —
    the 4:29pm re-pull that day capped at 8/4 with "no (All) item found" for
    both filters, exactly this race. So each field now waits for its (All)
    item to attach before concluding it's absent, and the whole pass retries
    once if any field couldn't be released.

    THE CONTROLS ARE GONE (2026-08-13): SCI removed both quick filters from the
    workbook. A probe found ZERO nodes carrying "Contract ID" or "Account Id" in
    their id — not an unchecked (All), not a collapsed panel, nothing — while the
    Start/End Date textareas in the same panel still drive fine. And the pull is
    healthy without them: that morning's team export reached Carlos's 2026-08-12
    sales, so whatever pinned the include list left with the controls.

    So "field not on this view" is now the EXPECTED case and says so plainly. It
    used to shout "the pull may be capped" and burn 80s retrying (2 fields x 2
    attempts x 20s) on every single pull — a warning that fired every run, on
    every view, for a control that no longer exists. A field that IS present but
    won't flip is still a real problem and still warns. The release stays wired
    up: if SCI ever re-adds the filters, it starts working again on its own.
    """
    verdicts = {f: "error" for f in fields}
    unresolved = list(fields)
    for attempt in range(2):
        if not unresolved:
            break
        if attempt and verbose:
            print("  -> BOX filter release retry for {}".format(unresolved),
                  flush=True)
        still_pending = []
        for field in unresolved:
          try:
            box = _all_item(viz, field)
            # Give the async panel time to render before deciding it's missing.
            try:
                box.wait_for(state="attached", timeout=hydrate_timeout_ms)
            except Exception:
                pass
            if box.count() == 0:
                # No expanded (All). Before concluding anything, try the
                # COLLAPSED dropdown: it renders no items at all until opened,
                # which is what made 2026-08-13 read this as "SCI deleted the
                # control" when the filter was alive and capping the export.
                text_box = _text_filter(viz, field)
                if text_box is not None:
                    shape = _release_text(page, field, text_box, verbose)
                    verdicts[field] = shape
                    if shape == "stuck":
                        still_pending.append(field)
                    continue
                shape = _release_dropdown(page, viz, field, verbose)
                if shape == "released":
                    verdicts[field] = "released"
                    continue
                if shape == "stuck":
                    verdicts[field] = "stuck"
                    # The control IS there and we couldn't get it to (All) —
                    # a real cap, and worth the second pass.
                    still_pending.append(field)
                    continue
                # Still nothing. If NOTHING on the view carries the field name,
                # the filter really isn't here — nothing to release, don't retry.
                # If the field IS there but its (All) isn't, that's the 8/12
                # hydration race and worth another pass.
                present = viz.locator('[id*="{}"]'.format(field)).count()
                if not present:
                    if verbose:
                        print("  -> BOX filter {!r} not on this view — nothing "
                              "to release".format(field), flush=True)
                    verdicts[field] = "absent"
                    continue
                if verbose:
                    print("  ⚠ BOX filter {!r}: {} node(s) but no (All) item "
                          "after {}s — the pull may be capped".format(
                              field, present, hydrate_timeout_ms // 1000),
                          flush=True)
                verdicts[field] = "stuck"
                still_pending.append(field)
                continue
            if box.get_attribute("aria-checked") == "true":
                if verbose:
                    print("  -> BOX filter {!r} already (All)".format(field),
                          flush=True)
                verdicts[field] = "already_all"
                continue
            # Mouse clicks are swallowed by Tableau's click-capture overlay
            # here — even force=True. The keyboard is the only thing that
            # toggles it. Verified 2026-08-07 against all four click paths.
            box.focus()
            page.keyboard.press(" ")
            # Un-pinning re-queries against every contract; give it room.
            page.wait_for_timeout(15_000)
            state = box.get_attribute("aria-checked")
            if verbose:
                print("  -> BOX filter {!r} released to (All) "
                      "(aria-checked={!r})".format(field, state), flush=True)
            verdicts[field] = "released" if state == "true" else "stuck"
            if state != "true":
                still_pending.append(field)
                if verbose:
                    print("  ⚠ {!r} did NOT flip — export will be capped to "
                          "the view's saved ID list".format(field), flush=True)
          except Exception as exc:                          # noqa: BLE001
            verdicts[field] = "error"
            still_pending.append(field)
            if verbose:
                print("  ⚠ BOX filter {!r} release failed ({!r}) — "
                      "continuing".format(field, exc), flush=True)
        unresolved = still_pending
    return verdicts


# Verdicts that are POSITIVE proof the filter isn't capping the export. Anything
# else — including "absent" — is an absence of evidence, not evidence of absence.
CONFIRMED_CLEAN = ("released", "already_all")


def _strict_filters() -> bool:
    """Should an unconfirmable filter ABORT the pull rather than just alert?

    ON by default since 2026-08-18. The escape hatch exists for one real case:
    if SCI genuinely removes a filter for good, every BOX pull would fail until
    someone edits PINNED_ID_FILTERS — set the env to keep the reports running
    while that edit is made and reviewed. It is not meant to live on."""
    import os
    return (os.environ.get("ALPHALETE_BOX_ALLOW_UNCONFIRMED") or ""
            ).strip().lower() not in ("1", "true", "yes")


def confirm_release(verdicts: dict, view_label: str = "BOX BoxOrderLog",
                    today: Optional[dt.date] = None, verbose: bool = True) -> bool:
    """Alert LOUDLY unless every filter is CONFIRMED clean. Returns True if it is.

    WHY 'absent' IS NOT GOOD NEWS (Megan 2026-08-17, after this cost three days
    of wrong numbers): on 8/13 the release found nothing carrying "Contract ID"
    and we concluded SCI had deleted the control, so the code was changed to say
    "not on this view — nothing to release" and move on quietly. That reading was
    wrong. The filter was alive the whole time, rendered as a COLLAPSED dropdown
    that puts no items in the DOM until it's opened — and it was pinned, capping
    every export at 8/13 while Abel, Roshan and Carlos were sent numbers built on
    it for three days. "I couldn't find the control" and "the control isn't there"
    produced identical, silent output, and the silence is what did the damage.

    So absence now speaks. If the dropdown path ALSO can't find it, we cannot
    confirm the view is unpinned, and that uncertainty is said out loud once a
    day rather than assumed away. If SCI genuinely does remove a filter for good,
    the fix is to drop that field from PINNED_ID_FILTERS — a deliberate, reviewed
    edit — not to let the code quietly assume it.

    One alert per (view, day) via tableau_freshness's dedupe, so a genuinely
    missing control is a single line a morning, not one per pull."""
    today = today or dt.date.today()
    bad = {f: v for f, v in (verdicts or {}).items() if v not in CONFIRMED_CLEAN}
    if not bad:
        if verbose:
            print("  -> BOX filters CONFIRMED unpinned: {}".format(
                ", ".join("{}={}".format(f, v) for f, v in sorted(
                    (verdicts or {}).items()))), flush=True)
        return True

    _WHY = {
        "absent": "could NOT be found on the view — neither an expanded (All) "
                  "nor a collapsed dropdown. Either SCI removed it or the panel "
                  "never rendered; we cannot tell, so we cannot certify the "
                  "export is uncapped",
        "stuck": "IS on the view and would NOT go to (All) — the export is "
                 "capped to the view's saved ID list",
        "error": "raised while being released — the view state is unknown",
    }
    lines = ["{!r} {}".format(f, _WHY.get(v, v)) for f, v in sorted(bad.items())]
    print("  ⚠ UNCONFIRMED BOX filter release: {}".format(" · ".join(lines)),
          file=__import__("sys").stderr, flush=True)
    try:
        from automations.shared import tableau_freshness as tfresh
        # Reuse the freshness alert's per-source-per-day dedupe and its
        # incident thread, so a pinned filter and the stale data it causes land
        # in the SAME conversation instead of two unrelated posts.
        tfresh.alert_unconfirmed_filter(
            source_key="{} filters".format(view_label), view_label=view_label,
            problems=lines, today=today, report=tfresh._current_report())
    except Exception:                                       # noqa: BLE001
        pass
    return False


def describe_filters(page, viz, limit: int = 25) -> str:
    """Dump what filter controls the loaded viz actually exposes.

    WHY (2026-08-13): both owner pulls capped again and the log said
    "no (All) item found after 20s" for BOTH fields on BOTH attempts. The
    2026-08-12 hardening added exactly that hydration wait, so 80s of waiting
    ruling the item absent is not a race — the node the selector describes is
    not in the DOM at all. Rather than guess at a new selector, this prints the
    ground truth: how many checkboxes the viz has, every id that ends in
    `_(All)` (whatever its field), and the quick-filter titles on the view.

    Read-only and defensive: every probe is wrapped, because the point is to
    come back with a description even when half the page is unexpected.
    """
    lines = ["--- filter probe ---"]

    def _try(label, fn):
        try:
            lines.append("{}: {}".format(label, fn()))
        except Exception as exc:                            # noqa: BLE001
            lines.append("{}: <probe failed: {!r}>".format(label, exc))

    _try("checkbox nodes", lambda: viz.locator('[role="checkbox"]').count())
    _try("nodes with id ending _(All)",
         lambda: viz.locator('[id$="_(All)"]').count())
    _try("date textareas",
         lambda: viz.locator('textarea[aria-label$="Date"]').count())

    def _all_ids():
        loc = viz.locator('[id$="_(All)"]')
        n = min(loc.count(), limit)
        return "\n" + "\n".join(
            "    {!r}".format(loc.nth(i).get_attribute("id")) for i in range(n)
        ) if n else "(none)"
    _try("ids ending _(All)", _all_ids)

    def _titles():
        # Tableau labels each quick filter's header with the field name; the
        # class has been stable across the SCI views we drive.
        loc = viz.locator(".tabComboBoxNameContainer, .fltrTitle, "
                          '[data-tb-test-id="filter-title"]')
        n = min(loc.count(), limit)
        return "\n" + "\n".join(
            "    {!r}".format((loc.nth(i).inner_text() or "").strip())
            for i in range(n)) if n else "(none)"
    _try("quick-filter titles", _titles)

    # Each pinned field, matched loosely: does ANY node carry the field name in
    # its id? If the field is present but has no _(All) child, the control is a
    # dropdown/search filter, not a checkbox list — a different release path.
    for field in PINNED_ID_FILTERS:
        _try("nodes with {!r} in id".format(field),
             (lambda f=field: viz.locator('[id*="{}"]'.format(f)).count()))

    # The 8/13 blind spot: a COLLAPSED dropdown has no items and no field name in
    # any id, so every probe above reads zero and the filter looks deleted. Its
    # value ("Multiple values") is right here and says otherwise.
    _try("dropdowns (title=value)", lambda: _describe_combos(viz))
    for field in PINNED_ID_FILTERS + OWNER_FILTERS:
        _try("dropdown for {!r}".format(field),
             (lambda f=field: "{} ({})".format(
                 _text(_field_combo(viz, f)[0]) if _field_combo(viz, f)[0]
                 else "(not found)", _field_combo(viz, f)[1])))

    lines.append("--- end filter probe ---")
    return "\n".join(lines)


def _describe_node(loc) -> str:
    """One menu node as 'text | role | class | aria-checked', for the log."""
    try:
        return "{!r} | role={} | class={} | checked={}".format(
            _text(loc, timeout_ms=1_500)[:60],
            loc.get_attribute("role", timeout=1_500),
            (loc.get_attribute("class", timeout=1_500) or "")[:60],
            loc.get_attribute("aria-checked", timeout=1_500))
    except Exception as exc:                                # noqa: BLE001
        return "<node probe failed: {!r}>".format(exc)


def describe_open_menus(page, viz, limit: int = 15) -> str:
    """Open each pinned field's dropdown and dump what the OPEN menu holds.

    WHY (2026-09-16): both fields read '(None)' and every opener "opened no
    (All) item", on the 7:00 pass and on a rerun. describe_filters only sees the
    collapsed box, so it can't say whether the menu opened at all, whether it
    lists values without an (All) row, or whether its items use a markup none
    of _MENU_ITEMS match. This answers that from the live view. Read-only: it
    ticks nothing, and closes each menu with Escape.
    """
    lines = ["--- open-menu probe ---"]
    for field in PINNED_ID_FILTERS:
        combo, how = _field_combo(viz, field)
        if combo is None:
            lines.append("{}: no dropdown ({})".format(field, how))
            continue
        lines.append("{}: dropdown reads {!r} (found by {})".format(
            field, _text(combo), how))
        for opener in _COMBO_OPENERS:
            try:
                target = (combo if opener == _COMBO
                          else combo.locator(opener).first)
                if not target.count():
                    lines.append("  {}: not inside the combo".format(opener))
                    continue
                target.click(timeout=15_000)
            except Exception as exc:                        # noqa: BLE001
                lines.append("  {}: click failed ({!r})".format(opener, exc))
                continue
            page.wait_for_timeout(3_000)
            lines.append("  after clicking {}: combo aria-expanded={}".format(
                opener, combo.get_attribute("aria-expanded", timeout=1_500)))
            for sel in _MENU_ITEMS + ('[role="listbox"]', ".tabMenu",
                                      ".tab-glass", ".tabDropdown",
                                      'input[type="text"]',
                                      'input[type="checkbox"]'):
                for scope_name, scope in (("viz", viz), ("page", page)):
                    try:
                        items = scope.locator(sel)
                        n = items.count()
                    except Exception:                       # noqa: BLE001
                        continue
                    if not n:
                        continue
                    lines.append("  {} {} -> {} node(s)".format(
                        scope_name, sel, n))
                    for j in range(min(n, limit)):
                        lines.append("      " + _describe_node(items.nth(j)))
            try:
                page.keyboard.press("Escape")
            except Exception:                               # noqa: BLE001
                pass
            page.wait_for_timeout(1_500)
            break                   # one opener that clicked is enough
    lines.append("--- end open-menu probe ---")
    return "\n".join(lines)


def capped_pull_warning(newest: Optional[dt.date],
                        today: Optional[dt.date] = None,
                        tolerance_days: int = 2) -> str:
    """A loud line when the export's newest sale date looks capped, else ''.

    This is the check that was missing on 2026-08-07: the pinned ID filters
    held max(Sale Date) at 7/30 for eight days and every run still looked
    healthy, because the only guard (`--require-fresh`) is designed to fail
    OPEN — the later pass ships regardless. A short pull now says so in the
    run output instead of quietly shipping a third of the real numbers.
    """
    today = today or dt.date.today()
    if newest is None:
        return ("⚠ CAPPED PULL: the export has no dated sales at all. "
                "Check the view's Start/End Date and the Contract ID / "
                "Account Id filters (they must read '(All)').")
    behind = (today - newest).days
    if behind <= tolerance_days:
        return ""
    return ("⚠ CAPPED PULL: newest sale is {} — {} days behind {}; the counts "
            "below UNDERSTATE reality. First thing to check is Contract ID / "
            "Account Id on the view — they must read '(All)', not 'Multiple "
            "values'.".format(newest, behind, today))


# The send/post gate is deliberately LOOSER than the warning above: a warning is
# cheap and should fire on any short pull (>2 days), but REFUSING to deliver is
# not — a false block means an owner gets no email that day. A real cap sits the
# frozen ID snapshot 5–8+ days behind; the widest legitimate gap is a weekend
# (Fri sale, Mon pull = 3 days). So block only at >= 4 days behind, which no
# normal week can reach but every genuine cap blows past.
BLOCK_SEND_MIN_DAYS_BEHIND = 4


def _reach_history_file() -> Path:
    return OUTPUT_DIR / "box_orderlog_reach.json"


def _extract_moved_today(newest: dt.date, today: dt.date) -> Optional[bool]:
    """Did this pull reach FURTHER than anything seen before today?

    True/False, or None when there is no history to compare against (the first
    ever run, or an unreadable state file) — the caller must treat None as
    "can't tell" and fall back to the old calendar rule rather than block.

    A DELIBERATE second copy of `readiness._box_roll_history`'s idea, not a
    shared helper: that one's state is per-machine by design and lives on the
    box that runs the probe (Lucy 3), while this runs on Lucy 2. They could not
    share a file even if they imported each other, so a local copy is the honest
    shape. Keep the two in step if either changes.
    """
    path = _reach_history_file()
    try:
        data = json.loads(path.read_text())
    except Exception:  # noqa: BLE001 — no history yet is the normal first run
        data = {}
    prior_s, seen_s = data.get("prior"), data.get("max")
    if data.get("date") != today.isoformat():
        prior_s, seen_s = seen_s, None      # first pull of a new day
    best = newest.isoformat()
    if seen_s and seen_s > best:
        best = seen_s
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"date": today.isoformat(), "prior": prior_s, "max": best}, indent=2))
    except Exception:  # noqa: BLE001 — history is an optimisation, never fatal
        pass
    if not prior_s:
        return None
    return newest.isoformat() > prior_s


# "Did anybody in the ORG sell on `day`?" — True/False, or None when it can't
# tell. Supplied by the caller (run.py pulls the Box Daily Tracker - Rep Lvl
# crosstab), asked ONLY when the stale-feed rule is about to block.
DaySold = Callable[[dt.date], Optional[bool]]


def early_day_landed(newest: Optional[dt.date], expected: dt.date,
                     org_sold_on: Optional[DaySold] = None) -> Tuple[bool, bool]:
    """The 7:00 pass's question: has `expected` (yesterday) landed?
    Returns (landed, via_org).

    Carlos's own feed reaching it is the plain yes. When it doesn't — his team
    sold nothing that day, which is nearly every Sunday — the org-wide tracker
    having sales on it is also a yes (via_org=True). No sales at all, or a
    tracker that can't answer, stays a no: the 8:30 pass is the floor. The
    tracker is only asked when Carlos's feed falls short."""
    if newest is None:
        return False, False
    if newest >= expected:
        return True, False
    if org_sold_on is None:
        return False, False
    try:
        return (True, True) if org_sold_on(expected) else (False, False)
    except Exception:  # noqa: BLE001 — a failed probe = not proven, defer
        return False, False


def _behind_completed_day(newest: dt.date, today: dt.date,
                          org_sold_on: Optional[DaySold] = None) -> str:
    """'' when the feed has reached the newest COMPLETED reporting day (or has
    demonstrably refreshed past a no-sales day); a loud reason when it hasn't.

    Fails OPEN on anything it can't answer — a missing week module, no history
    to compare, no completed day yet. This gate can refuse to deliver, so every
    uncertainty has to resolve toward sending, leaving the calendar backstop to
    catch the extreme cases.
    """
    try:
        from automations.org_sales_board import week as _wk
        completed = _wk.completed_days(today)
    except Exception:  # noqa: BLE001 — never let a gate's import sink a send
        return ""
    if not completed:
        return ""
    target = max(completed)
    # RECORD EVERY PULL, healthy ones too (2026-12-10). This used to be asked
    # only after `newest >= target` had already returned, so a good morning
    # wrote nothing and "prior" froze on the last BAD morning. On 12/10 the
    # file said prior=12/05 (written 12/06); the extract sat at 12/08 with no
    # 12/09 rows, 12/08 > 12/05 read as "moved today", and the 8:30 pass
    # reused the 7:00 file and posted the week short in highline-b2b-box-sales
    # instead of holding. Asked here, prior is always yesterday's reach.
    moved = _extract_moved_today(newest, today)
    if newest >= target:
        return ""
    if moved is not False:
        # Moved today => refreshed, `target` just has no Box rows. Unknown =>
        # no history to judge by; say nothing and let the calendar rule decide.
        return ""
    # THE MONDAY TRAP (Carlos 2026-09-28: "Lucy hasn't sent anything out for
    # the box metrics thread"). "Moved" can't see a refresh that adds no NEW
    # DATE: Sunday's own 7:00 pass already reached Saturday, Carlos's team sold
    # nothing on Sunday, so Monday's refreshed pull still ends on Saturday and
    # reads "not moved" — every Monday, all day, however fresh Tableau was.
    # Carlos knew it had refreshed because the Box Daily Tracker's Sunday column
    # had OTHER owners' sales in it; ask the same thing. Any sale on `target`
    # anywhere in the org = the extract has that day = Carlos's empty Sunday is
    # real. Unknown (pull failed) keeps the block — this only ever loosens.
    if org_sold_on is not None:
        try:
            sold = org_sold_on(target)
        except Exception:  # noqa: BLE001 — a failed probe must not change the verdict
            sold = None
        if sold:
            return ""
    return ("STALE FEED: newest sale is {} but {} is a completed day with no "
            "rows, and the extract has not moved since before today — refusing "
            "to send numbers that would report the week short. This is what "
            "posted `paid=0` for a whole week on 2026-09-15. Re-run once the "
            "feed reaches {} (it usually lands 06:50-08:00); the Sheet merge is "
            "unaffected either way.".format(newest, target, target))


QUIET_STRETCH_MAX_DAYS = 7


def _org_has_latest_day(today: dt.date,
                        org_sold_on: Optional[DaySold]) -> bool:
    """True only when someone in the org sold on the latest COMPLETED day —
    proof the extract has it. Anything unknown is False (keeps the block)."""
    if org_sold_on is None:
        return False
    try:
        from automations.org_sales_board import week as _wk
        completed = _wk.completed_days(today)
        return bool(completed) and bool(org_sold_on(max(completed)))
    except Exception:  # noqa: BLE001 — a failed probe never loosens the gate
        return False


def should_block_send(newest: Optional[dt.date],
                      today: Optional[dt.date] = None,
                      min_days_behind: int = BLOCK_SEND_MIN_DAYS_BEHIND,
                      org_sold_on: Optional[DaySold] = None) -> str:
    """Return a loud reason string when a pull is too capped to DELIVER, else ''.

    This is the safety net the 2026-08-07 fix lacked: `release_pinned_filters`
    is best-effort and can still miss on a bad viz load (Roshan, 2026-08-12 —
    the release found no '(All)' item and the pull capped to 8/4). When that
    happens the counts understate reality by a third or more, and the only prior
    guard (`--require-fresh`) fails OPEN on the later pass. Rather than email
    an owner numbers that are quietly wrong, the runners call this and skip the
    send, failing loudly instead. The Sheet still merges safely (it keeps its
    newer existing rows), so nothing good is lost — only the wrong email/post is
    suppressed until a clean pull lands.
    """
    today = today or dt.date.today()
    if newest is None:
        return ("CAPPED PULL: export has no dated sales at all — refusing to "
                "send. Check the Start/End Date and Contract ID / Account Id "
                "filters (must read '(All)').")
    behind = (today - newest).days
    # THE CALENDAR COUNT CANNOT SEE A MISSING DAY (Megan 2026-09-15). "4 days
    # behind today" is a blunt proxy, and on 2026-09-15 the real cap slipped
    # straight under it: the feed sat at Sat 9/12 on a Tuesday — 3 days, one
    # short of the threshold — so this returned "" and box_order_log posted
    # `THIS 9.14-9.20 paid=0` to two of Carlos's channels. The whole current
    # week was empty and the gate said fine.
    #
    # Lowering the constant is NOT the fix and would break more than it mends:
    # Sunday legitimately has no Box sales, so on a Monday "newest = Saturday"
    # is already 2 days behind and perfectly healthy. A smaller number blocks
    # Carlos most Mondays — a false block is an owner with no report at all,
    # which is worse than the thing we are preventing.
    #
    # So ask the question the calendar can't: has the feed reached the latest
    # COMPLETED reporting day? That is the same test `_probe_box_daily` settled
    # on, including its tie-break — a quiet Sunday and an unrefreshed Sunday are
    # identical in one pull, so the discriminator is whether the extract moved
    # FURTHER today than anything seen before today. Moved => refreshed, the
    # target day is simply empty, send. Didn't move => genuinely stale, block.
    stale = _behind_completed_day(newest, today, org_sold_on)
    if stale:
        return stale
    if behind < min_days_behind:
        return ""
    # A QUIET TEAM ON A FRESH FEED IS A REAL ZERO (Megan 2026-10-28). Carlos's
    # newest sale was Sat 10/24; the view's own footer read "Latest Sales Data
    # Update: 10/27" and filtering it to 10/25+ returned nothing — his team
    # simply didn't sell Sun-Tue. The count below said "4 days = capped" and
    # held his thread all day, through every retry and a rerun. When the org
    # tracker shows OTHER owners selling on the latest completed day, the
    # extract has that day, and the ID filters were already confirmed (All)
    # before the pull or it would have aborted (window.confirm). So a gap up
    # to QUIET_STRETCH_MAX_DAYS is the team's, not the feed's. Longer than
    # that still blocks: a team going a whole week dark is worth a look.
    if behind <= QUIET_STRETCH_MAX_DAYS and _org_has_latest_day(today,
                                                                 org_sold_on):
        return ""
    # The dates can't name the cause (Eve 2026-08-17): a Contract ID include list
    # frozen on day X starves every owner from day X on, which reads exactly like
    # the feed dying. So send the reader to the filter, not to an inference.
    return ("CAPPED PULL: newest sale is {} — {} days behind {} — refusing to "
            "send numbers that would understate reality. Check Contract ID / "
            "Account Id on the view: they must read '(All)'. 'Multiple values' "
            "= re-pinned to a stale ID snapshot, and no newer sale can enter "
            "whatever dates we type (probe: run_owner --probe-filters). Re-run "
            "once a clean pull lands (newest within {} days).".format(
                newest, behind, today, min_days_behind - 1))


def release_owner_filter(page, viz, verbose: bool = True) -> dict:
    """Put the Owner & Office dropdown on '(All)' — see OWNER_FILTERS.

    {field: verdict} like release_pinned_filters, except a view WITHOUT the
    dropdown reads 'already_all': nothing there can narrow the owners. That is
    safe here (unlike the ID filters) because every caller filters owners in
    code and already fails loudly when an owner it wants isn't in the pull —
    run_owner prints 'Owners present in this pull' and exits 1."""
    out = {}
    for field in OWNER_FILTERS:
        # TWO TRIES, like release_pinned_filters (2026-11-26): Roshan's 7:00
        # pass found Apply still disabled 10s after the (All) tick, returned
        # 'stuck' on the first try and posted a "filter is pinned" ticket —
        # while the very next attempt released it cleanly.
        for attempt in range(2):
            if attempt and verbose:
                print("  -> BOX filter {!r} release retry".format(field),
                      flush=True)
            try:
                shape = _release_dropdown(page, viz, field, verbose)
            except Exception as exc:                        # noqa: BLE001
                if verbose:
                    print("  ⚠ BOX filter {!r} release failed ({!r})".format(
                        field, exc), flush=True)
                shape = "error"
            if shape in ("released", "absent"):
                break
        if shape == "absent":
            if verbose:
                print("  -> BOX filter {!r} not on this view — no owner "
                      "narrowing".format(field), flush=True)
            shape = "already_all"
        out[field] = shape
    return out


def date_window_hook(start: dt.date, end: dt.date, verbose: bool = True,
                     all_owners: bool = False):
    """Build a sync `pre_export(page, viz)` that pins the export to start→end.

    all_owners=True also puts the Owner & Office dropdown on (All) — only for a
    caller that picks its owner in code (see OWNER_FILTERS).

    Passing this to download_crosstab_patchright also disables its same-day
    cache (cacheable = pre_export is None), which is what we want: never serve
    a cached truncated pull."""
    def _hook(page, viz) -> None:
        # Widen the dates FIRST, then release the ID lists. The ID dropdowns
        # only list values that exist inside the current window, so a saved
        # range with no sales in it (12/9-20/9 on 2026-09-16, source newest
        # 9/10) shows '(None)' with no (All) item at all — every pull aborted
        # and a rerun could never fix it, because the dates were only widened
        # after the release. Releasing first was a speed choice; this is the
        # only order that works whatever window SCI leaves saved.
        if verbose:
            print("-> Forcing BOX date range: {} → {}".format(
                _fmt(start), _fmt(end)), flush=True)
        for label, d in (("Start Date", start), ("End Date", end)):
            box = viz.locator('textarea[aria-label="{}"]'.format(label)).first
            box.wait_for(state="visible", timeout=15_000)
            # force=True bypasses Tableau's transparent click-capture overlay.
            box.click(force=True)
            box.fill(_fmt(d))
            box.press("Enter")
            page.wait_for_timeout(1200)
        # Let the viz recompute against the new window before the dropdowns
        # are read.
        page.wait_for_timeout(6000)
        # CONFIRM, don't assume. The release is best-effort by design, but its
        # verdict is now checked: anything short of "we saw (All) checked" is
        # said out loud once a day instead of scrolling past in a log. This is
        # the hook every BOX pull goes through — Carlos's post, both owner
        # emails and per_office — so one call covers the whole family.
        verdicts = release_pinned_filters(page, viz, verbose=verbose)
        if all_owners:
            verdicts.update(release_owner_filter(page, viz, verbose=verbose))
        ok = confirm_release(verdicts,
                             view_label="BOX B2BBOXEnergyTracker/BoxOrderLog",
                             verbose=verbose)
        if not ok and _strict_filters():
            # DON'T BUILD NUMBERS WE CAN'T VOUCH FOR (Megan 2026-08-18: "we
            # shouldn't be using a pinned filter so that this doesn't happen").
            # We don't own SCI's workbook and can't stop its saved view from
            # re-pinning — it has re-pinned three times now (8/7, 8/12, 8/17) —
            # but we CAN refuse to produce an export from a view we couldn't
            # confirm is unpinned. Alerting was step one; this is the guarantee.
            #
            # Raising here is deliberate: download_crosstab_patchright re-runs
            # this hook on each of its 3 attempts, so a slow panel or a DOM
            # flake gets three genuine chances before anything fails. Only a
            # filter that is really unconfirmable three times running stops the
            # pull — and a failed pull is a loud, visible failure, which is
            # strictly better than a silent export that undercounts by a third.
            raise RuntimeError(
                "BOX pull aborted: could not confirm the view's filters ({}) "
                "are (All), so this export may be capped. Refusing to build "
                "numbers from it. Set ".format(", ".join(
                    f for f, v in sorted(verdicts.items())
                    if v not in CONFIRMED_CLEAN)) +
                "ALPHALETE_BOX_ALLOW_UNCONFIRMED=1 to pull anyway (and see the "
                "alert in #claudecorrections-and-requests).")
        # Let the release requery settle before the export reads it.
        page.wait_for_timeout(6000)
    return _hook
