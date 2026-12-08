"""Tomorrow's 1st and 2nd round interviews, by time slot, one post per funnel.

WHERE (Raf, Loom 2026-11-18): under the day's "Daily Update M/D" thread, one
reply per AppStream funnel (Main / El Paso / AI / LinkedIn), 2nd rounds on
top with a morning/afternoon split, 1st rounds below. Older ask below.

THE ASK (Raf, Loom 2026-11-13, on the Daily Focus thread): "Can we also get a
breakdown of what time slots we have for the next day scheduled for first and
second ... total first interviews, second interviews ... so that everyone knows
what really the second round schedule is for the next day."

Source: AppStream -> Calendar -> Weekly Calendar (p=105), the
"First Interview Date: <d>" and "Second Interview Date: <d>" bands of each of
the office's calendars -- same page and click mechanics as sms_thread_dump and
second_rounds_tomorrow. READ-ONLY on AppStream. Times are the office's own.

"Next day" = the next weekday (Mon-Fri): the Friday post shows Monday, the same
way the report itself is a Mon-Fri board.
"""
from __future__ import annotations

import datetime as dt
import re
import time
from collections import Counter
from typing import Dict, Iterable, Optional

BANDS = (("first", "First Interview"), ("second", "Second Interview"))
# The third band the calendar picture reads (its New Starts column). The
# booked funnels never read it: only read(..., starts=True) does.
STARTS_BAND = "First Day of Training"


def next_day(today: dt.date) -> dt.date:
    """The next Mon-Fri date after `today`."""
    d = today + dt.timedelta(days=1)
    while d.weekday() > 4:
        d += dt.timedelta(days=1)
    return d


def _clock(s: str) -> Optional[dt.time]:
    try:
        return dt.datetime.strptime((s or "").strip().upper(), "%I:%M %p").time()
    except ValueError:
        return None


def _band_count(page, band: str, ds: str) -> int:
    txt = page.evaluate("() => document.body.innerText") or ""
    m = re.search(r"%s Date: %s\. Applicants: (\d+)" % (re.escape(band), re.escape(ds)), txt)
    return int(m.group(1)) if m else 0


def _page_office(page) -> str:
    """The office the calendar page is really showing ('Office ID: 11280'
    banner), or '' if the banner isn't there."""
    txt = page.evaluate("() => document.body.innerText") or ""
    m = re.search(r"Office ID:\s*(\d+)", txt)
    return m.group(1) if m else ""


def _switch_office(page, tok: str, office: str) -> None:
    page.goto("https://www.applicantstream.com/index.cfm?p=104"
              f"&rqst={tok}&newOfficeId={office}")
    page.wait_for_load_state("networkidle")
    time.sleep(1.0)


# How many times a band is re-read when the calendar turns out to be showing
# another office. The AppStream office is ONE per login, shared by every run
# on the Lucy: on 2026-12-07 7:09 PM second_round_contacts and the 6:30
# refill were in AppStream at the same time, one of them most likely switched the office
# under the Main read, and Main went out as 0/0 for Tue 12/8 (real: 71/43).
OFFICE_TRIES = 3


def _band_rows(page, band: str, ds: str):
    """Expand one band and read its table. The day's rows all carry the same
    date in cell 0 whichever band they sit under, so only ONE band is ever open
    at a time -- the caller reloads the week before the next band."""
    page.get_by_text(f"{band} Date: {ds}.", exact=False).first.click()
    time.sleep(1.0)
    return page.evaluate(
        """(dstr) => {
             const out = [];
             document.querySelectorAll('tr').forEach(tr => {
               const tds = [...tr.querySelectorAll('td')];
               if (tds.length < 7 || tr.offsetParent === null) return;
               const c = tds.map(td => (td.innerText || '').trim());
               if (c[0] !== dstr) return;
               out.push({time: c[1], name: c[2]});
             });
             return out;
           }""", ds)


def _read_band(page, tok: str, day: dt.date, ds: str, office: str, band: str):
    """(n, rows) of one band, read only while the page shows `office`.

    A 0 is only a 0 if the page was THIS office's calendar before and after
    the read -- otherwise another run on the same login moved the office,
    and the numbers belong to somebody else (or to nobody)."""
    from automations.sms_thread_dump import run as dump
    seen = ""
    for _attempt in range(OFFICE_TRIES):
        dump._goto_week_containing(page, tok, day)
        seen = _page_office(page)
        if seen == office:
            n = _band_count(page, band, ds)
            rows = _band_rows(page, band, ds) if n else []
            seen = _page_office(page)
            if seen == office:
                return n, rows
        _switch_office(page, tok, office)
    raise RuntimeError(
        f"calendar kept showing office {seen or '?'}, "
        f"not {office} (another AppStream run switching "
        f"offices?)")


def read(day: dt.date, offices: Iterable[str], *,
         starts: bool = False) -> Dict[str, Dict]:
    """{office: {'first': {time: n}, 'second': {...}, 'totals': {...},
    'problems': [str]}} -- or {office: {'error': str}} for a calendar that
    couldn't be read. One AppStream session for all of them; each funnel is
    its own post, so one bad calendar never holds the others.

    Totals come off the band header ("Applicants: N"), which AppStream counts
    itself; the per-slot split comes off the table. If the table showed fewer
    rows than the header, the gap lands as a 'no time' line rather than
    silently shrinking the total.

    starts=True also reads the day's First Day of Training band into
    'starts': [(time, name)], or None when it could not be read cleanly."""
    from automations.shared.tableau_patchright import appstream_direct_session
    from automations.sms_thread_dump import run as dump

    ds = day.strftime("%m-%d-%Y")
    out: Dict[str, Dict] = {}
    with appstream_direct_session(verbose=False) as page:
        tok = dump._rqst(page)
        if not tok:
            raise RuntimeError("no rqst token on the AppStream console page")
        for office in offices:
            slots = {k: Counter() for k, _ in BANDS}
            totals = {k: 0 for k, _ in BANDS}
            problems = []
            try:
                _switch_office(page, tok, office)
                for key, band in BANDS:
                    n, rows = _read_band(page, tok, day, ds, office, band)
                    if not n:
                        continue
                    totals[key] += n
                    for r in rows:
                        slots[key][r["time"] or "?"] += 1
                    if len(rows) < n:
                        slots[key]["?"] += n - len(rows)
                        problems.append(f"{office} {band}: table showed "
                                        f"{len(rows)} of {n}")
            except Exception as exc:  # noqa: BLE001 -- one office can't hold the rest
                out[office] = {"error": f"{type(exc).__name__}: "
                                        f"{str(exc).splitlines()[0][:120]}"}
                continue
            out[office] = {"first": dict(slots["first"]),
                           "second": dict(slots["second"]),
                           "totals": totals, "problems": problems}
            if starts:
                try:
                    got = _starts(page, tok, day, ds, office)
                    why = "table did not match its header"
                except Exception as exc:  # noqa: BLE001 -- the column drops, the rounds still go
                    got, why = None, type(exc).__name__
                out[office]["starts"] = got
                if got is None:
                    problems.append(f"{office} {STARTS_BAND}: {why}")
    return out


def _looks_like_name(s: str) -> bool:
    return bool(re.search(r"[A-Za-z]", s or "")) and not re.search(r"\d", s or "")


def _starts(page, tok: str, day: dt.date, ds: str, office: str):
    """The day's new starts, [(time, name)], off the First Day of Training
    band -- the same band-and-table mechanics as the interview rounds.

    None, never [], when the table did not match its own header: the picture
    then DROPS the New Starts column instead of printing "None" over people
    who are on the calendar (an empty list is a proven zero, nothing less)."""
    n, rows = _read_band(page, tok, day, ds, office, STARTS_BAND)
    if not n:
        return []
    got = [(r["time"] if _clock(r["time"]) else "", r["name"])
           for r in rows if _looks_like_name(r["name"])]
    return got if len(got) == n else None


def read_calendar(day: dt.date, office: str) -> Dict:
    """One funnel's whole day for its calendar picture: both rounds by time
    slot plus the new starts. Raises when the calendar could not be read --
    the caller reports it and retries on its next tick."""
    got = read(day, [office], starts=True).get(office) or {"error": "not read"}
    if got.get("error"):
        raise RuntimeError(got["error"])
    return got


def _sort_key(t: str):
    c = _clock(t)
    return (c is None, c or dt.time(0), t)


def _am_pm(slots: Dict[str, int]):
    clocks = [(_clock(t), n) for t, n in slots.items()]
    am = sum(n for c, n in clocks if c is not None and c.hour < 12)
    pm = sum(n for c, n in clocks if c is not None and c.hour >= 12)
    return am, pm


# One color per funnel so the four replies tell apart at a glance (Megan,
# 2026-11-19: "headers labeling which accounts ... color coding so the red
# numbers are main funnel, blue are linked in, green is AI" -- but keep it
# TEXT, not a picture). Slack can't color text, so a colored dot leads the
# header and each round line. El Paso got no color from Megan: orange.
FUNNEL_DOT = {
    "Main": ":red_circle:",
    "LinkedIn": ":large_blue_circle:",
    "AI": ":large_green_circle:",
    "El Paso": ":large_orange_circle:",
}


def format_funnel(day: dt.date, label: str, office: str, data: Dict) -> str:
    """One funnel's reply. 2nd rounds FIRST and on their own (Raf 2026-11-18:
    "I want to separate the first and the second round ... just look at the
    second round slots, clean cut"), each round with a morning / afternoon
    count so "is the afternoon full?" is answered at a glance. Monospace
    block so the columns line up on a phone."""
    tot = data.get("totals") or {}
    dot = FUNNEL_DOT.get(label, ":white_circle:")
    head = (f"{dot} *{label.upper()} FUNNEL* ({office}) \u2014 interviews "
            f"booked for *{day:%a} {day.month}/{day.day}*")
    if not (tot.get("first") or tot.get("second")):
        return head + "\nNothing booked yet."
    parts = [head]
    for key, name in (("second", "2nd rounds"), ("first", "1st rounds")):
        slots = data.get(key) or {}
        n = tot.get(key, 0)
        if not n:
            parts.append(f"{dot} *{name}: 0*")
            continue
        am, pm = _am_pm(slots)
        parts.append(f"{dot} *{name}: {n}*   "
                     f"(morning {am} \u00b7 afternoon {pm})")
        lines = [f"{'no time' if t == '?' else t:<10}{slots[t]:>4}"
                 for t in sorted(slots, key=_sort_key)]
        parts.append("```" + "\n".join(lines) + "```")
    return "\n".join(parts)


def calendar_caption(day: dt.date, counts: Dict, office: str = "24226",
                     label: str = "LinkedIn") -> str:
    """Text under a calendar picture: a picture is not searchable and does
    not open on a watch, so the two totals stay in words (2nd rounds first,
    Raf 2026-11-18)."""
    return (f"*{label} ({office}) calendar for {day:%a} "
            f"{day.month}/{day.day}*\n2nd rounds: *{counts.get('second', 0)}*"
            f"   \u00b7   1st rounds: *{counts.get('first', 0)}*")
