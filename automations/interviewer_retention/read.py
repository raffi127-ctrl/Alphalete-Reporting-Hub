"""Read an office's AppStream Calendar day by day -> one Interview per ARS row.

READ-ONLY on AppStream. Each day's raw rows are cached in
output/interviewer_retention/days_<office>.json, so a re-run only reads the
days it doesn't have yet (pass --refresh to re-read).

How a day becomes ARS rows (rules in from_calendar.py, proven on 11280 11/24):
  * FIRST INTERVIEWS rows -> one Interview each for everyone who showed up,
    under their Done By interviewer, dated that day.
  * SECOND INTERVIEWS rows -> one Interview each (date2 = that day), listed
    under the interviewer who ran that person's 1st round (card step 1.5):
    the person's most recent 1st-round row before that day. Reading a couple
    of weeks before the window gives those matches something to find.
    A person who got a 2nd round was Answered + Booked on their 1st-round row,
    whatever the invite status said ("copy what they type").
  * A Done By name the office's interviewer_names.json doesn't have is kept as
    the full name and reported -- never guessed.

    python -m automations.interviewer_retention.read --office 11280 --from 2026-09-28 --through 2026-11-21
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.interviewer_retention import boxes as bx
from automations.interviewer_retention import from_calendar as fc

OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "interviewer_retention"


def cache_path(office: str) -> Path:
    return OUT_DIR / f"days_{office}.json"


def _sel(cell: str) -> str:
    m = re.search(r"SELECT=([^|;]*)", cell or "")
    return m.group(1).strip() if m else (cell or "").strip()


def _show(cell: str) -> str:
    c = cell or ""
    if "SELECT=" in c:
        return "offer"                 # 2nd round: the offer dropdown is showing
    if "(x)2" in c:
        return "radio2"
    if "(x)1" in c:
        return "radio1"
    return c.strip()                   # '2nd On Nov 25', 'First Day of Sales', or ''


def _phone(s: str) -> str:
    d = re.sub(r"\D", "", s or "")
    return d[-10:]


def parse_day(raw: List[List[str]]) -> Dict[str, List[Dict]]:
    """{'first': [...], 'second': [...]} of {name, phone, done_by, show, action, fus}."""
    heads, out = {}, {"first": [], "second": []}
    for r in raw:
        if r[0] == "SECTION":
            heads[r[1]] = r[2:]
            continue
        sec = r[1]
        kind = "second" if "SECOND" in sec.upper() else "first" if "FIRST INTERVIEW" in sec.upper() else ""
        if not kind:
            continue
        cells = dict(zip(heads.get(sec, []), r[2:]))
        name = f"{cells.get('First Name', '')} {cells.get('Last Name', '')}".strip()
        if not name:
            continue
        out[kind].append({"name": name, "key": fc._key(name),
                          "phone": _phone(cells.get("Phone", "")),
                          "done_by": _sel(cells.get("Done By", "")),
                          "show": _show(cells.get("Show Up", "")),
                          "action": cells.get("Action", ""),
                          "fus": _sel(cells.get("Follow Up Status", ""))})
    return out


def _is_test(key: str) -> bool:
    """'Test Test': a made-up applicant, never counted."""
    return bool(key) and all(re.fullmatch(r"test(er|ing)?\d*", w) for w in key.split())


def _nothing_marked(rec: Dict) -> bool:
    """Show Up = yes but nobody marked who interviewed them or how it went, and
    no 2nd round followed: NOT counted (Megan 12/28: "No, leave them out"; 64
    in six weeks, 62 of them not on the tracker either). They come back by
    themselves once AppStream has a Done By or a result."""
    return rec["interviewer"] == fc.NOT_MARKED and rec["qualify"] == bx.QUALIFY and not rec["answer"]


def _before(firsts: List, d: dt.date, day) -> List:
    """The 1st rounds a 2nd round on `d` can belong to: earlier days, or the
    same day when there is no earlier one (12/28: 1st + 2nd both 11/18, both
    typed that way on the tracker; the read was dropping the 2nd round)."""
    return [x for x in firsts if day(x) < d] or [x for x in firsts if day(x) == d]


def build(days: Dict[dt.date, List[List[str]]], names: Dict[str, str],
          today: Optional[dt.date] = None) -> Tuple[List[bx.Interview], Counter, List[str]]:
    """(interviews, unknown Done By names, 2nd rounds with no 1st round found)."""
    unknown, orphans = Counter(), []
    firsts: Dict[str, List[Tuple[dt.date, Dict]]] = {}
    parsed = {d: parse_day(raw) for d, raw in sorted(days.items())}

    def who(done_by: str) -> str:
        try:
            return fc.interviewer(done_by, names)
        except fc.UnknownInterviewer:
            unknown[done_by] += 1
            return done_by

    rows1: Dict[Tuple[str, dt.date], Dict] = {}
    for d, p in parsed.items():
        for r in p["first"]:
            got = fc.first_round(r["show"], r["action"], r["fus"])
            if got is None or _is_test(r["key"]):
                continue
            q, a, b = got
            rec = {"interviewer": who(r["done_by"]), "date1": d, "qualify": q, "answer": a, "booked": b}
            rows1[(r["key"], d)] = rec
            firsts.setdefault(r["key"], []).append((d, rec))
    rows2 = []
    for d, p in parsed.items():
        for r in p["second"]:
            if _is_test(r["key"]):
                continue
            before = _before(firsts.get(r["key"], []), d, lambda x: x[0])
            if not before:
                orphans.append(f"{d:%m/%d} {r['name']}")
                continue
            first = max(before, key=lambda x: x[0])[1]
            if first["qualify"] == bx.QUALIFY:
                first["answer"], first["booked"] = bx.ANSWERED, bx.BOOKED
            future = today is not None and d > today        # booked, not happened yet
            rows2.append(bx.Interview(first["interviewer"], None, booked=bx.BOOKED, date2=d,
                                      show2="" if future else fc.second_round(r["show"] == "offer", r["fus"])))
    rows = [bx.Interview(**rec) for rec in rows1.values() if not _nothing_marked(rec)] + rows2
    return rows, unknown, orphans


SELECT_ALL = "Meta+a" if sys.platform == "darwin" else "Control+a"     # Mac AND Windows


def day_view(page, tok: str, day: dt.date) -> List[List[str]]:
    """Open the Calendar day view (p=102) on `day` the way a person does --
    click the date box, select all, type, Enter (the picker ignores a value set
    by script) -- and return late_join_audit's row dump. Same as its _day_view,
    except select-all works on Windows too (it pressed Meta+a only). Hidden:
    runs in the headless session, nothing on screen."""
    from automations.late_join_audit import probe as lj
    ds = day.strftime("%m-%d-%Y")
    page.goto(f"https://applicantstream.com/index.cfm?rqst={tok}&p=102",
              wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(5000)
    for _ in range(3):
        try:
            box = page.locator("input[name='calDate']").first
            box.click(timeout=8000)
            page.wait_for_timeout(1000)
            box.press(SELECT_ALL)
            box.press_sequentially(ds, delay=60)
            try:
                with page.expect_navigation(timeout=20000, wait_until="domcontentloaded"):
                    box.press("Enter")
            except Exception:  # noqa: BLE001
                pass
            page.wait_for_timeout(4000)
        except Exception:  # noqa: BLE001
            page.wait_for_timeout(2000)
        banner = page.evaluate("() => { const m=(document.body.innerText||'').match("
                               "/Calendars for [0-9-]+/); return m ? m[0] : ''; }")
        if ds in banner:
            return page.evaluate(lj._DAY_JS)
    raise RuntimeError(f"the calendar never showed {ds}")


def build_people(days: Dict[dt.date, List[List[str]]], names: Dict[str, str],
                 today: Optional[dt.date] = None, left_out: Optional[List[Dict]] = None) -> List[Dict]:
    """One dict per ARS ROW (card step 3.12): each person who showed up to a 1st
    round, with their 2nd round's outcome on the same row -- the shape the
    interviewers type. The latest 2nd-round appearance after the 1st round wins
    (a reschedule moves the date). Keys: name, key, date1, interviewer,
    qualify, answer, booked, date2, show2, offered, bob. People with nothing
    marked (_nothing_marked) are not returned; they go on `left_out` if given."""
    parsed = {d: parse_day(raw) for d, raw in sorted(days.items())}
    people: Dict[Tuple[str, dt.date], Dict] = {}
    for d, p in parsed.items():
        for r in p["first"]:
            got = fc.first_round(r["show"], r["action"], r["fus"])
            if got is None or _is_test(r["key"]):
                continue
            try:
                who = fc.interviewer(r["done_by"], names)
            except fc.UnknownInterviewer:
                who = r["done_by"]
            q, a, b = got
            people[(r["key"], d)] = {"name": r["name"], "key": r["key"], "date1": d, "interviewer": who,
                                     "qualify": q, "answer": a, "booked": b, "date2": None,
                                     "show2": "", "offered": "", "bob": ""}
    by_key: Dict[str, List[Dict]] = {}
    for p in people.values():
        by_key.setdefault(p["key"], []).append(p)
    for d, p in parsed.items():
        for r in p["second"]:
            mine = _before(by_key.get(r["key"], []), d, lambda x: x["date1"])
            if not mine:
                continue
            row = max(mine, key=lambda x: x["date1"])
            row["answer"], row["booked"], row["date2"] = bx.ANSWERED, bx.BOOKED, d
            if today is not None and d > today:            # booked ahead: no outcome yet
                row["show2"], row["offered"], row["bob"] = "", "", ""
                continue
            row["show2"] = fc.second_round(r["show"] == "offer", r["fus"])
            row["offered"], row["bob"] = (fc.offered_bob(r["action"], r["fus"])
                                          if row["show2"] == bx.SHOWED else ("", ""))
    everyone = sorted(people.values(), key=lambda x: (x["date1"], x["name"]))
    if left_out is not None:
        left_out += [p for p in everyone if _nothing_marked(p)]
    return [p for p in everyone if not _nothing_marked(p)]


LIST_LABEL = "First Interviews Showed Up"     # the Retention Details list with ad + rating


def clean_ad(subject: str) -> str:
    """AppStream's 'Ad (Subject Line)' -> the ad title the interviewers type.
    '[Action required] New application for AT&T Sales Rep, Frisco, TX' ->
    'AT&T Sales Rep, Frisco, TX'. Checked 11/23-11/28 on 11280: 275 of 279
    match the typed Ad Title."""
    s = re.sub(r"^\s*\[[^\]]*\]\s*", "", subject or "")
    s = re.sub(r"^\s*(new application for|indeed\s*/)\s*", "", s, flags=re.I)
    return s.strip()


def star(rating: str) -> str:
    """AppStream rating '3' -> '3 Star' (the ARS dropdown); 0 / blank -> ''.
    Checked 11/23-11/28 on 11280: 266 of 279 match the typed Star Rating."""
    m = re.match(r"\s*([1-5])\b", str(rating or ""))
    return f"{m.group(1)} Star" if m else ""


def lists_path(office: str) -> Path:
    return OUT_DIR / f"lists_{office}.json"


def read_lists(office: str, days: List[dt.date], headless: bool = True) -> Dict[dt.date, List[Dict]]:
    """Card step 3.9.5: the Retention Details list behind 'First Interviews
    Showed Up' for each day -> [{key, ad, rating}]. The calendar has neither
    column (its Rating is blank, its Job Board just says 'Indeed')."""
    from automations.applicant_tracker import applicantstream as A
    from automations.linkedin_2nd_round_contacts.run import _READ_TABLE, _count
    from automations.second_round_report.appstream_people import _hdr, _open_on
    from automations.shared.tableau_patchright import appstream_direct_session
    out: Dict[dt.date, List[Dict]] = {}
    with appstream_direct_session(headless=headless, verbose=False) as page:
        app = A.ApplicantStream()
        app.page = page
        app._capture_token()
        app.select_office(office)
        for d in days:
            if d.weekday() == 6:
                continue
            if _hdr(d) not in set(_open_on(app, d)):
                continue
            h = app.detail_href(LIST_LABEL, _hdr(d))
            if not h or not _count(h):
                out[d] = []
                continue
            app._goto_detail(h)
            t = app.page.evaluate(_READ_TABLE)
            head = [" ".join((x or "").lower().split()) for x in t["header"]]
            col = lambda *names: next((head.index(n) for n in names if n in head), None)  # noqa: E731
            fi, li = col("first name"), col("last name")
            ri, ai = col("rating"), col("ad (subject line)", "ad")
            rows = []
            for r in t["rows"]:
                g = lambda i: (r[i] if i is not None and i < len(r) else "").strip()  # noqa: E731
                if g(fi) or g(li):
                    rows.append({"key": fc._key(f"{g(fi)} {g(li)}"), "ad": clean_ad(g(ai)), "rating": star(g(ri))})
            out[d] = rows
            print(f"  {office} {d:%a %m/%d}: {len(rows)} on the ad/rating list", flush=True)
    return out


def load_lists(office: str) -> Dict[dt.date, List[Dict]]:
    p = lists_path(office)
    if not p.exists():
        return {}
    return {dt.date.fromisoformat(k): v for k, v in json.loads(p.read_text(encoding="utf-8")).items()}


def save_lists(office: str, lists: Dict[dt.date, List[Dict]]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    lists_path(office).write_text(json.dumps({d.isoformat(): v for d, v in sorted(lists.items())},
                                             ensure_ascii=False), encoding="utf-8")


def add_ads(people: List[Dict], lists: Dict[dt.date, List[Dict]]) -> None:
    """Put each person's ad + star rating on their row (same name, same day)."""
    by = {(r["key"], d): r for d, rows in lists.items() for r in rows}
    for p in people:
        hit = by.get((p["key"], p["date1"]))
        p["ad"], p["rating"] = (hit["ad"], hit["rating"]) if hit else ("", "")


def read_days(office: str, days: List[dt.date], headless: bool = True) -> Dict[dt.date, List[List[str]]]:
    from automations.shared.tableau_patchright import appstream_direct_session
    from automations.sms_thread_dump import run as dump
    out = {}
    with appstream_direct_session(headless=headless, verbose=False) as page:
        tok = dump._rqst(page)
        if not tok:
            raise RuntimeError("no rqst token on the AppStream console page")
        page.goto(f"https://www.applicantstream.com/index.cfm?p=104&rqst={tok}&newOfficeId={office}")
        page.wait_for_load_state("networkidle")
        time.sleep(1.0)
        for d in days:
            out[d] = day_view(page, tok, d)
            n = sum(1 for r in out[d] if r[0] == "ROW")
            print(f"  {office} {d:%a %m/%d}: {n} rows", flush=True)
    return out


def load_cache(office: str) -> Dict[dt.date, List[List[str]]]:
    p = cache_path(office)
    if not p.exists():
        return {}
    return {dt.date.fromisoformat(k): v for k, v in json.loads(p.read_text(encoding="utf-8")).items()}


def save_cache(office: str, days: Dict[dt.date, List[List[str]]]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cache_path(office).write_text(json.dumps({d.isoformat(): v for d, v in sorted(days.items())},
                                             ensure_ascii=False), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="interviewer_retention.read")
    ap.add_argument("--office", required=True)
    ap.add_argument("--from", dest="start", required=True, help="YYYY-MM-DD")
    ap.add_argument("--through", required=True, help="YYYY-MM-DD")
    ap.add_argument("--refresh", action="store_true")
    a = ap.parse_args(argv)
    lo, hi = dt.date.fromisoformat(a.start), dt.date.fromisoformat(a.through)
    want = [lo + dt.timedelta(days=i) for i in range((hi - lo).days + 1)]
    want = [d for d in want if d.weekday() != 6]                 # no Sundays
    have = load_cache(a.office)
    todo = want if a.refresh else [d for d in want if d not in have]
    print(f"{a.office}: {len(want)} days wanted, {len(todo)} to read")
    if todo:
        got = read_days(a.office, todo)
        have.update(got)
        save_cache(a.office, have)
    rows, unknown, orphans = build({d: have[d] for d in want if d in have}, fc.load_names(a.office))
    print(f"{len(rows)} ARS rows built | unknown Done By: {dict(unknown)} | "
          f"2nd rounds with no 1st round in range: {len(orphans)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
