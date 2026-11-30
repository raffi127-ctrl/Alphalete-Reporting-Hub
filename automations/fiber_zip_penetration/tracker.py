"""Raf's 'Zip Code Tracker' tab: one 3-column group per day, newest on the right.

Raf Loom 2026-11-28 ("Automated Zip Code Penetration Tracker Updates"):
"an ongoing tracker of the zip codes ... every day that's the next day on here
... update in the morning before every other thing starts". He built the tab:

    row 1   (date over each group)    11/30/26          12/01/26 ...
    row 2   (blank) | (blank)          Current Penetration Rate | Sales Needed
                                       for 1.5% | Current Sales  (repeats)
    row 3   SCI level
    row 4   Office Level
    row 5+  City, State | Zip

Per zip (SCI level numbers, same as his Line Up):
  Current Penetration Rate = Tableau 'Assigned Fiber Lead Penetration'
  Sales Needed for 1.5%    = Fiber doors (his Line Up) * 1.5%   (over 17 weeks)
  Current Sales            = Tableau 'Total Sales'               (17 weeks)
SCI level row    = those zips added up (pen rate = sales / Tableau leads).
Office Level row = same zips, from the view switched to 'Office Level'.

Groups are found by the date in row 1, never by column letter. Today's group
is rewritten if it's there; otherwise Lucy takes the first EMPTY group to the
right of the last filled one (Raf typed placeholder dates) and stamps today's
date on it, or adds a new group after the last one (format copied from the
first group). Zips on his Line Up that aren't on the tracker are added at the
bottom. Nothing in columns A/B is ever changed, no row or group is ever removed.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Dict, List, Optional, Tuple

from automations.fiber_zip_penetration.core import a1, norm, zip5

HEADERS = ["Current Penetration Rate", "Sales Needed for 1.5%", "Current Sales"]
W = 3
SCI, OFFICE = "sci level", "office level"


def parse_date(s: str) -> Optional[dt.date]:
    m = re.match(r"^\s*(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})\s*$", str(s or ""))
    if not m:
        return None
    y = int(m.group(3))
    try:
        return dt.date(y + 2000 if y < 100 else y, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def layout(values: List[List[str]]) -> Optional[dict]:
    """Header row = the one with 'Current Penetration Rate'; groups start at
    each of those cells; label rows by column A; zip rows by column B."""
    for hr, row in enumerate(values[:6]):
        groups = [c for c, x in enumerate(row) if norm(x) == norm(HEADERS[0])]
        if not groups:
            continue
        labels, zips = {}, {}
        for r in range(hr + 1, len(values)):
            v = values[r]
            a = norm(v[0]) if v else ""
            if a in (SCI, OFFICE):
                labels[a] = r
            z = zip5(v[1] if len(v) > 1 else "")
            if len(z) == 5 and z.isdigit() and z not in zips:
                zips[z] = r
        return {"header_row": hr, "groups": groups, "labels": labels, "zips": zips,
                "last_row": max([hr] + list(labels.values()) + list(zips.values()))}
    return None


def _filled(values: List[List[str]], lay: dict, c: int) -> bool:
    for r in range(lay["header_row"] + 1, len(values)):
        if any(str(x).strip() for x in values[r][c:c + W]):
            return True
    return False


def pick_group(values: List[List[str]], lay: dict, today: dt.date) -> Tuple[int, bool]:
    """(column, is_new). Today's date wins; else the first empty group right of
    the last filled one; else a new group after the last."""
    date_row = lay["header_row"] - 1
    groups = lay["groups"]
    if date_row >= 0:
        for c in groups:
            v = values[date_row][c] if c < len(values[date_row]) else ""
            if parse_date(v) == today:
                return c, False
    filled = [c for c in groups if _filled(values, lay, c)]
    after = [c for c in groups if not filled or c > max(filled)]
    if after:
        return after[0], False
    return groups[-1] + W, True


def _pct(sales: float, leads: float) -> str:
    return "%.2f%%" % (100.0 * sales / leads) if leads else ""


def _n(v) -> object:
    if v is None:
        return ""
    return int(v) if float(v).is_integer() else round(v, 1)


def rollup(zips: List[str], data: Dict[str, dict], doors: Dict[str, float]) -> List[object]:
    """[pen rate, needed 1.5%, sales] over these zips."""
    recs = [data[z] for z in zips if z in data]
    if not recs:
        return ["", "", ""]
    sales = sum(r.get("sales") or 0 for r in recs)
    leads = sum(r.get("leads") or 0 for r in recs)
    need = sum(doors.get(z, 0) for z in zips) * 0.015
    return [_pct(sales, leads), round(need, 1), _n(sales)]


def plan(values: List[List[str]], lay: dict, today: dt.date, sci: Dict[str, dict],
         office: Optional[Dict[str, dict]], lineup: List[Tuple[str, str, float]]
         ) -> Tuple[List[dict], dict]:
    """Cell writes for today's group (+ new zip rows at the bottom).
    lineup = [(zip, 'City, ST', fiber doors)] from Raf's Line Up zip table."""
    col, is_new = pick_group(values, lay, today)
    doors = {z: d for z, _, d in lineup}
    writes = []
    rows = dict(lay["zips"])
    nxt = lay["last_row"] + 1
    added = []
    for z, city, _ in lineup:
        if z not in rows:
            rows[z] = nxt
            writes.append({"range": a1(nxt, 0), "values": [[city, int(z)]]})
            added.append(z)
            nxt += 1
    hr = lay["header_row"]
    if hr >= 1:
        writes.append({"range": a1(hr - 1, col), "values": [[today.strftime("%m/%d/%Y")]]})
    writes.append({"range": a1(hr, col), "values": [HEADERS]})
    tz = list(rows)
    if SCI in lay["labels"]:
        writes.append({"range": a1(lay["labels"][SCI], col),
                       "values": [rollup(tz, sci, doors)]})
    if OFFICE in lay["labels"]:
        writes.append({"range": a1(lay["labels"][OFFICE], col),
                       "values": [rollup(tz, office, doors) if office else ["", "", ""]]})
    missing = []
    for z, r in rows.items():
        rec = sci.get(z)
        if rec is None:
            missing.append(z)
        pct = "%.2f%%" % (rec["pct"] * 100) if rec and rec.get("pct") is not None else ""
        need = round(doors[z] * 0.015, 1) if z in doors else ""
        writes.append({"range": a1(r, col),
                       "values": [[pct, need, _n(rec.get("sales")) if rec else ""]]})
    return writes, {"col": col, "new": is_new, "added": added, "missing": missing,
                    "last_row": max(rows.values(), default=lay["last_row"])}


def lineup_rows(values: List[List[str]]) -> List[Tuple[str, str, float]]:
    """(zip, City, State, fiber doors) from Raf's Line Up zip table."""
    from automations.fiber_zip_penetration import core, block
    lay = core.layout(values)
    if not lay or lay["doors"] is None:
        return []
    cc = block.city_col(values, lay["header_row"], lay["zip"])
    out, seen = [], set()
    for r in range(lay["header_row"] + 1, len(values)):
        v = values[r]
        z = zip5(v[lay["zip"]] if lay["zip"] < len(v) else "")
        if len(z) != 5 or not z.isdigit() or z in seen:
            continue
        seen.add(z)
        d = core._num(v[lay["doors"]] if lay["doors"] < len(v) else "") or 0.0
        city = v[cc] if cc is not None and cc < len(v) else ""
        out.append((z, city, d))
    return out


def format_requests(sheet_id: int, lay: dict, col: int, last_row0: int) -> List[dict]:
    """New group: copy the first group's look (date, headers, borders) onto it."""
    src = lay["groups"][0]
    top = max(lay["header_row"] - 1, 0)
    return [{"copyPaste": {
        "source": {"sheetId": sheet_id, "startRowIndex": top, "endRowIndex": last_row0 + 1,
                   "startColumnIndex": src, "endColumnIndex": src + W},
        "destination": {"sheetId": sheet_id, "startRowIndex": top, "endRowIndex": last_row0 + 1,
                        "startColumnIndex": col, "endColumnIndex": col + W},
        "pasteType": "PASTE_FORMAT"}}]
