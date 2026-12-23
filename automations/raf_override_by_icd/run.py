"""Raf's 'Override by ICD' — the same thing Lucy does for Carlos, on Raf's Monthly PNL sheet.

    Maud 2026-12-07: "Lucy does this for Carlos 'Override by ICD updated' - can she do the exact same for Rafael?"

WHAT IT DOES (daily):
  1. Pulls Tableau → Overrides ICD View → MY OVERRIDE SUMMARY for the current period ± 1 (SCI adjusts
     prior weeks, so a re-pulled period replaces its rows) and upserts it into the
     'Override by ICD (Tableau)' tab of "Monthly PNL - Raf's Accounts". Same code as Carlos's
     (carlos_security_ledger.write_override_by_icd), pointed at Raf's sheet.
  2. When the newest week (or its total) changed since the last picture, exports the grid at I1
     (ICD + Total + 8 newest weeks, colored by pay period) as a PNG and sends it to a group DM of
     Raf + Maud from Lucy: "Override by ICD updated · newest P12 · wk 11/29 = $5,975".

WHY IT MUST RUN ON A RAF BOX: "MY Override Summary" is whoever Tableau is signed in as. Lucy 2 is
Carlos (chidalgo); every other Lucy is Raf (rhidalgo). The run refuses to pull anywhere else so Carlos's
overrides can never land on Raf's sheet.

FIRST RUN: if the tab is missing it is copied from Carlos's tab (keeps the grid formula + the
pay-period colors), its data rows A2:G are cleared, then filled with Raf's numbers. While the tab has no
data rows the pull backfills every period of the year (newest first), not just the current ± 1.

  python -m automations.raf_override_by_icd.run                     # daily: refresh + picture if new week
  python -m automations.raf_override_by_icd.run --periods 1,2,...,12 # backfill
  python -m automations.raf_override_by_icd.run --no-pull --picture force --dry-run
EXTRA ROWS UNDER THE ICD GRID (Maud 2026-12-11: "make sure Credico gets added to Raf", plus his Special
Overrides and the Profit Sharing she posts — "add to ICD picture"):
  Credico              Tableau MY OVERRIDE SUMMARY with Select Overrides = Credico, per month (same pull as
                       Carlos's, carlos_security_ledger.write_credico) -> tab 'Credico Overrides (Tableau)'. Since
                       12/11 it is ADDED INTO each ICD's weekly cell (part of standard), not its own row.
  (layout, Maud 12/11) ICD rows, then STANDARD + CREDICO (blue bar), then Special (purple bar) + Profit Sharing (maroon bar), then ALL OVERRIDES (navy):
  Special Override   Tableau ResATTSpecialDealOverride-Raf / RafOverrideBonus, sheet 'Payout- Raf wow' (same view
                       raf_special_slack reads) -> tab 'Special Override (Tableau)', 'Raf Payout Total' per week.
  Profit Sharing       read from Running TOTALS <year> '<year> PERIODS' table (year from the period label) (col D, typed by Maud); shown once per
                       period, in that period's newest week column.
  ALL OVERRIDES        standard + the three above.
The grid formula + the row styling are (re)written every run, so the sheet can't drift from this file.

Python 3.9-safe; macOS + Windows.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import tempfile
from pathlib import Path

from automations.carlos_finance.tiller_sync import _svc, log
from automations.carlos_finance import snapshots as snap
from automations.carlos_security_ledger import run as ledger

RAF_PNL = "1M2Vy2qo3N1AND1tVuKugtT_FizYw_6lBD3t2tcRLFYg"   # Monthly PNL - Raf's Accounts
RAF_LOGIN = "rhidalgo"
ICD_TAB = ledger.ICD_TAB                                    # 'Override by ICD (Tableau)' — same name as Carlos's
RAF_SLACK, MAUD_SLACK = "U045Z8N0ZQC", "U045USN7NCD"        # resources/owner-slack-ids.md
GROUP = [RAF_SLACK, MAUD_SLACK]
WORK = Path.home() / ".config" / "recruiting-report" / "raf_override_by_icd"
STATE = WORK / "state.json"
CREDICO_TAB = ledger.CREDICO_TAB                            # 'Credico Overrides (Tableau)'
SPECIAL_TAB = "Special Override (Tableau)"
SPECIAL_HEADER = ["Week (Sun)", "Processed week", "New Fiber Estimate", "Override Estimate (units)",
                  "Raf Bonus Payout ($/unit)", "Raf Payout Total", "Pulled"]
TOTALS_PREFIX = "Running TOTALS "     # + the period's year: '<year> PERIODS' table, A17:A29 period, D Profit Sharing
EPOCH = dt.date(1899, 12, 30)

C, S = "'%s'!" % CREDICO_TAB, "'%s'!" % SPECIAL_TAB
SPEC_LABEL, PS_LABEL = "Special Override", "Profit Sharing (per period)"
STYLE_VERSION = 6                                         # bump when a row color/format changes → rules rebuilt
STD_LABEL, ALL_LABEL = "Standard + Credico", "ALL OVERRIDES"   # standard total sits UNDER the ICDs (Maud 12/11)
# Credico is folded INTO each ICD's weekly cell (Maud 12/11: "Can the Credico be part of the Standard overrides"),
# so the ICD list is the standard ICDs plus any Credico-only ICD; 'Period Total' columns + the grand-total row skipped.
CRED_OK = '(' + C + 'B2:B3000<>"")*(' + C + 'B2:B3000<>"Override Grand Total To Icd")*(' + C + 'D2:D3000<>"Period Total")'
GRID_FORMULA = (
    '=LET(wk,SORT(UNIQUE(FILTER(A2:A,A2:A<>"")),1,FALSE),'
    'icdall,UNIQUE(VSTACK(FILTER(D2:D,D2:D<>""),IFERROR(FILTER(' + C + 'B2:B3000,' + CRED_OK + '),""))),'
    'icd,FILTER(icdall,icdall<>""),'
    'hdr,MAP(wk,LAMBDA(w,"P"&REGEXEXTRACT(XLOOKUP(w,A2:A,C2:C),"\\d+$")&CHAR(10)&"wk "&TEXT(w,"m/d"))),'
    'grid,MAKEARRAY(ROWS(icd),ROWS(wk),LAMBDA(r,c,SUMIFS(F2:F,D2:D,INDEX(icd,r),A2:A,INDEX(wk,c))'
    '+SUMPRODUCT((' + C + 'B2:B3000=INDEX(icd,r))*(' + C + 'D2:D3000=TEXT(INDEX(wk,c),"mm/dd/yyyy")),' + C + 'E2:E3000))),'
    'tot,BYROW(grid,LAMBDA(x,SUM(x))),'
    'act,BYROW(grid,LAMBDA(x,SUMPRODUCT(--(CHOOSECOLS(x,SEQUENCE(MIN(8,COLUMNS(x))))<>0)))),'
    'body,SORT(FILTER(HSTACK(icd,tot,grid),act>0),2,FALSE),'
    'std,BYCOL(CHOOSECOLS(body,SEQUENCE(1,COLUMNS(body)-2,3)),LAMBDA(x,SUM(x))),'
    'spec,TRANSPOSE(MAP(wk,LAMBDA(w,SUMIFS(' + S + 'F2:F,' + S + 'A2:A,w)))),'
    'pls,MAP(wk,LAMBDA(w,XLOOKUP(w,A2:A,C2:C))),'
    "ps,TRANSPOSE(MAP(wk,pls,LAMBDA(w,pl,IF(w=MAX(FILTER(wk,pls=pl)),"
    # 'Period 2026-13' -> Running TOTALS 2026 (each year has its own tab; missing tab = 0)
    "IFERROR(SUMIFS(INDIRECT(\"'" + TOTALS_PREFIX + "\"&REGEXEXTRACT(pl,\"(\\d{4})-\")&\"'!D17:D29\"),"
    "INDIRECT(\"'" + TOTALS_PREFIX + "\"&REGEXEXTRACT(pl,\"(\\d{4})-\")&\"'!A17:A29\"),VALUE(REGEXEXTRACT(pl,\"\\d+$\"))),0),0)))),"
    'all,ARRAYFORMULA(std+spec+ps),'
    'VSTACK(HSTACK("ICD  ·  every week on file"&CHAR(10)&"color = pay period","Total",TRANSPOSE(hdr)),'
    'body,HSTACK("' + STD_LABEL + '",SUM(std),std),'
    'HSTACK("' + SPEC_LABEL + '",SUM(spec),spec),HSTACK("' + PS_LABEL + '",SUM(ps),ps),'
    'HSTACK("' + ALL_LABEL + '",SUM(all),all)))')


def _check_login() -> None:
    from automations.shared import fleet
    from automations.shared.hub_identity import machine_name
    name = machine_name()
    m = fleet.get(name)
    acct = getattr(m, "ownerville_account", None)
    if acct != RAF_LOGIN:
        raise SystemExit("refusing to pull: %s is signed in to Tableau as %s, not Raf (%s). "
                         "Run on any Lucy but 2." % (name, acct or "unknown", RAF_LOGIN))


def ensure_tab(svc) -> str:
    gids = snap._gids(svc, RAF_PNL)
    if ICD_TAB in gids:
        return "tab already there"
    src = snap._gids(svc, ledger.PNL_SHEET_ID)[ICD_TAB]
    new = svc.sheets().copyTo(spreadsheetId=ledger.PNL_SHEET_ID, sheetId=src,
                              body={"destinationSpreadsheetId": RAF_PNL}).execute()
    svc.batchUpdate(spreadsheetId=RAF_PNL, body={"requests": [{"updateSheetProperties": {
        "properties": {"sheetId": new["sheetId"], "title": ICD_TAB}, "fields": "title"}}]}).execute()
    svc.values().clear(spreadsheetId=RAF_PNL, range="'%s'!A2:G5000" % ICD_TAB).execute()
    return "copied Carlos's tab layout to Raf's sheet (data rows cleared)"


def _sunday(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=(d.weekday() + 1) % 7)


def write_special(svc, periods: list) -> str:
    """Raf's Special Override per processed week -> SPECIAL_TAB, keyed by week (a re-pulled week replaces its row)."""
    from automations.override_bulletin import pulls as P
    from automations.override_bulletin.raf_special_slack import parse_weeks
    from automations.shared.tableau_patchright import tableau_session
    gids = snap._gids(svc, RAF_PNL)
    if SPECIAL_TAB not in gids:
        svc.batchUpdate(spreadsheetId=RAF_PNL, body={"requests": [{"addSheet": {"properties": {
            "title": SPECIAL_TAB, "gridProperties": {"rowCount": 500, "columnCount": 8, "frozenRowCount": 1}}}}]}).execute()
    have = svc.values().get(spreadsheetId=RAF_PNL, range="'%s'!A2:G" % SPECIAL_TAB,
                            valueRenderOption="UNFORMATTED_VALUE").execute().get("values", [])
    keep = {r[0]: r for r in have if r and isinstance(r[0], (int, float))}
    today, got = dt.date.today().isoformat(), 0
    WORK.mkdir(parents=True, exist_ok=True)
    with tableau_session(headless=True, verbose=False) as page:
        for n in periods:
            out = WORK / ("special_P%s.csv" % ledger._period_file(n))
            try:
                weeks, used = P._download_first_nonempty(P.RAF_BONUS_VIEW, P.RAF_BONUS_SHEET, out,
                                                         P.period_candidates(ledger.period_label(n)), page=page,
                                                         verbose=False, accept=lambda rs: parse_weeks(rs) or None)
            except Exception as e:  # noqa: BLE001 — an empty future period is normal
                log("special %s: nothing (%s)" % (ledger.period_label(n), str(e)[:80]))
                continue
            for d, v in (weeks or {}).items():
                if v.get("total") is None:
                    continue
                wk = (_sunday(d) - EPOCH).days
                keep[wk] = [wk, d.isoformat(), v.get("fiber", ""), v.get("units", ""), v.get("rate", ""),
                            round(v["total"], 2), today]
                got += 1
            log("special %s (%s): %s" % (ledger.period_label(n), used, ", ".join("%s $%s" % (d.strftime("%m/%d"), v.get("total"))
                                                          for d, v in sorted((weeks or {}).items()))))
    rows = sorted(keep.values(), key=lambda r: -r[0])
    svc.values().clear(spreadsheetId=RAF_PNL, range="'%s'!A2:G500" % SPECIAL_TAB).execute()
    svc.values().update(spreadsheetId=RAF_PNL, range="'%s'!A1:G%d" % (SPECIAL_TAB, len(rows) + 1),
                        valueInputOption="RAW", body={"values": [SPECIAL_HEADER] + rows}).execute()
    return "special: %d weeks refreshed from periods %s; %d on the tab" % (got, periods, len(rows))


def ensure_grid(svc) -> str:
    """Grid formula at I1 + styling for the extra rows (idempotent)."""
    gids = snap._gids(svc, RAF_PNL)
    for tab, hdr in ((CREDICO_TAB, ledger.CREDICO_HEADER), (SPECIAL_TAB, SPECIAL_HEADER)):
        if tab not in gids:   # the formula needs both tabs to exist, even before their first pull
            svc.batchUpdate(spreadsheetId=RAF_PNL, body={"requests": [{"addSheet": {"properties": {
                "title": tab, "gridProperties": {"rowCount": 3000 if tab == CREDICO_TAB else 500,
                                                 "columnCount": 8, "frozenRowCount": 1}}}}]}).execute()
            svc.values().update(spreadsheetId=RAF_PNL, range="'%s'!A1" % tab, valueInputOption="RAW",
                                body={"values": [hdr]}).execute()
    svc.values().update(spreadsheetId=RAF_PNL, range="'%s'!I1" % ICD_TAB, valueInputOption="USER_ENTERED",
                        body={"values": [[GRID_FORMULA]]}).execute()
    gid = snap._gids(svc, RAF_PNL)[ICD_TAB]
    # NOT ranges=[...]: a ranged get leaves conditionalFormats out, which made this check always miss
    cfs = next(x.get("conditionalFormats", []) for x in svc.get(
        spreadsheetId=RAF_PNL, fields="sheets(properties(sheetId),conditionalFormats)").execute()["sheets"]
        if x["properties"]["sheetId"] == gid)
    # Look (Maud 12/11, last word): ICD rows · STANDARD + CREDICO = blue bar · Special Override + Profit Sharing =
    # their own bars, purple / maroon (no grouping bar) · ALL OVERRIDES = navy bar like the header.
    # Rules are kept in a known order: this module's row rules first (they win), then the pay-period colors
    # (copied from Carlos's tab; normalised to start at row 2, since row 2 is now an ICD row, not a total).
    navy = {"red": 0.067, "green": 0.125, "blue": 0.243}           # same as the header row
    blue = {"red": 0.184, "green": 0.333, "blue": 0.600}           # standard total bar
    purple = {"red": 0.333, "green": 0.192, "blue": 0.522}
    maroon = {"red": 0.533, "green": 0.141, "blue": 0.235}
    white = {"red": 1, "green": 1, "blue": 1}
    own = [   # winner first
        ('=AND($I2="%s",%d>0)' % (ALL_LABEL, STYLE_VERSION), {"backgroundColor": navy, "textFormat": {"bold": True, "foregroundColor": white}}),
        ('=$I2="%s"' % STD_LABEL, {"backgroundColor": blue, "textFormat": {"bold": True, "foregroundColor": white}}),
        # same bar as standard, each its own color (Maud 12/11): Special purple, Profit Sharing maroon
        ('=$I2="%s"' % SPEC_LABEL, {"backgroundColor": purple, "textFormat": {"bold": True, "foregroundColor": white}}),
        ('=$I2="%s"' % PS_LABEL, {"backgroundColor": maroon, "textFormat": {"bold": True, "foregroundColor": white}}),
    ]
    own_marks = (STD_LABEL, SPEC_LABEL, PS_LABEL, ALL_LABEL, "STANDARD + CREDICO", "SPECIAL & PROFIT SHARING", 'LEFT($I3,2)')
    ff = lambda c: c["booleanRule"]["condition"]["values"][0]["userEnteredValue"]
    rows = [c for c in cfs if c["ranges"][0].get("startRowIndex", 0) != 0]
    body = [c for c in rows if not any(k in ff(c) for k in own_marks) and c["ranges"][0].get("startRowIndex") in (1, 2)
            and c["ranges"][0].get("endRowIndex") == 400]      # the per-row period colors (not the old row-2 total rules)
    want = [(f, 8, 90) for f, _ in own] + [(ff(c).replace("$I3", "$I2"), c["ranges"][0]["startColumnIndex"],
                                             c["ranges"][0]["endColumnIndex"]) for c in body]
    have = [(ff(c), c["ranges"][0]["startColumnIndex"], c["ranges"][0]["endColumnIndex"]) for c in rows]
    if have == want and all(c["ranges"][0].get("startRowIndex") == 1 for c in rows):
        return "grid formula set (styling already there)"
    reqs = [{"deleteConditionalFormatRule": {"sheetId": gid, "index": i}}
            for i, c in sorted(enumerate(cfs), key=lambda t: -t[0]) if c["ranges"][0].get("startRowIndex", 0) != 0]
    rng = lambda c0, c1: {"sheetId": gid, "startRowIndex": 1, "endRowIndex": 400, "startColumnIndex": c0, "endColumnIndex": c1}
    add = lambda r, f, fmt: {"addConditionalFormatRule": {"index": 0, "rule": {"ranges": [r], "booleanRule": {
        "condition": {"type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": f}]}, "format": fmt}}}}
    # each add goes to index 0, so add in REVERSE of the wanted order
    for c in reversed(body):
        reqs.append(add(rng(c["ranges"][0]["startColumnIndex"], c["ranges"][0]["endColumnIndex"]),
                        ff(c).replace("$I3", "$I2"), c["booleanRule"]["format"]))
    for f, fmt in reversed(own):
        reqs.append(add(rng(8, 90), f, fmt))
    # row 2's old fixed 'TOTAL' cell look (bold, gray) → plain, like the ICD rows under it
    reqs.append({"copyPaste": {"source": {"sheetId": gid, "startRowIndex": 3, "endRowIndex": 4, "startColumnIndex": 8, "endColumnIndex": 90},
                               "destination": {"sheetId": gid, "startRowIndex": 1, "endRowIndex": 2, "startColumnIndex": 8, "endColumnIndex": 90},
                               "pasteType": "PASTE_FORMAT"}})
    svc.batchUpdate(spreadsheetId=RAF_PNL, body={"requests": reqs}).execute()
    return "grid formula set + extra-row styling added"


def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:  # noqa: BLE001
        return {}


def picture(svc, mode: str, dry: bool, out_dir: Path) -> str:
    rng, week, total = snap.icd_grid(svc, RAF_PNL)
    if not week or week.startswith("#"):   # empty tab → the grid formula shows #N/A
        return "picture: grid is empty — nothing sent"
    st = _state()
    last = int(rng.rsplit(":", 1)[1].lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
    # newest week's value of a labelled row (the standard total is no longer row 2 — it sits under the ICDs)
    col = {str(r[0]): (r[2] if len(r) > 2 else "") for r in svc.values().get(
        spreadsheetId=RAF_PNL, range="'%s'!I1:K%d" % (ICD_TAB, last)).execute().get("values", []) if r}
    total, allin = col.get(STD_LABEL, total), col.get(ALL_LABEL, "")
    # a Special / Credico / Profit Sharing arrival for an already-sent week changes ALL OVERRIDES → resend
    key = "%s|%s|%s" % ("wk " + week.split("wk ")[-1] if "wk " in week else week, total, allin)
    if mode != "force" and key == st.get("icd_key"):
        return "picture: no change (%s = %s, all %s) — not sent" % (week, total, allin)
    gid = snap._gids(svc, RAF_PNL)[ICD_TAB]
    png = snap.export_png(gid, rng, out_dir / ("raf-override-by-icd-%s.png" % dt.date.today().isoformat()), sheet_id=RAF_PNL)
    from automations.shared.slack_metrics_post import dm_users_with_file
    res = dm_users_with_file(png, users=GROUP, comment="Override by ICD updated · newest %s = %s standard · %s all overrides" % (week, total, allin),
                             file_name=png.name, dry_run=dry)
    if not dry:
        st.update(icd_key=key, last_sent=dt.datetime.now().isoformat(timespec="seconds"))
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(st, indent=1))
    return "picture (%s, %s): %s -> %s" % (week, total, png, json.dumps(res)[:200])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--periods", default="", metavar="1,2,…", help="periods to pull (default: this month's period ± 1)")
    ap.add_argument("--no-pull", action="store_true", help="skip Tableau; only (re)make the picture from the tab")
    ap.add_argument("--picture", choices=["auto", "force", "off"], default="auto", help="auto = only when the newest week changed")
    ap.add_argument("--dry-run", action="store_true", help="make the picture but don't DM or save state")
    ap.add_argument("--out", help="folder to keep the PNG (default: temp)")
    a = ap.parse_args(argv)
    svc = _svc()
    log(ensure_tab(svc))
    log(ensure_grid(svc))
    if not a.no_pull:
        _check_login()
        m = dt.date.today().month
        periods = [int(x) for x in a.periods.split(",") if x.strip()]
        if not periods:
            have = svc.values().get(spreadsheetId=RAF_PNL, range="'%s'!A2:A3" % ICD_TAB).execute().get("values", [])
            # empty tab = first run on the Lucy box → backfill the whole year so the grid has history
            periods = (ledger.periods_around(dt.date.today(), (1, 0, -1)) if have
                       else list(range(min(m + 1, 13), 0, -1)))
        log(ledger.write_override_by_icd(svc, periods, sheet_id=RAF_PNL, out_dir=WORK))
        # each extra pull is its own try: one Tableau view failing must not cost the picture
        icd_periods = sorted({tuple(int(x) for x in re.findall(r"\d+", str(r[0]))[-2:]) for r in svc.values().get(
            spreadsheetId=RAF_PNL, range="'%s'!C2:C5000" % ICD_TAB).execute().get("values", [])
            if r and len(re.findall(r"\d+", str(r[0]))) >= 2})
        try:
            have = svc.values().get(spreadsheetId=RAF_PNL, range="'%s'!A2:A3" % SPECIAL_TAB).execute().get("values", [])
            sp = (ledger.periods_around(dt.date.today(), (1, 0, -1)) if have
                  else sorted(set(icd_periods) | {(dt.date.today().year, m)}, reverse=True))
            log(write_special(svc, sp))
        except Exception as e:  # noqa: BLE001
            log("special failed (rest of the run is fine): %s" % str(e)[:160])
        try:
            have = svc.values().get(spreadsheetId=RAF_PNL, range="'%s'!A2:A3" % CREDICO_TAB).execute().get("values", [])
            first = dt.date.today().replace(day=1)
            back = 2 if have else 6                       # empty tab → backfill the months the grid covers
            months, d = [], first
            for _ in range(back):
                d = (d - dt.timedelta(days=1)).replace(day=1)
                months.append(d.strftime("%b"))
            log(ledger.write_credico(svc, months, sheet_id=RAF_PNL, out_dir=WORK))
        except Exception as e:  # noqa: BLE001
            log("credico failed (rest of the run is fine): %s" % str(e)[:160])
    if a.picture != "off":
        out = Path(a.out) if a.out else Path(tempfile.mkdtemp())
        out.mkdir(parents=True, exist_ok=True)
        log(picture(svc, a.picture, a.dry_run, out))
    if not a.dry_run and not a.no_pull:
        from automations.shared.run_manifest import mark_clean
        mark_clean("raf_override_by_icd", kind="step")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
