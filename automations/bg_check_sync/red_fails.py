"""A failed background check shows in RED on every D2D OBCL tab -- automatically.

Megan, 2026-12-09: "if it comes back fail the OBCL needs to just say that in
red". The red is a conditional-format rule on the tab, so it only works on a tab
that HAS the rule, on the column the BG Status actually lives in. Rules added by
hand drift: on 12/9 the hand-added "Score FAIL" rule on 'D2D OBCL 11.30' and the
rolling 'D2D OBCL' tab sat on column O (OV BG Status) instead of N (BG Status),
so those fails were not red. And a new weekly tab built from an older template
starts without it.

So every sync run checks each tab it reads: if the BG Status column has no
whole-column red rule for a fail word, it adds one (same red as the team's own
"Failed" rule). It never removes or edits anyone else's rules.
"""
from __future__ import annotations

from automations.bg_check_sync import parse

# What counts as "came back fail" in the BG Status column.
RED_WORDS = (parse.SCORE_FAIL, parse.FAILED)

# The team's own "Failed" red on these tabs: red fill, dark-red text.
RED_FORMAT = {
    "backgroundColor": {"red": 1, "green": 0.40392157, "blue": 0.3882353},
    "textFormat": {"foregroundColor": {"red": 0.6}},
}

# A rule this close to the top counts as covering the column (rows 1-2 are the
# title and the header, which never say "Failed").
_TOP_ROWS = 2

_done: set = set()   # tabs already checked this run


def _covers_column(rng: dict, col0: int, sheet_id: int, row_count: int) -> bool:
    if rng.get("sheetId", sheet_id) != sheet_id:
        return False
    if not (rng.get("startColumnIndex", 0) <= col0
            < rng.get("endColumnIndex", 10 ** 6)):
        return False
    if rng.get("startRowIndex", 0) > _TOP_ROWS:
        return False
    end = rng.get("endRowIndex")
    return end is None or end >= row_count


def missing_words(sheet: dict, col0: int) -> list:
    """The fail words with no whole-column TEXT_EQ rule on 0-based column
    `col0` of this sheet (one entry of spreadsheet metadata's "sheets")."""
    props = sheet.get("properties", {})
    sheet_id = props.get("sheetId")
    rows = (props.get("gridProperties") or {}).get("rowCount", 0)
    have = set()
    for rule in sheet.get("conditionalFormats", []) or []:
        cond = (rule.get("booleanRule") or {}).get("condition") or {}
        if cond.get("type") != "TEXT_EQ":
            continue
        vals = [v.get("userEnteredValue", "") for v in cond.get("values", [])]
        if len(vals) != 1:
            continue
        if any(_covers_column(r, col0, sheet_id, rows)
               for r in rule.get("ranges", [])):
            have.add(vals[0].strip().lower())
    return [w for w in RED_WORDS if w.lower() not in have]


def add_requests(sheet_id: int, col0: int, words: list) -> list:
    """addConditionalFormatRule requests: whole column, no end row, so the rule
    keeps covering rows the team adds later. Index 0 = checked first."""
    return [{"addConditionalFormatRule": {"index": 0, "rule": {
        "ranges": [{"sheetId": sheet_id, "startRowIndex": 0,
                    "startColumnIndex": col0, "endColumnIndex": col0 + 1}],
        "booleanRule": {
            "condition": {"type": "TEXT_EQ",
                          "values": [{"userEnteredValue": w}]},
            "format": RED_FORMAT}}}} for w in words]


def ensure(sh, tab_cols: dict, *, dry_run: bool) -> list:
    """Make sure each {tab title: 1-based BG Status column} turns fails red.

    One metadata read; one write only if something is missing. Returns
    [(tab, word)] added (or that would be, on a dry run). Never raises: a
    missing colour is not worth failing the sync over, so it says so and moves
    on.
    """
    todo = {t: c for t, c in tab_cols.items() if c and t not in _done}
    if not todo:
        return []
    try:
        meta = sh.fetch_sheet_metadata({"fields": (
            "sheets(properties(sheetId,title,gridProperties(rowCount)),"
            "conditionalFormats(ranges,booleanRule(condition)))")})
        reqs, added = [], []
        for sheet in meta.get("sheets", []):
            title = sheet.get("properties", {}).get("title")
            if title not in todo:
                continue
            col0 = todo[title] - 1
            words = missing_words(sheet, col0)
            if words:
                reqs += add_requests(sheet["properties"]["sheetId"], col0, words)
                added += [(title, w) for w in words]
        if reqs and not dry_run:
            sh.batch_update({"requests": reqs})
        _done.update(todo)
        for title, w in added:
            print(f"[red-fails] {'(dry-run) would add' if dry_run else 'added'} "
                  f"red '{w}' rule on {title}")
        return added
    except Exception as e:  # noqa: BLE001
        print(f"[red-fails] could not check the red fail rules: {e}")
        return []
