"""A new owner's first override puts them on the ALL ORG chart by itself.

Eve 2026-12-25: an owner's first override was on the source for three weeks and
the chart had no row for them, so nobody saw it. "Esa informacion la tenes que
cruzar con la tab 'New owners': en cuanto tienen un override, deben aparecer."

Who counts as ours is Eve's 'New Owners' tab (same workbook), never the source:
ORG OVERRIDE SUMMARY also lists owners who are not on this bulletin.

  on 'New Owners', money this week, no row   -> a new row, Active YES
  on 'New Owners', money this week, row = NO -> Active YES
  money, no row, not on 'New Owners'         -> reported, nothing written

The backtrack right after the fill completes their earlier weeks.
"""
from __future__ import annotations

from automations.override_bulletin import fill as F

BANK_TAB = "new owners"


def bank_names(sh):
    """Names on the 'New Owners' tab, [] (and a line in the log) if unreadable."""
    try:
        ws = next((w for w in sh.worksheets()
                   if " ".join(w.title.split()).lower() == BANK_TAB), None)
        grid = ws.get_all_values() if ws is not None else []
        hdr = [" ".join((h or "").split()).lower() for h in grid[0]] if grid else []
        ni = hdr.index("name")
    except Exception as e:  # noqa: BLE001 — never blocks the fill
        print(f"⚠ could not read 'New Owners' ({type(e).__name__}: {e})")
        return []
    return [" ".join(r[ni].split()) for r in grid[1:] if len(r) > ni and r[ni].strip()]


def plan(names, amounts, roster, aliases):
    """(to_add [name], to_activate [(row, name)], unknown [key])"""
    from automations.override_bulletin.dd_new_owner import DOWNLINE_NOT_ON_BULLETIN
    add, activate, bank = [], [], {}
    for n in names:
        bank.setdefault(F.canon(n, aliases), n)
    for k, n in bank.items():
        if abs(amounts.get(k) or 0) < 0.01:
            continue
        if k not in roster:
            add.append(n)
        elif not roster[k][1]:
            activate.append((roster[k][0], roster[k][2]))
    skip = {F.canon(n, aliases) for n in DOWNLINE_NOT_ON_BULLETIN}
    unknown = sorted(k for k, v in amounts.items()
                     if abs(v or 0) >= 0.01 and k not in roster
                     and k not in bank and k not in skip)
    return add, activate, unknown


def insert_at(name, roster):
    """Row for `name`: alphabetical, always strictly inside the Total's range
    (never above the first row nor below the last, or the sums miss it)."""
    rows = sorted((r, d) for r, _a, d in roster.values())
    at = next((r for r, d in rows if d.lower() > name.lower()), rows[-1][0])
    return max(at, rows[0][0] + 1)


def _runs(cols):
    out = []
    for c in cols:
        if out and out[-1][1] == c:
            out[-1][1] = c + 1
        else:
            out.append([c, c + 1])
    return out


def insert_requests(sheet_id, at, name, template):
    """One atomic batch: new row at `at`, a copy of the row above it, with the
    copied person's numbers blanked and only the formulas kept."""
    def rng(a, b, r=at):
        return {"sheetId": sheet_id, "startRowIndex": r - 1, "endRowIndex": r,
                "startColumnIndex": a, "endColumnIndex": b}
    typed = [c for c, v in enumerate(template)
             if c >= 2 and v != "" and not str(v).startswith("=")]
    width = max(len(template), 2)
    return [
        {"insertDimension": {"range": {"sheetId": sheet_id, "dimension": "ROWS",
                                       "startIndex": at - 1, "endIndex": at},
                             "inheritFromBefore": True}},
        {"copyPaste": {"source": rng(0, width, at - 1), "destination": rng(0, width),
                       "pasteType": "PASTE_NORMAL"}},
        *[{"repeatCell": {"range": rng(a, b), "cell": {},
                          "fields": "userEnteredValue"}} for a, b in _runs(typed)],
        {"updateCells": {"range": rng(0, 2), "fields": "userEnteredValue", "rows": [
            {"values": [{"userEnteredValue": {"stringValue": name}},
                        {"userEnteredValue": {"stringValue": "YES"}}]}]}},
    ]


def sync(ws, amounts, *, aliases=None, write=False):
    """Give every new owner in `amounts` a row. Returns True if the tab changed
    (rows moved: the caller must read the roster and captains again)."""
    if write and ws.title == F.OLD_HAND_TAB:
        raise RuntimeError(f"refusing to write the live tab {F.OLD_HAND_TAB!r}")
    names = bank_names(ws.spreadsheet)
    add, activate, unknown = plan(names, amounts, F.read_roster(ws, aliases), aliases)
    for k in unknown:
        print(f"  ⚠ {k!r} has an override (${amounts[k]:,.2f}) but is not on the chart "
              f"nor on 'New Owners' — not added")
    tag = "" if write else "[dry-run] would: "
    for row, n in activate:
        print(f"  {tag}{n} earns again: Active YES")
        if write:
            ws.batch_update([{"range": f"B{row}", "values": [["YES"]]}],
                            value_input_option="USER_ENTERED")
    for n in add:
        at = insert_at(n, F.read_roster(ws, aliases))
        print(f"  {tag}new owner with an override: {n}, row {at}")
        if write:
            template = ws.get_values(value_render_option="FORMULA")[at - 2]
            ws.spreadsheet.batch_update(
                {"requests": insert_requests(ws.id, at, n, template)})
    return bool(write and (add or activate))
