"""Field Status label colors on our Sales Board, copied from ONE model cell.

The purple of '1st Wk' is the color of the dropdown's label. The API can't
read it: a purple cell and a plain-white one come back identical, so no other
check ever sees the difference (Eve 2026-12-05: "1st Wk in some purple, in
others white, every day"). copyPaste PASTE_DATA_VALIDATION carries the colors,
so every run the model cell's dropdown is pasted over every visible row of the
column -- the same thing a person does by hand.

The model is a rep Eve picked (Nathan Haskins, 2026-12-05), found by NAME, never
by row. If he is not on the board, or his dropdown is not the column's list,
nothing is pasted and the report says to pick another model.

Rows the filter hides are skipped: a paste onto a hidden row lands on the next
visible row (TOTALS, 2026-11-01). They get fixed on a run with them visible.
"""
import json
from typing import List

from automations.sales_board_fixer import checks as K

MODEL_NAME = "Nathan Haskins"
COLUMNS = ("field status",)


def _col(values, header: str) -> int:
    for row in values[:3]:
        for c, x in enumerate(row, 1):
            if " ".join(str(x).split()).lower() == header:
                return c
    return 0


def _rule(rules, r: int, c: int):
    row = rules[r - 1] if r - 1 < len(rules) else []
    return row[c - 1] if c - 1 < len(row) else None


def check(tab: str, sheet_id: int, values, rules, hidden=frozenset(),
          model_name: str = MODEL_NAME) -> List[K.Finding]:
    first, last = K.block_rows(values)
    model = next((r for r in range(first, last + 1)
                  if " ".join(K.name_at(values, r).split()).lower()
                  == " ".join(model_name.split()).lower()), None)
    out = []
    for header in COLUMNS:
        c = _col(values, header)
        if not c:
            continue
        label = K.header(values, c)
        if model is None or model in hidden or not _rule(rules, model, c):
            why = ("no está en el board" if model is None else
                   "su fila está oculta por el filtro" if model in hidden else
                   "su celda no tiene desplegable")
            out.append(K.Finding("chip_model_missing", tab, K.col_letter(c),
                                 "%s, columna %s: %s %s" % (K.KIND_LABEL["chip_model_missing"],
                                                           label, model_name, why)))
            continue
        top = json.dumps(_rule(rules, model, c), sort_keys=True)
        for r in range(first, last + 1):
            if r == model or r in hidden:
                continue
            cur = _rule(rules, r, c)
            # only cells that already carry the SAME list: a missing or
            # different dropdown is check_dropdowns' to report
            if not cur or json.dumps(cur, sort_keys=True) != top:
                continue
            out.append(K.Finding(
                "chip_model", tab, K.a1(r, c),
                "%s, columna %s" % (K.KIND_LABEL["chip_model"], label),
                row=r, name=K.name_at(values, r), before="colores sin verificar",
                after="colores de %s" % model_name,
                request={"copyPaste": {
                    "source": K._cell_range(sheet_id, model, c),
                    "destination": K._cell_range(sheet_id, r, c),
                    "pasteType": "PASTE_DATA_VALIDATION"}}))
    return out
