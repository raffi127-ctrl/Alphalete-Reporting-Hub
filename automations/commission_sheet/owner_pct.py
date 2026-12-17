"""Wednesday %-commission sheet for OTHER owners (Maud's Loom 2026-12-01).

A simple version of Raf's sheet (pct_payout.py — Raf's is NOT touched by this
file). One owner at a time, from the ORG DD Detail filtered to that owner.

  Edited    the owner's DD lines, sorted by rep, shaded by product.
  Reps Name & Commission Payout
            A Rep Name | B Commission % (yellow, typed) | C Revenue Brought In |
            D Total Payout (= C x B, commission only) | E Level / Rule |
            F Training or Regular Bonus (yellow) | G Final Pay (= D + F).
            OPTION 2 has no Level / Rule (Maud 12/7): E Bonus | F Final Pay.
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
    python -m automations.commission_sheet.owner_pct --owner X --refresh <sheet id> [--write]
        rep-tab tops + % sync, then the owner's PNL (written only with --write)
    ... --option 2      everyone 35%, no sales board (owner types the real %)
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
#: Emails (Maud 2026-12-07): To = "to", CC = "cc" + ALWAYS_CC. Addresses from
#: captainship_night_knocks/owners.py + the org owners distro (Vincent).
RAF, MAUD, SALIK = "raffi127@gmail.com", "maudmiller4@gmail.com", "salikmallick6@gmail.com"
ALWAYS_CC = (MAUD,)                 # Raf dropped from the emails (Maud 12/16)
HAMMAD = "m.hammad.malikk@gmail.com"
HAYTHAM, RASHAD = "haythamnagi1@gmail.com", "rashadreed715@gmail.com"


def _o(folder, to, cc=(), **kw):
    """Option 2 owner on the weekly clock. folder = their Drive folder id
    (several owners have look-alike folders); tableau = ICD Owner Name when it
    differs from the key; aio = All in One id when the folder has 2 / odd name;
    comm_sub = a sub-folder of Commission Sheets (two owners, one folder);
    pnl_tab = the All in One tab ("PNL {year}" by default)."""
    c = {"office": "", "default_pct": None, "pct": {}, "level": {},
         "option": 2, "scheduled": True, "pnl": True,
         "folder": folder, "to": list(to), "cc": list(cc)}
    c.update(kw)
    return c


#: Maud 2026-12-07: these 11 owners, Option 2, every week from WE 12/6.
OWNERS = {
    "Kash Rai": _o("1GGP6mKFgedj5yPl46QHqnpgv0VBjvqDa", ["Palace.kash@gmail.com"],
                   scheduled=False),               # Maud 12/9: stopped for Kash
    # Hammad + Salik (Maud 12/7, change of plans): one "Salik/Hammad" folder ->
    # Commission Sheets/<their name>/ each, own PNL tab in the shared All in One,
    # own email with the other one CC'd.
    "Hammad Haque": _o("1g-x6I5_Np14x2aMl_FBAjzMQIfd7VQoD", [HAMMAD], [SALIK],
                       comm_sub="Hammad Haque", pnl_tab="PNL {year} - Hammad"),
    "Salik Mallick": _o("1g-x6I5_Np14x2aMl_FBAjzMQIfd7VQoD", [SALIK], [HAMMAD],
                        comm_sub="Salik Mallick", pnl_tab="PNL {year} - Salik"),
    "Cyrus Wade": _o("1qedl4uIL_bT-vmUQMG0Sca-iSUALVwj4", ["cywadeambient@gmail.com"],
                     office="Ambient Marketing"),
    "Jacob Dover": _o("1-kOUDZ8V9Q3wt7oO-2jLOk7vKd-BZmg4", ["doverjacob94@gmail.com"], [SALIK]),
    "Haytham Nagi": _o("1IpdfKk39Ki5iu-SfI2-sU-Az5D0j1rnG", [HAYTHAM], [SALIK]),
    # Maud added "All In One - Aya Al-Khafaji" 12/7
    "Aya Al-Khafaji": _o("1MkMOGxkmIkh7kEMP-iLyb3iwI45yokQB", ["Ayakhafaji02@gmail.com"]),
    "Cody Cannon": _o("1XTbiJiktpcWpbFkRVf25Do1bl-L3Zc8f", ["codycannon1993@gmail.com"],
                      aio="1Emdb7DfQ40Xd262gVDZwAB1LAIi1rPicsr7nYmCnNRk"),   # "All-in-One"
    "Hasan Salame": _o("1JhA2Dr0OV5F6Z2df-4gMWUDbAfevWLZv", ["hsalame1124@gmail.com"],
                       [HAYTHAM, SALIK]),
    "Omar Mohamad": _o("1S8o5mc-dy7vW8n6A3Vjh5ZJchNULFJQk", ["oomohamad98@gmail.com"], [SALIK]),
    # Vincent's folder sits in Rashad's; Maud shared it with him 12/7. The email
    # step still shares the sheet with the "to" address if it can't open it.
    "Vincent Dodson": _o("11FfG8Jn1uf2ise09xhtvc0XRE_l7kCGq", ["vincentrdodsonjr@gmail.com"],
                         [RASHAD]),
    # "All In One - Rashad Reed" (Maud deleted the extra "All In One" 12/7)
    "Rashad Reed": _o("1NC2_zo6suw36afarIr4PfXZI6HC28QiD", [RASHAD],
                      aio="1uaR15Qf_Q1SzA6hStnczkMba2NQmkbvR4VvR-g_3zpw"),
}


def _org(folder, to, cc=(), **kw):
    """Org owner (Maud 12/7 Yes/No sheet): Downline DD, comm sheet + email
    (org Loom, no PNL line), no PNL fill."""
    return _o(folder, to, cc, scope="Downline", pnl=False, org=True, **kw)


#: org owners' addresses: captainship_night_knocks/owners.py where listed, else
#: who their own Drive folder is shared with (Maud 12/7 CC list)
ABEL, ROSHAN, BEN = "abeldraper1@gmail.com", "roshanaminahmad10@gmail.com", "benjaminburden02@gmail.com"
CARLOS, COLTEN_E, JAIRO = "carloshidalgo349@gmail.com", "coltenwrightsc@gmail.com", "jairoruizpmg@gmail.com"
JOSEPH_D, KHALIL, EVELIZ = "josephdelgadosc@gmail.com", "Khalilmmansour@gmail.com", "evelizroca.ssm@gmail.com"
COLTEN = "1NWfDyl54Srg1jXOpqDVxH1rY6RNfoo3X"
OWNERS.update({
    "Abel Draper": _org("1FOOkEuZFButQGxnkd_MNUjmyRquufIev", [ABEL], [ROSHAN, BEN]),
    "Atef Choudhury": _org("1WAN3gQmB0CMWx4nwDY5QbjnDJ0mGw-ZL", ["atefchy98@gmail.com"], [CARLOS]),
    # Colten, Eveliz + Jairo share Colten's folder: Commission Sheets/<name>/ (Maud)
    "Colten Wright": _org(COLTEN, [COLTEN_E], comm_sub="Colten Wright"),
    "Eveliz Wright": _org(COLTEN, [EVELIZ], [COLTEN_E], comm_sub="Eveliz Wright"),
    "Jairo Ruiz": _org(COLTEN, [JAIRO], [COLTEN_E], comm_sub="Jairo Ruiz"),
    "Drew Tepper": _org("1WZ417HIP4ANdPdftWwyNXhoyFf9vGK3H", ["drewtepp2735@gmail.com"],
                        [COLTEN_E, JAIRO]),
    "Frank Matos": _org("1Un6X9JIwWZR7mXEXJekwn54QF4pVrc_t",            # "Frank Matos Office"
                        ["fm.peakmanagementinc@gmail.com"], [COLTEN_E, JAIRO]),
    "George Delgado": _org("1nSzKYAZ-qtvLtmN0d-TpKwR4WjCP-67q", ["georgedelgadod2d@gmail.com"],
                           [COLTEN_E]),
    "Isaiah Revelle": _org("1NiV8HycH_km16EvVAEYekHFWbCock7Qv",         # link from Maud
                           ["isaiah.revelle@gmail.com"]),
    "Jose Velasquez": _org("1V010r5wSFaQHnluGPGaDah4AHbNd6fO_", ["josevelasquezlsm@gmail.com"],
                           [COLTEN_E, JOSEPH_D]),
    "Joseph Delgado": _org("1hM2c4psZTY2Z_mzbnjxhilC1yzjJ5Pcm", [JOSEPH_D], [COLTEN_E]),  # "Joe Delgado"
    "Justin Fermin": _org("1_UB2UObawK_ZbE9qxIA8-s_En8MsXk1S", ["ferminjustin71@gmail.com"],
                          [COLTEN_E, JAIRO]),
    "Karrington Moody": _org("19rn5PeBpRD_hEYuqqHV05O-_NneT8pDa",
                             ["coastalcreativeconcepts@yahoo.com"], [COLTEN_E]),
    "Khalil Mansour": _org("10DhO5iqIe-7vT_8HhXc6EB1W5Yi3Z_ta", [KHALIL], [CARLOS]),
    "Maxamad Aden": _org("1Zmynpp_jTb967N1zGZeamuXmnTbl9YIO",           # "Max Aden"
                         ["maxamed.hersi6292@gmail.com"], [KHALIL, CARLOS]),
    "Roshan Ahmad": _org("1DJWyFP1VrcSIlf4XULahG-t1nmH1ENZl", [ROSHAN], [BEN, CARLOS]),
    # Ryan + Samuel: addresses from Maud 12/7
    "Ryan McSpadden": _org("1sDkvqa5REdKTKGYvYxoZ3VliCwrLfX9e", ["ryanhighline19@gmail.com"],
                           [KHALIL, CARLOS]),
    "Samuel Acay": _org("1zsyczlXLXShMAYFRTwkoQhLG2GsDmm49", ["samuelacay0628@gmail.com"],
                        [COLTEN_E]),
    "Valeria Tristan": _org("108f6lvnXIkY3LUDKy5LqmQo4q256RWuB", ["valeriatristan.amg@gmail.com"],
                            [EVELIZ, COLTEN_E]),
})


def tableau_name(owner):
    return OWNERS.get(owner, {}).get("tableau", owner)


def scope(owner):
    """DD view filter "Downline or Captain": Raf's captainship owners =
    Captain, org owners = Downline (Maud 12/7)."""
    return OWNERS.get(owner, {}).get("scope", "Captain")

#: TWO VERSIONS (Maud 2026-12-07):
#:   Option 1  % from the owner's sales board Leadership Status (as above).
#:   Option 2  same sheet, but NO sales board: everyone starts at FLAT_PCT and
#:             the owner types the real % on the sheet. Their edits flow to the
#:             PNL on every refresh (fill_pnl re-writes the cells it owns).
#: Per owner: OWNERS[owner]["option"]; CLI --option overrides.
#: "scheduled": True -> owner_weekly builds it Tue 11:30 PM + syncs Wed (Lucy 4).
#: "pnl": False -> PNL is only ever a dry run (test owners).
FLAT_PCT = 0.35
FLAT_NOTE = "35% to start — owner to update"

HEADERS = ["Rep Name", "Commission %", "Revenue Brought In", "Total Payout",
           "Level / Rule", "Training or Regular Bonus", "Final Pay"]
#: Option 2 has no Level / Rule column (Maud 12/7): bonus E, Final Pay F.
HEADERS_2 = [h for h in HEADERS if h != "Level / Rule"]


def layout(heads):
    """(C, L) = header -> column number / letter for this payout-tab layout."""
    c = {h: i + 1 for i, h in enumerate(heads)}
    return c, {h: get_column_letter(i) for h, i in c.items()}


def heads_for(option):
    return HEADERS_2 if option == 2 else HEADERS


C, L = layout(HEADERS)
INPUTS = ("Commission %", "Training or Regular Bonus")
TOP = ["Commission %", "Revenue Brought In", "Total Payout"]
#: Rep-tab top rows that only show once they have a value (Maud 12/1). Final
#: Pay shows when Training or Regular Bonus does. refresh() adds / removes them
#: on the live sheet after they're typed on the payout tab.
#: Payout-tab Final Pay column, rep rows (Maud 12/7, like she did on CW 11.29.26).
FINAL_GREEN = PatternFill("solid", fgColor="00FF00")
TOP_IF_SET = ["Training or Regular Bonus"]
#: Orange while a REP row has no % (not TOTAL, not empty / note rows).
ORANGE_RULE = 'AND($A2<>"",$A2<>"TOTAL",$B2="",ISFORMULA($D2))'


def top_rows(rep, vals=None, pct=None, heads=HEADERS):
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
        col = layout(heads)[1][lab]
        rows.append((lab, f'=IFERROR(INDEX({look}${col}:${col},'
                          f'MATCH($B$1,{look}$A:$A,0)),"")'))
    return rows


def _ref(tab):
    return "'" + tab.replace("'", "''") + "'"


def pct_formula(tab):
    """Payout-tab Commission %: whatever is in B2 of the rep's tab."""
    return f'=IF({_ref(tab)}!$B$2="","",{_ref(tab)}!$B$2)'


def pull(owner, work, dd=None):
    """(dd csv, order-log csv) for this owner from Tableau (newest DD week).
    dd = an already-downloaded DD for the owner's scope (owner_weekly pulls
    each scope once and shares it); else this owner's DD is downloaded."""
    from automations.pay_structure.dd_pull import DD_SHEET, DD_VIEW
    from automations.shared.tableau_patchright import (download_crosstab_patchright,
                                                       tableau_session)
    from automations.uploaded import order_log as OL
    work = Path(work)
    if dd is None:
        dd = work / "dd.csv"
        url = (f"{DD_VIEW}?{quote('Downline or Captain')}={quote(scope(owner))}"
               f"&{quote('cl.ICD Owner Name')}={quote(tableau_name(owner))}")
        with tableau_session(headless=True) as page:
            download_crosstab_patchright(url, DD_SHEET, dd, page=page, verbose=False)
    try:        # no Order Log for an owner -> no Pending block on rep tabs (Maud 12/7)
        ol = OL._allreps_filtered_download(tableau_name(owner), work, verbose=False)
    except Exception as e:                      # noqa: BLE001
        print(f"   no Order Log for {owner} ({type(e).__name__}: {str(e)[:120]}) — "
              "rep tabs without the Pending block")
        ol = None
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


def owner_folder(svc, owner, need_board=True):
    """(owner folder id, sales board sheet id). The folder is named exactly as
    the owner; if several are, the one holding a sales board wins.
    need_board=False (Option 2): no board is fine -> (folder, None); with
    several folders, the one holding an All in One wins.
    OWNERS[owner]["folder"] = the folder id, when set (look-alike folders)."""
    fid = OWNERS.get(owner, {}).get("folder")
    if fid:
        boards = [x["id"] for x in _children(svc, fid, f"mimeType='{SHEET_MIME}'")
                  if "sales board" in x["name"].lower()]
        if need_board and len(boards) != 1:
            raise NeedsMaud(f"{owner!r} folder has {len(boards)} sales boards — which one?")
        return fid, (boards[0] if need_board else (boards or None))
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
    if hits and not need_board:          # Option 2: any number of boards is fine
        if len(hits) == 1:
            return hits[0][0], [b["id"] for b in hits[0][1]]
        raise NeedsMaud(f"{len(hits)} Drive folders named {owner!r} have a sales board — which one?")
    if not hits and not need_board:
        aio = [f["id"] for f in folders
               if any("all in one" in _norm(x["name"])
                      for x in _children(svc, f["id"], f"mimeType='{SHEET_MIME}'"))]
        if len(folders) == 1 or len(aio) == 1:
            return (aio or [folders[0]["id"]])[0], None
        raise NeedsMaud(f"{len(folders)} Drive folders named {owner!r} — which one?")
    if not hits:
        raise NeedsMaud(f"{owner!r} folder has no sales board in it — which sheet is "
                        f"{owner}'s sales board? (put it in the folder or send the link)")
    if len(hits) > 1 or len(hits[0][1]) > 1:
        raise NeedsMaud(f"more than one sales board / {owner!r} folder: "
                        f"{[(fid, [b['name'] for b in bs]) for fid, bs in hits]} — which one?")
    return hits[0][0], hits[0][1][0]["id"]


def _subfolder(svc, parent, name, write):
    have = [f for f in _children(svc, parent, f"mimeType='{FOLDER_MIME}'")
            if f["name"].strip().lower() == name.lower()]
    if have:
        return have[0]["id"]
    if not write:
        return None
    return svc.files().create(body={"name": name, "mimeType": FOLDER_MIME,
                                    "parents": [parent]},
                              fields="id", supportsAllDrives=True).execute()["id"]


def comm_folder(svc, parent, write=True, sub=None):
    """<owner folder>/Commission Sheets[/<sub>] — made if missing (write)."""
    cf = _subfolder(svc, parent, COMM_FOLDER, write)
    return _subfolder(svc, cf, sub, write) if (cf and sub) else cf


# --- the sales board ----------------------------------------------------------
def _norm(v):
    return " ".join(str(v or "").replace("\xa0", " ").lower().split())


def read_board(board_id, sunday):
    """{name key: (board name, level, terminated)} from the DD week's tab
    (named by its Monday), then the week before for anyone missing."""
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


def _rule(owner, rep, board, option=1):
    """(pct, Level / Rule text)."""
    cfg = OWNERS.get(owner, {})
    k = P._name_key(rep)
    pct = next((v for n, v in cfg.get("pct", {}).items() if P._name_key(n) == k), None)
    if option == 2:
        return (FLAT_PCT, FLAT_NOTE) if pct is None else (pct, "Set by owner")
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


def build(owner, dd_file, out, order_log=None, board=None, transfers=None, option=1):
    """transfers = the transfer form's values (find_transfer_form) or None.
    Returns (out, status updates for the form)."""
    board = board or {}
    rows = read_crosstab(Path(dd_file))
    h = rows[0]
    ix = {n.strip(): i for i, n in enumerate(h)}
    want = P._name_key(tableau_name(owner))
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
    H = heads_for(option)
    C, L = layout(H)
    wr = wb.create_sheet(P.TAB_PAYOUT)
    P.header(wr, H)
    summary, pcts = [], {}
    for i, name in enumerate(reps + extras, 2):
        x = {k: f"{v}{i}" for k, v in L.items()}
        wr.cell(i, 1, name)
        if name in extras:
            pct, note = None, P.NOTE_EXTRA
        else:
            pct, note = _rule(owner, name, board, option)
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
                    f'=IF(COUNT({x["Total Payout"]},{x["Training or Regular Bonus"]})=0,"",'
                    f'N({x["Total Payout"]})+N({x["Training or Regular Bonus"]}))'
                    ).number_format = P.MONEY
        if "Level / Rule" in C:
            wr.cell(i, C["Level / Rule"], note)
        for hd in ("Training or Regular Bonus",):
            wr.cell(i, C[hd]).number_format = P.MONEY
        rev = sum(d["Total $ to ICD"] for d in edited if d["Rep Full Name"] == name)
        summary.append((name, pct, rev))
    n = len(reps) + len(extras) + 1
    t = n + 1
    wr.cell(t, 1, "TOTAL")
    for hd in ("Revenue Brought In", "Total Payout", "Training or Regular Bonus",
               "Final Pay"):
        c = wr.cell(t, C[hd], f"=SUM({L[hd]}2:{L[hd]}{n})")
        c.number_format = P.MONEY
    wr.auto_filter.ref = f"A1:{L['Final Pay']}{n}"
    wr.freeze_panes = "B2"
    P.widths(wr, [28, 15, 20, 16, 40, 16, 14, 14] if option != 2 else [28, 15, 20, 16, 16, 14, 14])
    note_cell = "J1" if option != 2 else "I1"
    wr[note_cell] = ("Yellow = type in. Total Payout = Revenue Brought In x Commission %. "
                "Final Pay = Total Payout + Training or Regular Bonus. "
                + ("% comes from the sales board's Leadership Status (In Training / Entry Level 35%, "
                   "Level 1-3 40%, Mastermind 70%). " if option != 2 else
                   "Everyone starts at 35% — update each rep's real %. ")
                + "Change a % on the REP'S TAB (yellow box) or here and the other follows. "
                "A bonus typed in Training or Regular Bonus shows on the rep's tab too. "
                "Orange = no % yet. Grey = DD line with no rep (not paid).")
    wr[note_cell].font = Font(italic=True)

    for rep in reps:
        wt = wb.create_sheet(tab_of[rep])
        for a, b in top_rows(rep, pct=pcts.get(rep), heads=H):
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
            # merged so the column auto-fit ignores the long banner (Maud 12/7)
            wt.merge_cells(start_row=wt.max_row, start_column=1,
                           end_row=wt.max_row, end_column=len(P.PENDING_COLS))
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

    wraw = wb.create_sheet(P.OLD_TAB_RAW)  # owner sheets keep plain "Raw"
    P.header(wraw, [x.strip() for x in h])
    for r in raw:
        wraw.append(r)

    style(wb, len(reps) + len(extras) + 2, H, set(extras))
    for rep in reps:                      # the rep tab's % is the input now
        wb[tab_of[rep]]["B2"].fill = P.INPUT_FILL
    P.require_raw(wb, expected_rows=len(raw))
    wb.save(out)

    print(f"{owner}: DD WE {sunday}  raw rows {len(raw)}  reps {len(reps)}  "
          f"no-rep rows {len(extras)}  revenue ${sum(d['Total $ to ICD'] for d in edited):,.2f}")
    for name, pct, rev in summary:
        print(f"   {name:<30} {'' if pct is None else f'{pct:.0%}':>5}  ${rev:>10,.2f}")
    return out, t_ups


def style(wb, total_row, heads=HEADERS, extras=()):
    """Raf's look (navy headers, borders, centered, blue per product) via
    pct_payout.style_workbook, then this sheet's own payout-row colors."""
    wr = wb[P.TAB_PAYOUT]
    P.style_workbook(wb)                 # rep tabs, Edited, Raw, pending
    for r in range(2, total_row + 1):
        name = str(wr.cell(r, 1).value or "")
        fill = (P.LABEL_FILL if name.upper() == "TOTAL" else
                P.EXTRA_FILL if name in extras else None)
        for c in range(1, len(heads) + 1):
            cell = wr.cell(r, c)
            cell.fill = fill or PatternFill(fill_type=None)
            if not fill and heads[c - 1] in INPUTS:
                cell.fill = P.INPUT_FILL
            if heads[c - 1] == "Final Pay":
                cell.font = Font(bold=True)
                if not fill:
                    cell.fill = FINAL_GREEN
            if name.upper() == "TOTAL":
                cell.font = Font(bold=True)
    wr.conditional_formatting = type(wr.conditional_formatting)()   # Raf's pink rule n/a
    # orange while a rep has no % (clears by itself once one is typed)
    from openpyxl.formatting.rule import FormulaRule
    last = get_column_letter(len(heads))
    wr.conditional_formatting.add(
        f"A2:{last}{total_row - 1}",
        FormulaRule(formula=[ORANGE_RULE],
                    fill=P.MISSING_FILL, stopIfTrue=True))


def sheet_name(owner, sunday):
    ini = "".join(w[0] for w in owner.split()).upper()
    return f"{ini} {sunday.month}.{sunday.day}.{sunday:%y}"


def run(owner, dd=None, ol=None, out=None, upload=False, option=None, suffix=""):
    """Pull (unless files given) -> find the owner's folder + sales board ->
    build -> optionally upload to <owner>/Commission Sheets.
    option 1 = % from the sales board, 2 = everyone FLAT_PCT (owner edits)."""
    from automations.commission_sheet.drive_auth import service
    option = option or OWNERS.get(owner, {}).get("option", 1)
    svc = service()
    # Option 1 needs the board (NeedsMaud if none); Option 2 doesn't, but still
    # reads its transfer-form tab when there is one.
    folder, board_id = owner_folder(svc, owner, need_board=(option == 1))
    print(f"   Option {option}: "
          + ("% from the sales board" if option == 1 else f"everyone {FLAT_PCT:.0%}, owner updates"))
    if not dd:
        dd, ol = pull(owner, tempfile.mkdtemp(prefix="owner_pct_"))
    rows = read_crosstab(Path(dd))
    ix = {n.strip(): i for i, n in enumerate(rows[0])}
    sunday = P.dd_sunday(rows[2:], ix)
    board = {}
    if option == 1:
        board, used = read_board(board_id, sunday)
        print(f"   sales board tabs read: {used or 'NONE — every % blank'}")
    form = find_transfer_form(svc, folder, owner, board_id)
    name = sheet_name(owner, sunday) + suffix
    out = Path(out or Path(tempfile.mkdtemp(prefix="owner_pct_")) / f"{name}.xlsx")
    _, t_ups = build(owner, dd, out, ol, board, form[2] if form else None, option)
    if not upload:
        if t_ups:
            print(f"   (not uploading — form Status not written for {len(t_ups)} row(s))")
        return out, None
    cf = comm_folder(svc, folder, sub=OWNERS.get(owner, {}).get("comm_sub"))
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
    fit_columns(open_by_key(made["id"]))
    if form and t_ups:
        n = write_transfer_status(form[1], form[2], t_ups)
        print(f"   transfer form: Status written on {n} row(s)")
    return out, made["id"]


#: Column widths (Maud 12/7): every column fitted to its text. Google's auto-
#: resize ignores the filter button, so a little padding is added; very wide
#: text (the payout tab's how-to note) is capped and wrapped instead.
FIT_PAD, FIT_MAX = 18, 420


def open_by_key(key):
    """Open a sheet with the raffi127 Drive login (it owns the owner comm
    sheets and edits the owners' folders), falling back to the Hub's Sheets
    login. Lucy 4's Sheets login can't see every owner's folder (11 owners
    failed WE 12/6) and only has VIEW access to some (Frank Matos WE 12/13:
    opened fine, then 403 on the first write).

    Turns on fill's every-call 429/5xx retry first. fill only switches it on
    inside its own login (fill._client()), and the raffi127 login here never
    goes through that — so after the open, every read and write had NO retry
    and one "Read requests per minute" 429 failed the owner outright (Hasan
    Salame, WE 12/13: every Wednesday sync from 1 PM to 8 PM, right after the
    raffi127-first change, so his PNL missed the afternoon's % changes)."""
    import gspread
    from automations.recruiting_report import fill
    fill._install_global_retry()
    try:
        from automations.commission_sheet.drive_auth import load_credentials
        return fill.open_by_key(key, client=gspread.authorize(load_credentials()))
    except (PermissionError, gspread.exceptions.APIError) as e:
        if isinstance(e, gspread.exceptions.APIError) and \
                getattr(e.response, "status_code", 0) not in (403, 404):
            raise
        return fill.open_by_key(key)


def fit_columns(sh, titles=None):
    """Auto-fit every column of every tab (or just `titles`) on the live sheet."""
    meta = sh.fetch_sheet_metadata()["sheets"]
    tabs = [m["properties"] for m in meta
            if titles is None or m["properties"]["title"] in titles]
    if not tabs:
        return
    sh.batch_update({"requests": [{"updateDimensionProperties": {     # reset first so
        "range": {"sheetId": t["sheetId"], "dimension": "COLUMNS",      # padding never
                  "startIndex": 0, "endIndex": t["gridProperties"]["columnCount"]},  # stacks up
        "properties": {"pixelSize": 100}, "fields": "pixelSize"}} for t in tabs]
        + [{"autoResizeDimensions": {"dimensions": {
        "sheetId": t["sheetId"], "dimension": "COLUMNS", "startIndex": 0,
        "endIndex": t["gridProperties"]["columnCount"]}}} for t in tabs]})
    ids = {t["sheetId"] for t in tabs}
    got = sh.client.request("get", f"https://sheets.googleapis.com/v4/spreadsheets/{sh.id}",
                            params={"fields": "sheets(properties(sheetId,title),data(columnMetadata(pixelSize)))"}).json()
    note_col = -1                                  # payout tab how-to note (J1 / I1)
    if any(t["title"] == P.TAB_PAYOUT for t in tabs):
        row1 = sh.worksheet(P.TAB_PAYOUT).row_values(1)
        note_col = next((i for i, v in enumerate(row1) if str(v).startswith("Yellow =")), -1)
    reqs = []
    for s_ in got["sheets"]:
        sid = s_["properties"]["sheetId"]
        if sid not in ids:
            continue
        for i, cm in enumerate((s_.get("data") or [{}])[0].get("columnMetadata", [])):
            px = cm.get("pixelSize", 100)
            new = min(px + FIT_PAD, FIT_MAX)
            if s_["properties"].get("title") == P.TAB_PAYOUT and i == note_col:
                new = FIT_MAX                   # the wrapped how-to note in J1
            reqs.append({"updateDimensionProperties": {
                "range": {"sheetId": sid, "dimension": "COLUMNS",
                          "startIndex": i, "endIndex": i + 1},
                "properties": {"pixelSize": new}, "fields": "pixelSize"}})
            if px + FIT_PAD > FIT_MAX and not (i == 0 and s_["properties"].get("title")
                                               not in (P.TAB_PAYOUT,) + tuple(P.NOT_REP_TABS)):
                reqs.append({"repeatCell": {
                    "range": {"sheetId": sid, "startColumnIndex": i, "endColumnIndex": i + 1},
                    "cell": {"userEnteredFormat": {"wrapStrategy": "WRAP"}},
                    "fields": "userEnteredFormat.wrapStrategy"}})
    # rep tabs: Google counts the long Pending banner in col A, so size A
    # from the other text (bold labels ~8 px a character).
    reps = [t for t in tabs if t["title"] not in P.NOT_REP_TABS
            and t["title"] != P.TAB_PAYOUT and t["title"] != TAB_CHECK]
    if reps:
        got = sh.values_batch_get([f"{_ref(t['title'])}!A1:A500" for t in reps])["valueRanges"]
        for t, vr in zip(reps, got):
            col = [str(r[0]) for r in vr.get("values", []) if r and r[0]
                   and not str(r[0]).startswith(P.PENDING_BANNER)]
            px = max([len(x) for x in col] + [8]) * 8 + 24
            reqs = [r for r in reqs if not (
                "updateDimensionProperties" in r
                and r["updateDimensionProperties"]["range"]["sheetId"] == t["sheetId"]
                and r["updateDimensionProperties"]["range"]["startIndex"] == 0)]
            reqs.append({"updateDimensionProperties": {
                "range": {"sheetId": t["sheetId"], "dimension": "COLUMNS",
                          "startIndex": 0, "endIndex": 1},
                "properties": {"pixelSize": px}, "fields": "pixelSize"}})
    if reqs:
        sh.batch_update({"requests": reqs})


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
      * each rep tab's top block gets Training or Regular Bonus / Final Pay
        rows only when they have a value on the payout tab.
    Tabs already right are left alone. Returns the tabs changed."""
    sh = open_by_key(sheet_id)
    pw = sh.worksheet(P.TAB_PAYOUT)
    pv = pw.get_values(value_render_option="UNFORMATTED_VALUE")
    pf = pw.get_values(f"B1:B{len(pv)}", value_render_option="FORMULA")
    H = [str(x).strip() for x in pv[0]][:len(HEADERS)]     # live layout (option 1 or 2)
    H = H[:H.index("Final Pay") + 1] if "Final Pay" in H else HEADERS
    pay, prow = {}, {}
    for i, r in enumerate(pv[1:], 2):
        if r and str(r[0]).strip():
            pay[str(r[0]).strip()] = dict(zip(H, list(r) + [""] * len(H)))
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
        want = top_rows(rep, pay[rep], pct, H)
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
    if changed:                                    # new label rows -> refit those tabs
        fit_columns(sh, set(changed))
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
    ids = board_id if isinstance(board_id, list) else [board_id] if board_id else []
    srcs = [("sales board", b) for b in ids]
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
        c_kind = _hc(head, "splitting of commission")
        kind = _norm(r[c_kind]) if c_kind is not None else ""
        frm = str(r[c_from]).strip() if c_from is not None else ""
        idx = sorted({i for k in customer_keys(cust) for i in by_cust.get(k, [])})
        if not idx:
            continue                                   # not activated this week
        row = [rn, r[c_time], cust, frm, to_raw]
        if kind and "100%" not in kind and ("50%" in kind or "split" in kind):
            checks.append(row + [f"split, not a full transfer ({r[c_kind]}) — set it by hand"])
            continue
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
    if not ups:
        return 0
    from gspread.utils import rowcol_to_a1
    c = _hc(values[0], "status")
    if c is None:                    # form has none yet: add it after the last column
        c = len(values[0])
        ws.update(values=[["Status"]], range_name=rowcol_to_a1(1, c + 1))
    ws.batch_update([{"range": rowcol_to_a1(r, c + 1), "values": [[t]]} for r, t in ups.items()])
    return len(ups)


# --- the owner's All in One PNL ------------------------------------------------
PNL_STATE = Path.home() / ".config" / "recruiting-report" / "owner_pnl_state.json"


def all_in_one(svc, folder, owner):
    aio = OWNERS.get(owner, {}).get("aio")
    if aio:
        return {"id": aio, "name": svc.files().get(fileId=aio, fields="name",
                                                   supportsAllDrives=True).execute()["name"]}
    hits = [x for x in _children(svc, folder, f"mimeType='{SHEET_MIME}'")
            if "all in one" in _norm(x["name"])
            and not _norm(x["name"]).startswith("copy of")]   # version-history backups (Cy 12/16)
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
    else is left and reported. MANUAL CHANGES STAY (Maud 12/9, Kash): a cell
    this job filled that someone CLEARED stays blank, and a rep row this job
    filled that someone DELETED is not added back. PNL_STATE remembers by rep
    name (not row number), so sorting / moving rows doesn't confuse it. write=False only prints the plan. Owners with
    OWNERS[owner]["pnl"] False (test owners, e.g. Cy) are always a dry run."""
    import json
    import re
    from automations.commission_sheet.drive_auth import service
    if write and not OWNERS.get(owner, {}).get("pnl", True) and not aio_id:
        log(f"   PNL: {owner} is set to pnl=False (test owner) — dry run only")
        write = False
    svc = service()
    folder, _board = owner_folder(svc, owner, need_board=False)
    aio = ({"id": aio_id, "name": "(given)"} if aio_id
           else all_in_one(svc, folder, owner))          # aio_id: tests only
    state_path = Path(state_file) if state_file else PNL_STATE
    cs = open_by_key(sheet_id)
    pv = cs.worksheet(P.TAB_PAYOUT).get_values(value_render_option="UNFORMATTED_VALUE")
    title = cs.title                                  # "CW 11.22.26"
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2})\b", title)
    if not m:
        raise RuntimeError(f"can't read the week from the sheet name {title!r}")
    sunday = dt.date(2000 + int(m.group(3)), int(m.group(1)), int(m.group(2)))
    H = [str(x).strip() for x in pv[0]]
    H = H[:H.index("Final Pay") + 1] if "Final Pay" in H else HEADERS
    tabs = {w.title for w in cs.worksheets()}         # no-rep DD lines have no tab
    pay = []
    for r in pv[1:]:
        r = dict(zip(H, list(r) + [""] * len(H)))
        name = str(r["Rep Name"]).strip()
        if name.upper() == "TOTAL":
            break                                  # notes typed below TOTAL aren't reps
        if not name or r.get("Level / Rule") == P.NOTE_EXTRA \
                or P.safe_title(name, set()) not in tabs:
            continue
        rev = r["Revenue Brought In"] if r["Revenue Brought In"] != "" else 0
        paid = r["Final Pay"] if r["Final Pay"] != "" else ""
        pay.append((name, round(float(rev), 2),
                    "" if paid == "" else round(float(paid), 2), str(r.get("Level / Rule", ""))))

    sh = open_by_key(aio["id"])
    tab = OWNERS.get(owner, {}).get("pnl_tab", "PNL {year}").format(year=sunday.year)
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
    mine = state.get(key, {})
    if mine and mine.get("v") != 2:
        # old row-number state (WE 12/6 and before): the PNL was already filled
        # once, so treat this week's commission-sheet values as ours
        mine = {"v": 2, "reps": sorted({P._name_key(n) for n, *_ in pay}),
                "cells": {f"{P._name_key(n)}|{i}": x for n, rv, pd, _r in pay
                          for i, x in enumerate((rv, pd))}}
    mine = mine or {"v": 2, "reps": [], "cells": {}}
    cells, reps = mine["cells"], set(mine["reps"])
    plan, new, kept = [], [], []

    def same(x, y):
        try:
            return round(float(x), 2) == round(float(y), 2)
        except (TypeError, ValueError):
            return str(x if x is not None else "").strip() == str(y if y is not None else "").strip()
    gone = []
    for name, rev, paid, rule in pay:
        nk = P._name_key(name)
        hit = _pnl_match(name, rows)
        if hit is None:
            if nk in reps:                  # we filled it before, someone deleted the row
                gone.append(name)
            else:
                new.append((name, rev, paid, rule))
            continue
        for i, (c, v) in enumerate(((cb, rev), (cb + 1, paid))):
            have = F[hit[0] - 1][c] if c < len(F[hit[0] - 1]) else ""
            ck = f"{nk}|{i}"
            blank = have in ("", None)
            if ck in cells and blank and cells[ck] not in ("", None):
                if v not in ("", None):     # we filled it, someone cleared it
                    kept.append((name, f"{hit[2]} {hit[3]}", V[1][c], "(cleared)", v))
            elif blank or (ck in cells and same(cells[ck], have)):
                if not same(have, v):
                    plan.append((hit[0], c, v, name, f"{hit[2]} {hit[3]}", ck))
            elif not same(have, v):
                kept.append((name, f"{hit[2]} {hit[3]}", V[1][c], V[hit[0] - 1][c], v))
    log(f"   PNL {aio['name']} / {tab} / WE {sunday.month}/{sunday.day}:")
    for r, c, v, name, pn, _k in plan:
        log(f"     write  {pn:<24} {V[1][c]:<10} {v}")
    for name, pn, hd, have, v in kept:
        log(f"     KEPT   {pn:<24} {hd:<10} PNL has {have:>10}  commission sheet {v if v != '' else '(no %)':>8}")
    for name, rev, paid, _r in new:
        log(f"     NEW ROW {name:<23} Brought In {rev}  Got Paid {paid}")
    for name in gone:
        log(f"     LEFT OFF {name:<22} (row was removed by hand — not adding it back)")
    if not write:
        log("   (dry run — nothing written to the PNL)")
        return {"plan": plan, "kept": kept, "new": new}

    if new:
        # 1) empty template rows right under the rep block (A-D blank, this
        #    week's P/L formula there — e.g. the new Hammad / Salik tabs, Maud
        #    12/7): fill the names in. 2) none left: insert rows (below).
        start = (rows[-1][0] + 1) if rows else 3
        blanks = []
        for rn in range(start, len(V) + 1):
            vals = (V[rn - 1] + [""] * 4)[:4]
            pl = str((F[rn - 1] + [""] * (cb + 3))[cb + 2])
            if any(str(x).strip() for x in vals) or not pl.startswith("=SUM("):
                break
            blanks.append(rn)
        while new and blanks:
            name, rev, paid, rule = new.pop(0)
            rn = blanks.pop(0)
            first, *rest = name.split()
            leader = "Y" if re.match(r"(level|mastermind)", rule.lower()) else "N"
            ws.update(values=[["Y", leader, first, " ".join(rest)]], range_name=f"A{rn}:D{rn}",
                      value_input_option="USER_ENTERED")
            log(f"   PNL: {name} put on empty row {rn}")
        if not new:
            mine["reps"] = sorted(reps)
            state[key] = mine
            state_path.parent.mkdir(parents=True, exist_ok=True)
            state_path.write_text(json.dumps(state, indent=1))
            return fill_pnl(owner, sheet_id, write=True, log=log, aio_id=aio_id,
                            state_file=state_file)
        if not rows:
            raise NeedsMaud(f"{aio['name']} / {tab}: no rep rows and no empty rows left "
                            f"for {len(new)} rep(s) — add rows to the PNL")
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
                         for r, c, v, _n, _p, _k in plan], value_input_option="USER_ENTERED")
        for r, c, v, _n, _p, ck in plan:
            cells[ck] = v
            reps.add(ck.split("|")[0])
    mine["reps"] = sorted(reps)
    state[key] = mine
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=1))
    log(f"   PNL: {len(plan)} cell(s) written, {len(new)} new row(s), {len(kept)} left as typed")
    return {"plan": plan, "kept": kept, "new": new}


def sync(owner, sheet_id, write=False, log=print):
    """The repeating pass (Wed-Fri): rep tabs + % first, then the PNL, so
    whatever the owner changed on the sheet (Option 2: their %s) lands on
    their All in One PNL."""
    refresh(sheet_id, log=log)
    if OWNERS.get(owner, {}).get("org"):          # org owners: no PNL (Maud 12/7)
        return
    try:
        fill_pnl(owner, sheet_id, write=write, log=log)
    except NeedsMaud as e:
        log(f"   PNL skipped — ask Maud: {e}")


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
    ap.add_argument("--option", type=int, choices=(1, 2),
                    help="1 = %% from the sales board, 2 = everyone 35%% (owner edits)")
    ap.add_argument("--suffix", default="", help='added to the sheet name, e.g. " - Option 2"')
    a = ap.parse_args(argv)
    if a.refresh:                      # rep tabs, then the PNL (dry run unless --write)
        sync(a.owner, a.refresh, write=a.write)
        return 0
    if a.pnl:
        try:
            fill_pnl(a.owner, a.pnl, write=a.write)
        except NeedsMaud as e:
            print(f"STOPPED — ask Maud: {e}")
            return 2
        return 0
    try:
        out, _ = run(a.owner, a.dd_file, a.order_log_file, a.out, a.upload,
                     option=a.option, suffix=a.suffix)
    except NeedsMaud as e:
        print(f"STOPPED — ask Maud: {e}")
        return 2
    print(f"-> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
