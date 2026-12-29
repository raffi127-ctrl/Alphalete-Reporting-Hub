"""Leader's Call weekly recognition — fills the 'Leader's Call' tab of the
All-in-One Local Office (Raf) sheet.

Copies the OPT report's machinery (CLAUDE.MD): each campaign's rep-level
crosstab is pulled UNATTENDED via
`automations.shared.tableau_patchright.download_crosstab_patchright` (ownerville
SSO -> Tableau; no browser extension, no manual clicks), parsed with
`automations.alphalete_org_report.opt_nds._read_tab_csv`, filtered to the
campaign's owners + apps/$ threshold, sorted desc, and written to the matching
section of the Leader's Call tab.

Crosstab worksheet names: Tableau appends a dedup counter ('… (3)'), so we
match by SUBSTRING (enumerate the dialog, find the sheet containing our name),
exactly like opt_b2b._download_view.

Build status: per-campaign parsers are verified one at a time against known
data via --dry-run before the real write (CLAUDE.MD: sandbox/dry-run first).

Usage:
  python -m automations.leaders_call.run --campaign fiber --inspect   # dump crosstab cols
  python -m automations.leaders_call.run --campaign fiber --dry-run    # pull+parse+print
  python -m automations.leaders_call.run --dry-run                     # all campaigns, no write
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt   # _repost/_find_deck_ts use it at module scope
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

OUTPUT_DIR = Path(__file__).resolve().parent.parent.parent / "output" / "leaders_call"

LEADERS_CALL_SHEET_ID = "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E"
LEADERS_CALL_TAB = "Leader's Call"

# All AT&T product types — appended to the Fiber view URL so the crosstab's
# Grand Total reflects ALL apps (the bare view defaults to NEW INTERNET only).
_ATT_PRODUCTS = ["AIR", "NEW INTERNET", "UPGRADE INTERNET", "VIDEO", "VOICE",
                 "WIRELESS"]


def _fiber_url() -> str:
    base = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
            "ATTTRACKER2_1-D2D/D2D1-PAGERRepLvl?:iid=1")
    # Repeated filter param selects every product type ('(All)').
    qp = "".join(f"&Product%20Type%20(Broken%20Out)={p.replace(' ', '%20')}"
                 for p in _ATT_PRODUCTS)
    # Week scoping: the view's default relative filter is "This Week", which on
    # a Monday run = the just-completed week (observed Mon 6/15 -> showed
    # 6/8-6/14). We DON'T override it via URL (the "Last Week" value empties the
    # worksheets, and Tableau's viz iframe hides the real filter options from
    # the URL/DOM). Instead the parser reads the dated day-column headers and a
    # guard validates they equal the target completed week (safe on any run
    # day). A bulletproof pin would need a saved LASTWEEK custom view, like the
    # OPT report uses — a follow-up if Monday's default ever drifts.
    return base + qp


# Set by --week so a RECOVERY run can target a week other than "the one that
# just ended" — needed to verify the recovery sources against a week whose deck
# already went out. None = derive from today, which is every normal run.
_WEEK_END_OVERRIDE = None


def _target_week() -> tuple:
    """(Monday, Sunday) of the just-completed week — the same target every
    campaign fills. On a Monday run this is the week that just ended.

    --week (_WEEK_END_OVERRIDE) pins it to a specific week-ending SUNDAY."""
    import datetime as dt
    if _WEEK_END_OVERRIDE is not None:
        return _WEEK_END_OVERRIDE - dt.timedelta(days=6), _WEEK_END_OVERRIDE
    from automations.alphalete_org_report.opt_nds import _current_target_week_end
    sun = _current_target_week_end(None)
    return sun - dt.timedelta(days=6), sun


def _je_url() -> str:
    """JE 'Weekly Metrics by Rep' with Sales Week Ending PINNED to the target
    week's Sunday. The view's saved default was stale (stuck at 6/7/2026 on the
    2026-06-29 run). Unlike the ATT 'Time Frame' filter, JE's 'Sales Week Ending'
    IS URL-drivable — but ONLY in ISO format (2026-06-28); the M/D/YYYY form is
    silently ignored (verified 2026-06-29). Same param opt_je.py uses."""
    from urllib.parse import quote
    _, sun = _target_week()
    base = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
            "JustEnergyRTL-SalesStaffingProductivityWorkbook/WeeklyMetricsbyRep")
    return f"{base}?{quote('Sales Week Ending')}={sun.isoformat()}"


def _box_url() -> str:
    """BOX 'Box Sales Metrics' with 'Sale Date Weekending' PINNED to the target
    week's Sunday. The view's filter defaults to a LAGGING week — on the 2026-07-06
    run it sat on 6/28 (the prior week) instead of the target 7/5, so BOX showed
    last week's numbers. Pin it like JE: the 'Sale Date Weekending' filter IS
    URL-drivable in ISO format (verified 2026-07-07 — set 7/5/2026, data changed)."""
    from urllib.parse import quote
    _, sun = _target_week()
    base = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
            "B2BBOXEnergyTracker/BoxSalesMetrics?:iid=1")
    return f"{base}&{quote('Selected Weekending')}={sun.isoformat()}"


def _costco_url() -> str:
    """The saved "Costco Rep All" custom view (Maud 2026-06-29) — rep-level SARA
    summary with Owner & Office=(All) (the base view was stuck on a single owner
    via the shared profile's RetailNLOrgSalesBoard default). Min/Max Date are
    PINNED to the just-completed week via URL: SARA's real date control is
    Min/Max Date (ignores 'week ending'), and WITHOUT pinning the view defaults
    to the CURRENT in-progress week — empty on a Monday run, so the rep worksheet
    never renders and the Crosstab dialog shows only 'Z_Last Refresh' (the exact
    Monday failure we hit). Rep worksheet = 'Sara Plus Sales Summary (2)'."""
    from urllib.parse import quote
    mon, sun = _target_week()
    base = ("https://us-east-1.online.tableau.com/#/site/sci/views/DropshipV_2/"
            "SARAPLUSSALESSUMMARY/513cb7f6-fba5-4e38-896d-419bcb8010b4/"
            "CostcoRepAll?:iid=1")
    return (f"{base}&{quote('Min Date')}={mon.isoformat()}"
            f"&{quote('Max Date')}={sun.isoformat()}")


@dataclass
class Campaign:
    key: str
    url: str
    crosstab_sheet: str          # substring of the dialog worksheet name
    threshold: float
    section_title: str
    # Column-header substrings (lowercased) that identify each field in the CSV.
    rep_hdr: tuple = ("rep",)
    owner_hdr: tuple = ("owner",)
    value_hdr: tuple = ("grand total", "total")
    owners: list[str] = field(default_factory=list)   # keep these owners; [] = all
    parser: str = "generic"          # "generic" | "costco" | "revenue"
    sum_cols: tuple = ()             # Costco: product columns to sum per rep
    exclude_reps: tuple = ()         # rep names ALWAYS dropped (first+last match)
    flag_if_empty: bool = False      # relative-"This Week" view: 0 rows => likely
                                     # the week rolled; FLAG instead of writing 0


# Colten's ORG — read off the "Org Tree" tab of the DD workbook (the same tree
# rcs_ncs_data counts), NOT his captainship: Eve 2026-08-31, "tiene que estar la
# gente de la organizacion de colten, no la capitania". They are different sets —
# the captainship is his NDS program team, the org is his downline.
# 8 first gen + 9 in depth + Colten = 17 (matches the WE 8.23.26 figure 8/17).
# The org spans THREE programs, so it is added to fiber, NDS and B2B alike (BOX
# already keeps every rep; Costco is fixed to its four ICDs by Maud).
# A name that never shows up in a crosstab costs nothing: the filter only KEEPS
# matches, it never adds rows.
COLTEN_ORG = [
    "Colten Wright",
    # first gen
    "Eveliz Wright", "Jairo Ruiz", "Joseph Delgado", "George Delgado",
    "Selena Powers", "Samuel Acay", "Karrington Moody", "Cody Cannon",
    # depth
    "Carl Foss", "Drew Tepper", "Frank Matos", "Gian-Carlo Hernandez",
    "Jose Velasquez", "Justin Fermin", "Raul Sosa Puerta", "Valeria Tristan",
    # OUT 2026-08-31 (Eveliz, confirmado por Eve): Lizette Ruiz
    # ("Lizette Ruiz-Conejo" en el Org Tree) YA NO ES PARTE DE LA ORG. Sale de
    # todas las listas de distribución y de los boards; acá su baja borra a SUS
    # reps del reconocimiento, que es justamente lo que se pidió. No la vuelvas a
    # agregar aunque siga apareciendo bajo Colten en el Org Tree — ese tab todavía
    # no se actualizó. Pineada además en shared/captainship_pins bajo "Eveliz".
]

CAMPAIGNS: dict[str, Campaign] = {
    "fiber": Campaign(
        key="fiber",
        url=_fiber_url(),
        crosstab_sheet="Sales By ICD (ATT) (V2)",
        threshold=12,
        section_title="Fiber",
        rep_hdr=("rep",),
        owner_hdr=("owner name", "owner"),
        value_hdr=("grand total", "total"),
        owners=["Rafael Hidalgo", "Kash Rai", "Haytham Nagi", "Aya Al-Khafaji",
                "Cyrus Wade", "Hammad Haque", "Jacob Dover", "Cody Cannon",
                "Rashad Reed", "Salik Mallick",
                # On the ORG board's ATT Fiber Team but never on this list (Eve
                # 2026-12-22). Omar is spelled both ways across our sources.
                "Hasan Salame", "Omar Mohamad", "Omar Mohammad",
                "Vincent Dodson"] + COLTEN_ORG,
        flag_if_empty=True,           # relative This Week — guards the week roll
    ),
    "nds": Campaign(
        key="nds",
        url=("https://us-east-1.online.tableau.com/#/site/sci/views/"
             "NDS-SNRES-ATT-OOFWorkbook/ProductSalesSummaryRep/"
             "b86d7862-bfc7-4966-a0a4-7803432a6444/REPEXPANDED?:iid=2"),
        crosstab_sheet="Sales By ICD (Weekly View)",
        threshold=12,
        section_title="NDS",
        rep_hdr=("rep",),
        owner_hdr=("owner",),
        value_hdr=("product total", "grand total", "total"),
        # Carlos + Atef moved their AT&T from B2B to NDS (Oct 2026) and were only
        # on the b2b list, so their NDS reps silently never made the deck
        # (Carlos, 2026-12-21: Jacob Ortega's 34 was missing).
        owners=["Khalil Mansour", "Maxamad Aden", "Isaiah Revelle",
                "Carlos Hidalgo", "Atef Choudhury"] + COLTEN_ORG,
        flag_if_empty=True,           # relative This Week — guards the week roll
    ),
    "b2b": Campaign(
        key="b2b",
        # The saved "B2B Leader Recognition" custom view pins Time Frame=This Week
        # (the recognition week), addressed via the :customView= URL param — the
        # B2BLASTWEEK custom view + Time Frame filter can't be driven any other way
        # (URL filter params and interactive clicks both fail; see memory). The
        # relative "This Week" auto-rolls each week, so no weekly re-save (Maud
        # created it 2026-06-29).
        # 2026-07-27: the base "B2B Leader Recognition" view's Sales.Quality Metrics
        # worksheet went OWNER-LEVEL (no Rep column) — the deck showed rep COUNTS
        # ('25','12') instead of rep names. The 'CarloslastweekEXP' sheet renders the
        # SAME worksheet with a per-rep 'Rep' column (Owner Name | Rep | Sales | …),
        # which is what parse_rows needs. NOTE: 'last week' in the sheet name — confirm
        # it's a RELATIVE last-week (not a pinned date range) before next Monday's run.
        url=("https://us-east-1.online.tableau.com/#/site/sci/views/ATTTRACKER-B2B/"
             "B2BATTSalesMetrics/879d4412-796f-438b-8b27-135a86a01659/CarloslastweekEXP"
             "?:customView=B2B%20Leader%20Recognition"),
        crosstab_sheet="Sales.Quality Metrics",
        threshold=12,
        section_title="B2B",
        rep_hdr=("rep",),
        owner_hdr=("owner name", "owner"),
        value_hdr=("sales",),          # the 'Sales' (apps) column, not 'AIR/AWB Sales'
        owners=["Atef Choudhury", "Carlos Hidalgo", "Kevin Driggs"] + COLTEN_ORG,
        flag_if_empty=True,           # relative This Week (no date cols to check)
    ),
    "box": Campaign(
        key="box",
        # Maud 2026-06-29: B2BBOXEnergyTracker workbook, 'Box Sales Metrics' tab.
        # url pins 'Sale Date Weekending' to the target week (2026-07-07 fix — its
        # filter defaulted to a LAGGING/prior week, so BOX showed last week's #s).
        url=_box_url(),
        crosstab_sheet="Sales Metrics",
        threshold=8,                  # Maud 2026-06-29: 8+ Complete Sales (was 12)
        section_title="BOX",
        rep_hdr=("rep name", "rep"),
        owner_hdr=("owner name", "owner"),
        value_hdr=("complete sales",),   # exact-match column, not Sales/Rep etc.
        owners=[],                        # all reps with 8+ Complete Sales
        flag_if_empty=True,           # pinned week may lag data — flag, don't stale
    ),
    "costco": Campaign(
        key="costco",
        url=_costco_url(),
        crosstab_sheet="Sara Plus Sales Summary (2)",
        threshold=8,
        section_title="Costco",
        owners=[],
        parser="costco",
        # apps = ATV+DTV+Internet+AIA+New/Port Lines (Megan 2026-06-18; the
        # '(No Up)' label = Next Up excluded).
        sum_cols=("atv", "dtv", "internet", "aia", "new/port lines"),
    ),
    "revenue": Campaign(
        key="revenue",
        url=("https://us-east-1.online.tableau.com/#/site/sci/views/"
             "DirectDepositICDVIEWVersion2_0/DDBYOWNERORG/"
             "796feca0-272f-459f-a665-63ac9aec3af8/DOWNLINEVIEW?:iid=1"),
        crosstab_sheet="Sheet 7 (5)",
        threshold=2000,
        section_title="Revenue over 2K",
        owners=[],
        parser="revenue",
        # Always drop Khalil Mansour from Revenue recognition (Maud 2026-06-29).
        exclude_reps=("Khalil Mansour",),
    ),
}


# --------------------------------------------------------------- RECOVERY
# Fiber, NDS and B2B read a RELATIVE "This Week" filter, so the moment the week
# rolls their own views can no longer reach the completed week and no re-run
# brings it back (PullFailure.week_rolled). Each has ONE cousin that CAN be
# pinned to an explicit Mon..Sun, which is what makes a missed Monday
# recoverable at all:
#
#   Fiber -> PRODUCT SALES SUMMARY, the only ICD-level ATT view that honours
#            ?Sale Date Week Ending (mon-sun)=ISO (same source opt_phase uses
#            for a week backfill). Counting every product type matches the live
#            Fiber section, whose URL asks for all six.
#   NDS   -> the SAME view it already reads: its worksheet is a Product Sales
#            Summary too, so the same week param pins it. Same parser.
#   B2B   -> ATTTRACKER-B2B / SALES SUMMARY, whose window comes from its own
#            Start Date / End Date boxes (shared/b2b_sales_summary drives them).
#
# Used only by --recover. A normal Monday run never touches any of this.
_PRODUCT_SALES_WEEK_PARAM = "Sale Date Week Ending (mon-sun)"

NDS_RECOVER_URL = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "NDS-SNRES-ATT-OOFWorkbook/ProductSalesSummaryRep/"
    "5e31de75-1d1c-4f23-b234-4148516134c0/Thisweekandlast?:iid=1")

_FIBER_RECOVER_BASE = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER2_1-D2D/PRODUCTSALESSUMMARY4WK/"
    "f081e40f-dd21-4a09-8981-c7cce17b5381/DailyRepBDreportpull")


def _week_pinned(base: str, sun) -> str:
    """Append the ATT week filter, keeping whatever query the base already has."""
    from urllib.parse import quote
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}{quote(_PRODUCT_SALES_WEEK_PARAM)}={sun.isoformat()}"


@dataclass
class Recovery:
    """A campaign's week-pinnable stand-in. `hook` builds drive_crosstab_dialog's
    pre_export for sources whose window is an on-page control, not a URL param."""
    url_fn: object                       # (sunday) -> view url
    sheet: str                           # crosstab dialog worksheet SUBSTRING
    parser: str                          # "product_sales" | "b2b_summary"
    hook: object = None                  # (monday, sunday) -> pre_export | None


def _b2b_recover_hook(mon, sun):
    from automations.shared import b2b_sales_summary as b2b
    return b2b.expand_hook(mon, sun, verbose=True)


def _b2b_recover_url(sun) -> str:
    from automations.shared import b2b_sales_summary as b2b
    return b2b.VIEW_URL


def _b2b_recover_sheet() -> str:
    from automations.shared import b2b_sales_summary as b2b
    return b2b.SHEET_MATCH


RECOVERY: dict = {
    "fiber": Recovery(
        url_fn=lambda sun: _week_pinned(_FIBER_RECOVER_BASE, sun),
        sheet="Sales By ICD (Weekly View)",
        parser="product_sales",
    ),
    "nds": Recovery(
        # NOT a week param: the NDS workbook ignores every field name but
        # "Sale Date Week Ending (mon-sun)", and THAT one empties the worksheet
        # for any past week (probed 2026-09-08, both ISO and M/D/YYYY, on the
        # custom view and the base view alike) — the data simply is not there to
        # filter. What IS there is this custom view, 'This week and last', which
        # renders the FINISHED week beside the in-progress one. It is the same
        # view opt_nds already reads for personal production. The parser picks
        # the target week's columns BY THEIR DATE HEADER, never by position.
        url_fn=lambda sun: NDS_RECOVER_URL,
        sheet="Sales By ICD (Weekly View)",
        parser="product_sales_multiweek",
    ),
    "b2b": Recovery(
        url_fn=_b2b_recover_url,
        sheet="",                        # resolved lazily (shared module)
        parser="b2b_summary",
        hook=_b2b_recover_hook,
    ),
}



def _download_substr(page, url: str, sheet_substr: str, out: Path,
                     pre_export=None) -> Path:
    """Download a crosstab whose dialog worksheet name CONTAINS sheet_substr
    (Tableau appends '(3)'-style counters). Enumerate the dialog, resolve the
    exact name, then download it. Mirrors opt_b2b._download_view."""
    from automations.recruiting_report.opt_phase import drive_crosstab_dialog
    try:
        drive_crosstab_dialog(page, url, "__enumerate__", out, verbose=False,
                              pre_export=pre_export)
    except RuntimeError as e:
        m = re.search(r":\s*(\[.*\])\.", str(e))
        avail = ast.literal_eval(m.group(1)) if m else []
        target = next((s for s in avail
                       if sheet_substr.lower() in s.lower()), None)
        if target is None:
            raise RuntimeError(f"{sheet_substr!r} not among {avail}")
        return drive_crosstab_dialog(page, url, target, out, verbose=False,
                                     pre_export=pre_export)
    raise RuntimeError("enumerate should have raised")


def _pull(camp: Campaign, page, out: Optional[Path] = None) -> Path:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = out or (OUTPUT_DIR / f"{camp.key}.csv")
    return _download_substr(page, camp.url, camp.crosstab_sheet, out)


def _find_col(headers: list[str], needles: tuple) -> Optional[int]:
    low = [(h or "").strip().lower() for h in headers]
    for n in needles:                       # exact-ish first
        for i, h in enumerate(low):
            if h == n:
                return i
    for n in needles:                       # then substring
        for i, h in enumerate(low):
            if n in h:
                return i
    return None


def _num(s: str) -> Optional[float]:
    s = re.sub(r"[,$%\s]", "", (s or ""))
    try:
        return float(s)
    except ValueError:
        return None


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def _drop_state(s: str) -> str:
    """'CARLOS HIDALGO TX' -> 'CARLOS HIDALGO'. The NDS views tag the Texas
    offices' owner names with the state; the config lists the person."""
    return re.sub(r"\s+TX\s*$", "", s or "", flags=re.I)


def _owner_key(s: str) -> str:
    """Owner match key: drop the '[legal entity]' suffix some views append
    (e.g. 'KHALIL MANSOUR [alphalete management group, inc. dba hab]') and any
    newline, then normalize. So sheet/config owner names (no bracket) match the
    Tableau 'Owner & Office' column."""
    s = (s or "").split("[")[0]
    return _norm(_drop_state(s))


def _header_row(rows: list[list[str]]) -> int:
    """Tableau crosstabs can have a grouping row above the real labels (e.g. a
    'This Week' row over the day columns). The real header is the first row
    that has a 'Rep' cell. Falls back to row 0."""
    for i, r in enumerate(rows[:5]):
        low = [(c or "").strip().lower() for c in r]
        if any(c == "rep" or c.startswith("rep ") or c == "rep name" for c in low):
            return i
    return 0


def _value_col(headers: list[str], needles: tuple) -> Optional[int]:
    """Pick the value column. EXACT header match wins first (so B2B's 'Sales'
    beats 'AIR/AWB Sales'); otherwise the RIGHTMOST substring match (so a
    week-scoped crosstab lands on the 'Total'/'Grand Total' column, not a
    daily one)."""
    low = [(h or "").strip().lower() for h in headers]
    for n in needles:
        for i, h in enumerate(low):
            if h == n:
                return i
    hit = None
    for i, h in enumerate(low):
        if any(n in h for n in needles):
            hit = i
    return hit


def parse_rows(camp: Campaign, rows: list[list[str]]) -> list[tuple]:
    """Generic crosstab -> [(rep, owner, value)] honoring the campaign's
    owner filter + threshold, sorted by value desc. (Campaigns needing summed
    or reshaped values get their own parser later; this covers the simple
    rep|owner|total crosstabs: Fiber/NDS/B2B/BOX/Revenue.)"""
    if not rows:
        return []
    h = _header_row(rows)
    hdr = rows[h]
    ri = _find_col(hdr, camp.rep_hdr)
    oi = _find_col(hdr, camp.owner_hdr)
    vi = _value_col(hdr, camp.value_hdr)
    if ri is None or vi is None:
        raise RuntimeError(f"{camp.key}: couldn't find columns "
                           f"(rep={ri}, owner={oi}, value={vi}) in {hdr}")
    rows = rows[h:]
    keep_owners = {_owner_key(o) for o in camp.owners}
    out = []
    numeric_reps = 0                 # a NUMBER where a rep NAME belongs — see guard below
    for r in rows[1:]:
        rep = (r[ri] if ri < len(r) else "").strip()
        owner = (r[oi] if oi is not None and oi < len(r) else "").strip()
        owner = _clean_owner(owner)
        val = _num(r[vi] if vi < len(r) else "")
        if not rep or rep.lower() in ("total", "grand total"):
            continue
        if val is None or val < camp.threshold:
            continue
        if keep_owners and _owner_key(owner) not in keep_owners:
            continue
        if re.fullmatch(r"[\d.,]+", rep):     # "25", "12", "3.0" — never a real name
            numeric_reps += 1
            continue
        out.append((rep, owner, val))
    # GUARD (2026-07-27): the B2B break was SILENT — the Tableau view dropped its
    # per-rep 'Rep' column, so 'rep' resolved to a numeric COUNT and the deck posted
    # rep counts as names. If every qualifying row's rep is a number, the source
    # shape changed: raise so _pull_parse flags it (PullFailure → visible sheet
    # marker + corrections alert) instead of silently writing garbage.
    if numeric_reps and not out:
        raise RuntimeError(
            f"{camp.key}: the 'rep' column resolved to NUMBERS ({numeric_reps} numeric "
            f"'names') — the Tableau view likely lost its per-rep 'Rep' column and "
            f"collapsed to owner-level. Not writing rep counts as names; fix the view.")
    out.sort(key=lambda t: t[2], reverse=True)
    return out


def _clean_owner(raw: str) -> str:
    """Owner cell -> display name. Collapse newlines FIRST: the NDS export puts
    the '[legal entity]' suffix on its own line, and the bracket regex does not
    cross a newline, so stripping in the other order leaves it in."""
    one_line = (raw or "").replace("\n", " ").replace("\r", " ")
    return _drop_state(re.sub(r"\s*\[.*", "", one_line).strip())


def _mdy(cell: str):
    """'9/6/2026' -> date, else None."""
    import datetime as dt
    m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*", cell or "")
    if not m:
        return None
    try:
        return dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def parse_product_sales_multiweek(camp: Campaign,
                                  rows: list[list[str]]) -> list[tuple]:
    """NDS 'This week and last' crosstab -> [(rep, owner, apps)].

    TWO header rows. Row 0 carries each column's WEEK-ENDING date, repeated
    across that week's block ('9/6/2026' x8, then '9/13/2026' x3 — the current
    week only has the days it has). Row 1 carries the day name, with a 'Total'
    closing each block. Data starts at row 2.

    Columns are chosen BY THE DATE IN ROW 0, never by position: the in-progress
    week grows a column a day, and 'the first block' is only last week until the
    view is opened on a Monday. The block's own 'Total' column is skipped —
    summing the days already gives it, and counting both doubles everyone."""
    if len(rows) < 3:
        return []
    _, sun = _target_week()
    wk_row, hdr = rows[0], rows[1]
    day_cols = []
    for i, label in enumerate(hdr):
        if _mdy(wk_row[i] if i < len(wk_row) else "") != sun:
            continue
        name = (label or "").strip().lower()
        if not name or "total" in name:
            continue
        day_cols.append(i)
    if not day_cols:
        seen = sorted({str(d) for d in (_mdy(c) for c in wk_row) if d})
        raise RuntimeError(
            f"{camp.key}: no columns for the week ending {sun.isoformat()} in "
            f"this export (weeks present: {seen or 'none'}) — the view no longer "
            f"carries the finished week; do not fall back to another week.")
    oi = _find_col(hdr, camp.owner_hdr)
    ri = _find_col(hdr, camp.rep_hdr)
    pi = _find_col(hdr, ("product type", "product"))
    if ri is None:
        raise RuntimeError(f"{camp.key}: no 'Rep' column in {hdr}")
    apps: dict = {}
    owners: dict = {}
    cur_owner = cur_rep = ""
    for r in rows[2:]:
        if len(r) <= ri:
            continue
        owner = (r[oi] if oi is not None and oi < len(r) else "").strip()
        rep = (r[ri] or "").strip()
        if owner:
            cur_owner = _clean_owner(owner)
        if rep:
            cur_rep = rep
        if not cur_rep or cur_rep.lower() in ("total", "grand total"):
            continue
        if re.fullmatch(r"[\d.,]+", cur_rep):
            continue
        ptype = ((r[pi] if pi is not None and pi < len(r) else "") or "").strip()
        if pi is not None and ptype.lower() in ("", "total", "grand total"):
            continue
        total = 0
        for i in day_cols:
            n = _num(r[i]) if i < len(r) else None
            if n:
                total += int(n)
        if not total:
            continue
        key = _norm(cur_rep)
        apps[key] = apps.get(key, 0) + total
        owners.setdefault(key, (cur_rep, cur_owner))
    return _finish_recovery(camp, apps, owners)


def parse_product_sales(camp: Campaign, rows: list[list[str]]) -> list[tuple]:
    """PRODUCT SALES SUMMARY crosstab -> [(rep, owner, apps)] for the OFF-DAY
    recovery of Fiber / NDS.

    Shape (same as opt_phase.parse_personal_production reads):
    `Owner Name | Rep | Product Type | Mon..Sun | Product Total`. One row per
    rep PER PRODUCT, so a rep's apps = every weekday cell of every one of their
    product rows. Sum the DAY columns only — the trailing 'Product Total'
    already equals the week and would double every count. Owner/Rep repeat
    blank down a block, so both carry forward.

    Counting all product types is what makes this equal the live Fiber section,
    whose URL asks for all six (`_ATT_PRODUCTS`) so its Grand Total is all apps.
    """
    if not rows:
        return []
    h = _header_row(rows)
    hdr = rows[h]
    low = [(c or "").strip().lower() for c in hdr]
    oi = _find_col(hdr, camp.owner_hdr)
    ri = _find_col(hdr, camp.rep_hdr)
    if ri is None:
        raise RuntimeError(f"{camp.key}: no 'Rep' column in {hdr} — the recovery "
                           f"view came back collapsed; not writing owner rows as reps.")
    pi = _find_col(hdr, ("product type", "product"))
    first_day = max(i for i in (oi or 0, ri, pi or 0)) + 1
    day_cols = [i for i in range(first_day, len(low)) if "total" not in low[i]]
    if not day_cols:
        raise RuntimeError(f"{camp.key}: no weekday columns in {hdr}")
    apps: dict = {}
    owners: dict = {}
    cur_owner = cur_rep = ""
    for r in rows[h + 1:]:
        if len(r) <= ri:
            continue
        owner = (r[oi] if oi is not None and oi < len(r) else "").strip()
        rep = (r[ri] or "").strip()
        if owner:
            cur_owner = _clean_owner(owner)
        if rep:
            cur_rep = rep
        if not cur_rep or cur_rep.lower() in ("total", "grand total"):
            continue
        if re.fullmatch(r"[\d.,]+", cur_rep):
            continue
        # SKIP the per-rep subtotal rows. The crosstab carries a blank/'Total'
        # Product Type row alongside the real product rows; summing those too
        # would DOUBLE every rep's apps and push people over the threshold who
        # never earned it. Same guard opt_phase.parse_personal_production uses.
        ptype = ((r[pi] if pi is not None and pi < len(r) else "") or "").strip()
        if pi is not None and ptype.lower() in ("", "total", "grand total"):
            continue
        total = 0
        for i in day_cols:
            n = _num(r[i]) if i < len(r) else None
            if n:
                total += int(n)
        if not total:
            continue
        key = _norm(cur_rep)
        apps[key] = apps.get(key, 0) + total
        owners.setdefault(key, (cur_rep, cur_owner))
    return _finish_recovery(camp, apps, owners)


def parse_b2b_summary(camp: Campaign, rows: list[list[str]]) -> list[tuple]:
    """ATTTRACKER-B2B / SALES SUMMARY (expanded) -> [(rep, owner, apps)] for the
    OFF-DAY recovery of B2B.

    Shape per automations.shared.b2b_sales_summary: `Owner & Office | Rep |
    <measure, header BLANK> | products…`, three measure rows per rep. Keep the
    `Total Volume` row (the like-for-like row for the live section's 'Sales'
    count) and sum every product column it defines."""
    from automations.shared import b2b_sales_summary as b2b
    if not rows:
        return []
    hdr = [(c or "").strip() for c in rows[0]]
    low = [c.lower() for c in hdr]
    if "rep" not in low:
        raise RuntimeError(
            f"{camp.key}: the SALES SUMMARY export has no 'Rep' column — the "
            f"Owner→Rep hierarchy did not expand. Not writing owner rows as reps.")
    ri = low.index("rep")
    oi = _find_col(rows[0], camp.owner_hdr)
    meas_i = next((i for i in range(ri + 1, len(hdr)) if not hdr[i]), ri + 1)
    val_cols = [hdr.index(c) for _, cols in b2b.PRODUCT_COLUMNS
                for c in cols if c in hdr]
    apps: dict = {}
    owners: dict = {}
    cur_owner = cur_rep = ""
    for r in rows[1:]:
        if len(r) <= meas_i:
            continue
        owner = (r[oi] if oi is not None and oi < len(r) else "").strip()
        rep = (r[ri] or "").strip() if ri < len(r) else ""
        if owner:
            cur_owner = _clean_owner(owner)
        if rep:
            cur_rep = rep
        if not cur_rep or cur_rep.lower() in ("total", "grand total"):
            continue
        if (r[meas_i] or "").strip() != b2b.MEASURE_ROW:
            continue
        total = sum(int(_num(r[i]) or 0) for i in val_cols if i < len(r))
        key = _norm(cur_rep)
        apps[key] = apps.get(key, 0) + total
        owners.setdefault(key, (cur_rep, cur_owner))
    return _finish_recovery(camp, apps, owners)


def _finish_recovery(camp: Campaign, apps: dict, owners: dict) -> list[tuple]:
    """Shared tail of the recovery parsers: apply the campaign's OWN owner
    filter + threshold and sort desc, so a recovered section is filtered exactly
    like the live one it stands in for."""
    keep = {_owner_key(o) for o in camp.owners}
    out = []
    for key, val in apps.items():
        rep, owner = owners.get(key, (key, ""))
        if val < camp.threshold:
            continue
        if keep and _owner_key(owner) not in keep:
            continue
        out.append((rep, owner, float(val)))
    out.sort(key=lambda t: t[2], reverse=True)
    return out


def parse_costco(camp: Campaign, rows: list[list[str]]) -> list[tuple]:
    """Sara Plus crosstab -> [(rep, owner, apps)] where apps = sum of the
    configured product columns (ATV+DTV+Internet+AIA per the loom). Header is
    row 0; owner col = 'Owner & Office' (legal suffix stripped); skip the
    per-owner 'Total' subrows."""
    if not rows:
        return []
    hdr = [(h or "").strip().lower() for h in rows[0]]
    oi = _find_col(rows[0], camp.owner_hdr or ("owner",))
    ri = _find_col(rows[0], ("rep",))
    sum_idx = [i for i, h in enumerate(hdr) if h in camp.sum_cols]
    if ri is None or not sum_idx:
        raise RuntimeError(f"costco: cols rep={ri} sum={sum_idx} in {rows[0]}")
    # The "Costco Rep All" view is Owner & Office=(All) — company-wide (125 reps
    # across every office). Scope to the LOCAL office owners (first+last match),
    # like every other section, so recognition isn't polluted by other offices.
    keep = {_name_tokens(o) for o in camp.owners} if camp.owners else None
    out = []
    for r in rows[1:]:
        rep = (r[ri] if ri < len(r) else "").strip()
        if not rep or rep.lower() in ("total", "grand total"):
            continue
        owner = re.sub(r"\s*\[.*", "", (r[oi] if oi is not None and oi < len(r)
                                        else "")).replace("\n", " ").strip()
        if keep is not None and _name_tokens(owner) not in keep:
            continue
        apps = sum(int(_num(r[i]) or 0) for i in sum_idx if i < len(r))
        if apps >= camp.threshold:
            out.append((rep, owner, apps))
    out.sort(key=lambda t: t[2], reverse=True)
    return out


# Revenue is filtered to the LOCAL OFFICE owners (the loom selects ~two dozen
# owners before keeping >= $2k). This is the union of every campaign's owners +
# the Costco owners. DD spells some differently (e.g. 'Roshan Ahmad' vs 'Roshan
# Amin Ahmad'), so matching is by first+last name token, not exact string.
REVENUE_OWNERS = [
    "Rafael Hidalgo", "Kash Rai", "Haytham Nagi", "Aya Al-Khafaji", "Cyrus Wade",
    "Hammad Haque", "Jacob Dover", "Cody Cannon", "Rashad Reed", "Salik Mallick",
    "Khalil Mansour", "Maxamad Aden", "Isaiah Revelle",
    "Atef Choudhury", "Carlos Hidalgo", "Kevin Driggs",
    "David Martinez", "Cinthya Reyes",
    "Hasan Salame", "Omar Mohamad", "Omar Mohammad", "Vincent Dodson",
    # Paola Rodriguez removed 2026-08-19 (Eve): off every report — board
    # rows, All Campaigns line and both Contacts distros went with it.
    # BOX owners — all three, so a BOX rep clearing $2k in DD also makes the
    # Revenue leaderboard (Abel Draper added 2026-12-28, Maud: was the only BOX
    # owner missing from Revenue, same gap Hasan had on Fiber).
    "Roshan Amin Ahmad", "Ryan McSpadden", "Abel Draper",
    "Amjad Malhas", "Ana Griffin", "Boaktear Chowdhury", "Ronald Dawson",
] + COLTEN_ORG


def _name_tokens(s: str) -> tuple:
    """(first, last) lowercased tokens of a person name, bracket-suffix dropped —
    so 'Roshan Amin Ahmad' and 'Roshan Ahmad' both key to ('roshan','ahmad')."""
    parts = _owner_key(s).split()
    return (parts[0], parts[-1]) if len(parts) >= 2 else (parts[0] if parts else "",)


_REVENUE_OWNER_KEYS = {_name_tokens(o) for o in REVENUE_OWNERS}

# Only these four ICDs run Costco (Maud 2026-06-29). The "Costco Rep All" view is
# company-wide (Owner & Office=All), so scope to exactly these owners.
COSTCO_OWNERS = ["Amjad Malhas", "Ana Griffin", "Ronald Dawson",
                 "Boaktear Chowdhury"]
CAMPAIGNS["costco"].owners = COSTCO_OWNERS


def parse_revenue(camp: Campaign, rows: list[list[str]]) -> list[tuple]:
    """Direct-Deposit 'Sheet 7 (5)' crosstab -> [(rep, owner, $total)]. The
    grid has a measure-name column ('Distinct count…' / 'Total $ to ICD') and
    per-program $ columns. A rep's grand total = the fully-aggregated row
    (Strategic Alliance=Total, Commission=Total, measure='Total $ to ICD'),
    summed across the money columns. Keep reps >= $2,000."""
    if not rows:
        return []
    hdr = rows[0]
    owner_i = _find_col(hdr, ("cl.icd owner name", "icd owner", "owner name", "owner"))
    rep_i = _find_col(hdr, ("sales rep",))
    alli_i = _find_col(hdr, ("strategic alliance", "alliance"))
    comm_i = _find_col(hdr, ("commission description", "commission"))
    gt_i = _find_col(hdr, ("grand total to icd", "grand total"))
    if None in (owner_i, rep_i, alli_i, comm_i, gt_i):
        raise RuntimeError(f"revenue: cols owner={owner_i} rep={rep_i} "
                           f"alli={alli_i} comm={comm_i} gt={gt_i} in {hdr}")
    measure_i = gt_i - 1                       # the blank-header measure column
    money_cols = range(gt_i, len(hdr))         # Grand Total to ICD + program $
    out = []
    for r in rows[1:]:
        def g(i): return (r[i] if i < len(r) else "").strip()
        rep = g(rep_i)
        if not rep or rep.lower() in ("total", "total to icd", "grand total"):
            continue
        if (g(alli_i).lower() == "total" and g(comm_i).lower() == "total"
                and g(measure_i).lower() == "total $ to icd"):
            owner = g(owner_i)
            if _name_tokens(owner) not in _REVENUE_OWNER_KEYS:
                continue                       # keep only local-office owners
            # An owner listed as their OWN rep is owner-level money (Captain
            # Bonus, New-ICD Referral Bonus, overrides), not rep revenue. On
            # 9/28 that put Colten Wright / Jairo Ruiz / Karrington Moody at
            # #1-3 of Top Revenue (Megan). Recognition is reps only.
            if _name_tokens(rep) == _name_tokens(owner):
                continue
            total = sum(_num(r[i]) or 0 for i in money_cols if i < len(r))
            if total >= camp.threshold:
                out.append((rep, owner, total))
    out.sort(key=lambda t: t[2], reverse=True)
    return out


def _is_excluded(camp: Campaign, rep: str) -> bool:
    """True if `rep` is on the campaign's always-drop list (first+last match, so
    'Khalil Mansour' drops regardless of middle name / spacing)."""
    if not camp.exclude_reps:
        return False
    keys = {_name_tokens(x) for x in camp.exclude_reps}
    return _name_tokens(rep) in keys


def parse(camp: Campaign, rows: list[list[str]],
          parser: Optional[str] = None) -> list[tuple]:
    out = _parse_inner(camp, rows, parser)
    if camp.exclude_reps:
        out = [t for t in out if not _is_excluded(camp, t[0])]
    return out


def _parse_inner(camp: Campaign, rows: list[list[str]],
                 parser: Optional[str] = None) -> list[tuple]:
    parser = parser or camp.parser
    if parser == "costco":
        return parse_costco(camp, rows)
    if parser == "revenue":
        return parse_revenue(camp, rows)
    if parser == "product_sales":
        return parse_product_sales(camp, rows)
    if parser == "product_sales_multiweek":
        return parse_product_sales_multiweek(camp, rows)
    if parser == "b2b_summary":
        return parse_b2b_summary(camp, rows)
    return parse_rows(camp, rows)


def _dump_timeframe(camp: Campaign) -> None:
    """Open the view (no crosstab) and print the Time Frame filter's current
    value + available options, so week-scoping uses a REAL value."""
    from automations.shared.tableau_patchright import tableau_session
    # Strip our Time Frame override so we see the native default + options.
    url = camp.url.split("&Time%20Frame")[0]
    with tableau_session(verbose=True) as page:
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(20000)
        txt = page.evaluate("() => document.body.innerText")
        print("=== page text (filter labels/values) ===")
        for ln in (txt or "").splitlines():
            s = ln.strip()
            if s and any(k in s.lower() for k in
                         ("week", "time frame", "wk", "20", "/")):
                print("  ", s[:120])
        # Try to open the Time Frame dropdown and read its options.
        try:
            cb = page.get_by_text("This Week", exact=False).first
            cb.click(timeout=5000)
            page.wait_for_timeout(2500)
            opts = page.evaluate(
                "() => Array.from(document.querySelectorAll("
                "'[role=option],[role=menuitemradio],a,label,span'))"
                ".map(e=>e.textContent.trim()).filter(t=>t && t.length<40)"
                ".filter(t=>/week|wk|20\\d\\d|\\d+\\/\\d+/i.test(t))")
            print("=== Time Frame options (after click) ===")
            for o in dict.fromkeys(opts):
                print("  *", o)
        except Exception as e:
            print(f"(couldn't open Time Frame dropdown: {type(e).__name__}: {e})")


def _inspect(camp: Campaign) -> None:
    from automations.alphalete_org_report.opt_nds import _read_tab_csv
    from automations.shared.tableau_patchright import tableau_session
    with tableau_session(verbose=True) as page:
        path = _pull(camp, page)
    rows = _read_tab_csv(path)
    print(f"\n=== {camp.key}: {path} ({len(rows)} rows) ===")
    for i, r in enumerate(rows[:30]):
        print(f"{i:>3} | " + " | ".join((c or "").strip() for c in r))


def _inspect_all(keys: list[str]) -> None:
    """Pull every requested campaign's crosstab in ONE Tableau session and dump
    headers + a few rows, so all parsers can be built without re-authing each."""
    from automations.alphalete_org_report.opt_nds import _read_tab_csv
    from automations.shared.tableau_patchright import tableau_session
    with tableau_session(verbose=True) as page:
        for k in keys:
            camp = CAMPAIGNS[k]
            print(f"\n################ {k} ################", flush=True)
            try:
                path = _pull(camp, page)
                rows = _read_tab_csv(path)
                print(f"rows={len(rows)} file={path}")
                for i, r in enumerate(rows[:12]):
                    print(f"{i:>3} | " + " | ".join((c or "").strip() for c in r))
            except Exception as e:
                print(f"✗ {k}: {type(e).__name__}: {str(e)[:200]}")


def _dry_one(camp: Campaign) -> None:
    from automations.alphalete_org_report.opt_nds import _read_tab_csv
    from automations.shared.tableau_patchright import tableau_session
    with tableau_session(verbose=True) as page:
        path = _pull(camp, page)
    parsed = parse(camp, _read_tab_csv(path))
    print(f"\n=== {camp.section_title}: {len(parsed)} reps >= {camp.threshold} ===")
    for rep, owner, val in parsed:
        v = f"${val:,.0f}" if camp.threshold >= 100 else f"{val:g}"
        print(f"  {rep}  |  {owner}  |  {v}")


TABLEAU_ORDER = ["fiber", "nds", "b2b", "box", "costco", "revenue"]   # JE dropped (Carlos)

# Heavy Tableau vizzes (notably Costco's SARA view and BOX) intermittently fail
# to render in time — the Crosstab dialog shows only the 'Z_Last Refresh' thumb,
# or the download toolbar 120s-timeouts. Every other report in this repo retries
# these exact flakes (see download_crosstab_patchright); the Leader's Call pull
# historically did NOT, so a single flake dropped the section. Retry on a fresh
# navigation before giving up.
PULL_ATTEMPTS = 3
_PULL_SETTLE_MS = 6000


class PullFailure:
    """Sentinel: a Tableau pull/parse that failed after every retry. DISTINCT
    from None (a section legitimately left as-is, e.g. Frontier with no upload),
    so write_report flags it loudly and NEVER leaves stale numbers in its place.

    `week_rolled` marks the ONE failure that is not a glitch: the view's relative
    "This Week" filter has moved on to the new week, so the completed week this
    report writes is no longer reachable from that URL. Re-running cannot fix it
    and neither can waiting — only Monday's run sees the right week. write_report
    treats it as a HOLD, not a flag, so an off-day re-run can never overwrite a
    good Monday fill with '⚠ PULL FAILED' (2026-09-08: the 9/7 fleet WiFi outage
    killed the 2pm run, and Tuesday's re-run flagged Fiber/NDS/B2B in the tab)."""
    def __init__(self, key: str, msg: str, week_rolled: bool = False):
        self.key = key
        self.msg = msg
        self.week_rolled = week_rolled


_DATE_PAREN_RE = re.compile(r"\((\d{1,2})-(\d{1,2})\)")        # Fiber 'Mon (06-22)'
_DATE_SLASH_RE = re.compile(r"\b(\d{1,2})/(\d{1,2})/\d{4}\b")  # NDS '6/28/2026'


def _extract_week_dates(rows: list[list[str]]) -> list[tuple]:
    """(month, day) pairs found in the crosstab's header rows — Fiber's
    'Mon (06-22)' day columns and NDS's '6/28/2026' week-ending cells. Empty when
    the worksheet carries no dates (B2B/JE/Costco rep sheets)."""
    out = []
    for r in rows[:4]:
        for c in r:
            c = c or ""
            for mth, day in _DATE_PAREN_RE.findall(c):
                out.append((int(mth), int(day)))
            for mth, day in _DATE_SLASH_RE.findall(c):
                out.append((int(mth), int(day)))
    return out


def _week_ok(rows: list[list[str]]) -> Optional[bool]:
    """True if EVERY date in the crosstab header falls inside the target
    completed week; False if any date is outside (the view's 'This Week' rolled
    to a different week); None if the worksheet has no dates to check."""
    import datetime as dt
    mon, sun = _target_week()
    target = {((mon + dt.timedelta(days=i)).month,
               (mon + dt.timedelta(days=i)).day) for i in range(7)}
    dates = _extract_week_dates(rows)
    if not dates:
        return None
    return all(md in target for md in dates)


def _pull_parse(camp: Campaign, page):
    """Pull + parse one campaign's crosstab, retrying transient Tableau render
    flakes on a fresh navigation. Returns the parsed [(rep,owner,val)] rows, or a
    PullFailure sentinel if every attempt fails — callers must treat that as a
    hard error and must never fall back to stale data.

    WEEK GUARD: every pull is checked against the target completed week. If the
    crosstab's dated columns are for a DIFFERENT week (the relative 'This Week'
    filter rolled — e.g. an off-hours run after the new week's data loaded), it's
    flagged, never written. For relative-week views with no date columns to read
    (flag_if_empty, e.g. B2B), a 0-row result is treated the same way."""
    from automations.alphalete_org_report.opt_nds import _read_tab_csv
    import datetime as dt
    mon, sun = _target_week()
    wk = f"{mon.isoformat()}..{sun.isoformat()}"
    last = ""
    for attempt in range(1, PULL_ATTEMPTS + 1):
        try:
            path = _pull(camp, page)
            rows = _read_tab_csv(path)
            res = parse(camp, rows)
            # Hard week mismatch (dated columns say a different week): definitive,
            # don't retry — the week won't change on a re-pull.
            if _week_ok(rows) is False:
                got = sorted({f"{m:02d}-{d:02d}" for m, d in _extract_week_dates(rows)})
                return PullFailure(camp.key,
                                   f"WRONG WEEK: data is for {got}, expected {wk}",
                                   week_rolled=True)
            # Relative-week view with no dates (B2B): 0 rows usually means the
            # week rolled to the new empty week. Retry (could be a flake), then flag.
            if camp.flag_if_empty and not res:
                last = f"0 rows (possible rolled/empty week, expected {wk})"
                print(f"  ⚠ {camp.key}: empty result — attempt {attempt}/"
                      f"{PULL_ATTEMPTS}", flush=True)
                if attempt < PULL_ATTEMPTS:
                    page.wait_for_timeout(_PULL_SETTLE_MS)
                    continue
                return PullFailure(camp.key, f"0 rows after {PULL_ATTEMPTS} tries — "
                                   f"likely the week hasn't rolled to {wk} yet; "
                                   "verify run timing", week_rolled=True)
            return res
        except Exception as e:
            last = str(e).splitlines()[0][:160]
            print(f"  ⚠ {camp.key}: pull attempt {attempt}/{PULL_ATTEMPTS} "
                  f"failed ({last})", flush=True)
            if attempt < PULL_ATTEMPTS:
                try:
                    page.wait_for_timeout(_PULL_SETTLE_MS)  # let render settle
                except Exception:
                    pass
    return PullFailure(camp.key, last)

def _recover_pull_parse(camp: Campaign, page):
    """Pull one campaign's WEEK-PINNED stand-in (RECOVERY) and parse it into the
    same [(rep, owner, value)] the live section would have produced.

    Same contract as _pull_parse: retries transient render flakes, returns a
    PullFailure sentinel rather than anything stale. The week guard still runs —
    if the pinned source comes back for a different week the pin did not take,
    and that is exactly the silent failure this whole path exists to avoid."""
    from automations.alphalete_org_report.opt_nds import _read_tab_csv
    rec = RECOVERY[camp.key]
    mon, sun = _target_week()
    wk = f"{mon.isoformat()}..{sun.isoformat()}"
    sheet = rec.sheet or _b2b_recover_sheet()
    url = rec.url_fn(sun)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"{camp.key}_recover_{sun.isoformat()}.csv"
    last = ""
    for attempt in range(1, PULL_ATTEMPTS + 1):
        try:
            # Rebuild the hook per attempt: each retry re-navigates, so the date
            # boxes and the hierarchy expand have to be re-applied.
            hook = rec.hook(mon, sun) if rec.hook else None
            path = _download_substr(page, url, sheet, out, pre_export=hook)
            rows = _read_tab_csv(path)
            seen = {(m, d) for m, d in _extract_week_dates(rows)}
            got = sorted(f"{m:02d}-{d:02d}" for m, d in seen)
            if rec.parser == "product_sales_multiweek":
                # A multi-week source is SUPPOSED to carry another week beside
                # the target one, so the all-dates-inside guard would reject
                # every good export. What matters here is that the target week
                # is still present; the parser picks its columns by date and
                # raises if they are gone.
                if (sun.month, sun.day) not in seen:
                    return PullFailure(
                        camp.key, f"the export no longer carries the week "
                                  f"ending {sun.isoformat()} (weeks present: "
                                  f"{got}); nothing to recover from it")
            elif _week_ok(rows) is False:
                return PullFailure(camp.key,
                                   f"RECOVERY pin did not take: data is for "
                                   f"{got}, asked for {wk}")
            res = parse(camp, rows, parser=rec.parser)
            if not res:
                last = f"0 qualifying reps for {wk}"
                print(f"  ! {camp.key}: recovery empty - attempt {attempt}/"
                      f"{PULL_ATTEMPTS}", flush=True)
                if attempt < PULL_ATTEMPTS:
                    page.wait_for_timeout(_PULL_SETTLE_MS)
                    continue
                return PullFailure(camp.key, last)
            return res
        except Exception as e:
            last = str(e).splitlines()[0][:160]
            print(f"  ! {camp.key}: recovery attempt {attempt}/{PULL_ATTEMPTS} "
                  f"failed ({last})", flush=True)
            if attempt < PULL_ATTEMPTS:
                try:
                    page.wait_for_timeout(_PULL_SETTLE_MS)
                except Exception:
                    pass
    return PullFailure(camp.key, last)


# WHY THIS PROBE EXISTS. Tableau URL filter fields match on their EXACT
# caption, and a wrong name is SILENT — the view just renders its default week
# and the export looks fine. Worse, a name that IS right can still come back
# empty when the view is a CUSTOM VIEW whose saved relative "This Week" filter
# intersects with the pinned date to nothing; the Crosstab dialog then offers
# only 'Last Refresh', which reads like a broken view. Both happened to NDS on
# 2026-09-08. Guessing costs a five-minute round trip to the mini each time, so
# probe combinations instead: field name AND value format AND base-vs-custom
# view, all in one pass.
# Only the (mon-sun) spelling is real: probing NDS on 2026-09-08 showed
# "Sale Date Week Ending", "Sale Date Week Ending (Mon-Sun)", "Week Ending",
# "Sales Week Ending" and "Sale Date Weekending" ALL silently ignored (371 rows
# of the CURRENT week every time), while the (mon-sun) spelling emptied the
# worksheet — which is a field that matched and a value that found nothing.
# Add a name back here only after a probe shows it changing the export.
WEEK_PARAM_CANDIDATES = (
    "Sale Date Week Ending (mon-sun)",
)


def _base_view_url(url: str) -> str:
    """A custom-view URL reduced to its BASE view.

    Tableau custom views live at `…/views/<workbook>/<view>/<guid>/<name>`. The
    saved view carries its own filters — including the relative week filter this
    whole path is trying to escape — so the base view is where a pinned date can
    actually take (same lesson as the B2B TEAMSTATS section)."""
    from urllib.parse import urlsplit
    head, _, query = url.partition("?")
    parts = head.split("/")
    for i, seg in enumerate(parts):
        if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-"
                        r"[0-9a-f]{4}-[0-9a-f]{12}", seg):
            head = "/".join(parts[:i])       # drop the guid AND the view name
            break
    return f"{head}?{query}" if query else head


def _inspect_recovery(camp: Campaign) -> int:
    """READ-ONLY: dump the shape of a campaign's RECOVERY crosstab."""
    from automations.shared.tableau_patchright import tableau_session
    from automations.alphalete_org_report.opt_nds import _read_tab_csv
    rec = RECOVERY[camp.key]
    mon, sun = _target_week()
    sheet = rec.sheet or _b2b_recover_sheet()
    url = rec.url_fn(sun)
    print(f"{camp.key} recovery source for {mon.isoformat()}..{sun.isoformat()}",
          flush=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"{camp.key}_inspect.csv"
    with tableau_session(verbose=True) as page:
        hook = rec.hook(mon, sun) if rec.hook else None
        rows = _read_tab_csv(_download_substr(page, url, sheet, out,
                                              pre_export=hook))
    if not rows:
        print("empty export")
        return 1
    print(f"rows={len(rows)}", flush=True)
    for i, r in enumerate(rows[:6]):
        print(f"  r{i}: {' | '.join((c or '')[:22] for c in r[:14])}", flush=True)
    print(f"  dates seen: "
          f"{sorted({f'{m:02d}-{d:02d}' for m, d in _extract_week_dates(rows)})}",
          flush=True)
    return 0


def _probe_week_param(camp: Campaign) -> int:
    """READ-ONLY: find a URL that actually pins `camp`'s view to the target week.

    Tries the campaign's own URL and its BASE view, each with several field
    names and both date formats, and reports what the week guard sees for each.
    Writes nothing anywhere."""
    from automations.shared.tableau_patchright import tableau_session
    from automations.alphalete_org_report.opt_nds import _read_tab_csv
    from urllib.parse import quote
    mon, sun = _target_week()
    rec = RECOVERY.get(camp.key)
    sheet = (rec.sheet if rec and rec.sheet else camp.crosstab_sheet)
    base = _base_view_url(camp.url)
    iso = sun.isoformat()
    mdy = f"{sun.month}/{sun.day}/{sun.year}"

    attempts = [("base, no param", base)]
    for label, root in (("custom view", camp.url), ("base view", base)):
        for name in WEEK_PARAM_CANDIDATES:
            for fmt, val in (("ISO", iso), ("M/D/YYYY", mdy)):
                sep = "&" if "?" in root else "?"
                attempts.append((f"{label} · {name} · {fmt}",
                                 f"{root}{sep}{quote(name)}={quote(val)}"))

    print(f"probing {camp.key} for the week {mon.isoformat()}..{iso} "
          f"({len(attempts)} combinations)", flush=True)
    print(f"  base view: {base}", flush=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUTPUT_DIR / f"{camp.key}_probe.csv"
    winners = []
    with tableau_session(verbose=True) as page:
        for label, url in attempts:
            try:
                rows = _read_tab_csv(_download_substr(page, url, sheet, out))
                dates = sorted({f"{m:02d}-{d:02d}"
                                for m, d in _extract_week_dates(rows)})
                ok = _week_ok(rows)
                n = max(0, len(rows) - 1)
                print(f"  [{label}] rows={n} dates={dates} week_ok={ok}",
                      flush=True)
                if ok is True and n:
                    winners.append(label)
            except Exception as e:
                print(f"  [{label}] FAILED: {str(e).splitlines()[0][:110]}",
                      flush=True)
    if winners:
        print(f"OK pinned {camp.key}: {winners}", flush=True)
        return 0
    print(f"X nothing pinned {camp.key} to {iso}", flush=True)
    return 1


def _set_why(reason: str) -> None:
    """Leave (or CLEAR) the one-line reason the next Slack failure alert quotes.

    Clearing on a clean run is the half that is easy to forget: the file
    outlives the failure that wrote it, so a week-rolled "only a MONDAY run
    reaches it" would ride along on some unrelated break weeks later and send
    whoever reads the channel down the wrong path. Same contract digi_docs
    uses. Best-effort — never fails a run over a hint."""
    try:
        from automations.day_orchestrator import hub_publish
        hub_publish.write_failure_reason("leaders_call", reason or "")
    except Exception:      # noqa: BLE001
        pass


RECOVERABLE = ("fiber", "nds", "b2b")


def run_recovery(write: bool = False, only: Optional[str] = None) -> dict:
    """Refill ONLY the three relative-week sections from their week-pinned
    stand-ins, for a Monday that never ran. BOX / Costco / Revenue are not
    touched: their own URLs already pin the week, so whatever is on the tab for
    them is already right, and re-pulling them would be risk for no gain."""
    from automations.shared.tableau_patchright import tableau_session
    keys = (only,) if only else RECOVERABLE     # --campaign: just that section
    mon, sun = _target_week()
    print(f"RECOVERY for the week {mon.isoformat()} .. {sun.isoformat()} "
          f"({', '.join(CAMPAIGNS[k].section_title for k in keys)} only; "
          f"every other section is left exactly as it is).", flush=True)
    results: dict = {}
    with tableau_session(verbose=True) as page:
        for k in keys:
            camp = CAMPAIGNS[k]
            res = _recover_pull_parse(camp, page)
            results[camp.section_title] = res
            if isinstance(res, PullFailure):
                print(f"\nX {camp.section_title}: RECOVERY FAILED ({res.msg})",
                      flush=True)
                continue
            print(f"\n=== {camp.section_title} (recovered): {len(res)} >= "
                  f"{camp.threshold} ===", flush=True)
            for rep, owner, val in res:
                print(f"   {rep} | {owner} | {val:g}", flush=True)
    if write:
        sh, ws = _open_tab()
        print("\n--- writing the recovered sections ---", flush=True)
        for ln in write_report(ws, results, dry_run=False):
            print("  " + ln, flush=True)
    return results


# Section title -> regex matched against column A to locate each section's
# header row on the Leader's Call tab (label lookup, never hardcoded rows).
SECTION_MATCH = {
    "Fiber":           re.compile(r"\bfiber\b", re.I),
    "NDS":             re.compile(r"\bnds\b", re.I),
    "B2B":             re.compile(r"\bb2b\b", re.I),
    "JE":              re.compile(r"\bje\b", re.I),
    "BOX":             re.compile(r"\bbox\b", re.I),
    "Spectrum":        re.compile(r"\bspectrum\b", re.I),
    "Costco":          re.compile(r"costco", re.I),
    "Frontier":        re.compile(r"frontier", re.I),
    "Revenue over 2K": re.compile(r"revenue", re.I),
}


def _fmt_value(section_title: str, val) -> str:
    if "revenue" in section_title.lower():
        return f"${float(val):,.2f}"
    return str(int(val))


def _open_tab(tab: str = LEADERS_CALL_TAB):
    from automations.recruiting_report import fill as rfill
    client = rfill._client()
    sh = rfill.open_by_key(LEADERS_CALL_SHEET_ID, client)
    ws = rfill._retry(sh.worksheet, tab)
    return sh, ws


_PULL_FAILED_PREFIX = "⚠ PULL FAILED"


def _locate_sections(colA) -> list:
    """(section_title, row_index_0based) for each section header found in column A,
    in row order. A row that starts with the PULL-FAILED marker is NEVER treated as
    a header: that marker text echoes the campaign key (e.g. '(b2b: …)'), so
    SECTION_MATCH would otherwise re-match it as a second header for that section
    and shift every row lookup. One place so write_report / _results_from_tab /
    the self-heal detector all agree on where sections start."""
    found = []
    for i, a in enumerate(colA):
        cell = (a or "").strip()
        if cell.startswith(_PULL_FAILED_PREFIX):
            continue
        for title, rx in SECTION_MATCH.items():
            if rx.search(cell):
                found.append((title, i))
                break
    found.sort(key=lambda t: t[1])
    return found


def _section_has_data(grid, data_start: int, next_trow: int) -> bool:
    """Does this section's block already hold REAL rows (not the failure marker)?

    Rows are 1-based here to match write_report's data_start/next_trow. A block
    that is empty, or that only carries a '⚠ PULL FAILED' marker, has nothing
    worth protecting — a week-rolled hold there may as well write the marker."""
    for row in grid[data_start - 1:next_trow - 1]:
        cell = ((row[0] if row else "") or "").strip()
        if cell and not cell.startswith(_PULL_FAILED_PREFIX):
            return True
    return False


def write_report(ws, results: dict, dry_run: bool = True) -> list[str]:
    """Write each section's [(rep,owner,val)] into the Leader's Call tab.

    Locate each section by its column-A title (SECTION_MATCH); data lives in the
    rows between the section's column-header row (title+1) and the next section's
    title. Resize that block to the new row count (insert/delete) then overwrite
    A:C. Process sections BOTTOM-UP so inserts/deletes never shift the title rows
    of sections not yet written. Sections with no data (None) are left untouched.
    """
    from automations.recruiting_report import fill as rfill
    grid = rfill._retry(ws.get_all_values)
    colA = [(r[0] if r else "") for r in grid]
    # Ordered (section_title, title_row_1based) for sections present on the tab.
    found = [(t, i + 1) for t, i in _locate_sections(colA)]
    title_rows = {t: r for t, r in found}
    ordered = [t for t, _ in found]

    log = []
    for idx in range(len(found) - 1, -1, -1):       # bottom-up
        title, trow = found[idx]
        rows = results.get(title)
        if rows is None:
            log.append(f"[skip] {title}: no data (left as-is)")
            continue
        data_start = trow + 2                        # title, header, then data
        next_trow = found[idx + 1][1] if idx + 1 < len(found) else len(grid) + 1
        old_count = max(0, next_trow - data_start)
        if isinstance(rows, PullFailure):
            # WEEK ROLLED: the view moved on to the current week, so the target
            # week is unreachable from this URL and no re-run brings it back. If
            # the section already holds real rows, they are the RIGHT week (a
            # Monday fill) — flagging them would destroy the only copy over a
            # failure that isn't one. Hold instead. See PullFailure.
            if getattr(rows, "week_rolled", False) and _section_has_data(
                    grid, data_start, next_trow):
                log.append(f"[hold] {title}: view rolled to the current week — "
                           f"existing rows left untouched ({rows.msg[:60]})")
                continue
            # NEVER leave stale numbers for a failed pull: overwrite the section
            # with one visible failure marker so it's obvious it didn't update.
            body = [[f"⚠ PULL FAILED — not updated this week; re-run the report "
                     f"({rows.msg[:50]})", "", ""]]
            label = "FAIL"
        else:
            body = [[rep, owner, _fmt_value(title, val)] for rep, owner, val in rows]
            label = "ok"
        new_count = len(body)
        if dry_run:
            tag = " [FAILURE marker]" if label == "FAIL" else ""
            log.append(f"[dry/{label}] {title}: rows {old_count} -> {new_count} "
                       f"(write A{data_start}:C{data_start + new_count - 1}){tag}")
            continue
        diff = new_count - old_count
        if diff > 0:
            rfill._retry(ws.insert_rows, [[""] * 3] * diff, data_start)
        elif diff < 0:
            rfill._retry(ws.delete_rows, data_start, data_start - diff - 1)
        if new_count:
            rng = f"A{data_start}:C{data_start + new_count - 1}"
            rfill._retry(ws.update, rng, body, value_input_option="USER_ENTERED")
        log.append(f"[{label}] {title}: wrote {new_count} rows at A{data_start}")
    return log


def run_all(write: bool = False) -> dict:
    """Pull + parse every Tableau campaign in ONE session and print each
    section. With write=True, also write the results into the live Leader's
    Call tab (Frontier is left as-is unless its preflight upload was parsed).
    Returns {section_title: [(rep, owner, value)]}."""
    from automations.shared.tableau_patchright import tableau_session
    results: dict = {}
    with tableau_session(verbose=True) as page:
        for k in TABLEAU_ORDER:
            camp = CAMPAIGNS[k]
            res = _pull_parse(camp, page)         # retries flakes internally
            results[camp.section_title] = res
            if isinstance(res, PullFailure):
                print(f"\n✗ {camp.section_title}: FAILED after {PULL_ATTEMPTS} "
                      f"attempts ({res.msg}) — will be flagged, not left stale",
                      flush=True)
                continue
            print(f"\n=== {camp.section_title}: {len(res)} >= {camp.threshold} ===",
                  flush=True)
            for rep, owner, val in res:
                v = f"${val:,.0f}" if camp.threshold >= 100 else f"{val:g}"
                print(f"   {rep} | {owner} | {v}", flush=True)
    # Frontier removed from the recognition (Maud 2026-06-29). The section is no
    # longer pulled or written; the frontier.py / frontier_email.py modules and
    # the read-only Gmail token are now dormant.

    # Spectrum (Charter, via Credico) — NOT a Tableau campaign. Its per-rep apps
    # live on Raf's Alphalete Sales Board, read by leaders_call.spectrum (the same
    # source the deck's Spectrum slide already uses); owner is always Rafael
    # Hidalgo, threshold 8. Added to the SHEET 2026-12-28 (Maud). Fail-soft: a
    # board miss leaves the section untouched (key absent → write_report skips it)
    # rather than writing a scary PULL-FAILED marker — Spectrum runs ~2 days
    # behind, so a Monday read can legitimately be thin, never a hard failure.
    try:
        from automations.leaders_call.spectrum import spectrum_week, THRESHOLD as _SP_T
        _sp_sun = _target_week()[1]
        _sw = spectrum_week(_sp_sun)
        results["Spectrum"] = _sw.rows
        print(f"\n=== Spectrum: {len(_sw.rows)} >= {_SP_T} "
              f"(WE {_sp_sun}, {_sw.total} apps total) ===", flush=True)
        for rep, owner, val in _sw.rows:
            print(f"   {rep} | {owner} | {val:g}", flush=True)
    except Exception as e:                            # noqa: BLE001 — fail-soft, say so
        print(f"\n⚠ Spectrum skipped (Sales Board read failed): {e} — section "
              "left as-is", flush=True)

    if write:
        sh, ws = _open_tab()
        print("\n--- writing Leader's Call tab ---", flush=True)
        for ln in write_report(ws, results, dry_run=False):
            print("  " + ln, flush=True)
    return results


def _failed_sections(results: dict) -> list:
    """Section titles whose Tableau pull failed (PullFailure sentinel) — used to
    set a non-zero exit so the Hub flags the run instead of reporting success."""
    return [t for t, v in results.items() if isinstance(v, PullFailure)]


# Who the finished PDF goes to on Slack (as Lucy) after a clean run — the
# Leader's Call group: Maud + Carlos + Rafael (ids avoid needing users:read on
# Lucy's token). Override with LEADERS_CALL_PDF_SLACK_USERS (comma-separated
# ids/emails/names). Sent as ONE group DM if Lucy has mpim:write, else as
# individual DMs (slack_metrics_post.dm_users_with_file falls back automatically).
import os as _os
PDF_SLACK_RECIPIENTS = [
    u.strip() for u in _os.environ.get(
        "LEADERS_CALL_PDF_SLACK_USERS",
        "U045USN7NCD,U046G04P5LG,U045Z8N0ZQC,U04G5HJBGFN").split(",") if u.strip()
]  # Maud Miller, Carlos Hidalgo, Rafael Hidalgo, Megan Hidalgo (added 2026-07-21)


_NOTE_SYS = (
    "You tidy short recognition notes for a sales team's weekly slide. Rewrite the note "
    "so it is clear, concise, and grammatically correct: fix spelling, grammar, and "
    "spacing, and drop shouting punctuation. Do NOT add any fact that isn't in the "
    "original. Use gender-neutral phrasing (they/their) — never guess someone's gender. "
    "Keep it to one short sentence. Reply with ONLY the cleaned note, no quotes.")
_NOTE_MODEL = "claude-haiku-4-5-20251001"


def _light_clean(raw: str) -> str:
    s = re.sub(r"\s+", " ", (raw or "").strip())
    s = re.sub(r"([!?.])\1{1,}", r"\1", s)
    if s:
        s = s[0].upper() + s[1:]
        if s[-1] not in ".!?":
            s += "."
    return s


def _polish_note(raw: str) -> str:
    """AI-tidy an ICD's extra-recognition note (grammar/wording only — never invents).
    Falls back to a light rule-based clean if the key/SDK is unavailable."""
    raw = (raw or "").strip()
    if not raw:
        return ""
    try:
        from automations.brand_audit import credentials
        import anthropic
        client = credentials.anthropic_client()
        resp = client.messages.create(model=_NOTE_MODEL, max_tokens=120, system=_NOTE_SYS,
                                       messages=[{"role": "user", "content": raw}])
        out = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "").strip()
        return out or _light_clean(raw)
    except Exception as e:  # noqa: BLE001 — never fail the deck over note polish
        print(f"[promotions] note polish fell back ({type(e).__name__}) for {raw[:40]!r}",
              flush=True)
        return _light_clean(raw)


# Tier ranking for promotion ordering — canonical labels, ascending prestige.
# normalize_level() maps the messy sheet text ('LVL 1', 'level 2', 'Mastermind')
# to one of these; anything unknown ranks 99 and sinks to the end.
_PROMO_TIER_RANK = {"Level 1": 1, "Level 2": 2, "Level 3": 3,
                    "Mastermind": 4, "Partner": 5, "Ownership": 6}


def _promo_rank(promo: tuple) -> int:
    from automations.leaders_call.build_pdf import normalize_level
    lab, _ = normalize_level(promo[3])
    return _PROMO_TIER_RANK.get(lab, 99)      # unknown tiers sink to the end


def _fetch_promotions() -> list:
    """This week's promotions from Maud's recognition sheet tab: (rep, trainer, owner,
    level, cleaned note). Best-effort — returns [] on any error so the deck still builds."""
    try:
        from automations.leaders_call.recognition_tab import (RECOGNITION_SHEET_ID,
                                                              week_tab_name)
        from automations.recruiting_report import fill as rfill
        client = rfill._client()
        sh = rfill.open_by_key(RECOGNITION_SHEET_ID, client)
        name = week_tab_name()
        titles = [w.title for w in rfill._retry(sh.worksheets)]
        if name not in titles:
            print(f"[promotions] tab {name!r} not found — no promotions this run", flush=True)
            return []
        ws = rfill._retry(sh.worksheet, name)
        vals = rfill._retry(ws.get_values, "A3:E300")
        promos = []
        for r in vals[1:]:                              # skip the header row (row 3)
            rep = (r[0] if len(r) > 0 else "").strip()
            level = (r[3] if len(r) > 3 else "").strip()
            if not rep or not level:
                continue
            trainer = (r[1] if len(r) > 1 else "").strip()
            owner = (r[2] if len(r) > 2 else "").strip()
            note = (r[4] if len(r) > 4 else "").strip()
            promos.append((rep, trainer, owner, level, _polish_note(note)))
        # Sheet-row order interleaves the tiers (L1, L2, L3, L1…), which reads as
        # "sorted weird" on the slide. Group by tier ascending — Level 1 first, then
        # up (…Mastermind → Partner → Ownership); stable within a tier so same-level
        # reps keep their sheet order. Unknown tiers sink to the end.
        promos.sort(key=_promo_rank)
        print(f"[promotions] {len(promos)} promotion(s) from {name!r}", flush=True)
        return promos
    except Exception as e:  # noqa: BLE001
        print(f"[promotions] fetch failed ({type(e).__name__}: {str(e)[:120]}) — skipping",
              flush=True)
        return []


def _build_recognition_pdf(results: dict) -> None:
    """Generate the Alphalete Leader's Call PDF from a CLEAN run's results and
    DM it to the PDF_SLACK_RECIPIENTS group on Slack (as Lucy). Only called when
    no section failed (see main). PDF or Slack errors are logged but do NOT fail
    the run — the sheet is already correctly written."""
    _, sun = _target_week()
    try:
        from automations.leaders_call import build_pdf as pdf
        out = OUTPUT_DIR / f"alphalete_leaders_call_{sun.isoformat()}.pdf"
        promos = _fetch_promotions()
        pdf.build_pdf(results, out, pdf.qualifiers_from_campaigns(), promotions=promos)
        print(f"📄 Leader's Call PDF generated: {out}", flush=True)
    except Exception as e:
        print(f"⚠ PDF generation failed ({type(e).__name__}: {str(e)[:140]}) — "
              "the sheet is written; PDF can be re-built separately.", flush=True)
        return
    try:
        from automations.shared import slack_metrics_post as slack
        res = slack.dm_users_with_file(
            out, users=PDF_SLACK_RECIPIENTS, file_name=out.name,
            # Use the provisioned 'Lucy Reporting' USER token (slack-user-token,
            # the same one the metrics posts use) — the separate bot-app token
            # (SLACK_BOT_TOKEN) was never created, so as_bot=True fails on the mini.
            as_bot=False,
            comment=f"📣 Alphalete Leader's Call — recognition for the week ending "
                    f"{sun.month}/{sun.day}.")
        print(f"📨 PDF delivered to {len(PDF_SLACK_RECIPIENTS)} recipient(s) on Slack "
              f"(mode={res.get('mode')}, ok={res.get('ok')})", flush=True)
        # Mark the "Leader's Call - Weekly Recognition" Hub card GREEN once the PDF
        # actually went out (Megan 2026-07-21). This runs on its own Mon 2pm launchd
        # job, not the 4am batch, so nothing else marks the card — gate on the send
        # succeeding so a failed DM never shows green. Best-effort: never fail the
        # run over a Hub write.
        if res.get("ok"):
            try:
                from automations.day_orchestrator import hub_publish
                # clear_failure=False: this is the 2pm PHASE. The deck the card
                # exists to send goes to #top-leaders-alphalete-org and
                # #alphalete-gp-sales in the 7:30pm --finalize pass, and only
                # that pass may close an alert thread. On 2026-09-08 a phase-1
                # publish put "RESOLVED. It just ran clean." in
                # #claudecorrections on a Monday when no deck reached either
                # channel (Megan 2026-09-09). hub_publish._phase_complete holds
                # the same line off daily_runs; saying it here too costs no Hub
                # read and keeps the rule visible where the phase is.
                hub_publish.publish_done("leaders_call",
                                         "Leader's Call - Weekly Recognition",
                                         status="success", clear_failure=False)
            except Exception:
                pass
    except Exception as e:
        print(f"⚠ Slack delivery to the Leader's Call group failed "
              f"({type(e).__name__}: {str(e)[:140]}) — the PDF is saved at {out}.",
              flush=True)


# The 7:30pm final pass posts the finished deck to these Slack channels AS Lucy
# (Megan 2026-07-21: top-leaders + gp-sales, replacing the old group DM). Lucy must
# be a MEMBER of each channel to upload the file.
FINAL_CHANNELS = [
    ("top-leaders-alphalete-org", "C067TTGFEFR"),
    ("alphalete-gp-sales",        "C07J46MQNUX"),
]
# The message posted above the deck (the "flyer") — call-to-join (Megan 2026-07-21).
# 9:00, not 8:45 (Carlos 2026-11-02; Raf opens it at 9 every Monday).
CALL_TIME = "9:00"
ZOOM_URL = "https://us02web.zoom.us/j/7567334591"


def _deck_landed(client, cid: str, filename: str, *, tries: int = 3,
                 delay: float = 2.0):
    """Is the deck actually a message in that channel? True / False / None.

    Same shape and the same reasoning as
    slack_metrics_post.file_landed_in_thread: Slack creates the message
    asynchronously after the bytes are up, so this polls rather than asking
    once, and a channel we cannot read answers None — "I am not allowed to
    look" must never be reported as "it wasn't sent"."""
    import datetime as _dt
    import time as _time
    oldest = str(int(_dt.datetime.combine(_dt.date.today(),
                                          _dt.time.min).timestamp()))
    could_read = False
    for attempt in range(tries):
        try:
            resp = client.conversations_history(channel=cid, oldest=oldest,
                                                limit=50)
            could_read = True
            for m in resp.get("messages") or []:
                if any(str(f.get("name") or "") == filename
                       for f in (m.get("files") or [])):
                    return True
        except Exception:  # noqa: BLE001
            pass
        if attempt < tries - 1:
            _time.sleep(delay)
    return False if could_read else None


def _post_pdf_to_channels(pdf_path, week_end, dry_run: bool = False) -> list:
    from pathlib import Path as _P
    name = _P(pdf_path).name
    comment = (f"🐺 Alphalete Leader's Call — Weekly Recognition\n"
               f"Join the Leader's Call at {CALL_TIME} tonight!  {ZOOM_URL}")
    out = []
    for chan, cid in FINAL_CHANNELS:
        if dry_run:
            print(f"  [dry-run] WOULD post {name} to #{chan} ({cid}) as Lucy", flush=True)
            out.append({"channel": chan, "dry_run": True})
            continue
        try:
            from automations.shared import slack_metrics_post as smp
            client = smp._client()
            resp = client.files_upload_v2(channel=cid, file=str(pdf_path),
                                          filename=name, initial_comment=comment)
            ok = bool(resp.get("ok"))
            # `ok` means Slack ACCEPTED the upload. It is not the deck being in
            # the channel: on 2026-09-04 files_upload_v2 returned ok WITH a file
            # id for a churn board that never materialised as a message
            # (slack_metrics_post.file_landed_in_thread). This card's whole job
            # is the deck being in front of people, so read it back. None =
            # couldn't tell (no history scope) — never read as a miss.
            landed = _deck_landed(client, cid, name)
            if landed is False:
                ok = False
            print("  #{}: {}".format(
                chan, "posted ✓" if ok else
                ("upload accepted but the deck is NOT in the channel"
                 if landed is False else "ok=false")), flush=True)
            out.append({"channel": chan, "ok": ok, "landed": landed})
        except Exception as e:  # noqa: BLE001
            print(f"  #{chan}: FAILED — {type(e).__name__}: {str(e)[:140]}", flush=True)
            out.append({"channel": chan, "ok": False, "error": str(e)})
    return out


def _failed_sections_from_tab(ws) -> list:
    """Section titles on the Leader's Call tab still carrying a '⚠ PULL FAILED'
    marker — the 2pm pull couldn't fill them (usually a transient Tableau glitch).
    The 7:30pm finalize re-pulls just these before it builds the deck."""
    from automations.recruiting_report import fill as rfill
    grid = rfill._retry(ws.get_all_values)
    colA = [(r[0] if r else "") for r in grid]
    found = _locate_sections(colA)
    failed = []
    for k, (title, r) in enumerate(found):
        nxt = found[k + 1][1] if k + 1 < len(found) else len(grid)
        for row in grid[r + 1:nxt]:
            if (row[0] if row else "").strip().startswith(_PULL_FAILED_PREFIX):
                failed.append(title)
                break
    return failed


def _heal_failed_sections(dry_run: bool = False) -> list:
    """Re-pull any section the 2pm run left with a PULL-FAILED marker and write the
    ones that now come back clean, so a mid-afternoon Tableau blip self-heals before
    the 7:30pm deck (Megan 2026-08-04: B2B dropped off the deck when a transient
    owner-level glitch failed the 2pm pull and nothing re-pulled it by evening).

    SAFETY: only runs on the recognition Monday itself (today == target Sunday + 1).
    B2B/Costco are relative 'This Week' views with no date columns, so _pull_parse
    can't week-guard them — but on the recognition Monday 'This Week' still equals
    the just-completed week (it rolls Tuesday). Off that day, skip the re-pull rather
    than risk writing rolled-week numbers. Date-bearing/pinned views (Fiber/NDS/
    BOX/JE) stay week-guarded by _pull_parse regardless."""
    import datetime as dt
    _, ws = _open_tab()
    failed = _failed_sections_from_tab(ws)
    if not failed:
        return []
    _, sun = _target_week()
    if dt.date.today() != sun + dt.timedelta(days=1):
        return [f"⟳ self-heal: {', '.join(failed)} still marked failed, but today "
                f"isn't the recognition Monday for week ending {sun.isoformat()} — "
                "skipping re-pull (would risk rolled-week data)."]
    by_title = {c.section_title: c for c in CAMPAIGNS.values()}
    camps = [by_title[t] for t in failed if t in by_title]
    skipped = [t for t in failed if t not in by_title]
    log = [f"⟳ self-heal: re-pulling {len(camps)} failed section(s): "
           f"{', '.join(c.section_title for c in camps) or '(none pullable)'}"]
    for t in skipped:
        log.append(f"  · {t}: no Tableau campaign to re-pull — left as-is")
    if not camps:
        return log
    if dry_run:
        log.append("  (dry-run: not re-pulling / writing)")
        return log
    from automations.shared.tableau_patchright import tableau_session
    healed = {}
    with tableau_session(verbose=True) as page:
        for camp in camps:
            res = _pull_parse(camp, page)
            if isinstance(res, PullFailure):
                log.append(f"  ✗ {camp.section_title}: still failing "
                           f"({res.msg[:60]}) — marker kept")
                continue
            healed[camp.section_title] = res
            log.append(f"  ✓ {camp.section_title}: re-pulled {len(res)} rows")
    if healed:
        write_report(ws, healed, dry_run=False)
        log.append(f"  wrote {', '.join(healed)} back into the tab")
    return log


def _finalize(dry_run: bool = False) -> int:
    """The 7:30pm final pass: re-pull any section the 2pm run left failed (self-heal
    a transient Tableau blip), then rebuild the deck from the tab + the now-complete
    promotions and post the PDF to the leadership Slack channels."""
    from automations.leaders_call import build_pdf as pdf
    for line in _heal_failed_sections(dry_run=dry_run):
        print(line, flush=True)
    results = _results_from_tab()
    n = sum(len(v) for v in results.values())
    sun = _target_week()[1]
    out = OUTPUT_DIR / f"alphalete_leaders_call_{sun.isoformat()}.pdf"
    promos = _fetch_promotions()
    pdf.build_pdf(results, out, pdf.qualifiers_from_campaigns(), promotions=promos)
    print(f"📄 Final deck built ({n} rows, {len(promos)} promotions): {out}", flush=True)
    posts = _post_pdf_to_channels(out, sun, dry_run=dry_run)
    if not dry_run and any(p.get("ok") for p in posts):
        try:
            from automations.day_orchestrator import hub_publish
            hub_publish.publish_done("leaders_call", "Leader's Call - Weekly Recognition",
                                     status="success")
        except Exception:
            pass
    failed = [p["channel"] for p in posts if not p.get("ok") and not p.get("dry_run")]
    if failed:
        print(f"❌ Channel post failed: {', '.join(failed)} — is Lucy a member?", flush=True)
        return 1
    return 0


def _find_deck_ts(client, cid: str, today: dt.date):
    """Find today's Leader's Call deck post in channel `cid` — Lucy's top-level
    post whose comment carries the recognition header — so a re-post can land as a
    REPLY in that SAME thread. Returns the ts, or None if it isn't found (caller
    then posts fresh). Same 'search, don't store' approach as
    slack_metrics_post.find_metrics_thread_ts."""
    oldest = dt.datetime.combine(today, dt.time.min).timestamp()
    try:
        resp = client.conversations_history(channel=cid, oldest=str(oldest), limit=100)
    except Exception as e:  # noqa: BLE001
        print(f"  (thread lookup failed for {cid}: {type(e).__name__}) — posting fresh",
              flush=True)
        return None
    for msg in resp.get("messages", []):
        if "Leader's Call — Weekly Recognition" in (msg.get("text") or ""):
            return msg.get("thread_ts") or msg.get("ts")
    return None


def _repost(dry_run: bool = False, note: str = "") -> int:
    """Quick re-post for last-minute promos: pull the LATEST promotions from Maud's
    recognition sheet, rebuild the deck from the already-written tab (no Tableau
    pull), and post the updated PDF as a REPLY in today's existing Leader's Call
    thread — so a late promo lands in place instead of a new top-level post and
    the back-and-forth that caused (Megan 2026-07-28). Falls back to a fresh post
    in any channel whose original post can't be found."""
    from automations.leaders_call import build_pdf as pdf
    results = _results_from_tab()
    n = sum(len(v) for v in results.values())
    sun = _target_week()[1]
    out = OUTPUT_DIR / f"alphalete_leaders_call_{sun.isoformat()}.pdf"
    promos = _fetch_promotions()
    pdf.build_pdf(results, out, pdf.qualifiers_from_campaigns(), promotions=promos)
    print(f"📄 Updated deck rebuilt ({n} rows, {len(promos)} promotions): {out.name}",
          flush=True)
    name = out.name
    comment = "🔄 Updated Leader's Call deck — " + (
        note.strip() or "added the latest recognition promotions.")
    today = dt.date.today()
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    any_ok = False
    for chan, cid in FINAL_CHANNELS:
        if dry_run:
            print(f"  [dry-run] WOULD re-post {name} into #{chan}'s existing deck thread",
                  flush=True)
            any_ok = True
            continue
        ts = _find_deck_ts(client, cid, today)
        try:
            kw = {"channel": cid, "file": str(out), "filename": name,
                  "initial_comment": comment}
            if ts:
                kw["thread_ts"] = ts
            resp = client.files_upload_v2(**kw)
            ok = bool(resp.get("ok"))
            where = "in the existing thread" if ts else "as a NEW post (no thread found)"
            print(f"  #{chan}: {('re-posted ✓ ' + where) if ok else 'ok=false'}",
                  flush=True)
            any_ok = any_ok or ok
        except Exception as e:  # noqa: BLE001
            print(f"  #{chan}: FAILED — {type(e).__name__}: {str(e)[:140]}", flush=True)
    if not any_ok:
        print("❌ Re-post failed on every channel — check the log above.", flush=True)
        return 1
    return 0


def _results_from_tab() -> dict:
    """Read the live Leader's Call tab into {section_title: [(rep, owner, value)]} —
    the inverse of write_report. Lets --pdf-only rebuild the deck from already-written
    data (no Tableau pull, no DM), e.g. to self-test the PDF build on the mini."""
    from automations.recruiting_report import fill as rfill
    _, ws = _open_tab()
    grid = rfill._retry(ws.get_all_values)
    colA = [(r[0] if r else "") for r in grid]
    found = _locate_sections(colA)
    results = {}
    for k, (title, r) in enumerate(found):
        nxt = found[k + 1][1] if k + 1 < len(found) else len(grid)
        rows = []
        for row in grid[r + 2:nxt]:
            rep = (row[0] if row else "").strip()
            if not rep:
                continue
            owner = (row[1] if len(row) > 1 else "").strip()
            raw = (row[2] if len(row) > 2 else "").replace("$", "").replace(",", "").strip()
            try:
                val = float(raw)
            except ValueError:
                continue
            rows.append((rep, owner, val))
        results[title] = rows
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--campaign", help="one of: " + ", ".join(CAMPAIGNS))
    ap.add_argument("--inspect", action="store_true")
    ap.add_argument("--inspect-all", action="store_true")
    ap.add_argument("--dump-timeframe", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--write", action="store_true",
                    help="write results into the live Leader's Call tab")
    ap.add_argument("--pdf-only", action="store_true",
                    help="rebuild the recognition PDF from the current tab data "
                         "(no Tableau pull, no DM) — a self-test / offline rebuild.")
    ap.add_argument("--no-pdf", action="store_true",
                    help="with --write: pull + write the tab only (no PDF/send); the "
                         "PDF + channel post is deferred to the 7:30pm --finalize pass.")
    ap.add_argument("--finalize", action="store_true",
                    help="the 7:30pm pass — rebuild the deck from the tab + final "
                         "promotions and POST it to the leadership Slack channels. "
                         "Add --dry-run to build + preview without posting.")
    ap.add_argument("--repost", action="store_true",
                    help="pull the latest promotions, rebuild the deck, and re-post "
                         "the updated PDF as a reply in today's existing Leader's "
                         "Call thread (for last-minute promos). Add --dry-run to "
                         "preview without posting.")
    ap.add_argument("--note", default="",
                    help="with --repost: what changed, in place of the default "
                         "'added the latest recognition promotions.'")
    ap.add_argument("--recover", action="store_true",
                    help="OFF-DAY RECOVERY: refill ONLY Fiber / NDS / B2B from "
                         "their week-PINNED stand-ins, for a Monday that never "
                         "ran. BOX / Costco / Revenue are left untouched. Use "
                         "with --dry-run first, then --write.")
    ap.add_argument("--min", type=float, metavar="N", dest="min_value",
                    help="VERIFICATION ONLY: override every campaign's apps/$ "
                         "threshold. The point is comparing a --recover pull "
                         "against the LIVE view for the CURRENT week, where a "
                         "day or two of data never reaches the real threshold; "
                         "with the same --min both sides list the same reps and "
                         "any disagreement is a parser difference, not a filter.")
    ap.add_argument("--inspect-recovery", action="store_true",
                    help="READ-ONLY: with --campaign, download that campaign's "
                         "RECOVERY source and print the header row plus a few "
                         "data rows, so a parser is written against the real "
                         "shape instead of a guess. Writes nothing.")
    ap.add_argument("--probe-week-param", action="store_true",
                    help="READ-ONLY: with --campaign, try each candidate week "
                         "filter name against that view and report which one "
                         "actually pins it. Writes nothing.")
    ap.add_argument("--week", metavar="YYYY-MM-DD",
                    help="target a specific week-ending SUNDAY instead of the "
                         "one that just ended. Only meaningful with --recover "
                         "(the live views can't reach an old week at all); the "
                         "point is verifying a recovery against a week whose "
                         "deck already went out.")
    args = ap.parse_args()

    if args.min_value is not None:
        if args.write and not args.dry_run:
            print("--min is a verification aid; it refuses to run with --write.")
            return 2
        for _c in CAMPAIGNS.values():
            _c.threshold = args.min_value
        print(f"(--min {args.min_value:g}: every section's threshold overridden "
              f"for this run only)", flush=True)

    if args.week:
        import datetime as dt
        global _WEEK_END_OVERRIDE
        try:
            _WEEK_END_OVERRIDE = dt.date.fromisoformat(args.week)
        except ValueError:
            print(f"--week must be an ISO date (YYYY-MM-DD), got {args.week!r}")
            return 2
        if _WEEK_END_OVERRIDE.weekday() != 6:
            print(f"--week must be a SUNDAY (the week ENDING date); "
                  f"{args.week} is a {_WEEK_END_OVERRIDE.strftime('%A')}.")
            return 2
        if not (args.recover or args.probe_week_param):
            print("--week only applies to --recover: every other path reads a "
                  "relative 'This Week' view that cannot reach an old week.")
            return 2

    if args.inspect_recovery:
        if not args.campaign or args.campaign not in RECOVERY:
            print("--inspect-recovery needs --campaign one of: "
                  + ", ".join(RECOVERY))
            return 2
        return _inspect_recovery(CAMPAIGNS[args.campaign])

    if args.probe_week_param:
        if not args.campaign:
            print("--probe-week-param needs --campaign")
            return 2
        return _probe_week_param(CAMPAIGNS[args.campaign])

    if args.recover:
        if args.campaign and args.campaign not in RECOVERABLE:
            print("--recover --campaign must be one of: " + ", ".join(RECOVERABLE))
            return 2
        mon, sun = _target_week()
        results = run_recovery(write=args.write and not args.dry_run,
                               only=args.campaign)
        failed = _failed_sections(results)
        if failed:
            print(f"\nX recovery failed for: {', '.join(failed)} "
                  f"(week {mon.isoformat()}..{sun.isoformat()}).", flush=True)
            return 1
        if args.dry_run or not args.write:
            print("\n(dry run: nothing written. Re-run with --write to fill the "
                  "three sections.)", flush=True)
        else:
            _set_why("")        # the week is recovered; the old reason is gone
            print("\nOK recovered sections written. Build + post the deck with "
                  "--finalize (add --dry-run to preview it first).", flush=True)
        return 0

    if args.repost:
        return _repost(dry_run=args.dry_run, note=args.note)
    if args.finalize:
        return _finalize(dry_run=args.dry_run)
    if args.pdf_only:
        from automations.leaders_call import build_pdf as pdf
        results = _results_from_tab()
        n = sum(len(v) for v in results.values())
        sun = _target_week()[1]
        out = OUTPUT_DIR / f"alphalete_leaders_call_{sun.isoformat()}.pdf"
        promos = _fetch_promotions()
        pdf.build_pdf(results, out, pdf.qualifiers_from_campaigns(), promotions=promos)
        print(f"📄 PDF rebuilt from the tab ({n} rows across {len(results)} sections, "
              f"{len(promos)} promotions) — no Tableau pull, no DM: {out}", flush=True)
        return 0

    if args.campaign and args.campaign not in CAMPAIGNS:
        print(f"unknown campaign {args.campaign!r}")
        return 2
    if args.inspect_all:
        _inspect_all([k for k in CAMPAIGNS])
        return 0
    if args.dump_timeframe:
        _dump_timeframe(CAMPAIGNS[args.campaign])
        return 0
    if args.inspect:
        _inspect(CAMPAIGNS[args.campaign])
        return 0
    if args.dry_run and args.campaign:
        _dry_one(CAMPAIGNS[args.campaign])
        return 0
    if args.dry_run:
        results = run_all(write=False)
        return 1 if _failed_sections(results) else 0
    if args.write:
        results = run_all(write=True)
        failed = _failed_sections(results)
        if failed:
            rolled = [t for t in failed
                      if getattr(results[t], "week_rolled", False)]
            print(f"\n❌ {len(failed)} section(s) failed to pull: "
                  f"{', '.join(failed)}.", flush=True)
            if rolled:
                # The one failure a re-run cannot fix — say so in the log AND in
                # the Slack alert, so nobody spends the morning re-running it.
                mon, sun = _target_week()
                why = (f"the {', '.join(rolled)} view(s) have rolled past the "
                       f"target week {mon.isoformat()}..{sun.isoformat()} — only "
                       "a MONDAY run reaches it; re-running will not help")
                print(f"   ⏸ {why}.", flush=True)
                _set_why(why)
            if [t for t in failed if t not in rolled]:
                print("   Re-run the report to refresh them.", flush=True)
            print("   ⏸ Recognition PDF NOT generated — it only builds when every "
                  "section pulled cleanly.", flush=True)
            return 1
        _set_why("")            # clean run: no reason outlives its failure
        print("\n✅ All sections pulled and written for this week.", flush=True)
        if args.no_pdf:
            print("   (--no-pdf: tab written; the PDF + channel post runs in the "
                  "7:30pm finalize pass.)", flush=True)
            # Publish the 2pm phase so the Hub card climbs to 1/2 (amber) after the
            # clean tab fill; the 7:30pm --finalize deck post publishes the 2nd
            # pass and greens it (2/2). Best-effort — never fail the run over a
            # Hub write. Only reached past the failed-section gate above, so this
            # only fires on a clean pull.
            try:
                from automations.day_orchestrator import hub_publish
                # clear_failure=False — same reason as the PDF path above: the
                # tab is written, nothing has been SENT. --finalize closes.
                hub_publish.publish_done("leaders_call",
                                         "Leader's Call - Weekly Recognition",
                                         status="success", clear_failure=False)
            except Exception:
                pass
            return 0
        # GATE: only build the Leader's Call PDF on a fully-clean pull (Maud
        # 2026-06-29). Nothing failed here, so generate it from the same results.
        _build_recognition_pdf(results)
        return 0

    print("Use --dry-run to preview, or --write to fill the live Leader's Call "
          "tab. (Run on a Monday so the views' 'This Week' = the completed week.)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
