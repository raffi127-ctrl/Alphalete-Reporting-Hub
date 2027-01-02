"""Generic scrape + per-day parse for the ORG board's purpose-built views.

Retail NL has its own module (sara_pull) because ONE pull feeds two
sections via a Measure-Names column. The other scraped daily sections —
Fiber, NDS, B2B — are each a single-metric custom view, so they share one
config-driven adapter: give it a ScrapeSpec (view URL + which columns hold
owner / day / value) and it returns the engine's input shape
{owner_norm: {metric: {date: value}}}.

Two day shapes show up across these views:
  • DATE   — the view breaks rows out by an actual Order Date (m/d/Y).
             B2B's "sp.Order Date (copy)" is this. Parsed straight to a
             dt.date, like SARA.
  • WEEKDAY — the view breaks rows out by weekday NAME ("Monday"). Fiber
             and NDS are this. There's no year/month in the cell, so we
             map the weekday name onto the dt.date of that weekday in the
             week containing `today`. (These views are this-week-relative,
             so "Monday" always means this week's Monday.)

Every scrape uses the slow steady-scroll knobs — the default View-Data
scroll strategy SILENTLY DROPS rows on these grids (it pulled 4 of 21
owners on Retail NL 2026-05-31). See sara_pull for the same fix.

Columns are found by header LABEL, never position
([[feedback_no_hardcoded_columns]]). Rows are SUMMED per (owner, day):
Fiber sums across product-type rows, NDS across rep rows, B2B across the
day's orders.
"""
from __future__ import annotations

import datetime as dt
import re
import dataclasses
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

from automations.alphalete_org_report import tableau_http
from automations.org_sales_board import sara_pull

# Slow steady-scroll — captures every row on these sparse/virtualized grids.
SPARSE_SCRAPE_KWARGS = {
    "jump_every": None, "scroll_step": 0.35,
    "scroll_wait_ms": 1800, "stale_max": 30,
}

DATE = "date"        # day_col holds an actual date (m/d/Y)
WEEKDAY = "weekday"  # day_col holds a weekday NAME ("Monday")

# Pull mechanisms.
VIEWDATA = "viewdata"   # scroll-scrape Download → Data (long format)
CROSSTAB = "crosstab"   # Download → Crosstab (pivoted, weekday columns) — RELIABLE

_WEEKDAY_INDEX = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3, "thur": 3,
    "thurs": 3, "friday": 4, "fri": 4, "saturday": 5, "sat": 5,
    "sunday": 6, "sun": 6,
}


@dataclass(frozen=True)
class ScrapeSpec:
    """Where one ORG-board section's per-day numbers come from + how to read
    the scraped View-Data grid into the engine shape."""
    section_label: str          # matches Source.label / SectionSpec.label
    metric: str                 # the metric key emitted (matches Source.metric)
    view_url: str               # full custom-view URL (patchright navigates here)
    owner_col: str
    value_col: str
    day_col: str
    day_kind: str = DATE        # DATE | WEEKDAY (VIEWDATA only)
    strip_office: bool = False   # owner cell carries a "|company|" / "[city]" tail
    activate_xy: tuple = (0.5, 0.5)
    out_name: str = ""          # csv filename (defaults off the metric)
    # Pull mechanism. CROSSTAB is preferred — server-side, captures every row
    # (the scroll-scrape silently drops rows on big grids), and the worksheet
    # already totals per owner×weekday so there's nothing to sum.
    method: str = VIEWDATA
    crosstab_sheet: str = ""     # worksheet to export (CROSSTAB only)
    total_label: str = ""        # the product-type value naming a per-owner
    #   pre-summed total row (e.g. "Total"). Used to identify/skip it.
    exclude_products: tuple = ()  # product-type rows to DROP, then sum the
    #   rest (e.g. "VOICE" — the no-voice total = sum of every other product
    #   row). When set, the pre-summed total_label row is skipped to avoid
    #   double-counting. When empty + total_label set, keep only total_label.
    include_products: tuple = ()  # INVERSE of exclude_products: keep ONLY these
    #   product rows (e.g. "NEW INTERNET") and sum them — the SAME already-
    #   downloaded crosstab, a different metric. Takes precedence over
    #   exclude_products/total_label. Lets one fiber pull yield BOTH the all-
    #   units total AND the New-Internet-only number (the captainship NI box).
    product_col: str = "Product Type (Broken Out)"  # the per-row product label
    skip_owners: tuple = ()      # crosstab grand-total rows to drop (e.g.
    #   "Sales Total"). Matched case-insensitively against the owner cell.
    week_pin: bool = False       # append the current week-ending filter to
    #   view_url so the view shows THIS week, not whatever week the saved view
    #   defaults to. Fiber's AllproductsRafsteam view was stuck on last week
    #   (WE 5/31), writing last week's numbers into this week's columns
    #   (Megan 2026-06-02).
    week_pin_field: str = "Sale Date Week Ending (mon-sun)"
    #   The FILTER FIELD NAME the pin is sent as. Tableau matches URL filter
    #   params on the field's exact caption and IGNORES anything else in
    #   SILENCE — a wrong name doesn't error, it just leaves the view on its
    #   saved week. Most of these workbooks caption it "Sale Date Week Ending
    #   (mon-sun)"; the BOX tracker captions it "Sale Date Weekending", so its
    #   pin had been a no-op since the workbook was rebuilt and every Monday
    #   run pulled the NEW week instead of the closing one (Eve 2026-08-10 —
    #   BOX's Sunday column came up blank on the board every single week).
    #   Confirm a new spec's caption in the view's own filter card before
    #   trusting week_pin.

    week_row: bool = False       # the crosstab carries MORE THAN ONE WEEK side
    #   by side (NDS 'Thisweekandlast': this week + last week, each Monday..
    #   Sunday) with a week-ending date row above the weekday names. Weekday
    #   names alone would fold both Mondays onto one date, so keep only the
    #   columns whose week-ending date is the REPORTING week's Sunday.

    day_behind: bool = False     # this source publishes YESTERDAY's sales later
    #   today, so on the day the reporting week rolls (Tuesday) the pinned week
    #   has NOTHING in it yet. See empty_week_expected() below — that's a wait,
    #   not a failure, and the 14:30 board-catchup pulls it.


def _norm_section_owner(raw: str, strip_office: bool) -> str:
    """Normalize an owner cell to the engine key. _norm_owner already cuts a
    trailing '[city, ST]'; some views instead carry '|Company, Inc.|', which
    it leaves — cut that first when strip_office is set."""
    s = raw or ""
    if strip_office:
        s = re.split(r"[|\[]", s, maxsplit=1)[0]
    return tableau_http._norm_owner(s)


def _weekday_to_date(name: str, today: dt.date) -> Optional[dt.date]:
    """Map a weekday NAME to its date in the week containing `today`
    (Mon-anchored, matching the board's Mon-Sun columns)."""
    idx = _WEEKDAY_INDEX.get((name or "").strip().lower())
    if idx is None:
        return None
    from automations.org_sales_board import week as _wk
    monday = _wk.reporting_monday(today)  # rolls Tuesday — Monday = last week
    return monday + dt.timedelta(days=idx)


def parse_section_byday(
    spec: ScrapeSpec,
    path: Path,
    today: dt.date,
) -> Dict[str, Dict[str, Dict[dt.date, int]]]:
    """Parse a scraped single-metric View-Data grid to
    {owner_norm: {spec.metric: {date: summed value}}}. Columns by label."""
    rows = sara_pull._read_rows(path)
    if not rows:
        return {}
    header = rows[0]
    oi = tableau_http.col_idx(header, spec.owner_col)
    vi = tableau_http.col_idx(header, spec.value_col)
    di = tableau_http.col_idx(header, spec.day_col)
    if None in (oi, vi, di):
        missing = [lbl for lbl, i in (
            (spec.owner_col, oi), (spec.value_col, vi), (spec.day_col, di))
            if i is None]
        raise ValueError(
            f"{spec.section_label}: View-Data missing column(s) {missing}. "
            f"Header was: {header}")

    out: Dict[str, Dict[str, Dict[dt.date, int]]] = {}
    for r in rows[1:]:
        if len(r) <= max(oi, vi, di):
            continue
        owner = _norm_section_owner(r[oi], spec.strip_office)
        if not owner:
            continue
        if spec.day_kind == WEEKDAY:
            day = _weekday_to_date(r[di], today)
        else:
            day = sara_pull._parse_order_date(r[di])
        if day is None:
            continue
        try:
            val = int(float((r[vi] or "0").replace(",", "")))
        except ValueError:
            continue
        m = out.setdefault(owner, {}).setdefault(spec.metric, {})
        m[day] = m.get(day, 0) + val
    return out


def _day_for_header(h: str, monday: dt.date) -> Optional[dt.date]:
    """Map a crosstab day-column header to its date. Handles every shape seen
    across the board's views:
      • "Monday" / "Sunday"        (Fiber/NDS)  → exact weekday name
      • "5/25 Mon"                 (BOX)        → m/d date
      • "Mon (05-25)"              (B2B)        → m-d date
    An explicit date wins over the weekday token; falls back to the weekday."""
    hl = (h or "").strip().lower()
    if not hl:
        return None
    if hl in _WEEKDAY_INDEX:
        return monday + dt.timedelta(days=_WEEKDAY_INDEX[hl])
    m = re.search(r"(\d{1,2})[-/](\d{1,2})", hl)
    if m:
        # The header carries no year. Take the one that lands nearest the
        # week's Monday: in the week of 12/28/2026, "1/1" is 2027. Using
        # monday.year dropped Fri-Sun of that week as "another week" (2027-01-02).
        near = []
        for yr in (monday.year - 1, monday.year, monday.year + 1):
            try:
                near.append(dt.date(yr, int(m.group(1)), int(m.group(2))))
            except ValueError:
                continue
        return min(near, key=lambda d: abs((d - monday).days)) if near else None
    tok = re.split(r"[ (]", hl, 1)[0]
    if tok in _WEEKDAY_INDEX:
        return monday + dt.timedelta(days=_WEEKDAY_INDEX[tok])
    return None


def parse_crosstab_byday(
    spec: ScrapeSpec,
    path: Path,
    today: dt.date,
) -> Dict[str, Dict[str, Dict[dt.date, int]]]:
    """Parse a Download → Crosstab export (pivoted: weekday NAMES as columns)
    to {owner_norm: {spec.metric: {date: value}}}.

    Layout (Fiber/Raf's-team example):
      Owner Name | Product Type (Broken Out) | Monday | … | Sunday | Product Total
    Each owner has a 'Total' row (all products) plus per-product rows. We keep
    the `spec.total_label` row per owner (already summed incl. Voice) and map
    each weekday column onto that weekday's date in this week. Columns by
    header label; the grand-total row(s) in `spec.skip_owners` are dropped."""
    rows = sara_pull._read_rows(path)
    if not rows:
        return {}
    # Some crosstabs prepend a date-only chrome row above the real column
    # header (NDS: a row of the week-ending date repeated). The REAL header is
    # the row whose day columns map to the most DISTINCT dates (7 = Mon-Sun);
    # the chrome row repeats one date. Pick by distinct-day count.
    from automations.org_sales_board import week as _wk
    monday = _wk.reporting_monday(today)  # rolls Tuesday — Monday = last week
    def _distinct_days(r):
        return len({d for c in r if (d := _day_for_header(c, monday))})
    def _has_owner(r):
        return any(c.strip() == spec.owner_col for c in r)
    scan = min(6, len(rows))
    # Pick the real column-header row: most distinct weekday columns, TIE-BROKEN
    # by actually containing the owner column. Early in the week only ONE day
    # (Monday) has data, so the real header ties at 1 distinct day with the
    # date-only chrome row above it (the week-ending date repeated); without the
    # owner-col tiebreak the chrome row — which sorts first — wrongly wins and
    # 'Owner & Office' reads blank, dropping the whole section. (Megan 2026-07-07:
    # ATT NDS Team failed on a Tuesday with only Monday's data in.)
    hdr_idx = max(range(scan),
                  key=lambda i: (_distinct_days(rows[i]), _has_owner(rows[i])))
    if _distinct_days(rows[hdr_idx]) == 0 and not _has_owner(rows[hdr_idx]):
        hdr_idx = 0
    header = [h.strip() for h in rows[hdr_idx]]
    data_rows = rows[hdr_idx + 1:]
    oi = tableau_http.col_idx(header, spec.owner_col)
    if oi is None:
        raise ValueError(
            f"{spec.section_label}: crosstab missing {spec.owner_col!r}. "
            f"Header: {header}")
    # Day columns → that day's date this week (handles Monday / 5/25 Mon /
    # Mon (05-25)).
    day_cols = {i: d for i, h in enumerate(header)
                if (d := _day_for_header(h, monday))}
    if spec.week_row:
        # Keep only the reporting week's columns (see ScrapeSpec.week_row).
        want = _wk.reporting_sunday(today)
        chrome = rows[hdr_idx - 1] if hdr_idx else []

        def _we(ci):
            try:
                m, d, y = (int(x) for x in chrome[ci].strip().split("/"))
                return dt.date(y, m, d)
            except (IndexError, ValueError):
                return None
        day_cols = {i: d for i, d in day_cols.items() if _we(i) == want}
    if not day_cols:
        raise ValueError(
            f"{spec.section_label}: no day columns in crosstab header "
            f"{header}")
    # Per-row product-type column (for total-row selection / voice exclusion).
    ti = tableau_http.col_idx(header, spec.product_col)
    skip = {s.lower() for s in spec.skip_owners}
    exclude = {p.upper() for p in spec.exclude_products}
    include = {p.upper() for p in spec.include_products}
    # The owner cell only appears on the FIRST of an owner's product rows; the
    # rest are blank. Carry it forward so component rows attribute correctly.
    cur_owner = ""

    out: Dict[str, Dict[str, Dict[dt.date, int]]] = {}
    for r in data_rows:
        if len(r) <= oi:
            continue
        owner_raw = r[oi].strip()
        if owner_raw:
            cur_owner = owner_raw
        owner_raw = cur_owner
        if not owner_raw or owner_raw.lower() in skip:
            continue
        prod = r[ti].strip() if (ti is not None and len(r) > ti) else ""
        if include:
            # Keep ONLY the named product rows (e.g. NEW INTERNET) and sum them;
            # the pre-summed total_label row falls out on its own (not listed).
            if prod.upper() not in include:
                continue
        elif exclude:
            # Sum component product rows; skip the pre-summed total + Voice.
            if (spec.total_label and prod == spec.total_label) \
                    or prod.upper() in exclude:
                continue
        elif spec.total_label and ti is not None:
            if prod != spec.total_label:
                continue
        owner = _norm_section_owner(owner_raw, spec.strip_office)
        if not owner:
            continue
        m = out.setdefault(owner, {}).setdefault(spec.metric, {})
        for ci, day in day_cols.items():
            if ci >= len(r):
                continue
            cell = (r[ci] or "").strip().replace(",", "")
            if not cell:
                continue
            try:
                m[day] = m.get(day, 0) + int(float(cell))
            except ValueError:
                continue
    return out


def pinned_view_url(spec: ScrapeSpec, today: Optional[dt.date] = None,
                    logfn=None) -> str:
    """`spec.view_url` + the week pin + `:refresh=yes` — the URL the fill pulls.

    Factored out so anything ELSE reading the same view reads the same week.
    readiness._probe_box_daily used to navigate the bare `spec.view_url`, which
    on a Monday is the brand-new week: its max date could never reach the
    completed Sunday, so the Box gate never confirmed and simply fell open at
    08:00 every Monday.
    """
    view_url = spec.view_url
    if spec.week_pin:
        # Pin to the REPORTING week's ending Sunday (rolls Tuesday — on Monday
        # this is LAST week's Sunday, so the view returns the just-finished
        # week's COMPLETE data, not the new week's partial. Verified 2026-06-08:
        # pinning WE 6/7 on Monday returned all 54 owners vs 2 for the this-week
        # pin). ISO date — Tableau silently ignores MM/DD/YYYY.
        from urllib.parse import quote
        from automations.org_sales_board import week as _wk
        we_sunday = _wk.reporting_sunday(today or dt.date.today())
        sep = "&" if "?" in view_url else "?"
        view_url = (f"{view_url}{sep}"
                    f"{quote(spec.week_pin_field)}"
                    f"={quote(we_sunday.isoformat())}")
        if logfn:
            logfn(f"  [{spec.section_label}] week-pinned to WE "
                  f"{we_sunday.isoformat()} via {spec.week_pin_field!r}")
    # Force a fresh server-side query so the crosstab download reflects LIVE data,
    # not Tableau's cached render. The VAs read the live view and have Sunday by ~8am;
    # our cached download lagged ~2h (empty Sunday until ~10am on Mondays). :refresh=yes
    # re-runs the query against the current extract on load, matching what they see.
    # (Megan 2026-07-13: beat the VA — complete board emailed by 8am CST.)
    sep_r = "&" if "?" in view_url else "?"
    return f"{view_url}{sep_r}:refresh=yes"


# Hour after which an empty week stops being "not published yet". The 14:30
# board-catchup (deploy/board_catchup.sh) re-pulls every day-behind section, so
# before noon an empty BOX week is a wait; at 14:30 it would be a real failure
# and has to fail loudly.
CATCHUP_HHMM = "12:00"


# Worksheets that hold no sales data. Tableau workbooks conventionally prefix
# utility sheets with "Z_" so they sort last; the SARA workbook carries
# 'Z_Last Refresh', a one-cell extract timestamp. A utility sheet renders even
# when the pinned week is empty, because it does not depend on the week — so a
# Crosstab dialog listing ONLY these is the same "the viz rendered nothing"
# state as one listing none at all (Eve 2026-09-08: Retail NL + Retail Internet
# died on "saw 1 thumb(s): ['Z_Last Refresh']" on a Monday nobody sold retail,
# and both sections went out blank).
NON_DATA_THUMBS = ("z_",)


def _thumbs_listed(msg: str) -> Optional[List[str]]:
    """The worksheet names a 'saw N thumb(s): [...]' error listed, or None if
    the message isn't that error at all."""
    m = re.search(r"saw \d+ thumb\(s\): \[(.*?)\]", msg, re.S)
    if m is None:
        return None
    inner = m.group(1).strip()
    if not inner:
        return []
    return [t.strip().strip("'\"") for t in inner.split(",") if t.strip()]


def is_empty_crosstab_dialog(err: BaseException) -> bool:
    """True for the 'the viz rendered NOTHING' flavour of the crosstab failure.

    opt_phase raises "Couldn't find the <sheet> sheet in the Crosstab dialog —
    saw N thumb(s): [...]". A dialog listing OTHER DATA worksheets means the
    sheet was renamed or the view changed — always a real failure. A dialog
    listing NONE (after opt_phase's own reopen + extra-hydration retry), or only
    the workbook's utility sheets (NON_DATA_THUMBS), is what Tableau does when
    the view has no rows at all.

    Deliberately still narrow: one data-looking name in that list and this is
    False, so a rename never reads as an empty week."""
    msg = str(err)
    if "saw 0 thumb(s)" in msg:
        return True
    thumbs = _thumbs_listed(msg)
    if not thumbs:
        return False
    return all(t.lower().startswith(NON_DATA_THUMBS) for t in thumbs)


def is_missing_sheet_dialog(err: BaseException) -> bool:
    """True for ANY "couldn't find <sheet> in the Crosstab dialog — saw N
    thumb(s)" failure, whatever the dialog listed.

    Only meaningful next to empty_week_expected(). BoxDailyTracker keeps its
    sibling sheets ('Current vs Prior Weeks', 'Daily Tracker Metrics (Churn)',
    'Latest Update', …) rendered on an empty week, so the dialog listed 5 of
    them and no 'Daily Tracker Sales' on Tue 2026-09-29 — not the 0 thumbs of
    August. From the dialog alone that is indistinguishable from a rename (the
    week pin is a URL param Tableau ignores silently when its caption changes).
    It doesn't need to be told apart: on a Tuesday morning BOX is blank on the
    board either way, and the 14:30 catchup — past CATCHUP_HHMM — still fails
    loudly on it. So the only thing this changes is WHEN a rename alerts."""
    return _thumbs_listed(str(err)) is not None


def empty_week_expected(spec: ScrapeSpec, today: Optional[dt.date] = None,
                        now: Optional[dt.datetime] = None) -> bool:
    """True when `spec`'s pinned week CANNOT have data yet, so an empty view is
    a WAIT, not a breakage.

    A `day_behind` source publishes yesterday's sales later today. On TUESDAY —
    the day the board's week rolls (week.py) — the new reporting week's only
    completed day is Monday, which this source hasn't published yet, so the
    pinned view returns zero rows. Tableau then lists no worksheets in the
    Crosstab dialog at all and the pull dies with "saw 0 thumb(s)".

    That is exactly what BOX did on Tue 2026-08-18 and Tue 2026-08-25, every
    Tuesday since the week-pin caption started working (commit 8dcfc39c) —
    a weekly `drop-org-sales-board` alert for a section that is a day behind ON
    PURPOSE (Eve 2026-08-12) and gets filled by the 14:30 catchup anyway.

    Deliberately narrow, so a REAL BOX outage still shouts:
      • only for specs flagged `day_behind`,
      • only while the reporting week has at most ONE completed day (Tuesday),
      • only before CATCHUP_HHMM — the afternoon catchup runs after the data
        has landed, so an empty week there is a genuine failure.
    """
    if not spec.day_behind:
        return False
    from automations.org_sales_board import week as _wk
    today = today or dt.date.today()
    if len(_wk.completed_days(today)) > 1:
        return False
    now = now or dt.datetime.now()
    return now.strftime("%H:%M") < CATCHUP_HHMM


def empty_week_late(spec: ScrapeSpec, today: Optional[dt.date] = None,
                    now: Optional[dt.datetime] = None) -> bool:
    """True on the WEDNESDAY of empty_week_expected(): two days are closed, a
    `day_behind` source should show the first of them, and a morning its
    extract runs late it shows none -- so the week is still empty.

    Wed 2026-12-16 read exactly that (BOX two days behind) as "the view may
    have changed": the board closed INCOMPLETE and its email was held. It is
    late Tableau, so it goes through note_lag() like any late source: a named
    alert, and the email waits for it until noon instead of being held.

    Wednesday only. By Thursday an empty week is two days late or a renamed
    sheet, and both should shout as a dropped section."""
    if not spec.day_behind:
        return False
    from automations.org_sales_board import week as _wk
    today = today or dt.date.today()
    if len(_wk.completed_days(today)) != 2:
        return False
    return (now or dt.datetime.now()).strftime("%H:%M") < CATCHUP_HHMM


# --------------------------------------------------- is a day-behind pull LATE?
# WHY (2026-10-25): the Org Sales Board email for Sat 10/24 was HELD with
# "BOX: Saturday 10/24 column blank for every owner; Friday all zeros too". The
# board was fine — SCI's Box extract simply stopped at Thu 10/22. The late-
# Tableau rule (board_emails.auto_send, Eve 2026-10-21: late Tableau never holds
# an email, it waits until 12:00 CT and then goes) never saw it, because that
# rule reads shared/tableau_freshness, and this crosstab can't be judged there:
# its days are COLUMN headers ("Mon (10-19)"), there is no event-date column,
# so the shared check calls it "unknown" and only notices after three
# byte-identical days. The pull itself knows the newest day it got, so it says
# so, in the same state file the email gate already reads.
BOARD_REPORT_ID = "org_sales_board"


def newest_day(parsed, metric: str) -> Optional[dt.date]:
    """The newest date any owner has a value for in a parsed by-day pull."""
    days = [d for m in (parsed or {}).values()
            for d in ((m or {}).get(metric) or {})]
    return max(days) if days else None


def lag_needs(spec: ScrapeSpec, today: dt.date) -> Optional[dt.date]:
    """The oldest newest-day a `day_behind` pull may carry and still be on
    time — or None when the pinned week cannot show that day (Tuesday: the
    week just rolled and its only completed day is not out yet; that wait is
    empty_week_expected's, not a lag).

    Day-behind = yesterday may be missing, the day before may not. A Sunday-
    quiet source (BOX sells to businesses) skips Sundays in that count, the
    same bar tableau_freshness.business_needs gives its dated Box views."""
    if not spec.day_behind:
        return None
    from automations.org_sales_board import week as _wk
    from automations.shared import tableau_freshness as tf
    label = tf._view_label(spec.view_url, spec.crosstab_sheet)
    if tf.is_sunday_quiet_source(label):
        needs = tf.business_needs(today, 2)
    else:
        needs = today - dt.timedelta(days=2)
    if needs < _wk.reporting_monday(today):
        return None
    return needs


def note_lag(spec: ScrapeSpec, parsed, today: dt.date, logfn=print,
             report: str = BOARD_REPORT_ID) -> Optional[dict]:
    """Record whether a `day_behind` pull came back short of lag_needs().

    Behind -> tableau_freshness.record_stale (state file naming this board's
    report + the board section, so the Org/Country email waits for Tableau
    instead of being held). On time -> record_caught_up, so a pull that
    catches up releases the email. Returns {'newest','needs','late'} or None
    when there is nothing to judge. Never raises: the fill is the real work."""
    try:
        needs = lag_needs(spec, today)
        if needs is None:
            return None
        from automations.shared import tableau_freshness as tf
        label = tf._view_label(spec.view_url, spec.crosstab_sheet)
        key = label + " [org board days]"
        newest = newest_day(parsed, spec.metric)
        late = newest is None or newest < needs
        if late:
            logfn(f"  ⚠ {spec.section_label}: Tableau is behind — newest "
                  f"day in the pull is {newest or 'none'}, needs {needs}. "
                  f"The board emails wait for it until the noon cutoff.")
            tf.record_stale(key, label, newest, needs, today, report,
                            section=spec.section_label,
                            detail=f"org board {spec.section_label} section")
        else:
            tf.record_caught_up(key, label, newest, today)
        return {"newest": newest, "needs": needs, "late": late}
    except Exception as e:  # noqa: BLE001
        try:
            logfn(f"  ({spec.section_label} lag check skipped: "
                  f"{type(e).__name__}: {e})")
        except Exception:  # noqa: BLE001
            pass
        return None


def pull_section_byday(
    spec: ScrapeSpec,
    out_dir: Path,
    page,
    logfn=print,
    today: Optional[dt.date] = None,
) -> Path:
    """Pull `spec`'s view to a file and return its path (CROSSTAB or VIEWDATA).
    `page` is a live patchright tableau_session() Page."""
    out_dir.mkdir(parents=True, exist_ok=True)
    name = spec.out_name or f"org_sales_board_{spec.metric.lower()}_byday.csv"
    out_path = out_dir / name
    view_url = pinned_view_url(spec, today, logfn=logfn)
    if spec.method == CROSSTAB:
        from automations.shared.tableau_patchright import download_crosstab_patchright
        logfn(f"  downloading {spec.section_label} crosstab "
              f"({spec.crosstab_sheet})…")
        download_crosstab_patchright(
            view_url, spec.crosstab_sheet, out_path, page=page,
            verbose=False)
    else:
        from automations.shared.tableau_patchright import scrape_view_data_patchright
        logfn(f"  scraping {spec.section_label} custom view (Download → Data)…")
        scrape_view_data_patchright(
            view_url, out_path, page=page, verbose=False,
            activate_xy=spec.activate_xy, scrape_kwargs=SPARSE_SCRAPE_KWARGS)
    logfn(f"  saved {out_path}")
    return out_path


def parse_byday(spec: ScrapeSpec, path: Path, today: dt.date):
    """Dispatch to the crosstab or view-data parser for `spec`."""
    if spec.method == CROSSTAB:
        return parse_crosstab_byday(spec, path, today)
    return parse_section_byday(spec, path, today)


# ----------------------------------------------------------- the specs

_BASE = ("https://us-east-1.online.tableau.com/#/site/sci/views/")

# Fiber daily section = Raf's Fiber team, ALL product types EXCEPT Voice
# (Megan 2026-05-31: "DO NOT INCLUDE VOICE SALES"). The narrow
# 'FiberTeamnovoice' view was wrong — it carries only WIRELESS + NEW INTERNET
# (drops AIR + VIDEO too), so Cyrus Sat read 18 instead of 21. The
# AllproductsRafsteam crosstab "Sales By ICD (Weekly View)" breaks every
# product out per owner×weekday; we SUM all of them EXCEPT VOICE (and skip the
# pre-summed 'Total' row, which can include Voice). Cyrus Sat = AIR 0 + NEW
# INTERNET 11 + VIDEO 3 + WIRELESS 7 = 21 ✓. NOTE: couples Fiber to Raf's
# captainship view (= the 9 Fiber ICDs); revisit if those lists diverge.
FIBER_SPEC = ScrapeSpec(
    section_label="ATT Fiber Team", metric="Total",
    view_url=_BASE + ("ATTTRACKER2_1-D2D/PRODUCTSALESSUMMARY4WK/"
                      "ab2eca72-395f-48d5-a254-9d99739b88d4/AllproductsRafsteam"),
    owner_col="Owner Name",
    value_col="",  # crosstab: value is per weekday column, not one column
    day_col="",
    method=CROSSTAB,
    crosstab_sheet="Sales By ICD (Weekly View)",
    total_label="Total",            # the pre-summed row to skip
    exclude_products=("VOICE",),    # ALL units except Voice = what the VAs key
    skip_owners=("Sales Total",),
    week_pin=True,                   # view defaults to LAST week — pin to current
    out_name="org_sales_board_fiber_byday.csv",
)

# NDS daily section — WIRELESSONLY view (Megan 2026-05-31: the recipe's
# 'Wirelessthisweek' view was mis-scoped to 4 owners). Crosstab "Sales By ICD
# (Weekly View)": 2-row header (date row above the real column header), owner
# cell carries an embedded newline + "[company]" suffix. Wireless-only, so
# each owner's 'Total' row == its WIRELESS row; keep 'Total' to avoid
# double-counting.
NDS_SPEC = ScrapeSpec(
    section_label="ATT NDS Team", metric="Wireless",
    view_url=_BASE + ("NDS-SNRES-ATT-OOFWorkbook/ProductSalesSummaryRep/"
                      "d9da84f9-9302-4249-96b5-f4d1df08774f/WIRELESSONLY"),
    owner_col="Owner & Office",
    value_col="",
    day_col="",
    method=CROSSTAB,
    crosstab_sheet="Sales By ICD (Weekly View)",
    total_label="Total",
    skip_owners=("Grand Total",),
    strip_office=True,
    week_pin=True,    # pin to the reporting week so Monday = last week (else
    #   it served this-week's empty Monday → 0 cells filled, Megan 2026-06-08).
    #   No-op if this workbook ignores the filter; harmless either way.
    out_name="org_sales_board_nds_byday.csv",
)

# The DAILY board fill reads NDS off 'Thisweekandlast' instead (Megan
# 2026-09-30: Colten's Southshore Org board must not cost a second pull). It is
# the same Product Sales Summary(Rep) sheet with every product broken out per
# rep, this week AND last week. The board keeps ONLY the WIRELESS rows — the
# same number WIRELESSONLY gives it — and orchestrate hands the file to
# southshore_org_board, which counts WIRELESS + AIR like Colten's own report.
# Not week-pinnable: its week filter is 'Sales Week' with relative labels, and
# the pin field blanks it. `week_row` picks the reporting week's columns off
# the date row instead (on a Monday that is 'Last Week' — the closing week).
# NDS_SPEC stays for everything that pins a PAST week (newcomer_lastweek,
# sunday_coverage, icd_sales_board.tableau_days).
NDS_BOARD_SPEC = dataclasses.replace(
    NDS_SPEC,
    view_url=_BASE + ("NDS-SNRES-ATT-OOFWorkbook/ProductSalesSummaryRep/"
                      "5e31de75-1d1c-4f23-b234-4148516134c0/Thisweekandlast"),
    total_label="",
    include_products=("WIRELESS",),
    week_row=True,
    week_pin=False,
    out_name="org_sales_board_nds_twl.csv",
)

B2B_SPEC = ScrapeSpec(
    section_label="B2B", metric="count",
    # The LuissCaptainship custom view is corrupted ("error loading the custom
    # view" banner) so the View-Data scrape can't activate the worksheet. The
    # CROSSTAB download reads the worksheet directly (the toast/banner is
    # dismissed) — same 'Sales By ICD (ATT) (V2)' worksheet the captainships
    # already pull. week_pin keeps it on the current week (Megan 2026-06-02).
    view_url=_BASE + ("ATTTRACKER-B2B/D2D1-PAGERV3/"
                      "e52b4954-dc0b-4f2a-a588-d218942f23a0/LuissCaptainship"),
    owner_col="ICD Owner Name",
    value_col="",
    day_col="",
    method=CROSSTAB,
    crosstab_sheet="Sales By ICD (ATT) (V2)",
    skip_owners=("Grand Total",),
    week_pin=True,
    out_name="org_sales_board_b2b_byday.csv",
)

# BOX daily section — workbook RENAMED 2026-06-29: B2BBOXEnergy →
# B2BBOXEnergyTracker, view BoxDailyTracker, worksheet "Daily Tracker Sales"
# (the old B2BBOXEnergyDailyTracker / "BOX Daily Tracker" path now 404s; see
# [[project_box-energy-workbook-renamed]]). Crosstab columns: a "Sale Date"
# chrome row, then: Owner Name | "Mon (06-22)" … "Sun (06-28)" | Grand Total.
# Date-labeled headers parsed directly; one row per owner (the old 'Column Max'
# 0/1 split is gone). Owner Name is clean (no |company| suffix); the generic
# parser sums per (owner,date), so no total/product filtering needed.
BOX_SPEC = ScrapeSpec(
    section_label="BOX", metric="count",
    view_url=_BASE + "B2BBOXEnergyTracker/BoxDailyTracker",
    owner_col="Owner Name",
    value_col="",
    day_col="",
    method=CROSSTAB,
    crosstab_sheet="Daily Tracker Sales",
    skip_owners=("Grand Total", "Total"),
    week_pin=True,    # pin to the reporting week (Monday = last week).
    week_pin_field="Selected Weekending",   # ← this view's OWN caption
    #   (renamed in Tableau from "Sale Date Weekending" on 2026-09-22 — the old
    #   name left 'Daily Tracker Sales' empty and out of the Crosstab dialog,
    #   "saw 3 thumb(s)", and BOX went blank on the board). It is
    #   not the "(mon-sun)" one every other spec uses, and Tableau ignores a
    #   wrong caption silently, so the pin did nothing: on Mondays the view sat
    #   on the NEW week ("Mon (08-10)", one owner, zero sales) and the fill had
    #   nothing for the closing SUNDAY, which is the only day the daily runs
    #   never cover a second time. That's why BOX's Sunday cells were blank
    #   while the rest of the board was complete (Eve 2026-08-10). Verified
    #   live: pinning WE 2026-08-09 returns Mon 08-03 … Sun 08-09.
    # BOX runs a day behind ON PURPOSE (Eve 2026-08-12): its extract publishes
    # yesterday's sales during the day, so the morning fill leaves the newest
    # column short and the 14:30 board-catchup fills it. On TUESDAY that means
    # the freshly-rolled week is entirely empty at 5am — see
    # empty_week_expected(), which turns that into a logged wait instead of a
    # weekly false 'section: BOX' drop alert.
    day_behind=True,
    out_name="org_sales_board_box_byday.csv",
)

SPECS = {"fiber": FIBER_SPEC, "nds": NDS_SPEC, "b2b": B2B_SPEC, "box": BOX_SPEC}
