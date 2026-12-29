"""What the Salesboard Fixer looks for -- pure functions over one tab.

Raf, 2026-10-06 (Slack, "Lucy Salesboard fixer"): *"a Lucy AI that audits
people's sales boards and fixes things"* -- conditional formatting, an X typed
over a formula, formulas messed up, rows added incorrectly. Eve, 2026-10-07:
"formatting" includes the FONT and the FONT SIZE, which break all the time; an
X/T that comes from the Roll Call is never erased, and an X/T in the Int cell
with the Roll Call empty is fixed by filling the ROLL CALL, so the board
corrects itself.

Nothing here reads or writes a sheet. Every check takes plain grids and returns
`Finding`s; a finding that knows its safe fix carries the exact write
(`value` for a cell, `request` for a batchUpdate). run.py does the I/O.

HOW "WRONG" IS DECIDED. Never against a remembered layout -- the board drifts
columns every week. Each column of the rep block is compared with ITSELF: if
70%+ of its rows carry the same formula (rows normalised to offsets) or the
same font, that is what the column is supposed to hold, and the odd ones out
are the findings. A column with no clear majority produces nothing: there is
no "correct" to put back, so the fixer does not guess.
"""
from __future__ import annotations

import collections
import json
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from automations.rep_sales_fill import board as B

MAJORITY = 0.70          # share of the block a pattern needs to count as "the" one
MIN_ROWS = 5             # never infer a pattern from fewer rows than this
ROW_ADDED_MIN = 5        # a row missing this many formulas was added by hand

# Roll Call value to type when the Int cell carries the status and the Roll
# Call is empty (Eve 2026-10-07: X -> "Off"; T stays "T").
ROLL_CALL_FOR = {"X": "Off", "T": "T"}

ERRORS = ("#REF!", "#N/A", "#DIV/0!", "#VALUE!", "#NAME?", "#ERROR!", "#NUM!")

KIND_LABEL = {
    "campaign_blank": "Campaign vacía: puesta según lo vendido",
    "x_over_formula": "X/letra escrita encima de una fórmula",
    "typed_over_formula": "número escrito a mano encima de una fórmula",
    "missing_formula": "fórmula borrada",
    "different_formula": "fórmula distinta a la del resto de la columna",
    "row_added_wrong": "fila agregada sin las fórmulas",
    "error_value": "celda con error",
    "font": "fuente / tamaño de letra distinto",
    "number_format": "formato de número distinto (%, decimales)",
    "borders": "bordes distintos al resto de la columna",
    "dropdown_missing": "columna con desplegable: esta fila tiene texto sin desplegable",
    "dropdown_different": "desplegable con otra lista que el resto de la columna",
    "dropdown_value_off": "el texto de la celda no está en la lista del desplegable de la columna",
    "dropdown_mixed": "columna con dos listas de desplegable distintas (hay que elegir una)",
    "dropdown_wrong_list": "desplegable con otras opciones que las que lleva esa columna",
    "dropdown_list_changed": "la columna entera tiene otras opciones que la semana pasada (¿a propósito?): solo aviso",
    "style": "negrita / centrado distinto",
    "roll_call_blank": "X/T en Int con la Roll Call vacía",
    "cf_broken": "regla de formato condicional rota (#REF!)",
    "cf_foreign": "regla de formato condicional que apunta fuera de la tab",
    "cf_duplicate": "regla de formato condicional repetida",
    "cf_self": "regla de 'ya está puesto' que se cuenta a sí misma (tacha a cualquiera)",
    "cf_strike_stray": "tachado de Car Rides pegado sobre los autos (tacha nombres ya puestos)",
    "cf_stray_cell": "regla de color pegada en una celda suelta (no la tiene el resto de la columna)",
    "background_shift": "colores de fondo corridos una columna en esta fila",
    "dropdown_blank_paint": "celda vacía de un desplegable con color viejo: vuelve a blanco",
    "chip_model": "colores del desplegable re-pegados de la celda modelo (la API no ve los colores)",
    "chip_model_missing": "no se pudo usar la celda modelo de colores: elegir otra",
    "baked_cf_paint": "color del formato condicional pintado fijo en la celda (X / número quedan rojos): vuelve a blanco",
    "stray_format": "resto suelto fuera de las tablas",
    "chip_color": "color del desplegable distinto al del resto de la columna",
    "chip_color_week": "la columna entera cambió el color de esa palabra desde la semana pasada: solo aviso",
    "checkbox_leftover": "quedó TRUE del checkbox viejo: pasa a la palabra del desplegable",
    "cf_short": "formato condicional que no llega a las últimas filas",
    "cf_fragmented": "regla de formato condicional partida en muchas copias",
    "cf_row_shift": "color de estado que pinta la fila de al lado, no la del rep",
    "cf_week_tag": "color de Wk 2 / Wk 3 que no pinta: la regla busca '(Wk 2)' y acá escriben 'Wk2'",
    "day_stats_formula": "fila de resumen del día (en el campo / en el board) con otra fórmula que los demás días",
    "day_formula_differs": "un día con otra fórmula que los demás días en la misma fila",
    "status_word": "la fórmula busca un estado que no existe en Field Status (nunca se cumple)",
    "last_week_stale": "LAST/PRIOR WEEK o historial con números viejos (entraron ventas después de copiarlos)",
    "team_totals_range": "total de equipos que no suma a todos los equipos",
    "day_stats_wrong": "fila de resumen del día no cuenta a los reps que vendieron o golpearon",
    "filter_short": "el filtro/orden no cubre las columnas del rep",
    "lineup_short": "Line Up: la lista de nombres no termina en la fila arriba de TOTALS del Sales Board",
    "lineup_old_week": "Line Up: la lista de nombres lee una semana vieja, no el board en uso",
    "mirror_link": "Stations: celda que no copia la misma celda de la Line Up",
    "mirror_header": "Stations: título distinto al de la Line Up",
    "start_date_moved": "Start Date de otro rep (quedó atrás al ordenar)",
    "days_formula": "# Days Worked sin fórmula o apuntando a otra fila",
    "lane_formula_lost": "Lanes: fórmula de un carril borrada o rota",
    "lane_col_moved": "Lanes: el Sales Board movió una columna que el carril lee",
    "lane_range": "Lanes: carril leyendo otra semana o cortando antes de TOTALS",
    "lane_week": "Lanes: pasó a la semana nueva",
    "lane_extra_lost": "Lanes: fórmula de la fila de carriles borrada (col M)",
    "lane_spill_blocked": "Lanes: algo escrito debajo de un carril (lo deja en blanco)",
    "lane_threshold": "Lanes: el corte de la fórmula no es el del título",
    "lane_twin_differs": "Lanes: Current Week y Last week filtran distinto",
    "tab_name_space": "Nombre de tab con un espacio de más (una fórmula por fecha no la encuentra)",
    "date_wrong": "Fechas de la semana mal en el board (días o título)",
}


@dataclass
class Finding:
    kind: str
    tab: str
    where: str                       # A1, or "regla N" for conditional formats
    detail: str
    row: Optional[int] = None
    name: str = ""
    before: str = ""
    after: str = ""
    value: Optional[str] = None      # cell write (USER_ENTERED), when fixable
    request: Optional[dict] = None   # batchUpdate request, when fixable
    extra: dict = field(default_factory=dict)

    @property
    def fixable(self) -> bool:
        return self.value is not None or self.request is not None

    def as_dict(self) -> dict:
        d = {k: getattr(self, k) for k in
             ("kind", "tab", "where", "detail", "row", "name", "before", "after")}
        d["label"] = KIND_LABEL.get(self.kind, self.kind)
        d["fixable"] = self.fixable
        return d


# --- helpers ---------------------------------------------------------------

def col_letter(c: int) -> str:
    s = ""
    while c > 0:
        c, rem = divmod(c - 1, 26)
        s = chr(65 + rem) + s
    return s


def col_index(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def a1(r: int, c: int) -> str:
    return "%s%d" % (col_letter(c), r)


def _g(grid, r, c) -> str:
    return B.cell(grid, r, c)


# A cell reference. Function names like LOG10 would match too, which is why
# the lookbehind refuses a preceding letter and the lookahead refuses "(".
REF = re.compile(r"(?<![A-Za-z_$])(\$?)([A-Z]{1,3})(\$?)(\d+)(?![\d(A-Za-z_])")


def _split_quotes(f: str) -> List[Tuple[bool, str]]:
    """[(is_literal, text)] -- string literals are never rewritten."""
    out, buf, inq = [], "", False
    for ch in f:
        if ch == '"':
            if inq:
                out.append((True, buf + ch)); buf = ""
            else:
                if buf:
                    out.append((False, buf))
                buf = ch
            inq = not inq
        else:
            buf += ch
    if buf:
        out.append((inq, buf))
    return out


def normalize(formula: str, row: int) -> str:
    """'=SUM(AO12,AZ12)' on row 12 -> '=SUM(AO{+0},AZ{+0})'. Absolute rows
    ($4) are kept literally."""
    def sub(m):
        d1, col, d2, num = m.groups()
        if d2:
            return m.group(0)
        return "%s%s{%+d}" % (d1, col, int(num) - row)
    return "".join(t if lit else REF.sub(sub, t) for lit, t in _split_quotes(formula))


def denormalize(pattern: str, row: int) -> str:
    return re.sub(r"\{([+-]\d+)\}", lambda m: str(row + int(m.group(1))), pattern)


def _cell_pattern(formula: str, row: int) -> str:
    f = str(formula if formula is not None else "")
    if f.startswith("="):
        return normalize(f, row)
    return "" if f.strip() == "" else "<typed>"


# --- layout ----------------------------------------------------------------
# Our board keeps the names in col C; the owners' All-in-One boards (2026-10-12)
# keep them in col B and spell Tuesday 'TUE'. So the layout is READ off the
# tab, never assumed.

DAY_WORDS = {"MON": "Monday", "TUE": "Tuesday", "TUES": "Tuesday", "WED": "Wednesday",
             "THU": "Thursday", "THUR": "Thursday", "THURS": "Thursday", "FRI": "Friday",
             "SAT": "Saturday", "SUN": "Sunday"}
SUB_WORDS = {"APPS", "UNITS", "INT"}   # B2B boards say Units (Eveliz, 2026-10-14)


@dataclass(frozen=True)
class Layout:
    name_col: int        # the rep names (and the TOTALS row label)
    day_row: int         # MON / TUE / ... banners
    sub_row: int         # Apps / Int / ... sub-headers
    last: int            # last rep row (the row above TOTALS)


_LAYOUT: Dict[int, Tuple[object, Layout]] = {}


def layout(values) -> Layout:
    """Where this tab keeps its names, banners and sub-headers.
    sub_row = first of rows 1-6 with Apps/Int headers; day_row = the row above
    it with day banners; name_col = the column (A-E) whose cell says TOTALS
    under the sub-header. Falls back to our board's layout."""
    hit = _LAYOUT.get(id(values))
    if hit and hit[0] is values:
        return hit[1]
    sub = next((r for r in range(1, min(6, len(values)) + 1)
                if sum(1 for x in values[r - 1]
                       if " ".join(str(x).split()).upper() in SUB_WORDS) >= 2), B.SUB_ROW)
    day = next((r for r in range(1, sub)
                if any(str(x).strip().upper() in DAY_WORDS for x in values[r - 1])), B.DAY_ROW)
    name_col, last = B.NAME_COL, len(values)
    for r in range(sub + 1, len(values) + 1):
        c = next((c for c in range(1, 6) if _g(values, r, c).strip().upper() in ("TOTALS", "TOTAL")), None)
        if c:
            name_col, last = c, r - 1
            break
    else:
        # Eveliz's B2B board (2026-10-14) has no TOTALS label: its totals row
        # is blank in the name column. Names sit left of the first day banner;
        # the block ends at the first blank name.
        first_day = next((c for c in range(1, len(values[day - 1]) + 1)
                          if _g(values, day, c).strip().upper() in DAY_WORDS), 0)
        # Drew's NDS board (2026-10-19) has no TOTALS label either, and keeps
        # 12 week-total columns between the names (B) and MON: there the
        # names are the first column of A-E that holds text, not a number.
        if 1 < first_day <= 6 and _g(values, sub + 1, first_day - 1).strip():
            col = first_day - 1
        else:
            col = next((c for c in range(1, 6)
                        if re.search(r"[A-Za-z]", _g(values, sub + 1, c))), 0)
        if col:
            name_col = col
            last = next((r - 1 for r in range(sub + 1, len(values) + 1)
                         if not _g(values, r, name_col).strip()), len(values))
    lay = Layout(name_col, day, sub, last)
    _LAYOUT.clear()                     # one tab at a time
    _LAYOUT[id(values)] = (values, lay)
    return lay


def is_board(values) -> bool:
    """A sales board: Apps/Int sub-headers, day banners and a TOTALS row."""
    if not values:
        return False
    lay = layout(values)
    return lay.last < len(values) and bool(day_blocks(values))


def day_blocks(values) -> Dict[str, Dict[str, int]]:
    """{weekday: {header (lower case): column}} -- every sub-header under each
    day banner, up to the next banner."""
    lay = layout(values)
    width = max((len(r) for r in values[:lay.sub_row]), default=0)
    starts = [(c, DAY_WORDS[_g(values, lay.day_row, c).strip().upper()])
              for c in range(1, width + 1)
              if _g(values, lay.day_row, c).strip().upper() in DAY_WORDS]
    out: Dict[str, Dict[str, int]] = {}
    for i, (start, day) in enumerate(starts):
        end = starts[i + 1][0] - 1 if i + 1 < len(starts) else width
        cols: Dict[str, int] = {}
        for c in range(start, end + 1):
            h = " ".join(_g(values, lay.sub_row, c).split()).lower()
            if h and h not in cols:
                cols[h] = c
        if cols:
            out[day] = cols
    return out


def name_at(values, r: int) -> str:
    return _g(values, r, layout(values).name_col).strip()


def block_rows(values) -> Tuple[int, int]:
    """(first, last) row of the rep block: under the sub-header, above TOTALS."""
    lay = layout(values)
    return lay.sub_row + 1, lay.last


def header(values, c: int) -> str:
    h = " ".join(_g(values, layout(values).sub_row, c).split())
    return h or col_letter(c)


# --- formulas --------------------------------------------------------------

def check_formulas(tab: str, values, formulas) -> List[Finding]:
    """Formula columns of the rep block: anything that is not the column's
    formula. The fix writes the column's own formula, re-pointed at the row."""
    first, last = block_rows(values)
    n = last - first + 1
    if n < MIN_ROWS:
        return []
    width = max(len(r) for r in formulas[first - 1:last]) if formulas else 0
    name_col = layout(values).name_col
    rc_of = _roll_call_of_col(values)
    # '# Days Worked' belongs to tenure.py: it only goes on rows WITH a start
    # date (on an empty one it counts from 1899), which a column majority can't know
    skip = {c for c, v in enumerate(values[0] if values else [], 1)
            if " ".join(str(v).split()).lower() == "# days worked"}
    out: List[Finding] = []
    for c in range(1, width + 1):
        if c in skip:
            continue
        pats = {r: _cell_pattern(_g(formulas, r, c), r) for r in range(first, last + 1)}
        top, hits = collections.Counter(pats.values()).most_common(1)[0]
        if not top.startswith("=") or hits < max(MIN_ROWS, MAJORITY * n):
            continue
        for r, p in pats.items():
            if p == top or not _inside(top, r, first, last):
                continue
            # an empty row with no rep is a spacer (Isaiah splits teams with
            # them), not a row that lost its formulas
            if p == "" and not name_at(values, r):
                continue
            # the '#' column left of the names: some owners number it by hand
            # (Cody, 2026-10-12) -- a typed number there is theirs; only a
            # broken chain (#REF!, pointing at the wrong row) gets fixed
            if p == "<typed>" and c < name_col:
                continue
            raw = _g(formulas, r, c)
            shown = _g(values, r, c).strip()
            # STF (Straight to Field) counts like 'Here', but the rep rarely
            # makes it out, so Alisson types X over that day's cell. That X
            # stays (Raf + Eve 2026-11-30): "si marcan STF ... lucy fixer no
            # corrije si luego ve 'x'".
            if (p == "<typed>" and str(raw).strip().upper() == "X" and c in rc_of
                    and _g(values, r, rc_of[c]).strip().upper() in STF_WORDS):
                continue
            if p == "":
                kind = "missing_formula"
            elif p == "<typed>":
                kind = "x_over_formula" if B.is_status(raw) else "typed_over_formula"
            else:
                kind = "different_formula"
            out.append(Finding(
                kind, tab, a1(r, c), "%s, columna %s" % (KIND_LABEL[kind], header(values, c)),
                row=r, name=name_at(values, r),
                before=str(raw)[:120] if raw != "" else "(vacía)",
                after=denormalize(top, r)[:120], value=denormalize(top, r)))
    return _group_added_rows(out)


def normalize_cols(formula: str, col: int) -> str:
    """'=SUMIF($DQ$4:$DQ$73,"<>RT",D4:D73)' in col D -> relative columns as
    offsets ('[+0]4'), rows kept: the same formula dragged along a row."""
    def sub(m):
        d1, letters, d2, num = m.groups()
        if d1:
            return m.group(0)
        return "[%+d]%s%s" % (col_index(letters) - col, d2, num)
    return "".join(t if lit else REF.sub(sub, t) for lit, t in _split_quotes(formula))


def denormalize_cols(pattern: str, col: int) -> str:
    return re.sub(r"\[([+-]\d+)\]", lambda m: col_letter(col + int(m.group(1))), pattern)


def _typed_number(raw) -> bool:
    s = str(raw if raw is not None else "").strip().replace(",", "").lstrip("$").rstrip("%")
    if not s or s.startswith("="):
        return False
    try:
        float(s)
        return True
    except ValueError:
        return False


def check_outside_block(tab: str, values, formulas) -> List[Finding]:
    """The rest of the tab -- TOTALS, the stats under it, the Teams block
    (Eve, 2026-10-26: Mindset Engine 'Total Units' was a typed 75 for weeks;
    "Lucy fixer debe revisar toda la tab"). No column majority there: a typed
    number is put back only when the cells on BOTH sides (or two in a row on
    one side), above/below or left/right, carry the same formula. Neighbours
    in the rep block don't count -- TOTALS is not one more rep row."""
    first, last = block_rows(values)
    out: List[Finding] = []

    def vert(r, c):
        if first <= r <= last or r < 1:
            return None
        f = str(_g(formulas, r, c))
        return normalize(f, r) if f.startswith("=") else None

    def horiz(r, c):
        if c < 1:
            return None
        f = str(_g(formulas, r, c))
        return normalize_cols(f, c) if f.startswith("=") else None

    def side(get, r, c, dr, dc):
        """The first two formula patterns past any typed numbers that way --
        a whole run typed over (Teams 'LAST WEEK', 5 rows frozen for weeks)
        is fixed in one pass, not one cell per morning."""
        while 1 <= r <= len(formulas) and _typed_number(_g(formulas, r, c)):
            if first <= r <= last:
                return None, None
            r, c = r + dr, c + dc
        return get(r, c), get(r + dr, c + dc)

    def agree(get, r, c, dr, dc):
        a, a2 = side(get, r - dr, c - dc, -dr, -dc)
        b, b2 = side(get, r + dr, c + dc, dr, dc)
        for p, q in ((a, b), (a, a2), (b, b2)):
            if p and p == q:
                return p
        return None

    for r in range(1, len(formulas) + 1):
        if first <= r <= last:
            continue
        for c in range(1, len(formulas[r - 1]) + 1):
            raw = _g(formulas, r, c)
            if not _typed_number(raw):
                continue
            pat = agree(vert, r, c, 1, 0)
            fix = denormalize(pat, r) if pat else None
            if not fix:
                pat = agree(horiz, r, c, 0, 1)
                fix = denormalize_cols(pat, c) if pat else None
            if not fix:
                continue
            label = " ".join(str(_g(values, r, layout(values).name_col)).split()) \
                or " ".join(str(_g(values, r, layout(values).name_col - 1)).split())
            out.append(Finding(
                "typed_over_formula", tab, a1(r, c),
                "%s, fila %s" % (KIND_LABEL["typed_over_formula"], label or r),
                row=r, name=label, before=str(raw)[:120], after=fix[:120], value=fix))
    return out


def _inside(pattern: str, row: int, first: int, last: int) -> bool:
    """False when the column's formula, put on `row`, would point at a row
    outside the rep block -- the first rank cell is a typed 1 because
    `=B3+1` there would add 1 to the header."""
    return all(first <= row + int(o) <= last
               for o in re.findall(r"\{([+-]\d+)\}", pattern) if int(o) != 0)


def _group_added_rows(found: List[Finding]) -> List[Finding]:
    """A row missing formulas in many columns was pasted/inserted by hand --
    say so once per row instead of N separate lines (the fixes stay)."""
    per_row = collections.Counter(f.row for f in found if f.kind == "missing_formula")
    for f in found:
        if f.kind == "missing_formula" and per_row[f.row] >= ROW_ADDED_MIN:
            f.kind = "row_added_wrong"
            f.extra["missing_in_row"] = per_row[f.row]
    return found


def _no_rows(pattern: str) -> str:
    return re.sub(r"(\[[+-]\d+\]\$?)\d+", r"\1", pattern)


REP_ROW = re.compile(r"\breps?\b", re.I)
DAY_MAJORITY = 4         # days that must share a formula before an odd day is fixed


def check_day_rows(tab: str, values, formulas) -> List[Finding]:
    """Under the rep list every day block repeats the same row of formulas --
    TOTALS, 'Rolled a Zero', '% on the Board', the Teams lines (Eve 2026-10-30:
    'formulas pisadas con numeros' -- WE 10.25 Tuesday 'Rolled a Zero' counted
    zeros while the other six days did field - board). Same cell in each day,
    compared day to day: when 4+ days share one formula and are the majority,
    a day with a typed number or another formula gets it back (its own
    columns). A blank day is left alone -- some boards stop at Saturday."""
    first, last = block_rows(values)
    starts = sorted(min(cols.values()) for cols in day_blocks(values).values())
    counts = set(_stat_rows(values).values())
    broken = any(_overcounts(values, r, starts) for r in counts)
    if len(starts) < DAY_MAJORITY:
        return []
    width = min(b - a for a, b in zip(starts, starts[1:]))
    lay = layout(values)
    out: List[Finding] = []
    for r in range(lay.sub_row + 1, len(formulas) + 1):
        if first <= r <= last:
            continue
        label = " ".join(str(_g(values, r, lay.name_col)).split()) or str(r)
        # a rep count that overcounts means the days' own formulas are the broken
        # ones: every 'Reps ...' row of that board is left as typed, reported only
        if (r in counts or broken and REP_ROW.search(label)) and                 (broken or _overcounts(values, r, starts)):
            continue
        for off in range(width):
            cells = [(c + off, str(_g(formulas, r, c + off))) for c in starts]
            pats = {c: normalize_cols(x, c) for c, x in cells if x.startswith("=")}
            if not pats:
                continue
            top, hits = collections.Counter(pats.values()).most_common(1)[0]
            if hits < max(DAY_MAJORITY, len(starts) // 2 + 1):
                continue
            for c, raw in cells:
                if c in pats:
                    # =SUM(U6:U113) vs =SUM(U4:U113): only where the range
                    # starts -- same total, and moving it up could pull a
                    # header date into the sum (Drew, 2026-10-30)
                    if pats[c] == top or _no_rows(pats[c]) == _no_rows(top):
                        continue
                    kind = "day_formula_differs"
                elif _typed_number(raw):
                    kind = "typed_over_formula"
                else:
                    continue
                fix = denormalize_cols(top, c)
                out.append(Finding(
                    kind, tab, a1(r, c), "%s, fila %s" % (KIND_LABEL[kind], label),
                    row=r, name=label, before=raw[:120], after=fix[:120], value=fix))
    return out


SAME_COL_RANGE = re.compile(
    r"(\$?)([A-Z]{1,3})(\$?)(\d+):(\$?)([A-Z]{1,3})(\$?)(\d+)(?![\d(A-Za-z_])")


def team_rows(values) -> Tuple[int, int, int]:
    """(first team, last team, totals row) of the Teams block, by label: under
    the 'Teams' header, down to the first '... TOTALS'. (0, 0, 0) without one."""
    name = layout(values).name_col
    _, last = block_rows(values)
    head = first = end = 0
    for r in range(last + 1, len(values) + 1):
        label = " ".join(str(_g(values, r, name)).split()).lower()
        if not head:
            head = r if label == "teams" else 0
        elif label.endswith(("totals", "total")):
            return (first, end, r) if first else (0, 0, 0)
        elif label:
            first, end = first or r, r
    return 0, 0, 0


def check_team_totals(tab: str, values, formulas) -> List[Finding]:
    """'Alphaletes TOTALS' adds up EVERY team above it (Eve 2026-12-19). When
    the teams are moved around its ranges drift and the top teams fall out
    without any error: WE 12.20 said 183 with 294 sold (Alphaletes left out),
    WE 12.6 was missing three teams. Only a range over the cell's own column
    and inside the Teams block is widened; the rest of the formula stays."""
    first, end, total = team_rows(values)
    if not total or total > len(formulas):
        return []
    label = " ".join(str(_g(values, total, layout(values).name_col)).split())
    out: List[Finding] = []
    for c in range(1, len(formulas[total - 1]) + 1):
        f = str(_g(formulas, total, c))
        if not f.startswith("="):
            continue

        def widen(m):
            d1, col, d2, lo, e1, col2, e2, hi = m.groups()
            lo, hi = int(lo), int(hi)
            if not (col_index(col) == col_index(col2) == c and first <= lo <= hi < total):
                return m.group(0)
            return "%s%s%s%d:%s%s%s%d" % (d1, col, d2, first, e1, col2, e2, max(hi, end))
        fixed = "".join(t if lit else SAME_COL_RANGE.sub(widen, t)
                        for lit, t in _split_quotes(f))
        if fixed != f:
            out.append(Finding("team_totals_range", tab, a1(total, c),
                               "%s, fila %s" % (KIND_LABEL["team_totals_range"], label),
                               row=total, name=label, before=f[:120], after=fixed[:120],
                               value=fixed))
    return out


STATUS_HEADER = "field status"


def check_status_words(tab: str, values, formulas) -> List[Finding]:
    """A formula that tests Field Status against a word nobody uses: the week
    column of our board said "<>1st Week" while the column says '1st Wk', so
    week-one reps were never left out of the week's field count (Eve
    2026-10-30). When the tab's other formulas test the same column with a
    word that IS used and starts the same way ('1st'), that word goes in."""
    col = next((c for c, x in enumerate(values[0] if values else [], 1)
                if " ".join(str(x).split()).lower() == STATUS_HEADER), 0)
    if not col:
        return []
    first, last = block_rows(values)
    used = {" ".join(_g(values, r, col).split()).lower()
            for r in range(first, last + 1) if _g(values, r, col).strip()}
    letters = col_letter(col)
    rx = re.compile(r'(\$?%s\$?\d+:\$?%s\$?\d+\s*(?:,\s*"<>|<>\s*"))([^"]*)(")' % (letters, letters))
    said = collections.Counter()
    for row in formulas:
        for f in row:
            if str(f).startswith("="):
                for m in rx.finditer(str(f)):
                    said[m.group(2)] += 1
    good = [w for w in said if w.lower() in used]
    out: List[Finding] = []
    for r, row in enumerate(formulas, 1):
        for c, f in enumerate(row, 1):
            f = str(f)
            if not f.startswith("=") or not rx.search(f):
                continue
            def swap(m):
                w = m.group(2)
                if not w or w.lower() in used:
                    return m.group(0)
                like = [g for g in good if g.split()[0].lower() == w.split()[0].lower()]
                return m.group(1) + like[0] + m.group(3) if len(like) == 1 else m.group(0)
            fixed = rx.sub(swap, f)
            if fixed != f:
                label = " ".join(str(_g(values, r, layout(values).name_col)).split()) or str(r)
                out.append(Finding("status_word", tab, a1(r, c),
                                   "%s, fila %s" % (KIND_LABEL["status_word"], label),
                                   row=r, name=label, before=f[:120], after=fixed[:120], value=fixed))
    return out


# --- the per-day summary rows under TOTALS ------------------------------------

STAT_ROWS = (("field", re.compile(r"in\s+the\s+field", re.I)),
             ("board", re.compile(r"on\s+the\s+board", re.I)))


def _num(x) -> Optional[float]:
    s = str(x if x is not None else "").strip().replace(",", "").rstrip("%")
    try:
        return float(s)
    except ValueError:
        return None


def _stat_rows(values) -> Dict[str, int]:
    """{'field': row, 'board': row} -- 'Total Reps in the Field' and 'Reps that
    got on the Board', found by label under TOTALS. '% of Reps on the Board' is
    a ratio, not a count: left out."""
    lay = layout(values)
    out: Dict[str, int] = {}
    for r in range(lay.last + 2, len(values) + 1):
        text = " ".join(" ".join(str(_g(values, r, c)).split())
                        for c in range(1, lay.name_col + 2))
        if "%" in text:
            continue
        for key, rx in STAT_ROWS:
            if key not in out and rx.search(text):
                out[key] = r
                break
    return out


def _overcounts(values, r: int, cols) -> bool:
    """A rep count on row r that says more reps than the board has names --
    Drew's 'Reps in the Field' (2026-10-30) counts the empty rows too: 108 every
    day, so he types Monday's real 12 by hand. Copying that formula over his
    number would put the 108 back."""
    first, last = block_rows(values)
    reps = sum(1 for x in range(first, last + 1) if name_at(values, x))
    return any((_num(_g(values, r, c)) or 0) > reps for c in cols)


def check_day_stats(tab: str, values, formulas) -> List[Finding]:
    """'Total Reps in the Field' / 'Reps that got on the Board', each day
    (Raf 2026-10-30: "the sales board isn't showing active reps selling").
    A day where reps sold or knocked but the row says 0 -- or says fewer in
    the field than on the board -- has a broken count. When the other days
    agree on one formula, the odd day gets it back (same formula, its own
    columns); when they don't, it's only reported. A day nobody has worked yet
    reads 0 on both sides and is never flagged."""
    rows = _stat_rows(values)
    if not rows:
        return []
    first, last = block_rows(values)
    days = [(d, cols.get("apps") or cols.get("units"), cols.get("tk"))
            for d, cols in day_blocks(values).items()]
    days = [x for x in days if x[1]]
    out: List[Finding] = []
    for key, r in rows.items():
        pats = {}
        for _d, c, _tk in days:
            f = str(_g(formulas, r, c))
            if f.startswith("="):
                pats[c] = normalize_cols(f, c)
        top, hits = (collections.Counter(pats.values()).most_common(1)[0]
                     if pats else (None, 0))
        if hits < max(3, len(days) // 2 + 1):
            top = None
        for day, c, tk in days:
            shown = _num(_g(values, r, c))
            if shown is None:
                continue
            reps = [x for x in range(first, last + 1) if name_at(values, x)]
            sold = sum(1 for x in reps if (_num(_g(values, x, c)) or 0) > 0)
            active = sum(1 for x in reps if (_num(_g(values, x, c)) or 0) > 0
                         or (tk and (_num(_g(values, x, tk)) or 0) > 0))
            on_board = _num(_g(values, rows["board"], c)) if "board" in rows else None
            if shown > len(reps):
                bad = True
                said = "%s dice %d, más que los %d reps del board" % (day, shown, len(reps))
            elif key == "field":
                bad = (active and not shown) or (on_board is not None and shown < on_board)
                said = "%s dice %d en el campo; %d reps vendieron o golpearon" % (day, shown, active)
            else:
                bad = sold and not shown
                said = "%s dice %d en el board; %d reps vendieron" % (day, shown, sold)
            if not bad:
                continue
            raw = _g(formulas, r, c)
            label = " ".join(str(_g(values, r, layout(values).name_col)).split())
            if top and pats.get(c) != top and not _overcounts(values, r, [x[1] for x in days]):
                fix = denormalize_cols(top, c)
                out.append(Finding("day_stats_formula", tab, a1(r, c),
                                   "%s (%s)" % (KIND_LABEL["day_stats_formula"], said),
                                   row=r, name=label, before=str(raw)[:120] or "(vacía)",
                                   after=fix[:120], value=fix))
            else:
                out.append(Finding("day_stats_wrong", tab, a1(r, c),
                                   "%s (%s)" % (KIND_LABEL["day_stats_wrong"], said),
                                   row=r, name=label, before=str(raw)[:120] or "(vacía)"))
    return out


def check_errors(tab: str, values, formulas) -> List[Finding]:
    """Error values anywhere on the tab. Reported; the rep-block ones are
    fixed by check_formulas when the column has a healthy majority."""
    out = []
    for r, row in enumerate(values, start=1):
        for c, v in enumerate(row, start=1):
            if str(v).strip() in ERRORS:
                out.append(Finding("error_value", tab, a1(r, c),
                                   "%s en %s" % (v, header(values, c)),
                                   row=r, name=name_at(values, r),
                                   before=str(_g(formulas, r, c))[:120]))
    return out


# --- line up name list -----------------------------------------------------

# 'Sales Board WE 10.25'!$C4:$C51 or COLTEN!B4:B38 -- tab, start col/row, end col/row
_BOARD_REF = re.compile(r"(?:'((?:[^']|'')+)'|([A-Za-z0-9_.]+))!"
                        r"(\$?)([A-Z]+)(\$?)(\d+):(\$?)([A-Z]+)(\$?)(\d+)")


def ref_tab(m) -> str:
    return m.group(1).replace("''", "'") if m.group(1) is not None else m.group(2)


def _name_list(f):
    """The match when the whole formula is a name list: ={'Board'!$C4:$C63}."""
    if not (isinstance(f, str) and f.replace(" ", "").startswith("={")
            and f.rstrip().endswith("}")):
        return None
    return _BOARD_REF.fullmatch(f.strip()[1:].strip()[1:-1].strip())


def check_lineup_names(tab: str, formulas, boards: Dict[str, Tuple[int, int, int]],
                       home: Optional[str] = None, keep=()) -> List[Finding]:
    """The Line Up's dropdowns read their names from a formula like
    ={'Sales Board WE 10.25'!$C4:$C51}. The board grows during the week; when
    that range stops above the last rep, whoever is below it drops out of the
    dropdown and shows the red "invalid" mark (Maud, 2026-10-22: it stopped
    at 51, the reps went to 63). Eve, same day: the range ALWAYS covers every
    rep -- it ends on the row right above TOTALS, and that goes for every
    owner with a Line Up.

    Owners' shapes (2026-10-22): one list (Atef, Cyrus, Salik, Jacob) or the
    list split over several columns (Miami: B4:B38, B39:B72, B73:B107) -- the
    piece that reaches lowest is the one that ends above TOTALS. And a list
    still reading an OLD week (Atef 'WE 10.11', Cyrus '5.18', Salik '10/5'
    while the board in use is another tab) moves to `home`, the board in use.

    Left alone: a list that doesn't start on the first rep (a team's slice,
    not "every rep"), one off the board's name column, and one reading a tab
    that is gone or isn't a board.
    boards: {board tab: (name column, first rep row, last rep row)}.
    keep: boards in use this run -- a list reading one of them never moves."""
    lists: Dict[str, list] = collections.defaultdict(list)
    for r, row in enumerate(formulas, start=1):
        for c, f in enumerate(row, start=1):
            m = _name_list(f)
            if m:
                lists[ref_tab(m)].append((r, c, f, m))
    out = []
    for src, items in lists.items():
        if src not in boards:
            continue
        col, first, _ = boards[src]
        if (min(int(m.group(6)) for *_, m in items) != first
                or any(col_index(m.group(4)) != col or col_index(m.group(8)) != col
                       for *_, m in items)):
            continue
        dest = home if home and home in boards and src not in keep else src
        dcol, _, last = boards[dest]
        low = max(items, key=lambda x: int(x[3].group(10)))
        if any(int(m.group(6)) > last or (x is not low and int(m.group(10)) > last)
               for x in items for m in [x[3]]):
            continue                      # the pieces don't fit the board in use
        for x in items:
            r, c, f, m = x
            name = ("'%s'" % dest.replace("'", "''")) if dest != src or m.group(1) is not None \
                else m.group(2)
            letters = col_letter(dcol)
            end = last if x is low else int(m.group(10))
            new = "={%s!%s%s%s%s:%s%s%s%d}" % (name, m.group(3), letters, m.group(5), m.group(6),
                                               m.group(7), letters, m.group(9), end)
            if new == f.strip():
                continue
            kind = "lineup_old_week" if dest != src else "lineup_short"
            why = ("lee '%s', el board en uso es '%s'" % (src, dest) if dest != src
                   else "termina en la fila %s, el último rep está en la %d"
                   % (m.group(10), last))
            out.append(Finding(kind, tab, a1(r, c), "%s: %s" % (KIND_LABEL[kind], why),
                               before=f, after=new, value=new))
    return out


# --- Stations = a mirror of the Line Up's pool ----------------------------

# ='Line up WE 12.6'!F48 -- one cell of another tab, nothing else
_CELL_REF = re.compile(r"=\s*(?:'((?:[^']|'')+)'|([A-Za-z0-9_.]+))!\$?([A-Z]+)\$?(\d+)\s*")
MIRROR_MIN = 20      # this many same-column links: the tab is a mirror, not a stray ref


def mirror_pattern(formulas):
    """(source tab, row offset, columns, first row, last row) when the tab's
    pool is cell-by-cell links to another tab, same column, one fixed row
    offset (Stations row 44 = Line Up row 45). None otherwise."""
    votes = collections.Counter()
    where = collections.defaultdict(list)
    for r, row in enumerate(formulas, start=1):
        for c, f in enumerate(row, start=1):
            m = _CELL_REF.fullmatch(str(f))
            if not m or col_index(m.group(3)) != c:
                continue
            src = m.group(1).replace("''", "'") if m.group(1) is not None else m.group(2)
            key = (src, int(m.group(4)) - r)
            votes[key] += 1
            where[key].append((r, c))
    if not votes:
        return None
    key, n = votes.most_common(1)[0]
    if n < MIRROR_MIN:
        return None
    cells = where[key]
    per_col = collections.Counter(c for _, c in cells)
    cols = sorted(c for c, k in per_col.items() if k >= MIRROR_MIN // 2)
    rows = [r for r, c in cells if c in cols]
    return key[0], key[1], cols, min(rows), max(rows)


def check_mirror(tab: str, values, formulas, source_values=None) -> List[Finding]:
    """Raf 2026-12-01 (Loom): Stations' OFF / Terminated / Late / STF ... are
    the Line Up's, cell by cell, and must just match it. A link one row off
    (Sydney Agnew twice, the next name lost), a name typed over a link, or a
    deleted link all show the wrong people on Stations -- the link goes back.
    The pool's title row too: it takes the Line Up's words ('Late', not
    'Late to matchs up'). Only the block between the first and last link;
    the footer under it is left alone."""
    pat = mirror_pattern(formulas)
    if not pat:
        return []
    src, off, cols, first, last = pat
    quoted = "'%s'" % src.replace("'", "''")
    out = []
    for r in range(first, last + 1):
        for c in cols:
            want = "=%s!%s%d" % (quoted, col_letter(c), r + off)
            have = str(_g(formulas, r, c))
            if have.replace(" ", "") == want.replace(" ", ""):
                continue
            shown = _g(values, r, c)
            why = ("apuntaba a otra fila (%s)" % have if have.startswith("=")
                   else "tenía '%s' escrito a mano" % shown if shown.strip()
                   else "estaba vacía (link borrado)")
            out.append(Finding("mirror_link", tab, a1(r, c),
                               "%s: %s" % (KIND_LABEL["mirror_link"], why),
                               row=r, before=have or shown, after=want, value=want))
    if source_values is not None and first > 1:
        r = first - 1
        for c in cols:
            mine, theirs = _g(values, r, c), _g(source_values, r + off, c)
            if (" ".join(mine.split()).lower() != " ".join(theirs.split()).lower()
                    and theirs.strip() and not str(_g(formulas, r, c)).startswith("=")):
                out.append(Finding("mirror_header", tab, a1(r, c),
                                   "%s: '%s' en la Line Up" % (KIND_LABEL["mirror_header"], theirs),
                                   row=r, before=mine, after=theirs, value=theirs))
    return out


# --- fonts -----------------------------------------------------------------

def check_fonts(tab: str, sheet_id: int, values, fonts, fill_blank: bool = False,
                names: bool = False) -> List[Finding]:
    """fonts[r-1][c-1] = (family, size) as the cell shows it. Per column of
    the rep block: the cells off the column's majority font get it back.

    Written with updateCells, never repeatCell: repeatCell silently skips rows
    the basic filter hides, and the 'Extra' template rows ARE hidden -- they
    are where the new-start rows are copied from, so a bad font there is the
    one that keeps coming back every Monday."""
    return _column_format(
        tab, sheet_id, values, fonts, "font", lambda f: bool(f[0]),
        lambda f: "%s %s" % f,
        lambda f: {"textFormat": {"fontFamily": f[0], "fontSize": f[1]}},
        "userEnteredFormat.textFormat.fontFamily,userEnteredFormat.textFormat.fontSize", fill_blank=fill_blank,
        names=names)


def check_styles(tab: str, sheet_id: int, values, styles, fill_blank: bool = False,
                 names: bool = False) -> List[Finding]:
    """styles[r-1][c-1] = (bold, horizontal). A row pasted values-only or
    re-added by hand keeps Georgia 12 but loses bold and centering -- the
    numbers sit thin in the cell's corner (Eve 2026-10-27: Basil, Baylen).
    Vertical alignment is left out: top/middle/bottom mixes all over the board
    and doesn't show at this row height. Same majority rule as fonts."""
    return _column_format(
        tab, sheet_id, values, styles, "style", lambda f: bool(f[1]),
        lambda f: "%s%s" % ("negrita " if f[0] else "", (f[1] or "-").lower()),
        lambda f: {"textFormat": {"bold": f[0]}, "horizontalAlignment": f[1]},
        "userEnteredFormat.textFormat.bold,userEnteredFormat.horizontalAlignment", fill_blank=fill_blank,
        vote_parts=True, names=names)


BG_SHIFT_MIN = 3   # this many cells off in one run: not a cell someone painted


def check_background_shift(tab: str, sheet_id: int, values, bgs) -> List[Finding]:
    """bgs[r-1][c-1] = the background the cell was GIVEN (json, "" = none), never
    the effective one: that one carries the conditional colors. A row whose cells
    carry the color of the column next door got pasted one column over (Cesar
    Flores 2026-11-01, BK:BT). A single painted cell is somebody's highlight, so
    only a run counts."""
    first, last = block_rows(values)
    named = [r for r in range(first, last + 1) if name_at(values, r)]
    if len(named) < MIN_ROWS:
        return []

    def at(r, c):
        row = bgs[r - 1] if r - 1 < len(bgs) else []
        return (row[c - 1] if c - 1 < len(row) else None) or ""
    width = max((len(r) for r in bgs[first - 1:last]), default=0)
    lay = layout(values)
    top = {}
    for c in range(lay.name_col + 1, width + 1):
        best, hits = collections.Counter(at(r, c) for r in named).most_common(1)[0]
        if hits >= MAJORITY * len(named):
            top[c] = best
    out = []
    for r in range(first, last + 1):
        done = set()
        for step in (1, -1):
            c = lay.name_col + 1
            while c <= width:
                run = []
                while c in top and c + step in top and at(r, c) == top[c + step]:
                    run.append(c)
                    c += 1
                off = [x for x in run if at(r, x) != top[x] and x not in done]
                if len(off) >= BG_SHIFT_MIN:
                    done.update(off)
                    for x in off:
                        out.append(Finding(
                            "background_shift", tab, a1(r, x),
                            "%s, columna %s" % (KIND_LABEL["background_shift"], header(values, x)),
                            row=r, name=name_at(values, r),
                            before=at(r, x) or "sin color", after=top[x] or "sin color",
                            request={"updateCells": {
                                "range": _cell_range(sheet_id, r, x),
                                "rows": [{"values": [{"userEnteredFormat":
                                    {"backgroundColor": json.loads(top[x])} if top[x] else {}}]}],
                                "fields": "userEnteredFormat.backgroundColor"}}))
                c += 1
    return out


def check_borders(tab: str, sheet_id: int, values, borders, fill_blank: bool = False,
                  names: bool = False) -> List[Finding]:
    """borders[r-1][c-1] = ((side, style, color json), ...). A free row is what
    the next new rep is made from, so it has to match the reps (Eve 2026-11-01:
    the Extra rows she duplicates every Friday). names: the name column too --
    9 of WE 12.6's 10 Extra rows had their own borders there (Eve 2026-12-04:
    "las rows marcadas como Extra tengan el mismo formato que las demás")."""
    def fmt(f):
        return {"borders": {side: dict({"style": style},
                                       **({"color": json.loads(color)} if color else {}))
                            for side, style, color in f}}
    return _column_format(
        tab, sheet_id, values, borders, "borders", lambda f: True,
        lambda f: ", ".join("%s %s" % (side, style.lower()) for side, style, _ in f) or "sin bordes",
        fmt, "userEnteredFormat.borders", fill_blank=fill_blank, names=names)


def check_number_formats(tab: str, sheet_id: int, values, numfmts, fill_blank: bool = False,
                         own_format=None) -> List[Finding]:
    """numfmts[r-1][c-1] = (type, pattern). A formula put back into a cell
    that was formatted as % shows '5.6%' where its column shows '0.1' -- the
    value is right and still reads wrong. Same majority rule as fonts.

    own_format[r-1][c-1] = the cell has a number format of its own. Without one,
    what it shows comes from its formula, so setting it back to automatic
    changes nothing and the same "fix" came back every day (Ryan McSpadden AF4:AF7,
    =UNIQUE names showing 0.00, 2026-11-02): those are not findings."""
    found = _column_format(
        tab, sheet_id, values, numfmts, "number_format", lambda f: True,
        lambda f: f[1] or f[0] or "automático",
        lambda f: {"numberFormat": {"type": f[0], "pattern": f[1]}} if f[0]
        else {"numberFormat": {}},
        "userEnteredFormat.numberFormat", fill_blank=fill_blank)
    if own_format is None:
        return found

    def already_automatic(x):
        if x.after != "automático" or not x.row:
            return False
        row = own_format[x.row - 1] if x.row - 1 < len(own_format) else []
        c = col_index(re.match(r"[A-Z]+", x.where).group(0)) - 1
        return not (row[c] if c < len(row) else False)
    return [x for x in found if not already_automatic(x)]


def _column_format(tab, sheet_id, values, grid, kind, usable, show, fmt, fields,
                   fill_blank=False, vote_parts=False, names=False):
    """names: the rep-name column votes too (Eve 2026-12-04, WE 12.6: six
    1st Wk names pasted in as Arial 10 / not bold / left, next to 74 in
    Georgia 12 bold centered). Only font, size, bold, alignment and borders
    are ever written there -- never the background, which is the tenure
    colour."""
    first, last = block_rows(values)
    n = last - first + 1
    if n < MIN_ROWS:
        return []
    width = max((len(r) for r in grid[first - 1:last]), default=0)
    # Only rows with a rep on them vote: an owner's board can carry 27 reps
    # over 100 blank template rows, and the blanks' format is not the norm.
    named = [r for r in range(first, last + 1) if name_at(values, r)]
    rows = named if len(named) >= MIN_ROWS else range(first, last + 1)
    lay = layout(values)
    out = []
    def titled(c):
        return bool(_g(values, lay.sub_row, c).strip() or _g(values, lay.day_row, c).strip())
    for c in range(1, width + 1):
        if c == lay.name_col and names:
            pass              # the name column has no header; it votes on its own
        elif c <= lay.name_col or not (titled(c) or (c > 1 and titled(c - 1) and titled(c + 1))):
            continue          # A/B carry group labels and ranks, styled by hand
        col = {}
        for r in rows:
            row = grid[r - 1] if r - 1 < len(grid) else []
            if c - 1 < len(row) and row[c - 1] is not None:
                col[r] = tuple(row[c - 1])
        if len(col) < MIN_ROWS:
            continue
        top, hits = collections.Counter(col.values()).most_common(1)[0]
        if vote_parts and hits < MAJORITY * len(col):
            # Email on 2026-11-01: 50 centered, 18 not, 9 centered in bold. No
            # single look reaches the majority, but "centered" (59) and "not
            # bold" (68) each do: vote each one on its own.
            parts = [collections.Counter(f[i] for f in col.values()).most_common(1)[0]
                     for i in range(len(top))]
            top, hits = tuple(p[0] for p in parts), min(p[1] for p in parts)
        if hits < MAJORITY * len(col) or not usable(top):
            continue
        # fill_blank: the free rows don't vote, but they do get the format, so
        # a rep typed into one starts out looking like everybody else
        # (Eve 2026-11-01).
        todo = dict(col)
        if fill_blank:
            for r in range(first, last + 1):
                if r in todo or name_at(values, r):
                    continue
                row = grid[r - 1] if r - 1 < len(grid) else []
                cell = row[c - 1] if c - 1 < len(row) else None
                todo[r] = tuple(cell) if cell is not None else None
        for r, f in todo.items():
            if f == top:
                continue
            out.append(Finding(
                kind, tab, a1(r, c),
                "%s, columna %s" % (KIND_LABEL[kind], header(values, c)),
                row=r, name=name_at(values, r),
                before=show(f) if f is not None else "sin formato", after=show(top),
                request={"updateCells": {
                    "range": _cell_range(sheet_id, r, c),
                    "rows": [{"values": [{"userEnteredFormat": fmt(top)}]}],
                    "fields": fields}}))
    return out


_SPARE_NAME = re.compile(r"^(zz\s*extra|extra|xx)$", re.I)
DROPDOWN_FREE_ROWS = 30  # more blank rows than this is a template, not spare rows
DROPDOWN_BOARD_CAP = 500 # more writes than this on one owner's board = misread: report
DROPDOWN_VOTERS = 0.50   # share of the reps that must have one for the column to count
DROPDOWN_SAME = 0.90     # share of those that must agree before Lucy writes it


def _dropdown_choices(rule: dict) -> Optional[set]:
    """The words a list rule accepts; None when it isn't a typed list."""
    cond = rule.get("condition") or {}
    if cond.get("type") == "ONE_OF_LIST":
        return {str(v.get("userEnteredValue", "")).strip() for v in cond.get("values", [])}
    if cond.get("type") == "BOOLEAN" and not cond.get("values"):
        return {"TRUE", "FALSE"}
    return None


def check_dropdowns(tab: str, sheet_id: int, values, rules,
                    fill_blank: bool = False, hidden=frozenset(),
                    skip_cols=frozenset()) -> List[Finding]:
    """rules[r-1][c-1] = the cell's data validation, or None. A column where the
    reps have a dropdown has it on EVERY row of the block; text pasted in is not
    a dropdown (Raf + Eve 2026-11-01: rows added for new 1st weeks came without
    them, and the free rows they go into had none either).

    Only rows with a rep vote. A row's value is never changed: a word that is
    not on the list is reported, because the dropdown would mark it invalid. A
    column split between two lists is reported, not picked for: it may be the
    list that is wrong (our 'A-Play Yes/No' mostly carries the Leadership list).
    fill_blank: the free rows get the dropdown too.

    The dropdown is COPIED from a row that has it, never written: the API cannot
    read or send a label's color, so a written rule comes out grey (Eve
    2026-11-02). copyPaste keeps the colors, but a row the filter hides sends the
    paste to the next visible row (TOTALS on 2026-11-01), so hidden: those rows
    are only reported."""
    first, last = block_rows(values)
    named = [r for r in range(first, last + 1)
             if name_at(values, r) and not _SPARE_NAME.match(name_at(values, r))]
    if len(named) < MIN_ROWS:
        return []
    lay = layout(values)

    def rule_at(r, c):
        row = rules[r - 1] if r - 1 < len(rules) else []
        return row[c - 1] if c - 1 < len(row) else None

    width = max((len(rules[r - 1]) for r in named if r - 1 < len(rules)), default=0)
    # A dead tab can carry 100+ blank rows (Salik's 'Fiber Sales Board', WE 8/24:
    # 2,725 writes in the 2026-11-01 preview). Those are not spare rows.
    blank = [r for r in range(first, last + 1) if not name_at(values, r)]
    fix_rows = [r for r in range(first, last + 1) if name_at(values, r)
                or (fill_blank and len(blank) <= DROPDOWN_FREE_ROWS)]
    out = []
    for c in range(lay.name_col + 1, width + 1):
        if c in skip_cols:          # check_dropdown_lists knows its right list
            continue
        have = {r: json.dumps(rule_at(r, c), sort_keys=True) for r in named if rule_at(r, c)}
        if len(have) < max(MIN_ROWS, DROPDOWN_VOTERS * len(named)):
            continue
        top, hits = collections.Counter(have.values()).most_common(1)[0]
        col = header(values, c)
        if hits < DROPDOWN_SAME * len(have):
            out.append(Finding(
                "dropdown_mixed", tab, col_letter(c),
                "%s, columna %s" % (KIND_LABEL["dropdown_mixed"], col),
                before="%d filas con una lista, %d con otra" % (hits, len(have) - hits)))
            continue
        rule = json.loads(top)
        choices = _dropdown_choices(rule)
        source = next((r for r in sorted(have) if have[r] == top and r not in hidden), None)
        for r in fix_rows:
            cur = rule_at(r, c)
            if cur and json.dumps(cur, sort_keys=True) == top:
                continue
            text = _g(values, r, c).strip()
            kind = "dropdown_different" if cur else "dropdown_missing"
            base = dict(where=a1(r, c), row=r, name=name_at(values, r),
                        before=text or "vacía", after="desplegable")
            if choices is not None and text and text not in choices:
                out.append(Finding("dropdown_value_off", tab,
                                   detail="%s, columna %s: %r"
                                          % (KIND_LABEL["dropdown_value_off"], col, text), **base))
                continue
            can_copy = source is not None and r not in hidden
            out.append(Finding(
                kind, tab, detail="%s, columna %s%s" % (KIND_LABEL[kind], col,
                                                        "" if can_copy else " (fila oculta)"),
                request={"copyPaste": {
                    "source": _cell_range(sheet_id, source, c),
                    "destination": _cell_range(sheet_id, r, c),
                    "pasteType": "PASTE_DATA_VALIDATION"}} if can_copy else None, **base))
    return out


# The options a dropdown column must show. Raf 2026-11-27: Direct Deposit
# showed 'Indeed / Linkedin' -- its list was ONE rule shared with 'Add applied
# to', 'No Base' and 'DD', so changing it on one column changed them all. A
# majority vote can't see that (a whole column can go wrong at once), so the
# right list comes from LAST WEEK's tab, same column (Eve 2026-11-28: "any
# dropdown, not only Direct Deposit"). RIGHT_LISTS pins a column's list by name
# no matter what last week had.
DD_LIST = ("Completed", "Submitted", "Can't get DD", "Pending")
RIGHT_LISTS = {"direct deposit": DD_LIST, "dd": DD_LIST}


def _label(values, r: int, c: int) -> str:
    return " ".join(_g(values, r, c).split()).lower()


def column_keys(values) -> Dict[int, Tuple[str, str]]:
    """{column: (row-1 label carried right, row-3 label)}. Names a column the
    same way every week even when columns move: a day block's 'Roll Call' is
    ('mon', 'roll call'). A key two columns share is left out."""
    width = max((len(r) for r in values[:3]), default=0)
    sub = layout(values).sub_row
    group, out = "", {}
    for c in range(layout(values).name_col + 1, width + 1):
        group = _label(values, 1, c) or group
        out[c] = (group, _label(values, sub, c))
    seen = collections.Counter(out.values())
    return {c: k for c, k in out.items() if seen[k] == 1}


def _is_list(rule) -> bool:
    return bool(rule) and (rule.get("condition") or {}).get("type") == "ONE_OF_LIST"


def _rules_at(rules):
    def rule_at(r, c):
        row = rules[r - 1] if r - 1 < len(rules) else []
        return row[c - 1] if c - 1 < len(row) else None
    return rule_at


def column_lists(values, rules) -> Dict[Tuple[str, str], Tuple[frozenset, Tuple[int, int]]]:
    """{column key: (its options, (row, col) of a cell that has them)} for the
    dropdown columns of a tab where DROPDOWN_SAME of the cells agree."""
    first, last = block_rows(values)
    rule_at = _rules_at(rules)
    out = {}
    for c, key in column_keys(values).items():
        lists = {r: frozenset(_dropdown_choices(rule_at(r, c)))
                 for r in range(first, last + 1) if _is_list(rule_at(r, c))}
        if len(lists) < MIN_ROWS:
            continue
        top, hits = collections.Counter(lists.values()).most_common(1)[0]
        if hits >= DROPDOWN_SAME * len(lists):
            out[key] = (top, (min(r for r in lists if lists[r] == top), c))
    return out


def dropdown_list_cols(values, rules=None, prev=None) -> Dict[int, Tuple[frozenset, bool]]:
    """{column: (its right options, pinned)} -- pinned = named in RIGHT_LISTS.
    prev = (sheet id, values, rules) of last week's tab."""
    out = {}
    sub = layout(values).sub_row
    width = max((len(r) for r in values[:3]), default=0)
    for c in range(layout(values).name_col + 1, width + 1):
        name = _label(values, sub, c) or _label(values, 1, c)
        if name in RIGHT_LISTS:
            out[c] = (frozenset(RIGHT_LISTS[name]), True)
    if prev:
        before = column_lists(prev[1], prev[2])
        for c, key in column_keys(values).items():
            if key not in before:
                continue
            if c not in out:
                out[c] = (before[key][0], False)
            elif before[key][0] > out[c][0]:
                # an option added last week and left there ('Paused') is right now
                out[c] = (before[key][0], True)
    return out


def check_dropdown_lists(tab: str, sheet_id: int, values, rules, prev=None) -> List[Finding]:
    """Every cell of a dropdown column offers that column's right options
    (dropdown_list_cols). A cell with another list, or none, gets the right one
    COPIED -- from this tab (same column first, then any column) or else from
    last week's tab -- never written: a written rule loses the label colors
    (see check_dropdowns). The text in the cell is never touched. Rows hidden by
    the filter are fixed too: apply() lifts the filter around the paste.

    A WHOLE column with another list than last week may be on purpose (someone
    changed the options): Lucy does not put it back, she tells Eve
    (dropdown_list_changed). A pinned column (RIGHT_LISTS) is put back, unless
    the whole column has the right options PLUS a new one: someone added it
    ('Paused' on Direct Deposit, week of 12/27/2026, two reps already on it), so
    that is told, not undone. Once last week's tab has it too it is part of the
    right list: not told again, and an odd cell gets the list with it.

    The cell copied from last week's tab is one its filter shows: only THIS
    tab's filter is lifted, and Google refuses to copy a filtered-out row
    (2026-12-24, the whole run died on it). prev[3] = last week's hidden rows."""
    cols = dropdown_list_cols(values, rules, prev)
    if not cols:
        return []
    first, last = block_rows(values)
    blank = [r for r in range(first, last + 1) if not name_at(values, r)]
    rows = [r for r in range(first, last + 1)
            if name_at(values, r) or len(blank) <= DROPDOWN_FREE_ROWS]
    rule_at = _rules_at(rules)
    before = column_lists(prev[1], prev[2]) if prev else {}
    prev_hidden = prev[3] if prev and len(prev) > 3 else ()
    prev_rule = _rules_at(prev[2]) if prev else None
    keys = column_keys(values)

    def right(rule, want):
        return _is_list(rule) and frozenset(_dropdown_choices(rule)) == want

    def source(c, want):
        for cc in [c] + sorted(cols):
            for r in range(first, last + 1):
                if right(rule_at(r, cc), want):
                    return sheet_id, r, cc
        for opts, (_, cc) in before.values():
            if opts != want:
                continue
            p_first, p_last = block_rows(prev[1])
            for r in range(p_first, p_last + 1):
                if r not in prev_hidden and right(prev_rule(r, cc), want):
                    return prev[0], r, cc
        return None

    def options(r, c):
        cur = rule_at(r, c)
        return frozenset(_dropdown_choices(cur)) if _is_list(cur) else frozenset()

    def show(opts):
        return " / ".join(sorted(opts)) if opts else "sin desplegable"

    out = []
    for c, (want, pinned) in sorted(cols.items()):
        wrong = [r for r in rows if not right(rule_at(r, c), want)]
        if not wrong:
            continue
        col = _g(values, 1, c).strip() or header(values, c)
        now = collections.Counter(options(r, c) for r in rows)
        added = len(now) == 1 and next(iter(now)) > want
        if len(wrong) == len(rows) and (added or not pinned):
            out.append(Finding(
                "dropdown_list_changed", tab, col_letter(c),
                "%s, columna %s" % (KIND_LABEL["dropdown_list_changed"], col),
                before=show(want), after=show(now.most_common(1)[0][0]),
                extra={"key": "|".join(keys.get(c, ("", "")))}))
            continue
        src = source(c, want)
        for r in wrong:
            cur = rule_at(r, c)
            text = _g(values, r, c).strip()
            out.append(Finding(
                "dropdown_wrong_list", tab, a1(r, c), row=r, name=name_at(values, r),
                detail="%s, columna %s%s" % (KIND_LABEL["dropdown_wrong_list"], col,
                                             "" if src else " (no hay ninguna celda con la "
                                             "lista buena: a mano)"),
                before=(show(_dropdown_choices(cur)) if _is_list(cur) else "sin desplegable")
                       + ((" · dice %r" % text) if text else ""),
                after=show(want),
                request={"copyPaste": {
                    "source": _cell_range(src[0], src[1], src[2]),
                    "destination": _cell_range(sheet_id, r, c),
                    "pasteType": "PASTE_DATA_VALIDATION"}} if src else None))
    return out


BLANK_PAINT_MIN = 3   # blank cells a column needs before its "normal" blank color counts


def check_dropdown_blank_paint(tab: str, sheet_id: int, values, rules, bgs) -> List[Finding]:
    """A blank cell in a dropdown column keeps the column's normal blank color
    (white). Maud 2026-11-13: Direct Deposit went from checkbox to dropdown
    (Completed / Submitted / Can't get DD / Pending); the label colors come from
    the dropdown, but the old checkbox paint stayed under the cells, so a cell
    emptied out shows orange or red. Only the paint is cleared, never the value
    or the dropdown (a written dropdown loses its colors, see check_campaign)."""
    first, last = block_rows(values)
    lay = layout(values)

    def at(grid, r, c):
        row = grid[r - 1] if r - 1 < len(grid) else []
        return row[c - 1] if c - 1 < len(row) else None

    width = max((len(rules[r - 1]) for r in range(first, last + 1) if r - 1 < len(rules)), default=0)
    out = []
    for c in range(lay.name_col + 1, width + 1):
        # 'ZZ EXTRA' / 'xx' filler rows are greyed out whole on purpose (Eveliz B2B)
        cells = [r for r in range(first, last + 1)
                 if _dropdown_choices(at(rules, r, c) or {}) and not _g(values, r, c).strip()
                 and not _SPARE_NAME.match(name_at(values, r) or "")]
        if len(cells) < BLANK_PAINT_MIN:
            continue
        def paint_at(r):
            p = at(bgs, r, c) or ""
            return "" if p and all(v == 1 for k, v in json.loads(p).items() if k != "alpha") \
                and len([k for k in json.loads(p) if k != "alpha"]) == 3 else p
        normal, hits = collections.Counter(paint_at(r) for r in cells).most_common(1)[0]
        # Only ever takes old color OFF: a column whose blanks are painted on
        # purpose is somebody's design.
        if normal or hits < MAJORITY * len(cells):
            continue
        for r in cells:
            paint = paint_at(r)
            if paint == normal:
                continue
            out.append(Finding(
                "dropdown_blank_paint", tab, a1(r, c),
                "%s, columna %s" % (KIND_LABEL["dropdown_blank_paint"], header(values, c)),
                row=r, name=name_at(values, r), before=paint, after=normal or "sin color",
                request={"updateCells": {
                    "range": _cell_range(sheet_id, r, c),
                    "rows": [{"values": [{"userEnteredFormat":
                        {"backgroundColor": json.loads(normal)} if normal else {}}]}],
                    "fields": "userEnteredFormat.backgroundColor"}}))
    return out


def _cf_colors_at(rules: List[dict], r: int, c: int) -> set:
    """Backgrounds the conditional rules covering (r, c) can paint, as json."""
    out = set()
    for rule in rules or []:
        bg = (((rule.get("booleanRule") or {}).get("format") or {}).get("backgroundColor"))
        if not bg:
            continue
        for rg in rule.get("ranges", []):
            if (rg.get("startRowIndex", 0) < r <= rg.get("endRowIndex", 10 ** 6)
                    and rg.get("startColumnIndex", 0) < c <= rg.get("endColumnIndex", 10 ** 6)):
                out.add(json.dumps(bg, sort_keys=True))
                break
    return out


def check_baked_cf_paint(tab: str, sheet_id: int, values, rules, bgs) -> List[Finding]:
    """A cell whose OWN background is one of the colors a conditional rule on it
    paints, in a column that is otherwise unpainted. Raf 2026-11-30 (Loom): the
    X's of Willie, Travis, DJ and Basil stay red instead of white -- the Apps
    cell got the '0.00' red (e06666) as a fixed fill (a paste that carried the
    look), so it stays red whatever the cell says, an X or a 4.00. week_roll
    copies the tab, so the paint rides into every new week. Only paint that
    matches a rule's color comes off: any other color is somebody's highlight."""
    first, last = block_rows(values)
    named = [r for r in range(first, last + 1) if name_at(values, r)]
    if len(named) < MIN_ROWS:
        return []
    lay = layout(values)

    def at(r, c):
        row = bgs[r - 1] if r - 1 < len(bgs) else []
        p = (row[c - 1] if c - 1 < len(row) else None) or ""
        if p and json.loads(p) in ({"red": 1, "green": 1, "blue": 1},
                                   {"red": 1, "green": 1, "blue": 1, "alpha": 1}):
            return ""
        return p

    width = max((len(r) for r in bgs[first - 1:last]), default=0)
    out = []
    for c in range(lay.name_col + 1, width + 1):
        painted = [r for r in named if at(r, c)]
        if not painted or len(named) - len(painted) < MAJORITY * len(named):
            continue          # a painted column is the design, not a stray fill
        for r in painted:
            if at(r, c) not in _cf_colors_at(rules, r, c):
                continue
            out.append(Finding(
                "baked_cf_paint", tab, a1(r, c),
                "%s, columna %s" % (KIND_LABEL["baked_cf_paint"], header(values, c)),
                row=r, name=name_at(values, r), before=at(r, c), after="sin color",
                request={"updateCells": {
                    "range": _cell_range(sheet_id, r, c),
                    "rows": [{"values": [{"userEnteredFormat": {}}]}],
                    "fields": "userEnteredFormat.backgroundColor"}}))
    return out


# Checkbox words left behind when a column became a dropdown (Maud 2026-11-13:
# Direct Deposit TRUE = Completed). Only when the column's list has the word.
CHECKBOX_LEFTOVER = {"TRUE": "Completed"}


def check_checkbox_leftovers(tab: str, values, rules) -> List[Finding]:
    first, last = block_rows(values)
    out = []
    for r in range(first, last + 1):
        for c, rule in enumerate(rules[r - 1] if r - 1 < len(rules) else [], 1):
            choices = _dropdown_choices(rule or {}) or set()
            text = _g(values, r, c).strip().upper()
            word = CHECKBOX_LEFTOVER.get(text)
            if word and word in choices and text not in choices:
                out.append(Finding("checkbox_leftover", tab, a1(r, c),
                                   "%s, columna %s" % (KIND_LABEL["checkbox_leftover"], header(values, c)),
                                   row=r, name=name_at(values, r), before=text, after=word, value=word))
    return out


# The row-1 header, and what a rep's sales for the week say about it (Eve
# 2026-11-02). A value already in the cell stays, whatever was sold.
CAMPAIGN_HEADER = "campaign"
# NO MORE FIBER (Maud 2026-12-04): "it should all be ATT or Spectrum, no Fiber
# anymore". What used to read Fiber / Fiber + Wireless is ATT now, and a cell
# still saying either is changed to ATT. The dropdown is ATT/Spectrum/Roadtrip.
CAMPAIGN_ATT = "ATT"
CAMPAIGN_FIBER = CAMPAIGN_BOTH = CAMPAIGN_ATT
_OLD_FIBER = ("fiber", "fiber + wireless")
KIND_LABEL.setdefault("campaign_fiber", "Campaign 'Fiber' (ya no existe): pasada a ATT")


def campaign_for(sold: Dict[str, float]) -> str:
    """Any NL = Fiber + Wireless: the list has no Wireless of its own (Eve: only
    Fiber, Fiber + Wireless, Roadtrip). Int, DTV or Int Up without NL = Fiber.
    Nothing sold = "" (nothing to say about that rep)."""
    if sold.get("nl", 0) > 0:
        return CAMPAIGN_BOTH
    fiber = any(sold.get(h, 0) > 0 for h in ("int", "int up", "dtv"))
    return CAMPAIGN_FIBER if fiber else ""


LAST_WEEK_BANNER = "last week's totals"


def _last_week_cols(values) -> Dict[str, int]:
    """{header (lower case): column} under the LAST WEEK'S TOTALS banner, up to
    the next banner. Empty on a tab without it."""
    row = values[0]
    start = next((c for c, x in enumerate(row, 1)
                  if " ".join(str(x).split()).lower() == LAST_WEEK_BANNER), 0)
    if not start:
        return {}
    end = next((c for c in range(start + 1, len(row) + 1) if _g(values, 1, c).strip()),
               len(row) + 1)
    lay = layout(values)
    return {" ".join(_g(values, lay.sub_row, c).split()).lower(): c for c in range(start, end)}


def _sold(values, r: int, blocks, last_week=None) -> Dict[str, float]:
    """Sales on row r: this week's day blocks, plus last week's totals when given.
    X / T count as 0."""
    out: Dict[str, float] = collections.Counter()
    for cols in list(blocks.values()) + ([last_week] if last_week else []):
        for h in ("int", "int up", "dtv", "nl"):
            if h in cols:
                try:
                    out[h] += float(_g(values, r, cols[h]).replace(",", "") or 0)
                except ValueError:
                    pass
    return out


def check_campaign(tab: str, values) -> List[Finding]:
    """A rep with a blank Campaign gets it from what they sold last week and so
    far this week (Eve 2026-11-02): the new week's tab starts with its reps blank.

    Only the cell's value. NEVER write this column's dataValidation: the API
    cannot read or send a dropdown's colors, so writing the rule turns every
    label grey (2026-11-02, WE 11.01 + 11.08, put back by hand)."""
    if not values:
        return []
    col = next((c for c, x in enumerate(values[0], 1)
                if " ".join(str(x).split()).lower() == CAMPAIGN_HEADER), 0)
    if not col:
        return []
    first, last = block_rows(values)
    blocks = day_blocks(values)
    last_week = _last_week_cols(values)
    out: List[Finding] = []
    for r in range(first, last + 1):
        name = name_at(values, r)
        if not name or _SPARE_NAME.match(name):
            continue
        now = " ".join(_g(values, r, col).split())
        if now.lower() in _OLD_FIBER:
            out.append(Finding("campaign_fiber", tab, a1(r, col), KIND_LABEL["campaign_fiber"],
                               row=r, name=name, before=now, after=CAMPAIGN_ATT,
                               value=CAMPAIGN_ATT))
            continue
        if now:
            continue
        word = campaign_for(_sold(values, r, blocks, last_week))
        if word:
            out.append(Finding("campaign_blank", tab, a1(r, col), KIND_LABEL["campaign_blank"],
                               row=r, name=name, before="vacía", after=word, value=word))
    return out


def _cell_range(sheet_id: int, r: int, c: int) -> dict:
    return {"sheetId": sheet_id, "startRowIndex": r - 1, "endRowIndex": r,
            "startColumnIndex": c - 1, "endColumnIndex": c}


# --- notes -----------------------------------------------------------------

# What the note on a touched cell says. English: the owners read these.
NOTE_LABEL = {
    "date_wrong": "the week's date here was wrong",
    "x_over_formula": "an X/letter was typed over this formula",
    "typed_over_formula": "a number was typed over this formula",
    "missing_formula": "this formula had been deleted",
    "different_formula": "this formula didn't match the rest of the column",
    "row_added_wrong": "this row was added without its formulas",
    "font": "font/size didn't match the column",
    "number_format": "number format didn't match the column",
    "style": "bold/centering didn't match the column",
    "day_formula_differs": "this day's formula didn't match the other days",
    "day_stats_formula": "this day's count didn't use the same formula as the other days",
    "team_totals_range": "this total was leaving out a team",
    "roll_call_blank": "Int had the status but the Roll Call was blank",
    "start_date_moved": "this was another rep's start date (left behind by a sort)",
    "days_formula": "# Days Worked was missing or pointed at another row",
    "lane_formula_lost": "this lane's formula had been deleted or broken",
    "lane_col_moved": "a Sales Board column this lane reads had moved",
    "lane_extra_lost": "this formula had been deleted or broken",
    "lineup_short": "the name list didn't end on the last rep row of the Sales Board (right above TOTALS)",
    "lineup_old_week": "the name list was reading an old week's board",
    "mirror_link": "this cell wasn't copying the same cell of the Line Up",
    "mirror_header": "this title didn't match the Line Up's",
}


def note_requests(found: List[Finding], sheet_id: int, notes, when: str) -> List[dict]:
    """One note per touched cell: what was wrong, what it was, what it is now.
    A note somebody already left is KEPT -- ours goes underneath it."""
    per_cell: Dict[str, List[Finding]] = {}
    for x in found:
        if x.fixable and x.kind in NOTE_LABEL:
            per_cell.setdefault(x.where, []).append(x)
    out = []
    for where, xs in per_cell.items():
        m = re.match(r"^([A-Z]+)(\d+)$", where)
        r, c = int(m.group(2)), col_index(m.group(1))
        lines = ["Lucy fixed this (%s):" % when]
        for x in xs:
            lines.append("- %s. Was: %s. Now: %s." % (NOTE_LABEL[x.kind], _short(x.before),
                                                       _short(x.after)))
        old = ""
        if r - 1 < len(notes) and c - 1 < len(notes[r - 1]):
            old = notes[r - 1][c - 1] or ""
        text = (old.rstrip() + "\n\n" if old.strip() else "") + "\n".join(lines)
        out.append({"updateCells": {"range": _cell_range(sheet_id, r, c),
                                    "rows": [{"values": [{"note": text}]}],
                                    "fields": "note"}})
    return out


# Lucy's own notes: 'Lucy fixed this (10/20):' (this fixer) and
# 'Lucy (10/20): city from Blue Ink.' (city_check.py).
LUCY_NOTE = re.compile(r"^Lucy (?:fixed this )?\((\d{1,2})/(\d{1,2})\)")


def old_note_requests(sheet_id: int, notes, today, every: bool = False) -> Tuple[List[dict], list]:
    """(requests, notes as they stay) -- Lucy's notes from before this week's
    Monday taken off. A new week's tab is a copy of the last one, notes and
    all, and a board kept in one tab forever would pile them up (Eve
    2026-10-20). Only Lucy's paragraphs go; whatever a person wrote in the
    same note stays.
    every: ALL of Lucy's notes go, whatever the date -- our own board
    gets no notes at all (Eve 2026-10-26: too many corners)."""
    import datetime as dt
    monday = today + dt.timedelta(days=400) if every else today - dt.timedelta(days=today.weekday())
    out, kept = [], []
    for r, row in enumerate(notes or [], 1):
        new_row = []
        for c, note in enumerate(row, 1):
            note = note or ""
            if "Lucy" not in note:
                new_row.append(note)
                continue
            parts = note.split("\n\n")
            stay = [p for p in parts if not _lucy_before(p, monday, today)]
            if len(stay) != len(parts):
                note = "\n\n".join(stay)
                out.append({"updateCells": {"range": _cell_range(sheet_id, r, c),
                                            "rows": [{"values": [{"note": note}]}],
                                            "fields": "note"}})
            new_row.append(note)
        kept.append(new_row)
    return out, kept


def _lucy_before(paragraph: str, monday, today) -> bool:
    import datetime as dt
    m = LUCY_NOTE.match(paragraph.strip())
    if not m:
        return False
    try:
        d = dt.date(today.year, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return False
    if d > today + dt.timedelta(days=1):       # a December note read in January
        d = d.replace(year=today.year - 1)
    return d < monday


def _short(s: str) -> str:
    s = str(s or "")
    return s if len(s) <= 60 else s[:57] + "..."


# --- roll call -------------------------------------------------------------

STF_WORDS = {"STF", "STRAIGHT TO FIELD"}


def _roll_call_of_col(values) -> Dict[int, int]:
    """{column: that day's Roll Call column}, for every column of a day block."""
    out: Dict[int, int] = {}
    blocks = day_blocks(values)
    for cols in blocks.values():
        rc = cols.get("roll call")
        if not rc:
            continue
        lo, hi = min(cols.values()), max(cols.values())
        for c in range(lo, hi + 1):
            out[c] = rc
    return out


def roll_call_cols(values) -> Dict[str, Tuple[int, int]]:
    """{weekday: (int_col, roll_call_col)} -- Roll Call is the block's own
    sub-header, found to the right of Int and before the next block."""
    out = {}
    for day, cols in day_blocks(values).items():
        ic, rc = cols.get("int"), cols.get("roll call")
        if ic and rc and rc > ic:
            out[day] = (ic, rc)
    return out


ROLL_CALL_MIN = 3        # rows a board needs to show before its word is trusted


def roll_call_words(values) -> Dict[str, str]:
    """{status: word} this board itself writes in the Roll Call when Int says
    X / T -- an owner may say 'OFF', 'Day Off' or 'X' where we say 'Off'
    (Eve 2026-10-20: each office its own way). A status with fewer than
    ROLL_CALL_MIN examples, or no 70% favourite, is left out: no guess."""
    first, last = block_rows(values)
    seen: Dict[str, collections.Counter] = {}
    for ic, rc in roll_call_cols(values).values():
        for r in range(first, last + 1):
            status, word = _g(values, r, ic).strip().upper(), _g(values, r, rc).strip()
            if name_at(values, r) and status in ROLL_CALL_FOR and word:
                seen.setdefault(status, collections.Counter())[word] += 1
    out = {}
    for status, cnt in seen.items():
        word, hits = cnt.most_common(1)[0]
        total = sum(cnt.values())
        if total >= ROLL_CALL_MIN and hits >= MAJORITY * total:
            out[status] = word
    return out


def check_roll_call(tab: str, values, learn: bool = False) -> List[Finding]:
    """X/T typed in the Int cell with the day's Roll Call empty. The X is the
    attendance record and stays; the Roll Call gets the matching status.
    learn=True (owners' boards): the status is written in the board's OWN
    word (roll_call_words); a status the board never shows is only reported."""
    first, last = block_rows(values)
    words = roll_call_words(values) if learn else ROLL_CALL_FOR
    out = []
    for day, (ic, rc) in roll_call_cols(values).items():
        for r in range(first, last + 1):
            name = name_at(values, r)
            status = _g(values, r, ic).strip().upper()
            if not name or status not in ROLL_CALL_FOR or _g(values, r, rc).strip():
                continue
            word = words.get(status)
            out.append(Finding(
                "roll_call_blank", tab, a1(r, rc),
                "%s (%s): Int dice %s" % (KIND_LABEL["roll_call_blank"], day, status),
                row=r, name=name, before="(vacía)",
                after=word or "(esta oficina no muestra qué palabra usa)",
                value=word, extra={"day": day, "int_col": ic}))
    return out


# --- conditional formatting ------------------------------------------------

def _rule_text(rule: dict) -> str:
    br = rule.get("booleanRule") or {}
    cond = br.get("condition") or {}
    vals = [v.get("userEnteredValue", "") for v in cond.get("values", [])]
    if rule.get("gradientRule"):
        return "gradient"
    return "%s %s" % (cond.get("type", "?"), " | ".join(vals))


def _range_a1(rg: dict) -> str:
    return "%s%d:%s%d" % (col_letter(rg.get("startColumnIndex", 0) + 1),
                          rg.get("startRowIndex", 0) + 1,
                          col_letter(rg.get("endColumnIndex", 0)),
                          rg.get("endRowIndex", 0))


def _ranges_a1(rule: dict) -> str:
    return ", ".join(_range_a1(rg) for rg in rule.get("ranges", []))


def check_conditional(tab: str, sheet_id: int, rules: List[dict], ncols: int,
                      block: Optional[Tuple[int, int]] = None) -> List[Finding]:
    """Rules that can never work, or that stop short of the rep block.

    Deleting a rule that can never fire changes nothing on screen -- which is
    exactly why those are safe to fix. Deletes are emitted highest index first
    so earlier indices stay valid within the same batch."""
    out, seen, dead = [], {}, []
    for i, rule in enumerate(rules):
        text = _rule_text(rule)
        key = (text, _ranges_a1(rule),
               repr(sorted(((rule.get("booleanRule") or {}).get("format") or {}).items())))
        if "#REF!" in text:
            dead.append((i, "cf_broken", "fórmula con #REF!: %s" % text))
        elif _points_outside(text, ncols):
            dead.append((i, "cf_foreign", "la tab tiene %d columnas y la regla mira %s"
                         % (ncols, text)))
        elif key in seen:
            dead.append((i, "cf_duplicate", "igual a la regla %d: %s" % (seen[key], text)))
        elif _counts_itself(rule, rules):
            dead.append((i, "cf_self", "%s: %s en %s" % (KIND_LABEL["cf_self"], text,
                                                         _ranges_a1(rule))))
        else:
            seen[key] = i

    dead_idx = {d[0] for d in dead}
    for i, rule in enumerate(rules):
        fix = None if i in dead_idx else _strike_strays(rule)
        if fix:
            keep, text = fix
            new = dict(rule, ranges=keep)
            new["booleanRule"] = dict(rule["booleanRule"], condition=dict(
                rule["booleanRule"]["condition"], values=[{"userEnteredValue": text}]))
            out.append(Finding(
                "cf_strike_stray", tab, "regla %d" % i,
                "%s: %s" % (KIND_LABEL["cf_strike_stray"], _rule_text(rule)),
                before=_ranges_a1(rule), after=_ranges_a1(new),
                request={"updateConditionalFormatRule":
                         {"sheetId": sheet_id, "index": i, "rule": new}}))

    for i, kind, why in sorted(dead, reverse=True):
        out.append(Finding(kind, tab, "regla %d" % i, why,
                           before=_ranges_a1(rules[i]), after="(borrada)",
                           request={"deleteConditionalFormatRule":
                                    {"sheetId": sheet_id, "index": i}}))

    if block:
        busy = dead_idx | {int(x.where.split()[1]) for x in out}
        out += _stray_cells(tab, sheet_id, rules, block, busy)
        out += _row_shifts(tab, sheet_id, rules, block[0], dead_idx)
        out += _short_and_fragmented(tab, rules, block, {d[0] for d in dead})
    return out


STRAY_MAX_ROWS = 3   # a rule on this few rows of a column doesn't belong to it


def _stray_cells(tab, sheet_id, rules, block, skip) -> List[Finding]:
    """A cell pasted from another column brings that column's rules along, just
    for itself: AO60 and BK57 (2026-11-01) got Roll Call's "0 = bold red", so a 0
    looked different from every other 0 in Apps. Taking the piece off the rule
    changes only those cells. Formula rules stay out: their references hang off
    the first range, and the Late rules are split on purpose ('cf_fragmented')."""
    first, last = block
    out = []
    for i, rule in enumerate(rules):
        cond = (rule.get("booleanRule") or {}).get("condition") or {}
        ranges = rule.get("ranges") or []
        if i in skip or len(ranges) < 2 or not cond or cond.get("type") == "CUSTOM_FORMULA":
            continue
        rows_in: Dict[int, set] = {}
        for rg in ranges:
            for c in range(rg.get("startColumnIndex", 0), rg.get("endColumnIndex", 0)):
                rows_in.setdefault(c, set()).update(
                    x for x in range(rg.get("startRowIndex", 0) + 1, rg.get("endRowIndex", 0) + 1)
                    if first <= x <= last)

        def stray(rg):
            top, bottom = rg.get("startRowIndex", 0) + 1, rg.get("endRowIndex", 0)
            cols = range(rg.get("startColumnIndex", 0), rg.get("endColumnIndex", 0))
            return (top == bottom and first <= top <= last and len(cols) <= 2
                    and all(len(rows_in[c]) <= STRAY_MAX_ROWS for c in cols))
        keep = [rg for rg in ranges if not stray(rg)]
        if not keep or len(keep) == len(ranges):
            continue
        new = dict(rule, ranges=keep)
        out.append(Finding(
            "cf_stray_cell", tab, "regla %d" % i,
            "%s: %s" % (KIND_LABEL["cf_stray_cell"], _rule_text(rule)),
            before=", ".join(_range_a1(rg) for rg in ranges if stray(rg)),
            after="(sacada de esas celdas)",
            request={"updateConditionalFormatRule":
                     {"sheetId": sheet_id, "index": i, "rule": new}}))
    return out


# =BL5="1st Wk" -- one cell (column may be $-fixed, row relative) against a word
STATUS_EQ = re.compile(r'^=\s*(\$?)([A-Z]{1,3})(\d+)\s*=\s*("[^"]*")\s*$', re.I)


def _row_shifts(tab, sheet_id, rules, first, dead) -> List[Finding]:
    """A status color ("paint the name by Field Status") whose cell sits one
    row off from where the rule starts: each rep is painted by the NEXT/previous
    rep's status. Jairo, 2026-10-29: "every time I select a week it transfers
    the color to the row above" -- B4:B142 read =BL5="1st Wk". Usually left by
    a row inserted/deleted at the top of the block. Only rules that start on
    the first rep row, so a rule meant to look one row away elsewhere stays."""
    out = []
    for i, rule in enumerate(rules):
        cond = ((rule.get("booleanRule") or {}).get("condition") or {})
        if i in dead or cond.get("type") != "CUSTOM_FORMULA":
            continue
        text = ((cond.get("values") or [{}])[0]).get("userEnteredValue", "")
        m = STATUS_EQ.match(text)
        rg = (rule.get("ranges") or [{}])[0]
        start = rg.get("startRowIndex", 0) + 1
        if not m or start != first or abs(int(m.group(3)) - start) != 1:
            continue
        fixed = "=%s%s%d=%s" % (m.group(1), m.group(2).upper(), start, m.group(4))
        new = dict(rule)
        new["booleanRule"] = dict(rule["booleanRule"], condition=dict(
            cond, values=[{"userEnteredValue": fixed}]))
        out.append(Finding(
            "cf_row_shift", tab, "regla %d" % i,
            "%s: %s en %s" % (KIND_LABEL["cf_row_shift"], text, _ranges_a1(rule)),
            before=text, after=fixed,
            request={"updateConditionalFormatRule":
                     {"sheetId": sheet_id, "index": i, "rule": new}}))
    return out


# '(Wk 2)' as a "text contains" color, the way Raf's Line Up / Stations paint
# week-2/3 reps. Cody (2026-11-10) writes 'Jay Hernandez Wk2': no brackets, no
# space, so the copied rule never fired. Raf: "not making WK2's yellow".
WEEK_TAG = re.compile(r"^\(\s*wk\s*(\d)\s*\)$", re.I)


def week_tag_loose(n: str) -> re.Pattern:
    return re.compile(r"\bwk ?%s\b" % n, re.I)


def week_tag_formula(anchor: str, n: str) -> str:
    """Catches '(Wk 2)', 'Wk2', 'wk 2', 'Wk2 (NC)' -- not 'Wk 20'."""
    return '=REGEXMATCH(TO_TEXT(%s),"(?i)\\bwk ?%s\\b")' % (anchor, n)


def check_week_tags(tab: str, sheet_id: int, rules: List[dict], values) -> List[Finding]:
    """A '(Wk N)' text-contains rule over cells where the tag is spelled another
    way: the rule turns into a formula that takes both spellings. Only when the
    tab really has a name it misses -- a board that writes '(Wk 2)' is left as is."""
    out = []
    for i, rule in enumerate(rules):
        cond = (rule.get("booleanRule") or {}).get("condition") or {}
        vals = cond.get("values") or []
        if cond.get("type") != "TEXT_CONTAINS" or len(vals) != 1:
            continue
        m = WEEK_TAG.match(str(vals[0].get("userEnteredValue", "")).strip())
        ranges = rule.get("ranges") or []
        if not m or not ranges:
            continue
        n, strict = m.group(1), vals[0]["userEnteredValue"].lower()
        loose = week_tag_loose(n)
        missed = []
        for rg in ranges:
            for r in range(rg.get("startRowIndex", 0) + 1, rg.get("endRowIndex", 0) + 1):
                for c in range(rg.get("startColumnIndex", 0) + 1, rg.get("endColumnIndex", 0) + 1):
                    cell = _g(values, r, c)
                    if loose.search(cell) and strict not in cell.lower():
                        missed.append(cell.strip())
        if not missed:
            continue
        anchor = "%s%d" % (col_letter(ranges[0].get("startColumnIndex", 0) + 1),
                           ranges[0].get("startRowIndex", 0) + 1)
        text = week_tag_formula(anchor, n)
        new = dict(rule)
        new["booleanRule"] = dict(rule["booleanRule"], condition={
            "type": "CUSTOM_FORMULA", "values": [{"userEnteredValue": text}]})
        out.append(Finding(
            "cf_week_tag", tab, "regla %d" % i,
            "%s (%s)" % (KIND_LABEL["cf_week_tag"], ", ".join(sorted(set(missed))[:5])),
            before=_rule_text(rule), after=text,
            request={"updateConditionalFormatRule":
                     {"sheetId": sheet_id, "index": i, "rule": new}}))
    return out


def _rule_key(rule: dict) -> tuple:
    fmt = ((rule.get("booleanRule") or {}).get("format") or {})
    return (_rule_text(rule), repr(sorted(fmt.items())))


def _short_and_fragmented(tab, rules, block, dead) -> List[Finding]:
    """Rules copy-pasted around the board split into many copies of the SAME
    rule, each on a piece of the range. One copy alone looks short; together
    they may cover every rep. So coverage is judged on the union of identical
    rules, per column, and the splitting itself is reported once."""
    first, last = block
    groups: Dict[tuple, List[int]] = {}
    for i, rule in enumerate(rules):
        if i not in dead:
            groups.setdefault(_rule_key(rule), []).append(i)
    out = []
    for key, idx in groups.items():
        cover: Dict[int, set] = {}
        for i in idx:
            for rg in rules[i].get("ranges", []):
                for c in range(rg.get("startColumnIndex", 0) + 1, rg.get("endColumnIndex", 0) + 1):
                    cover.setdefault(c, set()).update(
                        range(rg.get("startRowIndex", 0) + 1, rg.get("endRowIndex", 0) + 1))
        short = sorted(c for c, rows in cover.items()
                       if first in rows and first + MIN_ROWS <= max(rows) < last)
        if short and len(idx) < 3:      # a split rule is reported below instead
            out.append(Finding(
                "cf_short", tab, "regla %s" % ",".join(map(str, idx)),
                "%s: %s" % (KIND_LABEL["cf_short"], key[0]),
                before="columnas %s" % ", ".join(col_letter(c) for c in short[:12])
                       + (" …" if len(short) > 12 else ""),
                after="hasta la fila %d" % last))
        if len(idx) >= 3:
            out.append(Finding(
                "cf_fragmented", tab, "regla %s" % ",".join(map(str, idx)),
                "la misma regla está copiada %d veces en pedazos: %s" % (len(idx), key[0]),
                before="%d copias" % len(idx), after="1 regla"))
    return out


# =COUNTIF($B$3:$F$38, C6)>0 -- a fixed range, a relative cell, "more than 0"
COUNTIF_ANY = re.compile(
    r"^=\s*COUNTIF\(\s*\$([A-Z]{1,3})\$(\d+)\s*:\s*\$([A-Z]{1,3})\$(\d+)\s*,"
    r"\s*([A-Z]{1,3})(\d+)\s*\)\s*(>\s*0|>=\s*1)\s*$", re.I)
COUNTIF_DUP = re.compile(r"^=\s*COUNTIF\(.*\)\s*>\s*1\s*$", re.I)


def _cells(rule: dict):
    for rg in rule.get("ranges", []):
        for r in range(rg.get("startRowIndex", 0) + 1, rg.get("endRowIndex", 0) + 1):
            for c in range(rg.get("startColumnIndex", 0) + 1, rg.get("endColumnIndex", 0) + 1):
                yield r, c


def _counts_itself(rule: dict, rules: List[dict]) -> bool:
    """A "this name is already placed" rule (COUNTIF(range, cell)>0) whose
    own cells sit inside the range it counts: every name matches itself, so
    whoever lands in those cells shows struck through. Raf, 2026-10-26: Joseph
    struck in Stations C6 -- a pasted fragment on C6:D6 counted $B$3:$F$38.

    Only when the same cells also have a real duplicate rule (COUNTIF ... >1):
    then the sheet's intent there is "twice = repeated" and the >0 copy is a
    stray. Without one, a self-count can be on purpose -- Stations' OFF /
    Terminated columns (F44:J157) strike every name typed in them."""
    br = rule.get("booleanRule") or {}
    cond = br.get("condition") or {}
    vals = cond.get("values") or [{}]
    m = COUNTIF_ANY.match(vals[0].get("userEnteredValue", "")) \
        if cond.get("type") == "CUSTOM_FORMULA" else None
    first = (rule.get("ranges") or [{}])[0]
    if not m or col_index(m.group(5)) != first.get("startColumnIndex", 0) + 1 \
            or int(m.group(6)) != first.get("startRowIndex", 0) + 1:
        return False
    c1, r1, c2, r2 = col_index(m.group(1)), int(m.group(2)), col_index(m.group(3)), int(m.group(4))
    mine = set(_cells(rule))
    if not mine or not all(r1 <= r <= r2 and c1 <= c <= c2 for r, c in mine):
        return False
    dup = set()
    for other in rules:
        oc = ((other.get("booleanRule") or {}).get("condition") or {})
        if other is not rule and COUNTIF_DUP.match(
                ((oc.get("values") or [{}])[0]).get("userEnteredValue", "")):
            dup.update(_cells(other))
    return mine <= dup


def _strike_strays(rule: dict):
    """(kept ranges, new formula) for a Car Ride "already placed" rule with
    pieces pasted onto the car rides themselves, else None.

    The Line Up's pool under the car rides ('REPS NAMES from Sales Board')
    strikes a name once it sits in that day's car rides: =COUNTIF($D$3:$G$46,
    D50)>0 on D50:G84. Colten, 2026-10-28: "the dash through the names" -- the
    same rule had also been pasted onto E17:E21 / U9:U13 / AU7 (inside the car
    rides), so whoever is put there shows struck, every day. A piece on the
    rows the rule counts is never the pool: it goes, the pool stays, and the
    formula is re-anchored on the first piece left. Only when a pool piece
    exists, below the counted rows -- a rule living only on the car rides
    is cf_self's business."""
    br = rule.get("booleanRule") or {}
    cond = br.get("condition") or {}
    if not ((br.get("format") or {}).get("textFormat") or {}).get("strikethrough") \
            or cond.get("type") != "CUSTOM_FORMULA":
        return None
    text = ((cond.get("values") or [{}])[0]).get("userEnteredValue", "")
    m = COUNTIF_ANY.match(text)
    ranges = rule.get("ranges") or []
    if not m or not ranges or col_index(m.group(5)) != ranges[0].get("startColumnIndex", 0) + 1 \
            or int(m.group(6)) != ranges[0].get("startRowIndex", 0) + 1:
        return None
    r1, r2 = int(m.group(2)), int(m.group(4))
    def on_counted_rows(rg):
        return rg.get("startRowIndex", 0) + 1 <= r2 and rg.get("endRowIndex", 0) >= r1
    keep = [rg for rg in ranges if not on_counted_rows(rg)]
    # the pool sits BELOW what it counts; anything else (ours: Stations M5
    # struck when on the OFF list further down) is a different rule -- leave it
    if not keep or len(keep) == len(ranges) \
            or any(rg.get("startRowIndex", 0) + 1 <= r2 for rg in keep):
        return None
    anchor = "%s%d" % (col_letter(keep[0].get("startColumnIndex", 0) + 1),
                       keep[0].get("startRowIndex", 0) + 1)
    return keep, text[:m.start(5)] + anchor + text[m.end(6):]


def _points_outside(text: str, ncols: int) -> bool:
    for lit, t in _split_quotes(text):
        if lit:
            continue
        for m in REF.finditer(t):
            if col_index(m.group(2)) > ncols:
                return True
    return False
