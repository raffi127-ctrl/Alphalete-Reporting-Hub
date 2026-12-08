"""Candidate rows from Camila's ARS web, for reports that used to read the ARS
REPORT workbooks (Eve, 2026-12-08).

WHY: 12/8 Camila told the team in #ars-team-announcements "we can switch 100%
to the web one" -- from that day nobody types the ARS REPORT Excels any more.
Every report that counted rows there goes to zero unless it reads the web.

THE WEB ("ARS Interview Tracker - data" -> tab 'Interviews') has the SAME column
labels as an ARS REPORT office tab (Date 1st Rd, 1st Round Interviewer, Full
Name, Qualify, Booked to 2nd Rd, Date 2nd Rd, Showed Up to 2nd Round, Offered
Position, BOB, Ad Title, Star Rating), plus 'office' (a slug such as
'ryan-mcspadden') and bookkeeping columns. Checked 12/8: from 11/16 on, the web
has as many rows per day as the ARS books (a few more), so CUTOFF = the Monday
11/30 is safely inside the period where both were full.

THE RULE: dates before CUTOFF come from ARS (the history the web only has as
an import), dates from CUTOFF on come from the web. Never both for one date.

NAMES: ARS wrote the interviewer's short name ('Maru', 'Camila P'); the web
writes the full name ('Maru Soler', 'Camila Paredes'). Streaks and records
need one name per person, so `learn_names` pairs the two from candidates that
appear in both sources (same Full Name, same Date 1st Rd) and the web row is
rewritten to the ARS spelling. A recruiter who started after the ARS books
stopped keeps the web's full name.
"""
from __future__ import annotations

import collections
import datetime as dt
import unicodedata
from typing import Dict, Iterable, List, Optional

WEB_SHEET_ID = "1hdsOTlu-HLVjybwOzDPVg07EgvXTHZfQhgsTTu7q8mY"
INTERVIEWS_TAB = "Interviews"
CUTOFF = dt.date(2026, 11, 30)
LEARN_WEEKS = 3

DATE = "Date 1st Rd"
WHO = "1st Round Interviewer"
NAME = "Full Name"


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "")
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().split())


def parse_date(s) -> Optional[dt.date]:
    s = str(s or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(s[:10] if fmt == "%Y-%m-%d" else s, fmt).date()
        except ValueError:
            pass
    return None


def rows_from_values(values: List[List[str]]) -> List[Dict[str, str]]:
    """The 'Interviews' tab (header row first) -> one dict per row, keyed by
    header label. Rows without a readable Date 1st Rd are dropped."""
    if not values:
        return []
    head = [h.strip() for h in values[0]]
    if DATE not in head or WHO not in head:
        raise RuntimeError(f"ARS web '{INTERVIEWS_TAB}': no '{DATE}' / '{WHO}' column")
    out = []
    for r in values[1:]:
        d = {h: (r[i].strip() if i < len(r) else "") for i, h in enumerate(head) if h}
        if parse_date(d.get(DATE)) is None:
            continue
        out.append(d)
    return out


_CACHE: Dict[str, object] = {}


def read_web(fresh: bool = False) -> List[Dict[str, str]]:
    """The 'Interviews' tab, read once per run (Below the Mark asks per owner)."""
    if fresh or "web" not in _CACHE:
        from automations.recruiting_report import fill
        ws = fill.open_by_key(WEB_SHEET_ID).worksheet(INTERVIEWS_TAB)
        _CACHE["web"] = rows_from_values(ws.get_all_values())
    return _CACHE["web"]


def learn_names(ars: Iterable[dict], web: Iterable[dict], who="who", name="name",
                date="date", w_who=WHO, w_name=NAME, w_date=DATE) -> Dict[str, str]:
    """LEARN_WEEKS first; a name still undecided (ARS wrote her two ways in
    those weeks: '.Daniela' / 'Daniela C.') is decided on the last week alone."""
    ars, web = list(ars), list(web)
    kw = dict(who=who, name=name, date=date, w_who=w_who, w_name=w_name, w_date=w_date)
    out = _learn(ars, web, LEARN_WEEKS, **kw)
    for k, v in _learn(ars, web, 1, **kw).items():
        out.setdefault(k, v)
    return out


def _learn(ars, web, weeks, who, name, date, w_who, w_name, w_date) -> Dict[str, str]:
    """{normalized web interviewer: ARS spelling}, by majority over candidates
    found in both sources (same normalized Full Name + same day). Only the
    `weeks` before the last ARS day count: a recruiter's ARS short name
    changed over time ('Gabriela M' -> 'Gabriela MT'), and the newest one is
    the one the reports carry on."""
    seen = {}
    days = [d for d in (parse_date(r.get(date)) for r in ars) if d and d <= dt.date.today()]
    since = (max(days) if days else CUTOFF) - dt.timedelta(weeks=weeks)
    for r in ars:
        d, n = parse_date(r.get(date)), norm(r.get(name, ""))
        if d and d >= since and n and r.get(who, "").strip():
            seen[(d, n)] = r[who].strip()
    votes: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for r in web:
        d, n = parse_date(r.get(w_date)), norm(r.get(w_name, ""))
        k = norm(r.get(w_who, ""))
        if k and (d, n) in seen:
            votes[k][seen[(d, n)]] += 1
    out = {}
    for k, c in votes.items():
        # 'Belen' and 'Belén' are one ARS name: vote by the loose spelling,
        # answer with the raw spelling used most inside the winning group
        loose: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
        for raw, n in c.items():
            loose["".join(ch for ch in norm(raw) if ch.isalnum() or ch == " ").strip()][raw] += n
        grp = max(loose.values(), key=lambda g: sum(g.values()))
        n = sum(grp.values())
        if n >= 3 and n >= 0.6 * sum(c.values()):
            out[k] = grp.most_common(1)[0][0]
    return out


def split(rows: Iterable[dict], date_key: str, cutoff: dt.date = CUTOFF, before: bool = True):
    """Rows dated before cutoff (before=True) or on/after it (before=False)."""
    out = []
    for r in rows:
        d = parse_date(r.get(date_key))
        if d is None:
            continue
        if (d < cutoff) == before:
            out.append(r)
    return out


# ------------------------------------------------- offices + 2nd rounds
OFFICES_TAB = "Offices"
BOOKED, DATE2, SHOWED = "Booked to 2nd Rd", "Date 2nd Rd", "Showed Up to 2nd Round"


def office_names(offices: Optional[List[List[str]]] = None) -> Dict[str, str]:
    """{web office slug: the name the Hub uses} -- the web's 'Offices' tab
    (id, name), through first_to_second_below_mark/web-office-names.json
    (same office, the old tab's spelling: 'Nii Teiko' -> 'Nii Tagoe')."""
    from automations.first_to_second_below_mark import web_roster
    if offices is None:
        from automations.recruiting_report import fill
        offices = fill.open_by_key(WEB_SHEET_ID).worksheet(OFFICES_TAB).get_all_values()
    names = web_roster.load_names()
    out = {}
    for r in offices[1:]:
        if len(r) >= 2 and r[0].strip():
            name = " ".join(r[1].split())
            out[r[0].strip()] = names.get(name.lower(), name)
    return out


def read_ars_rows(logfn=print) -> List[dict]:
    """Every candidate row of the ARS REPORT books as {office, who, name, date}
    -- only to learn the interviewers' ARS spellings (`learn_names`)."""
    from automations.recruiting_report import fill
    from automations.first_to_second_below_mark.ars_reports import ARS_WORKBOOKS
    rows = []
    for title, key in ARS_WORKBOOKS.items():
        try:
            sh = fill.open_by_key(key)
            tabs = [ws.title for ws in sh.worksheets() if "TEMPLATE" not in ws.title.upper()]
            got = sh.values_batch_get([f"'{t}'!A1:Q" for t in tabs])["valueRanges"] if tabs else []
        except Exception as e:                       # noqa: BLE001
            logfn(f"  note: could not read {title!r} ({e})")
            continue
        for tab, vr in zip(tabs, got):
            vals = vr.get("values", [])
            head = [h.strip() for h in vals[0]] if vals else []
            if DATE not in head or WHO not in head or NAME not in head:
                continue
            cd, cw, cn = head.index(DATE), head.index(WHO), head.index(NAME)
            for r in vals[1:]:
                if len(r) > max(cd, cw, cn) and r[cw].strip():
                    rows.append({"office": tab, "who": r[cw].strip(),
                                 "name": r[cn].strip(), "date": r[cd].strip()})
    return rows


def second_rounds(web: Iterable[dict], offices: Dict[str, str],
                  names: Optional[Dict[str, str]] = None, since: dt.date = CUTOFF
                  ) -> Dict[str, Dict[dt.date, Dict[str, List[int]]]]:
    """{office (Hub name): {Date 2nd Rd: {interviewer: [booked, showed]}}}, the
    numbers of each ARS tab's '2ND RD SHOWED RETENTION' block: a 2nd round
    counts on ITS OWN date (Date 2nd Rd, from `since` on); booked = 'Booked'
    in Booked to 2nd Rd, showed = 'Showed' in Showed Up to 2nd Round. The
    interviewer is the 1st-round one, renamed with `names` (learn_names)."""
    names = names or {}
    out: Dict[str, Dict[dt.date, Dict[str, List[int]]]] = {}
    for r in web:
        d2 = parse_date(r.get(DATE2))
        if d2 is None or d2 < since or r.get(BOOKED, "").strip().lower() != "booked":
            continue
        who = r.get(WHO, "").strip()
        if not who:
            continue
        who = names.get(norm(who), who)
        slug = r.get("office", "").strip()
        office = offices.get(slug) or slug.replace("-", " ").title()
        cell = out.setdefault(office, {}).setdefault(d2, {}).setdefault(who, [0, 0])
        cell[0] += 1
        if r.get(SHOWED, "").strip().lower() == "showed":
            cell[1] += 1
    return out


# ------------------------------------------- one owner's day (Below the Mark)
QUALIFY, ANSWER = "Qualify", "Answer Call"


def slugs_for(owner: str, offices: Dict[str, str], aliases: Optional[Dict[str, str]] = None
              ) -> List[str]:
    """The web offices (slugs) that are this owner: the Hub name, the web's own
    spelling, or the owner's ARS-tab alias (owner-tab-aliases.json) match.
    Colten's 2nd funnel shares Colten's tab, so it comes back with Colten."""
    from automations.first_to_second_below_mark import ars_reports as ars
    aliases = ars.load_aliases() if aliases is None else aliases
    want = {ars._key(owner)}
    a = aliases.get(owner) or aliases.get(ars.norm_name(owner))
    if a:
        want.add(ars._key(a))
    return [slug for slug, hub in offices.items()
            if {ars._key(hub), ars._key(slug.replace("-", " "))} & want]


def day_counts(web: Iterable[dict], slugs: Iterable[str], day: dt.date) -> Dict[str, object]:
    """The two ARS boxes of one owner-day, counted from the web's rows by Date
    1st Rd (checked against the ARS tabs 12/8: Carlos, Khalil, Ryan, Mon-Fri):
      QUALIFIED RETENTION      Q / Di / De = Qualify column
      ANSWERED / BOOKED        A = 'Answered', B = 'Booked', NC = 'Not Contacted'
                               (Answer Call / Booked to 2nd Rd), qualified only
    plus the interviewers who took that day's 1st rounds, most first."""
    slugs = set(slugs)
    c = collections.Counter()
    who = collections.Counter()
    for r in web:
        if r.get("office", "").strip() not in slugs or parse_date(r.get(DATE)) != day:
            continue
        q = r.get(QUALIFY, "").strip().lower()
        if q == "qualify":
            c["q"] += 1
            if r.get(ANSWER, "").strip().lower() == "answered":
                c["a"] += 1
            if r.get(ANSWER, "").strip().lower() == "not contacted":
                c["nc"] += 1
            if r.get(BOOKED, "").strip().lower() == "booked":
                c["b"] += 1
        elif q.startswith("disqualify - declined") or q == "declined":
            c["de"] += 1
        elif q.startswith("disqualify"):
            c["di"] += 1
        w = " ".join(r.get(WHO, "").split())
        if w:
            who[w] += 1
    return {"q": c["q"], "di": c["di"], "de": c["de"], "a": c["a"], "b": c["b"],
            "nc": c["nc"], "rows": sum(who.values()),
            "interviewers": [n for n, _ in who.most_common()]}


# ------------------------------------------ a whole ARS tab, patched from 11/30
def patch_grid(grid: List[List[str]], slugs: Iterable[str], web=None,
               cutoff: dt.date = CUTOFF) -> List[List[str]]:
    """An ARS REPORT tab read as a grid (header row first), with every row
    dated from `cutoff` on swapped for the web's rows of those offices, laid
    out under the SAME header -- so a reader that finds its columns by header
    text keeps working untouched. Rows without a readable Date 1st Rd stay.
    An empty grid (the owner has no ARS tab) gets the web's own header."""
    slugs = set(slugs)
    web = read_web() if web is None else web
    mine = [r for r in web if r.get("office", "").strip() in slugs
            and (parse_date(r.get(DATE)) or dt.date.min) >= cutoff]
    if not grid:
        if not mine:
            return []
        grid = [[k for k in mine[0] if k not in ("id", "office", "updated", "updated_by")]]
    head = [str(h).strip() for h in grid[0]]
    if DATE not in head:
        return grid
    c = head.index(DATE)
    out = [grid[0]]
    for r in grid[1:]:
        d = parse_date(r[c]) if len(r) > c else None
        if d is None or d < cutoff:
            out.append(r)
    for r in sorted(mine, key=lambda r: parse_date(r.get(DATE))):
        row = [r.get(h, "") for h in head]
        # The tab's own M/D/YYYY, not the web's 2026-12-08: readers that parse
        # the tab's date by hand saw ISO as "no date" (12/8: the interviewer
        # appearance check found 0 interviewers in all 33 offices).
        d = parse_date(row[c])
        row[c] = f"{d.month}/{d.day}/{d.year}"
        out.append(row)
    return out


def patch_owner_grid(grid: List[List[str]], owner_names: Iterable[str], logfn=None,
                     used: Optional[set] = None) -> List[List[str]]:
    """patch_grid for an owner known by name (any of `owner_names`). `used`
    collects slugs already given to another tab of the same office, so a
    funnel is never counted twice. If the web can't be read, the grid is
    returned as it was."""
    try:
        offices = office_names()
        slugs = []
        for n in owner_names:
            slugs += [s for s in slugs_for(n, offices) if s not in slugs]
        if used is not None:
            slugs = [s for s in slugs if s not in used]
            used.update(slugs)
        return patch_grid(grid, slugs) if slugs else grid
    except Exception as e:                           # noqa: BLE001
        if logfn:
            logfn(f"  WARNING: ARS web not readable ({e!r}); rows from 11/30 are the ARS tab's")
        return grid
