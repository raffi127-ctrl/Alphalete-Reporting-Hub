"""Raf admin pay workbook -> 'Raf Admin Pay - Current Admins.xlsx' (Maud, 2026-11-23..30).

Input: one TSV per Apex account (pull.py writes the same shape: #ACCT, #PER, #ROSTER,
#HDR, #ROWS), every pay period, each row carrying Apex's EmployeeStatusID.
Layout = Maud's: 9-col detail tab, Totals by Admin (avg weekly paycheck per year),
Week over Week (admins as rows with grouped details, week endings as columns under a
monthly avg/wk column), Weekly Totals, Notes, then a tab per current admin.
Pure openpyxl -- no payroll is printed. Called by run.py.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter


RENAME = {"Ian Rodriguez": "Alisson Rodriguez"}           # Maud, 2026-11-23
SHORT = {"Alphalete Marketing Inc. (Admins)": "Alphalete Marketing (Admins)",
         "Alphalete Marketing Inc. (OS)": "Alphalete Marketing (OS)",
         "Alphalete Marketing Inc.": "Alphalete Marketing Inc."}
ACCT_ORDER = ["Alphalete Marketing (Admins)", "Alphalete Marketing (OS)", "Alphalete Marketing Inc."]

NAVY = "1F3864"
HEAD_FILL = PatternFill("solid", fgColor=NAVY)
HEAD_FONT = Font(bold=True, color="FFFFFF")
SUB_FILL = PatternFill("solid", fgColor="D9E1F2")
BAND = PatternFill("solid", fgColor="F2F5FA")
TOTAL_FILL = PatternFill("solid", fgColor="D9E1F2")
THIN = Side(style="thin", color="BFBFBF")
MONEY = '\\$#,##0.00;[Red]\\-\\$#,##0.00;"-"'
DATE = "m/d/yyyy"


def num(s):
    s = (s or "").strip()
    return float(s) if s else 0.0


def read(path: Path):
    acct, rows, hdr, sec = None, [], None, None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#ACCT"):
            acct = line.split("\t", 1)[1].strip()
        elif line.startswith("#HDR"):
            hdr = line.split("\t")[1:]
        elif line.startswith("#"):
            sec = line.split()[0]
        elif line.strip() and sec == "#ROWS":
            c = line.split("\t")
            rows.append(dict(zip(hdr, c + [""] * (len(hdr) - len(c)))))
    return SHORT.get(acct, acct), rows


def head(ws, row, labels, col=1):
    for j, h in enumerate(labels, col):
        c = ws.cell(row, j, h)
        c.fill, c.font = HEAD_FILL, HEAD_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def fmt(c, kind, band=False):
    if kind == "date":
        c.number_format = DATE
        c.alignment = Alignment(horizontal="center")
    elif kind == "money":
        c.number_format = MONEY
    if band:
        c.fill = BAND


def safe_title(name, used):
    t = "".join(ch for ch in name if ch not in '[]:*?/\\')[:31]
    base, i = t, 2
    while t in used:
        t = f"{base[:28]} {i}"; i += 1
    used.add(t)
    return t


DRAW = re.compile(r"(?:\$\s*)?(\d[\d,]*(?:\.\d+)?)\s*n?owner['’]?s?['’]?\s*(?:draw|pay)\b", re.I)
DRAW_WORD = re.compile(r"owner['’]?s?['’]?\s*(?:draw|pay)\b", re.I)


def owner_draw(note: str, npa: float):
    """How much of the owner's net pay addition was his draw, from the Apex note
    ("$4,000 Owner's Draw, $1,740 Road Trip" -> 4000). The amount comes BEFORE the words.
    A note that only says "Owner's Draw" = the whole addition. Other notes (road trip,
    upset customer...) = 0. None = can't tell: no note at all, the draw's amount is
    missing next to other amounts, or it is more than the addition."""
    note = " ".join(str(note or "").split())
    if not npa:
        return 0.0
    if not note:
        return None
    hits = [float(x.replace(",", "")) for x in DRAW.findall(note)]
    if hits:
        return sum(hits) if sum(hits) <= npa + 0.01 else None
    if not DRAW_WORD.search(note):
        return 0.0
    return None if re.search(r"\d", note) else npa


def build(files, out: Path, last_we: dt.date, pulled_on: dt.date, log=print,
          adjust=None, notes_extra=(), bonuses=None, manual=None) -> dict:
    """Write the workbook to `out`. Returns counts (no names, no pay).
    adjust(data) -> data: Maud's fixes + loan add-backs (extras.py), run on the
    parsed lines before anything is added up. notes_extra: lines for Notes.
    bonuses: the private settings' "bonuses" block (who is on the Bonuses tab and where
    each one's bonus comes from); manual: {name: {week_ending: amount}} typed on the
    Bonuses tab last time (read back from Drive by run.py so a rebuild keeps them)."""
    LAST_WE = last_we
    data, status, unclear = [], defaultdict(set), []
    for f in files:
        acct, rows = read(f)
        for r in rows:
            we = dt.date.fromisoformat(r["End"])
            if we > LAST_WE:
                continue
            raw = f"{r['First'].strip()} {r['Last'].strip()}".strip()
            name = RENAME.get(raw, raw)
            if "owner" in (r.get("Department") or "").lower():
                name += " (Owner)"       # Raf's own pay, apart from his admin line (Maud 12/07)
            status[name].add(r.get("EmployeeStatusID", ""))
            g, a, d = num(r.get("GrossPay")), num(r.get("NetPayAddition")), num(r.get("NetPayDeduction"))
            note = " ".join(str(r.get("Comments") or "").split())
            if name.endswith("(Owner)"):
                # Maud 12/11: his pay = salary + owner's draw; the rest of the addition is money
                # paid back to him (road trips, upset customers, office material), not pay
                draw = owner_draw(note, a)
                if draw is None:
                    unclear.append((we, a))
                a = draw or 0.0
                if not (g or a or d):
                    continue             # a week with only paybacks is not a paid week
            data.append({"we": we, "acct": acct, "name": name, "salary": num(r.get("Salary")),
                         "bonus": num(r.get("CommissionBonus")), "gross": g, "add": a, "ded": d,
                         "net": g + a - d,
                         # Apex's own notes on the line — e.g. how much of Raf's net pay addition was
                         # owner's draw (the Friday Hidalgo fill reads it, Maud 2026-12-11)
                         "note": note})
    for we, a in unclear:
        log(f"CHECK owner's draw WE {we:%m/%d/%Y}: the Apex note doesn't say how much was draw -- counted as $0")
    if adjust:
        data = adjust(data)
    order = ACCT_ORDER + sorted({d["acct"] for d in data} - set(ACCT_ORDER))
    acct_ix = order.index
    active = {n for n, s in status.items() if "Active" in s}
    gone = sorted(set(status) - active)
    rows = [d for d in data if d["name"] in active]
    rows.sort(key=lambda d: (d["we"], acct_ix(d["acct"]), d["name"]), reverse=True)
    log(f"current admins: {len(active)}  left out (Terminated everywhere): {len(gone)}")

    # per admin, one line per week ending (an admin paid from 2 accounts in one week = 1 line)
    weekly = defaultdict(lambda: defaultdict(lambda: {"accts": [], "salary": 0, "bonus": 0, "gross": 0,
                                                      "add": 0, "ded": 0}))
    for d in rows:
        w = weekly[d["name"]][d["we"]]
        if d["acct"] not in w["accts"]:
            w["accts"].append(d["acct"])
        for k in ("salary", "bonus", "gross", "add", "ded"):
            w[k] += d[k]
    total = {n: sum(d["net"] for d in rows if d["name"] == n) for n in active}
    # Maud 12/10: Totals by Admin + Week over Week rows run high -> low by the newest week's pay
    # (ties / not paid that week fall back to all-time total)
    newest = max(d["we"] for d in rows)
    this_wk = defaultdict(float)
    for d in rows:
        if d["we"] == newest:
            this_wk[d["name"]] += d["net"]
    by_week = lambda n: (-round(this_wk[n], 2), -total[n])  # noqa: E731
    people = sorted(active, key=lambda n: min(weekly[n]))           # longest-serving first
    years = sorted({d["we"].year for d in rows})

    wb = Workbook()
    # ---------------- Tab 1: Admin Pay by Week (Maud's 9 columns)
    ws = wb.active
    ws.title = "Admin Pay by Week"
    cols = ["Week Ending", "Apex Account", "Admin", "Salary", "Bonus", "Gross Pay",
            "Net Pay Addition", "Net Pay Deduction", "Total Paid", "Apex Notes"]
    head(ws, 1, cols)
    for j, w in enumerate([13, 28, 24, 12, 12, 13, 15, 15, 13, 50], 1):
        ws.column_dimensions[get_column_letter(j)].width = w
    for i, d in enumerate(rows, 2):
        vals = [d["we"], d["acct"], d["name"], d["salary"], d["bonus"] or None, d["gross"],
                d["add"] or None, d["ded"] or None, f"=F{i}+G{i}-H{i}", d.get("note") or None]
        for j, v in enumerate(vals, 1):
            c = ws.cell(i, j, v)
            fmt(c, "date" if j == 1 else "money" if 4 <= j <= 9 else "", i % 2 == 0)
        ws.cell(i, 9).font = Font(bold=True)
    last = len(rows) + 1
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = f"A1:J{last}"
    ws.row_dimensions[1].height = 30
    D = "'Admin Pay by Week'!"
    R = lambda col: f"{D}${col}$2:${col}${last}"  # noqa: E731

    # ---------------- per-admin tabs (built first so Totals can point at them)
    used = {"Admin Pay by Week", "Totals by Admin", "Weekly Totals", "Notes", "Bonuses", "Week over Week"}
    tabs = {}
    for n in people:
        t = safe_title(n, used)
        tabs[n] = t
        a = wb.create_sheet(t)
        weeks = sorted(weekly[n], reverse=True)
        accts = sorted({x for w in weekly[n].values() for x in w["accts"]}, key=acct_ix)
        a.cell(1, 1, n).font = Font(bold=True, size=14, color=NAVY)
        a.cell(2, 1, f"Started WE {min(weeks):%m/%d/%Y}  ·  Last paid WE {max(weeks):%m/%d/%Y}  ·  "
                     f"Apex: {', '.join(accts)}  ·  Status: Active").font = Font(italic=True, color="595959")
        my_years = sorted({w.year for w in weeks})
        top = 4
        # Maud 11/30: no Apex Account / Net Pay Addition on the personal tabs. Total Paid still
        # INCLUDES net pay additions -- it is pulled from 'Admin Pay by Week' for this name + week.
        head(a, top, ["Year", "Weeks Paid", "Total Paid", "Avg Weekly Paycheck", "Salary", "Bonus",
                      "Net Pay Ded."])
        d0 = top + len(my_years) + 4            # detail header row
        f1, fN = d0 + 1, d0 + len(weeks)
        rg = lambda col: f"${col}${f1}:${col}${fN}"  # noqa: E731
        for k, y in enumerate(my_years):
            r = top + 1 + k
            cond = f'{rg("A")},">="&DATE({y},1,1),{rg("A")},"<="&DATE({y},12,31)'
            a.cell(r, 1, y).alignment = Alignment(horizontal="center")
            a.cell(r, 2, f"=COUNTIFS({cond})")
            a.cell(r, 3, f"=SUMIFS({rg('F')},{cond})")
            a.cell(r, 4, f"=IFERROR(C{r}/B{r},0)")
            for j, col in zip(range(5, 8), "BCE"):
                a.cell(r, j, f"=SUMIFS({rg(col)},{cond})")
            for j in range(3, 8):
                fmt(a.cell(r, j), "money", k % 2 == 1)
            a.cell(r, 4).font = Font(bold=True)
        rt = top + 1 + len(my_years)
        a.cell(rt, 1, "All time").font = Font(bold=True)
        a.cell(rt, 2, f"=SUM(B{top + 1}:B{rt - 1})")
        a.cell(rt, 3, f"=SUM(C{top + 1}:C{rt - 1})")
        a.cell(rt, 4, f"=IFERROR(C{rt}/B{rt},0)")
        for j, L in zip(range(5, 8), "EFG"):
            a.cell(rt, j, f"=SUM({L}{top + 1}:{L}{rt - 1})")
        for j in range(1, 8):
            c = a.cell(rt, j)
            c.fill, c.border = TOTAL_FILL, Border(top=THIN)
            c.font = Font(bold=True)
            if j >= 3:
                c.number_format = MONEY
        a.cell(d0 - 1, 1, "Weekly detail (newest first). Total Paid includes net pay additions.").font = Font(bold=True, color=NAVY)
        head(a, d0, ["Week Ending", "Salary", "Bonus", "Gross Pay", "Net Pay Deduction", "Total Paid"])
        for i, we in enumerate(weeks, f1):
            w = weekly[n][we]
            vals = [we, w["salary"], w["bonus"] or None, w["gross"], w["ded"] or None,
                    f'=SUMIFS({R("I")},{R("C")},$A$1,{R("A")},$A{i})']
            for j, v in enumerate(vals, 1):
                c = a.cell(i, j, v)
                fmt(c, "date" if j == 1 else "money", (i - f1) % 2 == 1)
            a.cell(i, 6).font = Font(bold=True)
        for j, wdt in enumerate([13, 12, 12, 20, 15, 13, 13], 1):
            a.column_dimensions[get_column_letter(j)].width = wdt
        a.freeze_panes = a.cell(d0 + 1, 1).coordinate
        a.auto_filter.ref = f"A{d0}:F{fN}"
        tabs[n] = (t, f1, fN)

    # ---------------- Tab 2: Totals by Admin
    s = wb.create_sheet("Totals by Admin", 1)
    s.cell(1, 1, "Current admins: total paid and average weekly paycheck per year "
                 "(Gross + Net Pay Addition − Net Pay Deduction)").font = Font(bold=True, size=12, color=NAVY)
    s.cell(2, 1, f"From each admin's first week in Apex through WE {LAST_WE:%m/%d/%Y}. Avg weekly paycheck = "
                 "that year's total ÷ weeks they were paid that year. Sorted by WE "
                 f"{max(d['we'] for d in rows):%m/%d} pay, highest first. Click an admin's name for their tab."
           ).font = Font(italic=True, color="595959")
    fixed = ["Admin", "Apex Account(s)", "Start (first week)", "Last Week", "Weeks Paid"]
    ny = len(years)
    tail = ["Salary", "Bonus", "Net Pay Add.", "Net Pay Ded.", "All-Time Total"]
    c_tot, c_avg, c_tail = 6, 6 + ny, 6 + 2 * ny
    # group header row 4, column header row 5
    s.merge_cells(start_row=4, start_column=c_tot, end_row=4, end_column=c_avg - 1)
    s.merge_cells(start_row=4, start_column=c_avg, end_row=4, end_column=c_tail - 1)
    head(s, 4, ["Total Paid by Year"], c_tot)
    head(s, 4, ["Avg Weekly Paycheck by Year"], c_avg)
    for j in range(c_tot, c_tail):
        s.cell(4, j).fill = HEAD_FILL
    head(s, 5, fixed + [str(y) for y in years] + [str(y) for y in years] + tail)
    for j in range(c_avg, c_tail):
        s.cell(5, j).fill = PatternFill("solid", fgColor="2E75B6")
    r = 6
    for n in sorted(people, key=by_week):
        t, f1, fN = tabs[n]
        T = f"'{t}'!"
        rg = lambda col: f"{T}${col}${f1}:${col}${fN}"  # noqa: E731
        accts = sorted({x for w in weekly[n].values() for x in w["accts"]}, key=acct_ix)
        c = s.cell(r, 1, n)
        c.hyperlink = f"#'{t}'!A1"
        c.font = Font(color="0563C1", underline="single")
        s.cell(r, 2, ", ".join(a.replace("Alphalete Marketing ", "") for a in accts))
        s.cell(r, 3, min(weekly[n])).number_format = DATE
        s.cell(r, 4, max(weekly[n])).number_format = DATE
        s.cell(r, 5, f"=COUNT({rg('A')})")
        for k, y in enumerate(years):
            cond = f'{rg("A")},">="&DATE({y},1,1),{rg("A")},"<="&DATE({y},12,31)'
            s.cell(r, c_tot + k, f"=SUMIFS({rg('F')},{cond})").number_format = MONEY
            cc = s.cell(r, c_avg + k, f"=IFERROR(SUMIFS({rg('F')},{cond})/COUNTIFS({cond}),0)")
            cc.number_format = MONEY
        for k, col in enumerate("DEGHI"):     # salary, bonus, NPA, NPD, total -- from tab 1
            s.cell(r, c_tail + k, f'=SUMIFS({R(col)},{R("C")},$A{r})').number_format = MONEY
        s.cell(r, c_tail + 4).font = Font(bold=True)
        if r % 2 == 1:
            for j in range(2, c_tail + 5):
                s.cell(r, j).fill = BAND
        r += 1
    s.cell(r, 1, "TOTAL").font = Font(bold=True)
    for j in range(5, c_tail + 5):
        if c_avg <= j < c_tail:
            continue                                   # averages don't add up
        L = get_column_letter(j)
        c = s.cell(r, j, f"=SUM({L}6:{L}{r - 1})")
        c.number_format = "0" if j == 5 else MONEY
        c.font = Font(bold=True)
    for j in range(1, c_tail + 5):
        s.cell(r, j).fill = TOTAL_FILL
        s.cell(r, j).border = Border(top=THIN)
    for j, w in enumerate([24, 22, 12, 11, 9] + [12] * (2 * ny) + [13, 12, 13, 13, 14], 1):
        s.column_dimensions[get_column_letter(j)].width = w
    s.row_dimensions[5].height = 30
    s.freeze_panes = "B6"

    # ---------------- Tab 3: Weekly Totals
    w3 = wb.create_sheet("Weekly Totals", 2)
    accts = [a for a in order if any(d["acct"] == a for d in rows)]
    head(w3, 1, ["Week Ending"] + accts + ["TOTALS"])
    for j in range(1, len(accts) + 3):
        w3.column_dimensions[get_column_letter(j)].width = 15 if j == 1 else 22
    for i, wk in enumerate(sorted({d["we"] for d in rows}, reverse=True), 2):
        w3.cell(i, 1, wk).number_format = DATE
        for j, a in enumerate(accts, 2):
            w3.cell(i, j, f'=SUMIFS({R("I")},{R("A")},$A{i},{R("B")},"{a}")').number_format = MONEY
        c = w3.cell(i, len(accts) + 2, f"=SUM(B{i}:{get_column_letter(len(accts) + 1)}{i})")
        c.number_format, c.font = MONEY, Font(bold=True)
    w3.freeze_panes = "B2"
    w3.row_dimensions[1].height = 30

    # ---------------- Week over Week (Maud 11/30, flipped): rows = admins (Total row, with the
    # detail rows grouped underneath), columns = week endings grouped under a month column that
    # shows the average weekly paycheck for that month (weeks paid only). Newest first.
    from openpyxl.worksheet.properties import Outline
    wk = wb.create_sheet("Week over Week", 2)
    wk.sheet_properties.outlinePr = Outline(summaryBelow=False, summaryRight=False)
    order = sorted(people, key=by_week)
    DET = [("Salary", "D"), ("Bonus", "E"), ("Gross Pay", "F"), ("Net Pay Add.", "G"), ("Net Pay Ded.", "H")]
    wk.cell(1, 1, "Week over Week — total paid per admin").font = Font(bold=True, size=12, color=NAVY)
    wk.cell(2, 1, "Click + next to a name to see salary / bonus / gross / additions / deductions. "
                  "Shaded columns = average weekly paycheck that month (weeks paid only); "
                  "click − above a month to fold its weeks away. Sorted by the newest week, highest first.").font = Font(italic=True, color="595959")
    HR = 4                                   # header row: month label or week-ending date
    head(wk, HR, ["Admin"])
    wk.column_dimensions["A"].width = 22
    weeks_all = sorted({d["we"] for d in rows}, reverse=True)
    months = []
    for we in weeks_all:
        key = (we.year, we.month)
        if not months or months[-1][0] != key:
            months.append((key, []))
        months[-1][1].append(we)
    MON_FILL = PatternFill("solid", fgColor="DDEBF7")
    MON_HEAD = PatternFill("solid", fgColor="2E75B6")
    # row layout
    prow = {}
    r = HR + 1
    for n in order:
        prow[n] = r
        c = wk.cell(r, 1, n)
        c.font = Font(bold=True)
        c.border = Border(top=THIN)
        for k, (lbl, _) in enumerate(DET, 1):
            wk.cell(r + k, 1, "   " + lbl).font = Font(color="595959")
        wk.row_dimensions.group(r + 1, r + len(DET), hidden=True, outline_level=1)
        r += len(DET) + 1
    allr = r
    wk.cell(allr, 1, "All Admins").font = Font(bold=True)
    # columns
    col = 2
    for (y, m), wks in months:
        mc = col
        c1, cN = mc + 1, mc + len(wks)
        hc = wk.cell(HR, mc, f"{dt.date(y, m, 1):%b %Y}\navg/wk")
        hc.fill, hc.font = MON_HEAD, HEAD_FONT
        hc.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        wk.column_dimensions[get_column_letter(mc)].width = 12
        for j, we in enumerate(wks, c1):
            h = wk.cell(HR, j, we)
            h.fill, h.font, h.number_format = HEAD_FILL, HEAD_FONT, DATE
            h.alignment = Alignment(horizontal="center", vertical="center")
            wk.column_dimensions[get_column_letter(j)].width = 11
            L = get_column_letter(j)
            for n in order:
                pr = prow[n]
                c = wk.cell(pr, j, f'=SUMIFS({R("I")},{R("C")},"{n}",{R("A")},{L}${HR})')
                c.number_format, c.font = MONEY, Font(bold=True)
                for k, (_, src) in enumerate(DET, 1):
                    wk.cell(pr + k, j, f'=SUMIFS({R(src)},{R("C")},"{n}",{R("A")},{L}${HR})').number_format = MONEY
            c = wk.cell(allr, j, f'=SUMIFS({R("I")},{R("A")},{L}${HR})')
            c.number_format, c.font = MONEY, Font(bold=True)
        A1, AN = get_column_letter(c1), get_column_letter(cN)
        M = get_column_letter(mc)
        for n in order:
            pr = prow[n]
            for k in range(0, len(DET) + 1):
                wk.cell(pr + k, mc, f'=IFERROR(SUM({A1}{pr + k}:{AN}{pr + k})/COUNTIF(${A1}${pr}:${AN}${pr},"<>0"),0)')
        wk.cell(allr, mc, f'=IFERROR(SUM({A1}{allr}:{AN}{allr})/COUNTIF({A1}{allr}:{AN}{allr},"<>0"),0)')
        for rr in range(HR + 1, allr + 1):
            c = wk.cell(rr, mc)
            c.fill, c.number_format = MON_FILL, MONEY
            c.font = Font(bold=True, color=NAVY)
        wk.column_dimensions.group(A1, AN, hidden=False, outline_level=1)
        col = cN + 1
    lastc = col - 1
    for j in range(1, lastc + 1):
        wk.cell(allr, j).fill = TOTAL_FILL
        wk.cell(allr, j).border = Border(top=THIN)
        for n in order:
            wk.cell(prow[n], j).border = Border(top=THIN)
    wk.row_dimensions[HR].height = 32
    wk.freeze_panes = wk.cell(HR + 1, 2).coordinate

    bonus_amt = {}
    if bonuses:
        bonus_amt = bonus_tab(wb, data, bonuses, manual or {}, LAST_WE)

    # ---------------- Notes
    nt = wb.create_sheet("Notes", 5 if bonuses else 4)
    notes = [
        "Source: Apex (apex.herbjoyent.com) → Payroll → Payroll Entry, Office Admins section only (no owner, no sales reps).",
        f"Updated {pulled_on:%m/%d/%Y} by Lucy (every Thursday) from Raf's Apex accounts Alphalete Marketing Inc. (Admins) and (OS). "
        "Alphalete Marketing Inc. history (no current admins paid there since Oct 2026) is from the 11/23/2026 pull.",
        f"Covers each admin's full history in Apex (Apex goes back to 8/2019) through WE {LAST_WE:%m/%d/%Y}, "
        "the newest pay week with admin pay entered in Apex (it may still change until Apex marks it complete; next Thursday's update picks that up).",
        "CURRENT ADMINS ONLY: anyone Apex shows as Terminated in every account is left out "
        f"({len(gone)} people). Weekly Totals therefore = current admins only.",
        "Week Ending = the Sunday the Apex pay period ends (periods run Mon–Sun).",
        "Rows are only weeks where the admin had gross pay, a net pay addition or a net pay deduction.",
        "Total Paid = Gross Pay + Net Pay Addition − Net Pay Deduction.",
        "Week over Week tab: one Total row per admin (+ to expand details), week endings across, newest first; shaded columns = that month's average weekly paycheck (weeks paid only).",
        "Avg Weekly Paycheck = that year's Total Paid ÷ number of weeks the admin was paid that year.",
        "On each admin's tab, a week paid from two Apex accounts shows as one line (amounts added together).",
        "'Ian Rodriguez' in Apex is shown as 'Alisson Rodriguez'.",
        "'(Owner)' after a name = that person's own pay from the Owner section of the Apex account, kept apart from their admin pay.",
        "Owner pay = Salary + Owner's Draw only. The Apex note says how much of the week's net pay addition was draw; the rest "
        "(road trips, upset customers, office material...) is money paid back, so it is left out and the Net Pay Addition "
        "column shows the draw, not Apex's full number. The full note is in the Apex Notes column.",
    ] + [f"CHECK: owner's draw for WE {we:%m/%d/%Y} is counted as $0 -- Apex has a ${a:,.2f} net pay addition but its note "
         "doesn't say how much was draw." for we, a in unclear] + list(notes_extra)
    for i, t in enumerate(notes, 1):
        nt.cell(i, 1, t)
    nt.column_dimensions["A"].width = 130

    if bonuses:
        nt.cell(len(notes) + 1, 1, "Bonuses tab: " + "; ".join(
            f"{p['name']} = {SRC_LABEL[p['from']]}" + (f" ('{p['tab']}' tab, each month's amount on the "
                                                       "first week ending in that month)" if p['from'] == 'monthly' else "")
            for p in bonuses["people"])
            + ". Typed amounts are kept when Lucy rebuilds the workbook each Thursday.")
    grid(wb)
    wb.save(out)
    return {"admins": len(active), "left_out": len(gone), "rows": len(rows),
            "weeks": len({d["we"] for d in rows}), "bonus": bonus_amt}


# ---------------- Bonuses (Maud's Loom 2026-12-07): one row per person, week endings across
# (newest first) under a shaded month-total column, like Week over Week. Values, not formulas,
# except the month totals / All row. A "typed" person's row is whatever was typed there.
MONEY0 = '\\$#,##0.00;[Red]\\-\\$#,##0.00;\\$0.00'      # like MONEY, but 0 shows as $0.00
SRC_LABEL = {"bonus": "Apex Bonus", "add": "Apex Net Pay Addition", "manual": "typed by hand",
             "monthly": "Monthly bonus sheet"}


def bonus_weeks(data, cfg, manual, last_we):
    since = dt.date.fromisoformat(cfg.get("since", "2025-01-05"))
    weeks, we = [], last_we
    while we >= since:
        weeks.append(we)
        we -= dt.timedelta(days=7)
    extra = {w for m in manual.values() for w in m if w > last_we}   # typed ahead of Apex: keep
    return sorted(set(weeks) | extra, reverse=True)


def bonus_amounts(data, cfg, manual):
    """{name: {week_ending: amount}} for everyone on the tab."""
    out = {}
    for p in cfg["people"]:
        n, src = p["name"], p["from"]
        if src in ("manual", "monthly"):     # monthly: run.py puts the sheet's numbers in `manual`
            out[n] = dict(manual.get(n, {}))
            continue
        got = defaultdict(float)
        for d in data:
            if d["name"] == n:
                got[d["we"]] += d[src]
        out[n] = {w: v for w, v in got.items() if abs(v) > 0.004}
    return out


def bonus_tab(wb, data, cfg, manual, last_we):
    bt = wb.create_sheet("Bonuses", 2)
    from openpyxl.worksheet.properties import Outline
    # each month's +/- sits on its own total column (left), like Week over Week (Maud 12/07)
    bt.sheet_properties.outlinePr = Outline(summaryBelow=False, summaryRight=False)
    amt = bonus_amounts(data, cfg, manual)
    weeks = bonus_weeks(data, cfg, manual, last_we)
    # Maud 12/10: rows high -> low by the newest week's bonus (ties: year-to-date, then settings order)
    newest = max((w for w in weeks if w <= last_we), default=last_we)
    ytd = {p["name"]: sum(v for w, v in amt[p["name"]].items() if w.year == newest.year) for p in cfg["people"]}
    cfg = dict(cfg, people=sorted(cfg["people"], key=lambda p: (-round(amt[p["name"]].get(newest) or 0, 2),
                                                                 -ytd[p["name"]])))
    names = [p["name"] for p in cfg["people"]]
    HR = 4
    bt.cell(1, 1, "Bonuses — per week").font = Font(bold=True, size=12, color=NAVY)
    bt.cell(2, 1, "First columns = each year's total (YTD for this year) and this year's weekly average "
                  "(YTD ÷ weeks so far, $0 weeks included). "
                  "Shaded columns = that month's total; click − above a month to fold its weeks away. "
                  "Sorted by the newest week's bonus, highest first."
            ).font = Font(italic=True, color="595959")
    head(bt, HR, ["Person", "Comes from"])
    bt.column_dimensions["A"].width = 22
    bt.column_dimensions["B"].width = 20
    bt.column_dimensions["B"].hidden = True   # "Comes from" -- Maud 12/07: hide it (still there to unhide)
    for i, p in enumerate(cfg["people"], HR + 1):
        bt.cell(i, 1, p["name"]).font = Font(bold=True)
        c = bt.cell(i, 2, SRC_LABEL[p["from"]])
        c.font = Font(italic=True, color="595959")
    allr = HR + 1 + len(names)
    bt.cell(allr, 1, "All").font = Font(bold=True)
    months = []
    for we in weeks:
        if not months or months[-1][0] != (we.year, we.month):
            months.append(((we.year, we.month), []))
        months[-1][1].append(we)
    MON_FILL = PatternFill("solid", fgColor="DDEBF7")
    MON_HEAD = PatternFill("solid", fgColor="2E75B6")
    TYPED = PatternFill("solid", fgColor="FFF2CC")
    YEAR_FILL = PatternFill("solid", fgColor="BDD7EE")
    AVG_FILL = PatternFill("solid", fgColor="E7E6E6")
    years = sorted({y for (y, _), _ in months}, reverse=True)
    this_year = dt.date.today().year
    avg_col = this_year in years          # Maud 12/07: "Weekly Avg 2026" right after the YTD column
    col = 3 + len(years) + (1 if avg_col else 0)   # year totals (+ the avg) right after "Comes from"
    year_cols = {y: [] for y in years}
    for (y, m), wks in months:
        mc, c1, cN = col, col + 1, col + len(wks)
        year_cols[y].append(get_column_letter(mc))
        hc = bt.cell(HR, mc, f"{dt.date(y, m, 1):%b %Y}\ntotal")
        hc.fill, hc.font = MON_HEAD, HEAD_FONT
        hc.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        bt.column_dimensions[get_column_letter(mc)].width = 12
        for j, we in enumerate(wks, c1):
            h = bt.cell(HR, j, we)
            h.fill, h.font, h.number_format = HEAD_FILL, HEAD_FONT, DATE
            h.alignment = Alignment(horizontal="center", vertical="center")
            bt.column_dimensions[get_column_letter(j)].width = 11
            L = get_column_letter(j)
            for i, p in enumerate(cfg["people"], HR + 1):
                v = amt[p["name"]].get(we)
                c = bt.cell(i, j, round(v, 2) if v else 0)      # Maud 12/07: $0, not blank, when no bonus
                c.number_format = MONEY0
                if p["from"] == "manual":
                    c.fill = TYPED
            c = bt.cell(allr, j, f"=SUM({L}{HR + 1}:{L}{allr - 1})")
            c.number_format, c.font = MONEY0, Font(bold=True)
        A1, AN = get_column_letter(c1), get_column_letter(cN)
        for i in range(HR + 1, allr + 1):
            c = bt.cell(i, mc, f"=SUM({A1}{i}:{AN}{i})")
            c.fill, c.number_format, c.font = MON_FILL, MONEY0, Font(bold=True, color=NAVY)
        bt.column_dimensions.group(A1, AN, hidden=False, outline_level=1)
        col = cN + 1
    yc = 3
    for y in years:
        hc = bt.cell(HR, yc, f"{y} YTD" if y == this_year else f"{y}\nTotal")
        hc.fill, hc.font = HEAD_FILL, HEAD_FONT
        hc.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        bt.column_dimensions[get_column_letter(yc)].width = 13
        for i in range(HR + 1, allr + 1):
            c = bt.cell(i, yc, "=SUM(" + ",".join(f"{L}{i}" for L in year_cols[y]) + ")")
            c.fill, c.number_format, c.font = YEAR_FILL, MONEY0, Font(bold=True, color=NAVY)
        yc += 1
        if y == this_year and avg_col:   # average over every week of the year so far ($0 weeks count)
            n = sum(1 for w in weeks if w.year == y and w <= last_we)
            hc = bt.cell(HR, yc, f"Weekly Avg\n{y}")
            hc.fill, hc.font = PatternFill("solid", fgColor="595959"), HEAD_FONT   # gray (Maud 12/07)
            hc.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            bt.column_dimensions[get_column_letter(yc)].width = 13
            Y = get_column_letter(yc - 1)
            for i in range(HR + 1, allr + 1):
                c = bt.cell(i, yc, f"=IFERROR({Y}{i}/{n},0)")
                c.fill, c.number_format, c.font = AVG_FILL, MONEY0, Font(bold=True, color="404040")
            yc += 1
    for j in range(1, col):
        bt.cell(allr, j).fill = TOTAL_FILL
        bt.cell(allr, j).border = Border(top=THIN)
    bt.row_dimensions[HR].height = 32
    bt.freeze_panes = bt.cell(HR + 1, yc).coordinate
    return amt


def read_manual(xlsx_bytes: bytes, cfg) -> dict:
    """The typed rows of the Bonuses tab in the workbook now on Drive -> {name: {we: amount}}."""
    got = read_bonus_rows(xlsx_bytes, {p["name"] for p in cfg["people"] if p["from"] == "manual"})
    got.pop("_weeks", None)
    return got


def read_bonus_rows(xlsx_bytes: bytes, typed) -> dict:
    """Rows `typed` of the Bonuses tab -> {name: {week_ending: amount}} (blank/0 weeks left out),
    plus "_weeks": every week ending the tab has a column for."""
    import io
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(xlsx_bytes), data_only=True)
    if "Bonuses" not in wb.sheetnames:
        return {}
    ws = wb["Bonuses"]
    hr = next((r for r in range(1, 12) if str(ws.cell(r, 1).value or "").strip() == "Person"), None)
    if hr is None:
        return {}
    cols = {}
    for j in range(2, ws.max_column + 1):
        v = ws.cell(hr, j).value
        if isinstance(v, dt.datetime):
            v = v.date()
        if isinstance(v, dt.date):
            cols[j] = v
    out = {"_weeks": set(cols.values())}
    for r in range(hr + 1, ws.max_row + 1):
        n = str(ws.cell(r, 1).value or "").strip()
        if n not in typed:
            continue
        got = {}
        for j, we in cols.items():
            v = ws.cell(r, j).value
            if isinstance(v, (int, float)) and v:
                got[we] = float(v)
        out[n] = got
    return out if typed else {}


def grid(wb):
    """Thin gray borders on every table cell of every tab (Maud 12/07). A table starts at its
    first header row (navy / blue fill); rows with nothing in them (spacers) are skipped, and
    Notes (plain text) is left alone."""
    box = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
    heads = {"FF" + NAVY, "00" + NAVY, "FF2E75B6", "002E75B6"}
    for ws in wb:
        if ws.title == "Notes":
            continue
        start = next((r for r in range(1, min(ws.max_row, 30) + 1)
                      if any((ws.cell(r, c).fill.fgColor.rgb or "") in heads
                             for c in range(1, min(ws.max_column, 6) + 1))), None)
        if start is None:
            continue
        for row in ws.iter_rows(min_row=start, max_row=ws.max_row, max_col=ws.max_column):
            if not any(c.value is not None for c in row):
                continue
            last = max(c.column for c in row if c.value is not None or c.fill.fgColor.rgb not in (None, "00000000"))
            for c in row:
                if c.column <= max(last, 1):
                    c.border = box
