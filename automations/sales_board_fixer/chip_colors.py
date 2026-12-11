"""Dropdown label colors on the OWNERS' boards: the same word, the same color,
all the way down the column and from one week to the next (Eve 2026-12-10).

The API can't read a label's color (see chip_model.py), but the PDF export
DRAWS it. So: one PDF per tab, every drawn word matched back to its cell, and
the fill behind it is the label's color. Google limits exports, so it is one
file per tab, never one per column.

A cell whose word shows another color than the rest of its column gets the
dropdown of a good cell pasted over it (copyPaste keeps the colors). A word the
whole column shows in another color than last week is only reported: that can be
the owner picking a new color."""
import collections
import json
import time
from typing import Dict, List, Optional, Tuple

from automations.sales_board_fixer import checks as K

LISTS = ("ONE_OF_LIST", "ONE_OF_RANGE")
MIN_SAME = 3          # cells that must agree before a color counts as the right one
MAJORITY = 0.75       # ... and the share of the column's cells with that word
MARGIN_IN = 0.1
A3_LANDSCAPE = 1190.55   # points
MAX_SCALE = 0.75         # a narrow board is drawn at 100% (1 px = 0.75 pt), not stretched


def export_pdf(sh, gid: int, a1_range: str) -> bytes:
    client = sh.client
    sess = getattr(client, "session", None) or client.http_client.session
    for wait in (30, 60, 0):
        r = sess.get("https://docs.google.com/spreadsheets/d/%s/export" % sh.id, params=dict(
            format="pdf", gid=gid, range=a1_range, size="A3", portrait="false", fitw="true",
            gridlines="false", sheetnames="false", printtitle="false", pagenumbers="false",
            fzr="false", top_margin=MARGIN_IN, bottom_margin=MARGIN_IN,
            left_margin=MARGIN_IN, right_margin=MARGIN_IN), timeout=180)
        if r.status_code != 429 or not wait:
            break
        time.sleep(wait)
    if r.status_code != 200:       # never raise_for_status: its text carries the signed link
        raise RuntimeError("export HTTP %d" % r.status_code)
    return r.content


def drawn_words(pdf: bytes) -> List[tuple]:
    """(page, x, y, text, (fill, text color)) of every line of text, top to bottom."""
    import fitz
    out = []
    with fitz.open(stream=pdf, filetype="pdf") as doc:
        for n, page in enumerate(doc):
            rects = [(q["rect"], tuple(round(x, 2) for x in q["fill"]))
                     for q in page.get_drawings() if q.get("fill")]
            for b in page.get_text("dict")["blocks"]:
                for line in b.get("lines", []):
                    text = "".join(s["text"] for s in line["spans"]).strip()
                    if not text:
                        continue
                    x0, y0, x1, y1 = line["bbox"]
                    x, y = (x0 + x1) / 2, (y0 + y1) / 2
                    fill = None
                    for rect, color in rects:      # painted in order: the last one is on top
                        if rect.x0 <= x <= rect.x1 and rect.y0 <= y <= rect.y1:
                            fill = color
                    out.append((n, x, y, text, (fill, line["spans"][0]["color"])))
    return out


def place(words, values, cols: List[Tuple[int, int]], rows: List[int], name_col: int) -> Dict[tuple, tuple]:
    """{(row, col): look}. cols = visible (column, pixel width) as exported, the
    name column first. Rows are told by the rep's name (same order on paper as
    on the board); a word counts only where the cell really says that word."""
    total = sum(w for _, w in cols)
    scale = min((A3_LANDSCAPE - 2 * 72 * MARGIN_IN) / total, MAX_SCALE)
    edges, x = [], 72 * MARGIN_IN
    for c, w in cols:
        edges.append((x, x + w * scale, c))
        x += w * scale

    def col_at(x):
        return next((c for a, b, c in edges if a <= x < b), None)

    def flat(s):
        return "".join(str(s).split()).lower()
    marks, todo = [], list(rows)
    for n, x, y, text, _ in words:
        if col_at(x) != name_col:
            continue
        for i, r in enumerate(todo[:6]):      # a name can be cut or wrapped: look a few ahead
            name = flat(K.name_at(values, r))
            if name and name.startswith(flat(text)[:12]):
                marks.append((n, y, r))
                todo = todo[i + 1:]
                break
    out = {}
    for n, x, y, text, look in words:
        c = col_at(x)
        if c is None or c == name_col:
            continue
        near = min((m for m in marks if m[0] == n), key=lambda m: abs(m[1] - y), default=None)
        if near and flat(text) and flat(K._g(values, near[2], c)).startswith(flat(text)):
            out.setdefault((near[2], c), look)
    return out


def read(sh, ws, values, dropdowns) -> Optional[dict]:
    """{"looks": {(row, col): (fill, text color)}, "under": {(row, col): own color}}
    for the dropdown cells of a board tab, or None when there are none."""
    first, last = K.block_rows(values)
    name_col = K.layout(values).name_col

    def rule(r, c):
        row = dropdowns[r - 1] if r - 1 < len(dropdowns) else []
        q = row[c - 1] if c - 1 < len(row) else None
        return q if q and (q.get("condition") or {}).get("type") in LISTS else None
    width = max((len(r) for r in dropdowns), default=0)
    listed = [c for c in range(name_col + 1, width + 1)
              if sum(1 for r in range(first, last + 1) if rule(r, c)) >= MIN_SAME]
    if not listed:
        return None
    end = listed[-1]
    rng = "%s%d:%s%d" % (K.col_letter(name_col), first, K.col_letter(end), last)
    grid = sh.fetch_sheet_metadata({
        "includeGridData": True, "ranges": ["'%s'!%s" % (ws.title, rng)],
        "fields": "sheets(data(rowData(values(effectiveFormat(backgroundColor,"
                  "textFormat(foregroundColor)))),rowMetadata(hiddenByUser,hiddenByFilter),"
                  "columnMetadata(hiddenByUser,pixelSize)))"})["sheets"][0]["data"][0]
    hidden = {first + i for i, m in enumerate(grid.get("rowMetadata", []))
              if m.get("hiddenByUser") or m.get("hiddenByFilter")}
    cols = [(name_col + i, m.get("pixelSize", 100)) for i, m in enumerate(grid.get("columnMetadata", []))
            if not m.get("hiddenByUser")]
    # a range that ends on a hidden column comes out stretched, and every label
    # lands on the cell next door (Ryan, Kash, Colten 2026-12-11): end on a visible one
    end = max((c for c, _ in cols if c in listed), default=0)
    cols = [x for x in cols if x[0] <= end]
    if not end or cols[0][0] != name_col:
        return None
    rng = "%s%d:%s%d" % (K.col_letter(name_col), first, K.col_letter(end), last)
    rows = [r for r in range(first, last + 1) if r not in hidden and K.name_at(values, r)]
    looks = place(drawn_words(export_pdf(sh, ws.id, rng)), values, cols, rows, name_col)
    under = {}
    for i, rd in enumerate(grid.get("rowData", [])):
        for j, v in enumerate(rd.get("values", [])):
            ef = v.get("effectiveFormat") or {}
            under[(first + i, name_col + j)] = json.dumps(
                [ef.get("backgroundColor"), (ef.get("textFormat") or {}).get("foregroundColor")],
                sort_keys=True)
    seen = {c for c, _ in cols}
    want = {(r, c) for r in rows for c in listed
            if c in seen and rule(r, c) and K._g(values, r, c).strip()}
    return {"looks": {k: v for k, v in looks.items() if k in want}, "under": under,
            "want": len(want)}


def _groups(values, dropdowns, got) -> Dict[tuple, dict]:
    """{(col, word, list, color under the label): {look: [rows]}}. The color
    under it is in the key because a conditional rule paints over the label (a
    grey 'Off' is the rule's grey): only cells with the same one compare."""
    out = collections.defaultdict(lambda: collections.defaultdict(list))
    for (r, c), look in sorted(got["looks"].items()):
        rule = json.dumps(dropdowns[r - 1][c - 1], sort_keys=True)
        out[(c, K._g(values, r, c).strip(), rule, got["under"].get((r, c)))][look].append(r)
    return out


def _normal(looks: dict):
    look, rows = max(looks.items(), key=lambda kv: len(kv[1]))
    total = sum(len(v) for v in looks.values())
    return look if len(rows) >= MIN_SAME and len(rows) >= MAJORITY * total else None


def check(tab: str, sheet_id: int, values, dropdowns, got, prev=None) -> List[K.Finding]:
    """prev = (values, dropdowns, got) of last week's tab, or None."""
    out = []
    if not got:
        return out

    def label(v, c):
        return " ".join(K._g(v, 1, c).split()) or K.header(v, c)

    def show(look):
        return "fondo %s, letra #%06x" % (
            "#%02x%02x%02x" % tuple(round(x * 255) for x in look[0]) if look[0] else "ninguno", look[1])
    before = {}
    if prev and prev[2]:
        for (c, word, _, under), looks in _groups(prev[0], prev[1], prev[2]).items():
            if _normal(looks):
                before[(label(prev[0], c), _nth(prev[0], c, label), word, under)] = _normal(looks)
    for (c, word, _, under), looks in _groups(values, dropdowns, got).items():
        good = _normal(looks)
        if not good:
            continue
        source = looks[good][0]
        for look, rows in looks.items():
            if look == good:
                continue
            for r in rows:
                out.append(K.Finding(
                    "chip_color", tab, K.a1(r, c),
                    "%s, columna %s: %r" % (K.KIND_LABEL["chip_color"], label(values, c), word),
                    row=r, name=K.name_at(values, r), before=show(look), after=show(good),
                    request={"copyPaste": {
                        "source": K._cell_range(sheet_id, source, c),
                        "destination": K._cell_range(sheet_id, r, c),
                        "pasteType": "PASTE_DATA_VALIDATION"}}))
        was = before.get((label(values, c), _nth(values, c, label), word, under))
        if was and was != good:
            out.append(K.Finding(
                "chip_color_week", tab, K.col_letter(c),
                "%s, columna %s: %r" % (K.KIND_LABEL["chip_color_week"], label(values, c), word),
                before=show(was), after=show(good)))
    return out


def _nth(values, c, label) -> int:
    """Which one of the columns with this title it is (Roll Call comes 7 times)."""
    mine = label(values, c)
    return sum(1 for x in range(1, c) if label(values, x) == mine)
