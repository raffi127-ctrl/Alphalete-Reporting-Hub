"""Raf's 'Zip Code Tracker' tab: one 3-column group per day, NEWEST ON THE LEFT.

Raf Loom 2026-11-28 ("Automated Zip Code Penetration Tracker Updates"):
"an ongoing tracker of the zip codes ... every day that's the next day on here
... update in the morning before every other thing starts". He built the tab,
Eve dressed it up (11/30):

    row 1   Raf Hidalgo's Local Office | <date over each day>
    row 2   Zip Code Tracker           | Current Penetration Rate | Sales Needed
                                         for 1.5% | Current Sales   (per day)
    row 3   SCI level
    row 4   Office Level
    row 5   Zip Code                   | CPN | SN | CS                (sub-header)
    row 6+  City, State | Zip

Per zip (SCI level numbers, same as his Line Up):
  Current Penetration Rate = Tableau 'Assigned Fiber Lead Penetration'
  Sales Needed for 1.5%    = Fiber doors (his Line Up) * 1.5%   (over 17 weeks)
  Current Sales            = Tableau 'Total Sales'               (17 weeks)
SCI level row    = those zips added up (pen rate = sales / Tableau leads).
Office Level row = same zips, from the view switched to 'Office Level'.

Eve 2026-11-30: "como en todos los reportes de métricas, los días nuevos se
agregan a la izquierda y a la derecha va quedando el histórico". So a new day =
3 columns INSERTED in front of the newest day (history shifts right), with the
newest day's look copied onto them: formats, sub-header text (CPN/SN/CS) and
the % color rules (only ever on the CPN columns). Lucy never restyles the tab -- whatever look Raf/Eve give
the newest day is what tomorrow gets. A day already there (by the date in
row 1, never by column letter) is just rewritten. Zips on his Line Up that
aren't on the tracker are added at the bottom. Nothing in columns A/B is ever
changed, no row or day is ever removed.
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
    # 'Mon 11/30/26' or plain '11/30/26'
    m = re.match(r"^\s*(?:[A-Za-z]{3,9}\.?,?\s+)?(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})\s*$",
                 str(s or ""))
    if not m:
        return None
    y = int(m.group(3))
    try:
        return dt.date(y + 2000 if y < 100 else y, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return None


def layout(values: List[List[str]]) -> Optional[dict]:
    """Header row = the one with 'Current Penetration Rate'; days start at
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


def pick_group(values: List[List[str]], lay: dict, today: dt.date) -> Tuple[int, bool]:
    """(column, is_new). A day already dated today is rewritten in place;
    otherwise a new day goes in at the leftmost day's column (inserted)."""
    date_row = lay["header_row"] - 1
    if date_row >= 0:
        for c in lay["groups"]:
            v = values[date_row][c] if c < len(values[date_row]) else ""
            if parse_date(v) == today:
                return c, False
    return lay["groups"][0], True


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
    """Cell writes for today's day (+ new zip rows at the bottom), in the
    coordinates AFTER a new day's columns are inserted (rows never move).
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
    if is_new:
        # Text rows that aren't data (Eve's 'CPN | SN | CS' sub-header): same
        # text as the day that was newest until now.
        skip = set(lay["labels"].values()) | set(lay["zips"].values())
        for r in range(hr + 1, lay["last_row"] + 1):
            cells = (values[r] + [""] * (col + W))[col:col + W]
            if r not in skip and any(str(x).strip() for x in cells):
                writes.append({"range": a1(r, col), "values": [cells]})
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
        if lay["zip"] < len(v) and norm(v[lay["zip"]]) == "total":
            break          # under it: the under-0.6% box, whose numbers aren't zips
        z = zip5(v[lay["zip"]] if lay["zip"] < len(v) else "")
        if len(z) != 5 or not z.isdigit() or z in seen:
            continue
        seen.add(z)
        d = core._num(v[lay["doors"]] if lay["doors"] < len(v) else "") or 0.0
        city = v[cc] if cc is not None and cc < len(v) else ""
        out.append((z, city, d))
    return out


def _rng(sid: int, r1: int, r2: int, c1: int, c2: int) -> dict:
    return {"sheetId": sid, "startRowIndex": r1, "endRowIndex": r2,
            "startColumnIndex": c1, "endColumnIndex": c2}


def insert_requests(sheet_id: int, col: int, rows: int, widths: List[int]) -> List[dict]:
    """New day: insert W columns at `col` (history shifts right), then give
    them the look of the day now sitting at col+W -- formats incl. merges and
    borders, and the same column widths."""
    out = [{"insertDimension": {"range": {"sheetId": sheet_id, "dimension": "COLUMNS",
                                          "startIndex": col, "endIndex": col + W},
                                "inheritFromBefore": False}},
           {"copyPaste": {"source": _rng(sheet_id, 0, rows, col + W, col + 2 * W),
                          "destination": _rng(sheet_id, 0, rows, col, col + W),
                          "pasteType": "PASTE_FORMAT"}}]
    for k, px in enumerate(widths[:W]):
        if px:
            out.append({"updateDimensionProperties": {
                "range": {"sheetId": sheet_id, "dimension": "COLUMNS",
                          "startIndex": col + k, "endIndex": col + k + 1},
                "properties": {"pixelSize": px}, "fields": "pixelSize"}})
    return out


def col_letter(c: int) -> str:
    return re.sub(r"\d+$", "", a1(0, c))


def _cpn_format(existing: List[dict], kind: str) -> Optional[dict]:
    """The look Eve gave a color (red/yellow/green), read off the old rule."""
    for cf in existing:
        f = "".join(v.get("userEnteredValue", "") for v in
                    cf.get("booleanRule", {}).get("condition", {}).get("values", []))
        f = f.replace(" ", "")
        hit = {"red": "<0.01)" in f and ">=" not in f,
               "yellow": ">=0.01," in f and "<0.015)" in f,
               "green": ">=0.015)" in f}[kind]
        if hit and cf.get("booleanRule", {}).get("format"):
            return cf["booleanRule"]["format"]
    return None


def cf_requests(sheet_id: int, lay: dict, col: int, last_row0: int,
                existing: List[dict], new: bool = False) -> List[dict]:
    """Red/yellow/green on EVERY day's Current Penetration Rate column -- and
    nowhere else (Eve 2026-12-02: SN and CS stay white, like 11/30).

    Rebuilt every run. Why: inserting the new day's columns in front of a
    rule makes Google Sheets STRETCH that rule over the new columns while its
    $-anchored column stays on the oldest day -- by 12/2 one rule covered
    C:I, coloring SN/CS red and every day by 11/30's %. So: drop every rule
    that sits in the day columns, then add 3 rules whose ranges are just the
    CPN columns, with a relative formula (each cell judged by its own %).
    Eve's colors are kept (read off the old rules); standard ones if none."""
    from automations.fiber_zip_penetration import core
    cols = sorted(set([col] + [g + W for g in lay["groups"]] if new else lay["groups"]))
    first = cols[0]
    out = []
    for i in reversed(range(len(existing))):
        rngs = existing[i].get("ranges", [])
        if rngs and all(g.get("startColumnIndex", 0) >= first for g in rngs):
            out.append({"deleteConditionalFormatRule": {"sheetId": sheet_id, "index": i}})
    r1, r2 = lay["header_row"] + 1, last_row0 + 1
    top = a1(r1, first)            # relative: Sheets shifts it per cell/range
    rules = (("red", "=AND(ISNUMBER(%s),%s<0.01)" % (top, top), core.RED),
             ("yellow", "=AND(ISNUMBER(%s),%s>=0.01,%s<0.015)" % (top, top, top), core.YELLOW),
             ("green", "=AND(ISNUMBER(%s),%s>=0.015)" % (top, top), core.GREEN))
    for n, (kind, formula, color) in enumerate(rules):
        fmt = _cpn_format(existing, kind) or {"backgroundColor": color}
        out.append({"addConditionalFormatRule": {"index": n, "rule": {
            "ranges": [_rng(sheet_id, r1, r2, c, c + 1) for c in cols],
            "booleanRule": {"condition": {"type": "CUSTOM_FORMULA",
                                          "values": [{"userEnteredValue": formula}]},
                            "format": fmt}}}})
    return out


def sort_request(sheet_id: int, lay: dict, col: int, last_row0: int,
                 width: int) -> Optional[dict]:
    """Eve 2026-11-30: zips sorted every day by TODAY's Current Penetration
    Rate, lowest first (what Raf has to look at). Whole rows move, so every
    day's history stays with its zip; SCI/Office rows sit above and never
    move. None if the zip rows aren't one solid block (never sort anything
    else along with them)."""
    zrows = sorted(set(lay["zips"].values()) | set(range(lay["last_row"] + 1, last_row0 + 1)))
    if not zrows or zrows != list(range(zrows[0], zrows[-1] + 1)):
        return None
    if any(r >= zrows[0] for r in lay["labels"].values()):
        return None
    return {"sortRange": {"range": _rng(sheet_id, zrows[0], zrows[-1] + 1, 0, width),
                          "sortSpecs": [{"dimensionIndex": col, "sortOrder": "ASCENDING"}]}}
