"""Colour rules never repaint the column headers on a weekly D2D OBCL tab.

Megan, 2026-12-28: "formatting on the OBCL is getting messed up every week ...
fix the column headers". The header cells themselves were right. The tab's
conditional-format rules start at row 1, so a rule meant for people is tested
against the header too: on 'D2D OBCL 12.28' the rule =$I1<>"" (pink, red text)
matched the header row and painted "Onboarding Quizzes" and "Logged into
Telemapper". Rules are copied along with the tab, so it came back weekly.

So every sync run moves each rule on the dated tabs it reads to start on the
first row BELOW the header. Colours, conditions and rule order stay as the team
set them; only the rows a rule covers change. The rolling 'D2D OBCL' tab is left
alone: it stacks many weeks, each with its own header, so there is no one row to
start below.
"""
from __future__ import annotations

import copy
import re

HEADER_LABEL = "2nd round interviewer"
_SEARCH_ROWS = 10

_done: set = set()   # tabs already checked this run

# Pieces of a formula, in order: a quoted string (left alone), a name or
# function call (left alone), or a cell reference like $I1 / AH$2.
_TOKEN = re.compile(
    r'"(?:[^"]|"")*"'
    r"|'(?:[^']|'')*'"
    r"|(?<![A-Za-z0-9_$.])(\$?[A-Za-z]{1,3})(\$?)(\d+)(?![A-Za-z0-9_(.])"
    r"|(?<=:)(\$?)(\d+)(?![A-Za-z0-9_(.])")


def shift_formula(formula: str, delta: int) -> str:
    """`formula` with every relative row moved down by `delta`; $-rows stay."""
    def move(m):
        if m.group(1):
            col, lock, row = m.group(1), m.group(2), int(m.group(3))
            return m.group(0) if lock else f"{col}{row + delta}"
        if m.group(5):                       # the "1" in AH1:1
            return m.group(0) if m.group(4) else str(int(m.group(5)) + delta)
        return m.group(0)
    return _TOKEN.sub(move, formula)


def below_header(rule: dict, first_row: int):
    """`rule` starting at 0-based `first_row`, or None if it needs no change
    (or can't be moved safely, in which case it is left as it is)."""
    ranges = rule.get("ranges") or []
    starts = [r.get("startRowIndex", 0) for r in ranges]
    if not ranges or min(starts) >= first_row:
        return None
    kept = []
    for r in ranges:
        end = r.get("endRowIndex")
        if end is not None and end <= first_row:
            continue                         # covered only the header
        kept.append({**r, "startRowIndex": max(r.get("startRowIndex", 0),
                                               first_row)})
    if not kept:
        return None
    new = copy.deepcopy(rule)
    new["ranges"] = kept
    cond = (new.get("booleanRule") or {}).get("condition") or {}
    formulas = [v for v in cond.get("values", [])
                if str(v.get("userEnteredValue", "")).startswith("=")]
    if formulas:
        # A formula is written for the rule's top-left cell. If the first range
        # isn't the top one before AND after, that cell is ambiguous: leave it.
        new_starts = [r["startRowIndex"] for r in kept]
        if starts[0] != min(starts) or new_starts[0] != min(new_starts):
            return None
        delta = new_starts[0] - starts[0]
        for v in formulas:
            v["userEnteredValue"] = shift_formula(v["userEnteredValue"], delta)
    return new


def header_row(values: list):
    """1-based row holding the column headers, found by label, or None."""
    for i, row in enumerate(values[:_SEARCH_ROWS], 1):
        if any(str(c).strip().lower() == HEADER_LABEL for c in row):
            return i
    return None


def requests_for(sheet: dict, header: int) -> list:
    """updateConditionalFormatRule requests for one sheet's metadata."""
    out = []
    for i, rule in enumerate(sheet.get("conditionalFormats", []) or []):
        new = below_header(rule, header)
        if new:
            out.append({"updateConditionalFormatRule": {
                "sheetId": sheet["properties"].get("sheetId", 0),
                "index": i, "rule": new}})
    return out


def ensure(sh, tabs, *, dry_run: bool) -> dict:
    """Keep the header out of every colour rule on these dated tabs.

    Returns {tab: rules moved}. Never raises: a header colour is not worth
    failing the sync over.
    """
    todo = [t for t in dict.fromkeys(tabs) if t not in _done]
    if not todo:
        return {}
    moved, reqs = {}, []
    try:
        meta = sh.fetch_sheet_metadata({"fields": (
            "sheets(properties(sheetId,title),conditionalFormats)")})
        got = sh.values_batch_get(
            ["'{}'!A1:AZ{}".format(t.replace("'", "''"), _SEARCH_ROWS)
             for t in todo])
        heads = {t: header_row(vr.get("values", []))
                 for t, vr in zip(todo, got.get("valueRanges", []))}
        for sheet in meta.get("sheets", []):
            title = sheet.get("properties", {}).get("title")
            if not heads.get(title):
                continue
            mine = requests_for(sheet, heads[title])
            if mine:
                moved[title] = len(mine)
                reqs += mine
        if reqs and not dry_run:
            sh.batch_update({"requests": reqs})
        _done.update(todo)
        for title, n in moved.items():
            print(f"[header-rules] {'(dry-run) would move' if dry_run else 'moved'}"
                  f" {n} colour rule(s) below the header on {title}")
    except Exception as e:  # noqa: BLE001
        print(f"[header-rules] could not check the header colours: {e}")
        return {}
    return moved
