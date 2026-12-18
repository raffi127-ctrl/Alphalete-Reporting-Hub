"""Pure logic: parse the by-zip crosstab, find the Line Up tab + columns, plan
the cell writes and the color rules. No network here (tested in test_core).

Tableau column  ->  Raf's column on the Line Up (row 2 headers):
  Assigned Fiber Lead Penetration -> Current Penetration Rate        (colored)
  Total Sales                     -> Total Current Sales
  Sales Needed                    -> Sales Needed to be at 2% Over 17 wks
  Expected Fiber Sales (copy)     -> Expected Fiber Sales over 17 wks for 2%
  Days Since Last Sale            -> Days since last Sale
  (none: sheet formula)           -> Sales needed to be 1%+ Over 17 weeks
                                     = Fiber doors * 1% / 17  (Raf's own formula)

Colors on Current Penetration Rate (Raf's legend): red 0.99% or less,
yellow 1% - 1.49%, green 1.5% +.

Raf Loom 2026-11-28 ("Calculating Sales Needed for 1.5% Target", built on his
'TEst' tab): the 1% column became
  Sales needed to be 1.5%+ Over 17 weeks       = Fiber doors * 1.5%   (no /17)
plus a new column right after the penetration rate:
  Current sales - 1.5% or above sales needed   = Total Current Sales - that
colored red/yellow/green the same as the row's penetration rate.

Raf Slack 2026-12-17 (#admin-staff-local-office, "ATT leads" thread) -- two
columns he typed onto his Line Up himself, right before the 1.5% column:
  sales needed for 0.06%      = Fiber doors * 0.6%
  Current sales minues 0.06%  = that - Total Current Sales   (+ = still short)
His headers say 0.06% (and "minues"); the math is 0.6%. Matched loosely so a
fixed spelling still matches. Lucy only fills an empty cell (new zip rows,
next week's tab); his own formulas are never touched. No colors.

Raf 2026-12-18: the number to be at is 0.66%, not 0.6% (GOAL_TEXT). Lucy moves
these two headers and the old '* 0.6%' formulas to it; anything else typed
there is kept.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# --- Tableau crosstab -----------------------------------------------------
# 12/18: Tableau renamed some columns. Newest name first, old one still read.
T_OWNER = ("Owner Name", "Account_Owner_Name__c")
T_ZIP = "Customer Zip"
T_LEADS = "Lead Count"
T_PCT = "Assigned Fiber Lead Penetration"
T_SALES = "Total Sales"
T_NEEDED = "Sales Needed"
T_EXPECTED = ("Expected Fiber Sales", "Expected Fiber Sales (copy)")
T_DAYS = "Days Since Last Sale"
T_STATE = "Zip State"          # optional: only the block's City, State uses it

# Raf's minimum penetration: the daily message, its box and the 'Sales needed
# for' columns all use this one number.
GOAL = 0.0066
GOAL_TEXT = "%.2f%%" % (GOAL * 100)

# --- sheet headers (lower-cased, spaces collapsed) -------------------------
H_ZIP = "zip code"
H_DOORS = "fiber doors"
H_PCT = "current penetration rate"
H_NEED1 = "sales needed to be 1%+ over 17 weeks"
H_NEED15 = "sales needed to be 1.5%+ over 17 weeks"
H_GAP15 = "current sales - 1.5% or above sales needed"
H_NEED06 = re.compile(r"^sales needed for 0?\.(?:0?6|66) ?%$")
H_GAP06 = re.compile(r"^current sales minu?e?s 0?\.(?:0?6|66) ?%$")
OLD_GOAL = re.compile(r"^=\$?[A-Z]+\$?\d+\*0?\.6%$", re.I)   # until 12/18
# sheet header -> crosstab field key
FIELDS = {
    H_PCT: "pct",
    "total current sales": "sales",
    "sales needed to be at 2% over 17 wks": "needed",
    "expected fiber sales over 17 wks for 2%": "expected",
    "days since last sale": "days",
}

RED, YELLOW, GREEN = ({"red": 0.957, "green": 0.8, "blue": 0.8},
                      {"red": 1.0, "green": 0.949, "blue": 0.8},
                      {"red": 0.851, "green": 0.918, "blue": 0.827})

LINEUP = re.compile(r"^\s*line\s*up\s*(?:we\s*)?(\d{1,2})\.(\d{1,2})\s*$", re.I)


def norm(h: str) -> str:
    return re.sub(r"\s+", " ", (h or "").strip().lower())


def zip5(z) -> str:
    s = re.sub(r"\D", "", str(z or ""))
    return s.zfill(5) if 0 < len(s) <= 5 else s


def _num(s: str) -> Optional[float]:
    s = (s or "").replace(",", "").replace("Days", "").replace("Day", "").strip()
    pct = s.endswith("%")
    s = s.rstrip("%").strip()
    try:
        v = float(s)
    except ValueError:
        return None
    return v / 100 if pct else v


def decode(path: Path) -> str:
    """The shared reader decides on the BYTES. Trying utf-16 first turned a
    UTF-8 export of EVEN length into garbage without an error (12/18: the owner
    column "was not in the file")."""
    from automations.shared.tableau_freshness import _decode
    return _decode(path)


def parse_zips(text: str) -> Dict[str, Dict[str, dict]]:
    """{owner: {zip: {pct, sales, needed, expected, days, leads}}}.

    A zip that shows up twice for one owner (Raf's 75024: one 'TN' row with 1
    lead next to the real 'TX' row) keeps the row with more leads."""
    first = text.splitlines()[0] if text else ""
    delim = "\t" if first.count("\t") >= first.count(",") else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delim))
    head = [norm(h) for h in rows[0]]

    def col(label) -> int:
        for name in ((label,) if isinstance(label, str) else label):
            if norm(name) in head:
                return head.index(norm(name))
        raise KeyError("crosstab has no %r column; it came with: %s"
                       % (label, [h[:60] for h in rows[0][:30]]))

    ix = {k: col(v) for k, v in (("owner", T_OWNER), ("zip", T_ZIP), ("leads", T_LEADS),
                                 ("pct", T_PCT), ("sales", T_SALES), ("needed", T_NEEDED),
                                 ("expected", T_EXPECTED), ("days", T_DAYS))}
    st = head.index(norm(T_STATE)) if norm(T_STATE) in head else None
    out: Dict[str, Dict[str, dict]] = {}
    for r in rows[1:]:
        if len(r) <= max(ix.values()):
            continue
        owner, z = r[ix["owner"]].strip(), zip5(r[ix["zip"]])
        if not owner or owner.lower() == "total" or not z.isdigit():
            continue
        rec = {k: _num(r[i]) for k, i in ix.items() if k not in ("owner", "zip")}
        if st is not None and st < len(r):
            rec["state"] = r[st].strip()
        cur = out.setdefault(owner, {}).get(z)
        if cur is None or (rec["leads"] or 0) > (cur["leads"] or 0):
            out[owner][z] = rec
    return out


# --- the tab ------------------------------------------------------------------
def week_sunday(today: dt.date) -> dt.date:
    """Tabs are named by the week's Sunday (Mon..Sun week)."""
    return today + dt.timedelta(days=(6 - today.weekday()) % 7)


def tab_date(title: str, today: dt.date) -> Optional[dt.date]:
    m = LINEUP.match(title or "")
    if not m:
        return None
    mo, d = int(m.group(1)), int(m.group(2))
    best = None
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            c = dt.date(y, mo, d)
        except ValueError:
            continue
        if best is None or abs((c - today).days) < abs((best - today).days):
            best = c
    return best


def target_tabs(titles: List[str], today: dt.date) -> List[str]:
    """This week's Line Up, plus next week's if somebody already made it.
    No current one yet -> the newest Line Up (so the numbers never go stale)."""
    dated = [(tab_date(t, today), t) for t in titles]
    dated = [(d, t) for d, t in dated if d]
    if not dated:
        return []
    cur = [t for d, t in sorted(dated) if d >= week_sunday(today)]
    return cur or [max(dated)[1]]


def layout(values: List[List[str]]) -> Optional[dict]:
    """Header row = the one carrying 'Current Penetration Rate'. Zip column =
    the 'Zip Code' header nearest to its left (the Line Up has two)."""
    for r, row in enumerate(values[:10]):
        h = [norm(x) for x in row]
        if H_PCT not in h:
            continue
        pct_c = h.index(H_PCT)
        zips = [c for c, x in enumerate(h) if x == H_ZIP and c < pct_c]
        if not zips:
            return None
        cols = {f: h.index(lab) for lab, f in FIELDS.items() if lab in h}
        return {"header_row": r, "zip": zips[-1], "cols": cols,
                "doors": h.index(H_DOORS) if H_DOORS in h else None,
                "need1": h.index(H_NEED1) if H_NEED1 in h else None,
                "need15": h.index(H_NEED15) if H_NEED15 in h else None,
                "gap15": h.index(H_GAP15) if H_GAP15 in h else None,
                "need06": _find(h, H_NEED06), "gap06": _find(h, H_GAP06)}
    return None


def _find(h: List[str], pat) -> Optional[int]:
    return next((c for c, x in enumerate(h) if pat.match(x)), None)


def a1(row0: int, col0: int) -> str:
    s, c = "", col0 + 1
    while c:
        c, rem = divmod(c - 1, 26)
        s = chr(65 + rem) + s
    return "%s%d" % (s, row0 + 1)


def plan(values: List[List[str]], formulas: List[List[str]], lay: dict,
         data: Dict[str, dict]) -> Tuple[List[dict], dict]:
    """Cell writes for every zip row + a summary. Only the mapped columns are
    touched; a zip Tableau doesn't have gets its cells blanked (no stale
    numbers), never another column."""
    writes, matched, missing = goal_header_writes(values, lay), [], []
    last = lay["header_row"]
    for r in range(lay["header_row"] + 1, len(values)):
        row = values[r]
        if lay["zip"] < len(row) and norm(row[lay["zip"]]) == "total":
            break          # under it: the under-0.6% box, whose numbers aren't zips
        z = zip5(row[lay["zip"]] if lay["zip"] < len(row) else "")
        if not z.isdigit():
            continue
        last = r
        rec = data.get(z)
        (matched if rec else missing).append(z)
        for f, c in lay["cols"].items():
            v = rec.get(f) if rec else None
            if v is None:
                cell = ""
            elif f == "pct":
                cell = "%.2f%%" % (v * 100)
            else:
                cell = int(v) if float(v).is_integer() else v
            writes.append({"range": a1(r, c), "values": [[cell]]})
        if lay["need1"] is not None and lay["doors"] is not None:
            f = formulas[r][lay["need1"]] if r < len(formulas) and lay["need1"] < len(formulas[r]) else ""
            if not str(f).strip():
                writes.append({"range": a1(r, lay["need1"]),
                               "values": [["=%s*1%%/17" % a1(r, lay["doors"])]]})
        writes += _need15_writes(formulas, lay, r)
    total = total_row(values, lay, last)
    if total is not None:
        writes += total_writes(formulas, lay, last, total, [data[z] for z in matched])
    extra = sorted(set(data) - set(matched))
    return writes, {"matched": matched, "missing": missing, "not_on_sheet": extra,
                    "first_row": lay["header_row"] + 1, "last_row": last, "total_row": total}


def _cell(formulas: List[List[str]], r: int, c: int) -> str:
    return str(formulas[r][c]).strip() if r < len(formulas) and c < len(formulas[r]) else ""


def _stale(f: str) -> bool:
    """Empty, '?', or still Raf's old 1%-over-17 formula -> Lucy (re)writes it."""
    return not f or f == "?" or "/17" in f.replace(" ", "")


def goal_header_writes(values: List[List[str]], lay: dict) -> List[dict]:
    """The goal on the two 'Sales needed for' headers, the rest as Raf typed it."""
    out, r = [], lay["header_row"]
    for c in (lay.get("need06"), lay.get("gap06")):
        if c is None:
            continue
        new = re.sub(r"0?\.\d+ ?%", GOAL_TEXT, str(values[r][c]))
        if new != str(values[r][c]):
            out.append({"range": a1(r, c), "values": [[new]]})
    return out


def _need15_writes(formulas: List[List[str]], lay: dict, r: int) -> List[dict]:
    """1.5% and 0.6% columns on one row (zip or Total). A hand-typed number or
    any other formula is kept."""
    out = []
    n15, gap, doors = lay.get("need15"), lay.get("gap15"), lay.get("doors")
    sales = lay["cols"].get("sales")
    if n15 is not None and doors is not None and _stale(_cell(formulas, r, n15)):
        out.append({"range": a1(r, n15), "values": [["=%s*1.5%%" % a1(r, doors)]]})
    if gap is not None and n15 is not None and sales is not None             and _stale(_cell(formulas, r, gap)):
        out.append({"range": a1(r, gap),
                    "values": [["=%s-%s" % (a1(r, sales), a1(r, n15))]]})
    # Raf 12/17: his exact formulas, at the goal of 12/18.
    n06, gap06 = lay.get("need06"), lay.get("gap06")
    have = _cell(formulas, r, n06) if n06 is not None else ""
    if n06 is not None and doors is not None \
            and (_stale(have) or OLD_GOAL.match(have.replace(" ", ""))):
        out.append({"range": a1(r, n06), "values": [["=%s*%s" % (a1(r, doors), GOAL_TEXT)]]})
    if gap06 is not None and n06 is not None and sales is not None \
            and _stale(_cell(formulas, r, gap06)):
        out.append({"range": a1(r, gap06),
                    "values": [["=%s-%s" % (a1(r, n06), a1(r, sales))]]})
    return out


def total_row(values: List[List[str]], lay: dict, last: int) -> Optional[int]:
    """Raf's 'Total' row right under the zips (zip cell says 'Total')."""
    for r in range(last + 1, min(last + 4, len(values))):
        row = values[r]
        if lay["zip"] < len(row) and norm(row[lay["zip"]]) == "total":
            return r
    return None


def total_writes(formulas: List[List[str]], lay: dict, last: int, total: int,
                 recs: List[dict]) -> List[dict]:
    """Totals that agree with the rows above them:
      sales / needed / expected = SUM of the zip rows (formulas, so a hand edit adds up)
      days since last sale      = MIN (the office's most recent sale anywhere)
      penetration rate          = total sales / total Tableau leads of these zips
                                  (Tableau's own definition; its leads aren't on the tab)
      sales needed 1%           = Raf's formula on the Fiber doors total, only if empty."""
    out, top = [], lay["header_row"] + 1
    cols = lay["cols"]
    for f, fn in (("sales", "SUM"), ("needed", "SUM"), ("expected", "SUM"), ("days", "MIN")):
        if f in cols:
            c = cols[f]
            out.append({"range": a1(total, c),
                        "values": [["=%s(%s:%s)" % (fn, a1(top, c), a1(last, c))]]})
    if "pct" in cols:
        leads = sum(r.get("leads") or 0 for r in recs)
        sales = sum(r.get("sales") or 0 for r in recs)
        out.append({"range": a1(total, cols["pct"]),
                    "values": [["%.2f%%" % (100.0 * sales / leads) if leads else ""]]})
    out += _need15_writes(formulas, lay, total)
    if lay["need1"] is not None and lay["doors"] is not None:
        cur = formulas[total][lay["need1"]] if lay["need1"] < len(formulas[total]) else ""
        if not str(cur).strip() or str(cur).strip() == "?":
            out.append({"range": a1(total, lay["need1"]),
                        "values": [["=%s*1%%/17" % a1(total, lay["doors"])]]})
    return out


def cf_requests(sheet_id: int, lay: dict, last_row0: int, existing: List[dict]) -> List[dict]:
    """Red/yellow/green on Current Penetration Rate. Drops any older rule on
    that same column first, so the daily run never stacks duplicates."""
    c = lay["cols"].get("pct")
    if c is None:
        return []
    r1, r2 = lay["header_row"] + 1, last_row0 + 1
    gap = lay.get("gap15")
    colored = [c] + ([gap] if gap is not None else [])
    reqs = []
    for i in reversed(range(len(existing))):
        rngs = existing[i].get("ranges", [])
        if any(g.get("startColumnIndex") in colored
               and g.get("endColumnIndex") == g.get("startColumnIndex") + 1 for g in rngs):
            reqs.append({"deleteConditionalFormatRule": {"sheetId": sheet_id, "index": i}})
    # The 1.5% gap column takes the color of the penetration rate on its row
    # (Raf: "red, yellow and green ... just matches the same way").
    top = "$" + a1(r1, c)
    rules = (('=AND(ISNUMBER(%s),%s<0.01)' % (top, top), RED),
             ('=AND(ISNUMBER(%s),%s>=0.01,%s<0.015)' % (top, top, top), YELLOW),
             ('=AND(ISNUMBER(%s),%s>=0.015)' % (top, top), GREEN))
    n = 0
    for col in colored:
        rng = {"sheetId": sheet_id, "startRowIndex": r1, "endRowIndex": r2,
               "startColumnIndex": col, "endColumnIndex": col + 1}
        for formula, color in rules:
            reqs.append({"addConditionalFormatRule": {"index": n, "rule": {
                "ranges": [rng],
                "booleanRule": {"condition": {"type": "CUSTOM_FORMULA",
                                              "values": [{"userEnteredValue": formula}]},
                                "format": {"backgroundColor": color}}}}})
            n += 1
    return reqs
