"""Today's column of one office's Retention Details -> a Day.

A row that is MISSING from the report raises (never read as zero). A cell
whose link says count=0 is a proven zero ([[feedback_empty_means_proven_zero]]).
A detail page that lists fewer people than its cell's count (after waiting
and one fresh load) no longer stops the text (Eve 2026-12-21, Khalil's 96 vs
94): it goes out with a note giving both numbers -- better with the note than
not at all. A detail page that lists NOBODY still raises: that one never drew.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from automations.recruiting_day_texts import config as C


@dataclass
class Day:
    day: dt.date
    owner: str
    first: List[Tuple[dt.time, str]] = field(default_factory=list)
    second: List[Tuple[dt.time, str]] = field(default_factory=list)
    ns_scheduled: List[str] = field(default_factory=list)
    ns_showed: List[str] = field(default_factory=list)
    # {'first last' lowercase: start time} from the calendar; {} = not read
    ns_times: Dict[str, dt.time] = field(default_factory=dict)
    # {'first last' lowercase: who did their 2nd round} (Eveliz/Megan
    # 2026-11-17). None = the lookup failed -- the picture drops the column.
    # {} = looked, nobody found -- the column still shows, a dash each (Raf's
    # 11/18 picture lost the whole column when his 1 new start wasn't found).
    ns_hired_by: Optional[Dict[str, str]] = None
    # {'first last' lowercase: [email, phone digits]} off the new-start pages,
    # so a 2nd round filed under another spelling still matches. Read side
    # only -- never in the hand-off payload.
    ns_contacts: Dict[str, List[str]] = field(default_factory=dict)
    # {label: [cell count, names listed]} for a detail page that stayed short
    # of its cell -- the text carries a note with both numbers.
    short: Dict[str, List[int]] = field(default_factory=dict)

    def ns_with_times(self) -> List[Tuple[Optional[dt.time], str]]:
        """New starts sorted by start time; anyone without one goes last."""
        got = [(self.ns_times.get(" ".join(n.lower().split())), n)
               for n in self.ns_scheduled]
        return sorted(got, key=lambda p: (p[0] is None, p[0] or dt.time(0), p[1]))

    def slots(self, which: str) -> List[Tuple[dt.time, int]]:
        """[(time, count)] sorted by time -- the Timeslot Count layout."""
        counts: Dict[dt.time, int] = {}
        for t, _ in getattr(self, which):
            counts[t] = counts.get(t, 0) + 1
        return sorted(counts.items())


_TIME = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2})\s*([AP]M)", re.I)


def parse_when(s: str) -> Optional[Tuple[dt.date, dt.time]]:
    """'11/13/2026 8:15 AM' -> (date, time). None if it isn't one."""
    m = _TIME.search(s or "")
    if not m:
        return None
    mo, d, y, h, mi, ap = m.groups()
    h = int(h) % 12 + (12 if ap.upper() == "PM" else 0)
    return dt.date(int(y), int(mo), int(d)), dt.time(h, int(mi))


def _col(header: List[str], *names: str) -> int:
    for n in names:
        if n in header:
            return header.index(n)
    for i, h in enumerate(header):           # e.g. '1st interview date/time'
        if any(n in h for n in names):
            return i
    raise RuntimeError("detail table has no %s column (header: %s)"
                       % (" / ".join(names), header))


def names_of(header: List[str], rows: List[List[str]]) -> List[str]:
    fi, li = _col(header, "first name"), _col(header, "last name")
    out, seen = [], set()
    for r in rows:
        n = ("%s %s" % (r[fi] if fi < len(r) else "",
                        r[li] if li < len(r) else "")).strip()
        n = " ".join(w[:1].upper() + w[1:] for w in n.split())
        if n and n.lower() not in seen:
            seen.add(n.lower())
            out.append(n)
    return out


# WHO HIRED A NEW START = whoever is marked as having done their 2nd round
# (Megan 2026-11-17). The new-start detail pages have no such column (seen on
# Lucy 3, Eveliz 11/17: first/last/email/phone/rating/job board/date and
# time/ad), so it comes off "Total Second Interviews" -> "Done By 2nd" on the
# days before the first day ([[project_new-starts-hired-by-column]]).
DONE_BY_2ND = "done by 2nd"
_NOBODY = {"", "none", "select=none", "select", "-", "--"}


def _clean_who(v: str) -> str:
    v = " ".join((v or "").split())
    v = re.sub(r"^SELECT=", "", v, flags=re.I).strip()
    return "" if v.lower() in _NOBODY else v


def _loose(name: str) -> str:
    """Letters only: "Mason O'Donnell" == "Mason Odonnell" == "mason o donnell"."""
    return re.sub(r"[^a-z]", "", (name or "").lower())


def _opt_col(h: List[str], name: str) -> Optional[int]:
    try:
        return _col(h, name)
    except RuntimeError:
        return None


def _ids(r: List[str], ei: Optional[int], pi: Optional[int]) -> List[str]:
    """[email, last 10 phone digits] of one detail row, whichever are there."""
    out = []
    if ei is not None and ei < len(r) and "@" in (r[ei] or ""):
        out.append(r[ei].strip().lower())
    if pi is not None and pi < len(r):
        p = re.sub(r"\D", "", r[pi] or "")[-10:]
        if len(p) >= 7:
            out.append(p)
    return out


def _name(r: List[str], fi: int, li: int) -> str:
    return ("%s %s" % (r[fi] if fi < len(r) else "",
                       r[li] if li < len(r) else "")).strip()


def contacts_of(header: List[str], rows: List[List[str]]) -> Dict[str, List[str]]:
    """{'first last' lowercase: [email, phone digits]} off a new-start page."""
    h = [" ".join((x or "").lower().split()) for x in header]
    fi, li = _col(h, "first name"), _col(h, "last name")
    ei, pi = _opt_col(h, "email"), _opt_col(h, "phone")
    out: Dict[str, List[str]] = {}
    for r in rows:
        name, ids = _name(r, fi, li), _ids(r, ei, pi)
        if name and ids:
            out.setdefault(_key(name), ids)
    return out


def second_rows(header: List[str], rows: List[List[str]],
                col: str = DONE_BY_2ND) -> List[Tuple[str, List[str], str]]:
    """[(name, [email, phone digits], who)] off one 'Total Second Interviews'
    detail page, page order; who = '' when nobody is marked. Raises when the
    Done By column is gone (a renamed column must be seen, not read as
    'nobody')."""
    h = [" ".join((x or "").lower().split()) for x in header]
    ci = _col(h, col)
    fi, li = _col(h, "first name"), _col(h, "last name")
    ei, pi = _opt_col(h, "email"), _opt_col(h, "phone")
    out = []
    for r in rows:
        name = _name(r, fi, li)
        if name:
            out.append((name, _ids(r, ei, pi),
                        _clean_who(r[ci] if ci < len(r) else "")))
    return out


def hired_by(header: List[str], rows: List[List[str]],
             col: str = DONE_BY_2ND) -> Dict[str, str]:
    """{'first last' lowercase: who did the 2nd round} off one page; a blank /
    None cell is left out."""
    out: Dict[str, str] = {}
    for name, _, who in second_rows(header, rows, col):
        if who:
            out.setdefault(_key(name), who)
    return out


def days_back(day: dt.date, n: int) -> List[dt.date]:
    """The n days before `day`, newest first, no Sundays (no interviews)."""
    out, d = [], day
    while len(out) < n:
        d -= dt.timedelta(days=1)
        if d.weekday() != 6:
            out.append(d)
    return out


def second_round_by(app, names: List[str], day: dt.date,
                    contacts: Optional[Dict[str, List[str]]] = None,
                    look_back: int = C.HIRED_BY_LOOK_BACK, log=print) -> Dict[str, str]:
    """{'first last' lowercase: who did the 2nd round} for `names`, walking
    Retention Details back from the day before `day`, one report week at a
    time, and stopping as soon as everyone is found. The NEWEST 2nd round wins
    (a redo replaces the first try). Anyone not found is left out -> a dash.
    A row matches by name ignoring spaces / punctuation, or by the same email
    or phone (`contacts`, off the new-start pages) -- AppStream can hold the
    2nd round on another record of the same person. Every miss is logged WITH
    its reason, so a dash can be explained from the log alone.
    The office must already be selected."""
    from automations.ad_photo_threads.appstream_ads import open_week, sunday_of
    from automations.linkedin_2nd_round_contacts.run import (_READ_TABLE, _count,
                                                             date_header)
    want = {_key(n): n for n in names}
    loose = {_loose(n): _key(n) for n in names}
    by_id: Dict[str, str] = {}
    for k, ids in (contacts or {}).items():
        if k in want:
            for i in ids:
                by_id.setdefault(i, k)
    out: Dict[str, str] = {}
    blank: Dict[str, dt.date] = {}       # had a 2nd round, nobody marked
    seen: List[Tuple[dt.date, str]] = []  # every 2nd-round name read, for the hint
    pages = 0
    days = days_back(day, look_back)
    for sunday in sorted({sunday_of(d) for d in days}, reverse=True):
        if want.keys() <= out.keys():
            break
        open_week(app, sunday)
        hrefs = [(d, app.detail_href(C.L_SECOND, date_header(d)))
                 for d in days if sunday_of(d) == sunday]
        for d, h in hrefs:                    # newest day first
            if want.keys() <= out.keys():
                break
            if not h or not _count(h):
                continue
            app._goto_detail(h)
            t = app.page.evaluate(_READ_TABLE)
            pages += 1
            for name, ids, who in second_rows(t["header"], t["rows"]):
                seen.append((d, name))
                k = loose.get(_loose(name)) or next(
                    (by_id[i] for i in ids if i in by_id), None)
                if not k or k in out:
                    continue
                if who:
                    out[k] = who
                else:
                    blank.setdefault(k, d)
    missing = sorted(set(want) - set(out))
    log("  2nd round done by: %d of %d found in %d days back (%d 2nd-round pages "
        "read)%s" % (len(want) - len(missing), len(want), look_back, pages,
                     (" (not found: %s)" % ", ".join(missing)) if missing else ""))
    for k in missing:
        if k in blank:
            log("    %s: had a 2nd round on %s, but nobody is marked in Done By 2nd"
                % (want[k], blank[k].strftime("%m/%d")))
            continue
        w = k.split()
        near, got = [], set()
        for d, n in seen:
            p = n.lower().split()
            if (_loose(n) not in got and p and w and
                    (_loose(p[0]) == _loose(w[0]) or _loose(p[-1]) == _loose(w[-1]))):
                got.add(_loose(n))
                near.append("%s (%s)" % (n, d.strftime("%m/%d")))
        log("    %s: not on any 2nd-round page in those days (same name or "
            "phone/email)%s" % (want[k], ("; closest names: " + ", ".join(near[:4]))
                                if near else ""))
    return out


def timed(header: List[str], rows: List[List[str]], day: dt.date,
          label: str) -> List[Tuple[dt.time, str]]:
    ti = _col(header, "interview date/time", "date/time")
    fi, li = _col(header, "first name"), _col(header, "last name")
    out = []
    for r in rows:
        got = parse_when(r[ti] if ti < len(r) else "")
        if not got:
            raise RuntimeError("%s: no interview time for %s %s (%r)"
                               % (label, r[fi], r[li], r[ti] if ti < len(r) else ""))
        if got[0] != day:
            raise RuntimeError("%s: %s %s is on %s, not %s -- wrong column?"
                               % (label, r[fi], r[li], got[0], day))
        out.append((got[1], ("%s %s" % (r[fi], r[li])).strip()))
    return sorted(out)


# A detail page fills in AFTER its first row shows (Monday 2026-12-07, 7:35:
# 9 of the offices failed on "cell says 34, detail page listed 0" / "23 ... 21"
# / "6 ... 2"). _goto_detail waits for the table's first row, which is the
# header, so a busy morning read it half-drawn. Wait for the cell's own count,
# then one fresh load; still short after that is real and still refuses.
DETAIL_ROWS_WAIT_S = 30


def _detail_rows(app, href: str, n: int, read_js: str, log=print, label: str = "",
                 wait_s: float = DETAIL_ROWS_WAIT_S, sleep=None, clock=None) -> dict:
    """The detail table once it lists the `n` rows its cell promised."""
    import time
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    t = {"header": [], "rows": []}
    for attempt in range(2):
        app._goto_detail(href)
        end = clock() + wait_s
        t = app.page.evaluate(read_js)
        while len(t["rows"]) < n and clock() < end:
            sleep(1)
            t = app.page.evaluate(read_js)
        if len(t["rows"]) >= n:
            return t
        log("  %s: detail page still shows %d of %d -- %s"
            % (label, len(t["rows"]), n, "loading it again" if not attempt else "giving up"))
    return t


def read_day(app, office: C.Office, day: dt.date, labels=C.LABELS,
             log=print) -> Day:
    """`app` = applicant_tracker ApplicantStream session. Needs `day` in the
    report's current week (the report renders only that week)."""
    from automations.linkedin_2nd_round_contacts.run import (_READ_TABLE, _count,
                                                             date_header)
    owner = app.select_office(office.appstream_id)
    app.open_retention_details()
    hdr = date_header(day)
    hrefs = {}
    for lbl in labels:
        h = app.detail_href(lbl, hdr)
        if h is None:
            raise RuntimeError("%s (%s): no %r cell for %s on Retention Details"
                               % (office.owner, office.appstream_id, lbl, hdr))
        hrefs[lbl] = h
    out = Day(day=day, owner=owner or office.owner)
    for lbl, h in hrefs.items():
        n = _count(h)
        if not n:
            log("  %s: 0" % lbl)
            continue
        t = _detail_rows(app, h, n, _READ_TABLE, log=log, label=lbl)
        if not t["rows"]:
            raise RuntimeError("%s: cell says %d, detail page listed 0"
                               % (lbl, n))
        if len(t["rows"]) < n:
            log("  %s: cell says %d, detail page listed %d -- sending with a note"
                % (lbl, n, len(t["rows"])))
            out.short[lbl] = [n, len(t["rows"])]
        if lbl == C.L_FIRST:
            out.first = timed(t["header"], t["rows"], day, lbl)
        elif lbl == C.L_SECOND:
            out.second = timed(t["header"], t["rows"], day, lbl)
        elif lbl == C.L_NS_SCHED:
            out.ns_scheduled = names_of(t["header"], t["rows"])
            out.ns_contacts.update(contacts_of(t["header"], t["rows"]))
        elif lbl == C.L_NS_SHOWED:
            out.ns_showed = names_of(t["header"], t["rows"])
            out.ns_contacts.update(contacts_of(t["header"], t["rows"]))
        log("  %s: %d" % (lbl, n))
    return out


# ---------------------------------------------------------- the usual ----

def average(vals: List[int]) -> float:
    """Mean of the days the office was OPEN. A 0 on a past weekday is a closed
    day (a holiday, a shut office), not a slow one -- counting it would make a
    normal day look high and hide a real drop."""
    open_days = [v for v in vals if v > 0]
    return sum(open_days) / float(len(open_days)) if open_days else 0.0


# ------------------------------------------------- 7am-vs-7am history ----
# WHY NOT THE FINAL COUNTS (checked 2026-11-15, Raf's office): 1st rounds are
# mostly booked THE SAME DAY -- last Monday ended at 210, while the Monday
# calendar the day before held 27. AppStream's detail page has no "booked at"
# time, so a past day's 7am count cannot be rebuilt. A morning read compared
# with a full day's total would turn red every day. So the alert compares this
# morning with this office's own EARLIER MORNINGS, recorded on Lucy 1 (it sends
# every text, so it sees every morning). No alert until MIN_HISTORY mornings.
MORNINGS = Path.home() / ".config" / "recruiting-report" / "recruiting_day_texts_mornings.json"


def _mornings_load() -> Dict[str, Dict[str, int]]:
    try:
        return json.loads(MORNINGS.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def morning_record(office: C.Office, d: "Day") -> None:
    """Keep today's 7am counts (one entry per office per day; a resend
    overwrites, never doubles)."""
    m = _mornings_load()
    m["%s|%s" % (office.appstream_id, d.day.isoformat())] = {
        "first": len(d.first), "second": len(d.second)}
    cut = (dt.date.today() - dt.timedelta(days=90)).isoformat()
    m = {k: v for k, v in m.items() if k.rsplit("|", 1)[-1] >= cut}
    try:
        MORNINGS.parent.mkdir(parents=True, exist_ok=True)
        MORNINGS.write_text(json.dumps(m), encoding="utf-8")
    except Exception:  # noqa: BLE001 -- costs one day of history, never a text
        pass


def morning_usual(office: C.Office, day: dt.date,
                  weeks: int = C.LOOKBACK_WEEKS) -> Dict[str, float]:
    """{'first': avg, 'second': avg} of this office's 7am counts on the same
    weekday over the last `weeks` weeks. A count with fewer than MIN_HISTORY
    open mornings behind it is left out -- no alert beats a guessed one."""
    m = _mornings_load()
    out = {}
    for key in ("first", "second"):
        vals = []
        for w in range(1, weeks + 1):
            e = m.get("%s|%s" % (office.appstream_id,
                                 (day - dt.timedelta(days=7 * w)).isoformat()))
            if e is not None:
                vals.append(int(e.get(key) or 0))
        if len([v for v in vals if v > 0]) >= C.MIN_HISTORY:
            out[key] = average(vals)
    return out


def low_flags(d: Day, avg: Optional[Dict[str, float]]) -> Dict[str, float]:
    """{'first': avg, ...} for each count that is clearly below its usual."""
    if not avg:
        return {}
    out = {}
    for key in ("first", "second"):
        a = avg.get(key) or 0
        if a >= C.LOW_MIN_AVG and len(getattr(d, key)) < C.LOW_SHARE * a:
            out[key] = a
    return out


# --------------------------------------------------- hand-off to Lucy 1 ----

def to_payload(office: C.Office, mode: str, d: Day,
               avg: Optional[Dict[str, float]] = None) -> Dict:
    return {"office": office.key, "mode": mode, "day": d.day.isoformat(),
            "owner": d.owner,
            "first": [[t.strftime("%H:%M"), n] for t, n in d.first],
            "second": [[t.strftime("%H:%M"), n] for t, n in d.second],
            "ns_scheduled": d.ns_scheduled, "ns_showed": d.ns_showed,
            "ns_times": {k: v.strftime("%H:%M") for k, v in d.ns_times.items()},
            "ns_hired_by": None if d.ns_hired_by is None else dict(d.ns_hired_by),
            "usual": avg or {}, "short": dict(d.short)}


def from_payload(p: Dict) -> Tuple[C.Office, str, Day, Dict[str, float]]:
    def tt(s):
        h, m = s.split(":")
        return dt.time(int(h), int(m))
    hb = p.get("ns_hired_by")          # missing (queued before 11/17) = not read
    d = Day(day=dt.date.fromisoformat(p["day"]), owner=p["owner"],
            first=[(tt(a), b) for a, b in p["first"]],
            second=[(tt(a), b) for a, b in p["second"]],
            ns_scheduled=list(p["ns_scheduled"]), ns_showed=list(p["ns_showed"]),
            ns_times={k: tt(v) for k, v in (p.get("ns_times") or {}).items()},
            ns_hired_by=None if hb is None else dict(hb),
            short={k: list(v) for k, v in (p.get("short") or {}).items()})
    return C.office(p["office"]), p["mode"], d, dict(p.get("usual") or {})


# ------------------------------------------------ new-start times (calendar) --

# Calendar (p=102) section headings that hold first days. Each heading is its own
# small table; the rows are the NEXT table whose header has Time + First Name
# (seen on Atef's 11/14 calendar). Columns are found by header name.
NS_SECTIONS = ("FIRST DAY OF TRAINING", "FIRST DAY OF SALES")

_CAL_FIRST_DAYS = r"""(sections) => {
    const norm = s => (s||'').replace(/\s+/g,' ').trim();
    const out = []; let section = null;
    for (const t of document.querySelectorAll('table')) {
        const txt = norm(t.innerText);
        const head = sections.find(s => txt.toUpperCase().startsWith(s));
        if (head && txt.length < 200 && t.querySelectorAll('tr').length <= 2) {
            section = head; continue;
        }
        if (!section) continue;
        const trs = [...t.querySelectorAll('tr')];
        const hdr = trs.length ? [...trs[0].children].map(c => norm(c.innerText).toLowerCase()) : [];
        const ti = hdr.findIndex(h => h === 'time' || h.startsWith('time'));
        const fi = hdr.findIndex(h => h.startsWith('first name'));
        const li = hdr.findIndex(h => h.startsWith('last name'));
        if (ti < 0 || fi < 0) continue;
        for (const tr of trs.slice(1)) {
            const c = [...tr.children].map(x => norm(x.innerText));
            if (!c[fi]) continue;
            out.push({section, time: c[ti] || '',
                      first: (c[fi] || '').split(' ')[0] ? c[fi] : '',
                      last: li >= 0 ? (c[li] || '') : ''});
        }
        section = null;
    }
    return out;
}"""


def _key(name: str) -> str:
    return " ".join(name.lower().split())


def parse_clock(s: str) -> Optional[dt.time]:
    m = re.search(r"(\d{1,2}):(\d{2})\s*([AP]M)", s or "", re.I)
    if not m:
        return None
    h = int(m.group(1)) % 12 + (12 if m.group(3).upper() == "PM" else 0)
    return dt.time(h, int(m.group(2)))


def new_start_times(app, office: C.Office, day: dt.date, log=print) -> Dict[str, dt.time]:
    """{'first last' (lowercase): start time} from TODAY's calendar.

    Only today: the calendar opens on today, and moving it takes the script-tag
    trick ([[reference_appstream_calendar_reads]]) -- not worth it for a morning
    text that is always about today. Raises when the page cannot be read; the
    caller then shows names without times rather than guessing."""
    if day != dt.date.today():
        raise RuntimeError("calendar times are only read for today")
    # A browser pop-up on the calendar blocks every later page call with no
    # timeout -- a probe sat 20 minutes on Atef's on 2026-11-14. Dismiss any.
    if not getattr(app, "_rdt_dialog_guard", False):
        app.page.on("dialog", lambda d: d.dismiss())
        app._rdt_dialog_guard = True
    app.select_office(office.appstream_id)
    app.open_calendar()
    app.page.wait_for_timeout(2500)
    body = app.page.evaluate("() => document.body.innerText")
    want = day.strftime("%m-%d-%Y")
    if want not in (body or ""):
        raise RuntimeError("calendar is not showing %s" % want)
    rows = app.page.evaluate(_CAL_FIRST_DAYS, list(NS_SECTIONS))
    out: Dict[str, dt.time] = {}
    for r in rows:
        t = parse_clock(r.get("time", ""))
        name = ("%s %s" % (r.get("first", ""), r.get("last", ""))).strip()
        if t and name and _key(name) not in out:
            out[_key(name)] = t
    log("  new-start times on the calendar: %d" % len(out))
    return out
