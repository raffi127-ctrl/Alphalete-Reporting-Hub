"""Vantura Weekly Payroll — scheduled prep run (Lucy 2, Wednesday 11:00 CT).

Automates the DETERMINISTIC prep half of the weekly Vantura commission/payroll
runbook so that when Carlos sits down the week is already pulled, loaded, and
refreshed and he only has to enter that week's judgement inputs and print.

Reuses the existing Lucy 2 routes (do NOT rebuild these):
  * Tableau crosstab download  -> automations.vantura_churn.cdp_pull
    (real-Chrome-over-CDP; the B2B server won't export under patchright)
  * Vantura board auth + write  -> automations.recruiting_report.fill.open_by_key
    (same SHEET_ID as vantura_churn; same gspread client)
  * "as Lucy" Slack delivery    -> automations.shared.slack_metrics_post

WHAT THIS RUN DOES (automatable, no human judgement):
  1. Compute week ending (the Sunday AFTER the DD Saturday).
  2. Pull the "ICD dd Detail" crosstab (Direct Deposit ICD VIEW -> DD DETAIL,
     Owner: Carlos) from Tableau.
  3. Load the rows into the RAW tab: append below last week, stamp Week Ending
     in column A, re-hide RAW. Report the row range used.
  4. Set Commission!B1 to the week ending.
  5. Re-point the per-campaign P&L formulas to this week's RAW range.
  6. Trigger "Refresh commission sheets", read the sync summary, run the
     read-only P&L checks (orphan payouts + campaign reconciliation).
  7. DM Carlos as Lucy: week loaded, RAW row range, sync summary, checks.

WHAT THIS RUN DELIBERATELY DOES NOT DO (human-only / money / irreversible):
  * bonuses / no-pay / rate changes  -> weekly judgement, only Carlos knows them
  * final verify + Print commission pack (PDF)
  * Lock the week -> already auto-locks Thursday ~11am CT via the board's own
    Apps Script cloud trigger; nothing to do here.

SAFETY (mirrors vantura_churn + CLAUDE.MD "Eve rules"):
  * --dry-run is the DEFAULT. It computes, pulls, and PRINTS what it would do;
    it writes NOTHING to the board and sends no Slack.
  * --sandbox writes to a duplicate board (SANDBOX_SHEET_ID) for testing.
  * --live is required to touch the real board, and is gated further below.
  * product->campaign mapping and the per-campaign formulas are the payroll
    correctness core. They were read back VERBATIM from the live WE 7/5 block
    (CH157/CH164/CH171/CH184, 2026-07-15) and parameterized on (RAW range,
    block column) — but a --live run still MUST be preceded by a --sandbox
    verification on a duplicated board. See PAYROLL_RUNBOOK.md for the spec.

  python -m automations.vantura_payroll.run                 # dry-run (default)
  python -m automations.vantura_payroll.run --sandbox        # write to test board
  python -m automations.vantura_payroll.run --live           # write to real board
  python -m automations.vantura_payroll.run --week 2026-07-12 # override week ending
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

REPORT_ID = "vantura-payroll"


def _find_repo_root() -> Path:
    """Repo root, independent of where this file lives — works both as the
    tracked module (automations/vantura_payroll/run.py) AND when the shared
    library materializes it under automations/uploaded/_shared/."""
    here = Path(__file__).resolve()
    for anc in here.parents:
        if (anc / "automations" / "day_orchestrator").is_dir():
            return anc
    return here.parents[2]


REPO_ROOT = _find_repo_root()

# Live Vantura Master Sales Board (same board vantura_churn writes to).
SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"
# A duplicated test board for --sandbox. TODO: fill in once Carlos makes a copy
# (CLAUDE.MD: build against a duplicated Sheet until "use the real Sheet").
SANDBOX_SHEET_ID = ""

# The product -> campaign mapping from the runbook (section 6). Kept here so the
# P&L split is codified, not "in chat memory". Sanity-check against the runbook.
CAMPAIGN_MAP = {
    "base": ["Energy Enrollment", "RES Pilot Program", "Lead Disposition Bonus",
             "BasePowerRES $200 (blank description)"],
    "box": ["BF 1", "BF 2", "Term Length Bonus", "kWH Bonus"],
    # b2b = everything else (AT&T / CRU / IRU + MCOE + Next Up + Roadtrip +
    #       Tiered/Rep Volume bonuses). Captain's bonus is EXCLUDED from gross.
}

# Who gets the "as Lucy" kickoff DM. EMPTY since 2026-12-30 — Carlos: "stop
# sending me these payroll messages im not understanding what its suppose to
# be". The run still loads, refreshes, ties out and logs the same summary; it
# just DMs nobody. Put a Slack user id back here to turn it on again
# (Carlos U046G04P5LG, Maud U045USN7NCD).
DM_RECIPIENTS: list[str] = []


def _log(msg: str) -> None:
    print(f"[{dt.datetime.now().replace(microsecond=0).isoformat()}] {msg}",
          flush=True)


def week_ending(today: dt.date | None = None) -> dt.date:
    """The board's week ending = the Sunday AFTER the DD Saturday. Run on a
    Wednesday, the just-completed payroll week ends the Sunday 3 days ago."""
    today = today or dt.date.today()
    # weekday(): Mon=0..Sun=6. Most recent Sunday on/before today.
    return today - dt.timedelta(days=(today.weekday() + 1) % 7)


# --------------------------------------------------------------------------
# Steps 2-6 — implemented against the reused routes. The board-WRITE internals
# (RAW layout, per-campaign formulas) are stubbed until verified in --sandbox;
# they raise rather than guess, so a --live run can never write a wrong number.
# --------------------------------------------------------------------------

# RAW column layout (verified read-only 2026-07-15). Col A = week number; B-H =
# the paid-line fields; col I (Commission) is a spilling ARRAYFORMULA at I2 — we
# NEVER write it. Target header -> the source-xlsx header(s) we accept for it.
# First aliases are the export's REAL headers per the payroll runbook (REP.Full
# Name, cl.Description, …); later ones are fuzzy fallbacks. Sale/Act date
# headers are unconfirmed — a miss fails loud and prints the real headers.
RAW_TARGETS = {
    "B": ("Rep Name", ("rep.full name", "rep.name", "rep name", "rep", "icd name")),
    "C": ("Sale Date", ("cl.sale date", "sale date", "sold date")),
    "D": ("Activation Date", ("cl.activation date", "activation date", "activated")),
    "E": ("Description", ("cl.description", "description")),
    "F": ("Description Detail", ("cl.description detail", "description detail", "detail")),
    "G": ("Customer Name", ("cl.customer name", "customer name", "customer")),
    "H": ("Total $ to ICD", ("total $ to icd", "total $", "dd")),
    # 2026-08-06: the DD export blanks Description for every bonus and moved the
    # name to Product, so a description-keyed campaign split silently mis-sorts.
    # Campaign__c is the field Tableau's own B2B-ATT-SBS / B2B-BOX-Energy /
    # RES-BASE POWER-Energy columns use — split on THAT, never on text.
    "J": ("Campaign", ("cl.campaign__c", "campaign__c", "campaign")),
    "K": ("Product", ("cl.product", "product")),
}
# OPTIONAL targets (2026-08-27, Carlos: reps get full sale detail). Missing
# headers here WARN and load blank instead of failing the payroll run — the
# money columns above stay fail-loud. Category also re-identifies the
# Lead Disposition lines Tableau now sends with every text field blank.
RAW_TARGETS_OPT = {
    "L": ("Commission Type", ("cl.commission type", "commission type")),
    "M": ("Category", ("cl.category", "category")),
    "N": ("Tier", ("cl.tier", "tier")),
}
# Campaign__c value -> P&L bucket. Anything unmapped fails the reconciliation
# check rather than silently landing in B2B.
CAMPAIGN_C = {"B2B-ATT-SBS": "B2B", "B2B-BOX-Energy": "BOX",
              "RES-BASE POWER-Energy": "Base"}
RAW_FIRST_DATA_ROW = 2

# The P&L tab. Each week = a 3-column block (Brought In / Got Paid / Profit)
# headed "WE m/d" in row 1; rep rows 3-152; the campaign summary blocks sit
# below (~rows 154-210), located by their labels — never by hardcoded rows.
PNL_TAB = "Copy of Carlos PNL 2026"
PNL_REP_FIRST, PNL_REP_LAST = 3, 195  # +24 rows inserted 9/6 (9 new reps + 15 spares)
# PNL_REP_LAST is only a sanity fallback since 10/1: the z-EXTRA replenisher in
# Payroll.gs inserts roster rows whenever spares run low, so the real bottom is
# found live each run (the stale constant is how 8 paid reps fell off the P&L
# the week of 9/27).


def _pnl_rep_last(pnl, log=_log) -> int:
    """Bottom row of the rep roster, found live: the last row (from 3 down)
    before the first row whose A, D and E cells are all blank."""
    grid = pnl.get(f"A{PNL_REP_FIRST}:E400")
    last = PNL_REP_FIRST - 1
    for i, row in enumerate(grid, start=PNL_REP_FIRST):
        a = str(row[0]).strip() if len(row) > 0 else ""
        d = str(row[3]).strip() if len(row) > 3 else ""
        e = str(row[4]).strip() if len(row) > 4 else ""
        if not a and not d and not e:
            break
        last = i
    if last < PNL_REP_FIRST:
        raise RuntimeError(
            "P&L: could not locate the rep roster (rows 3+ all blank?)")
    if last != PNL_REP_LAST:
        log(f"P&L roster bottom: row {last} "
            f"(constant {PNL_REP_LAST} is stale — roster grew)")
    return last


def _week_num(week: dt.date) -> float:
    """Board week label as the number it's stored as (July 5 -> 7.5, 12th -> 7.12)."""
    return float(f"{week.month}.{week.day}")


# The DD DETAIL crosstab source (confirmed 2026-07-15 from Carlos's Tableau
# history; the view Carlos calls "DD Detail by Rep"). The unattended CDP pull
# needs a Tableau session on the runner machine (ownerville storage_state, like
# vantura_churn) — Lucy 2's session-holder keeps it warm.
DD_DETAIL_URL = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
                 "DirectDepositICDVIEWVersion2_0/DDDETAIL?:iid=1")
DD_DETAIL_SHEET = "ICD dd Detail"

# ---- Raf-owner DD slice (Carlos 2026-10-07) -------------------------------
# The AT&T NDS program pays through Raf's ICD, so those reps' DD lines live
# under HIS owner filter — Carlos's default pull never sees them (that's how
# Eduardo Alvarez's 9.27 apps went unpaid). Each week we pull the same DD
# DETAIL view sliced to Raf's owner, keep ONLY the reps on the allowlist
# below, dedupe against rows already in the week's RAW block, and append.
# Any failure here warns in the kickoff DM and never blocks the main payroll.
# Allowlist maintained by Carlos (sent 10/7); names match by token subset so
# "Jorge Gramajo" still hits the board's "Jorge Luis Gramajo".
# SWEEP OFF 2026-11-16: Carlos approved the ORG DD sweep only through the
# WE 11/8 load (extended 10/28); allowlist emptied so _load_raf_extra
# short-circuits ("DISABLED"). The 16 names, if it ever comes back:
# Jorge Gramajo, Rodolfo Bazan, Christian Perez, Jose Pimentel Lugo,
# Nicholas Smedra, Aaron De La Torre, Diego Del Pozo Borres, Yariel Caban,
# Eduardo Alvarez, Fernando Salazar, Gavin Natividad, Andrew De La Torre,
# Danniel Alvarenga, Luis Servellon, Jacob Ortega, Sebastian Avellaneda.
RAF_DD_REPS = ()
# Exact value of the DD DETAIL Owner quick-filter for Raf's slice, and the
# filter's field name as the URL param. A value that matches no member resets
# EVERY filter on the view (blank board, empty export) — the loader detects
# both that and an ignored param and warns instead of loading garbage.
# The org-wide DD view (same workbook, ALL owners — the view Carlos calls
# "Raf's direct deposit"). The personal DDDETAIL view above only ever returns
# Carlos's own ICD; pay_structure/dd_pull.py has pulled this ORG view for
# months. Unfiltered it defaults to the LATEST DD week(s) — exactly the
# payroll window.
ORG_DD_URL = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
              "DirectDepositICDVIEWVersion2_0/DDDETAILORG?:iid=1")
ORG_DD_SHEET = "ORG DD Detail"


def _rep_tokens(name: str) -> frozenset:
    import re as _re
    s = str(name).lower().replace("-", " ")
    return frozenset(_re.sub(r"[^a-z ]", "", s).split())


def _on_allowlist(rep: str) -> bool:
    t = _rep_tokens(rep)
    if len(t) < 2:   # a one-token name would subset-match half the list
        return False
    return any(a <= t or t <= a for a in _RAF_TOKENS)


_RAF_TOKENS = tuple(_rep_tokens(n) for n in RAF_DD_REPS)


def _pull_icd_dd_detail(week: dt.date, log=_log) -> Path:
    """Download this week's ICD dd Detail crosstab from Tableau — unattended.

    The SAME production route Carlos's other Lucy 2 reports use (vantura_churn):
    real Chrome over CDP, authenticated by the runner's seeded ownerville
    Tableau session. Needs no human on a provisioned Lucy 2; on an un-seeded
    machine it fails fast at the auth step (expected). Manual override: --file.
    """
    out = (REPO_ROOT / "output" / "vantura_payroll" /
           f"ICD dd Detail {week.isoformat()}.xlsx")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()  # a stale file must never satisfy the exists() check below
    log(f"pulling DD DETAIL crosstab from Tableau -> {out}")
    from automations.vantura_churn import cdp_pull
    cdp_pull.download_views([(DD_DETAIL_URL, DD_DETAIL_SHEET, str(out))],
                            verbose=True, log=log)
    if not out.exists():
        raise FileNotFoundError("Tableau pull did not produce the export file.")
    log(f"pulled export: {out} ({out.stat().st_size:,} bytes)")
    return out


class StaleDD(RuntimeError):
    """Tableau has not published this week's DD yet — a HOLD, not a fault."""


def _hold_if_stale(xlsx: Path, week: dt.date, log=_log) -> None:
    """Refuse to load a DD export that hasn't reached this week's DD Saturday.

    The DD DETAIL view has no date filter from us — it shows its LATEST DD
    week. When Tableau hasn't published the new week, the export is last
    week's rows unchanged (2026-10-18: byte-for-byte the 10/11 pull, newest
    activation 10/10), and loading it would stamp last week's pay as this
    week's. Hold instead, the way the Order Log does. An export with no
    readable date says nothing and is let through (the column map still
    guards it). Override: pass --file with a known-good export."""
    from automations.shared import tableau_freshness as tf
    try:
        got = tf.newest_date(xlsx)
    except Exception:  # noqa: BLE001
        return
    newest = got[0] if isinstance(got, tuple) else got
    if not newest:
        return
    dd_saturday = week - dt.timedelta(days=1)
    if newest < dd_saturday - dt.timedelta(days=1):
        raise StaleDD(
            f"Tableau's DD DETAIL hasn't published week ending "
            f"{week.isoformat()} yet: its newest activation is "
            f"{newest.isoformat()}, it should reach {dd_saturday.isoformat()}. "
            "Nothing was loaded (it would be last week's DD again). Re-run once "
            "Tableau has the new week, or pass --file with a good export.")
    log(f"DD export is current: newest activation {newest.isoformat()}")


def _read_export(path: Path, log=_log) -> tuple[list[str], list[list]]:
    """Read the crosstab export -> (headers, data_rows). Handles BOTH formats
    (same as vantura_churn f2e21c3): a MANUAL download is a real .xlsx, but the
    AUTOMATED crosstab download saves UTF-16 tab-delimited CSV regardless of
    the file's extension — detect by zip magic bytes, never by name."""
    with open(path, "rb") as f:
        is_xlsx = f.read(4)[:2] == b"PK"
    if is_xlsx:
        from openpyxl import load_workbook
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        rows = [[("" if c is None else c) for c in r]
                for r in ws.iter_rows(values_only=True)]
        wb.close()
    else:
        import csv as _csv
        rows = None
        for enc in ("utf-16", "utf-8-sig", "utf-8"):
            try:
                with open(path, encoding=enc, newline="") as fh:
                    rows = list(_csv.reader(fh, delimiter="\t"))
                if rows and len(rows[0]) > 1:
                    break
            except Exception:
                continue
        if not rows or len(rows[0]) < 2:
            raise ValueError(
                f"could not parse {path.name} as .xlsx OR tab-delimited "
                "crosstab CSV — inspect the downloaded file.")
        log(f"parsed {path.name} as crosstab CSV ({len(rows)} raw rows)")
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    if not rows:
        raise ValueError(f"{path.name} has no rows")
    return [str(h).strip() for h in rows[0]], rows[1:]


def _map_columns(headers: list[str], log=_log) -> dict[str, int]:
    """Map each RAW target col -> source column index. Fail LOUD (never guess)
    if any target is unmatched — prints the source headers so we can adjust."""
    low = [h.lower() for h in headers]
    out, missing = {}, []
    for col, (name, aliases) in RAW_TARGETS.items():
        idx = next((i for i, h in enumerate(low) if h in aliases), None)
        if idx is None:
            idx = next((i for i, h in enumerate(low)
                        if any(a in h for a in aliases)), None)
        if idx is None:
            missing.append(f"{col} ({name})")
        else:
            out[col] = idx
    if missing:
        raise ValueError(
            "Could not map RAW column(s): " + ", ".join(missing) +
            "\nSource headers were: " + " | ".join(headers) +
            "\n-> update RAW_TARGETS aliases to match, then re-run.")
    # Optional detail columns: warn + load blank rather than block payroll.
    for col, (name, aliases) in RAW_TARGETS_OPT.items():
        idx = next((i for i, h in enumerate(low) if h in aliases), None)
        if idx is None:
            idx = next((i for i, h in enumerate(low)
                        if any(a in h for a in aliases)), None)
        if idx is None:
            log(f"WARN: optional column {col} ({name}) not in export — loading blank")
        else:
            out[col] = idx
    log("column map (RAW <- source header): " +
        ", ".join(f"{c}<-{headers[i]!r}" for c, i in out.items()))
    return out


def _load_raw(xlsx: Path, week: dt.date, *, write: bool, sheet_id: str, log=_log) -> tuple[int, int]:
    """Append the week's rows to RAW (cols A-H; col I ARRAYFORMULA auto-computes).
    Col A = week number. Returns (first_row, last_row). Dry-run previews only."""
    from automations.recruiting_report.fill import open_by_key
    headers, data = _read_export(xlsx, log=log)
    # Log EVERY source header, not just the mapped ones. The DD export keeps
    # gaining columns (2026-08-03: Commission Type / Category / Product), and a
    # bonus type that moves out of Description silently mis-splits the campaign
    # P&L instead of failing loud.
    # Chunked: the Lucy-2 queue truncates a long Result cell, so one 42-column
    # header list on a single line is unreadable from the mini.
    log("source headers: " + str(len(headers)))
    for _i in range(0, len(headers), 6):
        log(f"  hdr[{_i:02d}]: " + " | ".join(headers[_i:_i + 6]))
    cmap = _map_columns(headers, log=log)
    try:
        _e = cmap["E"]
        _blank = [r for r in data
                  if not str(r[_e] if _e < len(r) else "").strip()][:4]
        log(f"rows with a BLANK Description: "
            f"{sum(1 for r in data if not str(r[_e] if _e < len(r) else '').strip())}"
            f" of {len(data)}")
        for _n, r in enumerate(_blank[:2]):
            _pairs = [f"{h}={str(v)[:20]}" for h, v in zip(headers, r) if str(v).strip()]
            for _j in range(0, len(_pairs), 4):
                log(f"  bd{_n}[{_j:02d}]: " + " | ".join(_pairs[_j:_j + 4]))
    except Exception as _e2:  # noqa: BLE001 — diagnostics must never break the load
        log(f"  (blank-description probe skipped: {_e2!r})")
    wnum = _week_num(week)

    # The crosstab's first data row is Tableau's grand-total row (runbook §4.1)
    # — drop it, but only if it LOOKS like one (blank rep / a 'total' label), so
    # a layout change can never silently cost a real paid line OR double the
    # week by loading the total as data.
    if data:
        first = [str(c).strip() for c in data[0]]
        rep_i = cmap["B"]
        rep_val = first[rep_i] if rep_i < len(first) else ""
        if not rep_val or any("total" in c.lower() for c in first):
            log(f"skipped grand-total row: {[c for c in first if c][:4]}")
            data = data[1:]
        else:
            raise ValueError(
                "Expected the first data row to be Tableau's grand-total row "
                f"(blank rep or a 'total' label) but got rep={rep_val!r} — the "
                "crosstab layout changed; verify before loading.")

    sh = open_by_key(sheet_id)
    raw = sh.worksheet("RAW")
    colA = raw.get(f"A2:A{raw.row_count}", value_render_option="UNFORMATTED_VALUE")
    # i is 0-based from row 2, so a non-empty entry's sheet row is i+2. The new
    # week starts on the row right after the last stamped one (7.5 ended at
    # 1234 -> 7.12 starts at 1235; verified against the live board).
    last = max((i + 2 for i, r in enumerate(colA) if r and r[0] not in ("", None)),
               default=1)
    start = last + 1

    # guard: this week must not already be loaded — but RESUME instead of
    # refusing (2026-07-23: the Wed 7/22 run died after the RAW append and the
    # hard refusal left Commission showing last week's block under the new
    # label; skipping the append and re-running the remaining steps is safe
    # and idempotent).
    existing = {str(r[0]) for r in colA if r and r[0] not in ("", None)}
    if str(wnum) in existing:
        wk_rows = [i + 2 for i, r in enumerate(colA)
                   if r and str(r[0]) == str(wnum)]
        first_row, last_row = min(wk_rows), max(wk_rows)
        if wk_rows != list(range(first_row, last_row + 1)):
            raise RuntimeError(
                f"week {wnum} rows in RAW are non-contiguous "
                f"({first_row}..{last_row}) — inspect before resuming.")
        log(f"RESUME: week {wnum} already in RAW (rows {first_row}-{last_row})"
            " — skipping the load; re-running week-set/P&L/refresh/checks.")
        return first_row, last_row

    out_rows, jn_rows = [], []
    for r in data:
        def cell(col):
            i = cmap.get(col)
            if i is None:  # optional column absent from this export
                return ""
            return r[i] if i < len(r) else ""
        out_rows.append([wnum, cell("B"), cell("C"), cell("D"),
                         cell("E"), cell("F"), cell("G"), cell("H")])
        jn_rows.append([cell("J"), cell("K"), cell("L"), cell("M"), cell("N")])
    sync_sold_under(sh, write=write, log=log)
    rules = _transfer_rules(sh, log=log)
    moved = _apply_transfers(out_rows, rules, where="DD load", log=log) if rules else 0
    log(f"transfers: {len(rules)} rule(s), {moved} line(s) moved")
    end = start + len(out_rows) - 1
    log(f"RAW load: {len(out_rows)} rows, week {wnum}, would fill A{start}:H{end}")
    if out_rows:
        log(f"  first row -> {out_rows[0]}")
        log(f"  last  row -> {out_rows[-1]}")
    if not write:
        log("  (dry-run: nothing written)")
        return (start, end)
    if raw.row_count < end:
        raw.add_rows(end - raw.row_count + 5)
    raw.update(f"A{start}:H{end}", out_rows, value_input_option="USER_ENTERED")
    # J:N only — column I is the commission ARRAYFORMULA's spill range and a
    # literal written anywhere in it kills the whole column.
    raw.update(f"J{start}:N{end}", jn_rows, value_input_option="USER_ENTERED")
    log(f"  WROTE RAW A{start}:H{end} and J{start}:N{end}")
    _stamp_transfers(sh, rules, wnum, log=log)
    _add_line_phones(raw, headers, data, [r[5] for r in out_rows], start, log=log)
    return (start, end)


def _add_line_phones(raw, headers, data, details, start, *, write=True, log=_log) -> int:
    """Carlos 12/22: the line's phone in Description Detail (col F), after
    whatever the deposit put there. `data` rows line up with RAW rows from
    `start`. Never raises into payroll -- a miss just leaves col F as is."""
    try:
        from automations.vantura_payroll import line_phones as LP
        i_pl = next((i for i, h in enumerate(headers)
                     if str(h).strip().lower() == "cl.production lookup"), None)
        if i_pl is None:
            log("line phones: SKIPPED (no cl.Production Lookup column in the export)")
            return 0
        phones = LP.phones_for(data, i_pl, LP.pull_phone_map(log=log))
        cells = [[LP.with_phone(d, ph)] for d, ph in zip(details, phones)]
        n = sum(1 for ph in phones if ph)
        log(f"line phones: {n} of {len(phones)} line(s) matched a number")
        if n and write:
            raw.update(range_name=f"F{start}:F{start + len(cells) - 1}", values=cells,
                       value_input_option="RAW")
            log(f"  WROTE RAW F{start}:F{start + len(cells) - 1} (phones)")
        return n
    except Exception as e:  # noqa: BLE001
        log(f"line phones: SKIPPED ({type(e).__name__}: {str(e)[:200]})")
        return 0


def _backfill_line_phones(week: dt.date, xlsx: Path, *, write: bool, sheet_id: str,
                          log=_log) -> int:
    """`--line-phones`: add the phones to a week ALREADY in RAW, from that
    week's DD file (the one the load used keeps the row order exactly)."""
    from automations.recruiting_report.fill import open_by_key
    from automations.vantura_payroll import line_phones as LP
    headers, data = _read_export(xlsx, log=log)
    cmap = _map_columns(headers, log=log)
    if data:
        first = [str(c).strip() for c in data[0]]
        rep_val = first[cmap["B"]] if cmap["B"] < len(first) else ""
        if not rep_val or any("total" in c.lower() for c in first):
            data = data[1:]
    i_pl = next((i for i, h in enumerate(headers)
                 if str(h).strip().lower() == "cl.production lookup"), None)
    if i_pl is None:
        raise ValueError("export has no cl.Production Lookup column")
    wnum = _week_num(week)
    raw = open_by_key(sheet_id).worksheet("RAW")
    colA = raw.get(f"A2:A{raw.row_count}", value_render_option="UNFORMATTED_VALUE")
    wk = [i + 2 for i, r in enumerate(colA) if r and str(r[0]) == str(wnum)]
    if not wk:
        raise RuntimeError(f"week {wnum} not in RAW")
    r1, r2 = min(wk), max(wk)

    def money(v):
        try:
            return round(float(str(v).replace("$", "").replace(",", "").strip() or 0), 2)
        except ValueError:
            return 0.0

    def key(cust, desc, prod, amt, camp):
        return tuple(str(x).strip().lower() for x in (cust, desc, prod, camp)) + (money(amt),)

    def c(r, col):
        i = cmap.get(col)
        return r[i] if i is not None and i < len(r) else ""

    dd_keys = [key(c(r, "G"), c(r, "E"), c(r, "K"), c(r, "H"), c(r, "J")) for r in data]
    phones = LP.phones_for(data, i_pl, LP.pull_phone_map(log=log))
    got = raw.get(f"B{r1}:K{r2}")
    got = [list(g) + [""] * (10 - len(g)) for g in got] + [[""] * 10] * (r2 - r1 + 1 - len(got))
    raw_keys = [key(g[5], g[3], g[9], g[6], g[8]) for g in got]
    assigned = LP.match_rows(dd_keys, phones, raw_keys)
    cells = [[LP.with_phone(g[4], ph or "")] for g, ph in zip(got, assigned)]
    changed = sum(1 for g, cell in zip(got, cells) if cell[0] != str(g[4]).strip())
    unmatched = sum(1 for a in assigned if a is None)
    log(f"line phones backfill: week {wnum} RAW {r1}-{r2}: {sum(1 for a in assigned if a)} "
        f"with a number, {unmatched} row(s) not found in the file, {changed} cell(s) to change")
    for g, cell in list(zip(got, cells))[:5]:
        log(f"  {g[0]} | {g[3]} | {g[9]} | {g[5]} -> {cell[0]!r}")
    if not write:
        log("  (dry-run: nothing written)")
        return changed
    if changed:
        raw.update(range_name=f"F{r1}:F{r2}", values=cells, value_input_option="RAW")
        log(f"  WROTE RAW F{r1}:F{r2}")
    return changed


def _pull_raf_dd(week: dt.date, log=_log) -> Path:
    """Download the ORG DD Detail crosstab (all owners, latest DD weeks) —
    same mechanics as _pull_icd_dd_detail, different view + filename."""
    from automations.vantura_churn import cdp_pull
    out = (REPO_ROOT / "output" / "vantura_payroll" /
           f"ORG DD Detail {week.isoformat()}.xlsx")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        out.unlink()
    log(f"pulling ORG DD Detail crosstab -> {out}")
    cdp_pull.download_views([(ORG_DD_URL, ORG_DD_SHEET, str(out))], log=log)
    if not out.exists():
        raise FileNotFoundError("ORG DD pull did not produce the export file.")
    return out


def _dd_week_strs(week: dt.date) -> set:
    """The ORG view labels a payroll week's rows with the DD Saturday AND the
    Sunday (both seen live 10/7: '10/3/2026' + '10/4/2026' for WE 10/4)."""
    sat = week - dt.timedelta(days=1)
    return {f"{d.month}/{d.day}/{d.year}" for d in (sat, week)}


def _dd_norm(v) -> str:
    """Normalize one cell for cross-source row identity: numbers to 2dp,
    dates to ISO, text to lowercase/stripped. Export cells (openpyxl datetimes,
    floats) and sheet cells ('9/29/2026', '$450.00') must collide."""
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    s = str(v if v is not None else "").strip()
    t = s.replace("$", "").replace(",", "")
    try:
        return f"{float(t):.2f}"
    except ValueError:
        pass
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return s.lower()


# Carlos 2026-11-11 ("Jacob Ortega just made a sale under Sebastian's login
# ... let the payroll automation know, for whenever that customer activates,
# that it needs to get paid out to Jacob instead"): standing rep transfers
# live on the board's 'Payroll Transfers' tab (Customer | Sale Date | From Rep
# | To Rep | Note | Added | Last applied). Every DD row the load writes to RAW
# is checked: a row matches a rule when EVERY filled-in key matches (customer
# name word-for-word, sale date, from-rep words all present in the DD's rep
# spelling) and is written under To Rep (board spelling) instead. Blank keys
# are not checked; a rule with no key or no To Rep is skipped and logged. The
# RESUME path (week already in RAW) never re-applies -- move those by hand.
TRANSFERS_TAB = "Payroll Transfers"

# A WHOLE STRETCH SOLD UNDER SOMEONE ELSE'S LOGIN (Carlos 2026-11-19: "All of
# Esmeralda's sales this week are Jacob's ... whenever those sales activate and
# they hit the direct deposit, they should get moved to Jacob ... On the
# commission sheet, something on there should show that they originally came
# in under Esmeralda but they were moved to Jacob"). Each entry below turns
# into one Payroll Transfers rule PER CUSTOMER, read off the NDS Order Log
# (Rep + Order Date in range): Customer + From Rep keyed, so the DD line is
# moved whenever it lands, weeks later. Synced by `--sold-under-sync`
# (`--live` writes) and automatically at the start of every live payroll run.
# The commission sheet (CS tab) marks every moved line (_mark_moved_lines).
SOLD_UNDER_PAYROLL = [
    # (from rep as the order log spells it, to rep as RAW spells it,
    #  first order date, last order date, why)
    ("Esmeralda Gonzalez", "Jacob Isaiah Ortega",
     dt.date(2026, 11, 16), None,   # None = no end (Carlos 11/25: "jacob is using esmeraldas login")
     "Jacob sells under Esmeralda's SaraPlus login since 11/16 (Carlos 11/19, standing 11/25)"),
    ("Sandy Samaniego", "Isadora Bazan Puga",
     dt.date(2026, 12, 10), dt.date(2026, 12, 11),
     "Isadora sold under Sandy's SaraPlus login on 12/10 and 12/11 (Carlos 12/10, 12/11)"),
]
ORDER_LOG_TAB = "NDS Order Log"
_TRANSFERS_NOTE: list = []          # this run's applied transfers, for the kickoff DM
_TRANSFERS_RULES_N: list = [0]      # rules seen this run (0 = the tab is empty/missing)


def _words(s) -> list:
    t = "".join(ch if ch.isalnum() else " " for ch in str(s or "").lower())
    return t.split()


def _transfer_rules(sh, log=_log) -> list:
    """Rows of the 'Payroll Transfers' tab as rules; [] when the tab is
    missing or unreadable (nothing applied) -- never raises into payroll."""
    try:
        import gspread
        try:
            ws = sh.worksheet(TRANSFERS_TAB)
        except gspread.WorksheetNotFound:
            _TRANSFERS_RULES_N[0] = 0
            return []
        vals = ws.get_all_values()
    except Exception as e:  # noqa: BLE001
        log(f"transfers: could not read {TRANSFERS_TAB!r} ({type(e).__name__}: {e}) -- none applied")
        return []
    rules = rules_from_values(vals, log=log)
    _TRANSFERS_RULES_N[0] = len(rules)
    return rules


def rules_from_values(vals, log=_log) -> list:
    """The tab's rows (header first) -> rules. Columns by header name."""
    if not vals:
        return []
    hdr = [str(h).strip().lower() for h in vals[0]]

    def col(name):
        return hdr.index(name) if name in hdr else None
    ic, isd, ifr, ito = col("customer"), col("sale date"), col("from rep"), col("to rep")
    if ito is None:
        log(f"transfers: {TRANSFERS_TAB!r} has no 'To Rep' column -- none applied")
        return []
    rules = []
    for n, r in enumerate(vals[1:], start=2):
        def g(i, r=r):
            return str(r[i]).strip() if i is not None and i < len(r) else ""
        rule = {"row": n, "customer": g(ic), "sale_date": g(isd),
                "from_rep": g(ifr), "to_rep": g(ito), "hits": 0}
        if not rule["to_rep"]:
            continue                       # a blank line or the how-it-works note
        if not (rule["customer"] or rule["sale_date"] or rule["from_rep"]):
            log(f"transfers: row {n} names a To Rep but no key (customer / sale date / from rep) -- skipped")
            continue
        rules.append(rule)
    return rules


def _transfer_matches(rule: dict, rep, sale_date, customer) -> bool:
    if rule["customer"] and _words(rule["customer"]) != _words(customer):
        return False
    if rule["sale_date"] and _dd_norm(rule["sale_date"]) != _dd_norm(sale_date):
        return False
    if rule["from_rep"]:
        have = set(_words(rep))
        if not all(w in have for w in _words(rule["from_rep"])):
            return False
    return True


def _apply_transfers(out_rows: list, rules: list, *, where: str, log=_log) -> int:
    """Rewrite col B (index 1) of the matching RAW rows in place; the count."""
    moved = 0
    for row in out_rows:
        rep, sale_date, customer = row[1], row[2], row[6]
        for rule in rules:
            if _transfer_matches(rule, rep, sale_date, customer):
                log(f"transfer ({where}): {customer} {sale_date} {rep} -> {rule['to_rep']} "
                    f"(rule row {rule['row']})")
                row[1] = rule["to_rep"]
                rule["hits"] += 1
                moved += 1
                _TRANSFERS_NOTE.append(f"{customer} ({sale_date}) {rep} -> {rule['to_rep']}")
                break
    return moved


def _stamp_transfers(sh, rules: list, wnum, log=_log) -> None:
    """Best effort after a live write: 'Last applied' = 'wnum: n line(s)'."""
    hit = [r for r in rules if r["hits"]]
    if not hit:
        return
    try:
        ws = sh.worksheet(TRANSFERS_TAB)
        hdr = [str(h).strip().lower() for h in ws.row_values(1)]
        if "last applied" not in hdr:
            return
        c = hdr.index("last applied") + 1
        for r in hit:
            ws.update_cell(r["row"], c, f"{wnum}: {r['hits']} line(s)")
    except Exception as e:  # noqa: BLE001
        log(f"transfers: could not stamp Last applied ({type(e).__name__}: {e})")


def _parse_mdy(v):
    try:
        return dt.datetime.strptime(str(v).strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def sold_under_customers(order_vals, from_rep: str, start: dt.date,
                         end: dt.date) -> list:
    """[(customer, first order date)] for `from_rep`'s order-log lines with an
    Order Date in [start, end]. Columns by header; one entry per customer."""
    if not order_vals:
        return []
    hdr = [str(h).strip().lower() for h in order_vals[0]]
    try:
        ir, ic, io = hdr.index("rep"), hdr.index("customer"), hdr.index("order date")
    except ValueError:
        return []
    want = _words(from_rep)
    out, seen = [], set()
    for r in order_vals[1:]:
        g = lambda i: str(r[i]).strip() if i < len(r) else ""
        od = _parse_mdy(g(io))
        cust = g(ic)
        if not (cust and od and start <= od <= end):
            continue
        if _words(g(ir)) != want:
            continue
        k = tuple(_words(cust))
        if k in seen:
            continue
        seen.add(k)
        out.append((cust, od))
    return out


def sync_sold_under(sh, *, write: bool, log=_log, today=None) -> list:
    """Add a Payroll Transfers rule (Customer + From Rep -> To Rep) for every
    customer SOLD_UNDER_PAYROLL covers that the tab does not have yet. Returns
    the new rows. Never raises into payroll."""
    added = []
    try:
        ol = sh.worksheet(ORDER_LOG_TAB).get_all_values()
        ws = sh.worksheet(TRANSFERS_TAB)
        vals = ws.get_all_values()
        have = {(tuple(_words(r["customer"])), tuple(_words(r["from_rep"])))
                for r in rules_from_values(vals, log=lambda m: None)}
        stamp = (today or dt.date.today()).strftime("%m/%d/%Y")
        for frm, to, start, end, why in SOLD_UNDER_PAYROLL:
            end = end or (today or dt.date.today())   # None = standing, up to today
            found = sold_under_customers(ol, frm, start, end)
            log(f"sold-under: {frm} -> {to}, orders {start:%m/%d}-{end:%m/%d}: "
                f"{len(found)} customer(s) on {ORDER_LOG_TAB!r}")
            for cust, od in found:
                if (tuple(_words(cust)), tuple(_words(frm))) in have:
                    log(f"  {cust} ({od:%m/%d}) -- rule already there")
                    continue
                note = f"{why}. Order {od:%m/%d}; DD may land weeks later."
                added.append([cust, "", frm, to, note, stamp, ""])
                log(f"  {cust} ({od:%m/%d}) -- {'ADDED' if write else 'would add'}")
        if added and write:
            ws.append_rows(added, value_input_option="RAW")
    except Exception as e:  # noqa: BLE001
        log(f"sold-under sync FAILED ({type(e).__name__}: {e}) -- no rules added")
        return []
    return added


def moved_line_notes(mat, rules) -> dict:
    """{0-based row in the commission grid: note} for every sale line that a
    customer-keyed transfer rule moved: To Rep in col G, customer in col M.
    Spelling-only rules (no customer) are not marked."""
    hdr_row = None
    out = {}
    for i, row in enumerate(mat):
        cells = [str(c).strip().lower() for c in row]
        if len(cells) > 12 and cells[6] == "rep name" and cells[12] == "customer name":
            hdr_row = i
            continue
        if hdr_row is None or len(row) < 13:
            continue
        rep, cust, sale = str(row[6]), str(row[12]), str(row[7])
        if not (rep.strip() and cust.strip()):
            continue
        for rule in rules:
            if not (rule["customer"] and rule["from_rep"]):
                continue
            if _words(rule["customer"]) != _words(cust):
                continue
            if rule["sale_date"] and _dd_norm(rule["sale_date"]) != _dd_norm(sale):
                continue
            if not all(w in set(_words(rep)) for w in _words(rule["to_rep"])):
                continue
            out[i] = f"Moved from {rule['from_rep']} (sold under their login)"
            break
    return out


def _mark_moved_lines(ws, mat, rules, log=_log) -> int:
    """Write the moved-line note into column L ('Description Detail') of the
    CS tab, after what is already there. Never raises into payroll."""
    try:
        notes = moved_line_notes(mat, rules)
        data = []
        for i, note in sorted(notes.items()):
            cur = str(mat[i][11]).strip() if len(mat[i]) > 11 else ""
            data.append({"range": f"L{i + 1}",
                         "values": [[f"{cur} · {note}" if cur else note]]})
        if data:
            ws.batch_update(data, value_input_option="RAW")
        log(f"commission sheet: {len(data)} moved line(s) marked")
        return len(data)
    except Exception as e:  # noqa: BLE001
        log(f"commission sheet: moved-line marks SKIPPED ({type(e).__name__}: {e})")
        return 0


def _transfers_probe(sheet_id: str, log=_log) -> int:
    """Read-only (`--transfers-probe`): list the rules, flag a To Rep the
    board has never paid (spelling), and dry-match the newest RAW week."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    rules = _transfer_rules(sh, log=log)
    log(f"transfers probe: {len(rules)} rule(s) on {TRANSFERS_TAB!r}")
    vals = sh.worksheet("RAW").get_all_values()
    reps_seen = {_dd_norm(r[1]) for r in vals[1:] if len(r) > 1 and r[1]}
    for rule in rules:
        flag = ("" if _dd_norm(rule["to_rep"]) in reps_seen
                else "  [To Rep never seen in RAW col B -- check the board spelling]")
        log(f"  row {rule['row']}: customer={rule['customer']!r} sale_date={rule['sale_date']!r} "
            f"from={rule['from_rep']!r} -> {rule['to_rep']!r}{flag}")
    weeks = [r[0] for r in vals[1:] if r and r[0]]
    newest = weeks[-1] if weeks else ""
    block = [list(r) + [""] * (8 - len(r)) for r in vals[1:] if r and r[0] == newest]
    n = _apply_transfers(block, rules, where=f"probe week {newest}", log=log) if rules else 0
    log(f"transfers probe: week {newest}: {len(block)} RAW row(s), {n} would have moved (nothing written)")
    _TRANSFERS_NOTE.clear()
    return 0


def _load_raf_extra(week: dt.date, raw_range: tuple[int, int], *, write: bool,
                    sheet_id: str, log=_log) -> tuple[tuple[int, int], str]:
    """Pull Raf's DD slice, keep allowlisted reps' rows, dedupe against the
    week's RAW block, append below it. Returns (extended raw_range, a one-line
    status for the DM). Raises on pull/guard failures — the caller catches and
    turns it into a DM warning; the main payroll is never blocked."""
    if not RAF_DD_REPS:
        return raw_range, "ORG DD sweep: DISABLED (allowlist empty)"
    xlsx = _pull_raf_dd(week, log=log)
    headers, data = _read_export(xlsx, log=log)
    cmap = _map_columns(headers, log=log)
    hl = [str(h).strip().lower() for h in headers]
    try:
        own_i = hl.index("cl.icd owner name")
        wk_i = hl.index("cl.dd week")
    except ValueError:
        raise RuntimeError(
            f"ORG DD export missing owner/week columns — headers: {headers}")
    if data:
        first = [str(c).strip() for c in data[0]]
        rep_i = cmap["B"]
        if not (first[rep_i] if rep_i < len(first) else "") or \
                any("total" in c.lower() for c in first):
            data = data[1:]
    if not data:
        raise RuntimeError("ORG DD export came back empty — view changed?")

    weeks = _dd_week_strs(week)
    in_week = [r for r in data
               if str(r[wk_i] if wk_i < len(r) else "").strip() in weeks]
    if not in_week:
        seen_wks = sorted({str(r[wk_i]).strip() for r in data
                           if wk_i < len(r)})[:6]
        raise RuntimeError(
            f"ORG DD export has no rows for DD week(s) {sorted(weeks)} — "
            f"it shows {seen_wks}; the view's default week moved on.")
    kept = [r for r in in_week
            if _on_allowlist(str(r[cmap["B"]] if cmap["B"] < len(r) else ""))
            and "carlos hidalgo" not in
            str(r[own_i] if own_i < len(r) else "").strip().lower()]
    log(f"ORG DD sweep: {len(data)} rows, {len(in_week)} in week, "
        f"{len(kept)} = allowlist reps under a non-Carlos owner")
    if not kept:
        return raw_range, (f"Raf DD slice: 0 of {len(data)} rows matched the "
                           "16-rep allowlist (nothing to add)")

    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    raw = sh.worksheet("RAW")
    first_row, last_row = raw_range
    if raw.get(f"A{last_row + 1}"):
        raise RuntimeError(
            f"RAW has data below the week block (row {last_row + 1}) — "
            "refusing to append the Raf slice out of place.")
    block = raw.get(f"A{first_row}:H{last_row}")
    seen = {tuple(_dd_norm(c) for c in
                  ((r[1] if len(r) > 1 else ""), (r[2] if len(r) > 2 else ""),
                   (r[6] if len(r) > 6 else ""), (r[7] if len(r) > 7 else "")))
            for r in block}
    wnum = _week_num(week)
    out_rows, jn_rows, dups = [], [], 0
    for r in kept:
        def cell(col):
            i = cmap.get(col)
            if i is None:
                return ""
            return r[i] if i < len(r) else ""
        key = tuple(_dd_norm(cell(c)) for c in ("B", "C", "G", "H"))
        if key in seen:
            dups += 1
            continue
        seen.add(key)
        out_rows.append([wnum, cell("B"), cell("C"), cell("D"),
                         cell("E"), cell("F"), cell("G"), cell("H")])
        jn_rows.append([cell("J"), cell("K"), cell("L"), cell("M"), cell("N")])
    rules = _transfer_rules(sh, log=log)
    if rules and out_rows:
        log(f"transfers (ORG sweep): {_apply_transfers(out_rows, rules, where='ORG sweep', log=log)} line(s) moved")
    note = (f"ORG DD sweep: +{len(out_rows)} row(s) for allowlist reps under "
            f"other owners ({dups} already present)")
    if not out_rows:
        return raw_range, note
    start, end = last_row + 1, last_row + len(out_rows)
    log(f"Raf append: A{start}:H{end}")
    for _r in out_rows[:3]:
        log(f"  + {_r}")
    if not write:
        log("  (dry-run: nothing written)")
        return (first_row, end), note + " [dry-run]"
    if raw.row_count < end:
        raw.add_rows(end - raw.row_count + 5)
    raw.update(f"A{start}:H{end}", out_rows, value_input_option="USER_ENTERED")
    raw.update(f"J{start}:N{end}", jn_rows, value_input_option="USER_ENTERED")
    log(f"  WROTE RAW A{start}:H{end} and J{start}:N{end}")
    _stamp_transfers(sh, rules, wnum, log=log)
    return (first_row, end), note


def _set_week(week: dt.date, *, write: bool, sheet_id: str, log=_log) -> None:
    """Set Commission!B1 to the week number (valid because RAW col A now has it)."""
    from automations.recruiting_report.fill import open_by_key
    wnum = _week_num(week)
    log(f"set Commission!B1 = {wnum}")
    if not write:
        log("  (dry-run: not set)")
        return
    sh = open_by_key(sheet_id)
    sh.worksheet("Commission").update_acell("B1", wnum)
    log("  set B1")


def _col_letter(n: int) -> str:
    """1-indexed column number -> A1 letter(s)."""
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _locate_block(pnl, week: dt.date, log=_log) -> dict:
    """Find the week's 3-col P&L block (brought/paid/profit column letters) by
    its 'WE m/d' header in row 1, and the campaign anchor ROWS by their labels
    in the block's paid column. Fails loud on any mismatch — never guesses.

    Layout (verified live 2026-07-15, WE 7/5 = CF/CG/CH): labels in the paid
    col — B2B@154/TOTAL@157, BOX@161/TOTAL@164, Base-or-JE@168/TOTAL@171,
    'TOTAL PNL'@182, 'Carlos DD B2B'@184 — located by label, not row number.
    """
    hdr = f"WE {week.month}/{week.day}"
    row1 = pnl.row_values(1)
    try:
        c = row1.index(hdr) + 1
    except ValueError:
        raise RuntimeError(
            f"P&L: no {hdr!r} header in row 1 of '{PNL_TAB}' — the week's "
            "3-column block doesn't exist yet; add it (copy the prior block) "
            "and re-run.")
    blk = {"brought": _col_letter(c), "paid": _col_letter(c + 1),
           "profit": _col_letter(c + 2), "header": hdr}
    labels = pnl.get(f"{blk['paid']}150:{blk['paid']}400")
    seq = [(i, (r[0].strip() if r and r[0] else ""))
           for i, r in enumerate(labels, start=150)]  # widened 10/1: roster grows

    def find(label, after, alts=()):
        for row, v in seq:
            if row > after and (v == label or v in alts):
                return row
        raise RuntimeError(
            f"P&L: label {label!r} not found below row {after} in col "
            f"{blk['paid']} — the summary-block layout changed; refusing to "
            "guess payroll cells.")

    b2b_hdr = find("B2B", 149)
    blk["b2b_total"] = find("TOTAL", b2b_hdr)
    box_hdr = find("BOX", blk["b2b_total"])
    blk["box_total"] = find("TOTAL", box_hdr)
    third_hdr = find("Base", blk["box_total"], alts=("JE",))
    blk["third_total"] = find("TOTAL", third_hdr)
    blk["total_pnl"] = find("TOTAL PNL", blk["third_total"])
    blk["dd_b2b"] = find("Carlos DD B2B", blk["total_pnl"])
    # The Captain's Bonus cell was never written by this run, so it came up blank
    # every week and had to be hand-filled (7/26, 8/2). Locate it so we can.
    try:
        blk["captain"] = find("Captain", blk["dd_b2b"])
    except RuntimeError:
        blk["captain"] = None
    log(f"P&L block {hdr}: cols {blk['brought']}/{blk['paid']}/{blk['profit']}, "
        f"TOTALs at {blk['b2b_total']}/{blk['box_total']}/{blk['third_total']}, "
        f"DD add-back at {blk['dd_b2b']}")
    return blk


# Campaign membership by RAW Description (runbook §4.6 + the live WE 7/5
# formulas, read back verbatim 2026-07-15). Blank description = the
# BasePowerRES $200 lines. Only the Captain's bonus is excluded from gross.
BOX_DESCS = ("BF 1", "BF 2", "BF 3", "Term Length Bonus", "kWH Bonus",
             "Rep Volume Bonus")
BASE_DESCS = ("Energy Enrollment", "RES Pilot Program - Weekly Guarantee")
# A blank Description used to mean the BasePowerRES $200 line, but the 7/26
# export also blanks the Description on ordinary AT&T lines. Only treat a
# blank as Base when the amount is exactly $200 (2026-07-28).
BASE_BLANK_AMOUNT = 200
# 2026-07-23 (Carlos): Lead Disposition is NEVER paid out and gets its own
# Revenue-by-Campaign section (was lumped into the Base bucket before).
LEAD_DESCS = ("Lead Disposition Bonus",)

# Level 2 reps (Carlos, 2026-09-06): promoted reps keep their base rate on the
# commission sheet and get an EXTRA n% of that week's brought-in as a separate
# labeled bonus line — never a Rates-tab change (Rates holds only the current
# rate, so editing it silently restates old weeks on any picker rebuild).
# The Wednesday run appends one Adjustments row per rep per week, idempotent
# on (week, rep, LEVEL2_LABEL). Names must be the PAID name (RAW col B).
LEVEL2_REPS = {"Jayden Willingham": 0.05}
LEVEL2_LABEL = "Level 2 bonus (5% of revenue)"


def _level2_bonus(week: dt.date, raw_range: tuple[int, int], *, write: bool,
                  sheet_id: str, log=_log) -> None:
    """Append the Level-2 bonus Adjustments rows for this week (skip any that
    already exist, e.g. hand-entered). Reads brought-in from RAW; a rep with
    no revenue this week gets no row."""
    from automations.recruiting_report.fill import open_by_key
    wnum = _week_num(week)
    sh = open_by_key(sheet_id)
    s, e = raw_range
    raw_rows = sh.worksheet("RAW").get(
        f"B{s}:H{e}", value_render_option="UNFORMATTED_VALUE")
    adj = sh.worksheet("Adjustments")
    existing = adj.get_all_values()
    have = {(str(r[0]).strip(), str(r[1]).strip().lower())
            for r in existing[1:]
            if len(r) > 4 and str(r[4]).strip() == LEVEL2_LABEL}
    to_add = []
    for rep, pct in LEVEL2_REPS.items():
        if (str(wnum), rep.lower()) in have:
            log(f"level2: {rep} week {wnum} row already exists — skip")
            continue
        brought = sum(float(r[6]) for r in raw_rows
                      if r and str(r[0]).strip().lower() == rep.lower()
                      and len(r) > 6 and isinstance(r[6], (int, float)))
        if brought <= 0:
            log(f"level2: {rep} has no revenue in week {wnum} — no row")
            continue
        amt = round(brought * pct, 2)
        to_add.append([wnum, rep, "Bonus", amt, LEVEL2_LABEL])
        log(f"level2: {rep} brought ${brought:,.2f} -> +${amt:,.2f}")
    if not to_add:
        return
    if not write:
        log(f"  (dry-run: {len(to_add)} Level-2 row(s) not written)")
        return
    adj.append_rows(to_add, value_input_option="RAW")
    log(f"  WROTE {len(to_add)} Level-2 bonus row(s) to Adjustments")

# "Revenue by Campaign" summary (Carlos, 2026-07-15): per-campaign revenue /
# paid-out / payroll-tax / profit in rows 215-233 of each week's block —
# labels in the paid column, values in the profit column, mirroring the
# summary blocks above. Backfilled by hand for 6/21-7/12; the weekly run
# writes it for each new week. Anchored at fixed rows per Carlos's spec.
# 2026-07-23 v2 (Carlos): Lead Disposition revenue belongs under BOX (still
# never paid — BOX's Paid Out mask excludes it). No separate section.
# 10/1: the block's rows are no longer fixed constants — they are derived from
# the located 'Carlos DD B2B' label (+31 to the title, campaigns at +2/+8/+14)
# and validated against the previous week's written title, because the roster
# replenisher shifts everything below it when it inserts rows.
REV_METRICS = ("Revenue Brought In", "Paid Out", "Payroll Tax", "Profit")

# House style (read off the hand-built summary blocks 2026-07-19): dark
# red-brown header bands w/ white bold, gray labels, semantic value colors
# (blue=revenue in, red=money out, green=profit), Calibri 12 centered,
# currency format, solid grid borders.
_HDR_BG = {"red": 0.52156866, "green": 0.1254902, "blue": 0.047058824}
_WHITE = {"red": 1, "green": 1, "blue": 1}
_GRAY = {"red": 0.84705883, "green": 0.84705883, "blue": 0.84705883}
_VALUE_BGS = ({"red": 0.62352943, "green": 0.77254903, "blue": 0.9098039},   # revenue
              {"red": 0.95686275, "green": 0.78039217, "blue": 0.7647059},   # paid
              {"red": 0.95686275, "green": 0.78039217, "blue": 0.7647059},   # tax
              {"red": 0.7176471, "green": 0.88235295, "blue": 0.8039216})    # profit


def _col_index(a1: str) -> int:
    """'CJ' -> 0-based column index."""
    n = 0
    for ch in a1:
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _format_rev_block(sh, sheet_id: int, blk: dict, rev_title: int,
                      rev_campaigns, log=_log) -> None:
    """Apply the house style to the week's Revenue-by-Campaign block so a new
    week looks like the hand-formatted 6/21-7/12 ones."""
    p, f = _col_index(blk["paid"]), _col_index(blk["profit"])

    def cell_fmt(bg, bold=False, white=False, money=False):
        fmt = {"backgroundColor": bg, "horizontalAlignment": "CENTER",
               "textFormat": {"fontFamily": "Calibri", "fontSize": 12,
                              "bold": bold}}
        if white:
            fmt["textFormat"]["foregroundColor"] = _WHITE
        if money:
            fmt["numberFormat"] = {"type": "CURRENCY", "pattern": "$#,##0.00"}
        return fmt

    def repeat(r1, r2, c1, c2, fmt):
        fields = ("userEnteredFormat(backgroundColor,horizontalAlignment,"
                  "textFormat" + (",numberFormat)" if "numberFormat" in fmt
                                  else ")"))
        return {"repeatCell": {
            "range": {"sheetId": sheet_id, "startRowIndex": r1 - 1,
                      "endRowIndex": r2, "startColumnIndex": c1,
                      "endColumnIndex": c2 + 1},
            "cell": {"userEnteredFormat": fmt}, "fields": fields}}

    solid = {"style": "SOLID", "width": 1}

    def borders(r1, r2):
        return {"updateBorders": {
            "range": {"sheetId": sheet_id, "startRowIndex": r1 - 1,
                      "endRowIndex": r2, "startColumnIndex": p,
                      "endColumnIndex": f + 1},
            "top": solid, "bottom": solid, "left": solid, "right": solid,
            "innerHorizontal": solid, "innerVertical": solid}}

    reqs = [repeat(rev_title, rev_title, p, f,
                   cell_fmt(_HDR_BG, True, True)),
            borders(rev_title, rev_title)]
    for _name, hdr in rev_campaigns:
        reqs.append(repeat(hdr, hdr, p, f, cell_fmt(_HDR_BG, True, True)))
        for i, bg in enumerate(_VALUE_BGS, start=1):
            bold = i == 4  # Profit row bold, like the TOTAL rows above
            reqs.append(repeat(hdr + i, hdr + i, p, p, cell_fmt(_GRAY, bold)))
            reqs.append(repeat(hdr + i, hdr + i, f, f,
                               cell_fmt(bg, bold, money=True)))
        reqs.append(borders(hdr, hdr + 4))
    sh.batch_update({"requests": reqs})
    log(f"  formatted revenue block ({blk['paid']}/{blk['profit']} "
        f"rows {rev_title}-{rev_campaigns[-1][1] + 4})")


def _repoint_pnl(week: dt.date, raw_range: tuple[int, int], *, write: bool,
                 sheet_id: str, log=_log) -> dict:
    """Write this week's per-campaign profit formulas + the Carlos-DD
    Roadtrip/MCOE add-back into the week's P&L block, pinned to the week's RAW
    row range — byte-for-byte the structure of the hand-built WE 7/5 formulas
    (CH157/CH164/CH171/CH184). Returns the located block for reuse."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    pnl = sh.worksheet(PNL_TAB)
    blk = _locate_block(pnl, week, log=log)
    rep_last = _pnl_rep_last(pnl, log=log)

    # The Revenue-by-Campaign block sits a fixed distance below the located
    # 'Carlos DD B2B' label (both shift together when the replenisher inserts
    # roster rows). Validate against the PREVIOUS week's already-written title
    # before writing anything — never guess rows (10/1).
    rev_title = blk["dd_b2b"] + 31
    prev_paid_1b = _col_index(blk["paid"]) + 1 - 3
    if prev_paid_1b >= 2:
        prev_paid = _col_letter(prev_paid_1b)
        chk = pnl.acell(f"{prev_paid}{rev_title}").value
        if str(chk or "").strip() != "Revenue by Campaign":
            raise RuntimeError(
                f"P&L: expected 'Revenue by Campaign' at {prev_paid}{rev_title} "
                "(previous week) — summary layout shifted; refusing to guess "
                "the revenue-block rows")
    rev_campaigns = tuple((n, rev_title + off)
                          for n, off in (("B2B", 2), ("BOX", 8), ("Base", 14),
                                         ("NDS", 20), ("Fiber", 26)))

    s, e = raw_range
    E = f"RAW!$E${s}:$E${e}"
    H = f"RAW!$H${s}:$H${e}"
    I = f"RAW!$I${s}:$I${e}"
    J = f"RAW!$J${s}:$J${e}"   # cl.Campaign__c - the campaign split
    K = f"RAW!$K${s}:$K${e}"   # cl.Product     - carries the bonus name
    B = f"RAW!$B${s}:$B${e}"   # rep name - blank ONLY on the captain row
    # Campaign__c decides the bucket. Description is no longer trusted: the DD
    # blanks it for every bonus. The captain's bonus carries Campaign__c
    # B2B-ATT-SBS but is company revenue, so it is excluded by Product name.
    # The captain's bonus is the one paid line with NO rep name (its Product is
    # blank too, so it cannot be matched by name). Everything else has a rep.
    _cap = f'({B}="")'
    box = f'(({J}="B2B-BOX-Energy")*(1-{_cap}))'
    base = f'(({J}="RES-BASE POWER-Energy")*(1-{_cap}))'
    lead = "0"
    non_b2b = f'(({J}="B2B-ATT-SBS")*(1-{_cap}))'
    # NDS and Fiber are SEPARATE programs on Tableau's PROGRAM SUMMARY
    # (Carlos 10/28, after the first cut lumped them): NDS = the wireless ports
    # funding into his DD; Fiber = the RES-ATT lines Raf's CSV adds.
    # NDS posts as 'RES-ATT-OOF' since WE 11.22; 'NDS Wireless' before that.
    nds = f'((({J}="NDS Wireless")+({J}="RES-ATT-OOF"))*(1-{_cap}))'
    fiber = f'(({J}="RES-ATT")*(1-{_cap}))'
    rep_c = f"$C{PNL_REP_FIRST}:$C{rep_last}"
    brought_rng = (f"{blk['brought']}{PNL_REP_FIRST}:"
                   f"{blk['brought']}{rep_last}")

    formulas = {
        f"{blk['profit']}{blk['b2b_total']}":
            f"=SUMPRODUCT({non_b2b}*{H})-SUMPRODUCT({non_b2b}*{I})*1.12",
        f"{blk['profit']}{blk['box_total']}":
            f"=SUMPRODUCT(({box}+{lead})*{H})-SUMPRODUCT(({box})*{I})*1.12",
        f"{blk['profit']}{blk['third_total']}":
            f"=SUMPRODUCT(({base})*{H})-SUMPRODUCT(({base})*{I})*1.12",
        **({f"{blk['profit']}{blk['captain']}":
            f'=SUMPRODUCT(({B}="")*{H})'}
           if blk.get("captain") else {}),
        f"{blk['profit']}{blk['dd_b2b']}":
            f'=SUMIF({rep_c},"B2B",{brought_rng})'
            f'+SUMIF({E},"B2B Roadtrip Bonus",{H})+SUMIF({E},"MCOE Bonus",{H})',
    }

    # Revenue-by-Campaign block (rows 215-233): labels in the paid column,
    # revenue / paid-out / tax / profit values in the profit column.
    labels = {f"{blk['paid']}{rev_title}": "Revenue by Campaign"}
    # (revenue mask, paid mask): BOX revenue includes never-paid Lead Dispo
    camp_mask = {"B2B": (non_b2b, non_b2b),
                 "BOX": (f"({box}+{lead})", f"({box})"),
                 "Base": (f"({base})", f"({base})"),
                 "NDS": (nds, nds),
                 "Fiber": (fiber, fiber)}
    for name, hdr_row in rev_campaigns:
        labels[f"{blk['paid']}{hdr_row}"] = name
        for i, metric in enumerate(REV_METRICS, start=1):
            labels[f"{blk['paid']}{hdr_row + i}"] = metric
        P, r0 = blk["profit"], hdr_row + 1
        rev_m, paid_m = camp_mask[name]
        formulas[f"{P}{r0}"] = f"=SUMPRODUCT({rev_m}*{H})"
        # Paid Out comes from the rep block, NOT RAW col I: RAW never sees the
        # Adjustments tab (bonuses / no-pay), so a RAW-sourced Paid Out
        # understates real payroll (2026-07-28).
        # EXCEPT NDS/Fiber: their reps are tagged B2B in col C (one tag per rep), so a
        # rep-tag SUMIF would always be $0 — their Paid Out is the line-level
        # commission (RAW col I) on those campaign rows instead.
        if name in ("NDS", "Fiber"):
            formulas[f"{P}{r0+1}"] = f"=SUMPRODUCT({paid_m}*{I})"
        else:
            formulas[f"{P}{r0+1}"] = (
                f'=SUMIF({rep_c},"{name}",{blk["paid"]}{PNL_REP_FIRST}:'
                f'{blk["paid"]}{rep_last})')
        formulas[f"{P}{r0+2}"] = f"={P}{r0+1}*0.12"
        formulas[f"{P}{r0+3}"] = f"={P}{r0}-{P}{r0+1}-{P}{r0+2}"

    # Captainship revenue (Carlos 2026-07-23): label-driven 'Captain' slot.
    # Window anchored to the located 'Carlos DD B2B' row (was fixed 214:238,
    # which drifts whenever the roster grows — 10/1).
    cap_lo, cap_hi = blk["dd_b2b"] - 15, blk["dd_b2b"] + 9
    cap_scan = pnl.get(f"{blk['paid']}{cap_lo}:{blk['paid']}{cap_hi}")
    for off, rowv in enumerate(cap_scan or []):
        if rowv and str(rowv[0]).strip().lower() == "captain":
            formulas[f"{blk['profit']}{cap_lo + off}"] = (
                f'=SUMPRODUCT(ISNUMBER(SEARCH("Captain",{E}))*{H})')
            break

    for cell, f in formulas.items():
        log(f"P&L {cell} <- {f[:110]}…")
    if not write:
        log("  (dry-run: formulas + revenue-block labels not written)")
        return blk
    pnl.batch_update(
        [{"range": c, "values": [[v]]} for c, v in labels.items()]
        + [{"range": c, "values": [[f]]} for c, f in formulas.items()],
        value_input_option="USER_ENTERED")
    log(f"  WROTE {len(formulas)} formulas + revenue-block labels into "
        f"block {blk['header']}")
    try:  # cosmetics must never fail the payroll run
        _format_rev_block(sh, pnl.id, blk, rev_title, rev_campaigns, log=log)
    except Exception as e:  # noqa: BLE001
        log(f"  (revenue-block formatting skipped: {type(e).__name__}: "
            f"{str(e)[:100]})")
    return blk


# One-time setup (runbook §1): api* wrappers + doGet appended to the board's
# bound Payroll.gs, deployed as a Web App (execute as Carlos, access: only me).
# The /exec URL is machine-local config — gitignored file or env var.
WEBAPP_CONFIG = REPO_ROOT / "vantura-payroll-webapp.json"


def _webapp_url() -> str:
    import json as _json
    import os
    url = os.environ.get("VANTURA_WEBAPP_URL", "").strip()
    if url:
        return url
    try:
        return str(_json.loads(WEBAPP_CONFIG.read_text())
                   .get("webapp_url", "")).strip()
    except Exception:
        return ""


def _webapp_result(text: str) -> str:
    """The web app's `result`, or "" when the reply is not its JSON.

    doGet answers {"ok":true,"action":..,"result":..}. Anything else is Google
    talking, not our script -- 11/18 11:13 the refresh ran past Apps Script's
    6-minute limit and the reply was Google's HTML error page."""
    import json as _json
    try:
        got = _json.loads(text or "")
    except ValueError:
        return ""
    if not isinstance(got, dict) or got.get("ok") is not True:
        return ""
    return str(got.get("result") or "")


def _trigger_refresh(url: str, *, log=_log) -> str:
    """Run 'Refresh commission sheets' and say honestly how it went.

    Returns the summary line ("refresh: ..."). It starts with "refresh: FAILED"
    unless the board was rebuilt AND the P&L sync finished.

    WHY (11/18): apiRefresh rebuilds the Commission tabs, then syncs Carlos's
    P&L, in one call. A heavier week (243 RAW rows vs 208) pushed it past the
    6-minute limit; Google returned an HTML page, and the old code put that
    page's first 150 characters in the summary as if it had worked. The tie-out
    then read a half-synced P&L ($10,622.54 vs $8,134.50) and Carlos's pack
    was held as "does not tie". The sync on its own fits in its own 6 minutes,
    so it is re-run alone before giving up."""
    import requests
    r = requests.get(url, params={"action": "refresh"}, timeout=600)
    first = _webapp_result(r.text) if r.ok else ""
    log(f"refresh -> HTTP {r.status_code} {r.text[:150]!r}")
    if first == "refreshed":
        return "refresh: refreshed"
    why = (f"HTTP {r.status_code}" if not r.ok
           else (f"result {first!r}" if first else "not the web app's reply"
                 " (likely the 6-minute limit)"))
    log(f"refresh did not finish ({why}) — running the P&L sync on its own")
    try:
        s = requests.get(url, params={"action": "sync"}, timeout=600)
        second = _webapp_result(s.text) if s.ok else ""
        log(f"sync -> HTTP {s.status_code} {s.text[:150]!r}")
    except requests.RequestException as e:
        second, s = "", None
        log(f"sync call failed: {type(e).__name__}: {str(e)[:120]}")
    if second == "synced":
        return f"refresh: rebuilt, P&L re-synced on its own (refresh: {why})"
    return (f"refresh: FAILED (refresh: {why}; sync: "
            f"{repr(second) if second else 'no reply from the web app'})")


def _refresh_and_check(week: dt.date, raw_range: tuple[int, int], *,
                       write: bool, sheet_id: str, log=_log) -> dict:
    """Trigger 'Refresh commission sheets' headlessly (apiRefresh via the
    deployed Web App — runbook §1/§4.4), then run the read-only P&L checks:
    orphan B2B payouts (paid with $0 brought) + campaign reconciliation
    (the three campaign TOTALs vs TOTAL PNL)."""
    parts = []

    url = _webapp_url()
    if not url:
        log("refresh NOT triggered — no web-app URL configured (set "
            f"{WEBAPP_CONFIG.name} at the repo root or VANTURA_WEBAPP_URL). "
            "One-time setup: append the api* wrappers + doGet to the board's "
            "Payroll.gs and deploy as a Web App (PAYROLL_RUNBOOK.md §1). The "
            "board still auto-refreshes on its own Thursday 11am CT trigger.")
        parts.append("refresh: SKIPPED (web app not configured)")
    elif not write:
        log(f"dry-run: would GET {{webapp}}?action=refresh")
        parts.append("refresh: dry-run (not triggered)")
    else:
        parts.append(_trigger_refresh(url, log=log))

    # Read-only checks — always run (on a dry-run they preview the CURRENT
    # block state, i.e. pre-load zeros; the numbers are real after a live run).
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    pnl = sh.worksheet(PNL_TAB)
    blk = _locate_block(pnl, week, log=log)

    def col_vals(col, r1, r2):
        got = pnl.get(f"{col}{r1}:{col}{r2}",
                      value_render_option="UNFORMATTED_VALUE")
        vals = [(r[0] if r else "") for r in got]
        vals += [""] * ((r2 - r1 + 1) - len(vals))
        return vals

    rep_last = _pnl_rep_last(pnl, log=log)
    camp = col_vals("C", PNL_REP_FIRST, rep_last)
    brought = col_vals(blk["brought"], PNL_REP_FIRST, rep_last)
    paid = col_vals(blk["paid"], PNL_REP_FIRST, rep_last)

    def num(v):
        return float(v) if isinstance(v, (int, float)) else 0.0

    orphan = sum(num(p) for c, b, p in zip(camp, brought, paid)
                 if str(c).strip() == "B2B" and num(b) == 0 and num(p) > 0)
    parts.append(f"orphan B2B payouts (paid, $0 brought): ${orphan:,.2f}"
                 + ("" if orphan == 0 else "  ⚠ INVESTIGATE"))

    totals = {r: num(pnl.acell(f"{blk['profit']}{r}",
                               value_render_option="UNFORMATTED_VALUE").value)
              for r in (blk["b2b_total"], blk["box_total"],
                        blk["third_total"], blk["total_pnl"])}
    camp_sum = sum(v for r, v in totals.items() if r != blk["total_pnl"])
    delta = camp_sum - totals[blk["total_pnl"]]
    parts.append(f"campaign TOTALs sum ${camp_sum:,.2f} vs TOTAL PNL "
                 f"${totals[blk['total_pnl']]:,.2f} (Δ ${delta:,.2f}; manual "
                 "bonuses raise payroll un-tagged — small Δ expected)")

    # Tie-out (Carlos 2026-09-06): Commission TOTAL must equal the P&L totals.
    # A gap means paid reps with no P&L roster row (auto-add out of spares) —
    # exactly how $6.5k/wk fell out of the campaign sections twice (8/16, 9/6).
    try:
        def money(v):
            try:
                return float(str(v).replace("$", "").replace(",", ""))
            except ValueError:
                return 0.0
        comm_ws = sh.worksheet("Commission")
        b1 = str(comm_ws.acell("B1", value_render_option="UNFORMATTED_VALUE").value)
        if b1 != str(_week_num(week)):
            raise RuntimeError(
                f"Commission!B1={b1} != run week {_week_num(week)} — tab shows "
                "another week (picker parked elsewhere); tie-out skipped")
        cv = comm_ws.get("A3:C60")
        ct = next((r for r in cv if r and r[0] == "TOTAL"), None)
        lbls = pnl.get(f"{blk['paid']}150:{blk['paid']}400")
        lmap = {str(r[0]).strip(): i for i, r in enumerate(lbls, 150) if r and r[0]}
        pd = money(pnl.acell(f"{blk['profit']}{lmap['Carlos Total DD']}",
                             value_render_option="UNFORMATTED_VALUE").value)
        pp = money(pnl.acell(f"{blk['profit']}{lmap['Carlos Total Payroll']}",
                             value_render_option="UNFORMATTED_VALUE").value)
        cb, cc = money(ct[1]), money(ct[2])
        roster = pnl.get(f"C{PNL_REP_FIRST}:E{rep_last}")
        spares = (rep_last - PNL_REP_FIRST + 1) - sum(
            1 for r in roster if r and any(str(c).strip() for c in r))
        d1, d2 = cb - pd, cc - pp
        if abs(d1) < 1 and abs(d2) < 1:
            parts.append(f"tie-out: Commission==P&L ✓ (spare roster rows: {spares})")
        else:
            # 10/14 (WE 10/11): a $176 gap was five auto-added reps whose
            # campaign cell (col C) was blank, so no campaign TOTAL counted
            # them. Name them -- that's the fix, and it took a hand diff.
            untagged = [
                " ".join(str(x).strip() for x in (r[1:3] if r else [])).strip()
                for r, c, b in zip(roster, camp, brought)
                if not str(c).strip() and num(b)]
            why = (f"no campaign in P&L col C: {', '.join(untagged)}"
                   if untagged else "paid rep(s) missing a P&L roster row?")
            parts.append(
                f"tie-out FAILED ⚠: Commission brought ${cb:,.2f} vs P&L ${pd:,.2f} "
                f"(Δ ${d1:,.2f}); paid ${cc:,.2f} vs ${pp:,.2f} (Δ ${d2:,.2f}) — "
                f"{why}; spares left: {spares}")
        if spares <= 3:
            parts.append(f"⚠ only {spares} spare roster row(s) left — auto-add "
                         "goes silent at 0; extend the roster (see 9/6 playbook)")
    except Exception as exc:  # noqa: BLE001 — the tie-out must never kill payroll
        parts.append(f"tie-out check errored ({exc!r})")

    # Carlos 11/24: last Mon-Sun's apps set this Friday's % -- say who is due
    # 45% / 50% so it is never missed again (reports only, changes no pay).
    try:
        from automations.recruiting_report.fill import open_by_key as _obk
        from automations.vantura_payroll import cs_tidy as _ct
        _sh = _obk(sheet_id)
        _reps = [r[0].strip() for r in _sh.worksheet("Commission").get("A4:A80") if r and r[0].strip()]
        _reps = _reps[:_reps.index("TOTAL")] if "TOTAL" in _reps else _reps
        _al = _ct._alias_map(_sh)
        parts.append("pay levels: " + _ct.levels_report(
            _ct.levels_due(_sh.worksheet("NDS Sales Board").get("A4:Q40"),
                           _sh.worksheet("WeekData").get_all_values(), week),
            _ct.rates_for(_reps, _sh.worksheet("Rates").get_all_values(),
                          _sh.worksheet("Adjustments").get_all_values(), week, _al), _al))
    except Exception as exc:  # noqa: BLE001 -- never kills payroll
        parts.append(f"pay levels not checked ({type(exc).__name__})")

    checks = " | ".join(parts[1:])
    log("checks: " + checks)
    return {"summary": parts[0], "checks": checks}


# ---------------------------------------------------------------------------
# Commission Sheets, 'CS m.d' (Carlos 2026-11-15): one STATIC tab per week
# ending AT THE END of the MASTER BOARD's tab strip (newest leftmost in the
# block), so he flips tabs instead of the B1 dropdown + ~40s rebuild wait.
# The live Commission tab stays the engine (B1 is still set by the Wednesday
# load) and the P&L chain is untouched; this freezes the finished render each
# Wednesday. Rerun-safe: a same-name CS tab is replaced in place, so re-snap
# after every hand-applied adjustment batch:
#   PYTHONPATH=. .venv/bin/python -c "import datetime as dt; \
#     from automations.vantura_payroll.run import _snapshot_commission, \
#     SHEET_ID; _snapshot_commission(dt.date(2026,11,8), write=True, \
#     sheet_id=SHEET_ID)"
# History: 2026-11-04..11-15 the snapshots lived in the separate book below
# ('Vantura Commissions by Week'); all 21 tabs were copied onto the master as
# CS tabs on 11/15 and the book is FROZEN — don't write to it.
COMMISSIONS_BOOK_ID = "1jLiF63hKcV6X6j7DnTEKQr3Up6tnNwCuy9aUT7DxAoU"


def _snapshot_commission(week: dt.date, *, write: bool, sheet_id: str,
                         log=_log) -> str:
    """Copy the Commission tab (styling and all) into a static 'CS m.d' tab
    ON THE MASTER BOARD ITSELF, at the end of the tab strip (newest CS tab
    leftmost within the block), then overwrite every cell with its computed
    value — no RAW refs, no dropdown, instant to open. Carlos 2026-11-15:
    one tab per week ending named CS <wk> at the very end, instead of the
    Commission!B1 dropdown (which stays, machine-driven, for the engine).
    The old separate commissions book (COMMISSIONS_BOOK_ID) is frozen."""
    from automations.recruiting_report.fill import open_by_key
    name = f"CS {week.month}.{week.day}"
    if not write:
        log(f"dry-run: would snapshot Commission -> {name}")
        return ""
    sh = open_by_key(sheet_id)
    comm = sh.worksheet("Commission")
    b1 = comm.acell("B1", value_render_option="UNFORMATTED_VALUE").value
    if str(b1) != str(_week_num(week)):
        raise RuntimeError(f"Commission!B1={b1!r} != {_week_num(week)} — "
                           "won't snapshot another week's render")
    dest = sh
    props = comm.copy_to(sh.id)          # lands at the very end
    new_id = props["sheetId"]
    tabs = dest.worksheets()
    target_index = None
    for ws in tabs:
        if ws.title == name and ws.id != new_id:
            target_index = ws._properties["index"]   # replace in place
            dest.del_worksheet(ws)
    if target_index is None:
        cs = [w._properties["index"] for w in tabs
              if w.title.startswith("CS ") and w.id != new_id]
        # new week goes at the head of the CS block (newest leftmost);
        # with no CS tabs yet, it stays at the very end where copyTo put it
        target_index = min(cs) if cs else len(tabs) - 1
    grid = comm._properties["gridProperties"]
    dest.batch_update({"requests": [
        {"updateSheetProperties": {"properties": {
            "sheetId": new_id, "title": name, "index": target_index,
            "hidden": False},
            "fields": "title,index,hidden"}},
        {"setDataValidation": {"range": {  # the copied B1 dropdown is dead
            "sheetId": new_id, "startRowIndex": 0,
            "endRowIndex": grid["rowCount"], "startColumnIndex": 0,
            "endColumnIndex": grid["columnCount"]}}},
    ]})
    vals = comm.get(value_render_option="UNFORMATTED_VALUE")
    width = max((len(r) for r in vals), default=1)
    mat = [[("" if c is None else c)
            for c in list(r) + [""] * (width - len(r))] for r in vals]
    nws = dest.worksheet(name)
    nws.update(mat, "A1", raw=True)
    if grid["rowCount"] > len(mat):  # clear any stray formulas below
        nws.batch_clear([f"A{len(mat) + 1}:{grid['rowCount']}"])
    _mark_moved_lines(nws, mat, _transfer_rules(sh, log=log), log=log)
    # Carlos 11/24: first/second-week order counts + training bonuses, and no
    # leftover borders under the TOTAL row. Cosmetic -- never kills payroll.
    try:
        from automations.vantura_payroll.cs_tidy import (
            add_payout_column, add_rate_column, finish_cs)
        finish_cs(sh, nws, mat, week, log=log)
        add_payout_column(sh, nws, mat, log=log)       # before the Rate column: it works on G:O
        add_rate_column(sh, nws, mat, week, log=log)   # last: shifts E and everything right of it
    except Exception as e:  # noqa: BLE001
        log(f"commission sheet: finish SKIPPED ({type(e).__name__}: {e})")
    log(f"commission sheet: snapped {name} on the board ({len(mat)}x{width} cells)")
    return name


def payroll_holes(summary: str, checks: str, raf_note: str,
                  l2_err: str) -> list:
    """What this run left undone for Carlos — [] when the week is ready.

    2026-10-08: the 10/7 ticket stayed open after a clean re-run ("nothing can
    confirm it DELIVERED"). Not exit 0 (Eve 10/7): a run that loads RAW but
    skips the refresh, or whose Commission tab doesn't tie to the P&L, hands
    Carlos a wrong pack. Orphan payouts / few spare rows are findings he reads
    in the DM, not a failed run."""
    s, c, r = summary or "", checks or "", raf_note or ""
    holes = []
    if "SKIPPED" in s or not s.startswith("refresh"):
        holes.append("refresh not triggered")
    elif s.startswith("refresh: FAILED"):
        holes.append("refresh did not finish -- the P&L may be half-synced")
    if "tie-out FAILED" in c:
        holes.append("Commission does not tie to the P&L")
    if "tie-out check errored" in c:
        holes.append("tie-out check could not run")
    if "ORG DD sweep FAILED" in r:
        holes.append("ORG DD sweep failed")
    if l2_err:
        holes.append("Level-2 bonuses not added")
    return holes


def _record_delivery(week: dt.date, summary, checks, raf_note, l2_err) -> None:
    """Today's run manifest — what lets a clean live run close its ticket.
    Written after the kickoff step (the DM itself is off since 12/30). Never raises."""
    try:
        from automations.shared import run_manifest
        holes = payroll_holes(summary, checks, raf_note, l2_err)
        wk = f"week ending {week:%m/%d}"
        run_manifest.write_manifest(
            REPORT_ID, succeeded=[] if holes else [wk], failed=holes,
            note=(f"{wk}: " + ("; ".join(holes) if holes
                               else "loaded, refreshed, tied out")))
        _log(f"manifest: {'; '.join(holes) or 'clean'}")
    except Exception as e:  # noqa: BLE001
        _log(f"couldn't write the run manifest ({type(e).__name__}: {e}) — "
             "payroll is done, but the ticket won't close itself")


def _kickoff_dm(week: dt.date, raw_range, summary, checks, *, send: bool, log=_log) -> None:
    """DM Carlos as Lucy that the week is loaded and refreshed, and what's left
    for him (bonuses/no-pay/rates, verify, print; auto-locks Thu)."""
    lines = [
        f"🐺 Vantura payroll prep is done for week ending {week:%-m/%-d} "
        "(loaded + refreshed on Lucy 2).",
        f"• RAW rows: {raw_range}",
        f"• Sync summary: {summary}",
        f"• P&L checks: {checks}",
    ] + ([f"• Transfers ({TRANSFERS_TAB}): "
          + ("; ".join(_TRANSFERS_NOTE) if _TRANSFERS_NOTE else "no DD line matched a rule this week")]
         if _TRANSFERS_RULES_N[0] else []) + [
        "",
        "Left for you: enter this week's bonuses / no-pay / rate changes, then "
        "Refresh again, verify, and Print the commission pack. It auto-locks "
        "Thursday ~11am.",
    ]
    msg = "\n".join(lines)
    if not send:
        log("DRY-RUN kickoff DM (not sent):\n" + msg)
        return
    if not DM_RECIPIENTS:
        log("kickoff DM OFF (Carlos 2026-12-30) — summary only in this log:\n" + msg)
        return
    from automations.shared import slack_metrics_post as slack  # reuse "as Lucy"
    client = slack._bot_client()
    for u in DM_RECIPIENTS:
        uid = slack._resolve_user_id(client, u)
        ch = client.conversations_open(users=uid)["channel"]["id"]
        client.chat_postMessage(channel=ch, text=msg)
        log(f"kickoff DM sent to {uid}")


def _enrich_cols(xlsx: Path, week: dt.date, *, write: bool, sheet_id: str,
                 log=_log) -> tuple[int, int]:
    """Backfill RAW L:N (Commission Type / Category / Tier) for a week that is
    ALREADY loaded. Matches export rows to RAW rows by full content identity
    (rep, amount, campaign, product, customer) — Tableau row order is NOT
    stable across pulls. Any identity mismatch (late Smart Circle posts, a
    different Tableau slice) fails loud and writes nothing."""
    from automations.recruiting_report.fill import open_by_key
    headers, data = _read_export(xlsx, log=log)
    cmap = _map_columns(headers, log=log)
    if not all(c in cmap for c in ("L", "M", "N")):
        raise ValueError("export lacks Commission Type/Category/Tier — nothing to backfill")
    wnum = _week_num(week)

    # Same grand-total guard as the loader.
    if data:
        first = [str(c).strip() for c in data[0]]
        rep_val = first[cmap["B"]] if cmap["B"] < len(first) else ""
        if not rep_val or any("total" in c.lower() for c in first):
            data = data[1:]

    sh = open_by_key(sheet_id)
    raw = sh.worksheet("RAW")
    colA = raw.get(f"A2:A{raw.row_count}", value_render_option="UNFORMATTED_VALUE")
    wk_rows = [i + 2 for i, r in enumerate(colA) if r and str(r[0]) == str(wnum)]
    if not wk_rows:
        raise RuntimeError(f"week {wnum} not in RAW — load it first")
    first_row, last_row = min(wk_rows), max(wk_rows)
    if wk_rows != list(range(first_row, last_row + 1)):
        raise RuntimeError(f"week {wnum} rows non-contiguous ({first_row}..{last_row})")
    if len(data) != len(wk_rows):
        raise RuntimeError(
            f"row-count mismatch: export {len(data)} vs RAW {len(wk_rows)} "
            f"(rows {first_row}-{last_row}) — different slice or late posts; NOT writing.")

    def _money(v) -> float:
        s = str(v).replace("$", "").replace(",", "").strip()
        try:
            return float(s or 0)
        except ValueError:
            return 0.0

    # Content-based matching — Tableau does NOT keep a stable row order across
    # pulls, so positional alignment is wrong by construction. Key each row by
    # its full identity (rep, amount, campaign, product, customer); rows with
    # the same key are interchangeable, and they may only differ in L/M/N if
    # every row in the key-group agrees (else it's ambiguous -> fail loud).
    def _xkey(r):
        def c(col):
            i = cmap[col]
            return str(r[i] if i < len(r) else "").strip().lower()
        return (c("B"), round(_money(r[cmap["H"]] if cmap["H"] < len(r) else 0), 2),
                c("J"), c("K"), c("G"))

    from collections import defaultdict
    groups = defaultdict(list)
    for r in data:
        lmn_val = tuple(str(r[cmap[c]] if cmap[c] < len(r) else "").strip()
                        for c in ("L", "M", "N"))
        groups[_xkey(r)].append(lmn_val)

    got = raw.get(f"B{first_row}:K{last_row}", value_render_option="UNFORMATTED_VALUE")
    def _rkey(rr):
        rr = list(rr) + [""] * (10 - len(rr))
        return (str(rr[0]).strip().lower(), round(_money(rr[6]), 2),
                str(rr[8]).strip().lower(), str(rr[9]).strip().lower(),
                str(rr[5]).strip().lower())

    rkeys = [_rkey(rr) for rr in got]

    # Ambiguity is never tolerable: identical-looking rows carrying DIFFERENT
    # detail cannot be assigned to the right RAW row, so refuse outright.
    ambiguous = [k for k, v in groups.items() if len(set(v)) > 1]
    if ambiguous:
        raise RuntimeError(
            f"{len(ambiguous)} duplicate row-group(s) carry DIFFERENT "
            f"Type/Category/Tier — cannot assign safely: {ambiguous[:3]}")

    # A RAW row with no matching export row gets BLANK detail rather than
    # blocking the whole backfill: L:N are descriptive only (col I commission
    # is never touched), and a couple of rows always drift between the
    # Wednesday load and a later pull (returns re-posting, amount corrections).
    # A LARGE unmatched share still means the wrong slice -> fail loud.
    pool = {k: list(v) for k, v in groups.items()}
    lmn, unmatched = [], []
    for i, k in enumerate(rkeys):
        if pool.get(k):
            lmn.append(list(pool[k].pop()))
        else:
            lmn.append(["", "", ""])
            unmatched.append(first_row + i)
    limit = max(10, int(len(rkeys) * 0.02))
    if len(unmatched) > limit:
        raise RuntimeError(
            f"{len(unmatched)} of {len(rkeys)} RAW rows have no matching export "
            f"row (limit {limit}) — wrong slice or a stale export; NOT writing.")
    if unmatched:
        log(f"WARN: {len(unmatched)} RAW row(s) unmatched -> blank detail "
            f"(sheet rows {unmatched[:10]})")
    log(f"enrich: {len(lmn) - len(unmatched)}/{len(lmn)} rows content-matched "
        f"vs RAW {first_row}-{last_row}; would write L{first_row}:N{last_row}")
    from collections import Counter
    log("  Category counts: " + str(dict(Counter(r[1] or "<blank>" for r in lmn))))
    if not write:
        log("  (dry-run: nothing written)")
        return (first_row, last_row)
    raw.update(f"L{first_row}:N{last_row}", lmn, value_input_option="RAW")
    log(f"  WROTE RAW L{first_row}:N{last_row}")
    return (first_row, last_row)


# ---- Owner DD probe (Khalil Mansour's book, 2026-11-08) --------------------
# One captainship owner's ORG DD Detail lines -> that owner's own commission
# book ('DD RAW' tab). Spec: README tab section 9 of "Khalil Mansour
# Commissions & P&L". READ-ONLY on Tableau and on THIS board: it never touches
# RAW, Commission, Adjustments or the P&L — it writes only the owner book's
# 'DD RAW' + 'DD PULL LOG' tabs (or, if that book can't be opened, a
# '<Owner> DD RAW' tab on AUTOMATION MASTER next to 'DD Probe').
OWNER_DD_BOOKS = {
    "khalil mansour": "1Gfrgba1o9HkdPoP9m6oj-2SEWA4So-idpHaLyLMyDTk",
}
OWNER_DD_RAW_TAB = "DD RAW"
OWNER_DD_LOG_TAB = "DD PULL LOG"
AUTOMATION_MASTER_ID = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"


def _parse_mdy(s) -> "dt.date | None":
    """'10/18/2026' (or a date/datetime cell) -> date; None if it isn't one."""
    if isinstance(s, dt.datetime):
        return s.date()
    if isinstance(s, dt.date):
        return s
    t = str(s or "").strip()
    for f in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(t, f).date()
        except ValueError:
            continue
    return None


def _owner_money(v) -> float:
    """'$344.00' / '(12.50)' / 344 -> float; blank or junk -> 0.0."""
    if isinstance(v, (int, float)):
        return float(v)
    t = str(v or "").strip()
    if not t:
        return 0.0
    neg = t.startswith("(") and t.endswith(")")
    t = t.strip("()").replace("$", "").replace(",", "").strip()
    try:
        x = float(t)
    except ValueError:
        return 0.0
    return -x if neg else x


def _owner_cell(v, money: bool):
    """A crosstab cell as it goes into DD RAW: the money column as a number,
    dates as m/d/YYYY text, everything else as the text Tableau exported."""
    if money:
        return _owner_money(v)
    if isinstance(v, dt.datetime):
        return f"{v.month}/{v.day}/{v.year}"
    if isinstance(v, dt.date):
        return f"{v.month}/{v.day}/{v.year}"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return "" if v is None else str(v)


def _owner_dd_probe(owner: str, weeks_csv: "str | None", log=_log, *,
                    skip_tieout: bool = False, forms_override=None,
                    skip_discover: bool = False, tab_suffix: str = "") -> int:
    from collections import Counter, defaultdict
    from automations.vantura_churn import cdp_pull
    from automations.override_bulletin.pulls import _with_filter

    lines: list[str] = []

    def plog(msg):
        log(msg)
        lines.append(str(msg))

    def _flush():
        """Partial log to the Sheet after every pull, so a run killed at its
        timeout still leaves what it learned (the 18:53 run left nothing)."""
        try:
            _owner_dd_write_log(owner, lines, log=lambda *_: None,
                                tab_suffix=tab_suffix)
        except Exception:  # noqa: BLE001
            pass

    def _n(s) -> str:
        return " ".join(str(s or "").lower().split())

    # Weeks = week-ending SUNDAYS (the book's convention; the DD view labels
    # a week with its Saturday AND its Sunday, see _dd_week_strs).
    if weeks_csv:
        weeks = sorted({dt.datetime.strptime(w.strip(), "%Y-%m-%d").date()
                        for w in weeks_csv.split(",") if w.strip()})
    else:
        weeks = [week_ending()]
    # Tableau's cl.DD Week is the weekend the lines POSTED; Smart Circle pays
    # them the following Saturday, and this book labels a week by the Sunday
    # after that deposit (README: the Sat 11/7 DD email is 'WE 11.8'). Verified
    # 2026-11-08: the lines dated 10/31 + 11/1 sum to the penny to the Program
    # Summary total for the week processed 11/2-11/8. So WE m.d holds the lines
    # whose cl.DD Week is that Sunday minus 7 (Sun) and minus 8 (Sat) days.
    # (The Vantura board labels the SAME lines by their cl.DD Week Sunday, one
    # label earlier - Vantura 'WE 11.1' == this book's 'WE 11.8'.)
    DD_WEEK_LAG = dt.timedelta(days=7)
    want: dict[str, dt.date] = {}
    labels_of: dict = {}
    for wk in weeks:
        labels_of[wk] = set(_dd_week_strs(wk - DD_WEEK_LAG))
        for s in labels_of[wk]:
            want[s] = wk
    plog(f"owner-dd: owner={owner!r} weeks={[w.isoformat() for w in weeks]} -> "
         f"cl.DD Week labels {dict((w.isoformat(), sorted(l)) for w, l in labels_of.items())}")

    out_dir = REPO_ROOT / "output" / "vantura_payroll"
    out_dir.mkdir(parents=True, exist_ok=True)
    header: "list[str] | None" = None
    pulled: list = []                       # (pull tag, row)

    def _pull(tag: str, url: str):
        """One crosstab download -> (header, rows, Counter of DD weeks read
        back), or (None, None, None). The read-back is how we know a URL
        filter TOOK: Tableau silently ignores a mis-named one and returns its
        default (latest) week - the 10/19 trap."""
        import re as _re
        out = out_dir / ("ORG DD Detail " + _re.sub(r"[^A-Za-z0-9._-]+", "_", tag) + ".xlsx")
        if out.exists():
            out.unlink()
        try:
            cdp_pull.download_views([(url, ORG_DD_SHEET, str(out))], log=log)
        except Exception as e:  # noqa: BLE001
            plog(f"[{tag}] pull failed: {str(e)[:140]}")
            return None, None, None
        if not out.exists():
            plog(f"[{tag}] no crosstab landed")
            return None, None, None
        hdr, data = _read_export(out, log=log)
        hdr = [str(h).strip() for h in hdr]
        hl = [h.lower() for h in hdr]
        if "cl.dd week" not in hl:
            plog(f"[{tag}] headers: {hdr}")
            plog(f"[{tag}] no 'cl.DD Week' column - cannot pin weeks; skipping")
            return None, None, None
        wk_i = hl.index("cl.dd week")
        wks = Counter(_owner_cell(r[wk_i], False) for r in data
                      if wk_i < len(r) and _parse_mdy(_owner_cell(r[wk_i], False)))
        plog(f"[{tag}] {len(data)} rows; DD weeks read back: {dict(wks.most_common(12))}")
        _flush()
        return hdr, data, wks

    # 1) The unfiltered view = Tableau's latest DD week(s). A requested week
    #    already in it needs no filter.
    hdr0, data0, wks0 = _pull("default", ORG_DD_URL)
    default_weeks: set = set(wks0) if wks0 else set()
    covered: set = set()
    if hdr0:
        header = hdr0
        pulled.extend(("default", r) for r in data0)
        covered = {wk for wk, labels in labels_of.items() if labels & default_weeks}
        plog(f"[default] covers WE {sorted(w.isoformat() for w in covered) or 'none'}")

    # 1b) What filter / parameter cards does the view actually show? Logged
    #     once so a miss below can be fixed without guessing (patchright
    #     session, ~1 min; never fails the probe).
    if not skip_discover:
        try:
            from automations.shared.tableau_patchright import tableau_session
            with tableau_session(verbose=False) as pg:
                pg.goto(ORG_DD_URL, wait_until="domcontentloaded")
                pg.wait_for_timeout(30_000)
                for fr in pg.frames:
                    try:
                        txt = fr.evaluate("() => document.body ? document.body.innerText : ''") or ""
                    except Exception:  # noqa: BLE001
                        continue
                    if len(txt) < 300:
                        continue
                    plog(f"[discover] frame {fr.url[:70]} text ({len(txt)} chars):")
                    flat = " / ".join(t.strip() for t in txt.splitlines() if t.strip())[:1800]
                    for i in range(0, len(flat), 180):
                        plog("[discover]   " + flat[i:i + 180])
                    try:
                        ctl = fr.evaluate(
                            "() => Array.from(document.querySelectorAll("
                            "'[class*=\"Parameter\"],[class*=\"Filter\"],[role=\"combobox\"],"
                            "[class*=\"ComboBox\"],[class*=\"tab-widget\"]')).slice(0, 80)"
                            ".map(e => ((e.className||'')+'').slice(0,50)+' | '+"
                            "((e.innerText||'').trim().replace(/\\s+/g,' ').slice(0,60)))"
                            ".filter((v,i,a) => a.indexOf(v) === i)") or []
                        for c in ctl[:40]:
                            plog("[discover]   ctl " + str(c))
                    except Exception as e:  # noqa: BLE001
                        plog(f"[discover]   ctl scan failed: {str(e)[:80]}")
            _flush()
        except Exception as e:  # noqa: BLE001
            plog(f"[discover] skipped: {str(e)[:120]}")

    # 2) Older weeks: a URL filter on the view, best guess first; the first
    #    form that validates is reused for the next week.
    # An EMPTY viz ("0 thumbs in the Crosstab dialog") means the param was
    # recognised but matched nothing: the view already pins cl.DD Week to its
    # latest week, so a second filter on that field for an older week yields
    # nothing (cl.DD Week forms, 2026-11-08 18:53 run). cl.DD Date on the
    # DOWNLINEVIEW is silently ignored (the 10/19 probe). The workbook's
    # PROGRAM SUMMARY pins a week with its 'Processed Week' parameter (Monday,
    # ISO - opt_phase._program_summary_url), and a workbook parameter applies
    # to every sheet that uses it, so try that first. Each empty form costs
    # three download attempts (~8 min), so the list is short.
    FORMS = [
        ("Processed Week", "{mon_iso}"),
        ("Processed Week", "{we_iso}"),
    ]
    if forms_override:
        FORMS = forms_override
    good_form = None
    for wk in weeks:
        if wk in covered:
            continue
        labels = labels_of[wk]
        sun = wk - DD_WEEK_LAG
        sat = sun - dt.timedelta(days=1)
        fmt = dict(sat_mdy=f"{sat.month}/{sat.day}/{sat.year}",
                   sun_mdy=f"{sun.month}/{sun.day}/{sun.year}",
                   sat_iso=sat.isoformat(), sun_iso=sun.isoformat(),
                   mon_iso=(wk - dt.timedelta(days=6)).isoformat(),   # the processed week's Monday
                   we_iso=wk.isoformat(), y=sun.year, m=sun.month)
        forms = ([good_form] if good_form else []) + [f for f in FORMS if f != good_form]
        hit = False
        for field, tmpl in forms:
            val = tmpl.format(**fmt)
            tag = f"WE {wk.month}.{wk.day} {field}={val}"
            hdr2, data2, wks2 = _pull(tag, _with_filter(ORG_DD_URL, field, val))
            if hdr2 is None:
                continue
            got = set(wks2)
            if not (got & labels) or got == default_weeks or len(data2) < 20:
                plog(f"[{tag}] filter did NOT take - next form")
                continue
            if header is None:
                header = hdr2
            elif hdr2 != header:
                plog(f"[{tag}] WARNING: header differs from the first file: {hdr2}")
            extra = sorted(got - labels)
            plog(f"[{tag}] filter TOOK" + (f" (also returned weeks {extra}; kept only "
                                            "if another requested week)" if extra else ""))
            pulled.extend((tag, r) for r in data2)
            good_form = (field, tmpl)
            hit = True
            break
        if not hit:
            plog(f"WARNING: no URL filter form pinned WE {wk.month}.{wk.day} "
                 f"(cl.DD Week {sorted(labels)}) - that week is NOT in DD RAW")

    if header is None or not pulled:
        plog("STOP: nothing pulled — DD RAW left untouched")
        _owner_dd_write_log(owner, lines, log, tab_suffix=tab_suffix)
        return 4
    plog(f"crosstab header ({len(header)} cols): {header}")
    hl = [h.lower() for h in header]
    try:
        oi = hl.index("cl.icd owner name")
        wk_i = hl.index("cl.dd week")
    except ValueError:
        plog(f"STOP: owner/week column missing — headers: {header}")
        _owner_dd_write_log(owner, lines, log, tab_suffix=tab_suffix)
        return 4
    total_i = next((i for i, h in enumerate(hl) if h == "total $ to icd"), None)
    if total_i is None:
        total_i = next((i for i, h in enumerate(hl) if "total $" in h), None)
    key_i = next((i for i, h in enumerate(hl) if "unique key" in h), None)
    plog(f"columns: owner={header[oi]!r} week={header[wk_i]!r} "
         f"money={header[total_i] if total_i is not None else None!r} "
         f"dedupe key={header[key_i] if key_i is not None else '(whole row)'!r}")

    # Owner match — exact (case/space-insensitive) first; if that finds nothing,
    # the single owner sharing a name token (a 'Mansour, Khalil' spelling).
    owner_n = _n(owner)
    owners = Counter(_n(r[oi]) for _, r in pulled if oi < len(r))
    mine = [(p, r) for p, r in pulled if oi < len(r) and _n(r[oi]) == owner_n]
    if not mine:
        toks = set(owner_n.replace(",", " ").split())
        fuzzy = sorted(o for o in owners if toks & set(o.replace(",", " ").split()))
        plog(f"no exact owner match for {owner!r}; owners sharing a name token: {fuzzy}")
        if len(fuzzy) == 1:
            owner_n = fuzzy[0]
            mine = [(p, r) for p, r in pulled if oi < len(r) and _n(r[oi]) == owner_n]
            plog(f"using the view's spelling {owner_n!r}")
    plog(f"owner lines across the Period file(s): {len(mine)}; DD weeks: "
         f"{dict(Counter(_owner_cell(r[wk_i], False) for _, r in mine))}")

    # Keep the requested weeks only; dedupe on cl.Unique Key across the Period
    # files (a week pulled under both months appears twice).
    kept: list[tuple[dt.date, list]] = []
    seen: set = set()
    dupes = 0
    for p, r in mine:
        wk_s = _owner_cell(r[wk_i], False)
        if wk_s not in want:
            continue
        k = (str(r[key_i]).strip() if key_i is not None and key_i < len(r)
             and str(r[key_i]).strip() else None)
        if k is None:
            k = tuple(_owner_cell(c, False) for c in r)
        if k in seen:
            dupes += 1
            continue
        seen.add(k)
        kept.append((want[wk_s], list(r) + [""] * (len(header) - len(r))))
    kept.sort(key=lambda t: t[0])         # one block per DD week, oldest first
    plog(f"kept {len(kept)} line(s) for {len(weeks)} week(s); {dupes} duplicate(s) "
         "dropped across Period files")
    week_sum: dict = defaultdict(float)
    week_n: dict = defaultdict(int)
    for wk, r in kept:
        week_n[wk] += 1
        if total_i is not None:
            week_sum[wk] += _owner_money(r[total_i])
    for wk in weeks:
        plog(f"[WE {wk.month}.{wk.day}] {week_n.get(wk, 0)} line(s), "
             f"Total $ to ICD = ${week_sum.get(wk, 0.0):,.2f}")
        if not week_n.get(wk):
            plog(f"[WE {wk.month}.{wk.day}] WARNING: no lines — late post, or "
                 "the week isn't in the pulled Period(s)")

    rows_out = [list(header)] + [
        [_owner_cell(c, j == total_i) for j, c in enumerate(r)] for _, r in kept]
    # A local copy for `lucy logtail` / a hand check on the runner.
    try:
        import csv as _csv
        local = out_dir / f"{owner.replace(' ', '_')}_dd_raw.tsv"
        with open(local, "w", newline="", encoding="utf-8") as fh:
            _csv.writer(fh, delimiter="\t").writerows(rows_out)
        plog(f"local copy: {local}")
    except Exception as e:  # noqa: BLE001
        plog(f"local copy failed: {e!r}")

    # Write DD RAW (clear first; header row 1; every column in crosstab order).
    from automations.recruiting_report import fill as _f
    gc = _f._client()
    book_id = OWNER_DD_BOOKS.get(owner_n) or OWNER_DD_BOOKS.get(_n(owner))
    wrote = False
    if book_id:
        try:
            book = gc.open_by_key(book_id)
            ws = book.worksheet(OWNER_DD_RAW_TAB)
            ws.clear()
            need_r, need_c = len(rows_out) + 5, len(header)
            if ws.row_count < need_r or ws.col_count < need_c:
                ws.resize(rows=max(ws.row_count, need_r),
                          cols=max(ws.col_count, need_c))
            ws.update(rows_out, "A1", value_input_option="RAW")
            plog(f"WROTE '{OWNER_DD_RAW_TAB}' in book {book_id}: "
                 f"{len(rows_out) - 1} line(s) + header")
            wrote = True
        except Exception as e:  # noqa: BLE001
            plog(f"owner book write failed ({e!r})"[:220] + " — falling back to "
                 "AUTOMATION MASTER")
    if not wrote:
        try:
            import gspread as _gs
            ctl = gc.open_by_key(AUTOMATION_MASTER_ID)
            # --dd-tab-suffix keeps two queued runs (e.g. 8 + 7 weeks) from
            # overwriting each other's fallback tab.
            tname = f"{owner} DD RAW{(' ' + tab_suffix) if tab_suffix else ''}"[:99]
            try:
                t = ctl.worksheet(tname)
                t.clear()
            except _gs.WorksheetNotFound:
                t = ctl.add_worksheet(tname, rows=len(rows_out) + 20,
                                      cols=max(16, len(header)))
            if t.row_count < len(rows_out) + 5 or t.col_count < len(header):
                t.resize(rows=max(t.row_count, len(rows_out) + 5),
                         cols=max(t.col_count, len(header)))
            t.update(rows_out, "A1", value_input_option="RAW")
            plog(f"WROTE fallback tab '{tname}' on AUTOMATION MASTER: "
                 f"{len(rows_out) - 1} line(s) + header")
        except Exception as e:  # noqa: BLE001
            plog(f"fallback write failed too: {str(e)[:160]}")

    # Tie-out: the Program Summary downline grid (the --rafdd-probe code) for
    # the same weeks — the owner's corp total should equal the line sum.
    try:
        if skip_tieout:
            raise RuntimeError("--skip-tieout")
        from automations.shared.tableau_patchright import tableau_session
        from automations.recruiting_report.opt_phase import (
            PROGRAM_SUMMARY_XY_CANDIDATES, PROGRAM_SUMMARY_VIEWPORT,
            _program_summary_url, scrape_view_data)
        with tableau_session(verbose=False) as page:
            for wk in weeks:
                url = _program_summary_url(wk)
                done = False
                for xy in PROGRAM_SUMMARY_XY_CANDIDATES:
                    try:
                        fields, records = scrape_view_data(
                            url, verbose=False, page=page, activate_xy=xy,
                            viewport=PROGRAM_SUMMARY_VIEWPORT)
                    except Exception as e:  # noqa: BLE001
                        plog(f"[WE {wk.month}.{wk.day}] summary scrape at {xy} "
                             f"failed: {str(e)[:100]}")
                        continue
                    if len(records) < 5:
                        plog(f"[WE {wk.month}.{wk.day}] {xy} -> {len(records)} "
                             "row(s), retry")
                        continue
                    fl = [str(f).lower() for f in fields]
                    t_i = next((i for i, f in enumerate(fl) if "total $" in f), None)
                    hits = [r for r in records
                            if any(owner_n == _n(c) or owner_n in _n(c) for c in r)]
                    plog(f"[WE {wk.month}.{wk.day}] downline grid {len(records)} "
                         f"rows; fields: {fields}")
                    for r in hits[:12]:
                        plog(f"[WE {wk.month}.{wk.day}] SUMMARY | "
                             + " | ".join(str(x)[:28] for x in r))
                    if t_i is not None and hits:
                        corp = sum(_owner_money(r[t_i]) for r in hits if t_i < len(r))
                        ls = week_sum.get(wk, 0.0)
                        verdict = "OK" if abs(corp - ls) < 0.005 else "WARNING mismatch"
                        plog(f"[WE {wk.month}.{wk.day}] TIE-OUT {owner}: Program "
                             f"Summary ${corp:,.2f} vs DD lines ${ls:,.2f} -> {verdict}")
                    else:
                        plog(f"[WE {wk.month}.{wk.day}] TIE-OUT: owner row not found "
                             "in the downline grid (see fields above)")
                    done = True
                    break
                if not done:
                    plog(f"[WE {wk.month}.{wk.day}] NO downline grid captured")
    except Exception as e:  # noqa: BLE001
        plog(f"tie-out skipped: {str(e)[:160]}")

    _owner_dd_write_log(owner, lines, log, gc=gc, tab_suffix=tab_suffix)
    return 0


def _owner_dd_write_log(owner: str, lines: list, log=_log, gc=None,
                        tab_suffix: str = "") -> None:
    """The probe's log, readable from any machine: the owner book's
    'DD PULL LOG' tab, else 'DD Probe' on AUTOMATION MASTER."""
    try:
        if gc is None:
            from automations.recruiting_report import fill as _f
            gc = _f._client()
        import gspread as _gs
        book_id = OWNER_DD_BOOKS.get(" ".join(owner.lower().split()))
        targets = ([(book_id, OWNER_DD_LOG_TAB)] if book_id else []) + \
                  [(AUTOMATION_MASTER_ID,
                    "DD Probe" + ((" " + tab_suffix) if tab_suffix else ""))]
        for bid, tab in targets:
            try:
                b = gc.open_by_key(bid)
                try:
                    t = b.worksheet(tab)
                    t.clear()
                except _gs.WorksheetNotFound:
                    t = b.add_worksheet(tab, rows=600, cols=2)
                if t.row_count < len(lines) + 2:
                    t.resize(rows=len(lines) + 2)
                t.update([[ln] for ln in lines[:580]], "A1", value_input_option="RAW")
                log(f"owner-dd: {len(lines)} log line(s) -> '{tab}' ({bid[:8]}…)")
                return
            except Exception as e:  # noqa: BLE001
                log(f"owner-dd: log write to '{tab}' failed ({str(e)[:120]})")
    except Exception as e:  # noqa: BLE001
        log(f"owner-dd: log write failed ({e!r})")


# ---- Owner ORDER LOG probe (Khalil's book, 2026-11-08) --------------------
# The NDS-SN (RES-ATT-OOF) ORDER LOG .csv (office_metrics.nds_orderlog), Order
# Date window = the last N full weeks, sliced to one owner, written to the
# owner book's 'ORDER LOG RAW' tab (fallback: '<Owner> ORDER LOG RAW' on
# AUTOMATION MASTER). READ-ONLY on Tableau; never touches this board.
OWNER_OL_TAB = "ORDER LOG RAW"


def _owner_orderlog_probe(owner: str, weeks_back: int = 8, log=_log, lead_rep_id: str = "",
                          chunk_weeks: int = 0, tab_suffix: str = "", end_date: "dt.date | None" = None) -> int:
    from collections import Counter
    from automations.office_metrics import nds_orderlog as NO
    from automations.shared.tableau_patchright import tableau_session
    lines: list[str] = []

    def plog(msg):
        log(msg)
        lines.append(str(msg))

    def _n(s) -> str:
        return " ".join(str(s or "").lower().split())

    today = dt.date.today()
    end = end_date or today
    we = week_ending(end)                        # most recent Sunday on/before the end
    start = we - dt.timedelta(days=7 * weeks_back - 1)   # Monday, N weeks back
    url = NO._orderlog_url(start, end)
    plog(f"owner-orderlog: owner={owner!r} Order Date {start} .. {end} ({weeks_back} wks) url={url[:120]}")
    out_dir = REPO_ROOT / "output" / "vantura_payroll"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"nds_orderlog_{owner.replace(' ', '_')}_{today.isoformat()}.csv"

    def _looks_like_csv(b: bytes) -> bool:
        head = b[:4000].decode("utf-8-sig", errors="replace")
        first = head.splitlines()[0] if head else ""
        return "<html" not in head.lower() and "<!doctype" not in head.lower() and first.count(",") >= 5

    # The export is CAPPED: a 52-week pull on 2026-11-08 came back with exactly
    # 8,192 rows (2^13) for 5 owners (Carlos 2026-11-09: "are you sure you're
    # not just capped on how many dates you can view at once?"). --ol-chunk-weeks N
    # pulls the window in N-week slices and stitches them; every slice's row
    # count is logged so a slice that hits the cap is visible.
    EXPORT_CAP = 8192

    def _fetch(u: str, label: str) -> bytes:
        for attempt in (1, 2, 3):
            try:
                with tableau_session(verbose=False) as page:
                    r = page.context.request.get(u, timeout=300_000)
                    b = r.body() or b""
                    ok = r.status == 200 and len(b) >= 500 and _looks_like_csv(b)
                    plog(f"[orderlog] {label} csv status={r.status} bytes={len(b):,} valid={ok} (try {attempt}/3)")
                    if ok:
                        return b
                    if r.status == 200 and not b.strip():
                        return b"EMPTY"           # a window with no orders at all (e.g. before the data starts)
                    plog("[orderlog] body head: " + b[:150].decode("utf-8-sig", "replace").replace("\n", " "))
            except Exception as e:  # noqa: BLE001
                plog(f"[orderlog] {label} try {attempt} failed: {str(e)[:140]}")
        return b""

    windows = [(start, end)]
    if chunk_weeks and chunk_weeks > 0:
        windows = []
        a = start
        while a <= end:
            b_ = min(end, a + dt.timedelta(days=7 * chunk_weeks - 1))
            windows.append((a, b_))
            a = b_ + dt.timedelta(days=1)
        plog(f"[orderlog] chunked pull: {len(windows)} window(s) of {chunk_weeks} wk")
    header: list[str] = []
    data: list[list[str]] = []
    seen_rows: set = set()
    capped = 0
    for k, (a, b_) in enumerate(windows, 1):
        body = _fetch(NO._orderlog_url(a, b_), f"[{a}..{b_}]")
        if body == b"EMPTY":
            plog(f"[orderlog] window {a}..{b_}: 0 rows (empty export)")
            continue
        if not body:
            plog(f"STOP: no ORDER LOG csv for window {a}..{b_}")
            _owner_dd_write_log(owner, lines, log, tab_suffix=tab_suffix)
            return 4
        part = out.with_name(out.stem + (f"_{k}" if len(windows) > 1 else "") + out.suffix)
        part.write_bytes(body)
        rows = NO._read_csv(part)
        hdr = [str(h).strip() for h in rows[0]]
        if not header:
            header = hdr
        elif hdr != header:
            plog(f"[orderlog] window {k}: header differs ({len(hdr)} cols vs {len(header)}) -- mapping by name")
        idx = [hdr.index(h) if h in hdr else None for h in header]
        n_new = n_rows = 0
        for r in rows[1:]:
            if not any(str(c).strip() for c in r):
                continue
            n_rows += 1
            rr = [(r[i] if (i is not None and i < len(r)) else "") for i in idx]
            key = tuple(rr)
            if key in seen_rows:
                continue
            seen_rows.add(key)
            data.append(rr)
            n_new += 1
        hit = n_rows >= EXPORT_CAP
        capped += int(hit)
        plog(f"[orderlog] window {a}..{b_}: {n_rows:,} rows ({n_new:,} new){'  ** AT THE 8,192 CAP -- narrow the window **' if hit else ''}")
    if capped:
        plog(f"[orderlog] WARNING: {capped} window(s) hit the export cap; the log is INCOMPLETE there")
    else:
        plog(f"[orderlog] no window hit the {EXPORT_CAP:,}-row cap; stitched {len(data):,} rows from {len(windows)} window(s)")
    plog(f"[orderlog] {len(data)} rows; header ({len(header)}): {header}")
    hl = [h.lower() for h in header]
    oc = next((i for i, h in enumerate(hl) if h.startswith("owner")), None)
    if oc is None:
        plog("STOP: no Owner column")
        _owner_dd_write_log(owner, lines, log, tab_suffix=tab_suffix)
        return 4
    toks = [t for t in _n(owner).split() if t]
    by_owner = [r for r in data if len(r) > oc and all(t in _n(r[oc]) for t in toks)]
    owners = Counter(_n(r[oc]).split("[")[0].strip() for r in data if len(r) > oc)
    plog(f"[orderlog] owners in file: {len(owners)}; {owner!r} rows by Owner & Office: {len(by_owner)}")
    # LEAD REP (Carlos 2026-11-08: "all the reps under Khalil's lead rep in
    # Tableau"): the view's icd.Lead Rep ID is the owner's ICD id, and it stays
    # on a rep's orders after the rep leaves or transfers. When given, it is
    # the primary filter and the Owner & Office match is only a fallback.
    lr_i = next((i for i, h in enumerate(hl) if "lead rep" in h), None)
    if lead_rep_id and lr_i is not None:
        by_lead = [r for r in data if len(r) > lr_i and str(r[lr_i]).strip() == str(lead_rep_id).strip()]
        plog(f"[orderlog] rows with icd.Lead Rep ID={lead_rep_id}: {len(by_lead)}; their Owner & Office: "
             f"{dict(Counter(_n(r[oc]).split('[')[0].strip()[:30] for r in by_lead).most_common(6))}")
        ids_owner = Counter(str(r[lr_i]).strip() for r in by_owner)
        plog(f"[orderlog] Lead Rep IDs seen on the owner's own rows: {dict(ids_owner.most_common(5))}")
        if by_lead:
            by_owner = by_lead
    elif lead_rep_id:
        plog("[orderlog] no 'lead rep' column in the export — using Owner & Office")
    # ALSO keep rows whose Rep is one of the owner's PAID reps (from the DD RAW
    # fallback tab this probe's sibling wrote): a rep who left or transferred
    # shows under another Owner & Office in the order log, yet the owner was
    # paid on their lines (2026-11-08: 12 of Khalil's 38 paid reps had no
    # order-log rows under his owner filter).
    rep_i = next((i for i, h in enumerate(hl) if h == "rep"), None)
    num_i = next((i for i, h in enumerate(hl) if h == "rep.rep number" or h.endswith("rep number")), None)
    # whole-file picture: who else is in Carlos's export, and under which lead-rep codes
    plog(f"[orderlog] whole file: {len(data):,} rows; rows by Owner & Office: "
         f"{dict(Counter(_n(r[oc]).split('[')[0].strip()[:28] for r in data if len(r) > oc).most_common(8))}")
    if lr_i is not None:
        plog(f"[orderlog] whole file: Lead Rep IDs: {dict(Counter(str(r[lr_i]).strip() for r in data if len(r) > lr_i).most_common(10))}")
    if rep_i is not None:
        plog(f"[orderlog] whole file: {len({r[rep_i] for r in data if len(r) > rep_i})} distinct reps")
    mine = list(by_owner)
    try:
        from automations.recruiting_report import fill as _f0
        import re as _re2
        _ctl = _f0._client().open_by_key(AUTOMATION_MASTER_ID)
        paid_reps: set = set()
        paid_nums: set = set()
        dd_tabs = [w.title for w in _ctl.worksheets() if w.title.startswith(f"{owner} DD RAW")]
        import time as _time
        for _k, _t in enumerate(dd_tabs):
            if _k:
                _time.sleep(1.5)                 # 5+ tab reads back to back tripped the 60/min read quota (2026-11-09)
            for _try in (1, 2, 3):
                try:
                    _dd = _ctl.worksheet(_t).get_all_values()
                    break
                except Exception:  # noqa: BLE001
                    if _try == 3:
                        raise
                    _time.sleep(20)
            if not _dd:
                continue
            _h = [str(h).strip().lower() for h in _dd[0]]
            _ri = _h.index("rep.name") if "rep.name" in _h else None
            _ni = _h.index("cl.icd rep name") if "cl.icd rep name" in _h else None
            for r in _dd[1:]:
                if _ri is not None and len(r) > _ri and r[_ri].strip():
                    paid_reps.add(_n(_re2.sub(r"\s*\(\d+\)\s*$", "", r[_ri])))
                for _c in (_ri, _ni):
                    if _c is not None and len(r) > _c:
                        m = _re2.search(r"\((\d+)\)\s*$", r[_c])
                        if m:
                            paid_nums.add(m.group(1))
        plog(f"[orderlog] paid reps from {len(dd_tabs)} DD RAW tab(s): {len(paid_reps)} names, {len(paid_nums)} rep numbers")
        seen = {id(r) for r in mine}
        extra = [r for r in data if id(r) not in seen and (
            (rep_i is not None and len(r) > rep_i and _n(r[rep_i]) in paid_reps)
            or (num_i is not None and len(r) > num_i and str(r[num_i]).strip() in paid_nums))]
        mine += extra
        plog(f"[orderlog] + {len(extra)} row(s) by paid-rep name/number; their Owner & Office: "
             f"{dict(Counter(_n(r[oc]).split('[')[0].strip()[:30] for r in extra).most_common(6))}"
             + (f"; their Lead Rep IDs: {dict(Counter(str(r[lr_i]).strip() for r in extra).most_common(6))}" if lr_i is not None else ""))
        # which paid reps are STILL nowhere in the file (by name or number)?
        in_file_names = {_n(r[rep_i]) for r in data if rep_i is not None and len(r) > rep_i}
        in_file_nums = {str(r[num_i]).strip() for r in data if num_i is not None and len(r) > num_i}
        missing = sorted(n for n in paid_reps if n not in in_file_names)
        plog(f"[orderlog] paid reps with NO rows anywhere in the export: {len(missing)} of {len(paid_reps)}; "
             f"rep numbers absent: {len([x for x in paid_nums if x not in in_file_nums])} of {len(paid_nums)}")
        plog("[orderlog] missing names: " + ", ".join(missing)[:1500])
    except Exception as e:  # noqa: BLE001
        plog(f"[orderlog] paid-rep widening skipped: {str(e)[:120]}")
    if not mine:
        plog("[orderlog] owner values sample: " + "; ".join(list(owners)[:15]))
    # read-back: order-date weeks + status mix for the owner
    od = next((i for i, h in enumerate(hl) if "order date" in h), None)
    st = next((i for i, h in enumerate(hl) if h in ("dtr status", "spe.status") or "status" in h), None)
    rep = next((i for i, h in enumerate(hl) if h == "rep" or h.endswith(" rep") or h.startswith("rep")), None)
    if od is not None:
        wk = Counter()
        for r in mine:
            d = _parse_mdy(r[od]) if od < len(r) else None
            if d:
                sun = d + dt.timedelta(days=(6 - d.weekday()))
                wk[f"{sun.month}/{sun.day}"] += 1
        plog(f"[orderlog] owner rows by Order-Date week ending: {dict(sorted(wk.items(), key=lambda kv: _parse_mdy(kv[0] + '/2026') or dt.date.min))}")
    if st is not None:
        plog(f"[orderlog] status mix: {dict(Counter(r[st] for r in mine if st < len(r)).most_common(10))}")
    if rep is not None:
        plog(f"[orderlog] reps: {len({r[rep] for r in mine if rep < len(r)})}")
    rows_out = [header] + [[_owner_cell(c, False) for c in r] + [""] * (len(header) - len(r)) for r in mine]
    try:
        import csv as _csv
        with open(out_dir / f"{owner.replace(' ', '_')}_orderlog_raw.tsv", "w", newline="", encoding="utf-8") as fh:
            _csv.writer(fh, delimiter="\t").writerows(rows_out)
    except Exception as e:  # noqa: BLE001
        plog(f"local copy failed: {e!r}")
    from automations.recruiting_report import fill as _f
    gc = _f._client()
    book_id = OWNER_DD_BOOKS.get(_n(owner))
    wrote = False
    if book_id and not tab_suffix:      # a suffixed run never touches the book's live tab
        try:
            import gspread as _gs
            b = gc.open_by_key(book_id)
            try:
                ws = b.worksheet(OWNER_OL_TAB)
                ws.clear()
            except _gs.WorksheetNotFound:
                ws = b.add_worksheet(OWNER_OL_TAB, rows=len(rows_out) + 20, cols=max(20, len(header)))
            if ws.row_count < len(rows_out) + 5 or ws.col_count < len(header):
                ws.resize(rows=max(ws.row_count, len(rows_out) + 5), cols=max(ws.col_count, len(header)))
            ws.update(rows_out, "A1", value_input_option="RAW")
            plog(f"WROTE '{OWNER_OL_TAB}' in book {book_id}: {len(rows_out) - 1} row(s) + header")
            wrote = True
        except Exception as e:  # noqa: BLE001
            plog(f"owner book write failed ({e!r})"[:220] + " — falling back to AUTOMATION MASTER")
    if not wrote:
        try:
            import gspread as _gs
            ctl = gc.open_by_key(AUTOMATION_MASTER_ID)
            tname = f"{owner} ORDER LOG RAW{(' ' + tab_suffix) if tab_suffix else ''}"[:99]
            try:
                t = ctl.worksheet(tname)
                t.clear()
            except _gs.WorksheetNotFound:
                t = ctl.add_worksheet(tname, rows=len(rows_out) + 20, cols=max(20, len(header)))
            if t.row_count < len(rows_out) + 5 or t.col_count < len(header):
                t.resize(rows=max(t.row_count, len(rows_out) + 5), cols=max(t.col_count, len(header)))
            t.update(rows_out, "A1", value_input_option="RAW")
            plog(f"WROTE fallback tab '{tname}' on AUTOMATION MASTER: {len(rows_out) - 1} row(s) + header")
        except Exception as e:  # noqa: BLE001
            plog(f"fallback write failed too: {str(e)[:160]}")
    _owner_dd_write_log(owner, lines, log, gc=gc, tab_suffix=tab_suffix)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Vantura weekly payroll prep (Lucy 2).")
    ap.add_argument("--refresh-only", action="store_true",
                    help="just trigger 'Refresh commission sheets' on the board "
                         "(apiRefresh via the web app) and exit -- after hand-"
                         "written Adjustments (Carlos 2026-10-08: 'do it now')")
    ap.add_argument("--week", help="week ending YYYY-MM-DD (default: computed)")
    ap.add_argument("--file", help="explicit ICD dd Detail .xlsx (skips the Tableau pull)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", default=True,
                      help="compute + pull + PRINT only; no board writes, no Slack (DEFAULT)")
    mode.add_argument("--sandbox", action="store_true", help="write to the test board copy")
    mode.add_argument("--live", action="store_true", help="write to the REAL board")
    ap.add_argument("--enrich-cols", action="store_true",
                    help="ONLY backfill RAW L:N (Commission Type/Category/Tier) "
                         "for an already-loaded week, then exit. Respects "
                         "--dry-run/--live; verifies row alignment first.")
    ap.add_argument("--line-phones", action="store_true",
                    help="ONLY add each line's phone number to RAW Description "
                         "Detail for an already-loaded week (reuses that week's "
                         "saved DD file), then exit. Respects --dry-run/--live.")
    ap.add_argument("--raf-test", action="store_true",
                    help="ONLY pull the Raf-owner DD slice and print what the "
                         "allowlist reps brought in. Never writes.")
    ap.add_argument("--rafdd-probe", action="store_true",
                    help="ONLY scrape Raf's PROGRAM SUMMARY downline grid "
                         "(per-person deposit dollars) for the 10/4 and 10/11 "
                         "weeks and dump every row to 'DD Probe'. Never writes.")
    ap.add_argument("--fiber-probe", action="store_true",
                    help="ONLY pull the org-wide D2D ORDERLOG (SalesBoard"
                         "Original, the fiber order log) for sales since 9/28 "
                         "and dump the 16 allowlist reps' orders + statuses "
                         "to the 'DD Probe' tab. Never writes boards.")
    ap.add_argument("--dd-diff", action="store_true",
                    help="ONLY pull a fresh personal DD crosstab and diff it "
                         "against the week's loaded RAW block (totals, "
                         "per-rep, new/changed lines). Never writes.")
    ap.add_argument("--raf-list", action="store_true",
                    help="ONLY list every rep paid in the DD under a "
                         "'Hidalgo' owner that is not Carlos (current window, "
                         "then the Period fallback). Never writes.")
    ap.add_argument("--owner-dd", metavar="OWNER",
                    help="ONLY pull one captainship owner's ORG DD Detail "
                         "lines (Period filter, weeks pinned on cl.DD Week) "
                         "and write them to that owner's own book 'DD RAW' "
                         "tab (e.g. \"Khalil Mansour\"). Read-only on Tableau "
                         "and on THIS board. Pair with --weeks.")
    ap.add_argument("--owner-orderlog", metavar="OWNER",
                    help="ONLY pull the NDS-SN (RES-ATT-OOF) ORDER LOG csv for one "
                         "owner (Order Date = last --weeks-back full weeks) and write "
                         "it to that owner's book 'ORDER LOG RAW' tab. Read-only on "
                         "Tableau and on THIS board.")
    ap.add_argument("--lead-rep-id", default="",
                    help="for --owner-orderlog: keep rows whose icd.Lead Rep ID equals this "
                         "(the owner's ICD id, e.g. 11754) instead of the Owner & Office match")
    ap.add_argument("--weeks-back", type=int, default=8,
                    help="for --owner-orderlog: how many full weeks of Order Dates (default 8)")
    ap.add_argument("--ol-end", default="",
                    help="for --owner-orderlog: last Order Date to pull (YYYY-MM-DD, default today); "
                         "--weeks-back counts back from here")
    ap.add_argument("--ol-chunk-weeks", type=int, default=0,
                    help="for --owner-orderlog: pull the window in N-week slices and stitch them "
                         "(the csv export caps at 8,192 rows; 0 = one pull)")
    ap.add_argument("--skip-discover", action="store_true",
                    help="for --owner-dd: skip the one-time dump of the view's filter cards")
    ap.add_argument("--skip-tieout", action="store_true",
                    help="for --owner-dd: skip the Program Summary tie-out scrape")
    ap.add_argument("--dd-tab-suffix", default="",
                    help="for --owner-dd: suffix for the fallback '<Owner> DD RAW' and "
                         "'DD Probe' tabs, so two queued runs don't overwrite each other")
    ap.add_argument("--dd-filter",
                    help="for --owner-dd: URL filter forms to try, ';'-separated "
                         "'<field>=<template>' with {sat_mdy} {sun_mdy} {sat_iso} "
                         "{sun_iso} {y} {m} placeholders (overrides the built-in list)")
    ap.add_argument("--weeks",
                    help="for --owner-dd: comma-separated week-ending SUNDAYS "
                         "YYYY-MM-DD (default: the newest completed week)")
    ap.add_argument("--owner-probe", action="store_true",
                    help="ONLY fetch the DD dashboard's direct CSV (all "
                         "owners) and log every cl.ICD Owner Name value plus "
                         "which allowlist reps appear under which owner. "
                         "Never writes.")
    ap.add_argument("--sold-under-sync", action="store_true",
                    help="add a Payroll Transfers rule per customer that "
                         "SOLD_UNDER_PAYROLL covers (off the NDS Order Log); "
                         "preview unless --live")
    ap.add_argument("--transfers-probe", action="store_true",
                    help="read-only: list the 'Payroll Transfers' rules and what the newest RAW week would move")
    args = ap.parse_args(argv)
    if getattr(args, "refresh_only", False):
        url = _webapp_url()
        if not url:
            _log("refresh NOT triggered -- no web-app URL on this machine")
            return 1
        line = _trigger_refresh(url)
        _log(line)
        return 1 if line.startswith("refresh: FAILED") else 0

    if getattr(args, "owner_orderlog", None):
        return _owner_orderlog_probe(args.owner_orderlog, args.weeks_back, lead_rep_id=args.lead_rep_id or "",
                                     chunk_weeks=args.ol_chunk_weeks, tab_suffix=args.dd_tab_suffix,
                                     end_date=dt.date.fromisoformat(args.ol_end) if args.ol_end else None)
    if getattr(args, "owner_dd", None):
        fo = None
        if args.dd_filter:
            fo = []
            for spec in args.dd_filter.split(";"):
                field, _, tmpl = spec.partition("=")
                if field.strip() and tmpl.strip():
                    fo.append((field.strip(), tmpl.strip()))
        return _owner_dd_probe(args.owner_dd, args.weeks,
                               skip_tieout=args.skip_tieout, forms_override=fo,
                               skip_discover=args.skip_discover,
                               tab_suffix=args.dd_tab_suffix)

    if args.sold_under_sync:
        from automations.recruiting_report.fill import open_by_key
        added = sync_sold_under(open_by_key(SHEET_ID), write=bool(args.live))
        _log(f"sold-under sync: {len(added)} rule(s) "
             f"{'added' if args.live else 'would be added (preview -- add --live)'}")
        return 0
    if args.transfers_probe:
        return _transfers_probe(SHEET_ID)
    if args.rafdd_probe:
        from automations.shared.tableau_patchright import tableau_session
        from automations.recruiting_report.opt_phase import (
            PROGRAM_SUMMARY_VIEWPORT, _program_summary_url, scrape_view_data)
        rl = []

        def rlog2(msg):
            _log(msg)
            rl.append(str(msg))

        XY = ((0.033, 0.539), (0.033, 0.560), (0.05, 0.47))
        with tableau_session(verbose=False) as page:
            for we in (dt.date(2026, 10, 4), dt.date(2026, 10, 11)):
                url = _program_summary_url(we)
                got = False
                for xy in XY:
                    try:
                        fields, records = scrape_view_data(
                            url, verbose=False, page=page, activate_xy=xy,
                            viewport=PROGRAM_SUMMARY_VIEWPORT)
                    except Exception as e:  # noqa: BLE001
                        rlog2(f"[{we}] scrape at {xy} failed: {str(e)[:90]}")
                        continue
                    if len(records) < 5:
                        rlog2(f"[{we}] {xy} -> {len(records)} row(s), retry")
                        continue
                    rlog2(f"[{we}] downline grid: {len(records)} rows; "
                          f"cols: {fields}")
                    for r in records:
                        rlog2(f"[{we}] " + " | ".join(str(x)[:26] for x in r))
                    got = True
                    break
                if not got:
                    rlog2(f"[{we}] NO grid captured")
        try:
            import gspread
            from automations.recruiting_report import fill as _f
            _ctl = _f._client().open_by_key(
                "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw")
            try:
                _tab = _ctl.worksheet("DD Probe")
                _tab.clear()
            except gspread.WorksheetNotFound:
                _tab = _ctl.add_worksheet("DD Probe", rows=600, cols=2)
            _tab.update([[ln] for ln in rl[:580]], "A1",
                        value_input_option="RAW")
            _log(f"rafdd-probe: {len(rl)} line(s) -> 'DD Probe' tab")
        except Exception as _e:
            _log(f"rafdd-probe: tab write failed ({_e!r})")
        return 0

    if args.fiber_probe:
        from collections import Counter
        from automations.scheduled_6_days_out.pull import ALLREPS_VIEW_URL_TMPL, WORKSHEET
        from automations.shared.tableau_patchright import download_crosstab_patchright
        from automations.override_bulletin.pulls import read_crosstab
        fp = []

        def flog(msg):
            _log(msg)
            fp.append(str(msg))

        end = dt.date.today()
        start = dt.date(2026, 9, 28)
        url = ALLREPS_VIEW_URL_TMPL.format(start=start.isoformat(),
                                           end=end.isoformat())
        out = REPO_ROOT / "output" / "vantura_payroll" / "fiber_orderlog.csv"
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            out.unlink()
        download_crosstab_patchright(url, WORKSHEET, out)
        table = read_crosstab(out)
        if not table or len(table) < 2:
            flog("fiber-probe: EMPTY crosstab")
        else:
            hdr = [str(h).strip() for h in table[0]]
            flog(f"fiber-probe: {len(table) - 1} rows, sales {start}..{end}")
            for _i in range(0, len(hdr), 6):
                flog("  col[%02d]: %s" % (_i, " | ".join(hdr[_i:_i + 6])))
            ri = hdr.index("Rep") if "Rep" in hdr else 1
            rows = [dict(zip(hdr, r)) for r in table[1:]]
            mine = [r for r in rows
                    if _on_allowlist(str(r.get("Rep", "")).strip())]
            flog(f"allowlist reps' orders: {len(mine)}")
            per = Counter(str(r.get("Rep", "")).strip() for r in mine)
            for rep, n in per.most_common(20):
                flog(f"  {rep}: {n} order(s)")
            money = 0.0
            for rep in sorted(per):
                rrows = [r for r in mine
                         if str(r.get("Rep", "")).strip() == rep]
                orders = {str(r.get("sp.SPM Number", "")).strip()
                          for r in rrows}
                stat = Counter(str(r.get("DTR Status", "")).strip() or "-"
                               for r in rrows)
                pay = Counter(str(r.get("Pay Eligibility", "")).strip() or "-"
                              for r in rrows)
                amt = 0.0
                for r in rrows:
                    try:
                        amt += float(str(r.get("Bonus Eligible $", "") or 0)
                                     .replace("$", "").replace(",", "") or 0)
                    except ValueError:
                        pass
                money += amt
                flog(f"REP {rep}: {len(orders)} order(s), {len(rrows)} line(s)")
                flog(f"   DTR status: {dict(stat.most_common(6))}")
                flog(f"   Pay eligibility: {dict(pay.most_common(5))}")
                flog(f"   Bonus Eligible $: ${amt:,.2f}")
            flog(f"ALLOWLIST TOTAL Bonus Eligible $: ${money:,.2f}")
            for rep in sorted(per):
                rrows = [r for r in mine
                         if str(r.get("Rep", "")).strip() == rep]
                ddates = Counter(str(r.get("cl.DD Date", "")).strip() or "-"
                                 for r in rrows
                                 if str(r.get("Pay Eligibility", "")).strip()
                                 == "Already Paid")
                if ddates:
                    flog(f"PAYWEEK {rep}: {dict(ddates.most_common(8))}")
        # Full per-line order log for the allowlist reps -> 'Fiber Order Log' tab
        _loglines = []
        for r in mine:
            _loglines.append([str(r.get(k, "")) for k in (
                "Rep", "sp.Order Date (copy)", "Customer Name",
                "Product Type (Broken Out)", "sp.SPM Number", "spe.TN Type",
                "DTR Status", "Order Status", "Pay Eligibility",
                "cl.DD Date", "spe.Install Date", "Days to Disconnect (Order Log)")])
        try:
            import gspread as _gs
            from automations.recruiting_report import fill as _f0
            _c0 = _f0._client().open_by_key(
                "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw")
            try:
                _lt = _c0.worksheet("Fiber Order Log")
                _lt.clear()
            except _gs.WorksheetNotFound:
                _lt = _c0.add_worksheet("Fiber Order Log", rows=2000, cols=12)
            _lt.update([["Rep", "Sale Date", "Customer", "Product",
                         "Order #", "Line Type", "DTR Status", "Order Status",
                         "Pay Eligibility", "DD Date", "Install Date",
                         "Days to Disconnect"]] + _loglines[:1900], "A1",
                       value_input_option="RAW")
            flog(f"order log: {len(_loglines)} line(s) -> 'Fiber Order Log' tab")
        except Exception as _e0:  # noqa: BLE001
            flog(f"order log tab write failed: {str(_e0)[:120]}")
        # Per-rep deposit dollars: the org DOWNLINEVIEW grid (every campaign,
        # each rep as their own ICD line), pinned per DD week so we can see
        # WHO was credited for the allowlist reps' paid lines each week.
        from automations.alphalete_org_report.opt_nds import (ORG_DD_URL as _DLURL,
                                                              ORG_DD_SHEET as _DLSHEET)
        _allreps = []
        for wklbl in ("10/3/2026", "10/10/2026"):
            out2 = REPO_ROOT / "output" / "vantura_payroll" / (
                "downline_dd_" + wklbl.replace("/", "-") + ".csv")
            if out2.exists():
                out2.unlink()
            try:
                u = _DLURL.replace("?:iid=1",
                                   "?cl.DD%20Date=" + wklbl.replace("/", "%2F")
                                   + "&:iid=1")
                download_crosstab_patchright(u, _DLSHEET, out2)
                t2 = read_crosstab(out2)
                if not t2 or len(t2) < 2:
                    flog(f"DOWNLINE {wklbl}: EMPTY (filter may have reset)")
                    continue
                h2 = [str(x).strip() for x in t2[0]]
                flog(f"DOWNLINE {wklbl}: {len(t2) - 1} rows")
                oi = h2.index("cl.ICD Owner Name") if "cl.ICD Owner Name" in h2 else 1
                si = h2.index("Sales Rep") if "Sales Rep" in h2 else 2
                from collections import defaultdict as _dd2
                osum = _dd2(float)
                for r in t2[1:]:
                    if "Total $" not in " ".join(str(x) for x in r):
                        continue
                    if str(r[si]).strip() != "Total" and "Total" not in str(
                            r[3] if len(r) > 3 else ""):
                        continue
                    own = str(r[oi]).strip() if len(r) > oi else "?"
                    for cell in r[7:]:
                        try:
                            osum[own] += float(str(cell).replace("$", "")
                                               .replace(",", "") or 0)
                        except ValueError:
                            pass
                for own, amt in sorted(osum.items(), key=lambda kv: -kv[1])[:15]:
                    flog(f"  OWNERTOTAL {wklbl} | {own}: ${amt:,.2f}")
                for r in t2[1:]:
                    joined = " ".join(str(x) for x in r)
                    if "Total $" not in joined:
                        continue
                    rep = str(r[si]).strip() if len(r) > si else ""
                    sa = str(r[3]).strip() if len(r) > 3 else ""
                    if not rep or rep == "Total" or sa != "Total":
                        continue
                    own = str(r[oi]).strip() if len(r) > oi else "?"
                    amt = 0.0
                    for cell in r[7:]:
                        try:
                            amt += float(str(cell).replace("$", "")
                                         .replace(",", "") or 0)
                        except ValueError:
                            pass
                    _allreps.append([wklbl, rep, own, round(amt, 2)])
                for r in t2[1:]:
                    rep = str(r[si]).strip() if len(r) > si else ""
                    if _on_allowlist(rep) and "Total" in " ".join(
                            str(x) for x in r[3:7]):
                        if "Total $" in " ".join(str(x) for x in r):
                            own = str(r[oi]).strip() if len(r) > oi else "?"
                            amts = [str(x) for x in r[7:] if str(x).strip()]
                            flog(f"  {wklbl} | {rep} | owner {own} | {amts}")
            except Exception as e2:  # noqa: BLE001
                flog(f"DOWNLINE {wklbl} pull failed: {str(e2)[:140]}")
        try:
            import gspread
            from automations.recruiting_report import fill as _f
            _ctl = _f._client().open_by_key(
                "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw")
            try:
                _tab = _ctl.worksheet("DD Probe")
                _tab.clear()
            except gspread.WorksheetNotFound:
                _tab = _ctl.add_worksheet("DD Probe", rows=400, cols=2)
            _tab.update([[ln] for ln in fp[:380]], "A1",
                        value_input_option="RAW")
            try:
                _t2 = _ctl.worksheet("DD Reps")
                _t2.clear()
            except gspread.WorksheetNotFound:
                _t2 = _ctl.add_worksheet("DD Reps", rows=2000, cols=4)
            if _allreps:
                _t2.update([["week", "rep", "owner", "total"]]
                           + _allreps[:1900], "A1", value_input_option="RAW")
            _log(f"fiber-probe: {len(fp)} line(s) -> 'DD Probe'; "
                 f"{len(_allreps)} rep totals -> 'DD Reps'")
        except Exception as _e:
            _log(f"fiber-probe: tab write failed ({_e!r})")
        return 0

    if args.dd_diff:
        from collections import defaultdict
        dl = []

        def dlog(msg):
            _log(msg)
            dl.append(str(msg))

        wk = (dt.datetime.strptime(args.week, "%Y-%m-%d").date()
              if args.week else week_ending())
        wnum = _week_num(wk)
        xlsx = _pull_icd_dd_detail(wk)
        headers, data = _read_export(xlsx)
        cmap = _map_columns(headers)
        if data:
            first = [str(c).strip() for c in data[0]]
            rep_i = cmap["B"]
            if not (first[rep_i] if rep_i < len(first) else "") or \
                    any("total" in c.lower() for c in first):
                data = data[1:]

        def amt(v):
            try:
                return float(str(v).replace("$", "").replace(",", "") or 0)
            except ValueError:
                return 0.0

        fresh_per = defaultdict(float)
        fresh_keys = defaultdict(int)
        fresh_tot = 0.0
        for r in data:
            def cell(col):
                i = cmap.get(col)
                return r[i] if i is not None and i < len(r) else ""
            a = amt(cell("H"))
            rep = str(cell("B")).strip() or "(captain/no rep)"
            fresh_per[rep] += a
            fresh_tot += a
            fresh_keys[tuple(_dd_norm(cell(c)) for c in ("B", "C", "G", "H"))] += 1
        dlog(f"fresh DD: {len(data)} lines, total ${fresh_tot:,.2f}")

        from automations.recruiting_report.fill import open_by_key
        sh2 = open_by_key(SHEET_ID)
        raw = sh2.worksheet("RAW")
        colA = raw.get("A2:A20000")
        wkrows = [i + 2 for i, r in enumerate(colA)
                  if r and str(r[0]) == str(wnum)]
        if not wkrows:
            # Nothing loaded for this week yet — there is nothing to diff
            # against (crashed with min() of an empty list, 2026-10-18).
            dlog(f"RAW has no rows for week {wnum} yet — nothing to compare. "
                 "Run the payroll prep for this week first.")
            return 0
        lo, hi = min(wkrows), max(wkrows)
        block = raw.get(f"A{lo}:H{hi}")
        raw_per = defaultdict(float)
        raw_keys = defaultdict(int)
        raw_tot = 0.0
        for r in block:
            a = amt(r[7] if len(r) > 7 else 0)
            rep = str(r[1]).strip() if len(r) > 1 else ""
            raw_per[rep or "(captain/no rep)"] += a
            raw_tot += a
            raw_keys[tuple(_dd_norm(x) for x in
                           ((r[1] if len(r) > 1 else ""),
                            (r[2] if len(r) > 2 else ""),
                            (r[6] if len(r) > 6 else ""),
                            (r[7] if len(r) > 7 else "")))] += 1
        dlog(f"RAW block rows {lo}-{hi}: {len(block)} lines, "
             f"total ${raw_tot:,.2f}")
        dlog(f"DELTA fresh - RAW: ${fresh_tot - raw_tot:,.2f}")
        names = sorted(set(fresh_per) | set(raw_per),
                       key=lambda n: -(fresh_per.get(n, 0) - raw_per.get(n, 0)))
        for n in names:
            d = fresh_per.get(n, 0) - raw_per.get(n, 0)
            if abs(d) >= 0.01:
                dlog(f"  {n}: fresh ${fresh_per.get(n, 0):,.2f} vs RAW "
                     f"${raw_per.get(n, 0):,.2f}  ({'+' if d > 0 else ''}{d:,.2f})")
        new_lines = sum(c for k, c in fresh_keys.items()
                        if c > raw_keys.get(k, 0))
        gone = sum(c for k, c in raw_keys.items() if c > fresh_keys.get(k, 0))
        dlog(f"lines in fresh not in RAW: {new_lines}; "
             f"in RAW not in fresh: {gone}")
        try:
            import gspread
            from automations.recruiting_report import fill as _f
            _ctl = _f._client().open_by_key(
                "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw")
            try:
                _tab = _ctl.worksheet("DD Diff")
                _tab.clear()
            except gspread.WorksheetNotFound:
                _tab = _ctl.add_worksheet("DD Diff", rows=400, cols=2)
            _tab.update([[ln] for ln in dl[:380]], "A1",
                        value_input_option="RAW")
            _log(f"dd-diff: {len(dl)} line(s) -> 'DD Diff' tab")
        except Exception as _e:
            _log(f"dd-diff: tab write failed ({_e!r})")
        return 0

    if args.raf_list:
        from collections import Counter, defaultdict
        from automations.vantura_churn import cdp_pull
        rep_lines = []

        def rlog(msg):
            _log(msg)
            rep_lines.append(str(msg))

        def analyze(tag, xlsx):
            headers, data = _read_export(xlsx)
            hl = [str(h).strip().lower() for h in headers]
            oi = hl.index("cl.icd owner name")
            ri = hl.index("rep.name") if "rep.name" in hl else hl.index("rep.full name")
            wi = hl.index("cl.dd week")
            hi = hl.index("total $ to icd")
            owners = Counter(str(r[oi]).strip() for r in data
                             if len(r) > oi and str(r[oi]).strip())
            rlog(f"[{tag}] {len(data)} rows; owners: "
                 + ", ".join(f"{o} ({c})" for o, c in owners.most_common(20)))
            raf = [r for r in data if len(r) > oi
                   and "hidalgo" in str(r[oi]).lower()
                   and "carlos" not in str(r[oi]).lower()]
            rlog(f"[{tag}] rows under a non-Carlos Hidalgo owner: {len(raf)}")
            per = defaultdict(float)
            wks = Counter()
            for r in raf:
                rep = str(r[ri]).strip() if len(r) > ri else ""
                try:
                    amt = float(str(r[hi] if len(r) > hi else 0)
                                .replace("$", "").replace(",", "") or 0)
                except ValueError:
                    amt = 0.0
                per[rep or "(no rep)"] += amt
                wks[str(r[wi]).strip() if len(r) > wi else "?"] += 1
            if raf:
                rlog(f"[{tag}] their DD weeks: {dict(wks)}")
                for rep, amt in sorted(per.items(), key=lambda kv: -kv[1]):
                    rlog(f"[{tag}]   {rep}: ${amt:,.2f}")
            return len(raf)

        wk = (dt.datetime.strptime(args.week, "%Y-%m-%d").date()
              if args.week else week_ending())
        n = analyze("current window", _pull_raf_dd(wk))
        if n == 0:
            from automations.override_bulletin.pulls import (_with_filter,
                                                             period_candidates)
            out2 = (REPO_ROOT / "output" / "vantura_payroll" /
                    "ORG DD Detail period.xlsx")
            if out2.exists():
                out2.unlink()
            period = f"Period {wk.year}-{wk.month}"
            for cand in period_candidates(period):
                try:
                    url = _with_filter(ORG_DD_URL, "Period", cand)
                    cdp_pull.download_views([(url, ORG_DD_SHEET, str(out2))],
                                            log=_log)
                    if out2.exists():
                        if analyze(f"Period {cand!r}", out2) >= 0:
                            break
                except Exception as e:  # noqa: BLE001
                    rlog(f"Period {cand!r} failed: {str(e)[:90]}")
        try:
            from automations.recruiting_report import fill as _f
            _ctl = _f._client().open_by_key(
                "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw")
            try:
                _tab = _ctl.worksheet("DD Probe")
                _tab.clear()
            except Exception:
                _tab = _ctl.add_worksheet("DD Probe", rows=400, cols=2)
            _tab.update([[ln] for ln in rep_lines[:380]], "A1",
                        value_input_option="RAW")
            _log(f"raf-list: {len(rep_lines)} line(s) -> 'DD Probe' tab")
        except Exception as _e:
            _log(f"raf-list: DD Probe write failed ({_e!r})")
        return 0

    if args.owner_probe:
        import csv as _csv
        from collections import Counter
        from automations.vantura_churn import cdp_pull
        _probe_lines = []

        def _plog(msg):
            _log(msg)
            _probe_lines.append(str(msg))
        out = REPO_ROOT / "output" / "vantura_payroll" / "dd_owner_probe.xlsx"
        out.parent.mkdir(parents=True, exist_ok=True)
        if out.exists():
            out.unlink()
        url = ("https://us-east-1.online.tableau.com/#/site/sci/views/"
               "DirectDepositICDVIEWVersion2_0/DDDETAILORG?:iid=1")
        cdp_pull.download_views([(url, "ORG DD Detail", str(out))], log=_log)
        if not out.exists():
            _log("owner-probe: no crosstab landed")
            return 4
        _h, _d = _read_export(out)
        rows = [list(_h)] + [list(r) for r in _d]
        if len(rows) < 2:
            _log(f"owner-probe: CSV has {len(rows)} row(s) — nothing to read")
            return 4
        hdr = [h.strip() for h in rows[0]]
        _plog(f"owner-probe: {len(rows) - 1} rows")
        for _i in range(0, len(hdr), 6):
            _plog("  col[%02d]: %s" % (_i, " | ".join(hdr[_i:_i + 6])))
        wc = next((i for i, h in enumerate(hdr) if "dd week" in h.lower()), None)
        if wc is not None:
            wcnt = Counter(r[wc] for r in rows[1:] if len(r) > wc and r[wc])
            _plog(f"DD week values in {hdr[wc]!r}:")
            for v, c in wcnt.most_common(8):
                _plog(f"  week {v!r}: {c} line(s)")
        oc = next((i for i, h in enumerate(hdr) if "owner" in h.lower()), None)
        if oc is not None:
            cnt = Counter(r[oc] for r in rows[1:] if len(r) > oc and r[oc])
            _plog(f"owner values in {hdr[oc]!r}:")
            for v, c in cnt.most_common(50):
                _plog(f"  owner {v!r}: {c} line(s)")
        for ri, h in enumerate(hdr):
            if "rep" not in h.lower() or "name" not in h.lower():
                continue
            hits = Counter()
            for r in rows[1:]:
                nm = r[ri] if len(r) > ri else ""
                if nm and _on_allowlist(nm):
                    own = r[oc] if oc is not None and len(r) > oc else "?"
                    hits[(nm, own)] += 1
            _plog(f"allowlist matches via column {h!r}: {len(hits)}")
            for (nm, own), c in hits.most_common(60):
                _plog(f"    {nm}  under  {own!r}: {c} line(s)")

        lastname = {}
        for _n in RAF_DD_REPS:
            _t = sorted(_rep_tokens(_n))
            if _t:
                lastname.setdefault(_t[-1] if _t[-1] not in ("torre",)
                                    else "torre", []).append(_n)
        _near = Counter()
        for r in rows[1:]:
            _ri = hdr.index("REP.Full Name") if "REP.Full Name" in hdr else 30
            nm = r[_ri] if len(r) > _ri else ""
            if not nm or _on_allowlist(nm):
                continue
            toks = _rep_tokens(nm)
            for ln in lastname:
                if ln in toks:
                    _near[nm] += 1
                    break
        _plog(f"near-miss reps sharing a surname with the allowlist: {len(_near)}")
        for nm, c in _near.most_common(40):
            _plog(f"    near: {nm}: {c} line(s)")
        try:
            from automations.recruiting_report import fill as _f
            _ctl = _f._client().open_by_key(
                "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw")
            try:
                _tab = _ctl.worksheet("DD Probe")
                _tab.clear()
            except Exception:
                _tab = _ctl.add_worksheet("DD Probe", rows=400, cols=2)
            _tab.update("A1", [[ln] for ln in _probe_lines[:380]],
                        value_input_option="RAW")
            _log(f"owner-probe: {len(_probe_lines)} line(s) -> 'DD Probe' tab")
        except Exception as _e:
            _log(f"owner-probe: DD Probe tab write failed ({_e!r})")
        return 0

    if args.raf_test:
        wk = (dt.datetime.strptime(args.week, "%Y-%m-%d").date()
              if args.week else week_ending())
        xlsx = _pull_raf_dd(wk)
        headers, data = _read_export(xlsx)
        cmap = _map_columns(headers)
        hl = [str(h).strip().lower() for h in headers]
        own_i = hl.index("cl.icd owner name") if "cl.icd owner name" in hl else None
        wk_i = hl.index("cl.dd week") if "cl.dd week" in hl else None
        weeks = _dd_week_strs(wk)
        per = {}
        for r in data:
            nm = str(r[cmap["B"]] if cmap["B"] < len(r) else "").strip()
            if not nm or "total" in nm.lower():
                continue
            if wk_i is not None and str(r[wk_i] if wk_i < len(r)
                                        else "").strip() not in weeks:
                continue
            own = str(r[own_i] if own_i is not None and own_i < len(r)
                      else "?").strip()
            try:
                amt = float(str(r[cmap["H"]] if cmap["H"] < len(r) else 0)
                            .replace("$", "").replace(",", "") or 0)
            except ValueError:
                amt = 0.0
            c, t = per.get((nm, own), (0, 0.0))
            per[(nm, own)] = (c + 1, t + amt)
        _log(f"raf-test: DD week(s) {sorted(weeks)} — per rep/owner "
             f"('*' = on the 16-rep allowlist):")
        for (nm, own), (c, t) in sorted(per.items(), key=lambda kv: -kv[1][1]):
            if _on_allowlist(nm):
                _log(f"  * {nm} [{own}]: {c} line(s), ${t:,.2f}")
        return 0

    live = bool(args.live)
    sandbox = bool(args.sandbox)
    write = live or sandbox
    send = live  # kickoff DM only on a real live run

    week = (dt.datetime.strptime(args.week, "%Y-%m-%d").date()
            if args.week else week_ending())

    mode_name = "LIVE" if live else ("SANDBOX" if sandbox else "DRY-RUN")
    _log(f"Vantura payroll prep — mode={mode_name} — week ending {week.isoformat()}")
    if sandbox and not SANDBOX_SHEET_ID:
        _log("ERROR: --sandbox needs SANDBOX_SHEET_ID (a duplicated board). Not set.")
        return 2
    # Sandbox writes go to the copy; dry-run/live read+write the real board
    # (dry-run never writes). Reads always come from the resolved board.
    sheet_id = SANDBOX_SHEET_ID if sandbox else SHEET_ID

    if args.line_phones:
        saved = REPO_ROOT / "output" / "vantura_payroll" / f"ICD dd Detail {week.isoformat()}.xlsx"
        xlsx = Path(args.file) if args.file else (saved if saved.exists() else _pull_icd_dd_detail(week))
        _log(f"line phones from {xlsx}")
        _backfill_line_phones(week, xlsx, write=write, sheet_id=sheet_id)
        return 0
    try:
        xlsx = Path(args.file) if args.file else _pull_icd_dd_detail(week)
        if not args.file:
            _hold_if_stale(xlsx, week)
        if args.enrich_cols:
            rng = _enrich_cols(xlsx, week, write=write, sheet_id=sheet_id)
            _log(f"enrich-cols done for rows {rng[0]}-{rng[1]}.")
            return 0
        raw_range = _load_raw(xlsx, week, write=write, sheet_id=sheet_id)
        # Raf-owner slice BEFORE _repoint_pnl: the appended rows must sit
        # inside the RAW range the week's P&L formulas get pinned to.
        raf_note = ""
        try:
            raw_range, raf_note = _load_raf_extra(
                week, raw_range, write=write, sheet_id=sheet_id)
            _log(raf_note)
        except Exception as exc:  # noqa: BLE001 — never block payroll on it
            raf_note = f"ORG DD sweep FAILED ({exc!r}) — check those reps by hand"
            _log(raf_note)
        _set_week(week, write=write, sheet_id=sheet_id)
        # Level-2 bonuses BEFORE the refresh so _rebuildCore picks them up.
        l2_err = ""
        try:
            _level2_bonus(week, raw_range, write=write, sheet_id=sheet_id)
        except Exception as exc:  # noqa: BLE001 — never block payroll on a bonus
            l2_err = repr(exc)
            _log(f"level2 bonus step FAILED ({exc!r}) — continuing; add by hand")
        _repoint_pnl(week, raw_range, write=write, sheet_id=sheet_id)
        result = _refresh_and_check(week, raw_range, write=write,
                                    sheet_id=sheet_id)
        summary, checks = result.get("summary"), result.get("checks")
        if raf_note:
            checks = (f"{checks} | " if checks else "") + raf_note
        # Re-render the clean 'P&L 2026' presentation tab LAST, so it picks up
        # this week's new block and re-resolves the working tab's row positions
        # (they drift every time roster rows are added). Never fail the payroll
        # run over a presentation tab.
        if sheet_id == SHEET_ID:
            try:
                from automations.vantura_payroll import clean_pnl
                out = clean_pnl.build(write=write, log=_log)
                _log(f"clean P&L tab: {out}")
            except Exception as e:  # noqa: BLE001
                _log(f"clean P&L tab SKIPPED ({e!r}) — payroll itself is fine")
            # Freeze this week's finished Commission render into the
            # 'Vantura Commissions by Week' book (one static tab per week).
            try:
                _snapshot_commission(week, write=write, sheet_id=sheet_id)
            except Exception as e:  # noqa: BLE001
                _log(f"commissions-book snapshot SKIPPED ({e!r}) — the book "
                     "is stale for this week; snap it by hand")
        _kickoff_dm(week, raw_range, summary, checks, send=send)
        if send and sheet_id == SHEET_ID:
            _record_delivery(week, summary, checks, raf_note, l2_err)
    except StaleDD as e:
        _log(f"HOLD: {e}")
        # A DRY RUN that holds is a correct answer, not a failure (2026-10-20:
        # a check-only dry run opened "didn't run clean" and a "stale data was
        # SENT" ticket though nothing was written or sent). The live run still
        # exits non-zero so the Wednesday hold is heard.
        return 0 if not write else 4
    except (FileNotFoundError, ValueError, RuntimeError) as e:
        _log(f"STOP: {e}")
        return 4
    _log("done.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
