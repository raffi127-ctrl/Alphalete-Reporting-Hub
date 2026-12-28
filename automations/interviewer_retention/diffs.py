"""What isn't the same this week: AppStream vs what the interviewers typed.

Since 2026-12-28 the typed side is Camila's web tracker (tracker.py), not the
ARS tab: the interviewers stopped typing on the ARS tabs around 12/7.

Megan 2026-11-29: "I want to run it this week on our own sheet to see what
isn't the same from theirs." One row per applicant whose row differs, on a
"Differences" tab of OUR test copy (rewritten every run; the interviewers'
tracker is only read). Three kinds:
  * typed in the tracker, but a field differs   -> which field, AppStream vs typed
  * in AppStream, never typed in the tracker   -> "Not typed"
  * typed in the tracker, not in AppStream      -> "Not in AppStream"
A name typed with a small typo is paired with its AppStream person and is not
a difference (Megan 12/3: "we should just match that").
A blank Done By in AppStream is listed as its own difference, never guessed.

    python -m automations.interviewer_retention.diffs --office 11280 --week 2026-11-29         # print
    python -m automations.interviewer_retention.diffs --office 11280 --week 2026-11-29 --write # + the tab
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from typing import Dict, List, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.interviewer_retention import check as ck
from automations.interviewer_retention import from_calendar as fc

TAB = "Differences"
FIELDS = [("interviewer", "1st round interviewer", "Interviewer"), ("qualify", "qualify", "Qualify"),
          ("answer", "answer call", "Answer Call"), ("booked", "booked to 2nd rd", "Booked to 2nd"),
          ("date2", "date 2nd rd", "Date 2nd Rd"), ("show2", "showed up to 2nd round", "Showed Up 2nd"),
          ("offered", "offered positon", "Offered"), ("bob", "bob", "BOB"),
          ("ad", "ad title", "Ad Title"), ("rating", "star rating", "Star Rating")]
DAY_SHIFT = 4          # same person, 1st round logged up to this many days apart (12/11 vs 12/14)
HEADER = ["Date 1st Rd", "Applicant", "What's different", "AppStream says", "Typed says",
          "Interviewer (AppStream)", "Interviewer (typed)"]


def typed_rows(grid, lo: dt.date, hi: dt.date) -> Dict[Tuple[str, dt.date], Dict]:
    head = [ck._norm(h) for h in grid[0]]
    col = {k: head.index(h) if h in head else head.index("offered position") for k, h, _ in FIELDS}
    c1, cn = head.index("date 1st rd"), head.index("full name")
    out = {}
    for r in grid[1:]:
        d1 = ck._date(r[c1] if c1 < len(r) else "")
        name = ck._txt(r[cn] if cn < len(r) else "").strip()
        if not d1 or not name or not (lo <= d1 <= hi):
            continue
        rec = {"name": name, "date1": d1}
        for k, _, _ in FIELDS:
            v = r[col[k]] if col[k] < len(r) else ""
            rec[k] = ck._date(v) if k == "date2" else ck._txt(v).strip()
        out[(fc._key(name), d1)] = rec
    return out


def wide_rows(grid, lo: dt.date, hi: dt.date) -> Dict[Tuple[str, dt.date], Dict]:
    span = dt.timedelta(days=DAY_SHIFT)
    return typed_rows(grid, lo - span, hi + span)


def _show(v) -> str:
    if isinstance(v, dt.date):
        return f"{v.month}/{v.day}"
    return v or "(blank)"


def _pair_spellings(mine: Dict, typed: Dict) -> Dict:
    """Same day, nearly the same name (one typo: 'Abdula' / 'Adbula') -> the
    same person. Returns {appstream key: typed key} for those pairs only."""
    import difflib
    pairs = {}
    only_a = [k for k in mine if k not in typed]
    only_t = {k for k in typed if k not in mine}
    for ka in only_a:
        best = max(((difflib.SequenceMatcher(None, ka[0], kt[0]).ratio(), kt)
                    for kt in only_t if kt[1] == ka[1]), default=(0, None))
        if best[0] >= 0.85:
            pairs[ka] = best[1]
            only_t.discard(best[1])
            continue
        # same first name that day and the rest nearly the same ('Shahab' / 'Shabah'),
        # or one name is the other plus an extra last name ('Cindy Hurtado Garcia')
        a = ka[0].split()
        close = [kt for kt in only_t if kt[1] == ka[1] and len(a) > 1 and len(kt[0].split()) > 1
                 and kt[0].split()[0] == a[0]
                 and (set(a) <= set(kt[0].split()) or set(kt[0].split()) <= set(a)
                      or difflib.SequenceMatcher(None, ka[0], kt[0]).ratio() >= 0.8)]
        if len(close) != 1:                       # the exact same name on a nearby day
            near = [kt for kt in only_t if kt[0] == ka[0] and abs((kt[1] - ka[1]).days) <= DAY_SHIFT]
            close = sorted(near, key=lambda kt: abs((kt[1] - ka[1]).days))[:1]
        if close:
            pairs[ka] = close[0]
            only_t.discard(close[0])
    return pairs


def differences(people: List[Dict], typed: Dict, lo: dt.date, hi: dt.date) -> Tuple[List[List], Dict[str, int]]:
    """`typed` may reach DAY_SHIFT days past lo..hi (wide_rows) so a person logged
    on another day still pairs up; only lo..hi is reported, by AppStream's day."""
    span = dt.timedelta(days=DAY_SHIFT)
    mine = {(p["key"], p["date1"]): p for p in people if lo - span <= p["date1"] <= hi + span}
    typed = dict(typed)
    for ka, kt in _pair_spellings(mine, typed).items():
        t = typed.pop(kt)
        t["spelled"] = t["name"]
        typed[ka] = t
    rows, n = [], {"both": 0, "same": 0, "differ": 0, "not_typed": 0, "not_in_appstream": 0}
    for key in sorted(set(mine) | set(typed), key=lambda k: (k[1], k[0])):
        a, t = mine.get(key), typed.get(key)
        d = key[1]
        if not lo <= d <= hi:
            continue
        if a and not t:
            n["not_typed"] += 1
            rows.append([f"{d.month}/{d.day}", a["name"], "Not typed in the tracker",
                         f"{a['qualify']} · {a['answer'] or '-'} · {a['booked'] or '-'}", "", a["interviewer"], ""])
            continue
        if t and not a:
            n["not_in_appstream"] += 1
            rows.append([f"{d.month}/{d.day}", t["name"], "Not in AppStream as showing up that day", "",
                         f"{t['qualify'] or '-'} · {t['answer'] or '-'}", "", t["interviewer"]])
            continue
        n["both"] += 1
        diff = [] if t["date1"] == d else [("Date 1st Rd", _show(d), _show(t["date1"]))]
        # a name typed with a typo ('Thierman-' for Thieman) is the same person and
        # a MATCH, not a difference (Megan 12/3: "we should just match that")
        for k, _, label in FIELDS:
            av, tv = a.get(k, ""), t[k]
            if k == "interviewer" and av == fc.NOT_MARKED:
                diff.append(("Done By blank in AppStream", "(blank)", tv))
                continue
            if k == "ad" and fc._key(av or "") == fc._key(tv or ""):
                continue
            if (av or "") != (tv or ""):
                diff.append((label, _show(av), _show(tv)))
        if not diff:
            n["same"] += 1
            continue
        n["differ"] += 1
        for label, av, tv in diff:
            rows.append([f"{d.month}/{d.day}", a["name"], label, av, tv, a["interviewer"], t["interviewer"]])
    return rows, n


def write_tab(sheet_id: str, rows: List[List], n: Dict[str, int], title: str) -> None:
    import gspread
    from automations.recruiting_report.fill import _retry, open_by_key
    sh = _retry(open_by_key, sheet_id)
    try:
        ws = _retry(sh.worksheet, TAB)
    except gspread.exceptions.WorksheetNotFound:   # first run: make our own tab
        # (12/3: a bare except here took Lucy 3's read-quota 429 for "no tab"
        #  and died on "Differences already exists")
        ws = _retry(sh.add_worksheet, TAB, rows=max(len(rows) + 20, 200), cols=len(HEADER))
    _retry(ws.clear)
    top = [[title], [f"Same: {n['same']}  ·  Differ: {n['differ']}  ·  Not typed: {n['not_typed']}  ·  "
                     f"Not in AppStream: {n['not_in_appstream']}  (people on both: {n['both']})"], [], HEADER]
    if ws.row_count < len(top) + len(rows) + 5:
        _retry(ws.add_rows, len(top) + len(rows) + 5 - ws.row_count)
    _retry(ws.update, values=top + rows, range_name="A1", value_input_option="RAW")
    _retry(ws.format, "A1:G1", {"textFormat": {"bold": True, "fontSize": 12}})
    _retry(ws.format, "A4:G4", {"textFormat": {"bold": True},
                                "backgroundColor": {"red": .93, "green": .93, "blue": .93}})
    _retry(ws.freeze, rows=4)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="interviewer_retention.diffs")
    ap.add_argument("--office", default="11280")
    ap.add_argument("--week", required=True, help="the week's Sunday label (end of week), YYYY-MM-DD")
    ap.add_argument("--write", action="store_true", help="write the Differences tab on the test copy")
    a = ap.parse_args(argv)
    from automations.interviewer_retention import offices as of
    from automations.interviewer_retention import read as rd
    from automations.interviewer_retention import write as wr
    from automations.interviewer_retention import tracker as tr
    anchor = dt.date.fromisoformat(a.week)
    lo, hi = anchor - dt.timedelta(days=6), anchor - dt.timedelta(days=1)
    tab = of.owner_of(a.office)
    grid = tr.grid(tab, fc.load_names(a.office))
    people = rd.build_people(rd.load_cache(a.office), fc.load_names(a.office))
    rd.add_ads(people, rd.load_lists(a.office))
    rows, n = differences(people, wide_rows(grid, lo, hi), lo, hi)
    title = f"{tab}: AppStream vs typed, Mon {lo.month}/{lo.day} to Sat {hi.month}/{hi.day}"
    print(title); print(n)
    for r in rows[:15]:
        print("  ", " | ".join(str(x) for x in r))
    if a.write:
        write_tab(wr.TEST_COPY, rows, n, title)
        print(f"written to the '{TAB}' tab of the test copy ({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
