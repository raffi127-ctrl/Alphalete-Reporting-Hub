"""The NDS knocks board with every rep under their team (Carlos 2026-12-17:
"send me the knocks broken out by teams").

The drawing is the split Raf's boards already have (total_knocks.render's
`teams=`); this is the team book for Carlos's crew. Who is on which team:

  * a rep on the NDS Sales Board: its Team column, matched the way the sales
    text matches it (icd_alerts.vantura_teams);
  * a new start, who is not on that board until next week: their Trainer's
    team off the Roll Call -- the rule the Teams box counts them by;
  * no trainer typed: the team of the Territory Leader whose car they ride in
    (Stations).

Nobody to go by = the Unassigned block at the bottom, never a guess. Teams run
from most knocks to fewest, like the reps inside them.

    python -m automations.nds_oof.run --by-team [YYYY-MM-DD]     (draws only)
"""
from __future__ import annotations

import datetime as dt
from typing import Dict, List, Optional, Sequence

RAF, CARLOS = "Rafael Hidalgo", "Carlos Hidalgo"      # whose rows carry our "GP" names
ROLL_CALL = "Roll Call"
ROLL_RANGE = "A1:G700"


def plain(rep: str) -> str:
    """'Cinthya Reyes GP (as of 8:38)' -> 'cinthya reyes'."""
    from automations.nds_oof.run import _untagged
    return _untagged(rep, RAF, CARLOS)


def one_match(name: str, names: Sequence[str]) -> Optional[str]:
    """The one of `names` this knocks name is: the same, else its words in
    order with the first name anchored ('William Macarthy' / 'Rowan' for the
    Roll Call's full names). Two that fit = None."""
    from automations.total_knocks import guests as G
    n, t = G._plain(name), G._tokens(name)
    hits = [x for x in names if G._plain(x) == n] or \
           [x for x in names if G._subseq(t, G._tokens(x)) or G._subseq(G._tokens(x), t)]
    return hits[0] if len(hits) == 1 else None


def trainers_from(grid: List[List[str]]) -> Dict[str, str]:
    """{name: trainer} off the Roll Call's NDS rows. The newest week is on top,
    so a name's first row with a trainer is the one that counts."""
    def low(row):
        return [" ".join(str(c or "").split()).lower() for c in row]
    at = next((i for i, row in enumerate(grid) if "trainer" in low(row) and "roll call" in low(row)), None)
    if at is None:
        raise RuntimeError("no 'Roll Call' / 'Trainer' header on the %s tab" % ROLL_CALL)
    hdr = low(grid[at])
    i_name, i_lead, i_camp = hdr.index("roll call"), hdr.index("trainer"), hdr.index("campaign")
    out: Dict[str, str] = {}
    for row in grid[at + 1:]:
        row = [" ".join(str(c or "").split()) for c in row] + [""] * len(hdr)
        if row[i_name] and row[i_lead] and row[i_camp].upper() == "NDS":
            out.setdefault(row[i_name], row[i_lead])
    return out


def part_day(borrowed: Dict[str, Optional[dt.datetime]], day: dt.date) -> Dict:
    """The borrowed reps whose last numbers are from DURING `day` -- they keep
    their "(as of 8:38)". Shared after midnight = the whole day, so no label:
    "(as of 12:03)" read like noon on the first one (2026-12-17)."""
    return {rep: at for rep, at in borrowed.items() if at and at.date() <= day}


class Crew:
    """What the renderer asks of a team book: `.team_for(rep)`, and `.rank`
    for the order the blocks draw in."""

    def __init__(self, book, trainers: Dict[str, str], cars: Dict[str, str]):
        self._book, self._trainers, self._cars = book, dict(trainers), dict(cars)

    def how(self, rep: str) -> tuple:
        """(team, why): why = 'board', 'trainer X', 'rides with X' or ''."""
        name = plain(rep)
        team = self._book.team_for(name)
        if team:
            return team, "board"
        for who, why in ((self._trainers, "trainer"), (self._cars, "rides with")):
            key = one_match(name, list(who))
            team = self._book.team_for(who[key]) if key else ""
            if team:
                return team, "%s %s" % (why, who[key])
        return "", ""

    def team_for(self, rep: str) -> str:
        return self.how(rep)[0]

    def rank(self, buckets: Dict[str, list], out_cols: Sequence[str]) -> List[str]:
        """Most knocks first, Unassigned last."""
        from automations.total_knocks.pull import COL_TOTAL_KNOCKS
        from automations.weekly_knock_dispositions.teams import UNASSIGNED
        at = list(out_cols).index(COL_TOTAL_KNOCKS)
        return sorted(buckets, key=lambda t: (t == UNASSIGNED, -sum(_n(r[at]) for r in buckets[t]), t.lower()))


def _n(v) -> int:
    v = str(v or "").replace(",", "").strip()
    return int(v) if v.isdigit() else 0


def crew(day: dt.date, log=print) -> Crew:
    """The live book (read only). No board teams = an error: a board with
    everybody Unassigned says nothing."""
    from automations.icd_alerts import vantura_teams as VT
    from automations.recruiting_report.fill import _retry, open_by_key
    from automations.shared import vantura_stations as ST
    book = VT.for_day(day, log=log)
    if book is None:
        raise RuntimeError("could not read the teams off the NDS Sales Board")
    sh = open_by_key(VT.SHEET_ID)
    trainers, cars = {}, {}
    try:
        ws = sh.worksheet(ROLL_CALL)
        trainers = trainers_from(_retry(lambda: ws.get(ROLL_RANGE)))
    except Exception as e:  # noqa: BLE001 -- the new starts go Unassigned, the board still draws
        log("by-team: Roll Call trainers not read (%s: %s)" % (type(e).__name__, str(e)[:120]))
    try:
        st = sh.worksheet("Stations")
        for ride in ST.ride_grid(_retry(lambda: st.get(ST.READ_RANGE))):
            for rider in ride[1:]:
                if ride[0] and rider:
                    cars.setdefault(rider, ride[0])
    except Exception as e:  # noqa: BLE001
        log("by-team: car rides not read (%s: %s)" % (type(e).__name__, str(e)[:120]))
    return Crew(book, trainers, cars)


def summary(rows: List[Dict], book: Crew) -> List[tuple]:
    """[(team, reps, knocks, talk-tos, sales, [(rep, knocks, why)])], in the
    order the board draws them -- the run's log, and the numbers for a message."""
    from automations.total_knocks import pull as K
    from automations.weekly_knock_dispositions.teams import UNASSIGNED
    by: Dict[str, list] = {}
    for r in rows:
        rep = str(r.get(K.COL_REP) or "").strip()
        team, why = book.how(rep)
        by.setdefault(team or UNASSIGNED, []).append(
            (rep, _n(r.get(K.COL_TOTAL_KNOCKS)), _n(r.get(K.COL_TOTAL_TALK_TO)), _n(r.get(K.COL_SALE)), why))
    out = [(t, len(v), sum(x[1] for x in v), sum(x[2] for x in v), sum(x[3] for x in v),
            [(x[0], x[1], x[4]) for x in sorted(v, key=lambda x: -x[1])]) for t, v in by.items()]
    return sorted(out, key=lambda x: (x[0] == UNASSIGNED, -x[2], x[0].lower()))
