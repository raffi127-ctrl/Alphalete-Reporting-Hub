"""The typed side of the comparison, read from Camila's web tracker (read only).

The interviewers stopped typing on the ARS tabs around 2026-12-07 and log in
Camila's web page instead. It saves to the workbook "ARS Interview Tracker -
data": tab 'Interviews' has one row per interview for every office; 'Offices'
turns an office id ('rafael-hidalgo') into its name; 'NameMatches' turns the
ARS tab's short interviewer names ('Valentina R') into full ones.

grid() hands back one office's rows in the ARS tab's own shape (same headers,
serial dates, short interviewer names), so diffs.typed_rows and
check.interviews read it exactly as they read an ARS tab.
"""
from __future__ import annotations

import datetime as dt
import difflib
import re
from typing import Dict, List

from automations.interviewer_retention import check as ck
from automations.interviewer_retention.from_calendar import _key

SHEET_ID = "1hdsOTlu-HLVjybwOzDPVg07EgvXTHZfQhgsTTu7q8mY"
URL = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/edit"
TABS = ("Interviews", "Offices", "NameMatches")
# the tracker's header -> the ARS tab's header the comparison looks up
HEADERS = {"date 1st rd": "Date 1st Rd", "1st round interviewer": "1st Round Interviewer",
           "full name": "Full Name", "qualify": "Qualify", "answer call": "Answer Call",
           "booked to 2nd rd": "Booked to 2nd Rd", "date 2nd rd": "Date 2nd Rd",
           "showed up to 2nd round": "Showed Up to 2nd Round", "offered position": "Offered Position",
           "bob": "BOB", "ad title": "Ad Title", "star rating": "Star Rating"}
DATES = ("date 1st rd", "date 2nd rd")
SPELLINGS = {"canceled": "Cancelled"}


def _serial(v):
    """'2026-12-24' -> the serial number an ARS date cell holds; else ''."""
    if isinstance(v, (int, float)):
        return v
    try:
        return (dt.date.fromisoformat(str(v).strip()[:10]) - ck.EPOCH).days
    except ValueError:
        return ""


def _star(v) -> str:
    m = re.match(r"\s*([1-5])\s*star", str(v or ""), re.I)
    return f"{m.group(1)} Star" if m else ck._txt(v).strip()


def office_slug(offices: List[List], owner: str) -> str:
    hits = [r[0] for r in offices[1:] if len(r) > 1 and _key(r[1]) == _key(owner)]
    if len(hits) != 1:
        raise RuntimeError(f"{owner}: {len(hits)} offices with that name in the tracker's 'Offices' tab, expected 1")
    return hits[0]


def short_names(matches: List[List], slug: str, names: Dict[str, str]) -> Dict[str, str]:
    """Tracker full name -> the short name our AppStream map uses. A person
    AppStream's map doesn't have keeps their full name on both sides."""
    ours = set(names.values())
    out = dict(names)                                    # AppStream full name -> short
    for r in matches[1:]:
        if len(r) > 2 and r[0] == slug and r[1] in ours:
            out[_key(r[2])] = r[1]
    return out


def _who(v, short: Dict[str, str]) -> str:
    k = _key(ck._txt(v))
    if k and k not in short:                # 'Francesa Oderda Subrini' = Francesca, one letter off
        near = difflib.get_close_matches(k, short, n=1, cutoff=0.93)
        k = near[0] if near else k
    return short.get(k, ck._txt(v).strip())


def convert(tabs: Dict[str, List[List]], owner: str, names: Dict[str, str]) -> List[List]:
    slug = office_slug(tabs["Offices"], owner)
    short = short_names(tabs["NameMatches"], slug, names)
    rows = tabs["Interviews"]
    head = [ck._norm(h) for h in rows[0]]
    missing = [h for h in ("office", *HEADERS) if h not in head]
    if missing:
        raise RuntimeError(f"the tracker's 'Interviews' tab has no column {', '.join(missing)}")
    at = {h: head.index(h) for h in ("office", *HEADERS)}
    out = [list(HEADERS.values())]
    for r in rows[1:]:
        g = lambda h: r[at[h]] if at[h] < len(r) else ""          # noqa: E731
        if g("office") != slug or not ck._txt(g("full name")).strip():
            continue                                    # a row opened and never filled in
        rec = []
        for h in HEADERS:
            v = g(h)
            if h in DATES:
                v = _serial(v)
            elif h == "1st round interviewer":
                v = _who(v, short)
            elif h == "star rating":
                v = _star(v)
            else:
                v = ck._txt(v).strip()
                v = SPELLINGS.get(v.lower(), v)
            rec.append(v)
        out.append(rec)
    return out


def grid(owner: str, names: Dict[str, str]) -> List[List]:
    """One office's rows, ARS-shaped. Raises when it has none: an empty read
    would turn every AppStream person into "not typed"."""
    from automations.recruiting_report.fill import _retry, open_by_key
    sh = _retry(open_by_key, SHEET_ID)
    got = _retry(sh.values_batch_get, [f"'{t}'" for t in TABS],
                 {"valueRenderOption": "UNFORMATTED_VALUE"})["valueRanges"]
    out = convert({t: v.get("values", []) for t, v in zip(TABS, got)}, owner, names)
    if len(out) < 2:
        raise RuntimeError(f"{owner}: no interviews in the tracker")
    return out
