"""One-off READ-ONLY AppStream probe, run on Lucy 3 (its login stays signed in).

Answers open questions on the project card, and writes the answers to tabs
on the TEST COPY (never the real ARS workbooks):

  "Probe - office proof"  (card step 4.7.5) for every ARS tab with no office
      id yet: each lead (another Hub list's id, or AppStream's office search)
      PROVEN on a real day -- the tab's latest day with 5+ typed: how many of
      the people who showed up in that office's calendar are typed on that tab
      the same day. A name match alone is never taken as proof.
  "Probe - ads"      (card step 3.9.5) Raf's (11280) Retention Details list
      behind "First Interviews Showed Up", every column as AppStream shows it,
      for the days asked -- to find which columns carry the ad and the rating.

    python -m automations.interviewer_retention.lucy_probe            # office ids only
    python -m automations.interviewer_retention.lucy_probe --ads      # + Raf's ad/rating list
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
from typing import Dict, List, Set, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.interviewer_retention import check as ck
from automations.interviewer_retention import from_calendar as fc
from automations.interviewer_retention import offices as of
from automations.interviewer_retention import read as rd
from automations.interviewer_retention import write as wr

# Card 4.7.5, round 2 (11/30): ids other Hub lists give for the tabs still
# without one. A list is a lead, never proof: each is PROVEN on a real day.
CANDIDATES = {
    "Calvin Ribero": ["22162"],          # first_to_second_below_mark/owner-office-ids.json
    "Emiliano Villagrana": ["22001"],    # 'Milly Villagrana', Vincere Marketing (focus office mapping)
    "Miguel Zaragoza": ["24145"],        # office-mapping.json; #24145-nobilis-marketing-group channel
    "Nii Teiko": ["23275"],              # 'Nii Tagoe' in AppStream (owner-tab-aliases.json)
    "Omar Mohammad": ["24232"],          # omar_daily_update; #24232-kalkan-marketing channel
}
# No list has an id for these: type the name into AppStream's office search.
SEARCH = {"David Robinson": ["Robinson", "Iverson", "Dana"],   # Slack note: 'Dana Iverson's office'
          "Nicolás Luján": ["Lujan", "Luján", "Nicolas"]}
SKIP = {"Raf Hidalgo 2nd funnel"}        # retired: 23965 is now Algemar Kennel El Paso (ad_photo_threads config)

def _search(page, tok: str, q: str) -> Tuple[List[Tuple[str, str]], str]:
    """AppStream's office switcher (#searchMC, on the Retention Details page)
    for `q` -> [(office id, owner / company)], note. Real keystrokes, the same
    way applicantstream.select_office drives it (11/30: setting the box's value
    from script found no switcher on the calendar page)."""
    from automations.applicant_tracker import applicantstream as A
    app = A.ApplicantStream()
    app.page = page
    app.token = tok
    app._reload_console()
    if not app._focus_search_box():
        return [], "no office search box on the page"
    box = page.locator("#searchMC")
    box.fill("")
    box.type(q, delay=60)
    try:
        page.locator("ul.ui-autocomplete li").first.wait_for(timeout=10000)
    except Exception:  # noqa: BLE001
        return [], "nothing came up"
    page.wait_for_timeout(800)
    raw = [t for t in page.locator("ul.ui-autocomplete li").all_inner_texts() if t.strip()]
    box.fill("")
    return _parse_offices(raw), f"{len(raw)} shown: " + " / ".join(" ".join(x.split()) for x in raw)[:300]


def _typed_by_day(book_id: str, tab: str, upto: dt.date) -> Dict[dt.date, Set[str]]:
    """{day: names typed that day} for the 4 weeks before `upto` (one read)."""
    from automations.recruiting_report.fill import _retry, open_by_key   # 12/1: Lucy 3 hit the read quota
    sh = _retry(open_by_key, book_id)
    ws = next((w for w in _retry(sh.worksheets) if w.title.strip().lower() == tab.strip().lower()), None)
    if ws is None:                       # renamed / removed since the roster was built
        return {}
    grid = _retry(ws.get_all_values, value_render_option="UNFORMATTED_VALUE")
    head = [ck._norm(h) for h in grid[0]] if grid else []
    if "date 1st rd" not in head or "full name" not in head:
        return {}
    c1, cn = head.index("date 1st rd"), head.index("full name")
    out: Dict[dt.date, Set[str]] = {}
    for r in grid[1:]:
        d = ck._date(r[c1]) if c1 < len(r) else None
        if d and upto - dt.timedelta(days=28) <= d <= upto and cn < len(r) and str(r[cn]).strip():
            out.setdefault(d, set()).add(fc._key(str(r[cn])))
    return out


def _proof_day(typed: Dict[dt.date, Set[str]]) -> dt.date | None:
    """The latest day with 5+ typed, else the busiest day; None if nothing typed."""
    if not typed:
        return None
    busy = [d for d, v in typed.items() if len(v) >= 5]
    return max(busy) if busy else max(typed, key=lambda d: (len(typed[d]), d))


def _write(tab: str, rows: List[List]) -> None:
    from automations.recruiting_report.fill import open_by_key
    sh = open_by_key(wr.TEST_COPY)
    try:
        ws = sh.worksheet(tab)
    except Exception:  # noqa: BLE001
        ws = sh.add_worksheet(tab, rows=max(len(rows) + 10, 100), cols=max(len(r) for r in rows) + 1)
    ws.clear()
    width = max(len(r) for r in rows)
    if ws.row_count < len(rows) + 5:
        ws.add_rows(len(rows) + 5 - ws.row_count)
    if ws.col_count < width:
        ws.add_cols(width - ws.col_count)
    ws.update(values=[[str(c) for c in r] + [""] * (width - len(r)) for r in rows],
              range_name="A1", value_input_option="RAW")
    print(f"wrote {len(rows)} rows to '{tab}' on the test copy", flush=True)


def _parse_offices(raw: List[str]) -> List[Tuple[str, str]]:
    out = []
    for s in raw or []:
        parts = [p.strip() for p in re.split(r"[\n|]", s) if p.strip()]
        m = re.match(r"(\d{4,6})\s*(.*)", parts[0]) if parts else None
        if m:
            out.append((m.group(1), " | ".join([m.group(2)] + parts[1:]).strip(" |")))
    return out


def _showed(page, tok: str, office: str, day: dt.date) -> Set[str]:
    page.goto(f"https://www.applicantstream.com/index.cfm?p=104&rqst={tok}&newOfficeId={office}")
    page.wait_for_load_state("networkidle")
    time.sleep(1.0)
    raw = rd.day_view(page, tok, day)
    return {r["key"] for r in rd.parse_day(raw)["first"]
            if fc.first_round(r["show"], r["action"], r["fus"]) is not None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="interviewer_retention.lucy_probe")
    ap.add_argument("--ads", action="store_true", help="also dump Raf's ad/rating list (done 11/29)")
    ap.add_argument("--ads-office", default="11280")
    ap.add_argument("--ads-from", default="2026-11-23")
    ap.add_argument("--ads-through", default="2026-11-28")
    a = ap.parse_args(argv)
    from automations.applicant_tracker import applicantstream as A
    from automations.first_to_second_below_mark.ars_reports import ARS_WORKBOOKS
    from automations.linkedin_2nd_round_contacts.run import _READ_TABLE, _count
    from automations.second_round_report.appstream_people import _hdr, _open_on
    from automations.shared.tableau_patchright import appstream_direct_session
    from automations.sms_thread_dump import run as dump

    roster = json.loads(of.ROSTER_FILE.read_text(encoding="utf-8"))
    targets = [r for r in roster if not r["office_id"] and r["tab"].strip() not in SKIP]
    yesterday = dt.date.today() - dt.timedelta(days=1)
    proof = [["ARS tab", "Workbook", "Candidate office", "Where the candidate came from", "Proof day",
              "Typed that day", "Showed up in AppStream", "Same people"]]
    ads: List[List] = []
    with appstream_direct_session(headless=True, verbose=False) as page:
        tok = dump._rqst(page)
        for r in targets:
            name = r["tab"].strip()
            typed = _typed_by_day(ARS_WORKBOOKS[r["workbook"]], r["tab"], yesterday)
            day = _proof_day(typed)
            cands = [(oid, "other Hub list") for oid in CANDIDATES.get(name, [])]
            for q in SEARCH.get(name, []):
                try:
                    found, note = _search(page, tok, q)
                except Exception as e:  # noqa: BLE001
                    found, note = [], f"ERROR {type(e).__name__}: {e}"[:200]
                print(f"  search {q!r}: {note}", flush=True)
                cands += [(oid, f"office search '{q}': {label}") for oid, label in found]
                if not found:
                    proof.append([name, r["workbook"], "(none)", f"office search '{q}': {note}", "", "", "", ""])
            if not cands and name not in SEARCH:
                proof.append([name, r["workbook"], "(no lead)", "", "", "", "", ""])
            for oid, src in list(dict.fromkeys(cands))[:6]:
                if day is None:
                    proof.append([name, r["workbook"], oid, src, "(nothing typed in 4 weeks)", 0, "", ""])
                    continue
                try:
                    shown = _showed(page, tok, oid, day)
                    proof.append([name, r["workbook"], oid, src, day.isoformat(), len(typed[day]), len(shown),
                                  len(typed[day] & shown)])
                except Exception as e:  # noqa: BLE001 -- one office must not sink the rest
                    proof.append([name, r["workbook"], oid, src, day.isoformat(), len(typed[day]),
                                  f"ERROR {type(e).__name__}", ""])
                print(f"  {name} ~ {oid}: {proof[-1][4:]}", flush=True)
        _write("Probe - office proof", proof)
        if not a.ads:
            return 0

        # ads + rating: the Retention Details list behind 'First Interviews Showed Up'
        app = A.ApplicantStream()
        app.page = page
        app._capture_token()
        app.select_office(a.ads_office)
        lo, hi = dt.date.fromisoformat(a.ads_from), dt.date.fromisoformat(a.ads_through)
        days = [lo + dt.timedelta(days=i) for i in range((hi - lo).days + 1)]
        label = "First Interviews Showed Up"
        header_done = False
        for d in days:
            if d.weekday() == 6:
                continue
            on_screen = set(_open_on(app, d))
            if _hdr(d) not in on_screen:
                continue
            h = app.detail_href(label, _hdr(d))
            if not h or not _count(h):
                continue
            app._goto_detail(h)
            t = app.page.evaluate(_READ_TABLE)
            if not header_done:
                ads.append(["Day"] + [str(x) for x in t["header"]])
                header_done = True
            ads += [[d.isoformat()] + [str(c) for c in row] for row in t["rows"]]
            print(f"  ads {d}: {len(t['rows'])} rows", flush=True)
    _write("Probe - ads", ads or [["(no rows found)"]])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
