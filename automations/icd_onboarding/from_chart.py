"""The hand-owned columns, carried across from the D2D OBCL chart.

Megan, 2026-12-05: *"I want the onboarding at a glance sheet FULLY updated."*

WHAT WAS ACTUALLY MISSING. Classroom, Location and Campaign are the board's
hand-owned columns -- `board.BY_HAND` -- and every one of them was blank on
all 104 rows of Raf's week, because the board says "no system we read holds
them". That was true of the board's own sources. It is NOT true of the D2D
OBCL chart, which carries `Classroom`, `Location` and `Campaign` per person
and which the board is replacing ([[project_icd_onboarding_board]], "we won't
use Raf's OBCL once this is built out"). So they were never unknowable --
they were on the sheet this one is taking over from, and nobody had carried
them.

MATCHED ON EMAIL, falling back to the folded name. The board's own
`person_key` settles this: *"Email where there is one, else name. Email is
proof; a name is a guess."* It matters here more than usual, because the
chart's own `Name` column holds FIRST names -- "Addison", "Cesar", "Sean",
"Jonathan" and "Nathan" each name two different people on Raf's week of
11/30, and a first-name match would have put one person's classroom on
another's row.

ONLY INTO A BLANK CELL, EVER. A value already on the board is somebody's own
answer and beats anything carried in ([[feedback_dont_touch_user_data]]) --
including a later, better answer from the chart. Nothing here overwrites and
nothing here clears.

CARRIED, NOT DERIVED. Every value written is one a person typed about that
same person on the chart. Nothing is guessed from a name, a funnel or a
classroom's spelling -- the one rule `by_hand` exists to enforce, and the
write goes through `by_hand.write` so that it keeps enforcing it.

    PYTHONPATH=. .venv/bin/python -m automations.icd_onboarding.from_chart \
        --office raf --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import unicodedata
from typing import Dict, List, Optional

from automations.icd_onboarding import board as B
from automations.icd_onboarding import by_hand as BH

#: Chart label -> board column. Only the hand-owned three: everything else on
#: the board is filled from its own source and must not be typed over, which
#: `by_hand.write` refuses outright.
CARRY = {
    "Classroom": B.CLASSROOM,
    "Location": B.LOCATION,
    "Campaign": B.CAMPAIGN,
}


def _fold(text) -> str:
    """A name reduced to the letters two systems agree on.

    ACCENTS COME OFF. The board is seeded from ApplicantStream, where the
    applicant typed their own name; the chart was typed by somebody in the
    office. "Jos\u00e9" on one and "Jose" on the other is the single commonest
    way these two disagree in this business, and without this the row simply
    finds nobody -- silently, which is the worst way for it to be wrong.
    """
    flat = unicodedata.normalize("NFKD", str(text or "").lower())
    return "".join(c for c in flat if c.isalnum() and not unicodedata.combining(c))


def from_chart(values: List[List[str]], *, log=print
               ) -> Dict[str, Dict[str, str]]:
    """{match key: {board column: value}} for everyone on the tab's charts.

    Two keys per person -- "e:<email>" and "n:<foldedname>" -- so a caller can
    prefer the proof and still fall back. The same shape `board.person_key`
    returns, deliberately, so the two cannot drift.

    A LATER CHART WINS. The tab carries last week's chart as well as this
    week's (`find_charts` returns every one, in order), and a person on both
    has the newer answer further down.

    BUT ONE CHART THAT CONTRADICTS ITSELF CARRIES NOTHING. That rule is about
    two CHARTS; applied to two rows of the SAME chart it was quietly picking
    the lower one, which is not a newer answer -- it is a duplicate entry, and
    which of the two sits lower is an accident of typing order. Justin Garcia
    was on the chart of 11.30 twice on one chart, row 57 `Spectrum` with his
    classroom and row 70 `AT&T` with nothing else filled in, and the stub won:
    his campaign read AT&T, so Charter's own pass judged him on AT&T's list
    and his seven Charter boxes landed on a row that denied being Spectrum
    (2026-12-05). Carrying neither puts it in the log for a person to settle,
    which is what the board does everywhere else it cannot prove an answer.
    """
    from automations.shared import obcl_charts as oc

    out: Dict[str, Dict[str, str]] = {}
    # name -> the distinct emails seen under it, to catch the one case that
    # would blend two people into one answer (below).
    seen: Dict[str, set] = {}
    for ch in oc.find_charts(values):
        # THIS CHART'S OWN ANSWERS, kept apart so that a later chart can still
        # win while a chart arguing with itself does not. {key: {column: the
        # distinct values this one chart gives}}.
        here: Dict[str, Dict[str, set]] = {}
        cols = ch["cols"]
        fi, la, em = cols.get("Name"), cols.get("Last Name"), cols.get("Email")
        if not fi:
            continue
        for r in range(ch["start_row"], ch["end_row"] + 1):
            row = values[r - 1] if r - 1 <= len(values) - 1 else []

            def cell(i):
                return row[i - 1].strip() if i and i - 1 < len(row) else ""

            first = cell(fi)
            if not first or first == "Name":
                continue
            got = {}
            for label, column in CARRY.items():
                v = cell(cols.get(label))
                if v:
                    got[column] = v
            if not got:
                continue
            email = cell(em).lower()
            keys = []
            if email:
                keys.append("e:" + email)
            name = _fold("%s%s" % (first, cell(la)))
            if name:
                keys.append("n:" + name)
                seen.setdefault(name, set())
                if email:
                    seen[name].add(email)
            for k in keys:
                mine = here.setdefault(k, {})
                for column, v in got.items():
                    mine.setdefault(column, set()).add(v)

        # Only what this chart says with one voice reaches `out`, where a
        # later chart may still replace it.
        for k, columns in here.items():
            agreed = {c: next(iter(vs)) for c, vs in columns.items()
                      if len(vs) == 1}
            torn = {c: sorted(vs) for c, vs in columns.items() if len(vs) > 1}
            for c, vs in sorted(torn.items()):
                log("  %s: the chart gives %s twice over -- %s. Carrying "
                    "neither; settle it on the chart." % (k, c, " vs ".join(vs)))
            if agreed:
                out.setdefault(k, {}).update(agreed)

    # A NAME TWO PEOPLE ANSWER TO CARRIES NOTHING. Without this the two of
    # them merge -- `update` blends one person's classroom with the other's
    # campaign and the result looks like a real answer for both. Their own
    # "e:" keys are untouched, so whoever has an email still matches.
    for name, emails in seen.items():
        if len(emails) > 1:
            out.pop("n:" + name, None)
    return out


def plan(rows: List[Dict], carried: Dict[str, Dict[str, str]]
         ) -> Dict[str, Dict[str, str]]:
    """{board column: {full name: value}} -- only blanks, only matches.

    Returns the shape `by_hand.write` takes, one call per column.
    """
    want: Dict[str, Dict[str, str]] = {c: {} for c in CARRY.values()}
    for r in rows:
        # The name as `by_hand` will rebuild it from this same row, with its
        # spacing tidied so the log line reads as a name.
        full = " ".join(
            ("%s %s" % (r.get("Name", ""), r.get("Last Name", ""))).split())
        if not full:
            continue
        email = str(r.get("Email") or "").strip().lower()
        got = (carried.get("e:" + email) if email else None)
        if got is None:
            got = carried.get("n:" + _fold(full))
        if not got:
            continue
        for column, value in got.items():
            # BLANK ONLY. Their own answer wins, and a terminated row keeps
            # whatever it had when somebody marked it off.
            if str(r.get(column) or "").strip():
                continue
            want[column][full] = value
    return {c: v for c, v in want.items() if v}


def run(office_key: str = "raf", week_start: Optional[dt.date] = None, *,
        dry_run: bool = True, log=print) -> int:
    """Carry the chart's hand columns onto that office's board for the week."""
    from automations.icd_onboarding import fillers as F
    from automations.obcl_ov_sweep import config as OVC
    from automations.recruiting_report.fill import open_by_key
    from automations.shared import obcl_tabs

    week = week_start or B.week_start_of(dt.date.today())
    rows = B.for_week(F.rows_anywhere(office_key, week, log=log), week)
    if not rows:
        log("  nobody on %s's board for the week of %s"
            % (office_key, B.week_label(week)))
        return 0

    # THE CHART FOR THIS BOARD'S WEEK, never a near miss: `in_week` matches a
    # dated tab to the week being filled, so a Tuesday chart still answers for
    # the Sunday week and a DIFFERENT week's chart never does.
    book = open_by_key(OVC.SHEET_ID)
    titles = [w.title for w in book.worksheets()]
    title = obcl_tabs.in_week(titles, week)
    if not title:
        log("  no D2D OBCL tab for the week of %s -- nothing to carry."
            % B.week_label(week))
        return 0
    log("  reading %r" % title)
    carried = from_chart(book.worksheet(title).get_all_values(), log=log)
    log("  chart: %d people with at least one of %s"
        % (len({k for k in carried if k.startswith("e:")}),
           ", ".join(CARRY.values())))

    want = plan(rows, carried)
    if not want:
        log("  nothing to carry -- every matched row already has its own "
            "answer, or nobody matched.")
        return 0
    n = 0
    for column, pairs in want.items():
        log("%s: %d to fill" % (column, len(pairs)))
        n += BH.write(office_key, column, pairs, week,
                      dry_run=dry_run, log=log)
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--office", default="raf")
    ap.add_argument("--week", default="", help="any day in the week; "
                    "defaults to this one")
    ap.add_argument("--dry-run", action="store_true", dest="dry",
                    help="say what would be written and write nothing")
    ap.add_argument("--write", action="store_true",
                    help="actually write (the default is a dry run)")
    a = ap.parse_args(argv)
    week = None
    if a.week:
        week = B.week_start_of(dt.date.fromisoformat(a.week))
    run(a.office.strip().lower(), week, dry_run=not a.write)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
