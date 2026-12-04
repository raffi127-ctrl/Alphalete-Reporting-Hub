"""The New Starts boxes' dropdowns = a COPY of the roster's, colors included.

Eve 2026-12-04: "que siempre los desplegables de estas secciones se vean igual
que los de arriba". Every box column titled like a roster row-1 column (Team,
Campaign...) gets the roster's dropdown pasted onto its data rows.

COPIED, NEVER WRITTEN. The API can't read or send a dropdown's chip colors
(see checks.check_campaign): a rule written with setDataValidation turns every
label grey. copyPaste PASTE_DATA_VALIDATION is the same copy a person does by
hand, so the colors come along. The source is a VISIBLE roster row: copyPaste
refuses a range with a row the filter hides.

What counts as "different" is the rule as the API shows it (type, list,
strict). A colors-only difference can't be seen; --force copies anyway.

    python -m automations.sales_board_fixer.box_dropdowns --tab "Sales Board WE 12.6"
    python -m automations.sales_board_fixer.box_dropdowns --tab "..." --apply [--force]
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Dict, List, Optional, Tuple

from automations.sales_board_fixer import checks as K

BOX_HEADER = "classroom"        # col C of every box's header row
BOX_TITLE = "new starts"        # 'New Starts/Raf', 'New Starts - El Paso'


def _norm(x) -> str:
    return " ".join(str(x or "").split()).lower()


def boxes(values) -> List[Tuple[int, int, int]]:
    """[(header row, first data row, last data row)] for every New Starts box.
    A box runs to the row before the next box's title, or to the end."""
    heads = [r for r in range(1, len(values) + 1)
             if _norm(K._g(values, r, 3)) == BOX_HEADER]
    out = []
    for h in heads:
        first = h + 1
        while first <= len(values) and "roll call" in {_norm(x) for x in values[first - 1]}:
            first += 1
        last = len(values)
        for r in range(first, len(values) + 1):
            if _norm(K._g(values, r, 3)).startswith(BOX_TITLE):
                last = r - 1
                break
        if last >= first:
            out.append((h, first, last))
    return out


def pairs(values, header_row: int) -> List[Tuple[str, int, int]]:
    """[(label, roster col, box col)] -- box headers also on the roster's row 1."""
    row1: Dict[str, int] = {}
    for c, x in enumerate(values[0] if values else [], 1):
        row1.setdefault(_norm(x), c)
    out = []
    for c, x in enumerate(values[header_row - 1], 1):
        k = _norm(x)
        if k and k != BOX_HEADER and k in row1:
            out.append((" ".join(str(x).split()), row1[k], c))
    return out


def _rule(cell: dict) -> Optional[str]:
    dv = (cell or {}).get("dataValidation")
    if not dv:
        return None
    return json.dumps({"c": dv.get("condition"), "s": dv.get("strict", False)},
                      sort_keys=True)


def _column(sh, title: str, col: int, r0: int, r1: int, rows_meta=False):
    letter = K.a1(1, col)[:-1]
    fields = "sheets(data(rowData(values(dataValidation))%s))" % (
        ",rowMetadata(hiddenByFilter,hiddenByUser)" if rows_meta else "")
    m = sh.fetch_sheet_metadata({"includeGridData": True, "fields": fields,
                                 "ranges": ["'%s'!%s%d:%s%d" % (title, letter, r0, letter, r1)]})
    d = m["sheets"][0]["data"][0]
    cells = [((rd.get("values") or [{}])[0]) for rd in d.get("rowData", [])]
    cells += [{}] * (r1 - r0 + 1 - len(cells))
    return cells, d.get("rowMetadata", [])


def plan(sh, title: str, values, force: bool = False) -> List[dict]:
    """[{label, src row, src col, box col, rows, why}] -- one per box column to copy."""
    if not values or not K.is_board(values):
        return []
    first, last = K.block_rows(values)
    out = []
    for h, b0, b1 in boxes(values):
        for label, rcol, bcol in pairs(values, h):
            src, meta = _column(sh, title, rcol, first, last, rows_meta=True)
            pick = None
            for i, cell in enumerate(src):
                hid = meta[i] if i < len(meta) else {}
                if _rule(cell) and K.name_at(values, first + i) \
                        and not hid.get("hiddenByFilter") and not hid.get("hiddenByUser"):
                    pick = (first + i, _rule(cell))
                    break
            if not pick:
                continue                    # the roster has no dropdown there
            box, _ = _column(sh, title, bcol, b0, b1)
            off = [b0 + i for i, c in enumerate(box) if _rule(c) != pick[1]]
            if off or force:
                out.append({"label": label, "src_row": pick[0], "src_col": rcol,
                            "box_col": bcol, "rows": (b0, b1), "header": h,
                            "why": ("%d celdas distintas" % len(off)) if off else "forzado"})
    return out


def requests(sheet_id: int, todo: List[dict]) -> List[dict]:
    reqs = []
    for t in todo:
        r, c = t["src_row"], t["src_col"]
        b0, b1 = t["rows"]
        reqs.append({"copyPaste": {
            "source": {"sheetId": sheet_id, "startRowIndex": r - 1, "endRowIndex": r,
                       "startColumnIndex": c - 1, "endColumnIndex": c},
            "destination": {"sheetId": sheet_id, "startRowIndex": b0 - 1, "endRowIndex": b1,
                            "startColumnIndex": t["box_col"] - 1, "endColumnIndex": t["box_col"]},
            "pasteType": "PASTE_DATA_VALIDATION"}})
    return reqs


def do_tab(sh, title: str, apply: bool, force: bool = False, label: str = "") -> int:
    ws = sh.worksheet(title)
    values = ws.get_all_values()
    todo = plan(sh, title, values, force=force)
    for t in todo:
        print("%s%s: desplegable %r del cuadro (fila %d, col %s, filas %d-%d) <- roster %s -- %s"
              % (label, title, t["label"], t["header"], K.a1(1, t["box_col"])[:-1],
                 t["rows"][0], t["rows"][1], K.a1(t["src_row"], t["src_col"]), t["why"]))
    if not todo:
        print("%s%s: desplegables del cuadro New Starts = los de arriba -- OK" % (label, title))
    if apply and todo:
        sh.batch_update({"requests": requests(ws.id, todo)})
        print("  copiados: %d" % len(todo))
    return len(todo)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tab", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="copiar aunque la lista ya coincida (colores)")
    a = ap.parse_args(argv)
    from automations.sales_board_fixer.run import SHEET_ID, _book
    do_tab(_book(SHEET_ID), a.tab, a.apply, a.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
