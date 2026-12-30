"""NDS Order Log family — Order Log, Canceled Orders, and Sales 6+ Days Out for an
NDS owner, all from ONE pull of the NDS-SN (RES-ATT-OOF) ORDER LOG view.

The D2D order-log boards pull the ATT-D2D ORDER LOG ("A.Order Log" worksheet) and
filter Python-side (canceled_orders -> canceled+NEW INTERNET; 6-days -> scheduled
installs). NDS owners aren't in that book; their orders live in the NDS-SN ORDER
LOG. This pulls that view once, slices to one owner + WIRELESS, and renders the
board asked for (--board order_log | cancels | sched_6plus).

  python -m automations.office_metrics.nds_orderlog --owner "Isaiah Revelle" --board order_log --dry-run

First dry-run is DIAGNOSTIC: it prints the crosstab header + the owner's row count
so the exact column names drive the render (never fixed indices).
"""
from __future__ import annotations

import argparse
import os
import datetime as dt
import sys
import tempfile
import time
from pathlib import Path

import csv as _csv
import io as _io

from automations.alphalete_org_report.opt_nds import _norm_owner
from automations.shared.tableau_patchright import tableau_session
from automations.total_knocks.render import _draw

# NDS ORDER LOG — pull via the DIRECT .csv export (like att_order_log), which needs
# no crosstab worksheet name and returns one comma-row per order.
#
# The view ships with its Start Date / End Date parameters PINNED to whatever week
# was last saved (found 2026-08-06 stuck on 6/29-7/5, five weeks stale — while the
# data source itself ran current through today). So we ALWAYS pass a current
# rolling window (last week's Sunday .. this week's Saturday) on the "Order Date"
# range, matching the two Sun-Sat weeks the house rep-activations board buckets by.
# Without this every order-log board (log/cancels/disconnects) reads an old week.
ORDERLOG_CSV_BASE = ("https://us-east-1.online.tableau.com/t/sci/views/"
                     "NDS-SNRES-ATT-OOFWorkbook/ORDERLOG.csv")


# Set by office_metrics.runner --fresh (2026-12-30: Tableau refreshed after the
# morning run, and a re-run would have re-posted the same export).
FRESH_ENV = "METRICS_NDS_ORDERLOG_FRESH"
FRESH_MAX_AGE_S = 45 * 60


def _orderlog_url(start: dt.date, end: dt.date) -> str:
    """CSV export URL with the Order-Date range parameters set (ISO dates)."""
    return (f"{ORDERLOG_CSV_BASE}?Start%20Date={start.isoformat()}"
            f"&End%20Date={end.isoformat()}"
            f"&Search%20Date%20Range=Order%20Date&:refresh=yes")

THEME_SLATE = {"title_bg": (51, 65, 85), "header_bg": (30, 41, 59),
               "stripe": (236, 240, 245)}

BOARDS = {
    # Rep Activations — the two weekly tables (Rep · Posted · Pending · Total ·
    # Canceled/Disconnected), rendered by the house rep_activations function. This
    # is its OWN board; the raw Order Log .xlsx is the separate "order_log" board
    # below — so this one is labeled just "Rep Activations" (Megan 2026-08-12: the
    # rep-activations image shouldn't be tagged "Order Log").
    "rep_summary": ("🆕 Rep Activations", "new"),
    "order_log":   ("📋 Order Log", "clipboard"),
    "cancels":     ("🚫 Canceled Orders", "no_entry_sign"),
    "disconnects": ("❎ Disconnected Orders", "negative_squared_cross_mark"),
    # Activation Rate by Rep (Khalil 2026-10-05, after seeing Carlos's B2B
    # board): per rep, wireless lines activated / lines sold, 0-30 and 31-60
    # days by Order Date, plus an office total. Carlos's formula ("how many are
    # activated out of all sales made"), off this same NDS ORDER LOG.
    "activation_rate": ("📈 Activation Rate by Rep", "chart_with_upwards_trend"),
    # Pending Orders (Colten 2026-10-26): the lines behind Rep Activations'
    # Pending column, with the customer's name + number, so the rep can chase
    # them. Posted / canceled / disconnected left out ("Dont need the posted").
    "pending_orders": ("⏳ Pending Orders", "hourglass_flowing_sand"),
    # Team Leaderboard (Khalil 2026-12-17, a photo of his page in Carlos's NDS
    # Metrics thread: "Where I can get it in my metrics?"): the owner's reps in
    # rep-tier sections -- the same page nds_metrics.owner_leaders draws for
    # that thread, counted the same way, off this same ORDER LOG pull.
    "team_leaderboard": ("🏆 Team Leaderboard", "trophy"),
}
# Board -> the status keyword its rows must contain (order status values seen live:
# Canceled / Confirmed / Disconnected / Posted / Shipped). 6+ days out was dropped:
# wireless orders ship immediately, so there's never a scheduled-out install
# (Raf 2026-08-06: "he won't have 6+ days out").
_STATUS_KEYWORD = {"cancels": "cancel", "disconnects": "disconnect"}
# Cancels/Disconnects show only orders whose Status Date lands in the last this-
# many days — i.e. NEWLY canceled/disconnected — not every cancel in the 2-week
# pull window. 3 days so a Monday run still catches Fri/Sat/Sun.
_RECENT_STATUS_DAYS = 3


def _norm_h(s: str) -> str:
    return " ".join((s or "").strip().lower().split())


def pull(out_path: Path | None = None, verbose: bool = False,
         days: int | None = None, fresh: bool = False) -> Path:
    """Download the NDS ORDER LOG .csv export — ONCE PER DAY, shared by all three
    boards (order_log/cancels/disconnects each run as a separate subprocess). The
    first to pull writes a dated cache; the others reuse it — so the export runs
    once, not three times (which was overloading the session and failing). Retries
    the export a few times to ride out a transient non-200/empty response.
    fresh: ignore today's cache and pull again (a second pass the same day)"""
    from automations.rep_activations.aggregate import week_bounds
    last_start, _last_end, _this_start, this_end = week_bounds(dt.date.today())
    if days:   # a longer look-back (activation_rate) — its OWN daily cache
        last_start, this_end = dt.date.today() - dt.timedelta(days=days), dt.date.today()
    url = _orderlog_url(last_start, this_end)
    today = dt.date.today().isoformat()
    tag = f"_{days}d" if days else ""
    cache = Path(tempfile.gettempdir()) / f"nds_orderlog{tag}_{today}.csv"
    # The runner's --fresh: this morning's file is out, but one downloaded
    # minutes ago is shared, so re-running every NDS office pulls once.
    if (os.environ.get(FRESH_ENV) == "1" and cache.exists()
            and time.time() - cache.stat().st_mtime > FRESH_MAX_AGE_S):
        print("[nds_orderlog] --fresh: ignoring the export cached earlier today",
              flush=True)
        fresh = True
    if not fresh and cache.exists() and cache.stat().st_size > 500:
        with open(cache, "rb") as fh:
            ok = _looks_like_export(fh.read(8192))
        if ok:
            if verbose:
                print(f"[nds_orderlog] reusing today's cached export "
                      f"({cache.stat().st_size:,} bytes)", flush=True)
            return cache
        print(f"[nds_orderlog] today's cached export isn't an export (a sign-in "
              f"page?) -- discarding it and pulling again", flush=True)
        cache.unlink()
    last = ""
    for attempt in (1, 2, 3):
        with tableau_session(verbose=verbose) as page:
            if verbose:
                print(f"[nds_orderlog] window {last_start}..{this_end}", flush=True)
            r = page.context.request.get(url, timeout=300_000)
            body = r.body() or b""
            if verbose:
                print(f"[nds_orderlog] csv status={r.status} bytes={len(body):,} "
                      f"(try {attempt}/3)", flush=True)
            if r.status == 200 and len(body) >= 500 and not _looks_like_export(body):
                last = f"status=200 but not an export (sign-in page?) bytes={len(body)}"
                if verbose:
                    print(f"[nds_orderlog] {last} -- retrying", flush=True)
                continue
            if r.status == 200 and len(body) >= 500:
                # SCI's 12/1/26 Order Log layout -> old names too (no-op otherwise).
                from automations.shared import order_log_columns as _olc
                cache.write_bytes(_olc.translate_bytes(body)[0])
                return cache
            last = f"status={r.status} bytes={len(body)}"
    raise RuntimeError(f"NDS ORDER LOG export failed after 3 tries: {last}")


def _looks_like_export(head: bytes) -> bool:
    """True when these bytes start a real ORDERLOG export, not a sign-in page.

    WHY (lucy-cleanup 2.6.5, 2026-12-01): a status-200 body over 500 bytes was
    all `pull` asked for, and an expired Tableau session answers with exactly
    that -- the SSO page. Saved as the day's export, it parsed to no 'Owner'
    column, matched nobody, and every board said "No new canceled orders".
    Lucy 3 read 0 of Jose's orders that way while Lucy 4 read 154. A real
    export's first line names its 'Owner & Office' column.
    """
    for enc in ("utf-8-sig", "utf-16"):
        try:
            text = head[:8192].decode(enc, errors="strict")
        except (UnicodeDecodeError, UnicodeError):
            continue
        first = text.lstrip().split("\n", 1)[0].lower()
        if first.startswith("<"):
            return False
        return "owner" in first
    return False


class NotAnExport(RuntimeError):
    """The NDS ORDERLOG file has no Owner column: not an export (a sign-in page,
    an error page). Raised instead of reporting 'no orders' -- an empty board
    must be a PROVEN zero."""


def _read_csv(path: Path) -> list[list[str]]:
    """Parse the .csv export — comma-delimited; try utf-8-sig then utf-16."""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            text = raw.decode(enc)
            if "\t" in text.split("\n", 1)[0] and "," not in text.split("\n", 1)[0]:
                return [r for r in _csv.reader(_io.StringIO(text), delimiter="\t")]
            return [r for r in _csv.reader(_io.StringIO(text))]
        except (UnicodeDecodeError, UnicodeError):
            continue
    return []


def load(path: Path, owner: str) -> tuple[list[str], list[list[str]]]:
    """Return (header, rows-for-this-owner). Owner matched via _norm_owner on the
    'Owner & Office' column (found by header name, never a fixed index)."""
    rows = _read_csv(path)
    if not rows:
        return [], []
    header = rows[0]
    idx = {_norm_h(h): i for i, h in enumerate(header)}
    owner_col = next((idx[k] for k in idx if k.startswith("owner")), None)
    if owner_col is None:
        # Used to fall back to column 0, match nobody and report zero orders.
        raise NotAnExport(
            "%s has no Owner column -- not an ORDERLOG export (first cell: %r). "
            "Refusing to report zero orders from it." % (path.name, (header or [""])[0][:60]))
    # THE ALIAS SHEET DECIDES SPELLING (owner_match): Tableau's 'Owner &
    # Office' says 'JUAN IGNACIO LUCIO [lucio marketing, inc.]' for Juan Lucio.
    from automations.office_metrics.owner_match import accepted_spellings, is_owner
    accept = accepted_spellings(owner)
    mine = [r for r in rows[1:]
            if len(r) > owner_col and is_owner(r[owner_col], accept)]
    return header, mine


# Tableau's CHURN RATES columns, by the line's age since its activation
# (posted) date: the live 0-30 window, then 30-day cohorts. A disconnect
# "falls" from one column into the next as its line ages (Carlos 11/11:
# "so we can see what disconnects are falling into what column"). The 0-30
# edge is the NDS CHURN tab's (age 0..30 inclusive), which reconciles with
# the view; the later edges follow the same 30-day step.
CHURN_BUCKETS = ((30, "0-30 Day"), (60, "30 Day"), (90, "60 Day"),
                 (120, "90 Day"), (150, "120 Day"))
CHURN_BUCKET_BEYOND = "150+ Day"


def churn_bucket(posted: dt.date | None, today: dt.date) -> str:
    """Which churn column a line sits in today, or '' before it posts."""
    if posted is None:
        return ""
    age = (today - posted).days
    if age < 0:
        return ""
    for hi, label in CHURN_BUCKETS:
        if age <= hi:
            return label
    return CHURN_BUCKET_BEYOND


def _find(header: list[str], *candidates: str) -> int | None:
    """Column index by name (exact first, then substring). Never a fixed index."""
    norm = [_norm_h(h) for h in header]
    for cand in candidates:                      # exact
        c = _norm_h(cand)
        if c in norm:
            return norm.index(c)
    for cand in candidates:                      # substring
        c = _norm_h(cand)
        for i, h in enumerate(norm):
            if c in h:
                return i
    return None


def _cell(row: list[str], i: int | None) -> str:
    return (row[i].strip() if i is not None and i < len(row) and row[i] else "")


def _wireless(rows, header):
    pt = _find(header, "product type (broken out)", "product type")
    if pt is None:
        return rows
    return [r for r in rows if "wireless" in _cell(r, pt).lower()]


def _title(label: str, target: dt.date) -> str:
    core = label.split(" ", 1)[1] if " " in label else label
    return f"{core.upper()} — {target.strftime('%b')} {target.day}, {target.year}"


def _house_status(dtr: str) -> str:
    """Map an NDS DTR Status onto the house rep_activations vocabulary.

    House build_week_tables buckets: POSTED_STATUSES={"active"},
    CANCEL_STATUSES={cancelled,canceled,disconnected}, everything-else-nonblank =
    pending. NDS uses "Posted" for a posted sale and keeps Shipped/Confirmed as
    live pipeline, so: Posted->active, Canceled/Disconnected pass through,
    Shipped/Confirmed/etc -> their own lowercased value (falls into pending)."""
    s = (dtr or "").strip().lower()
    if s == "posted":
        return "active"
    if s in ("canceled", "cancelled"):
        return "canceled"
    if s == "disconnected":
        return "disconnected"
    return s or "pending"


# Pending split into the line's own spe.Status (Colten 2026-10-10, Raf: wireless
# only, so NDS boards only). Values seen live 2026-10-11: Shipped, Delivered,
# Pending Valid Payment, Porting Issue — plus Backordered / Pending Shipment /
# Port Approved / BYOD / blank, which fall into "Other Pending".
_PENDING_SUBS = [
    ("shipped", "Shipped", {"shipped"}),
    ("delivered", "Delivered", {"delivered"}),
    ("pvp", "Pending Valid Payment", {"pending valid payment"}),
    ("porting", "Porting Issue", {"porting issue"}),
]

# Red font on these (Raf 2026-10-11): the rep has to act on them.
_ALERT_SUBS = ("pvp", "porting")
# The day the corrected board was re-posted with an "updated formatting" note.
_UPDATED_NOTE_DAY = dt.date(2026, 10, 11)


def _one_row_per_line(header, rows):
    """The export repeats every order line once PER MEASURE ("Unit Count" +
    "Sales (All)"), so counting raw rows doubles every number. Keep one row per
    line item (SPM + spe.Name + TN) — same key the order_log board uses."""
    keys = [_find(header, "sp.spm number", "spm number", "spm"),
            _find(header, "spe.name"), _find(header, "spe.tn", "customer phone")]
    seen, out = set(), []
    for r in rows:
        k = tuple(_cell(r, i) for i in keys)
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def _render_rep_summary(owner, header, rows, target, out_dir):
    """The standard combined 'Order Log / Rep Activations' board, rendered by the
    house rep_activations pipeline (build_week_tables + render) so it's identical
    to every other office. `rows` are this owner's WIRELESS order rows. Posted is
    bucketed by Order Date (when the rep sold it), matching the house model."""
    import pandas as pd
    from automations.rep_activations.aggregate import build_week_tables
    from automations.rep_activations.render import render as _house_render
    rep_i = _find(header, "rep")
    st_i = _find(header, "dtr status", "order status", "status")
    odate_i = _find(header, "sp.order date", "order date")
    sdate_i = _find(header, "status date")
    spe_i = _find(header, "spe.status")
    df = pd.DataFrame([{
        "Rep": _cell(r, rep_i),
        "Status": _house_status(_cell(r, st_i)),
        "Sub Status": _cell(r, spe_i),          # line status -> Pending split
        "Activation Date": _cell(r, odate_i),   # Order Date = when rep sold it
        "Install Date": _cell(r, sdate_i),      # fallback bucket for cancels
    } for r in _one_row_per_line(header, rows)])
    summary = build_week_tables(df, target, pending_subs=_PENDING_SUBS)
    summary["alert_cols"] = _ALERT_SUBS
    out = out_dir / f"nds_rep_activations_{target.isoformat()}.png"
    return _house_render(summary, out)


# NDS wireless Order Log layout (Raf's Loom, 2026-08-22). Same house xlsx
# writer/styling — the wireless column set is swapped in via
# order_log.column_profile for THIS build only, so every fiber office's log
# stays byte-identical. What changed from the house layout:
#   - Activation Date (DTR Active Date) + the customer's number (spe.TN)
#     moved IN FRONT of Customer Name; Install Date kept ("in case for
#     whatever reason they sell AIR").
#   - Type = spe.Wireless Type (Phone/Tablet); "Unknown" falls back to
#     Product Type so the cell always says what was sold.
#   - Next Up (from Wireless Installment Plan) in front of Package:
#     "Next Up" / "No Next Up", a dash for tablets (no installment plan).
#   - Ported From (spe.Port Carrier, port lines only) at the end.
#   - Product Type / Device / Tech Install columns dropped.
# The date columns and spe.Status REUSE the house raw names — that's what
# _load_and_clean keys its date parsing and status sort/colors off.
_NDS_COLUMNS_TO_KEEP = [
    "Rep",
    "sp.Order Date (copy)",
    "Activatoin Date (order log)",   # house typo kept on purpose
    "sp.Customer Phone",
    "Customer Name",
    "sp.SPM Number",
    "Type",                          # computed below
    "Next Up",                       # computed below
    "Package",
    "spe.Status",
    "spe.Install Date",
    "Ported From",                   # computed below
    "Rep Tier Bonus Amount",         # Raf 2026-08-22: tier bonus $ at the end
]
_NDS_FRIENDLY_HEADERS = [
    "Rep", "Order Date", "Activation Date", "Customer Phone", "Customer Name",
    "SPM Number", "Type", "Next Up", "Package", "Status", "Install Date",
    "Ported From", "Tier Bonus $",
]
# Pass-through columns: raw source name -> NDS export finder candidates.
_NDS_ORDERLOG_SRC = {
    "Rep": ("rep",),
    "sp.Order Date (copy)": ("sp.order date", "order date"),
    "Activatoin Date (order log)": ("dtr active date",),
    "sp.Customer Phone": ("spe.tn", "customer phone"),   # line TN = customer #
    "Customer Name": ("customer name",),
    "sp.SPM Number": ("sp.spm number", "spm number", "spm"),
    "Package": ("package",),
    "spe.Status": ("spe.status",),
    "spe.Install Date": ("spe.install date",),
    # The Tableau field is "Bonus Eligible $" (Raf 2026-09-16).
    "Rep Tier Bonus Amount": ("bonus eligible $", "rep tier bonus amount",
                              "bonus eligible", "tier bonus"),
}


# Per-owner rep-tab layouts for the scheduled NDS Order Log. Colten
# 2026-11-11 (#l10-alphalete: "add the account holder phone number to this
# page as well so we can reach out directly from here"): the customer's
# number (spe.TN, already on the All tab) between Package and Status, same
# spot and header as Carlos's crew. Owners not listed keep the house tabs.
_OWNER_REP_TABS = {
    "Colten Wright": (
        ["Order Date", "Activation Date", "Customer Name", "SPM Number",
         "Type", "Next Up", "Package", "Customer Phone", "Status",
         "Install Date", "Ported From", "Tier Bonus $"],
        {"Customer Phone": "Phone Number"},
    ),
}


def _render_order_log(owner, header, rows, target, out_dir,
                      rep_tab_columns=None, rep_tab_display=None,
                      extra_columns=None, text_columns=()):
    """Isaiah's Order Log as the SAME color-coded .xlsx every office gets, in
    the wireless column layout above: emit his order lines as a UTF-16 tab
    file (like a Tableau crosstab export) and run it through the house
    csv_to_xlsx writer under the NDS column profile — styling, status colors,
    sort, and per-rep tabs all house. Returns (xlsx_path, line_count).

    `rep_tab_columns` / `rep_tab_display`: an owner's own per-rep-tab layout
    (Carlos's crew puts the line's number between Package and Status,
    2026-11-09); None = the house NDS rep tabs every other office gets.
    `extra_columns`: [(raw name, friendly header, export finder candidates)]
    pass-through columns added AFTER the house set for THIS build only (the
    crew's Customer Zip, 2026-11-10) -- they land at the end of the All tab
    and wherever `rep_tab_columns` places them; every other office's log
    never sees them. A third element that is CALLABLE is computed per row
    instead: fn(get) -> str, where get(raw_col) is this row's value for any
    column of the set (the crew's Vantura NDS Order Log tab columns, joined
    on by the line's phone number, 2026-11-11). `text_columns`: raw names
    the writer must keep as text (a 12-digit BAN read as a number shows as
    1.77E+11 on a phone)."""
    from automations.uploaded import order_log as _house
    extra = list(extra_columns or [])
    idx = {col: _find(header, *cands)
           for col, cands in _NDS_ORDERLOG_SRC.items()}
    for raw, _friendly, cands in extra:
        if cands and not callable(cands):        # None/callable = computed below
            idx[raw] = _find(header, *cands)
    # Same precedence as nds_churn.compute FIELDS['posted'], so a line's
    # bucket here is the one the NDS CHURN tab counts it in.
    posted_i = _find(header, "spe.dtr posted date", "dtr active date",
                     "activatoin date (order log)", "activation date")
    wt_i = _find(header, "spe.wireless type", "wireless type")
    pt_i = _find(header, "product type (broken out)", "product type")
    wip_i = _find(header, "wireless installment plan")
    tnt_i = _find(header, "spe.tn type", "tn type")
    car_i = _find(header, "spe.port carrier", "port carrier")
    line_i = _find(header, "spe.name")           # SPE-xxxxx line-item id

    # The crosstab emits one row PER MEASURE ("Unit Count" + "Sales (All)")
    # per line — same duplication the cancels board had. One row per line item:
    # distinct lines of one order stay, each with its own number/type.
    seen: set = set()
    line_rows = []
    for r in rows:
        k = (_cell(r, idx["sp.SPM Number"]), _cell(r, line_i),
             _cell(r, idx["sp.Customer Phone"]))
        if k in seen:
            continue
        seen.add(k)
        line_rows.append(r)

    def _type(r) -> str:
        wt = _cell(r, wt_i)
        return _cell(r, pt_i) if (not wt or wt.lower() == "unknown") else wt

    def _next_up(r) -> str:
        if _cell(r, wt_i).lower() == "tablet":
            return "-"                # tablets carry no Next Up plan (Raf)
        v = _cell(r, wip_i)
        lv = v.lower()
        if not v:
            return ""
        if "w/o" in lv or "without" in lv or "no next" in lv or lv == "wo":
            return "No Next Up"
        if "next up" in lv or lv in ("w", "with"):
            return "Next Up"
        return v                      # unrecognized value — show it, don't guess

    def _ported(r) -> str:
        if _cell(r, tnt_i).lower() != "port":
            return ""
        return _cell(r, car_i).split(",")[0].strip()

    dtr_i = _find(header, "dtr status")
    spe_i = idx["spe.Status"]

    def _status(r) -> str:
        # A posted (paid) line can still carry its shipping status
        # ("Delivered") in spe.Status, which put paid orders on the pending
        # tab. DTR Status = Posted wins (Colten 2026-10-28).
        if _cell(r, dtr_i).lower() == "posted":
            return "Posted"
        return _cell(r, spe_i)

    def _bucket(r) -> str:
        if posted_i is None:
            return ""
        return churn_bucket(_parse_date(_cell(r, posted_i)), target)

    computed = {"Type": _type, "Next Up": _next_up, "Ported From": _ported,
                "spe.Status": _status, "Churn Bucket": _bucket}

    def _san(v: str) -> str:                     # tabs/newlines would break the TSV
        return (v or "").replace("\t", " ").replace("\r", " ").replace("\n", " ")

    def _val(r, col: str) -> str:
        fn = computed.get(col)
        if fn is not None:
            return _san(fn(r))
        i = idx.get(col)
        return _san(_cell(r, i)) if i is not None else ""

    for raw, _f, cands in extra:                 # callable extras: fn(get) per row
        if callable(cands):
            computed[raw] = (lambda r, fn=cands:
                             _san(str(fn(lambda col: _val(r, col)) or "")))

    keep = _NDS_COLUMNS_TO_KEEP + [raw for raw, _f, _c in extra]
    friendly = _NDS_FRIENDLY_HEADERS + [f for _r, f, _c in extra]
    lines = ["\t".join(keep)]
    for r in line_rows:
        lines.append("\t".join(_val(r, col) for col in keep))
    tsv = out_dir / f"nds_order_log_src_{target.isoformat()}.csv"
    tsv.write_text("\n".join(lines), encoding="utf-16")
    with _house.column_profile(keep, friendly,
                               optional_raw={"Type", "Next Up", "Ported From",
                                             "Rep Tier Bonus Amount"}
                               | {raw for raw, _f, _c in extra},
                               rep_tab_columns=rep_tab_columns,
                               rep_tab_display=rep_tab_display,
                               text_raw=tuple(text_columns)):
        return _house.csv_to_xlsx(tsv, out_dir, owner=owner), len(line_rows)


def _render_status_orders(owner, header, rows, target, out_dir, keyword, label, slug):
    """Order rows whose status contains `keyword` (cancels -> 'cancel',
    disconnects -> 'disconnect'), rendered with the SAME house layout every other
    office's Canceled Orders board uses (canceled_orders.render) so it looks
    identical — just fed NDS order data mapped onto its column keys."""
    from automations.canceled_orders.render import render as _house_render
    st_i = _find(header, "dtr status", "order status", "status")
    rep_i = _find(header, "rep")
    cust_i = _find(header, "customer name")
    odate_i = _find(header, "sp.order date", "order date")
    sdate_i = _find(header, "status date")
    spm_i = _find(header, "sp.spm number", "spm number", "spm")
    # Wireless columns (Raf's Loom, 2026-08-22: the board must say WHAT was
    # canceled — package, phone vs tablet, port vs new + from where, and the
    # customer's number — like the order log does). All present in the NDS-SN
    # ORDERLOG export.
    pkg_i = _find(header, "package")
    ptype_i = _find(header, "product type (broken out)", "product type")
    dev_i = _find(header, "spe.wireless type", "wireless type")
    tntype_i = _find(header, "spe.tn type", "tn type")
    carrier_i = _find(header, "spe.port carrier", "port carrier")
    tn_i = _find(header, "spe.tn", "customer phone", "phone")
    # Only NEWLY canceled/disconnected orders — those whose Status Date (when the
    # order reached that status) is within the last _RECENT_STATUS_DAYS. The pull
    # window is two weeks (for Rep Activations), so without this the board would
    # list every cancel in that window every day (Megan 2026-08-07: "showing too
    # many"). The house Canceled Orders board shows only new-since-last-run rows;
    # a recent Status-Date window is the same intent without a dedup store.
    import datetime as _dt
    cutoff = target - _dt.timedelta(days=_RECENT_STATUS_DAYS)

    def _recent(r) -> bool:
        raw = _cell(r, sdate_i)
        if not raw:
            return False
        for fmt in ("%m/%d/%Y", "%-m/%-d/%Y", "%Y-%m-%d"):
            try:
                return _dt.datetime.strptime(raw, fmt).date() >= cutoff
            except ValueError:
                continue
        try:                              # last resort: dateutil via pandas
            import pandas as _pd
            d = _pd.to_datetime(raw, errors="coerce")
            return (not _pd.isna(d)) and d.date() >= cutoff
        except Exception:  # noqa: BLE001
            return False

    hits = [r for r in rows
            if keyword in _cell(r, st_i).lower() and _recent(r)]
    # The crosstab emits one row PER MEASURE ("Unit Count" + "Sales (All)")
    # per line — the duplicate rows in Raf's Loom. Dedupe on what identifies a
    # LINE (SPM + its TN + status date); distinct lines of one order stay,
    # each with its own number/type.
    seen: set = set()
    lines = []
    for r in hits:
        k = (_cell(r, spm_i), _cell(r, tn_i), _cell(r, sdate_i),
             _cell(r, cust_i))
        if k in seen:
            continue
        seen.add(k)
        lines.append(r)

    def _port(r) -> str:
        t = _cell(r, tntype_i).lower()
        if t == "port":
            # carrier names run long ("VERIZON WIRELESS-TSI…") — keep the
            # recognizable head so the column never bleeds into its neighbor.
            car = _cell(r, carrier_i).split(",")[0].strip()[:16]
            return f"port ({car})" if car else "port"
        return t or ""

    house_rows = [{
        "Rep": _cell(r, rep_i), "Customer Name": _cell(r, cust_i),
        "Package": _cell(r, pkg_i), "Type": _cell(r, ptype_i),
        "Device": _cell(r, dev_i), "Port / New": _port(r),
        "Customer #": _cell(r, tn_i),
        "SPM #": _cell(r, spm_i), "Order Date": _cell(r, odate_i),
        "Status Date": _cell(r, sdate_i),
    } for r in lines]
    # Wireless layout — what was canceled and whose number it was, per line.
    nds_cols = [
        ("Rep", 130), ("Customer Name", 130), ("Package", 150),
        ("Type", 90), ("Device", 70), ("Port / New", 170),
        ("Customer #", 105), ("SPM #", 125), ("Order Date", 90),
        ("Status Date", 90),
    ]
    out = out_dir / f"nds_{slug}_{target.isoformat()}.png"
    core = label.split(" ", 1)[1] if " " in label else label
    noun = "disconnected" if slug == "disconnects" else "canceled"
    return (_house_render(house_rows, out, title=f"{owner} — {core}",
                          cols=nds_cols,
                          empty_note=f"No new Local Office {noun} orders."),
            len(lines))


# Row fill per line status on the Pending Orders board. Red = the rep has to
# act (same two as the red font on Rep Activations); green = phone is in the
# customer's hands, so it should activate any day; yellow = on its way.
_PENDING_FILLS = {"pending valid payment": "F8D7DA", "porting issue": "F8D7DA",
                  "delivered": "D9EAD3", "shipped": "FFF2CC"}
# Past this many lines a board splits into parts (whole reps per part), so
# each image still reads on a phone. A busy office has 140+ pending lines.
_PENDING_ROWS_PER_IMAGE = 40


def _pending_rows(header, rows, target):
    """One entry per PENDING line — the same lines Rep Activations counts as
    Pending (not Posted / Canceled / Disconnected), one row per line item."""
    rep_i = _find(header, "rep")
    st_i = _find(header, "dtr status", "order status", "status")
    spe_i = _find(header, "spe.status")
    cust_i = _find(header, "customer name")
    tn_i = _find(header, "spe.tn", "customer phone")   # same # the Order Log shows
    pkg_i = _find(header, "package")
    wt_i = _find(header, "spe.wireless type", "wireless type")
    pt_i = _find(header, "product type (broken out)", "product type")
    odate_i = _find(header, "sp.order date", "order date")
    spm_i = _find(header, "sp.spm number", "spm number", "spm")
    out = []
    for r in _one_row_per_line(header, rows):
        if _house_status(_cell(r, st_i)) in ("active", "canceled", "disconnected"):
            continue
        od = _parse_date(_cell(r, odate_i))
        wt = _cell(r, wt_i)
        out.append({
            "rep": _cell(r, rep_i) or "(no rep)",
            "customer": _cell(r, cust_i),
            "phone": _cell(r, tn_i),
            "package": _cell(r, pkg_i),
            "device": _cell(r, pt_i) if (not wt or wt.lower() == "unknown") else wt,
            "status": _cell(r, spe_i) or _cell(r, st_i) or "Pending",
            "order_date": od,
            "days": (target - od).days if od else None,
            "spm": _cell(r, spm_i),
        })
    return out


def _render_pending_orders(owner, header, rows, target, out_dir):
    """Pending wireless lines grouped by rep, drawn by the same renderer as
    Carlos's Pending Orders (box_order_log.pending_png). Returns
    ([png, ...], line_count) — more than one png past _PENDING_ROWS_PER_IMAGE."""
    from automations.box_order_log import pending_png
    from automations.box_order_log import pending as bp
    cols = ("Customer Name", "Phone", "Package", "Device", "Status",
            "Order Date", "Days Waiting", "SPM #")

    class _Row:                       # the shape pending_png / by_rep read
        def __init__(self, d):
            od = d["order_date"]
            self.cells = (d["customer"], d["phone"], d["package"], d["device"],
                          d["status"], od.strftime("%m/%d/%Y") if od else "",
                          "" if d["days"] is None else str(d["days"]), d["spm"])
            self.status = d["status"].lower()
            self.history = ()
            self.rep, self.sale_date = d["rep"], od
            self.fields = {"Rep Name": d["rep"], "Business Name": d["customer"]}

    lines = [_Row(d) for d in _pending_rows(header, rows, target)]
    n = len(lines)
    reps = bp.by_rep(lines)
    parts, cur, cur_n = [], [], 0     # whole reps per part, never split a rep
    for rep, rr in reps:
        if cur and cur_n + len(rr) > _PENDING_ROWS_PER_IMAGE:
            parts.append(cur)
            cur, cur_n = [], 0
        cur.append((rep, rr))
        cur_n += len(rr)
    parts.append(cur)
    sub = ("{} pending wireless line{} as of {} — posted and canceled left "
           "out. Red = Pending Valid Payment / Porting Issue (rep must act), "
           "green = Delivered, yellow = Shipped."
           .format(n, bp.plural(n), f"{target:%B} {target.day}, {target.year}"))
    slug = "_".join(owner.lower().split())
    outs = []
    for i, part in enumerate(parts, 1):
        prows = [x for _rep, rr in part for x in rr]
        tag = f" ({i} of {len(parts)})" if len(parts) > 1 else ""
        work = {"today": target, "count": len(prows), "columns": cols,
                "title": f"{owner} — Pending Orders{tag}",
                "subtitle": sub,
                "color_fn": lambda st, _h: _PENDING_FILLS.get(st, ""),
                "sections": [{"key": "p", "title": None, "rows": prows,
                              "reps": part,
                              "empty_note": "Nothing pending — every line is "
                                            "posted or closed."}]}
        suffix = f"_{i}" if len(parts) > 1 else ""
        out = out_dir / f"nds_pending_orders_{slug}_{target.isoformat()}{suffix}.png"
        outs.append(pending_png.render(work, out))
    return outs, n


# Activation bands — the SAME floors Carlos's B2B board uses
# (vantura_churn.fill.BANDS), so the colors mean the same thing in both offices.
_ACT_WINDOWS = (("0-30 Day", 0, 30), ("31-60 Day", 31, 60))
_ACT_BANDS = {"0-30 Day": ((0.75, "Green"), (0.65, "Yellow"), (0.0, "Red")),
              "31-60 Day": ((0.80, "Green"), (0.70, "Yellow"), (0.0, "Red"))}
ACT_LOOKBACK_DAYS = 60


def _parse_date(raw: str) -> dt.date | None:
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def activation_by_rep(header, rows, target):
    """{rep: {window: (activated, sold)}} plus an "__office__" entry.

    One LINE = one 'Unit Count' row (the crosstab repeats every line once per
    measure). Activated = the line has a DTR Active Date — it turned on, even if
    it was disconnected later (checked against Tableau's NDS ACTIVATIONRATES for
    Khalil 2026-10-05: 0-7 days 72/257 here vs 73/259 there)."""
    rep_i = _find(header, "rep")
    meas_i = _find(header, "measure names")
    odate_i = _find(header, "sp.order date", "order date")
    act_i = _find(header, "dtr active date")
    if None in (rep_i, odate_i, act_i):
        raise RuntimeError("NDS ORDER LOG is missing Rep / Order Date / "
                           f"DTR Active Date columns: {header}")
    out: dict = {}
    for r in rows:
        if meas_i is not None and _cell(r, meas_i).lower() != "unit count":
            continue
        d = _parse_date(_cell(r, odate_i))
        if d is None:
            continue
        age = (target - d).days
        for name, lo, hi in _ACT_WINDOWS:
            if lo <= age <= hi:
                activated = 1 if _cell(r, act_i) else 0
                for who in (_cell(r, rep_i) or "(no rep)", "__office__"):
                    a, n = out.setdefault(who, {}).get(name, (0, 0))
                    out[who][name] = (a + activated, n + 1)
    return out


# Tableau's own NDS activation view — owner level, buckets 0-7 / 8-14 / 15-30 /
# 30-60 / 60+ Days. The OFFICE TOTAL row comes from here, the way Carlos's B2B
# board takes its total from ATTTRACKER-B2B ACTIVATIONRATES. Why not the order
# log: on 2026-10-05 Carlos compared Khalil's total to Tableau and it was off —
# the order log carries far fewer of the older lines (31-60: 276 sold there vs
# 673 in this view; an Aug 5-Sep 4 pull alone still gave 281, so it is not our
# window). Recent windows agree (0-7: 257 vs 259), so rep rows stay order-log.
ACT_VIEW_CSV = ("https://us-east-1.online.tableau.com/t/sci/views/"
                "DropshipV_2/ACTIVATIONRATES.csv?:refresh=yes")
_TOTAL_BUCKETS = {"0-30 Day": ("0-7 Days", "8-14 Days", "15-30 Days"),
                  "31-60 Day": ("30-60 Days",)}


def _office_totals(owner: str, verbose: bool = False) -> dict:
    """{window: (activated, sold)} for one owner from the NDS ACTIVATIONRATES
    view (pulled once a day, shared by every office). {} if unavailable."""
    today = dt.date.today().isoformat()
    cache = Path(tempfile.gettempdir()) / f"nds_activationrates_{today}.csv"
    if not (cache.exists() and cache.stat().st_size > 200):
        try:
            with tableau_session(verbose=verbose) as page:
                r = page.context.request.get(ACT_VIEW_CSV, timeout=300_000)
                body = r.body() or b""
            if r.status != 200 or len(body) < 200:
                print(f"[nds_orderlog:activation_rate] ACTIVATIONRATES export "
                      f"status={r.status} bytes={len(body)}", flush=True)
                return {}
            cache.write_bytes(body)
        except Exception as e:  # noqa: BLE001
            print(f"[nds_orderlog:activation_rate] ACTIVATIONRATES pull failed: {e}",
                  flush=True)
            return {}
    grid = _read_csv(cache)
    if not grid:
        return {}
    h = grid[0]
    own_i, b_i = _find(h, "owner & office"), _find(h, "sales date bucket")
    a_i, n_i = _find(h, "activated wireless lines"), _find(h, "wireless lines")
    if n_i == a_i:   # 'wireless lines' substring-matches the activated column
        n_i = next((i for i, x in enumerate(h)
                    if _norm_h(x) == "wireless lines"), None)
    if None in (own_i, b_i, a_i, n_i):
        print(f"[nds_orderlog:activation_rate] ACTIVATIONRATES header changed: {h}",
              flush=True)
        return {}
    want = _norm_owner(owner)
    by_bucket = {}
    for r in grid[1:]:
        if _norm_owner(_cell(r, own_i)) != want:
            continue
        try:
            by_bucket[_cell(r, b_i)] = (int(_cell(r, a_i).replace(",", "")),
                                        int(_cell(r, n_i).replace(",", "")))
        except ValueError:
            continue
    out = {}
    for window, buckets in _TOTAL_BUCKETS.items():
        got = [by_bucket[b] for b in buckets if b in by_bucket]
        if len(got) == len(buckets):
            out[window] = (sum(a for a, _ in got), sum(n for _, n in got))
    return out


def _render_activation_rate(owner, header, rows, target, out_dir):
    from automations.b2b_metrics.rep_boards import render_table_png
    data = activation_by_rep(header, rows, target)
    cols = [w[0] for w in _ACT_WINDOWS]

    def _cellfor(window, an):
        if not an or not an[1]:
            return {}
        a, n = an
        rate = a / n
        color = next(c for floor, c in _ACT_BANDS[window] if rate >= floor)
        # rep_boards prints '(disc/act)' — feed it activated/sold.
        return {"disc": str(a), "act": str(n),
                "rate": f"{round(rate * 100, 1)}%", "color": color}

    office = data.pop("__office__", {})
    tableau = _office_totals(owner)
    for c in cols:   # Tableau's total wins; order-log total only as a fallback
        if c in tableau:
            office[c] = tableau[c]
        else:
            print(f"[nds_orderlog:activation_rate] {owner}: no Tableau total for "
                  f"{c} — using the order-log total", flush=True)
    table = [("Office Total (all reps)", "", True,
              {c: _cellfor(c, office.get(c)) for c in cols})]
    for rep in sorted(data, key=lambda k: k.lower()):
        table.append((rep, "", False,
                      {c: _cellfor(c, data[rep].get(c)) for c in cols}))
    slug = "_".join(owner.lower().split())
    out = out_dir / f"nds_activation_rate_{slug}_{target.isoformat()}.png"
    render_table_png(
        "ACTIVATION RATES BY REP",
        f"{owner} — {target.strftime('%B')} {target.day}, {target.year} "
        "(wireless lines activated/sold; office total = Tableau Activation Rates)",
        cols, table, out)
    return out, len(table) - 1


def _post_as_letters(xlsx: Path, target: dt.date) -> bool:
    """Too big for Slack's phone preview -> Raf's letter posts in this office's
    channel (Eve 2026-11-01). False = post the single file as usual. A letter
    post that fails raises, so the run shows red instead of a false green."""
    from automations.uploaded import order_log as _house
    channel = os.environ.get("METRICS_CHANNEL_ID", "")
    if not channel or not _house.too_big_for_phone(xlsx):
        return False
    failures: list = []
    if not _house._post_letter_threads(xlsx, target, failures, channel):
        return False
    if failures:
        raise RuntimeError("; ".join(failures))
    return True


def _render_team_leaderboard(owner, csv_path, target, out_dir):
    """The owner's Team Leaderboard page (Khalil 2026-12-17). Counted by
    nds_metrics.owner_leaders.read -- the code that draws his page in Carlos's
    NDS Metrics thread -- so both show the same numbers: Monday = the week that
    just closed (Mon-Sun), Tuesday on = this week to date; customers = tier
    orders, lines sold = apps, revenue = base comp at the SOW rates. This
    pull's window (last Sunday .. this Saturday) always holds that week.
    -> (png, reps). (None, 0) = he is on the export with no sale this week
    (a proven zero); not on the export at all raises -- never a blank page."""
    from automations.nds_metrics import leaderboard as LB
    from automations.nds_metrics import owner_leaders as OL
    from automations.nds_metrics.run import tier_bands
    from automations.office_metrics.owner_match import accepted_spellings
    log = lambda m: print(m, flush=True)  # noqa: E731
    # The office's name first, then its ICD Aliases spellings: Tableau spells
    # some owners differently ('ZAID ARABYAT' for Zaid Arabiyat, 12/17 dry run).
    tries = [owner] + sorted(a for a in accepted_spellings(owner)
                             if a and a.lower() != owner.lower())
    owners: list = []
    for q in tries:
        monday, asof, owners, _missing = OL.read([q], target, log=log, nds_path=csv_path)
        if owners:
            break
    if not owners:
        raise RuntimeError(f"{owner} is not on the NDS ORDER LOG export (tried "
                           f"{', '.join(tries)}) -- no Team Leaderboard (not "
                           f"posting a blank one)")
    label, reps = owner, owners[0]["reps"]     # the office's own spelling on the page
    if not reps:
        return None, 0
    out = out_dir / OL.file_name(label, target)
    LB.render(reps, monday, LB.through_day(target, asof), target.weekday() == 0, out,
              thresholds=[thr for thr, _rate in tier_bands()], kicker=OL.kicker(label))
    return out, len(reps)


def run(owner: str, board: str, *, target: dt.date | None = None,
        dry_run: bool = False, out_dir: Path | None = None,
        verbose: bool = False) -> int:
    target = target or dt.date.today()
    out_dir = out_dir or (Path(__file__).resolve().parents[2] / "output"
                          / "nds_orderlog")
    out_dir.mkdir(parents=True, exist_ok=True)
    label, emoji = BOARDS[board]
    csv_path = pull(verbose=verbose,
                    days=ACT_LOOKBACK_DAYS if board == "activation_rate" else None)
    header, rows = load(csv_path, owner)
    rows = _wireless(rows, header)
    print(f"[nds_orderlog:{board}] {owner} — {len(rows)} wireless order row(s)",
          flush=True)
    # Diagnostics that help confirm the cancel/date fields without another pull.
    st_i = _find(header, "dtr status", "order status", "status")
    if st_i is not None:
        vals = sorted({_cell(r, st_i) for r in rows if _cell(r, st_i)})
        print(f"[nds_orderlog:{board}] DTR/Order status values: {vals}", flush=True)

    is_file = False        # order_log posts an .xlsx file; the rest post images
    if board == "rep_summary":
        img, count = _render_rep_summary(owner, header, rows, target, out_dir), len(rows)
    elif board == "activation_rate":
        img, count = _render_activation_rate(owner, header, rows, target, out_dir)
    elif board == "order_log":
        _cols, _disp = _OWNER_REP_TABS.get(owner, (None, None))
        img, count = _render_order_log(owner, header, rows, target, out_dir,
                                       rep_tab_columns=_cols,
                                       rep_tab_display=_disp)
        is_file = True
    elif board == "pending_orders":
        imgs, count = _render_pending_orders(owner, header, rows, target, out_dir)
        img = imgs[0]
    elif board == "team_leaderboard":
        img, count = _render_team_leaderboard(owner, csv_path, target, out_dir)
    else:  # cancels or disconnects — status-keyword filtered order lists
        img, count = _render_status_orders(owner, header, rows, target, out_dir,
                                           _STATUS_KEYWORD[board], label, board)
    extra_imgs = imgs[1:] if board == "pending_orders" else []
    print(f"[nds_orderlog:{board}] rendered {count} row(s) -> {img}"
          + (f" (+{len(extra_imgs)} more part(s))" if extra_imgs else ""),
          flush=True)

    # No rows on Cancels / Disconnects: post a "No new ... orders" one-liner (like
    # every other metric's no-data notice), NOT a blank image and NOT skipped —
    # so the reply matches the header line. Order Log always has his volume.
    empty_note = None
    if board in ("cancels", "disconnects") and count == 0:
        noun = "canceled" if board == "cancels" else "disconnected"
        empty_note = (f"{label} — {target.strftime('%b')} {target.day} "
                      f"— No new {noun} orders")
    if board == "team_leaderboard" and count == 0:
        empty_note = (f"{label} — {target.strftime('%b')} {target.day} "
                      f"— No sales yet this week")

    if dry_run:
        print(f"[nds_orderlog:{board}] --dry-run — "
              f"{'would post: ' + empty_note if empty_note else 'rendered only'} "
              f"— NO post.", flush=True)
        return 0

    comment = f"{label} — {target.strftime('%b')} {target.day}"
    # One-day re-post of the new Rep Activations format (Megan 2026-10-11): the
    # 5am boards went out in the old layout, so today's --only re-run carries a
    # note and the old reply stays. Date-gated so it can never tag a later post.
    # Never post loose in the channel: no thread today -> skip this office.
    if board == "rep_summary" and target == _UPDATED_NOTE_DAY:
        from automations.shared import slack_metrics_post as _smp
        if not _smp.find_metrics_thread_ts(_smp._client(), target):
            print(f"[nds_orderlog:{board}] no Metrics thread today — "
                  f"NOT posting the updated board", flush=True)
            return 1
        comment = f"🔄 *THIS IS UPDATED FORMATTING* — {comment}"
    if empty_note:
        from automations.shared.slack_metrics_post import post_reply_text_only
        resp = post_reply_text_only(empty_note, react_emoji=emoji)
    elif is_file and _post_as_letters(Path(img), target):
        print(f"[nds_orderlog:{board}] ✅ Posted as letter posts", flush=True)
        return 0
    elif is_file:      # Order Log — the house color-coded .xlsx, like every office
        from automations.shared.slack_metrics_post import post_reply_with_file
        resp = post_reply_with_file(Path(img), comment=comment, react_emoji=emoji)
    else:
        from automations.shared.slack_metrics_post import post_reply_with_image
        n_parts = 1 + len(extra_imgs)
        part = f" (1 of {n_parts})" if extra_imgs else ""
        resp = post_reply_with_image(Path(img), comment=comment + part,
                                     react_emoji=emoji)
        # Pending Orders past one image: the rest follow as their own replies.
        for i, more in enumerate(extra_imgs, 2):
            if not resp.get("ok"):
                break
            resp = post_reply_with_image(Path(more),
                                         comment=f"{comment} ({i} of {n_parts})")
    print(f"[nds_orderlog:{board}] {'✅ Posted' if resp.get('ok') else '⚠ '+str(resp)}",
          flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="office_metrics.nds_orderlog")
    ap.add_argument("--owner", required=True)
    ap.add_argument("--board", choices=list(BOARDS), default="order_log")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--live", action="store_true")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    return run(args.owner, args.board, dry_run=not args.live, verbose=args.verbose)


if __name__ == "__main__":
    sys.exit(main())
