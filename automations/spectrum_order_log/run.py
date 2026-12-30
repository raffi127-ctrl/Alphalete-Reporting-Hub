"""Spectrum Order Log (Raf) -> .xlsx in today's Metrics thread.

Maud 2026-11-24: "would you be able to create an order log for Spectrum
please? There is a Charter workbook on Tableau now!" Eve 2026-11-25: works
like the AT&T Order Log — same channel (#alphalete-sales), inside the day's
"Metrics for:" thread — but a SAMPLE goes to Eve first.

WHERE THE DATA COMES FROM
  Tableau (sci) -> Charter D2D Sales Metrics -> Order Log dashboard ->
  worksheet "Order Log Raw" (one row per line). Downloads are OFF on that
  dashboard (csv/crosstab give only 'Last Update', View Data is blocked,
  EXPORT OPTIONS does nothing) and Tableau is SCI's, so nobody here can turn
  them on. The table is drawn by the browser, though, so its rows arrive in
  the page's own bootstrapSession reply: probe._tables_from_bootstrap reads
  them from there — full values, every row.

    python -m automations.spectrum_order_log.run              # dry run: build, post nothing
    python -m automations.spectrum_order_log.run --sample     # DM the same thread to Eve only
    python -m automations.spectrum_order_log.run --sample-raf --reps 4   # group DM Raf + Eve, 4 varied reps
    python -m automations.spectrum_order_log.run --post       # #alphalete-sales post: name index + one reply per rep
    python -m automations.spectrum_order_log.run --find <account #> "<customer>"   # READ-ONLY: print matching lines

Runs on a Lucy with Raf's Tableau (rhidalgo): Lucy 1, 3 or 4.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001 — py3.9 / non-tty
    pass

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "output" / "spectrum_order_log"

SHEET = "Order Log Raw"
EVE_SLACK_ID = "U088E2KJEV8"   # resources/owner-slack-ids.md
RAF_SLACK_ID = "U045Z8N0ZQC"   # resources/owner-slack-ids.md
MAUD_SLACK_ID = "U045USN7NCD"  # resources/owner-slack-ids.md

# Eve 12/03/2026 paused posting until Raf OK'd the install-week layout.
# Raf OK'd the re-sent sample 12/06 ("This looks good") -> posting is back on.
# Set True again to pause --post (incl. the daily Metrics step); samples still work.
HOLD_POST = False
# Tabs by WHEN the line gets paid (SCI call 12/21, paid.py). In the daily post
# since 12/30/2026 (Megan + Eve: release it, adjust if anyone asks).
# False = --post goes back to the install-week tabs.
PAY_SECTIONS_LIVE = True
METRICS_CHANNEL = "C068PH3RFSM"   # #alphalete-sales (same as the AT&T log)
NON_REP_TABS = {"Order Log", "By Rep"}

# (Tableau field, header in the .xlsx) — order mirrors the AT&T Order Log:
# who, when, customer, what, status, then the pay drivers.
COLUMNS = [
    ("Rep Name", "Rep"),
    ("Sale Date", "Sale Date"),
    ("Customer Name", "Customer Name"),
    ("CustomerCityName", "City"),
    ("Customer Zip Code", "Zip"),
    ("Account Num", "Account Number"),
    ("App ID", "Order #"),
    ("Sup Category Code", "Product Type"),
    ("Product Name", "Package"),
    ("Sup Status Code", "Status"),
    ("Install Date", "Install Date"),
    ("Cancel Date", "Cancel Date"),
    ("PIA $", "PIA $"),
    ("Gig+ Ind", "Gig+"),
    ("Auto Bill Pay", "Auto Bill Pay"),
    ("Usage Ind", "Usage"),
    ("Sale Week", "Sale Week"),
]

# SCI renames Tableau fields now and then. A known new name for the same
# column is read in its place instead of killing the run. 12/02/2026: 'Gig+ Ind'
# (true/false) became 'Gig+ Type' -- the Spectrum log dropped out of the
# morning Metrics thread over it.
COLUMN_ALIASES = {"Gig+ Ind": ("Gig+ Type",)}

# SCI added these on 12/03/2026 (Raf: "The install date should be added").
# Missing in an older load = blank cells, never a failed run.
OPTIONAL_FIELDS = {"Install Date", "Cancel Date"}
EMPTY_VALUES = {"", "null", "none", "%null%"}

# Same colors as the AT&T log (uploaded.order_log.STATUS_COLORS).
STATUS_FILL = {"installed": "57BB8A", "pending": "FFD666", "canceled": "E67C73",
               "cancelled": "E67C73", "pending usage": "FFD666", "submitted": "FFD666",
               "disconnect": "E67C73"}
STATUS_TEXT = {"canceled": "CC0000", "cancelled": "CC0000", "disconnect": "CC0000"}
STATUS_ORDER = {"pending": 0, "installed": 1, "canceled": 2, "cancelled": 2}


# ------------------------------------------------------------------ pull
def _print_filters(obj, depth: int = 0) -> None:
    """'FILTER: <field> = <selected values>' for every quick filter the
    bootstrap carries, so a filter left on (e.g. only Internet) shows up in
    the log instead of silently cutting rows."""
    if depth > 40:
        return
    if isinstance(obj, dict):
        dom = obj.get("domainTables")
        if isinstance(dom, list) and dom:
            name = obj.get("fn") or obj.get("fieldCaption") or obj.get("caption") or "?"
            sel = [str(d.get("label")) for d in dom
                   if isinstance(d, dict) and d.get("isSelected")]
            print(f"FILTER: {name} = {sel[:12]} ({len(sel)}/{len(dom)} selected)",
                  flush=True)
        for v in obj.values():
            _print_filters(v, depth + 1)
    elif isinstance(obj, list):
        for v in obj:
            _print_filters(v, depth + 1)


# Window: from the START OF THE SPECTRUM PROGRAM through YESTERDAY, by sale
# date. Was AT&T's "same day last month -> yesterday" (Eve 2026-11-25); Raf
# 2026-12-03 (payroll): "show all activations from the beginning of the
# program". First Sale Week with lines = 11/21 (11/14 came back empty), so the
# start sits on the Sunday of the 11/14 week to be safe. The per-week fallback
# in pull() keeps working as the list of weeks grows.
PROGRAM_START = dt.date(2026, 11, 8)
# The dashboard opens on
# the current Sale Week only; a URL filter widens it. Sale Week = the Saturday
# that closes a Sun-Sat week, and ONLY yyyy-mm-dd works in the URL (probe
# --weeks: m/d/yyyy and mm/dd/yyyy came back with this week only).
def window(today: dt.date) -> "tuple[dt.date, dt.date]":
    """(first, last) sale date kept — program start -> yesterday."""
    return PROGRAM_START, today - dt.timedelta(days=1)


def sale_weeks(today: dt.date) -> "list[dt.date]":
    """Every Sale Week (Saturday) that has a day inside window(today)."""
    first, end = window(today)
    sat = end + dt.timedelta(days=(5 - end.weekday()) % 7)
    out = []
    while sat >= first:
        out.append(sat)
        sat -= dt.timedelta(weeks=1)
    return out


def orderlog_url(today: dt.date) -> str:
    return week_url(sale_weeks(today))


def week_url(weeks: "list[dt.date]") -> str:
    from automations.spectrum_order_log import probe
    return f"{probe.ORDERLOG_URL}?Sale%20Week=" + ",".join(f"{d:%Y-%m-%d}" for d in weeks)


def day_url(week: dt.date, day: dt.date, iso: bool = True) -> str:
    """One Sale Week narrowed to one Sale Date. yyyy-mm-dd is what Sale Week
    takes; m/d/yyyy (how the table prints Sale Date) is the second try."""
    val = f"{day:%Y-%m-%d}" if iso else f"{day.month}%2F{day.day}%2F{day.year}"
    return week_url([week]) + "&Sale%20Date=" + val


def week_days(week: dt.date, today: dt.date) -> "list[dt.date]":
    """The Sun-Sat days of a Sale Week that sit inside window(today)."""
    first, end = window(today)
    days = [week - dt.timedelta(days=i) for i in range(6, -1, -1)]
    return [d for d in days if first <= d <= end]


def _table_from(bodies: list, no_data: "list | None" = None):
    """The 'Order Log Raw' (fields, rows) from captured bootstrap replies, or None.
    A load that came back with NO data dictionary (a week with no sales) is
    noted in `no_data`, so the caller can tell "no sales" from "Tableau kept
    the rows on its server" (both give None)."""
    from automations.spectrum_order_log import probe
    for b in bodies:
        for part in probe._split_bootstrap(b):
            info = part.get("secondaryInfo")
            if not info:
                continue
            _print_filters(part)
            try:
                tables = probe._tables_from_bootstrap(info)
            except (KeyError, TypeError, IndexError) as e:
                # A Sale Week with no Spectrum sales (11/14, before the data
                # starts) comes back with no dataDictionary at all (12/1).
                print(f"  no table data in this load ({type(e).__name__}: {e})",
                      flush=True)
                if no_data is not None:
                    no_data.append(True)
                continue
            if SHEET in tables:
                return tables[SHEET]
    return None


def merge_weeks(parts: "list[tuple[list[str], list[list]]]") -> "tuple[list[str], list[list]]":
    """One table from several one-week loads. Columns are matched BY NAME (each
    load lists its own field order); a line seen twice (same Unique Id) is kept once."""
    fields: list = []
    for f, _ in parts:
        for name in f:
            if name not in fields:
                fields.append(name)
    rows, seen = [], set()
    for f, rs in parts:
        idx = {name: i for i, name in enumerate(f)}
        for r in rs:
            row = [r[idx[n]] if n in idx and idx[n] < len(r) else "" for n in fields]
            key = row[fields.index("Unique Id")] if "Unique Id" in fields else None
            if key:
                if key in seen:
                    continue
                seen.add(key)
            rows.append(row)
    return fields, rows


def parse_crosstab(raw: bytes) -> "tuple[list[str], list[list]] | None":
    """Tableau crosstab file -> (fields, rows). UTF-16 + tabs (or utf-8 + commas)."""
    import csv
    import io
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = raw.decode("utf-16")
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    if not lines:
        return None
    delim = "\t" if "\t" in lines[0] else ","
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim)]
    if not rows:
        return None
    fields = [f.strip() for f in rows[0]]
    body = [r for r in rows[1:] if any(str(c).strip() for c in r)]
    return fields, body


# 12/09/2026: the Crosstab dialog now offers 'Order Log Raw' (on 11/24 it
# offered only 'Last Update', which is why the log read the page instead).
# Reading the page lost the whole 12/05 week that morning (112 of 274 lines --
# Tableau kept that big week's rows on its server); the crosstab has them all.
def crosstab(page, url: str) -> "tuple[list[str], list[list]] | None":
    """The 'Order Log Raw' crosstab for the Sale Weeks in `url`, or None if
    the download fails / comes back without the order columns."""
    import tempfile
    from automations.recruiting_report.opt_phase import drive_crosstab_dialog
    out = Path(tempfile.mkdtemp(prefix="spectrum_xtab_")) / "order_log_raw.csv"
    try:
        drive_crosstab_dialog(page, url, SHEET, out, verbose=True)
        got = parse_crosstab(out.read_bytes())
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ crosstab '{SHEET}' failed ({type(e).__name__}: "
              f"{str(e)[:200]}) — reading the page instead", flush=True)
        return None
    if not got or "Rep Name" not in got[0] or not got[1]:
        print(f"  ⚠ crosstab '{SHEET}' came back without order lines — "
              f"reading the page instead", flush=True)
        return None
    by_week: dict = {}
    if "Sale Week" in got[0]:
        i = got[0].index("Sale Week")
        for r in got[1]:
            if i < len(r):
                by_week[r[i]] = by_week.get(r[i], 0) + 1
    print(f"  crosstab '{SHEET}': {len(got[1])} line(s), by Sale Week {by_week}",
          flush=True)
    return got


# 2026-12-01: the whole-month load came back with NO table data (worked 11/30;
# the same page opened on one week still had it). Once a view holds too many
# marks Tableau stops sending the rows to the browser and draws the table on
# the server as a picture, so the bootstrap reply has nothing to read — and the
# month only grows. Fallback: one load per Sale Week, merged.
def pull(today: "dt.date | None" = None) -> "tuple[list[str], list[list]]":
    from automations.shared.tableau_patchright import tableau_session

    bodies: list = []

    def _grab(resp):
        if "bootstrapSession" in resp.url:
            try:
                bodies.append(resp.text())
            except Exception as e:  # noqa: BLE001
                print(f"  bootstrap body unreadable: {type(e).__name__}: {e}")

    def _load(page, url, no_data=None):
        bodies.clear()
        print(f"  opening {url}", flush=True)
        page.goto(url, wait_until="domcontentloaded")
        viz = page.frame_locator('iframe[title="Data Visualization"]')
        viz.locator('[data-tb-test-id="viz-viewer-toolbar-button-download"]'
                    ).wait_for(state="visible", timeout=120_000)
        page.wait_for_timeout(15_000)
        return _table_from(bodies, no_data)

    def _by_day(page, w):
        """One load per Sale Date of week w. None when no day gave any rows."""
        got = []
        for d in week_days(w, today):
            for iso in (True, False):
                t = _load(page, day_url(w, d, iso))
                if t is not None and t[1]:
                    print(f"      day {d:%m/%d/%Y}: {len(t[1])} line(s)", flush=True)
                    got.append(t)
                    break
        return merge_weeks(got) if got else None

    today = today or dt.date.today()
    weeks = sale_weeks(today)
    with tableau_session(verbose=True) as page:
        # FIRST: Download -> Crosstab -> 'Order Log Raw' with every Sale Week
        # ticked -- what Eve does by hand (12/09/2026: 274 lines, all 4 weeks).
        got = crosstab(page, week_url(weeks))
        if got is not None:
            return got
        page.context.on("response", _grab)
        whole = _load(page, week_url(weeks))
        if whole is not None:
            return whole
        print(f"  no '{SHEET}' rows with {len(weeks)} weeks at once "
              f"({len(bodies)} bootstrap repl(ies)) — loading one week at a time",
              flush=True)
        parts, short = [], []
        for w in weeks:
            no_data: list = []
            t = _load(page, week_url([w]), no_data)
            if t is None and no_data:
                # No data dictionary at all = a week with no Spectrum sales (11/14).
                print(f"    week {w:%m/%d/%Y}: no sales", flush=True)
                continue
            if t is None:
                # 12/09/2026: week 12/05 (the program's biggest yet) came back
                # with NO rows and no "no sales" sign either -- Tableau drew it
                # on its server, like the whole month on 12/01. The log went out
                # without it and JD caught Ian's sales missing. Split the week
                # by day instead.
                print(f"    week {w:%m/%d/%Y}: rows kept on Tableau's server "
                      f"— loading it one day at a time", flush=True)
                t = _by_day(page, w)
                if t is None:
                    short.append(w)
                    continue
            print(f"    week {w:%m/%d/%Y}: {len(t[1])} line(s)", flush=True)
            parts.append(t)
    if not parts:
        raise RuntimeError(f"no '{SHEET}' worksheet in the Order Log page, not even "
                           f"one week at a time — dashboard changed?")
    if short:
        # Never post a log missing a whole week of sales: reps and payroll read
        # a missing line as a missing sale. Fail -> incident instead.
        raise RuntimeError(f"week(s) {', '.join(f'{w:%m/%d/%Y}' for w in short)} "
                           f"came back with no '{SHEET}' rows, not even one day "
                           f"at a time — the log would be short, nothing posted")
    return merge_weeks(parts)


# ------------------------------------------------------------------ shape
def shape(fields: list, rows: list) -> "list[dict]":
    at = {f: i for i, f in enumerate(fields)}
    for f, _ in COLUMNS:
        if f not in at:
            alt = next((a for a in COLUMN_ALIASES.get(f, ()) if a in at), None)
            if alt:
                print(f"  column '{f}' is now '{alt}' in Tableau -- reading that",
                      flush=True)
                at[f] = at[alt]
    missing = [f for f, _ in COLUMNS if f not in at and f not in OPTIONAL_FIELDS]
    if missing:
        raise RuntimeError(f"Order Log Raw lost column(s) {missing}; has {fields}")
    for f in OPTIONAL_FIELDS - set(at):
        print(f"  ⚠ no '{f}' column in Tableau -- left blank", flush=True)
    out = []
    for r in rows:
        rec = {h: (r[at[f]] if f in at and at[f] < len(r) else "") for f, h in COLUMNS}
        for h in ("Install Date", "Cancel Date"):
            if str(rec[h]).strip().lower() in EMPTY_VALUES:
                rec[h] = ""
        if not str(rec["Rep"]).strip() and not str(rec["Order #"]).strip():
            continue
        # Not a column on the sheet: the one-per-line id Credico's DD also
        # carries, so paid.py can tell which lines a DD already paid.
        rec["_ext"] = r[at["External ID"]] if "External ID" in at and at["External ID"] < len(r) else ""
        out.append(rec)

    def _key(rec):
        try:
            d = dt.datetime.strptime(str(rec["Sale Date"]), "%m/%d/%Y").date()
        except ValueError:
            d = dt.date.min
        return (STATUS_ORDER.get(str(rec["Status"]).lower(), 9),
                str(rec["Rep"]).lower(), d)
    return sorted(out, key=_key)


def find_lines(recs: "list[dict]", needles: "list[str]") -> "list[dict]":
    """Lines where any needle (account #, order #, customer, rep) shows up in
    any column, case and spaces ignored. Eve 12/11: watch for one sale from the
    sale transfers form to land in the log."""
    want = [" ".join(n.lower().split()) for n in needles if n.strip()]
    return [r for r in recs
            if any(w in " ".join(" | ".join(str(v) for v in r.values()).lower().split())
                   for w in want)]


# ------------------------------------------------------------------ xlsx
# Columns on each rep's own tab (Raf 2026-11-25: "Can we do a tab per rep?").
# Rep is in the tab name and Sale Week is in each section banner, so both drop.
REP_TAB_COLUMNS = [
    "Sale Date", "Install Date", "Customer Name", "Package", "Product Type",
    "Status", "Cancel Date", "Account Number", "Order #", "City", "Zip", "PIA $", "Gig+",
    "Auto Bill Pay", "Usage",
]
_BAD_SHEET_CHARS = str.maketrans({c: " " for c in r":\/?*[]"})


def _parse_date(v):
    s = str(v or "").strip().split(" ")[0]
    for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def _cell_value(h: str, v):
    """Tableau text -> what the cell holds: real dates, PIA as a number,
    Gig+ as Yes/No, everything else text (account #s keep leading zeros)."""
    if h in ("Sale Date", "Sale Week", "Install Date", "Cancel Date"):
        return _parse_date(v) or v
    if h == "Gig+":
        s = str(v).lower()
        return "Yes" if s == "true" else ("No" if s == "false" else v)
    if h == "PIA $":
        try:
            return float(v)
        except (TypeError, ValueError):
            return v
    return "" if v is None else str(v)


def _sheet_title(name: str, used: set) -> str:
    """Excel tab name: no :\\/?*[] , max 31 chars, unique in the workbook."""
    base = " ".join(str(name).translate(_BAD_SHEET_CHARS).split())[:31] or "Rep"
    title, n = base, 2
    while title.lower() in {u.lower() for u in used}:
        sfx = f" ({n})"
        title, n = base[:31 - len(sfx)] + sfx, n + 1
    used.add(title)
    return title


# Sections = WHEN THE LINE GETS PAID (call with SCI, 2026-12-21; see paid.py):
# Charter pays by sale week, 2 weeks later, once the line has usage and is
# still active. Until 12/21 the sections were install weeks (Raf 12/03), which
# read like pay weeks and weren't. Order on the tab: what's coming (earliest
# DD first), waiting for usage, pending, already paid (newest DD first), canceled.
PAY_NOTE = ("Spectrum pays by SALE week, 2 weeks later, once the line has USAGE "
            "(by the Sunday before the DD) and is still active. Lines that get "
            "usage later are paid in a later DD. Dates below are estimates.")
NO_DATE = dt.date.min
# 8-digit ARGB: Slack's preview can draw a 6-digit color as transparent.
SECTION_FILL = {"pay": "FF2E7D32", "waiting": "FF7E57C2", "pending": "FFC55A11",
                "paid": "FF2563EB", "canceled": "FF7F7F7F"}
# Purple = call the customer (Eve 12/22): violet band, lilac cells.
USAGE_FILL, USAGE_TEXT = "FFD9C2F0", "FF4A148C"


def install_week(d: "dt.date") -> "dt.date":
    """The Saturday that closes the Sun-Sat week holding d."""
    return d + dt.timedelta(days=(5 - d.weekday()) % 7)


def section_label(kind: str, dd) -> str:
    if kind == "pay":
        return f"💰 To be paid on DD Wed {dd:%m/%d}"
    if kind == "paid":
        return f"✅ Paid on DD Wed {dd:%m/%d}"
    if kind == "waiting":
        return "⏳ Waiting for usage: call the customer and ask them to use the internet"
    if kind == "pending":
        return "🕐 Pending"
    return "❌ Canceled / disconnected (not paid)"


def _section_key(sec) -> tuple:
    kind, dd = sec
    rank = {"pay": 0, "waiting": 1, "pending": 2, "paid": 3, "canceled": 4}[kind]
    if kind == "pay":
        return (rank, dd)
    if kind == "paid":
        return (rank, -dd.toordinal())
    return (rank, 0)


def _write_sections(sh, r: int, recs: "list[dict]", columns: "list[str]",
                    border, head_font) -> None:
    """The pay sections from row r down: band, header, lines by sale date.
    Used by each rep's tab and by the all-reps tab, so they always match."""
    from openpyxl.styles import Alignment, Font, PatternFill

    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    head_fill = PatternFill("solid", fgColor="FF434343")
    ncol = len(columns)

    secs: dict = {}
    for rec in recs:
        secs.setdefault(rec.get("_pay") or ("waiting", None), []).append(rec)

    for sec in sorted(secs, key=_section_key):
        kind, dd = sec
        # Pending section: 'Pending' above 'Submitted' (Eve 12/22: Pending = it
        # already moved on Spectrum's side). Everywhere else just sale date.
        rows = sorted(secs[sec], key=lambda x: (
            kind == "pending" and str(x["Status"]).strip().lower() == "submitted",
            _parse_date(x["Sale Date"]) or dt.date.min, str(x["Rep"]).lower()))
        c = sh.cell(row=r, column=1,
                    value=f"{section_label(kind, dd)}  •  {len(rows)} line(s)")
        c.fill = PatternFill("solid", fgColor=SECTION_FILL[kind])
        c.font, c.alignment, c.border = head_font, center, border
        sh.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
        for i, h in enumerate(columns, 1):
            c = sh.cell(row=r + 1, column=i, value=h)
            c.fill, c.font, c.alignment, c.border = head_fill, head_font, center, border
        r += 2
        for rec in rows:
            st = str(rec["Status"]).lower()
            # The cell that says usage is missing: Status when it reads
            # 'Pending Usage', the Usage column on an 'Installed' line.
            push = None
            if kind == "waiting":
                push = "Usage" if st == "installed" else "Status"
            for i, h in enumerate(columns, 1):
                c = sh.cell(row=r, column=i, value=_cell_value(h, rec[h]))
                c.border, c.alignment = border, center
                if isinstance(c.value, dt.date):
                    c.number_format = "m/d/yyyy"
                elif h == "PIA $" and isinstance(c.value, float):
                    c.number_format = "$#,##0.00"
                if h == push:
                    c.fill = PatternFill("solid", fgColor=USAGE_FILL)
                    c.font = Font(bold=True, color=USAGE_TEXT)
                elif h == "Status":
                    if st in STATUS_FILL:
                        c.fill = PatternFill("solid", fgColor=STATUS_FILL[st])
                    if st in STATUS_TEXT:
                        c.font = Font(bold=True, color=STATUS_TEXT[st])
            r += 1
        r += 1


def _pay_note(sh, ncol: int) -> None:
    from openpyxl.styles import Alignment, Font

    note = sh.cell(row=1, column=1, value=PAY_NOTE)
    note.font = Font(italic=True, bold=True, color="7F7F7F")
    note.alignment = Alignment(wrap_text=True, vertical="center")
    sh.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncol)
    sh.row_dimensions[1].height = 45


def _fit_columns(sh, recs: "list[dict]", columns: "list[str]") -> None:
    from openpyxl.utils import get_column_letter

    for i, h in enumerate(columns, 1):
        width = max([len(h)] + [len(str(rec[h] or "")) for rec in recs]) + 3
        sh.column_dimensions[get_column_letter(i)].width = min(width, 40)


def _add_rep_tabs(wb, recs: "list[dict]", border, head_font) -> int:
    """One tab per rep, laid out like the AT&T log's rep tabs: one section per
    pay bucket (rec['_pay'], set by paid.place_all). Returns tabs added."""
    from automations.uploaded.order_log_split import _name_banner

    used = {ws.title for ws in wb.worksheets}
    per_rep: dict = {}
    for rec in recs:
        rep = str(rec["Rep"] or "").strip()
        if rep:
            per_rep.setdefault(rep, []).append(rec)
    for rep in sorted(per_rep, key=str.lower):
        sh = wb.create_sheet(_sheet_title(rep, used))
        _pay_note(sh, len(REP_TAB_COLUMNS))
        _write_sections(sh, 3, per_rep[rep], REP_TAB_COLUMNS, border, head_font)
        _fit_columns(sh, per_rep[rep], REP_TAB_COLUMNS)
        # Big black name band on top, same as the AT&T rep tabs: Slack's
        # phone preview never shows the tab name.
        _name_banner(sh, rep)
    return len(per_rep)


# The layout the channel had until 12/30/2026; still the fallback when the DDs can't be read.
INSTALL_WEEK_NOTE = ("Weeks below = week the line was INSTALLED "
                     "(Spectrum's Install Date).")
def week_label(start, wk) -> str:
    if start is None:
        return "Installed: no install date in Spectrum's data yet"
    return f"Installed {start:%m/%d} to {wk:%m/%d}"


def _add_rep_tabs_by_install(wb, recs: "list[dict]", border, head_font) -> int:
    """One tab per rep, laid out like the AT&T log's rep tabs: a section per
    INSTALL week with the installed lines (earliest week first), then one
    'Pending / Canceled' section. Returns how many tabs were added."""
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    week_fill = PatternFill("solid", fgColor="2563EB")
    open_fill = PatternFill("solid", fgColor="C55A11")
    head_fill = PatternFill("solid", fgColor="434343")
    ncol = len(REP_TAB_COLUMNS)
    used = {ws.title for ws in wb.worksheets}

    per_rep: dict = {}
    for rec in recs:
        rep = str(rec["Rep"] or "").strip()
        if not rep:
            continue
        b = per_rep.setdefault(rep, {"weeks": {}, "open": []})
        if str(rec["Status"]).lower() == "installed":
            inst = _parse_date(rec.get("Install Date"))
            b["weeks"].setdefault(install_week(inst) if inst else NO_DATE,
                                  []).append(rec)
        else:
            b["open"].append(rec)

    def banner(sh, r, text, fill):
        c = sh.cell(row=r, column=1, value=text)
        c.fill, c.font, c.alignment, c.border = fill, head_font, center, border
        sh.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)

    def header(sh, r):
        for i, h in enumerate(REP_TAB_COLUMNS, 1):
            c = sh.cell(row=r, column=i, value=h)
            c.fill, c.font, c.alignment, c.border = head_fill, head_font, center, border

    def line(sh, r, rec):
        st = str(rec["Status"]).lower()
        for i, h in enumerate(REP_TAB_COLUMNS, 1):
            c = sh.cell(row=r, column=i, value=_cell_value(h, rec[h]))
            c.border, c.alignment = border, center
            if isinstance(c.value, dt.date):
                c.number_format = "m/d/yyyy"
            elif h == "PIA $" and isinstance(c.value, float):
                c.number_format = "$#,##0.00"
            if h == "Status":
                if st in STATUS_FILL:
                    c.fill = PatternFill("solid", fgColor=STATUS_FILL[st])
                if st in STATUS_TEXT:
                    c.font = Font(bold=True, color=STATUS_TEXT[st])

    def by_date(rec):
        return _parse_date(rec["Sale Date"]) or dt.date.min

    def by_install(rec):
        return (_parse_date(rec.get("Install Date")) or dt.date.min, by_date(rec))

    for rep in sorted(per_rep, key=str.lower):
        b = per_rep[rep]
        sh = wb.create_sheet(_sheet_title(rep, used))
        r = 1
        if b["weeks"]:
            note = sh.cell(row=r, column=1, value=INSTALL_WEEK_NOTE)
            note.font = Font(italic=True, bold=True, color="7F7F7F")
            note.alignment = Alignment(wrap_text=True, vertical="center")
            sh.merge_cells(start_row=r, start_column=1, end_row=r, end_column=ncol)
            sh.row_dimensions[r].height = 30
            r += 2
        # Dated weeks first (earliest on top), the undated bucket last.
        for wk in sorted(b["weeks"], key=lambda w: (w == NO_DATE, w)):
            rows = sorted(b["weeks"][wk], key=by_install)
            start = wk - dt.timedelta(days=6) if wk != NO_DATE else None
            label = week_label(start, wk)
            banner(sh, r, f"{label}  •  {len(rows)} installed", week_fill)
            header(sh, r + 1)
            r += 2
            for rec in rows:
                line(sh, r, rec)
                r += 1
            r += 1
        if b["open"]:
            rows = sorted(b["open"], key=lambda x: (
                STATUS_ORDER.get(str(x["Status"]).lower(), 9), by_date(x)))
            banner(sh, r, f"Pending / Canceled  •  {len(rows)} line(s)", open_fill)
            header(sh, r + 1)
            r += 2
            for rec in rows:
                line(sh, r, rec)
                r += 1
        for i, h in enumerate(REP_TAB_COLUMNS, 1):
            col = get_column_letter(i)
            data = [len(str(rec[h] or "")) for bk in
                    (list(b["weeks"].values()) + [b["open"]]) for rec in bk]
            sh.column_dimensions[col].width = min(
                max([len(h)] + data) + 3, 40)
        # Big black name band on top, same as the AT&T rep tabs: Slack's
        # phone preview never shows the tab name.
        from automations.uploaded.order_log_split import _name_banner
        _name_banner(sh, rep)
    return len(per_rep)


def hide_text_number_flags(path: Path) -> None:
    """No green triangles in Excel ("number stored as text") on account and
    order numbers (Eve 12/22). They stay text: Excel keeps 15 digits and the
    accounts have 17. openpyxl can't write <ignoredErrors> and drops it on
    load, so this is the LAST step on a file, after every save."""
    import os
    import re
    import zipfile

    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    # Sheet parts that the schema puts AFTER ignoredErrors.
    after = re.compile(r"<(?:smartTags|drawing|legacyDrawing|legacyDrawingHF|picture|"
                       r"oleObjects|controls|webPublishItems|tableParts|extLst)\b|</worksheet>")
    with zipfile.ZipFile(path) as zin, \
            zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", item.filename):
                xml = data.decode("utf-8")
                if "<ignoredErrors" not in xml:
                    at = after.search(xml, xml.index("</sheetData>")
                                      if "</sheetData>" in xml else 0).start()
                    xml = (xml[:at] + '<ignoredErrors><ignoredError sqref="A1:XFD1048576" '
                           'numberStoredAsText="1"/></ignoredErrors>' + xml[at:])
                data = xml.encode("utf-8")
            zout.writestr(item, data)
    os.replace(tmp, path)


def to_xlsx(recs: "list[dict]", path: Path, today: dt.date,
            pay_sections: bool = True) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill("solid", fgColor="1F3864")
    head_font = Font(bold=True, color="FFFFFF")
    center = Alignment(horizontal="center", vertical="center")
    headers = [h for _, h in COLUMNS]

    wb = Workbook()
    ws = wb.active
    ws.title = "Order Log"
    if pay_sections:
        # Everyone together, in the same sections as the rep tabs (JD / Eve 12/22).
        _pay_note(ws, len(headers))
        _write_sections(ws, 3, recs, headers, border, head_font)
        _fit_columns(ws, recs, headers)
    else:
        ws.append(headers)
        for c in ws[1]:
            c.fill, c.font, c.alignment, c.border = head_fill, head_font, center, border
        status_col = headers.index("Status") + 1
        for rec in recs:
            ws.append([_cell_value(h, rec[h]) for h in headers])
            r = ws.max_row
            st = str(rec["Status"]).lower()
            for c in ws[r]:
                c.border, c.alignment = border, center
                if isinstance(c.value, dt.date):
                    c.number_format = "m/d/yyyy"
                if c.column == headers.index("PIA $") + 1 and isinstance(c.value, float):
                    c.number_format = "$#,##0.00"
            sc = ws.cell(row=r, column=status_col)
            if st in STATUS_FILL:
                sc.fill = PatternFill("solid", fgColor=STATUS_FILL[st])
            if st in STATUS_TEXT:
                sc.font = Font(bold=True, color=STATUS_TEXT[st])
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
        for i, h in enumerate(headers, 1):
            width = max([len(h)] + [len(str(ws.cell(row=r, column=i).value or ""))
                                    for r in range(2, ws.max_row + 1)])
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = min(width + 3, 40)

    # By Rep: sales, installed, pending, canceled — the at-a-glance tab.
    by = wb.create_sheet("By Rep")
    by.append(["Rep", "Sales", "Installed", "Pending", "Canceled"])
    for c in by[1]:
        c.fill, c.font, c.alignment, c.border = head_fill, head_font, center, border
    reps: dict = {}
    for rec in recs:
        t = reps.setdefault(rec["Rep"], [0, 0, 0, 0])
        t[0] += 1
        st = str(rec["Status"]).lower()
        if st == "installed":
            t[1] += 1
        elif st == "pending":
            t[2] += 1
        elif st in ("canceled", "cancelled"):
            t[3] += 1
    for rep, t in sorted(reps.items(), key=lambda kv: (-kv[1][0], kv[0])):
        by.append([rep] + t)
    by.append(["TOTAL"] + [sum(t[i] for t in reps.values()) for i in range(4)])
    for row in by.iter_rows(min_row=2):
        for c in row:
            c.border, c.alignment = border, center
    for c in by[by.max_row]:
        c.font = Font(bold=True)
    by.column_dimensions["A"].width = max([22] + [len(str(k)) + 3 for k in reps])
    for col in "BCDE":
        by.column_dimensions[col].width = 12

    if pay_sections:
        _add_rep_tabs(wb, recs, border, head_font)
    else:
        _add_rep_tabs_by_install(wb, recs, border, head_font)

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    hide_text_number_flags(path)
    return path


# ------------------------------------------------------------------ main
POINTER_TEXT = "Spectrum Order Log — posted in the channel"


def post_pointer(client, comment: str, today: dt.date) -> None:
    """One line in the Metrics thread pointing at the channel post. It never
    stops the log: on 12/28/2026 Slack timed out answering this line, the run
    died there and the log itself never went out. Not posted twice either --
    a timeout can still have landed (it had), and a re-run comes back here."""
    from automations.shared.slack_metrics_post import (
        find_metrics_thread_ts, post_reply_text_only)
    try:
        ts = find_metrics_thread_ts(client, today)
        cursor = None
        while True:
            kw = {"cursor": cursor} if cursor else {}
            r = client.conversations_replies(channel=METRICS_CHANNEL, ts=ts,
                                             limit=200, **kw)
            if any(POINTER_TEXT in (m.get("text") or "")
                   for m in r.get("messages") or []):
                print("  Metrics-thread pointer already there -- not repeated")
                return
            cursor = (r.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
        post_reply_text_only(f"{comment} — posted in the channel 👇 "
                             f"(open it and tap your name)",
                             react_emoji="satellite_antenna")
    except Exception as e:  # noqa: BLE001 -- the log matters, this line doesn't
        print(f"  ⚠ Metrics-thread pointer failed, posting the log anyway: "
              f"{type(e).__name__}: {e}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--sample", action="store_true",
                   help="DM the same thread to Eve only (preview)")
    g.add_argument("--sample-raf", action="store_true",
                   help="same sample, group DM Raf + Eve (Raf 12/03: 'sent to me first')")
    g.add_argument("--sample-maud", action="store_true",
                   help="same sample, group DM Maud + Eve (Eve 12/04: Raf didn't answer)")
    g.add_argument("--post", action="store_true",
                   help="#alphalete-sales: one thread, name index + a file per rep")
    ap.add_argument("--reps", type=int, default=None, metavar="N",
                    help="samples only: just N reps that between them show every "
                         "pay section (default 4 on a sample; --post is always everyone)")
    g.add_argument("--find", nargs="+", metavar="TEXT",
                   help="READ-ONLY: print the lines matching an account #, order #, "
                        "customer or rep -- no file, no post, no sales board copy")
    args = ap.parse_args(argv)

    today = dt.date.today()
    fields, rows = pull(today)
    if args.find:
        hits = find_lines(shape(fields, rows), args.find)
        print(f"FIND {args.find}: {len(hits)} line(s) of {len(rows)}")
        for r in hits:
            print("FOUND: " + " | ".join(f"{h}={r[h]}" for _, h in COLUMNS if str(r[h]).strip()))
        if not hits:
            print("FOUND: none yet")
        return 0
    first, end = window(today)
    recs = [r for r in shape(fields, rows)
            if (_parse_date(r["Sale Date"]) or first) >= first
            and (_parse_date(r["Sale Date"]) or end) <= end]
    print(f"  window {first:%m/%d/%Y} - {end:%m/%d/%Y}: kept {len(recs)} "
          f"of {len(rows)} line(s)")
    counts: dict = {}
    for r in recs:
        counts[r["Status"]] = counts.get(r["Status"], 0) + 1
    weeks = sorted({str(r["Sale Week"]) for r in recs})
    print(f"Spectrum Order Log: {len(recs)} line(s), weeks {weeks}, {counts}")
    for r in recs[:50]:
        print("  " + " | ".join(str(r[h]) for _, h in COLUMNS))

    # Our copy of the Sales Board shows Spectrum from these same lines (Eve 12/07): keep them in the
    # bridge sheet for the Lucy that pulls OwnerVille. Never fails the order log.
    try:
        from automations.ov_sales_board import spectrum as SB
        print(f"  sales board copy: {SB.save_order_lines(recs)} line(s) -> bridge '{SB.SALES_TAB}'")
    except Exception as e:  # noqa: BLE001
        print(f"  ⚠ sales board copy skipped: {type(e).__name__}: {str(e)[:200]}")

    # Charter's delay is not fixed: log it daily, DM Eve when it stalls (Eve 12/14). Before HOLD_POST
    # on purpose. Never fails the order log.
    if args.post:
        try:
            from automations.spectrum_order_log import lag
            lag.check(recs, today)
        except Exception as e:  # noqa: BLE001
            print(f"  ⚠ lag check skipped: {type(e).__name__}: {str(e)[:200]}")

    # When each line gets paid (call with SCI 12/21, see paid.py): the DDs
    # already out come from the RH workbooks' 'Raw Spectrum' tabs.
    from automations.spectrum_order_log import paid as PAID
    sample = args.sample or args.sample_raf or args.sample_maud
    pay_sections = sample or PAY_SECTIONS_LIVE or not args.post
    try:
        dds = PAID.load(PROGRAM_START) if pay_sections else PAID.Paid()
        if pay_sections and not dds.dds:
            raise RuntimeError("no DD found in the RH workbooks")
    except Exception as e:  # noqa: BLE001
        if not args.post:
            raise      # a sample must show the real paid lines -- fail loud
        print(f"  ⚠ could not read the DDs ({type(e).__name__}: {str(e)[:200]}) -- "
              f"posting the install-week tabs today")
        pay_sections = False   # never show an already paid line as 'to be paid'
    if pay_sections:
        PAID.place_all(recs, dds, today)
        PAID.print_status_check(recs, today)
    if sample and (args.reps or 4) > 0:
        keep = PAID.sample_reps(recs, args.reps or 4)
        recs = [r for r in recs if str(r.get("Rep") or "").strip() in keep]
        print(f"  sample: {len(keep)} rep(s) {keep} -> {len(recs)} line(s)")

    name = f"Spectrum Order Log {today:%m-%d-%Y}.xlsx"
    path = to_xlsx(recs, OUT_DIR / name, today, pay_sections=pay_sections)
    print(f"  saved {path}")
    comment = "📡 Spectrum Order Log"

    # Same shape as Raf's AT&T log (Eve 2026-11-25): a channel post whose
    # thread opens with a "Tap your name" index, then one reply per rep with
    # their one-tab file — a rep finds their part from the phone without
    # scrolling. Few Spectrum reps, so ONE thread (no A-F / G-M / N-Z split).
    from automations.uploaded import order_log_split as ols
    stamp = f"{today:%m-%d-%Y}"
    split_dir = OUT_DIR / "threads" / stamp

    def _thread(client, channel):
        return ols.post_threads(client, channel, [(ols.WHOLE, path)], split_dir,
                                stamp, title_text="Spectrum Order Log",
                                emoji="📡", skip=NON_REP_TABS,
                                finish=hide_text_number_flags)

    if sample:
        from automations.shared.slack_metrics_post import _client
        # Lucy USER token: the bot-app token only exists on Lucy 2 (failed on
        # Lucy 4 11/25). --sample = DM Lucy <-> Eve; --sample-raf = group DM
        # Raf + Eve; --sample-maud = group DM Maud + Eve (an owner DM always
        # includes Eve). Nobody else.
        client = _client()
        owner = (RAF_SLACK_ID if args.sample_raf else
                 MAUD_SLACK_ID if args.sample_maud else None)
        users = f"{owner},{EVE_SLACK_ID}" if owner else EVE_SLACK_ID
        ch = client.conversations_open(users=users)["channel"]["id"]
        text = (f"For your review before it goes out — {comment}, now grouped by "
                f"WHEN each line gets paid (from today's call with SCI): 💰 to be "
                f"paid on DD <date> · ⏳ waiting for usage · 🕐 pending · "
                f"✅ already paid · ❌ canceled. Sunday is the usage cutoff, Monday left out for "
                f"now. Sample with a few reps only 👇"
                if owner else
                f"SAMPLE — {comment} ({len(recs)} lines). The post below is "
                f"what goes in #alphalete-sales once you say go 👇")
        client.chat_postMessage(channel=ch, text=text)
        _thread(client, ch)
        who = ('Raf + Eve' if args.sample_raf else
               'Maud + Eve' if args.sample_maud else 'Eve')
        print(f"  ✓ sample thread DM'd ({who}, {ch})")
        return 0
    if args.post and HOLD_POST:
        # Not a failure: the daily Metrics run must not open an incident.
        print("  ⏸ HOLD_POST: not posted -- waiting for Raf to OK the install-date "
              "sample (Eve 12/03). Flip HOLD_POST to False to resume.")
        return 0
    if args.post:
        from automations.shared.slack_metrics_post import (
            SlackPostError, _client, mirror_channels, post_reply_text_only)
        if not recs:
            try:
                post_reply_text_only(
                    f"{comment} — {today:%b} {today.day} — No data available",
                    react_emoji="satellite_antenna")
            except SlackPostError as e:
                print(f"  ⚠ Slack post failed: {e}")
                return 1
            return 0
        failed = False
        client = _client()
        post_pointer(client, comment, today)
        for ch in [METRICS_CHANNEL] + mirror_channels(METRICS_CHANNEL):
            try:
                _thread(client, ch)
                print(f"  ✓ Spectrum Order Log thread posted in {ch}")
            except Exception as e:  # noqa: BLE001
                print(f"  ⚠ Spectrum Order Log thread failed in {ch}: {e}")
                failed = True
        return 1 if failed else 0
    print("  dry run — posted nothing (--sample = DM Eve, --post = #alphalete-sales)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
