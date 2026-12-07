"""A ticked box on the OBCL turns green with a green check -- by hand or by Lucy.

Megan 2026-12-07: "when one of these gets checkmarked on the OBCL they should
turn green and green check". Lucy's own ticks already paint their cell green
(headshots.sheet_log.mark), but a box a PERSON ticks stayed white with a grey
check -- the tab had no rule for it.

So each OBCL tab gets ONE conditional-format rule per run of checkbox columns:
cell = TRUE -> light-green fill + dark-green text (a checkbox takes the text
colour, so the check itself goes green). It is put FIRST so it wins over the
tab's older colour rules. Untick the box and it goes back.

The team builds each week's tab by hand (12.7 had 68 rules, 11.30 had 39), so a
rule added once would not reliably reach next week. ensure() is idempotent and
cheap (one metadata read when the rule is already there); the Charter Uploads
watch on Lucy 1 calls it once a day on the current week's tab.

Checkbox columns are found by CONTENT (every filled cell under a chart header is
TRUE/FALSE), never by letter: templates change.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Tuple

LIGHT_GREEN = {"red": 0xD9 / 255, "green": 0xEA / 255, "blue": 0xD3 / 255}
DARK_GREEN = {"red": 0x38 / 255, "green": 0x76 / 255, "blue": 0x1D / 255}
MIN_BOXES = 3            # a column needs this many TRUE/FALSE cells to count
EXTRA_ROWS = 300         # rows below the last filled one that the rule covers


def _col_letter(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def checkbox_columns(values: List[List[str]]) -> List[int]:
    """1-based columns whose filled cells (below a chart header) are all
    TRUE/FALSE, with at least MIN_BOXES of them."""
    from automations.shared import obcl_charts
    rows = set()
    for c in obcl_charts.find_charts(values, first_label="Name",
                                     last_label="Last Name"):
        end = c.get("end_row") or c["start_row"]
        rows.update(range(c["start_row"], end + 1))
    width = max((len(values[r - 1]) for r in rows if r - 1 < len(values)),
                default=0)
    out = []
    for col in range(1, width + 1):
        boxes, other = 0, 0
        for r in rows:
            row = values[r - 1] if r - 1 < len(values) else []
            v = (row[col - 1] if col - 1 < len(row) else "").strip().upper()
            if v in ("TRUE", "FALSE"):
                boxes += 1
            elif v:
                other += 1
        if boxes >= MIN_BOXES and not other:
            out.append(col)
    return out


def runs(cols: List[int]) -> List[Tuple[int, int]]:
    """[3,4,5,9] -> [(3,5),(9,9)]"""
    out: List[Tuple[int, int]] = []
    for c in sorted(cols):
        if out and c == out[-1][1] + 1:
            out[-1] = (out[-1][0], c)
        else:
            out.append((c, c))
    return out


def rule_for(sheet_id: int, first: int, last: int, n_rows: int) -> Dict:
    return {
        "ranges": [{"sheetId": sheet_id, "startRowIndex": 0,
                    "endRowIndex": n_rows, "startColumnIndex": first - 1,
                    "endColumnIndex": last}],
        "booleanRule": {
            "condition": {"type": "CUSTOM_FORMULA", "values": [
                {"userEnteredValue": f"={_col_letter(first)}1=TRUE"}]},
            "format": {"backgroundColor": LIGHT_GREEN,
                       "textFormat": {"foregroundColor": DARK_GREEN}},
        },
    }


def _is_ours(rule: Dict) -> Optional[Tuple[int, int]]:
    """(first, last) columns of one of OUR rules, else None."""
    b = rule.get("booleanRule") or {}
    cond = b.get("condition") or {}
    vals = cond.get("values") or [{}]
    f = str(vals[0].get("userEnteredValue", ""))
    fg = ((b.get("format") or {}).get("textFormat") or {}).get("foregroundColor") or {}
    if cond.get("type") != "CUSTOM_FORMULA" or not f.endswith("1=TRUE"):
        return None
    if round(fg.get("red", 0), 3) != round(DARK_GREEN["red"], 3) or \
            round(fg.get("green", 0), 3) != round(DARK_GREEN["green"], 3):
        return None
    rg = (rule.get("ranges") or [{}])[0]
    return rg.get("startColumnIndex", 0) + 1, rg.get("endColumnIndex", 0)


def ensure(ws, values: Optional[List[List[str]]] = None, *,
           dry_run: bool = False, log=print) -> Dict:
    """Make `ws` carry the ticked-is-green rule over its checkbox columns.
    -> {'status': 'present'|'added'|'would_add'|'no_boxes', 'columns': [...]}"""
    values = values if values is not None else ws.get_all_values()
    want = runs(checkbox_columns(values))
    if not want:
        return {"status": "no_boxes", "columns": []}
    n_rows = len(values) + EXTRA_ROWS
    sh = ws.spreadsheet
    meta = sh.fetch_sheet_metadata(params={
        "fields": "sheets(properties(sheetId),conditionalFormats)"})
    sheet = next(s for s in meta["sheets"]
                 if s["properties"]["sheetId"] == ws.id)
    have = [(i, _is_ours(r)) for i, r in
            enumerate(sheet.get("conditionalFormats") or [])]
    ours = [(i, span) for i, span in have if span]
    letters = [f"{_col_letter(a)}:{_col_letter(b)}" for a, b in want]
    if sorted(span for _, span in ours) == sorted(want):
        return {"status": "present", "columns": letters}
    if dry_run:
        return {"status": "would_add", "columns": letters}
    reqs: List[Dict] = [{"deleteConditionalFormatRule": {"sheetId": ws.id,
                                                         "index": i}}
                        for i, _ in sorted(ours, reverse=True)]
    reqs += [{"addConditionalFormatRule": {
        "rule": rule_for(ws.id, a, b, n_rows), "index": 0}} for a, b in want]
    sh.batch_update({"requests": reqs})
    log(f"OBCL '{ws.title}': ticked box = green on {', '.join(letters)}")
    return {"status": "added", "columns": letters}
