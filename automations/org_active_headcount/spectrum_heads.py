"""Spectrum's active heads inside Rafael Hidalgo's ONE row (Eve 2026-12-13).

"manejarlo igual que hacíamos con Carlos vendiendo B2B y BOX": one line, and the
number is his two campaigns together: the AT&T tracker's Rep Count + the reps
who sold Spectrum that week and no AT&T (nobody twice).

WHERE THE SPECTRUM HEADS COME FROM: workbook 'Alphalete SALES BOARD 2025' -> tab
'Sales Board WE m.d' -> rows whose 'Campaign' is Spectrum -> a number above 0 in
the 'Apps' column of any day Monday..that day. First-week reps count, as they do
in the AT&T tracker.
NOT Charter's Tableau: a rep without their own code yet is written under
somebody else's there, so it runs short (WE 12.06: 21 against 28 on the board;
'Rafael Hidalgo' himself shows as a rep), and it is 2-7 days late. The board's
AT&T rows agree with the AT&T tracker (WE 12.06: 41 = 41; Sat 12/12: 42 = 42).

Each day cell carries a note 'ATT 42 + Spectrum 33', so a sale typed on the
board later corrects the Spectrum part without touching AT&T. A cell somebody
retyped no longer adds up to its note and is left alone.

THE APPS DO come from Charter, late: the boards' closed weeks keep growing after
the Tuesday roll (org_sales_board.spectrum_pull.refresh_closed), so the closed
weeks' App Avgs are recomputed too (plan_closed_avgs).
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Dict, Iterable, Optional, Set, Tuple

OWNER = "Rafael Hidalgo"
NOTE = re.compile(r"ATT (\d+) \+ Spectrum (\d+)")
DAY = dt.timedelta(days=1)


def monday(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


class Heads:
    """(rep, day) pairs with a sale, per campaign."""

    def __init__(self, spectrum: Iterable[Tuple[str, dt.date]],
                 att: Iterable[Tuple[str, dt.date]] = ()):
        self.sp, self.att = set(spectrum), set(att)

    @staticmethod
    def _who(sells, day) -> Set[str]:
        return {k for k, d in sells if monday(day) <= d <= day}

    def on(self, day: dt.date) -> int:
        return len(self._who(self.sp, day) - self._who(self.att, day))


def from_boards(grids: Dict[dt.date, list]) -> Heads:
    """Heads off {week ending: the Sales Board tab's grid}."""
    from automations.spectrum_form_audit import audit as A
    got = {}
    for camp in ("spectrum", "att"):
        got[camp] = set()
        for we, g in grids.items():
            for name, days in A.read_board(g, we, camp).apps.items():
                got[camp] |= {(A.clean_name(name).lower(), d) for d, n in days.items() if n > 0}
        if not got[camp]:
            raise ValueError(f"no {camp} sale on the Sales Board")
    return Heads(got["spectrum"], got["att"])


def load(sunday: dt.date, weeks: int = 2) -> Heads:
    """The week ending `sunday` and the ones before it."""
    from automations.leaders_call.spectrum import SHEET_ID
    from automations.recruiting_report.fill import open_by_key
    book, grids = open_by_key(SHEET_ID), {}
    titles = {w.title.strip().lower(): w for w in book.worksheets()}
    for i in range(weeks):
        we = sunday - 7 * i * DAY
        ws = (titles.get(f"sales board we {we.month}.{we.day}")
              or titles.get(f"sales board we {we.month}.{we.day:02d}"))
        if ws is None:
            raise ValueError(f"no Sales Board tab for WE {we}")
        grids[we] = ws.get_all_values()
    return from_boards(grids)


def plan_closed_avgs(V, ac, logfn=print, weeks: int = 3):
    """[(a1, value)] App Avg cells of the last closed weeks that a late Spectrum
    sale moved: OWNER's and the totals', apps off All Campaigns over the heads
    already on the tab."""
    from automations.org_active_headcount import daily as d
    dl, og = d.find_daily(V), d.find_ongoing(V)
    if not (og["avg"] and all(og["avg"]) and all(dl["avg"])):
        return []
    head = next(r for r in range(1, len(ac) + 1) if d._WE_ANY_C.match(d._c(ac, r, 3)))
    col = {d._c(ac, head, k): k for k in range(3, len(ac[head - 1]) + 1)}
    end = next(r for r in range(head, len(ac) + 1) if d._c(ac, r, 1).lower() == "totals")
    mine = next((r for r in range(head, end) if d._c(ac, r, 2).lower() == OWNER.lower()), None)
    row = next((r for r in og["rows"] if d._c(V, r, 2).lower() == OWNER.lower()), None)
    stack = {d._c(V, r, 1): r for r in d.find_stack(V, dl["totals"])}
    ac_row = {d._c(ac, r, 1): r for r in range(end, len(ac) + 1)
              if d.WE_ANY.match(d._c(ac, r, 1))}
    out = []

    def put(r, k, apps, heads):
        if apps is None or not heads:
            return
        v = round(apps / heads, 1)
        if d._c(V, r, k) and abs(d._num_f(d._c(V, r, k)) - v) > 1e-6:
            out.append((f"{d.A(k)}{r}", v))
    for i in range(1, min(weeks + 1, len(og["wcols"]))):
        k, label = og["wcols"][i]
        m = d.WE_ANY.match(label)
        if label not in col or not m or not mine or not row:
            continue
        put(row, og["avg"][i], d._num(d._c(ac, mine, col[label])), d._num(d._c(V, row, k)))
        put(og["totals"], og["avg"][i], d._num(d._c(ac, end, col[label])),
            d._num(d._c(V, og["totals"], k)))
        short = f"WE {int(m.group(1))}.{int(m.group(2))}"
        sr, ar, cum = stack.get(short), ac_row.get(short), 0
        if sr and ar:
            for j, dk in enumerate(dl["days"]):
                cum += d._num(d._c(ac, ar, 3 + j)) or 0
                put(sr, dl["avg"][j], cum, d._num(d._c(V, sr, dk)))
    if out:
        logfn(f"  App Avg: {len(out)} closed-week cell(s) moved by late Spectrum sales")
    return out


def parts_of(cell, note: str) -> Optional[Tuple[int, int]]:
    """(ATT, Spectrum) of a cell this module wrote; None when it was retyped."""
    m = NOTE.search(note or "")
    try:
        ok = bool(m) and int(str(cell).strip()) == int(m.group(1)) + int(m.group(2))
    except ValueError:
        return None
    return (int(m.group(1)), int(m.group(2))) if ok else None


def note_of(att: int, sp: int, extra: str = "") -> str:
    return (extra + "\n" if extra else "") + f"ATT {att} + Spectrum {sp}"


def plan_day(V, day: dt.date, today: dt.date, heads: Optional[Heads], *,
             notes: Optional[Dict[str, str]], notes_out: Dict[str, str],
             logfn=print, **kw):
    """daily.plan_day with OWNER's row read as AT&T alone and written as both.
    `heads` None (Sales Board unreadable) = this week's last known Spectrum count."""
    from automations.org_active_headcount import daily as d
    notes = notes or {}
    dl = d.find_daily(V)
    row = next((r for r, n, _ in dl["rows"] if n.lower() == OWNER.lower()), None)
    if row is None:
        return d.plan_day(V, day, today, logfn=logfn, notes=notes, notes_out=notes_out, **kw)
    G = [list(r) for r in V]
    known = None
    for k in dl["days"]:
        got = parts_of(d._c(V, row, k), notes.get(f"{d.A(k)}{row}", ""))
        if got:
            G[row - 1][k - 1] = str(got[0])
            if k <= dl["days"][day.weekday()]:
                known = got[1]
    sunday = monday(day) - DAY
    lw = d._num(d._c(V, row, dl["lastw"])) if dl.get("lastw") else None
    if heads and lw is not None:
        G[row - 1][dl["lastw"] - 1] = str(max(lw - heads.on(sunday), 0))
    sp = heads.on(day) if heads else known
    ups = d.plan_day(G, day, today, logfn=logfn, notes=notes, notes_out=notes_out, **kw)
    a1 = f"{d.A(dl['days'][day.weekday()])}{row}"
    out = [(a, v) for a, v in ups if a != a1]
    att = next((v for a, v in ups if a == a1), None)
    if sp is None:
        if att is not None:
            notes_out.pop(a1, None)
            logfn(f"    {OWNER}: Spectrum heads not readable -- left for the next run")
        return out
    old = parts_of(d._c(V, row, dl["days"][day.weekday()]), notes.get(a1, ""))
    if att is None and old and old[1] != sp:
        att = old[0]                        # a sale typed later: correct it
    if isinstance(att, int):
        keep = notes_out.get(a1, notes.get(a1, "") if old else "")
        keep = NOTE.sub("", keep).strip()
        out.append((a1, att + sp))
        notes_out[a1] = note_of(att, sp, keep)
    elif att is not None:
        out.append((a1, att))
    return out
