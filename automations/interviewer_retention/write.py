"""Write the three boxes into an ARS tab as plain VALUES (card steps 3.3, 3.12).

Megan 2026-11-27: "I really don't like hardcoded formulas - we should take over
so that we're right each time and nothing breaks." So for every week we own,
the box cells (interviewer names, every day group, the week total) get the
numbers boxes.py worked out, and the COUNTIFS that were there are gone.

Found by label, never by a fixed cell (check.layout / check.read_box): the
week by the date in the box's label cell, a day group by its day name, a
number by its sub-header. A box's slots are the rows under its header that
carry anything (formulas included). More interviewers than slots: the box
grows into the empty rows right under it (plan_grow_box, 12/4: 16 people, 15
rows); with no empty room there it is refused rather than spilling into the
next box.

Never touched: the typed interview rows on the left (A..P) and anything
outside the three boxes of the weeks asked for.

    # rebuild 6 weeks on the TEST COPY from the tab's own typed rows (dry first)
    python -m automations.interviewer_retention.write --sheet <test id> --weeks 6 --dry-run
    python -m automations.interviewer_retention.write --sheet <test id> --weeks 6
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.interviewer_retention import boxes as bx
from automations.interviewer_retention import check as ck

TEST_COPY = "1dUUbyM6_cCfuR4y0jRCYEIEgNQNwjcJIC-6t7LzFKDY"   # owned by alphaletereporting@


def _a1(row: int, col: int) -> str:                 # 0-based -> A1
    s, n = "", col + 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return f"{s}{row + 1}"


def _groups(grid, label_row: int, c0: int, c_end: int) -> List[Tuple[str, List[Tuple[int, str]]]]:
    """[(day name | 'total', [(col, sub-header)])] for one box, left to right."""
    out, cur = [], None
    days, sub = grid[label_row], grid[label_row + 1]
    for j in range(c0 + 1, c_end):
        name = ck._norm(days[j]) if j < len(days) else ""
        if name:
            cur = ("total" if name.startswith("total") else name, [])
            out.append(cur)
        head = ck._txt(sub[j]).strip() if j < len(sub) else ""
        if cur is not None and head:
            cur[1].append((j, head))
    return out


def _slots(formulas, label_row: int, c0: int, c_end: int) -> List[int]:
    """Rows of this box's interviewer slots: under the header, while the row
    carries anything (a formula, a value) inside the box."""
    rows = []
    for r in range(label_row + 2, len(formulas)):
        row = formulas[r]
        if not any(ck._txt(row[j]).strip() for j in range(c0, min(c_end, len(row)))):
            break
        if c0 < len(row) and ck._date(row[c0]):      # the next box's label
            break
        rows.append(r)
    return rows


def plan_week(grid, formulas, anchor: dt.date, computed: Dict[str, List[Dict]]) -> List[Dict]:
    """[{range, values}] that write one week's three boxes. Raises when a box
    is missing or has fewer slots than interviewers."""
    cols, labels, nxt = ck.layout(grid)
    k = next((r for r in labels if ck._date(grid[r][cols[0]]) == anchor), None)
    if k is None:
        raise LookupError(f"no week box labelled {anchor:%m/%d} on this tab")
    data = []
    for b, block in enumerate(ck.BLOCKS):
        c0, c_end = cols[b], nxt[cols[b]] or len(grid[k])
        if not ck._date(grid[k][c0] if c0 < len(grid[k]) else None):
            raise LookupError(f"{anchor:%m/%d}: the {block} box has no week label on row {k + 1}")
        groups = _groups(grid, k, c0, c_end)
        slots = _slots(formulas, k, c0, c_end)
        people = computed[block]
        if len(people) > len(slots):
            raise ValueError(f"{anchor:%m/%d} {block}: {len(people)} interviewers, "
                             f"only {len(slots)} rows in the box")
        last = max(j for _, cs in groups for j, _ in cs)
        for i, r in enumerate(slots):
            row = [""] * (last - c0 + 1)
            rec = people[i] if i < len(people) else None
            row[0] = rec["interviewer"] if rec else ""
            day_i = 0
            for name, cs in groups:
                if name == "total":
                    keys, vals = ck.TOTAL_KEYS[block], (rec["total"] if rec else {})
                    pick = lambda h: keys.get(ck._norm(h))            # noqa: E731
                else:
                    keys = ck.DAY_KEYS[block]
                    vals = rec["days"][day_i] if rec and day_i < len(rec["days"]) else {}
                    day_i += 1
                    pick = lambda h: keys.get(h)                      # noqa: E731
                for j, h in cs:
                    key = pick(h)
                    if key:
                        row[j - c0] = vals.get(key, 0) if rec else 0
            data.append({"range": f"{_a1(r, c0)}:{_a1(r, last)}", "values": [row]})
    return data


ROW_COLS = {"owner": ("owner",), "date1": ("date 1st rd",), "interviewer": ("1st round interviewer",),
            "name": ("full name",), "qualify": ("qualify",), "answer": ("answer call",),
            "booked": ("booked to 2nd rd",), "date2": ("date 2nd rd",),
            "show2": ("showed up to 2nd round",), "offered": ("offered positon", "offered position"),
            "bob": ("bob",), "ad": ("ad title",), "rating": ("star rating",)}
FILL_ONLY = ("ad", "rating")    # written only when AppStream has a value: never blanked


def _mdy(d) -> str:
    return f"{d.month}/{d.day}/{d.year}" if d else ""


def plan_rows(grid, people: List[Dict], cutover: dt.date) -> Tuple[List[Dict], Dict[str, int]]:
    """Card step 3.12: the typed-row columns for everyone whose 1st round is on
    or after `cutover` (the day the automation takes the tab over; before it,
    rows belong to the interviewers and are never touched). Only these columns
    are written, found by their row-1 header: Owner, Date 1st Rd, 1st Round
    Interviewer, Full Name, Qualify, Answer Call, Booked to 2nd Rd, Date 2nd Rd,
    Showed Up to 2nd Round, Offered Positon, BOB, and Ad Title + Star Rating
    when AppStream has them (never blanked). Never written: the Month formula
    column, Reasons, City, anything right of them. A person already on the tab (same name + Date 1st Rd) is updated in
    place; anyone else is added under the last row. Returns (batch data, counts)."""
    head = [ck._norm(h) for h in grid[0]]
    col = {}
    for k, names in ROW_COLS.items():
        hit = next((head.index(n) for n in names if n in head), None)
        if hit is None:
            raise LookupError(f"no '{names[0]}' header on row 1: not an ARS tab?")
        col[k] = hit
    owners = [ck._txt(r[col["owner"]]) for r in grid[1:] if col["owner"] < len(r) and ck._txt(r[col["owner"]]).strip()]
    owner = max(set(owners), key=owners.count) if owners else ""
    from automations.interviewer_retention.from_calendar import _key
    existing, last = {}, 0
    for i, r in enumerate(grid[1:], start=1):
        d1 = ck._date(r[col["date1"]] if col["date1"] < len(r) else "")
        nm = ck._txt(r[col["name"]]) if col["name"] < len(r) else ""
        if d1 or nm.strip():
            last = i
        if d1 and nm.strip():
            existing[(_key(nm), d1)] = i
    data, counts, nxt = [], {"updated": 0, "added": 0}, last + 1
    for p in people:
        if p["date1"] < cutover:
            continue
        r = existing.get((p["key"], p["date1"]))
        if r is None:
            r, nxt = nxt, nxt + 1
            counts["added"] += 1
        else:
            counts["updated"] += 1
        vals = {"owner": owner, "date1": _mdy(p["date1"]), "interviewer": p["interviewer"],
                "name": p["name"], "qualify": p["qualify"], "answer": p["answer"] or "",
                "booked": p["booked"] or "", "date2": _mdy(p["date2"]), "show2": p["show2"],
                "offered": p["offered"], "bob": p["bob"],
                "ad": p.get("ad", ""), "rating": p.get("rating", "")}
        for k, v in vals.items():
            if k in FILL_ONLY and not v:
                continue
            data.append({"range": _a1(r, col[k]), "values": [[v]]})
    return data, counts


def plan_clear_left_out(grid, people: List[Dict], lo: dt.date, hi: dt.date) -> List[Dict]:
    """Blank the rows an earlier run wrote for people no longer counted. Only
    rows whose interviewer is our own NOT_MARKED text: nobody types that, so an
    interviewer's row is never touched."""
    from automations.interviewer_retention.from_calendar import NOT_MARKED, _key
    head = [ck._norm(h) for h in grid[0]]
    col = {k: next(head.index(n) for n in names if n in head) for k, names in ROW_COLS.items()}
    keep = {(p["key"], p["date1"]) for p in people}
    data = []
    for i, r in enumerate(grid[1:], start=1):
        g = lambda k: r[col[k]] if col[k] < len(r) else ""          # noqa: E731
        d1 = ck._date(g("date1"))
        if (d1 and lo <= d1 <= hi and ck._txt(g("interviewer")).strip() == NOT_MARKED
                and (_key(ck._txt(g("name"))), d1) not in keep):
            data += [{"range": _a1(i, c), "values": [[""]]} for c in col.values()]
    return data


def plan_add_box(grid, formulas, sheet_id: int, anchor: dt.date) -> Tuple[List[Dict], int]:
    """Card step 3.11: the tab has no box for `anchor` yet. Copy last week's
    three boxes (our blocks only -- the tab's other blocks are left alone)
    the same distance further down, cells and colors included, then set the
    new date labels. Returns (batch_update requests, new label row). The
    numbers in the copy are overwritten by plan_week right after, so a
    copied formula never survives. Refuses if the rows below aren't empty."""
    cols, labels, nxt = ck.layout(grid)
    # the newest box before this week: normally last week's, but the test was off
    # 12/11-12/28, so there can be weeks with no box in between
    older = [(ck._date(grid[r][cols[0]]), r) for r in labels
             if ck._date(grid[r][cols[0]]) and ck._date(grid[r][cols[0]]) < anchor]
    if not older:
        raise LookupError(f"no earlier box to copy the {anchor:%m/%d} box from")
    k = max(older)[1]
    before = [r for r in labels if r < k]
    step = k - before[-1] if before else 16
    last = max(max(_slots(formulas, k, c, nxt[c] or len(grid[k])) or [k + 1]) for c in cols)
    span = last - k
    new = k + max(step, span + 2)       # a box that grew (12/13: 18 people) needs more than the usual gap
    reqs = []
    for c in cols:
        c_end = nxt[c] or len(grid[k])
        for r in range(new, new + span + 1):
            row = grid[r] if r < len(grid) else []
            if any(ck._txt(row[j]).strip() for j in range(c, min(c_end, len(row)))):
                raise ValueError(f"rows {new + 1}-{new + span + 1} aren't empty under the "
                                 f"{grid[0][c]} block: not adding the {anchor:%m/%d} box")
        reqs.append({"copyPaste": {
            "source": {"sheetId": sheet_id, "startRowIndex": k, "endRowIndex": last + 1,
                       "startColumnIndex": c, "endColumnIndex": c_end},
            "destination": {"sheetId": sheet_id, "startRowIndex": new, "endRowIndex": new + span + 1,
                            "startColumnIndex": c, "endColumnIndex": c_end},
            "pasteType": "PASTE_NORMAL"}})
        reqs.append({"updateCells": {
            "range": {"sheetId": sheet_id, "startRowIndex": new, "endRowIndex": new + 1,
                      "startColumnIndex": c, "endColumnIndex": c + 1},
            "rows": [{"values": [{"userEnteredValue": {"numberValue": (anchor - ck.EPOCH).days}}]}],
            "fields": "userEnteredValue"}})
    return reqs, new


def plan_grow_box(grid, formulas, sheet_id: int, anchor: dt.date,
                  computed: Dict[str, List[Dict]]) -> List[Dict]:
    """batch_update requests that give a short box one more row per extra
    interviewer: its last row copied (cells, colors) into the rows right under
    it, block by block. 12/4: the 12/06 box had 15 rows and the week reached 16
    interviewers, and the run died. Only when those rows plus one more (the gap
    before whatever is below) are empty inside that block; otherwise nothing
    is added there and plan_week refuses as before. plan_week overwrites the
    copied numbers right after."""
    cols, labels, nxt = ck.layout(grid)
    k = next((r for r in labels if ck._date(grid[r][cols[0]]) == anchor), None)
    if k is None:
        return []
    reqs = []
    for b, block in enumerate(ck.BLOCKS):
        c0, c_end = cols[b], nxt[cols[b]] or len(grid[k])
        slots = _slots(formulas, k, c0, c_end)
        extra = len(computed[block]) - len(slots)
        if extra <= 0 or not slots:
            continue
        last = slots[-1]
        room = all(not any(ck._txt(row[j]).strip() for j in range(c0, min(c_end, len(row))))
                   for row in (formulas[r] if r < len(formulas) else [] for r in range(last + 1, last + extra + 2)))
        if not room:
            continue
        reqs.append({"copyPaste": {
            "source": {"sheetId": sheet_id, "startRowIndex": last, "endRowIndex": last + 1,
                       "startColumnIndex": c0, "endColumnIndex": c_end},
            "destination": {"sheetId": sheet_id, "startRowIndex": last + 1, "endRowIndex": last + 1 + extra,
                            "startColumnIndex": c0, "endColumnIndex": c_end},
            "pasteType": "PASTE_NORMAL"}})
    return reqs


def plan_total_move(grid, formulas, sheet_id: int, anchor: dt.date, temp_col: int) -> List[Dict]:
    """Card step 3.4 (Raf 11/24: "Move total week to be next to recruiter
    name"): batch_update requests that put each box's TOTAL group right after
    the Interviewer column, days shifted right. Cells move with their formats
    (cut + paste), only the rows of this one week's boxes. Already moved -> no
    requests. `temp_col`: an empty column far right used as a parking spot."""
    cols, labels, nxt = ck.layout(grid)
    k = next((r for r in labels if ck._date(grid[r][cols[0]]) == anchor), None)
    if k is None:
        raise LookupError(f"no week box labelled {anchor:%m/%d} on this tab")
    reqs = []

    def cut(r0, r1, c0, c1, to_c):
        return {"cutPaste": {
            "source": {"sheetId": sheet_id, "startRowIndex": r0, "endRowIndex": r1 + 1,
                       "startColumnIndex": c0, "endColumnIndex": c1 + 1},
            "destination": {"sheetId": sheet_id, "rowIndex": r0, "columnIndex": to_c},
            "pasteType": "PASTE_NORMAL"}}

    for b, block in enumerate(ck.BLOCKS):
        c0, c_end = cols[b], nxt[cols[b]] or len(grid[k])
        groups = _groups(grid, k, c0, c_end)
        if not groups or groups[0][0] == "total":
            continue                                   # already next to the name
        tot = next((cs for name, cs in groups if name == "total"), None)
        if not tot:
            raise LookupError(f"{anchor:%m/%d} {block}: no TOTAL for the WEEK group")
        t0 = min(j for name, cs in groups if name == "total" for j, _ in cs)
        # the TOTAL label is merged across its group; take the label cell itself
        t0 = min(t0, next(j for j in range(c0 + 1, c_end) if ck._norm(grid[k][j]).startswith("total")))
        t1 = max(j for j, _ in tot)
        d0 = c0 + 1
        last = max(_slots(formulas, k, c0, c_end) or [k + 1])
        w = t1 - t0 + 1
        reqs += [cut(k, last, t0, t1, temp_col),          # park the total
                 cut(k, last, d0, t0 - 1, d0 + w),        # days slide right
                 cut(k, last, temp_col, temp_col + w - 1, d0)]   # total next to the name
    return reqs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="interviewer_retention.write")
    ap.add_argument("--sheet", default=TEST_COPY)
    ap.add_argument("--tab", default="Rafael Hidalgo")
    ap.add_argument("--weeks", type=int, default=6)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--move-total", action="store_true",
                    help="also put each owned week's TOTAL next to the interviewer name")
    ap.add_argument("--from-appstream", default="", metavar="OFFICE",
                    help="build the boxes from AppStream (read.py's cached days for this "
                         "office) instead of the tab's typed rows")
    a = ap.parse_args(argv)
    if a.sheet == ck.ARS_R_TO_Z:
        raise SystemExit("refusing the REAL ARS workbook: test copy only until Megan says go")
    from automations.recruiting_report.fill import open_by_key
    ws = open_by_key(a.sheet).worksheet(a.tab)
    grid = ws.get_all_values(value_render_option="UNFORMATTED_VALUE")
    formulas = ws.get_all_values(value_render_option="FORMULA")
    if a.from_appstream:
        from automations.interviewer_retention import from_calendar as fc
        from automations.interviewer_retention import read as rd
        rows, unknown, _ = rd.build(rd.load_cache(a.from_appstream), fc.load_names(a.from_appstream))
        if unknown:
            print(f"FLAG: Done By names not in interviewer_names.json, shown under their "
                  f"AppStream name: {dict(unknown)}")
    else:
        rows = ck.interviews(grid)
    cols, labels, _ = ck.layout(grid)
    today = dt.date.today()
    last_sunday = today - dt.timedelta(days=(today.weekday() + 1) % 7)
    weeks = [ck._date(grid[k][cols[0]]) for k in labels if ck._date(grid[k][cols[0]]) <= last_sunday][-a.weeks:]
    data = []
    for anchor in weeks:
        data += plan_week(grid, formulas, anchor, bx.week(rows, anchor))
    cells = sum(len(d["values"][0]) for d in data)
    print(f"{a.tab}: {len(weeks)} weeks ({weeks[0]:%m/%d}-{weeks[-1]:%m/%d}), {len(data)} box rows, {cells} cells")
    if a.dry_run:
        print("dry run: nothing written")
        return 0
    ws.batch_update(data, value_input_option="RAW")
    print("written as plain values")
    if a.move_total:
        width = max(len(r) for r in grid)
        temp = width + 2
        if ws.col_count < temp + 10:
            ws.add_cols(temp + 10 - ws.col_count)
        reqs = []
        for anchor in weeks:
            reqs += plan_total_move(grid, formulas, ws.id, anchor, temp)
        if reqs:
            ws.spreadsheet.batch_update({"requests": reqs})
        print(f"week total moved next to the name: {len(reqs) // 3} boxes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
