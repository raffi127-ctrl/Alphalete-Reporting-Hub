"""Colour a person's "Blue Ink" cell on the OBCL tab -- one look says where
their paperwork stands.

Megan, 2026-11-30, after going down the 11.30 tab by hand and finding green,
light blue and deeper blue all meaning "done" or "waiting" depending on who
painted it: three states, one colour each, nothing else.

  gray            nothing has been sent
  light blue      sent, not signed yet
  blue + ticked   sent AND signed -- Sheets draws the tick dark blue on it

History: 2026-08-24 the column was added; 2026-09-21 it went blue-while-
waiting / green-once-signed, with a deeper blue for a packet from an earlier
week. Both the green and the deeper blue are gone: a packet from an earlier
week is still just "sent, not signed".

This is the one place we write into the recruiting team's own tab, and it only
ever sets a BACKGROUND COLOR -- the cell's value is never touched, so a name we
mis-read can't overwrite what somebody typed. The tick's colour is not ours to
set either: Sheets picks it from the background (dark blue on the blue).

The whole batch goes up in ONE request: a per-cell format loop burns the Sheets
write quota and 429s the next report as well as this one.
"""
from __future__ import annotations

from typing import List

from automations.blueink_docs.roster import NewStart

# Sheets' own palette. Both blues are the ones already on these tabs --
# matched, not invented, so a hand-marked row and a report-marked row look the
# same.
SENT_BLUE = {"red": 0xC9 / 255, "green": 0xDA / 255, "blue": 0xF8 / 255}     # light cornflower blue 3
DONE_BLUE = {"red": 0xA4 / 255, "green": 0xC2 / 255, "blue": 0xF4 / 255}     # light cornflower blue 2
NOT_SENT_GRAY = {"red": 0xD9 / 255, "green": 0xD9 / 255, "blue": 0xD9 / 255}  # light gray 1

# What a ticked checkbox reads as. The one list: completed.py reads it from here.
TICKED = {"true", "yes", "y", "1", "x", "✓"}


def is_ticked(person: NewStart) -> bool:
    return (person.blueink_val or "").strip().lower() in TICKED


def highlight(worksheet, people: List[NewStart]) -> int:
    """Light blue for everyone in `people` -- sent, waiting on a signature.
    Returns the number of cells coloured. Best-effort: a formatting failure
    must never make a send that already went out look like it didn't.

    Anyone whose box is ALREADY ticked gets the signed blue instead -- a
    signed packet is finished, and painting it back to "waiting" would undo the
    one thing the column is for. (Le'derius Arnold on 2026-09-14: carried
    over, and already signed.)"""
    cells = [p for p in people if p.row and p.blueink_col]
    missing = [p for p in people if p.row and not p.blueink_col]
    if missing:
        print("     (no %r column on this tab -- %d send(s) not coloured)"
              % (__import__("automations.blueink_docs.config",
                            fromlist=["config"]).COL_BLUEINK, len(missing)))
    if not cells:
        return 0
    return _paint(worksheet, [(p, DONE_BLUE if is_ticked(p) else SENT_BLUE)
                              for p in cells])


def signed(worksheet, people: List[NewStart]) -> int:
    """Signed: the signed blue. Called with everyone whose box is ticked,
    hand ticks included -- a box somebody checked by hand is just as finished,
    and leaving it light blue would read as still waiting."""
    return _paint(worksheet, [(p, DONE_BLUE) for p in people
                              if p.row and p.blueink_col])


def not_sent(worksheet, people: List[NewStart]) -> int:
    """Gray: nothing has been sent. Only for people Blue Ink itself was read
    for and showed no packet -- an unread person is not a proven "nothing"."""
    return _paint(worksheet, [(p, NOT_SENT_GRAY) for p in people
                              if p.row and p.blueink_col])


def _paint(worksheet, cells) -> int:
    """[(person, colour)] -> ONE batch_update of background colours.

    updateCells, NOT repeatCell: Google silently SKIPS repeatCell formatting
    on rows a filter has hidden -- the request succeeds and the cell doesn't
    change (2026-09-21: 14 of 49 on the 9.21 tab; 2026-11-30: all 51 filtered-
    out rows on 11.30). updateCells writes the cell itself and lands whether
    the row is showing or not -- proven on Alma Hernandez, 11.30 row 73,
    hidden by the team's filter, 2026-11-30.
    """
    if not cells:
        return 0
    sheet_id = worksheet.id
    requests = [{
        "updateCells": {
            "start": {"sheetId": sheet_id, "rowIndex": p.row - 1,
                      "columnIndex": p.blueink_col - 1},
            "rows": [{"values": [{"userEnteredFormat": {"backgroundColor": colour}}]}],
            "fields": "userEnteredFormat.backgroundColor",
        }
    } for p, colour in cells]
    worksheet.spreadsheet.batch_update({"requests": requests})
    return len(cells)
