"""The Blue Ink column's colours (Megan 2026-11-30): gray = nothing sent,
light blue = sent and waiting, blue + ticked = signed. The rules that are easy
to break: anything that repaints a SIGNED box light blue says "still waiting"
about a finished packet, and anything that paints gray without Blue Ink having
answered says "nothing sent" about a packet the team hand-sent.

    python -m automations.blueink_docs.test_mark
"""
from __future__ import annotations

import sys

from automations.blueink_docs import completed, mark


class _Person:
    def __init__(self, name, row, ticked=""):
        self.name, self.row, self.blueink_col = name, row, 14
        self.blueink_val = ticked
        self.key = name.lower()
        self.email = ""
        self.eligible = True


class _Sheet:
    """Records the colours sent; no network."""
    id = 7

    def __init__(self):
        self.spreadsheet = self
        self.painted, self.values = {}, []

    def batch_update(self, body, **_):
        if isinstance(body, dict):            # a format request
            for r in body["requests"]:
                uc = r["updateCells"]
                self.painted[uc["start"]["rowIndex"] + 1] = \
                    uc["rows"][0]["values"][0]["userEnteredFormat"]["backgroundColor"]
        else:                                 # a values write
            self.values += body


def _check(name, ok, bad):
    print(("  ok  " if ok else "FAIL  ") + name)
    return bad + (not ok)


def main() -> int:
    bad = 0

    ws = _Sheet()
    mark.highlight(ws, [_Person("Ana", 3)])
    bad = _check("a fresh send goes light blue",
                 ws.painted[3] == mark.SENT_BLUE, bad)

    ws = _Sheet()
    mark.highlight(ws, [_Person("Le'derius", 5, ticked="TRUE")])
    bad = _check("an already-SIGNED box keeps the signed blue, never light blue",
                 ws.painted[5] == mark.DONE_BLUE, bad)

    ws = _Sheet()
    people = [_Person("Cy", 6), _Person("Di", 7)]
    completed.tick(ws, people, {"cy": "9/21/26"})
    bad = _check("ticking a box gives it the signed blue in the same pass",
                 ws.painted == {6: mark.DONE_BLUE}
                 and [v["values"] for v in ws.values] == [[["TRUE"]]], bad)

    ws = _Sheet()
    completed.paint_ticked(ws, [_Person("Ed", 8, ticked="TRUE"),
                                _Person("Flo", 9, ticked="FALSE"),
                                _Person("Gus", 10, ticked="x")])
    bad = _check("boxes ticked by hand get the signed blue; unticked ones are left alone",
                 set(ws.painted) == {8, 10}
                 and all(c == mark.DONE_BLUE for c in ws.painted.values()), bad)

    # The sweep's repaint: the rule applied to a whole tab at once.
    from automations.blueink_docs import ledger, run
    log = [["2026-09-21 07:40", "D2D OBCL 9.21", "Ann Sent", "a@x.com", "B1", "sent", "", ""],
           ["2026-09-21 07:41", "D2D OBCL 9.21", "Bo Signed", "b@x.com", "B2", "sent", "", ""],
           ["2026-09-07 07:40", "D2D OBCL 9.7", "Cal Carried", "c@x.com", "B3", "sent", "", ""]]

    def _people():
        out = [_Person("Ann Sent", 20), _Person("Bo Signed", 21, ticked="TRUE"),
               _Person("Cal Carried", 22), _Person("Dee Declined", 23),
               _Person("Hal Handsent", 25)]
        quit_ = _Person("Cal Carried", 24)        # same old packet, but Declined
        quit_.eligible = False
        out.append(quit_)
        for pp in out:
            pp.key = "|".join(reversed(pp.name.lower().split()))
        return out

    real_read, real_state = ledger.read, completed.packet_state
    ledger.read = lambda wb: log
    try:
        # Blue Ink answered: Hal's packet was sent by hand, so only Blue Ink
        # knows about it; Dee has nothing anywhere.
        completed.packet_state = lambda people, today=None: ({"handsent|hal": "11/28/26"}, {})
        ws = _Sheet()
        ws.title = "D2D OBCL 9.21"
        run._repaint(None, ws, _people())
        bad = _check("sweep repaint: signed=blue, any packet out=light blue "
                     "(our log, earlier week, or hand-sent), nothing=gray",
                     ws.painted == {20: mark.SENT_BLUE, 21: mark.DONE_BLUE,
                                    22: mark.SENT_BLUE, 23: mark.NOT_SENT_GRAY,
                                    24: mark.SENT_BLUE, 25: mark.SENT_BLUE}, bad)

        # Blue Ink could NOT be read: nobody goes gray off a missing answer.
        def _down(people, today=None):
            raise RuntimeError("429")
        completed.packet_state = _down
        ws = _Sheet()
        ws.title = "D2D OBCL 9.21"
        run._repaint(None, ws, _people())
        bad = _check("Blue Ink unreadable -> no gray; unproven cells left alone",
                     ws.painted == {20: mark.SENT_BLUE, 21: mark.DONE_BLUE,
                                    22: mark.SENT_BLUE, 24: mark.SENT_BLUE}, bad)
    finally:
        ledger.read, completed.packet_state = real_read, real_state

    # Signed in Blue Ink, box still empty (signed before a rescheduled start,
    # outside the 7-day tick window): the repaint ticks it and colours it signed.
    ledger.read = lambda wb: log
    try:
        completed.packet_state = lambda people, today=None: (
            {"carried|cal": "11/9/26"}, {"carried|cal": "11/10/26"})
        ws = _Sheet()
        ws.title = "D2D OBCL 9.21"
        cal = _Person("Cal Carried", 22)
        cal.key = "carried|cal"
        run._repaint(None, ws, [cal])
        bad = _check("signed in Blue Ink but unticked -> ticked + signed blue",
                     [v["values"] for v in ws.values] == [[["TRUE"]]]
                     and ws.painted == {22: mark.DONE_BLUE}, bad)
    finally:
        ledger.read, completed.packet_state = real_read, real_state

    # The untick check (Megan 2026-09-22): a ticked box Blue Ink contradicts
    # comes off -- unless the read itself looks wrong.
    ann, bo, cy, di = (_Person("Ann", 30, ticked="TRUE"), _Person("Bo", 31, ticked="TRUE"),
                       _Person("Cy", 32, ticked="TRUE"), _Person("Di", 33))
    for pp in (ann, bo, cy, di):
        pp.key = pp.name.lower()
    signed = {"ann": "9/20/26", "bo": "9/21/26"}
    bad = _check("ticked + not signed in Blue Ink -> unticked; signed ones kept",
                 completed.wrongly_ticked([ann, bo, cy, di], signed) == [cy], bad)
    bad = _check("valve: Blue Ink shows nobody signed -> untick nothing",
                 completed.wrongly_ticked([ann, bo, cy], {}) == [], bad)
    bad = _check("valve: more than half the ticks would clear -> untick nothing",
                 completed.wrongly_ticked([ann, bo, cy], {"ann": "9/20/26"}) == [], bad)
    bad = _check("an empty box is never 'wrongly ticked'",
                 completed.wrongly_ticked([di, ann], {"ann": "x"}) == [], bad)
    ws = _Sheet()
    completed.untick(ws, [cy])
    bad = _check("untick writes FALSE and the person now reads as waiting",
                 [v["values"] for v in ws.values] == [[["FALSE"]]]
                 and not mark.is_ticked(cy), bad)

    bad = _check("three states, three different colours",
                 len({tuple(sorted(c.items())) for c in
                      (mark.SENT_BLUE, mark.DONE_BLUE, mark.NOT_SENT_GRAY)}) == 3, bad)

    print()
    print("all good" if not bad else f"{bad} FAILURE(S)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
