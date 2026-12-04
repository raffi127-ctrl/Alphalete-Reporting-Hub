"""Wednesday %-commission sheet for OTHER owners (Maud's Loom 2026-12-01).

A simple version of Raf's sheet (pct_payout.py — Raf's is NOT touched by this
file). One owner at a time, from the ORG DD Detail filtered to that owner.

  Edited    the owner's DD lines, sorted by rep, shaded by product.
  Reps Name & Commission Payout
            A Rep Name | B Commission % (yellow, typed) | C Revenue Brought In |
            D Total Payout (= C x B, commission only) | E Level / Rule |
            F Training Bonus (yellow) | G Final Pay (= D + F).
            (Extra Bonus column taken off — Maud 12/1.)
            No team, lost leadership, Sunday internet, guarantee, base, gas,
            customer bonus, NPA or clawback (Maud 12/1: "keep it super simple").
  <rep>     one tab per rep: their payout numbers (formulas off the payout
            tab), their sales + Total, then their Pending / Disconnect /
            Cancel lines from the Order Log (Tableau ATT Tracker ALLREPS,
            filtered to the owner).
  Raw       the owner's DD rows untouched — always kept.

Commission % and Level / Rule come from the owner's SALES BOARD: the Google
Sheet with "sales board" in its name inside the owner's Drive folder (named
exactly as the owner). Board tabs are named by the week's MONDAY ("11.16" =
WE 11/16-11/22 = DD WE 11/22). "Leadership Status" there: In Training / Entry
Level 35%, Level 1/2/3 40%, Mastermind 70% (same levels as Raf's; none of his
app tiers / lateness rules — Maud 12/1 "keep it simple"). Rep not on that
week's tab -> the week before; still not found -> blank, orange. OWNERS (below)
can override per rep. Board "Location" = Terminated is noted in Level / Rule.

DRIVE (Maud 12/1): <owner folder>/Commission Sheets/<initials M.D.YY> as a
Google Sheet. "Commission Sheets" is made if missing. No sales board in the
owner folder -> STOP and ask Maud. A sheet for the week already there -> no
second one.
DD lines with no rep get their own grey row (not paid); Captain Bonus lines
are left out (same as Raf's), but stay in Raw.

    python -m automations.commission_sheet.owner_pct --owner "Cyrus Wade" \\
        --dd-file dd.csv --order-log-file ol.csv --out x.xlsx
    python -m automations.commission_sheet.owner_pct --owner "Cyrus Wade" --out x.xlsx
        (pulls DD + Order Log itself)
    ... --upload      also put it in <owner>/Commission Sheets on Drive
    python -m automations.commission_sheet.owner_pct --owner X --refresh <sheet id>
        rep-tab tops: Training Bonus / Final Pay rows only once filled
"""
import argparse
import collections
import datetime as dt
import tempfile
from pathlib import Path
from urllib.parse import quote

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from automations.commission_sheet import pct_payout as P
from automations.commission_sheet.sources import read_crosstab

#: Per owner: "default_pct" for every rep, "pct" {rep: %} and "level"
#: {rep: "Level 1"} overrides. Fill in as Maud gives them.
OWNERS = {
    "Cyrus Wade": {"office": "Ambient Marketing", "default_pct": None,
                   "pct": {}, "level": {}},
}

HEADERS = ["Rep Name", "Commission %", "Revenue Brought In", "Total Payout",
           "Level / Rule", "Training Bonus", "Final Pay"]
C = {h: i + 1 for i, h in enumerate(HEADERS)}
L = {h: chr(64 + i) for h, i in C.items()}
INPUTS = ("Commission %", "Training Bonus")
TOP = ["Commission %", "Revenue Brought In", "Total Payout"]
#: Rep-tab top rows that only show once they have a value (Maud 12/1). Final
#: Pay shows when Training Bonus does. refresh() adds / removes them
#: on the live sheet after they're typed on the payout tab.
TOP_IF_SET = ["Training Bonus"]
#: Orange while a REP row has no % (not TOTAL, not empty / note rows).
ORANGE_RULE = f'AND($A2<>"",$A2<>"TOTAL",$B2="",$E2<>"{P.NOTE_EXTRA}")'


def top_rows(rep, vals=None, pct=None):
    """[(label, value)] for a rep tab's top block. vals = {header: value}
    from the payout tab (None at build time = nothing typed yet). The
    Commission % (B2) is a TYPED value here — the rep tab owns it and the
    payout tab reads it (Maud 12/1: change it on the rep tab)."""
    look = f"'{P.TAB_PAYOUT}'!"
    vals = vals or {}
    labels = list(TOP) + [h for h in TOP_IF_SET if P._nz(vals.get(h))]
    if len(labels) > len(TOP):
        labels.append("Final Pay")
    rows = [("Rep", rep)]
    for lab in labels:
        if lab == "Commission %":
            rows.append((lab, pct))
            continue
        col = L[lab]
        rows.append((lab, f'=IFERROR(INDEX({look}${col}:${col},'
                          f'MATCH($B$1,{look}$A:$A,0)),"")'))
    return rows


def _ref(tab):
    return "'" + tab.replace("'", "''") + "'"


def pct_formula(tab):
    """Payout-tab Commission %: whatever is in B2 of the rep's tab."""
    return f'=IF({_ref(tab)}!$B$2="","",{_ref(tab)}!$B$2)'


def pull(owner, work):
    """(dd csv, order-log csv) for this owner from Tableau (newest DD week)."""
    from automations.pay_structure.dd_pull import DD_SHEET, DD_VIEW
    from automations.shared.tableau_patchright import (download_crosstab_patchright,
                                                       tableau_session)
    from automations.uploaded import order_log as OL
    work = Path(work)
    dd = work / "dd.csv"
    url = (f"{DD_VIEW}?{quote('Downline or Captain')}=Captain"
           f"&{quote('cl.ICD Owner Name')}={quote(owner)}")
    with tableau_session(headless=True) as page:
        download_crosstab_patchright(url, DD_SHEET, dd, page=page, verbose=False)
    ol = OL._allreps_filtered_download(owner, work, verbose=False)
    return dd, ol


FOLDER_MIME = "application/vnd.google-apps.folder"
SHEET_MIME = "application/vnd.google-apps.spreadsheet"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
COMM_FOLDER = "Commission Sheets"


class NeedsMaud(RuntimeError):
    """Something only Maud can answer (e.g. no sales board in the folder)."""


def _q(s):
    return s.replace("\\", "\\\\").replace("'", "\\'")


def _children(svc, parent, extra=""):
    q = f"'{parent}' in parents and trashed=false" + (f" and {extra}" if extra else "")
    return svc.files().list(q=q, fields="files(id,name,mimeType,modifiedTime)",
                            supportsAllDrives=True, includeItemsFromAllDrives=True,
                            pageSize=200).execute().get("files", [])


def owner_folder(svc, owner):
    """(owner folder id, sales board sheet id). The folder is named exactly as
    the owner; if several are, the one holding a sales board wins."""
    q = (f"name='{_q(owner)}' and mimeType='{FOLDER_MIME}' and trashed=false")
    folders = svc.files().list(q=q, fields="files(id,name)", supportsAllDrives=True,
                               includeItemsFromAllDrives=True).execute().get("files", [])
    if not folders:
        raise NeedsMaud(f"no Drive folder named {owner!r} — where is {owner}'s folder?")
    hits = []
    for f in folders:
        boards = [x for x in _children(svc, f["id"], f"mimeType='{SHEET_MIME}'")
                  if "sales board" in x["name"].lower()]
        if boards:
            hits.append((f["id"], boards))
    if not hits:
        raise NeedsMaud(f"{owner!r} folder has no sales board in it — which sheet is "
                        f"{owner}'s sales board? (put it in the folder or send the link)")
    if len(hits) > 1 or len(hits[0][1]) > 1:
        raise NeedsMaud(f"more than one sales board / {owner!r} folder: "
                        f"{[(fid, [b['name'] for b in bs]) for fid, bs in hits]} — which one?")
    return hits[0][0], hits[0][1][0]["id"]


def comm_folder(svc, parent, write=True):
    have = [f for f in _children(svc, parent, f"mimeType='{FOLDER_MIME}'")
            if f["name"].strip().lower() == COMM_FOLDER.lower()]
    if have:
        return have[0]["id"]
    if not write:
        return None
    return svc.files().create(body={"name": COMM_FOLDER, "mimeType": FOLDER_MIME,
                                    "parents": [parent]},
                              fields="id", supportsAllDrives=True).execute()["id"]


# --- the sales board ----------------------------------------------------------
def _norm(v):
    return " ".join(str(v or "").replace("\xa0", " ").lower().split())


def read_board(board_id, sunday):
    """{name key: (board name, level, terminated)} from the DD week's tab
    (named by its Monday), then the week before for anyone missing."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(board_id)
    titles = {w.title.strip(): w for w in sh.worksheets()}
    out, used = {}, []
    for back in (0, 7):
        mon = sunday - dt.timedelta(days=6 + back)
        ws = titles.get(f"{mon.month}.{mon.day}")
        if not ws:
            continue
        used.append(ws.title)
        g = ws.get_values()
        hdr = next((i for i in range(min(5, len(g)))
                    if "leadership status" in [_norm(c) for c in g[i]]), None)
        if hdr is None:
            continue
        cols = {_norm(c): j for j, c in enumerate(g[hdr]) if _norm(c)}
        lv, loc = cols["leadership status"], cols.get("location")
        for r in g[hdr + 1:]:
            name = P._display(r[1] if len(r) > 1 else "")
            if _norm(name) == "totals":
                break
            k = P._name_key(name)
            if not k or k in out:
                continue
            level = _norm(r[lv]) if lv < len(r) else ""
            term = loc is not None and loc < len(r) and _norm(r[loc]) == "terminated"
            out[k] = (name, level, term)
    return out, used


def board_match(rep, board):
    """Board entry for a DD name: exact; else same last name with matching
    first name / initial (Jay <-> Jamarion, Mike <-> Michael), only if unique."""
    k = P._name_key(rep)
    if k in board:
        return board[k]
    parts = k.split()
    if len(parts) < 2:
        return None
    first, last = parts[0], parts[-1]
    hits = [v for bk, v in board.items()
            if bk.split()[-1] == last and bk.split()[0][0] == first[0]]
    return hits[0] if len(hits) == 1 else None


def _rule(owner, rep, board):
    """(pct, Level / Rule text)."""
    cfg = OWNERS.get(owner, {})
    k = P._name_key(rep)
    pct = next((v for n, v in cfg.get("pct", {}).items() if P._name_key(n) == k), None)
    lvl = next((v for n, v in cfg.get("level", {}).items() if P._name_key(n) == k), "")
    hit = board_match(rep, board)
    note = []
    if hit and not lvl:
        lvl = hit[1].title() if hit[1] else ""
    if pct is None and lvl:
        pct = P.LEVEL_PCT.get(_norm(lvl))
    if pct is None:
        pct = cfg.get("default_pct")
    if lvl:
        note.append(lvl)
    if hit and P._name_key(hit[0]) != k:
        note.append(f"board: {hit[0]}")
    if hit and hit[2]:
        note.append("Terminated")
    if not hit and not lvl:
        note.append("Not on the sales board")
    if pct is None:
        note.append("type a %")
    return pct, " · ".join(note)


def build(owner, dd_file, out, order_log=None, board=None, transfers=None):
    """transfers = the transfer form's values (find_transfer_form) or None.
    Returns (out, status updates for the form)."""
    board = board or {}
    rows = read_crosstab(Path(dd_file))
    h = rows[0]
    ix = {n.strip(): i for i, n in enumerate(h)}
    want = P._name_key(owner)
    raw = [r for r in rows[2:] if P._name_key(r[ix["cl.ICD Owner Name"]]) == want]
    if not raw:
        raise RuntimeError(f"no DD rows for {owner!r} in {dd_file}")

    edited, extras = [], set()
    for r in raw:
        rep = P.clean_name(r[ix["REP.Name"]])
        cat = r[ix["cl.Category"]].strip()
        if not rep and cat.lower() in P.NO_REP_SKIP:
            continue
        rec = {lab: r[ix[col]] for lab, col in P.EDITED_COLS}
        if cat.upper() in P.MOVE_TO_PRODUCT and not str(rec["Product"]).strip():
            rec["Product"] = cat.upper()
        if not rep:
            rep = str(rec["Product"]).strip() or cat or "No rep"
            extras.add(rep)
        rec["Rep Full Name"] = rep
        rec["Total $ to ICD"] = P.money(rec["Total $ to ICD"])
        edited.append(rec)
    sunday = P.dd_sunday(raw, ix)
    t_ups, t_checks = {}, []
    if transfers:
        roster = sorted({d["Rep Full Name"] for d in edited} - extras
                        | {v[0] for v in board.values()})
        t_ups, t_checks, t_log = apply_transfers(transfers, edited, roster, sunday)
        for line in t_log:
            print("   transfer " + line)
        print(f"   transfers: {len(t_ups)} applied, {len(t_checks)} to check")
    edited.sort(key=lambda d: (d["Rep Full Name"].lower(), str(d["Product"]).lower()))
    reps = sorted({d["Rep Full Name"] for d in edited} - extras, key=str.lower)
    extras = sorted(extras, key=str.lower)

    pending, plabel = {}, ""
    if order_log:
        try:
            pending, plabel = P.read_pending(order_log)
        except Exception as e:                          # noqa: BLE001
            print(f"!! could not read the Order Log ({type(e).__name__}: {e})")

    wb = Workbook()
    ws = wb.active
    ws.title = P.TAB_EDITED
    P.header(ws, [c for c, _ in P.EDITED_COLS])
    for d in edited:
        ws.append([d[c] for c, _ in P.EDITED_COLS])
    for (c,) in ws.iter_rows(min_row=2, min_col=10, max_col=10):
        c.number_format = P.MONEY
    ws.auto_filter.ref = ws.dimensions
    P.widths(ws, [24, 12, 14, 30, 16, 9, 26, 16, 26, 14])
    last = ws.max_row
    A, J = (f"{P.TAB_EDITED}!${c}$2:${c}${last}" for c in "AJ")

    used = {x.lower() for x in P.NOT_REP_TABS}
    tab_of = {rep: P.safe_title(rep, used) for rep in reps}
    wr = wb.create_sheet(P.TAB_PAYOUT)
    P.header(wr, HEADERS)
    summary, pcts = [], {}
    for i, name in enumerate(reps + extras, 2):
        x = {k: f"{v}{i}" for k, v in L.items()}
        wr.cell(i, 1, name)
        if name in extras:
            pct, note = None, P.NOTE_EXTRA
        else:
            pct, note = _rule(owner, name, board)
            pcts[name] = pct
        wr.cell(i, C["Commission %"],
                pct_formula(tab_of[name]) if name in tab_of else pct).number_format = "0%"
        wr.cell(i, C["Revenue Brought In"], f"=SUMIF({A},A{i},{J})").number_format = P.MONEY
        if name not in extras:
            wr.cell(i, C["Total Payout"],
                    f'=IF({x["Commission %"]}="","",'
                    f'ROUND({x["Revenue Brought In"]}*{x["Commission %"]},2))'
                    ).number_format = P.MONEY
            wr.cell(i, C["Final Pay"],
                    f'=IF(COUNT({x["Total Payout"]},{x["Training Bonus"]})=0,"",'
                    f'N({x["Total Payout"]})+N({x["Training Bonus"]}))'
                    ).number_format = P.MONEY
        wr.cell(i, C["Level / Rule"], note)
        for hd in ("Training Bonus",):
            wr.cell(i, C[hd]).number_format = P.MONEY
        rev = sum(d["Total $ to ICD"] for d in edited if d["Rep Full Name"] == name)
        summary.append((name, pct, rev))
    n = len(reps) + len(extras) + 1
    t = n + 1
    wr.cell(t, 1, "TOTAL")
    for hd in ("Revenue Brought In", "Total Payout", "Training Bonus",
               "Final Pay"):
        c = wr.cell(t, C[hd], f"=SUM({L[hd]}2:{L[hd]}{n})")
        c.number_format = P.MONEY
    wr.auto_filter.ref = f"A1:{L['Final Pay']}{n}"
    wr.freeze_panes = "B2"
    P.widths(wr, [28, 15, 20, 16, 40, 16, 14, 14])
    wr["J1"] = ("Yellow = type in. Total Payout = Revenue Brought In x Commission %. "
                "Final Pay = Total Payout + Training Bonus. "
                "% comes from the sales board's Leadership Status (In Training / Entry Level 35%, "
                "Level 1-3 40%, Mastermind 70%). Change a % on the REP'S TAB (yellow box) and "
                "this tab follows; a % typed here is copied to the rep's tab on the next refresh. "
                "Orange = no % yet. Grey = DD line with no rep (not paid).")
    wr["J1"].font = Font(italic=True)

    for rep in reps:
        wt = wb.create_sheet(tab_of[rep])
        for a, b in top_rows(rep, pct=pcts.get(rep)):
            wt.append([a, b])
        wt.append([])
        mine = [d for d in edited if d["Rep Full Name"] == rep]
        wt.append([c for c, _ in P.EDITED_COLS[1:]])
        for d in mine:
            wt.append([d[c] for c, _ in P.EDITED_COLS[1:]])
            wt.cell(wt.max_row, 9).number_format = P.MONEY
        first, lastr = wt.max_row - len(mine) + 1, wt.max_row
        wt.append([""] * 7 + [P.LINES_TOTAL, f"=SUM(I{first}:I{lastr})"])
        wt.cell(wt.max_row, 9).number_format = P.MONEY
        lines = pending.get(P._name_key(rep), [])
        if plabel and lines:
            wt.append([])
            wt.append([f"{P.PENDING_BANNER} — Order Log {plabel}"])
            wt.append(P.PENDING_COLS)
            for ln in lines:
                wt.append([P._md_date(ln[c]) if "Date" in c else ln[c]
                           for c in P.PENDING_COLS])
        P.widths(wt, [30, 34, 30, 16, 9, 18, 16, 26, 14, 28])

    if t_checks:                                   # only when there's something
        wc = wb.create_sheet(TAB_CHECK, 2)
        P.header(wc, ["Row on the form", "Submitted", "Customer", "Transfer From",
                      "Transfer To", "Why it wasn't applied"])
        for row in t_checks:
            wc.append(row)
        P.widths(wc, [14, 20, 26, 22, 22, 60])

    wraw = wb.create_sheet(P.TAB_RAW)
    P.header(wraw, [x.strip() for x in h])
    for r in raw:
        wraw.append(r)

    style(wb, len(reps) + len(extras) + 2)
    for rep in reps:                      # the rep tab's % is the input now
        wb[tab_of[rep]]["B2"].fill = P.INPUT_FILL
    P.require_raw(wb, expected_rows=len(raw))
    wb.save(out)

    print(f"{owner}: DD WE {sunday}  raw rows {len(raw)}  reps {len(reps)}  "
          f"no-rep rows {len(extras)}  revenue ${sum(d['Total $ to ICD'] for d in edited):,.2f}")
    for name, pct, rev in summary:
        print(f"   {name:<30} {'' if pct is None else f'{pct:.0%}':>5}  ${rev:>10,.2f}")
    return out, t_ups


def style(wb, total_row):
    """Raf's look (navy headers, borders, centered, blue per product) via
    pct_payout.style_workbook, then this sheet's own payout-row colors."""
    wr = wb[P.TAB_PAYOUT]
    P.style_workbook(wb)                 # rep tabs, Edited, Raw, pending
    for r in range(2, total_row + 1):
        name = str(wr.cell(r, 1).value or "")
        e = str(wr.cell(r, C["Level / Rule"]).value or "")
        fill = (P.LABEL_FILL if name.upper() == "TOTAL" else
                P.EXTRA_FILL if e == P.NOTE_EXTRA else None)
        for c in range(1, len(HEADERS) + 1):
            cell = wr.cell(r, c)
            cell.fill = fill or PatternFill(fill_type=None)
            if not fill and HEADERS[c - 1] in INPUTS:
                cell.fill = P.INPUT_FILL
            if HEADERS[c - 1] == "Final Pay":
                cell.font = Font(bold=True)
                if not fill:
                    cell.fill = P.FINAL_FILL
            if name.upper() == "TOTAL":
                cell.font = Font(bold=True)
    wr.conditional_formatting = type(wr.conditional_formatting)()   # Raf's pink rule n/a
    # orange while a rep has no % (clears by itself once one is typed)
    from openpyxl.formatting.rule import FormulaRule
    last = get_column_letter(len(HEADERS))
    wr.conditional_formatting.add(
        f"A2:{last}{total_row - 1}",
        FormulaRule(formula=[ORANGE_RULE],
                    fill=P.MISSING_FILL, stopIfTrue=True))


def sheet_name(owner, sunday):
    ini = "".join(w[0] for w in owner.split()).upper()
    return f"{ini} {sunday.month}.{sunday.day}.{sunday:%y}"


def run(owner, dd=None, ol=None, out=None, upload=False):
    """Pull (unless files given) -> find the owner's folder + sales board ->
    build -> optionally upload to <owner>/Commission Sheets."""
    from automations.commission_sheet.drive_auth import service
    svc = service()
    folder, board_id = owner_folder(svc, owner)      # NeedsMaud if no board
    if not dd:
        dd, ol = pull(owner, tempfile.mkdtemp(prefix="owner_pct_"))
    rows = read_crosstab(Path(dd))
    ix = {n.strip(): i for i, n in enumerate(rows[0])}
    sunday = P.dd_sunday(rows[2:], ix)
    board, used = read_board(board_id, sunday)
    print(f"   sales board tabs read: {used or 'NONE — every % blank'}")
    form = find_transfer_form(svc, folder, owner, board_id)
    name = sheet_name(owner, sunday)
    out = Path(out or Path(tempfile.mkdtemp(prefix="owner_pct_")) / f"{name}.xlsx")
    _, t_ups = build(owner, dd, out, ol, board, form[2] if form else None)
    if not upload:
        if t_ups:
            print(f"   (not uploading — form Status not written for {len(t_ups)} row(s))")
        return out, None
    cf = comm_folder(svc, folder)
    have = [f for f in _children(svc, cf) if f["name"].strip() == name]
    if have:
        print(f"   {name!r} already in {owner}/{COMM_FOLDER} — not making another")
        return out, have[0]["id"]
    from googleapiclient.http import MediaFileUpload
    made = svc.files().create(
        body={"name": name, "mimeType": SHEET_MIME, "parents": [cf]},
        media_body=MediaFileUpload(str(out), mimetype=XLSX_MIME, resumable=True),
        fields="id,webViewLink", supportsAllDrives=True).execute()
    print(f"   uploaded {owner}/{COMM_FOLDER}/{name}  {made['webViewLink']}")
    if form and t_ups:
        n = write_transfer_status(form[1], form[2], t_ups)
        print(f"   transfer form: Status written on {n} row(s)")
    return out, made["id"]


def _num(v):
    """A typed % as a fraction (45 -> 0.45); '' stays ''."""
    if v in (None, ""):
        return ""
    try:
        f = float(str(v).replace("%", "").strip())
    except ValueError:
        return ""
    return f / 100 if f > 1 else f


def refresh(sheet_id, log=print):
    """Live sheet, every pass:
      * a % typed straight on the payout tab (over its formula) is moved to
        B2 of the rep's tab and the payout formula is put back — so the rep
        tab always holds the %, whichever place Maud typed it (Maud 12/1);
      * each rep tab's top block gets Training Bonus / Final Pay
        rows only when they have a value on the payout tab.
    Tabs already right are left alone. Returns the tabs changed."""
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(sheet_id)
    pw = sh.worksheet(P.TAB_PAYOUT)
    pv = pw.get_values(value_render_option="UNFORMATTED_VALUE")
    pf = pw.get_values(f"B1:B{len(pv)}", value_render_option="FORMULA")
    pay, prow = {}, {}
    for i, r in enumerate(pv[1:], 2):
        if r and str(r[0]).strip():
            pay[str(r[0]).strip()] = dict(zip(HEADERS, list(r) + [""] * len(HEADERS)))
            prow[str(r[0]).strip()] = i
    tabs = [w for w in sh.worksheets() if w.title not in P.NOT_REP_TABS]
    got = sh.values_batch_get([f"{_ref(w.title)}!A1:B15" for w in tabs],
                              params={"valueRenderOption": "UNFORMATTED_VALUE"})["valueRanges"]
    reqs, changed, moved = [], [], []
    for w, vr in zip(tabs, got):
        cur = [(list(r) + ["", ""])[:2] for r in vr.get("values", [])]
        if not cur or cur[0][0] != "Rep":
            continue
        top = 0
        while top < len(cur) and str(cur[top][0]).strip():
            top += 1
        rep = next((n for n in pay if P.safe_title(n, set()) == w.title), None)
        if rep is None:
            log(f"   refresh: tab {w.title!r} not on the payout tab — left alone")
            continue
        pct = cur[1][1] if top > 1 and cur[1][0] == "Commission %" else ""
        i = prow[rep]
        fcell = (pf[i - 1] + [""])[0] if i - 1 < len(pf) else ""
        if not str(fcell).startswith("="):          # typed on the payout tab
            pct = _num(fcell)
            reqs.append({"updateCells": {
                "range": {"sheetId": pw.id, "startRowIndex": i - 1, "endRowIndex": i,
                          "startColumnIndex": C["Commission %"] - 1,
                          "endColumnIndex": C["Commission %"]},
                "rows": [{"values": [{"userEnteredValue": {"formulaValue": pct_formula(w.title)}}]}],
                "fields": "userEnteredValue"}})
            moved.append(f"{rep} {'' if pct == '' else f'{pct:.0%}'}")
        want = top_rows(rep, pay[rep], pct)
        same = [a for a, _ in want] == [c[0] for c in cur[:top]]
        if same and str(fcell).startswith("="):
            continue
        if len(want) > top:
            reqs.append({"insertDimension": {"range": {
                "sheetId": w.id, "dimension": "ROWS", "startIndex": top,
                "endIndex": len(want)}, "inheritFromBefore": True}})
        elif len(want) < top:
            reqs.append({"deleteDimension": {"range": {
                "sheetId": w.id, "dimension": "ROWS", "startIndex": len(want),
                "endIndex": top}}})
        rows = [P._api_top_row(k, a, b, "") for k, (a, b) in enumerate(want, 1)]
        rows[1]["values"][1]["userEnteredFormat"]["backgroundColor"] = P._rgb("FFF2CC")
        reqs.append({"updateCells": {
            "range": {"sheetId": w.id, "startRowIndex": 0, "endRowIndex": len(want),
                      "startColumnIndex": 0, "endColumnIndex": 3},
            "rows": rows, "fields": "userEnteredValue,userEnteredFormat"}})
        changed.append(w.title)
    if reqs:
        sh.batch_update({"requests": reqs})
    if moved:
        log(f"   refresh: % typed on the payout tab moved to the rep tab: {', '.join(moved)}")
    log(f"   refresh: {len(changed)} rep tab(s) changed"
        + (f": {', '.join(changed)}" if changed else " (nothing new)"))
    return changed


# --- the owner's sales transfer form --------------------------------------------
#: Every owner has a sales transfer Google Form; its responses tab is attached
#: to the SALES BOARD spreadsheet, or sometimes the All in One (Maud 12/1).
#: Some owners don't have one yet -> reported, the build goes on.
TRANSFER_DONE = ("paid", "done", "transferred", "cancel", "quit", "denied", "no ")
TAB_CHECK = "Transfers to Check"


def find_transfer_form(svc, folder, owner, board_id, log=print):
    """(where, worksheet, values) of the owner's transfer-form responses, or
    None. A responses tab = 'transfer' or 'form responses' in its name and a
    Timestamp column in row 1 (hand-typed tabs without one are not forms)."""
    from automations.recruiting_report.fill import open_by_key
    srcs = [("sales board", board_id)]
    try:
        srcs.append(("All in One", all_in_one(svc, folder, owner)["id"]))
    except NeedsMaud:
        pass
    for where, sid in srcs:
        for w in open_by_key(sid).worksheets():
            t = w.title.lower()
            if "transfer" not in t and "form responses" not in t:
                continue
            v = w.get_values()
            if v and "timestamp" in [_norm(c) for c in v[0]] and any(
                    "transfer" in _norm(c) or "sale" in _norm(c) for c in v[0]):
                log(f"   transfer form: {where} / {w.title!r} ({len(v) - 1} responses)")
                return where, w, v
    log(f"   transfer form: none for {owner} (checked the sales board + All in One)")
    return None


def _hc(head, *keys):
    """First column whose header contains every word of one of the keys."""
    for k in keys:
        for j, h in enumerate(head):
            if all(x in _norm(h) for x in k.split()):
                return j
    return None


def apply_transfers(values, edited, roster, sunday):
    """Owner form ('Transfer From' / 'Transfer To' / 'Customer Full Name' /
    'Status', or Raf's 'Your Name' / 'Name the Sale is Under' layout): a row
    whose customer is on this week's DD moves those lines to the 'to' rep.
    Returns (status updates {sheet row: text}, check rows, log lines).
    Rows already PAID / DONE / … are skipped; a customer not on this DD is
    left for a later week (pays when it activates)."""
    from automations.commission_sheet.names import customer_keys, match_person
    head = values[0]
    c_cust = _hc(head, "customer full name", "customer name", "customer")
    c_to = _hc(head, "transfer to", "your full name", "your name")
    c_from = _hc(head, "transfer from", "name the sale is under", "sale is under")
    c_need = _hc(head, "necessary")
    c_stat = _hc(head, "status")
    c_time = _hc(head, "timestamp")
    if c_cust is None or c_to is None:
        return {}, [["", "", "", "", "", f"form has no customer / transfer-to column: {head}"]], []
    by_cust = collections.defaultdict(list)
    for i, d in enumerate(edited):
        for k in customer_keys(d.get("Customer Name") or ""):
            by_cust[k].append(i)
    label = f"PAID WE {sunday.month}.{sunday.day:02d}"
    ups, checks, log = {}, [], []
    for rn, r in enumerate(values[1:], 2):
        r = list(r) + [""] * len(head)
        if not str(r[c_time]).strip() or not str(r[c_cust]).strip():
            continue
        st = _norm(r[c_stat]) if c_stat is not None else ""
        if st and (st.startswith(TRANSFER_DONE) or st + " " in TRANSFER_DONE):
            continue
        if c_need is not None and _norm(r[c_need]).startswith("n"):
            continue
        cust, to_raw = str(r[c_cust]).strip(), str(r[c_to]).strip()
        frm = str(r[c_from]).strip() if c_from is not None else ""
        idx = sorted({i for k in customer_keys(cust) for i in by_cust.get(k, [])})
        if not idx:
            continue                                   # not activated this week
        row = [rn, r[c_time], cust, frm, to_raw]
        to, cands = match_person(to_raw, roster)
        if not to:
            checks.append(row + [f"'{to_raw}' doesn't match one rep"
                                 + (f" ({', '.join(cands)})" if cands else "")]); continue
        if frm:
            f_rep, _ = match_person(frm, roster)
            mine = [i for i in idx if f_rep and P._name_key(edited[i]["Rep Full Name"]) == P._name_key(f_rep)]
            if not mine and all(P._name_key(edited[i]["Rep Full Name"]) != P._name_key(to) for i in idx):
                checks.append(row + [f"{cust} is on the DD under "
                                     f"{sorted({edited[i]['Rep Full Name'] for i in idx})}, not {frm}"])
                continue
            idx = mine or idx
        moved = 0
        for i in idx:
            d = edited[i]
            if P._name_key(d["Rep Full Name"]) == P._name_key(to):
                continue
            d[P.NOTE_COL] = P._add_note(d[P.NOTE_COL], f"Transfer from {d['Rep Full Name']}")
            d["Rep Full Name"] = to
            moved += 1
        ups[rn] = label
        log.append(f"{cust}: {moved} line(s) -> {to}")
    return ups, checks, log


def write_transfer_status(ws, values, ups):
    """Status column on the form's responses tab (only blank / not-done rows)."""
    c = _hc(values[0], "status")
    if c is None or not ups:
        return 0
    from gspread.utils import rowcol_to_a1
    ws.batch_update([{"range": rowcol_to_a1(r, c + 1), "values": [[t]]} for r, t in ups.items()])
    return len(ups)


# --- the owner's All in One PNL ------------------------------------------------
PNL_STATE = Path.home() / ".config" / "recruiting-report" / "owner_pnl_state.json"


def all_in_one(svc, folder, owner):
    hits = [x for x in _children(svc, folder, f"mimeType='{SHEET_MIME}'")
            if "all in one" in _norm(x["name"])]
    if len(hits) != 1:
        raise NeedsMaud(f"{owner!r} folder has {len(hits)} 'All in One' sheets "
                        f"{[h['name'] for h in hits]} — which one gets the PNL?")
    return hits[0]


def _pnl_rows(V):
    """[(row number, A, first, last)] for the rep block (row 3 down to the
    first row with no first + last name)."""
    out = []
    for i in range(2, len(V)):
        r = (V[i] + [""] * 4)[:4]
        if not (r[2].strip() or r[3].strip()):
            break
        out.append((i + 1, r[0].strip().upper(), r[2].strip(), r[3].strip()))
    return out


def _pnl_match(rep, rows):
    """PNL row for a commission-sheet rep: exact first+last, else same last
    name + first initial; several -> the one marked current (A = Y)."""
    k = P._name_key(rep)
    full = [r for r in rows if P._name_key(f"{r[2]} {r[3]}") == k]
    if not full:
        parts = k.split()
        full = [r for r in rows if len(parts) > 1
                and P._name_key(r[3]).split()[-1:] == parts[-1:]
                and P._name_key(r[2])[:1] == parts[0][:1]]
    if len(full) > 1:
        full = [r for r in full if r[1] == "Y"] or full
    return full[0] if len(full) == 1 else (full[0] if full and len({(x[2], x[3]) for x in full}) == 1 else None)


def fill_pnl(owner, sheet_id, write=False, log=print, aio_id=None, state_file=None):
    """Commission sheet -> the owner's All in One "PNL <year>" tab, week
    column "WE m/d": Brought In = Revenue Brought In, Got Paid = Final Pay
    (blank while a rep has no %). Reps not on the PNL get a new row (A = Y,
    B = Y for Level 1-3 / Mastermind) inserted above the last rep row so the
    totals' ranges grow. A cell is only written if it is empty or still holds
    what this job wrote last time (PNL_STATE) — anything typed by someone
    else is left and reported. write=False only prints the plan."""
    import json
    import re
    from automations.commission_sheet.drive_auth import service
    from automations.recruiting_report.fill import open_by_key
    svc = service()
    folder, _board = owner_folder(svc, owner)
    aio = ({"id": aio_id, "name": "(given)"} if aio_id
           else all_in_one(svc, folder, owner))          # aio_id: tests only
    state_path = Path(state_file) if state_file else PNL_STATE
    cs = open_by_key(sheet_id)
    pv = cs.worksheet(P.TAB_PAYOUT).get_values(value_render_option="UNFORMATTED_VALUE")
    title = cs.title                                  # "CW 11.22.26"
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2})$", title)
    if not m:
        raise RuntimeError(f"can't read the week from the sheet name {title!r}")
    sunday = dt.date(2000 + int(m.group(3)), int(m.group(1)), int(m.group(2)))
    pay = []
    for r in pv[1:]:
        r = dict(zip(HEADERS, list(r) + [""] * len(HEADERS)))
        name = str(r["Rep Name"]).strip()
        if name.upper() == "TOTAL":
            break                                  # notes typed below TOTAL aren't reps
        if not name or r["Level / Rule"] == P.NOTE_EXTRA:
            continue
        rev = r["Revenue Brought In"] if r["Revenue Brought In"] != "" else 0
        paid = r["Final Pay"] if r["Final Pay"] != "" else ""
        pay.append((name, round(float(rev), 2),
                    "" if paid == "" else round(float(paid), 2), str(r["Level / Rule"])))

    sh = open_by_key(aio["id"])
    tab = f"PNL {sunday.year}"
    ws = sh.worksheet(tab)
    V = ws.get_values()
    F = ws.get_values(value_render_option="FORMULA")
    want = f"we {sunday.month}/{sunday.day}"
    cols = [j for j, v in enumerate(V[0]) if _norm(v) == want]
    if len(cols) != 1:
        raise NeedsMaud(f"{aio['name']} / {tab}: {len(cols)} columns titled "
                        f"'WE {sunday.month}/{sunday.day}' — add the week first?")
    cb = cols[0]
    if [_norm(V[1][cb]), _norm(V[1][cb + 1])] != ["brought in", "got paid"]:
        raise RuntimeError(f"{tab} WE {sunday.month}/{sunday.day}: row 2 is "
                           f"{V[1][cb:cb + 2]}, expected Brought In / Got Paid")
    rows = _pnl_rows(V)
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    key = f"{aio['id']}|{tab}|{want}"
    mine = state.get(key, {})                          # "row:col" -> value written
    plan, new, kept = [], [], []

    def same(x, y):
        try:
            return round(float(x), 2) == round(float(y), 2)
        except (TypeError, ValueError):
            return str(x if x is not None else "").strip() == str(y if y is not None else "").strip()
    for name, rev, paid, rule in pay:
        hit = _pnl_match(name, rows)
        if hit is None:
            new.append((name, rev, paid, rule))
            continue
        for c, v in ((cb, rev), (cb + 1, paid)):
            have = F[hit[0] - 1][c] if c < len(F[hit[0] - 1]) else ""
            cell = f"{hit[0]}:{c}"
            if have in ("", None) or (cell in mine and same(mine[cell], have)):
                if not same(have, v):
                    plan.append((hit[0], c, v, name, f"{hit[2]} {hit[3]}"))
            elif not same(have, v):
                kept.append((name, f"{hit[2]} {hit[3]}", V[1][c], V[hit[0] - 1][c], v))
    log(f"   PNL {aio['name']} / {tab} / WE {sunday.month}/{sunday.day}:")
    for r, c, v, name, pn in plan:
        log(f"     write  {pn:<24} {V[1][c]:<10} {v}")
    for name, pn, hd, have, v in kept:
        log(f"     KEPT   {pn:<24} {hd:<10} PNL has {have:>10}  commission sheet {v if v != '' else '(no %)':>8}")
    for name, rev, paid, _r in new:
        log(f"     NEW ROW {name:<23} Brought In {rev}  Got Paid {paid}")
    if not write:
        log("   (dry run — nothing written to the PNL)")
        return {"plan": plan, "kept": kept, "new": new}

    if new:
        # insert above the last rep row (totals' ranges grow), formulas from
        # the nearest rep row above that has them; then re-plan from scratch
        last = rows[-1][0]
        # template: nearest row above with this week's Profit/Loss formula
        tmpl = next(r[0] for r in reversed(rows[:-1])
                    if str((F[r[0] - 1] + [""] * (cb + 3))[cb + 2]).startswith("=SUM("))
        for name, rev, paid, rule in new:
            ws.insert_rows([[]], row=last, inherit_from_before=True)
            row = [re.sub(rf"(?<=[A-Z]){tmpl}\b", str(last), x)
                   if str(x).startswith("=") else "" for x in F[tmpl - 1]]
            first, *rest = name.split()
            leader = "Y" if re.match(r"(level|mastermind)", rule.lower()) else "N"
            row[:4] = ["Y", leader, first, " ".join(rest)]
            ws.update(values=[row], range_name=f"A{last}", value_input_option="USER_ENTERED")
            # cells of ours below the new row moved down one
            mine = {(f"{int(k.split(':')[0]) + 1}:{k.split(':')[1]}"
                     if int(k.split(":")[0]) >= last else k): v for k, v in mine.items()}
            log(f"   PNL: new row {last} for {name}")
            last += 1
        state[key] = mine
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state, indent=1))
        return fill_pnl(owner, sheet_id, write=True, log=log, aio_id=aio_id,
                        state_file=state_file)
    from gspread.utils import rowcol_to_a1
    if plan:
        ws.batch_update([{"range": rowcol_to_a1(r, c + 1), "values": [[v]]}
                         for r, c, v, _n, _p in plan], value_input_option="USER_ENTERED")
        for r, c, v, _n, _p in plan:
            mine[f"{r}:{c}"] = v
    state[key] = mine
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=1))
    log(f"   PNL: {len(plan)} cell(s) written, {len(new)} new row(s), {len(kept)} left as typed")
    return {"plan": plan, "kept": kept, "new": new}


def cli(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--owner", required=True)
    ap.add_argument("--dd-file", type=Path)
    ap.add_argument("--order-log-file", type=Path)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--upload", action="store_true")
    ap.add_argument("--refresh", metavar="SHEET_ID",
                    help="only re-lay that live sheet's rep-tab tops")
    ap.add_argument("--pnl", metavar="SHEET_ID",
                    help="commission sheet -> the owner's All in One PNL (dry run "
                         "unless --write)")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    if a.refresh:
        refresh(a.refresh)
        return 0
    if a.pnl:
        try:
            fill_pnl(a.owner, a.pnl, write=a.write)
        except NeedsMaud as e:
            print(f"STOPPED — ask Maud: {e}")
            return 2
        return 0
    try:
        out, _ = run(a.owner, a.dd_file, a.order_log_file, a.out, a.upload)
    except NeedsMaud as e:
        print(f"STOPPED — ask Maud: {e}")
        return 2
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
