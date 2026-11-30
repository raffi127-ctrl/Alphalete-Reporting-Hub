"""One-off READ-ONLY AppStream probe, run on Lucy 3 (its login stays signed in).

Answers two open questions on the project card, and writes the answers to
tabs on the TEST COPY (never the real ARS workbooks):

  "Probe - offices"  (card step 4.7.5) AppStream's own office list (the office
      switcher's list: id + owner + company) and, for every ARS tab with no
      office id yet, each candidate office PROVEN on a real day: how many of
      the people who showed up in that office's calendar are typed on that tab
      the same day. A name match alone is never taken as proof.
  "Probe - ads"      (card step 3.9.5) Raf's (11280) Retention Details list
      behind "First Interviews Showed Up", every column as AppStream shows it,
      for the days asked -- to find which columns carry the ad and the rating.

    python -m automations.interviewer_retention.lucy_probe --proof-day 2026-11-24 \\
        --ads-from 2026-11-23 --ads-through 2026-11-28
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

# two lists disagree on these, or they never matched by name (card 4.7.5)
ALWAYS_PROVE = {"Raf Hidalgo 2nd funnel": ["23965", "24065"], "Raf Hidalgo 3rd Funnel": ["24065", "23965"],
                "Algemar Kennel": ["23965"]}

_OFFICES_JS = r"""() => {
  if (typeof jQuery === 'undefined') return null;
  const inst = jQuery('#searchMC').autocomplete('instance');
  if (!inst) return null;
  const src = inst.options.source;
  if (!Array.isArray(src)) return 'not-a-list';
  return src.map(it => (it && typeof it === 'object') ? String(it.label ?? it.value ?? it.id ?? '') : String(it ?? ''));
}"""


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


def _candidates(tab: str, offices: List[Tuple[str, str]]) -> List[str]:
    want = fc._key(tab).split()
    want = [w for w in want if w not in ("new", "funnel", "2nd", "3rd")]
    hits = []
    for oid, label in offices:
        have = set(fc._key(label).split())
        near = lambda w: w in have or any(len(w) >= 4 and x[:4] == w[:4] for x in have)  # noqa: E731
        if want and want[0] in have and (len(want) == 1 or any(near(w) for w in want[1:])):
            hits.append(oid)
    return list(dict.fromkeys(hits))[:3]


def _typed(book_id: str, tab: str, day: dt.date) -> Set[str]:
    from automations.recruiting_report.fill import open_by_key
    grid = open_by_key(book_id).worksheet(tab).get_all_values(value_render_option="UNFORMATTED_VALUE")
    head = [ck._norm(h) for h in grid[0]] if grid else []
    if "date 1st rd" not in head or "full name" not in head:
        return set()
    c1, cn = head.index("date 1st rd"), head.index("full name")
    return {fc._key(str(r[cn])) for r in grid[1:]
            if c1 < len(r) and cn < len(r) and ck._date(r[c1]) == day and str(r[cn]).strip()}


def _showed(page, tok: str, office: str, day: dt.date) -> Set[str]:
    page.goto(f"https://www.applicantstream.com/index.cfm?p=104&rqst={tok}&newOfficeId={office}")
    page.wait_for_load_state("networkidle")
    time.sleep(1.0)
    raw = rd.day_view(page, tok, day)
    return {r["key"] for r in rd.parse_day(raw)["first"]
            if fc.first_round(r["show"], r["action"], r["fus"]) is not None}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="interviewer_retention.lucy_probe")
    ap.add_argument("--proof-day", default="2026-11-24")
    ap.add_argument("--ads-office", default="11280")
    ap.add_argument("--ads-from", default="2026-11-23")
    ap.add_argument("--ads-through", default="2026-11-28")
    a = ap.parse_args(argv)
    proof_day = dt.date.fromisoformat(a.proof_day)
    from automations.applicant_tracker import applicantstream as A
    from automations.first_to_second_below_mark.ars_reports import ARS_WORKBOOKS
    from automations.linkedin_2nd_round_contacts.run import _READ_TABLE, _count
    from automations.second_round_report.appstream_people import _hdr, _open_on
    from automations.shared.tableau_patchright import appstream_direct_session
    from automations.sms_thread_dump import run as dump

    roster = json.loads(of.ROSTER_FILE.read_text(encoding="utf-8"))
    targets = [r for r in roster if not r["office_id"] or r["tab"].strip() in ALWAYS_PROVE]
    proof = [["ARS tab", "Workbook", "Candidate office", "AppStream owner / company",
              f"Typed on {proof_day:%m/%d}", "Showed up in AppStream", "Same people"]]
    ads: List[List] = []
    with appstream_direct_session(headless=True, verbose=False) as page:
        tok = dump._rqst(page)
        offices = _parse_offices(page.evaluate(_OFFICES_JS))
        print(f"{len(offices)} offices in the switcher", flush=True)
        _write("Probe - offices list", [["Office id", "Owner / company"]] + [list(o) for o in offices])
        for r in targets:
            name = r["tab"].strip()
            cands = ALWAYS_PROVE.get(name) or _candidates(name, offices)
            book_id = ARS_WORKBOOKS[r["workbook"]]
            typed = _typed(book_id, r["tab"], proof_day)
            if not cands:
                proof.append([name, r["workbook"], "(no office in AppStream's list matches the name)", "",
                              len(typed), "", ""])
                continue
            for oid in cands:
                label = next((l for o, l in offices if o == oid), "")
                try:
                    shown = _showed(page, tok, oid, proof_day)
                    proof.append([name, r["workbook"], oid, label, len(typed), len(shown), len(typed & shown)])
                except Exception as e:  # noqa: BLE001 -- one office must not sink the rest
                    proof.append([name, r["workbook"], oid, label, len(typed), f"ERROR {type(e).__name__}", ""])
                print(f"  {name} ~ {oid}: {proof[-1][4:]}", flush=True)
        _write("Probe - office proof", proof)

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
