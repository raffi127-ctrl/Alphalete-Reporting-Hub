"""Raf's Daily Update (Raf, #l10-alphalete, 2026-10-13; live 2026-10-14).

Automates what the recruiters do by hand every evening (Loom
49724e847c734b69beef6e17915bf81f):

  1. ApplicantStream → Reports → Retention Details New → the day's
     2nd round interviews (office 11280), plus the calendar for each
     person's outcome, start date and start time.
  2. One row per candidate on the month's tab of Raf's Daily Update sheet:
     NO SHOW / Leader said no / BOB (+ start date, time) / LM / Letting me
     know / Declined, sorted BOB → Declined → Leader said no → LM. Anyone
     already on the tab for that day is skipped (re-runs and hand entries
     are safe).
  3. Slack (#rafs-office-recruiting-11280): parent "Daily Update M/D", then
     the congrats ask, the pre-made text, the picture of the day's showed
     rows, and a tag for every leader who hired someone. A leader Lucy can't
     tag is named for @Aisha and @Raf to tag; their hand-tag is learned on
     the next run (shared/slack_tag_learning). If a recruiter already posted
     the day's Daily Update, only the tags go into THEIR thread.

Schedule: Report Library card, 5:00 PM CT Mon-Sat (Megan 2026-10-14).
TEST PHASE (Raf): `--write --test-sheet --post --channel C0BH637AM8F` —
writes "Daily Update 2026 - LUCY" and posts in #org-indeed-accounts. The
real sheet + #rafs-office-recruiting-11280 wait for Raf's go.

    python -m automations.raf_daily_update.run                        # dry: today
    python -m automations.raf_daily_update.run --date 2026-10-13 --compare-real
    python -m automations.raf_daily_update.run --write --post         # the live run
    python -m automations.raf_daily_update.run --write --test-sheet   # test copy

--seed-from-real reads the day's rows off the real sheet (read-only) instead
of ApplicantStream. Needs the warm 'Lucy Reports' AppStream session.

OTHER ICDs (Raf, 2026-10-26): `--office <key or office id>` runs the same
report for any office in offices.py (default raf). Offices other than Raf's
run through offices_run.py / schedule id daily_update_offices, which goes to
the least-loaded Lucy.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Dict, List
from zoneinfo import ZoneInfo

from automations.raf_daily_update import layout as L
from automations.raf_daily_update import offices as OFF

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

CENTRAL = ZoneInfo("America/Chicago")
# Every office's ids live in offices.py (rollout to other ICDs, 2026-10-26).
# These names stay for Raf's own run and anything that imported them.
RAF = OFF.OFFICES["raf"]
OFFICE_ID = RAF.office_id                                 # Rafael Hidalgo
REAL_SHEET = RAF.sheet                                    # Raf's Daily Update
# Raf's test copy, "Daily Update 2026 - LUCY" (Megan 2026-10-14). Raf wants
# a TEST first — the card writes this and posts in #org-indeed-accounts.
TEST_SHEET = RAF.test_sheet
TEST_CHANNEL = RAF.test_channel                 # #org-indeed-accounts
CHANNEL = RAF.channel                         # #rafs-office-recruiting-11280
# Who gets asked to tag a leader Lucy can't (Megan 2026-10-14).
TAG_HELPERS = RAF.tag_helpers
OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "raf_daily_update"
STATE = OUT_DIR / "state.json"        # posted threads + names awaiting a tag


def state_path(office: OFF.Office) -> Path:
    """Raf keeps state.json (his posted threads are already in it); every
    other office gets its own file, so one office's 'already posted' or
    pending tags never block another's."""
    return STATE if office.key == "raf" else OUT_DIR / f"state-{office.key}.json"


def log(msg: str) -> None:
    print(f"[{dt.datetime.now().replace(microsecond=0).isoformat()}] {msg}",
          flush=True)


# ------------------------------------------------------------------ sources

# The calendar's Follow-Up dropdown (one per applicant row, id followUp_<app
# id>) is where the recruiters record the BOB call. Its row no longer carries
# a "Phone:" label, so daily_update_fill's calendar reader finds nothing on
# 11280; this one keys on the dropdown itself (probed 2026-10-14).
_CALENDAR_JS = r"""() => {
    const out = [];
    document.querySelectorAll('select[id^="followUp_"],select[name^="followUp_"]')
      .forEach(sel => {
        const tr = sel.closest('tr');
        if (!tr) return;
        const cells = [...tr.children].map(td => (td.innerText || '').trim());
        const opt = sel.options[sel.selectedIndex];
        const offer = tr.querySelector('select[name="sOfferPosition"]');
        out.push({first: cells[1] || '', last: cells[2] || '',
                  phone: cells[3] || '',
                  follow: opt ? opt.text.trim() : '',
                  offer: offer && offer.options[offer.selectedIndex]
                         ? offer.options[offer.selectedIndex].text.trim() : '',
                  // last cell = the row's outcome: 'Brought on Board (Oct 19)',
                  // 'Declined (10-13 1:15 PM)', 'Disqualified (...)'
                  outcome: cells[cells.length - 1] || ''});
      });
    return out;
}"""

# Moves the calendar to another day. page.evaluate runs in an isolated world
# where window.cal is invisible, so the call goes in a <script> tag, which
# runs in the page's own world. Display only — changes nothing in AppStream.
# The calendar nav script now lives in office_admin.cal_nav, which can ship to
# an office computer; this module cannot. Same string, one copy.
from automations.office_admin.cal_nav import CAL_NAV_JS as _CAL_NAV_JS


# The START day's calendar lists every new start as a "First Day of
# Training" row; its first cell is the time they're scheduled to start —
# the sheet's Time Slot (Megan 2026-10-14). Cesar Flores, 10/19: 12:30 PM.
_TRAINING_JS = r"""() => [...document.querySelectorAll('tr')]
    .filter(tr => tr.children.length > 4 &&
            /First Day of Training/.test(tr.children[tr.children.length - 1].innerText || ''))
    .map(tr => { const c = [...tr.children].map(td => (td.innerText || '').trim());
                 return [c[0], c[1], c[2], c[3]]; })"""


# HOW WE KNOW THE CALENDAR ARRIVED.
#
# It used to be one string: "found for MM-DD-YYYY". That is a NOTHING-FOUND
# message -- the page only writes it for a section with no rows -- so the test
# passed on quiet days and failed on busy ones. Cyrus, 2026-11-16: every
# section had rows, so no such phrase existed anywhere on the page, the day was
# abandoned, and Shawn Gunnoe, Alexis Ochoa and Cameron Simpson lost their
# start date on three separate runs. It was always a Monday that broke, because
# Monday is the day most likely to have every section full. Probed 2026-11-19
# (daily_update_calday_probe, office 22815): nav reported 'ok', the page read
# "Calendars for 11/16/2026" with 60 rows, and "... for <date>" appeared
# nowhere.
#
# The title line is what the PAGE writes once it has navigated, so that is the
# signal. NOT the date picker, tempting as it looks: CAL_NAV_JS sets the picker
# itself before the widget navigates, so waiting on it would report success
# instantly on a navigation that never happened.
#
# The old marker is still accepted. This is deliberately MORE permissive than
# what it replaces -- it can only turn a failing day into a working one, never
# the reverse, and Raf's live report runs this same code.
#
# Slashes, not hyphens, and the day is not zero-padded on every page, so the
# numbers are compared as numbers rather than by formatting them.
_ARRIVED_JS = r"""(w) => {
    const t = document.body.innerText || '';
    if (w.old && t.includes(w.old)) return true;
    const m = t.match(/Calendars?\s+for\s+(\d{1,2})\/(\d{1,2})\/(\d{4})/i);
    return !!m && +m[1] === w.m && +m[2] === w.d && +m[3] === w.y;
}"""


def _goto_day(app, day: dt.date, *, tries: int = 2,
              timeout_ms: int = 15000) -> bool:
    """Drive the calendar to `day`, and say whether it actually got there.

    WHAT THIS REPLACED, and why it mattered. Both callers used to fire the
    navigation, throw away what it reported, sleep a flat 15 seconds, then look
    ONCE for the page's own "found for MM-DD-YYYY" marker. A page that had not
    finished in those 15 seconds was indistinguishable from a page that never
    navigated, and either way the day was abandoned with `return {}` -- so a
    slow load silently cost every start date for the people interviewed that
    day. Cyrus, 2026-11-18: "calendar did not move to 2026-11-16" on two
    separate runs, leaving Alexis Ochoa, Shawn Gunnoe and Cameron Simpson with
    no start date both times, on a report that is already live for Raf.

    Two changes. The marker is POLLED rather than slept on, so a page that
    arrives in two seconds costs two seconds instead of fifteen -- the ordinary
    run gets faster, not slower. And CAL_NAV_JS's own status is read: 'nocal'
    means the widget was not there to drive and 'err' that it threw, both of
    which are worth saying out loud rather than reporting as a timeout.
    """
    arg = {"m": day.month, "d": day.day, "y": day.year,
           "old": "found for %s" % day.strftime("%m-%d-%Y")}
    for attempt in range(1, tries + 1):
        status = app.page.evaluate(_CAL_NAV_JS, day.strftime("%m/%d/%Y"))
        if status == "nocal":
            log("  !! no calendar widget on the page to drive (try %d/%d)"
                % (attempt, tries))
        elif status == "err":
            log("  !! calendar navigation threw (try %d/%d)" % (attempt, tries))
        try:
            app.page.wait_for_function(_ARRIVED_JS, arg=arg,
                                       timeout=timeout_ms)
            return True
        except Exception:                                      # noqa: BLE001
            log("  calendar still not showing %s after %ds (try %d/%d)"
                % (day, timeout_ms // 1000, attempt, tries))
    return False


def read_start_times(app, start: dt.date) -> Dict[tuple, str]:
    """{(name, phone10): '12:30'} for the new starts on `start`."""
    try:
        app.open_calendar()
        if start != dt.datetime.now(CENTRAL).date():
            if not _goto_day(app, start):
                log(f"  !! calendar did not move to {start} -- no start TIMES "
                    f"for that day, so anyone starting then keeps their date "
                    f"and loses the time")
                return {}
        # Same late-rendering trap as read_calendar. "0 new start(s) with a
        # time" was showing up on days that had new starts on them.
        _settled(app, _TRAINING_COUNT_JS)
        rows = app.page.evaluate(_TRAINING_JS)
    except Exception as e:  # noqa: BLE001
        log(f"  !! start-time read failed ({type(e).__name__}: {e})")
        return {}
    out = {}
    for tm, first, last, ph in rows:
        m = re.match(r"\s*(\d{1,2}:\d{2})", tm or "")
        if m:
            out[(L._norm(f"{first} {last}"), _ph10(ph))] = m.group(1)
    log(f"  start day {start}: {len(out)} new start(s) with a time")
    return out


def add_start_times(app, cands: List[dict], day: dt.date) -> None:
    """Fill each BOB's 'orientation' with ' <time>' from their start day."""
    by_start: Dict[dt.date, List[dict]] = {}
    for c in cands:
        if c["bob_status"] != L.BOB or not c["orientation"]:
            continue
        sd = L.parse_sheet_date(c["orientation"], day.year)
        if sd and sd < day - dt.timedelta(days=60):   # Dec BOB, Jan start
            sd = sd.replace(year=day.year + 1)
        if sd:
            by_start.setdefault(sd, []).append(c)
    for sd, group in sorted(by_start.items()):
        times = read_start_times(app, sd)
        for c in group:
            k = (L._norm(c["name"]), _ph10(c["phone"]))
            tm = times.get(k) or next(
                (v for (n, _p), v in times.items() if n == k[0]), "")
            if tm:
                c["orientation"] = f"{c['orientation']} {tm}"


def _ph10(s: str) -> str:
    return re.sub(r"\D", "", str(s or ""))[-10:]


# HOW MANY PEOPLE THE PAGE IS CURRENTLY SHOWING. The same thing _CALENDAR_JS
# counts, so "settled" means settled for the reader that matters.
# The START day's page is a different table, so it needs its own count --
# waiting for the second-interview rows on a page that has none would wait
# the full timeout and then read nothing.
_TRAINING_COUNT_JS = (
    "() => [...document.querySelectorAll('tr')].filter(tr => "
    "tr.children.length > 4 && /First Day of Training/.test("
    "tr.children[tr.children.length - 1].innerText || '')).length")

_ROW_COUNT_JS = (
    '() => document.querySelectorAll('
    '\'select[id^="followUp_"],select[name^="followUp_"]\').length')


def _settled(app, count_js: str = None, *, quiet_ms: int = 1500,
             timeout_ms: int = 20000) -> int:
    """Wait until the calendar stops gaining rows, and say how many it has.

    WHY A FIXED SLEEP WAS NOT ENOUGH. read_calendar waited ten seconds and
    read whatever had arrived, and _goto_day polls for the page's TITLE --
    which appears the moment it navigates, before any rows do. So a slow page
    was scraped half-built, and anybody whose row had not rendered simply had
    no BOB date.

    It is not a theory. The same PAST day, read three times on 2026-11-19:

        calendar 2026-11-13:  50 rows -> 48 rows -> 52 rows
        calendar 2026-11-17:  40 rows -> 41 rows -> 48 rows

    A past day cannot gain four people in forty minutes. Across those runs
    Garett Montelongo lost his start date and five others gained theirs,
    purely on what had rendered by the time we looked.

    So: count, wait, count again, and only believe it once the number has held
    still for `quiet_ms`. Returns the count it settled on (0 if it never
    moved, which is a real answer -- a day with nobody on it).
    """
    import time
    count_js = count_js or _ROW_COUNT_JS
    last, since, t0 = -1, time.monotonic(), time.monotonic()
    while time.monotonic() - t0 < timeout_ms / 1000.0:
        try:
            now = int(app.page.evaluate(count_js) or 0)
        except Exception:                                      # noqa: BLE001
            return max(last, 0)
        if now != last:
            last, since = now, time.monotonic()
        elif (time.monotonic() - since) * 1000 >= quiet_ms:
            return last
        app.page.wait_for_timeout(250)
    log("  !! the calendar was still gaining rows after %ds -- reading %d, "
        "which may be short" % (timeout_ms // 1000, max(last, 0)))
    return max(last, 0)


def read_calendar(app, day: dt.date) -> Dict[tuple, dict]:
    """{(name, phone10): row} off the calendar for `day`. Keyed by phone as
    well as name: two different Oscar Castellons sat on 10/13's calendar."""
    try:
        app.open_calendar()
        if day != dt.datetime.now(CENTRAL).date():
            if not _goto_day(app, day):
                log(f"  !! INCOMPLETE: calendar did not move to {day}. Anyone "
                    f"interviewed that day comes out with no outcome and no "
                    f"start date below, which is NOT the same as having none")
                return {}
        # ROWS RENDER LATE, so wait for the count to hold still rather than
        # sleeping a guess at it. This replaces a flat 10s that was both too
        # long for a quick day and too short for a slow one.
        _settled(app)
        rows = app.page.evaluate(_CALENDAR_JS)
    except Exception as e:  # noqa: BLE001
        log(f"  !! calendar read failed ({type(e).__name__}: {e})")
        return {}
    out = {}
    for r in rows:
        k = (L._norm(f"{r['first']} {r['last']}"), _ph10(r["phone"]))
        if k[0]:
            out[k] = r
    log(f"  calendar {day}: {len(rows)} rows")
    return out


def calendar_result(r: dict) -> dict:
    """One calendar row → what it says about the BOB call.
    {'outcome': 'BOB'|'Declined'|'Leader said no'|'LM'|'Letting me know'|'',
     'bob_date': '10/19' or ''}"""
    outcome = r.get("outcome", "")
    follow = L._norm(r.get("follow", ""))
    m = re.search(r"Brought on Board\s*\(([^)]+)\)", outcome, re.I)
    bob_date = L.split_orientation(m.group(1))[0] if m else ""
    if m or follow == "bob - booked":
        res = L.BOB
    elif re.match(r"\s*declined", outcome, re.I):
        res = L.DECLINED
    elif re.match(r"\s*disqualified", outcome, re.I) or \
            L._norm(r.get("offer")) == "no":
        res = L.LEADER_NO
    elif follow.startswith("bob - waiting"):
        res = L.LETTING
    elif follow.startswith("bob - called") or follow in ("left message",
                                                          "no answer"):
        res = L.LM
    else:
        res = ""
    return {"outcome": res, "bob_date": bob_date}


def harvest(day: dt.date, office: str = OFFICE_ID) -> List[dict]:
    """The day's 2nd-round candidates from ApplicantStream (Retention Details
    → the day's 2nd-round detail pages), plus the calendar's BOB-call result
    when the day is today. `office` lets another owner's Daily Update reuse
    it (omar_daily_update, office 24153)."""
    from automations.applicant_tracker.applicantstream import session
    from automations.applicant_tracker.run import (
        L_2ND_ROSTER, L_2ND_SHOWED, L_OFFERED, L_BOB, N_2R_COLS,
        date_header_for)
    from automations.daily_update_fill.run import ensure_week, pick_sunday

    def names(rows):
        return {L._norm(f"{r[0]} {r[1]}") for r in rows if len(r) >= 2}

    with session() as app:
        log(f"  office {office}: {app.select_office(office)}")
        app.open_retention_details()
        if not ensure_week(app, pick_sunday(day)):
            raise RuntimeError(f"Retention Details would not open week of {day}")
        h = date_header_for(day)
        hrefs = {lbl: app.detail_href(lbl, h) for lbl in
                 (L_2ND_ROSTER, L_2ND_SHOWED, L_OFFERED, L_BOB)}
        roster = app.scrape_at(hrefs[L_2ND_ROSTER], N_2R_COLS) \
            if hrefs[L_2ND_ROSTER] else []
        showed = names(app.scrape_at(hrefs[L_2ND_SHOWED], 2)) \
            if hrefs[L_2ND_SHOWED] else set()
        offered = names(app.scrape_at(hrefs[L_OFFERED], 2)) \
            if hrefs[L_OFFERED] else set()
        # BOB page: First, Last, Email, Phone, Rating, Job Board, When, Ad
        bob_rows = app.scrape_at(hrefs[L_BOB], 8) if hrefs[L_BOB] else []
        cal = read_calendar(app, day)
        earlier = _find_earlier_interviews(
            app, day, names(bob_rows) - names(roster),
            ensure_week, pick_sunday, date_header_for, L_2ND_ROSTER, N_2R_COLS)
    bob = names(bob_rows)
    log(f"  {day}: roster={len(roster)} showed={len(showed)} "
        f"offered={len(offered)} bob={len(bob)} calendar={len(cal)}")

    cands, seen = [], set()

    def add(r, first_rd, second_rd, ad):
        key = L._norm(f"{r[0]} {r[1]}")
        if not key or key in seen:
            return
        seen.add(key)
        did_show = key in showed or key in bob
        row = cal.get((key, _ph10(r[3]))) or next(
            (v for (n, _p), v in cal.items() if n == key), None)
        res = calendar_result(row) if row else {"outcome": "", "bob_date": ""}
        out = L.BOB if key in bob else res["outcome"]
        cands.append({
            "day": day, "first": r[0].strip(), "last": r[1].strip(),
            "name": f"{r[0]} {r[1]}".strip(), "email": r[2].strip(),
            "phone": r[3].strip(), "first_round": first_rd,
            # A no-show had no 2nd round; AppStream repeats the 1st-round
            # person there, the sheet leaves it blank (Loom: "done by: none").
            "second_round": second_rd if did_show else "",
            "ad": ad, "show": "Showed" if did_show else "No Show",
            "offered": ("N" if out == L.LEADER_NO else
                        "Y" if (key in offered or key in bob or out) else "N")
            if did_show else "",
            "bob_status": out, "orientation": res["bob_date"]})

    for r in roster:                    # First Last Email Phone Rating 1st 2nd Board When Ad
        r = [str(x) for x in r] + [""] * (10 - len(r))
        add(r, r[5].strip(), r[6].strip(), r[9].strip())
    # BOB'd that day but interviewed under another date (Danny Martinez,
    # 10/13): still a hire today, still on the update.
    for r in bob_rows:
        r = [str(x) for x in r] + [""] * (8 - len(r))
        key = L._norm(f"{r[0]} {r[1]}")
        if key in earlier:              # his real interview row + start date
            er, start = earlier[key]
            add(er, er[5].strip(), er[6].strip(), er[9].strip())
            if cands and cands[-1]["name"].lower() == key and start:
                cands[-1]["orientation"] = start
        else:
            add(r, "", "", r[7].strip())
    if any(c["bob_status"] == L.BOB and c["orientation"] for c in cands):
        with session() as app:
            app.select_office(office)
            add_start_times(app, cands, day)
    return cands


def _harvest_with_retry(day: dt.date, office_id: str) -> List[dict]:
    """harvest, once more after a minute if an AppStream page timed out.
    10/26 5pm: Retention Details (p=701) missed its 30s load once, Raf's run
    died before writing or posting, and Omar's run three minutes later on the
    same console loaded fine. 12/25 5:30pm: the login itself didn't go through
    for Vincent, and Rashad's a minute later did. Both are worth one retry;
    anything else (or a second failure) still fails the run and alerts."""
    try:
        return harvest(day, office_id)
    except Exception as e:  # noqa: BLE001
        slow = "Timeout" in type(e).__name__
        no_login = "never rendered #searchMC" in str(e)
        if not (slow or no_login):
            raise
        log("  !! AppStream %s (%s) — retrying once in 60s" % (
            "page timed out" if slow else "login didn't go through",
            type(e).__name__))
        import time
        time.sleep(60)
        return harvest(day, office_id)


def _find_earlier_interviews(app, day, wanted, ensure_week, pick_sunday,
                             date_header_for, roster_label, n_cols,
                             lookback: int = 7) -> Dict[str, tuple]:
    """{name: (roster row, start date)} for people BOB'd on `day` who
    interviewed on an earlier day. The recruiters list them under the BOB
    day with that interview's leaders and the start date (Danny Martinez:
    2nd round 10/12, BOB 10/13, on the sheet under both)."""
    found: Dict[str, tuple] = {}
    # DAYS WE COULD NOT LOOK AT. A week that will not open used to be skipped
    # with `continue` and nothing else: the people who interviewed that week
    # then fell through to the blank-leader branch in harvest(), so the post
    # went out missing their 2nd-round interviewer and nobody could tell the
    # difference between "nobody interviewed them" and "we never looked".
    # Cyrus, 2026-11-18: six of fifteen BOB'd people came out blank that way
    # after two `Get Report` timeouts, and the run still exited 0.
    skipped: List[dt.date] = []
    for back in range(1, lookback + 1):
        if not wanted - set(found):
            break
        d = day - dt.timedelta(days=back)
        app.open_retention_details()
        # ONE RETRY. The failure seen was `Get Report` timing out at 10s on a
        # busy machine, not the week being unavailable, so asking twice costs
        # one page load and turns most of these back into a normal read.
        if not ensure_week(app, pick_sunday(d)):
            log("  retrying the week of %s once" % pick_sunday(d))
            app.open_retention_details()
            if not ensure_week(app, pick_sunday(d)):
                skipped.append(d)
                continue
        href = app.detail_href(roster_label, date_header_for(d))
        if not href:
            continue
        hits = {}
        for r in app.scrape_at(href, n_cols):
            r = [str(x) for x in r] + [""] * (n_cols - len(r))
            k = L._norm(f"{r[0]} {r[1]}")
            if k in wanted and k not in found:
                hits[k] = r
        if not hits:
            continue
        cal = read_calendar(app, d)
        for k, r in hits.items():
            row = cal.get((k, _ph10(r[3])))
            start = calendar_result(row)["bob_date"] if row else ""
            found[k] = (r, start)
            log(f"  {k}: BOB'd {day}, interviewed {d}"
                + (f", starts {start}" if start else ""))
    missing = sorted(wanted - set(found))
    if skipped:
        log("  !! INCOMPLETE: %d earlier day(s) would not open (%s). Anyone "
            "who interviewed on those days has no 2nd-round interviewer "
            "below, which is NOT the same as having none."
            % (len(skipped), ", ".join(str(d) for d in sorted(skipped))))
        if missing:
            log("  !! still unmatched after the look-back: %s"
                % ", ".join(missing))
    return found


def _open(sheet_id: str):
    from automations.recruiting_report.fill import _retry, open_by_key
    return _retry(lambda: open_by_key(sheet_id))


def read_tab(sheet_id: str, day: dt.date, tab: str = ""):
    """(worksheet, layout, grid) for the month tab holding `day`, or the
    office's one fixed tab when it names one."""
    sh = _open(sheet_id)
    title = tab or L.month_tab([w.title for w in sh.worksheets()], day)
    if not title:
        raise RuntimeError(f"No month tab for {day:%B %Y} in {sh.title!r}")
    ws = sh.worksheet(title)
    grid = ws.get_values("A1:N")
    lay = L.resolve(grid[0] if grid else [])
    return ws, lay, grid


def sheet_rows(grid, lay, day: dt.date) -> List[dict]:
    """The day's rows as typed on a sheet, in layout-key dicts."""
    out = []
    for raw in grid[1:]:
        raw = list(raw) + [""] * 20
        d = L.parse_sheet_date(raw[lay["date"]], day.year)
        if d != day:
            continue
        r = {k: str(raw[i]).strip() for k, i in lay.items()}
        r["_day"] = d
        if r["first"] or r["last"]:
            out.append(r)
    return out


def seed_from_real(day: dt.date, sheet_id: str = REAL_SHEET,
                   tab: str = "") -> List[dict]:
    """Real sheet rows → candidate dicts shaped like harvest_office's, so the
    rest of the run can't tell the difference."""
    _ws, lay, grid = read_tab(sheet_id, day, tab)
    cands = []
    for r in sheet_rows(grid, lay, day):
        st = r["status"]
        rank = L.ORDER[L.status_rank(st)]
        show = "No Show" if rank == L.NO_SHOW else "Showed"
        offered = "" if show == "No Show" else (
            "N" if rank == L.LEADER_NO else "Y")
        bob = {L.BOB: "BOB", L.LM: "LM", L.LETTING: "Letting us know",
               L.DECLINED: "Declined"}.get(rank, "")
        orient = f"{r.get('bob_date', '')} {r.get('time', '')}".strip()
        cands.append({
            "day": day, "name": f"{r['first']} {r['last']}".strip(),
            "first": r["first"], "last": r["last"], "email": r.get("email", ""),
            "phone": r["phone"], "first_round": r["int1"],
            "second_round": r["int2"], "ad": r.get("ad", ""), "show": show,
            "offered": offered, "bob_status": bob, "orientation": orient})
    return cands


# --------------------------------------------------------------- comparison

def compare(rows: List[dict], day: dt.date,
            sheet_id: str = REAL_SHEET, tab: str = "") -> int:
    """Grade the automation against what the recruiters typed on the REAL
    sheet for `day`. Read-only. Returns the number of mismatches."""
    _ws, lay, grid = read_tab(sheet_id, day, tab)
    typed = {L.person_key(day, r["first"], r["last"]): r
             for r in sheet_rows(grid, lay, day)}
    ours = {L.person_key(day, r["first"], r["last"]): r for r in rows}
    bad = 0
    log(f"compare vs REAL sheet {day}: ours={len(ours)} typed={len(typed)}")
    for k in sorted(set(ours) | set(typed), key=lambda k: k[1]):
        o, t = ours.get(k), typed.get(k)
        if not t:
            log(f"  + only in AppStream: {k[1]} ({o['status'] or 'to call'})")
            bad += 1
            continue
        if not o:
            log(f"  - only on sheet:     {k[1]} ({t['status']})")
            bad += 1
            continue
        want = L.ORDER[L.status_rank(t["status"])]
        diffs = []
        if o["status"] != want:
            diffs.append(f"status {o['status'] or 'to call'!r} vs {want!r}")
        if L.phone(t["phone"]) != o["phone"]:
            diffs.append(f"phone {o['phone']} vs {t['phone']}")
        if want == L.BOB and t.get("bob_date") and \
                L.split_orientation(t["bob_date"])[0] != o["bob_date"]:
            diffs.append(f"BOB date {o['bob_date']!r} vs {t['bob_date']!r}")
        if want == L.BOB and t.get("time") and \
                L._norm(t["time"]) != L._norm(o["time"]):
            diffs.append(f"time {o['time']!r} vs {t['time']!r}")
        if L._norm(o["int2"]) != L._norm(t["int2"]) and t["int2"]:
            diffs.append(f"2nd rd {o['int2']!r} vs {t['int2']!r}")
        if L._norm(o["int1"]) != L._norm(t["int1"]) and t["int1"]:
            diffs.append(f"1st rd {o['int1']!r} vs {t['int1']!r}")
        if L._norm(o["email"]) != L._norm(t.get("email", "")) and t.get("email"):
            diffs.append(f"email {o['email']!r} vs {t['email']!r}")
        if diffs:
            bad += 1
            log(f"  ~ {k[1]}: " + "; ".join(diffs))
    log(f"compare: {len(set(ours) | set(typed)) - bad} match, {bad} differ")
    return bad


# -------------------------------------------------------------------- write

def write_sheet(rows: List[dict], day: dt.date, write: bool,
                sheet_id: str = REAL_SHEET, test: bool = None,
                tab: str = "") -> int:
    """Append the day's rows nobody has typed yet, below the tab's last row.
    Only the mapped cells are written — the MONTHLY TOTALS block right of
    the table and every existing row are never touched."""
    ws, lay, grid = read_tab(sheet_id, day, tab)
    cols = sorted(lay.values())
    have = []
    last = 1
    for i, raw in enumerate(grid[1:], 2):
        raw = list(raw) + [""] * 20
        if any(str(raw[c]).strip() for c in cols):
            last = i
        d = L.parse_sheet_date(raw[lay["date"]], day.year)
        if d:
            have.append(L.person_key(d, raw[lay["first"]], raw[lay["last"]]))
    add = L.new_rows(rows, have)
    if test is None:
        test = sheet_id == TEST_SHEET
    which = "test sheet" if test else "sheet"
    log(f"  {which} tab {ws.title!r}: {len(rows)} for {day}, "
        f"{len(rows) - len(add)} already there, appending {len(add)} "
        f"at row {last + 1}" + ("" if write else "  (dry-run)"))
    if not (write and add):
        return len(add)
    need = last + len(add)
    if need > ws.row_count:
        ws.add_rows(need - ws.row_count + 10)
    data = []
    for n, r in enumerate(add, last + 1):
        for key in L.WRITE_KEYS:
            if key in lay and r.get(key):
                data.append({"range": f"'{ws.title}'!{L.col_letter(lay[key])}{n}",
                             "values": [[r[key]]]})
    ws.spreadsheet.values_batch_update(
        body={"valueInputOption": "USER_ENTERED", "data": data})
    return len(add)


# -------------------------------------------------------------------- slack

def _load_state(path: Path = STATE) -> dict:
    try:
        return json.loads(path.read_text())
    except Exception:  # noqa: BLE001
        return {"posted": {}, "pending": []}


def _save_state(st: dict, path: Path = STATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(st, indent=1))


def learn_pending(client, st: dict) -> None:
    """Read the threads where Lucy asked Aisha/Raf to tag someone; every
    leader they hand-tagged since is learned for good. Asks older than two
    weeks are dropped."""
    from automations.shared import slack_tag_learning as tags
    keep = []
    cutoff = dt.date.today() - dt.timedelta(days=14)
    for p in st.get("pending", []):
        if dt.date.fromisoformat(p["day"]) < cutoff:
            continue
        try:
            msgs = client.conversations_replies(
                channel=p["channel"], ts=p["thread_ts"], limit=200)["messages"]
        except Exception as e:  # noqa: BLE001
            log(f"  !! couldn't read {p['day']} thread for tags: {e}")
            keep.append(p)
            continue
        found = tags.learn_from_replies(client, msgs, p["names"],
                                        after_ts=p["ask_ts"],
                                        source="raf_daily_update")
        for name, sid in found.items():
            log(f"  learned tag: {name} -> {sid}")
        p["names"] = [n for n in p["names"] if n not in found]
        if p["names"]:
            keep.append(p)
    st["pending"] = keep


def _workspace_ids(client) -> Dict[str, str]:
    """{normalized name: id} for active people. EXACT names only — a name
    two people share is dropped, never guessed."""
    out: Dict[str, str] = {}
    dup = set()
    cursor = None
    while True:
        resp = client.users_list(limit=200, cursor=cursor)
        for u in resp.get("members", []):
            if u.get("deleted") or u.get("is_bot"):
                continue
            p = u.get("profile", {})
            for n in {L._norm(x) for x in (u.get("real_name"), p.get("real_name"),
                                          p.get("display_name")) if x}:
                if n in out and out[n] != u["id"]:
                    dup.add(n)
                out[n] = u["id"]
        cursor = (resp.get("response_metadata") or {}).get("next_cursor")
        if not cursor:
            break
    for n in dup:
        out.pop(n, None)
    return out


def slack_ids(rows: List[dict], client=None) -> Dict[str, str]:
    """{leader name lower: Slack id}: the shared learned-tags list first,
    then (live only) an exact name match in the workspace."""
    from automations.shared import slack_tag_learning as tags
    out, ws = {}, None
    for leader in L.hires_by_leader(rows):
        sid = tags.lookup(leader)
        if not sid and client is not None:
            if ws is None:
                try:
                    ws = _workspace_ids(client)
                except Exception as e:  # noqa: BLE001
                    log(f"  !! workspace lookup failed: {e}")
                    ws = {}
            sid = ws.get(L._norm(leader))
        if sid:
            out[L._norm(leader)] = sid
    return out


def _existing_parent(client, channel: str, day: dt.date) -> str:
    """ts of a Daily Update M/D a recruiter already posted today, or ''."""
    start = dt.datetime.combine(day, dt.time(0), CENTRAL).timestamp()
    # BOTH WORDINGS. Ours became "Daily Update Tuesday 24th" on 2026-11-24
    # (Megan: it "should read 'Daily Update Tuesday 24th'"), and a finder
    # that only knew "Daily Update 11/24" would have stopped recognising
    # OUR OWN post -- so a rerun would add a second parent, and
    # daily_focus_post's booked replies, which hang off this same lookup,
    # would fall out of the thread Raf asked for on 2026-11-18.
    #
    # Recruiters still type the old shape by hand, so both are matched:
    # "11/24" and "Tuesday 24th" / "Tue 24" / "24th".
    want = re.compile(
        r"daily update\s+(?:%d/%d\b|(?:%s|%s)?\s*%d(?:st|nd|rd|th)?\b)"
        % (day.month, day.day, day.strftime("%A"), day.strftime("%a"),
           day.day),
        re.I)
    try:
        msgs = client.conversations_history(channel=channel, oldest=str(start),
                                            limit=200)["messages"]
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"couldn't read the channel before posting: {e}")
    for m in msgs:
        if want.search(m.get("text") or ""):
            return m["ts"]
    return ""


def post(rows: List[dict], day: dt.date, image: Path, channel: str,
         live: bool, office: OFF.Office = RAF) -> None:
    from automations.shared import slack_metrics_post as smp
    client = smp._client() if live else None
    spath = state_path(office)
    st = _load_state(spath)
    if client is not None:
        learn_pending(client, st)
        _save_state(st, spath)
    ids = slack_ids(rows, client)
    # A helper who also runs 2nd rounds (Omar) is already known by id —
    # 10/28 the thread asked Omar to tag himself.
    for name, sid in office.tag_helpers.items():
        ids.setdefault(L._norm(name), sid)
    missing = [n for n in L.hires_by_leader(rows) if L._norm(n) not in ids]
    tag = L.tag_text(rows, ids, helpers=list(office.tag_helpers.values()))
    replies = [L.CONGRATS_ASK, L.CONGRATS_HOW, L.CONGRATS_TEXT]
    # Posting outside the office's own channel (the shared test channel,
    # where every office's thread for the day lands): don't go looking for a
    # recruiter's post there — recruiters only post in their own channel, and
    # another office's 'Daily Update M/D' would match (10/26: Raf's rerun
    # would have put his tags in Omar's thread). Other offices also name the
    # owner in the parent; Raf's parent wording is unchanged.
    away = channel != OFF.channel_for(office, log=lambda *a: None)
    parent = L.parent_text(day) + (
        f" \u2014 {office.owner}" if away and office.key != "raf" else "")
    # Posted-today marker per channel for other offices, so a test post never
    # blocks the first post in their own channel.
    mark = day.isoformat() if office.key == "raf" else f"{day.isoformat()}@{channel}"
    log(f"  slack -> {channel}" + ("" if live else "  (dry-run, not sent)"))
    log(f"    parent: {parent}")
    for t in replies:
        log(f"    reply : {t}")
    log(f"    image : {image}")
    for line in tag.splitlines():
        log(f"    tags  : {line}")
    if not live:
        return
    if st.get("posted", {}).get(mark):
        log(f"  already posted {day} (thread {st['posted'][mark]})"
            " — not posting again")
        return
    theirs = "" if away else _existing_parent(client, channel, day)
    if theirs:
        # A recruiter beat us to it: don't post a second Daily Update — add
        # only the leader tags (the part they don't post) to THEIR thread.
        log(f"  recruiters already posted Daily Update {day.month}/{day.day} "
            f"({theirs}) — adding only the tags to their thread")
        ts = theirs
    else:
        ts = client.chat_postMessage(channel=channel, text=parent)["ts"]
        for t in replies:
            client.chat_postMessage(channel=channel, thread_ts=ts, text=t)
        smp.post_reply_with_image(image, comment="", thread_ts=ts,
                                  channel_id=channel, today=day, mirror=False,
                                  wait_visible=True)
    st.setdefault("posted", {})[mark] = ts
    _save_state(st, spath)
    if tag:
        ask_ts = client.chat_postMessage(channel=channel, thread_ts=ts,
                                         text=tag)["ts"]
        if missing:
            st.setdefault("pending", []).append(
                {"day": day.isoformat(), "channel": channel, "thread_ts": ts,
                 "ask_ts": ask_ts, "names": missing})
            _save_state(st, spath)
            who = " / ".join(n.split()[0] for n in office.tag_helpers) or "nobody"
            log(f"  asked {who} to tag: {', '.join(missing)}")
    log(f"  posted thread {ts}")


# --------------------------------------------------------------------- main

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--office", default="raf",
                    help="office key from offices.py, or an ApplicantStream "
                         "office id to preview (default raf)")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD (default today)")
    ap.add_argument("--write", action="store_true",
                    help="append the day's rows to the office's Daily Update sheet")
    ap.add_argument("--test-sheet", action="store_true",
                    help="write the TEST copy instead of the real sheet")
    ap.add_argument("--post", action="store_true",
                    help="post the Slack thread")
    ap.add_argument("--channel", default=None,
                    help="Slack channel id (default: the office's own channel)")
    ap.add_argument("--compare-real", action="store_true",
                    help="grade against the recruiters' rows on the real sheet")
    ap.add_argument("--seed-from-real", action="store_true",
                    help="read the day off the real sheet, not ApplicantStream")
    ap.add_argument("--dry-run", action="store_true",
                    help="write and post nothing (the default without flags)")
    ap.add_argument("--force-post", action="store_true",
                    help="post even though nobody has marked the BOB calls "
                         "done for the day (office_admin.bob_calls)")
    ap.add_argument("--deliver-text", default=None,
                    help=argparse.SUPPRESS)   # Lucy 1 half of text_group.send
    args = ap.parse_args(argv)
    if args.deliver_text:
        # A text-group office's day, read on another Lucy and handed here:
        # Lucy 1 is the number in the office groups (text_group.py).
        from automations.raf_daily_update import text_group as TG
        TG.deliver(TG.decode(args.deliver_text), force=args.force_post, log=log)
        return 0
    try:
        office = OFF.get(args.office)
    except KeyError as e:
        ap.error(str(e))
    if args.dry_run:
        args.write = args.post = False
    # A PAUSED office (offices.py post_paused) never posts, whatever the
    # wrapper or a rerun passes -- --force-post included, because that flag
    # is for the BOB-calls gate, not for overriding the owner's own "stop".
    if args.post and office.post_paused:
        log(f"  POST PAUSED ({office.post_paused}) — the sheet and the "
            "picture are still made; nothing goes to Slack. Blank "
            "post_paused in offices.py to turn it back on.")
        args.post = False
    if args.seed_from_real and (args.write or args.post):
        ap.error("--seed-from-real is for testing; it can't write or post")
    sheet = office.test_sheet if args.test_sheet else office.sheet
    # The office's OWN answer first (eco_onboarding enrolment), then the
    # table, and --channel still beats both. Resolved ONCE here so the
    # `away` test below compares against the same value it posts to.
    theirs = OFF.channel_for(office, log=log)
    channel = args.channel or theirs
    if args.write and not sheet:
        ap.error(f"office {office.key} has no {'test ' if args.test_sheet else ''}"
                 "sheet in offices.py — it is Slack post only (or add its link)")
    if args.post and not channel and not office.text_group:
        ap.error(f"no Slack channel for office {office.key} yet — add it in "
                 "offices.py or pass --channel")
    if (args.compare_real or args.seed_from_real) and not office.sheet:
        ap.error(f"office {office.key} has no real sheet to compare/seed from")

    day = (dt.date.fromisoformat(args.date) if args.date
           else dt.datetime.now(CENTRAL).date())
    log(f"=== daily update | {office.owner or office.key} | {day} | "
        f"office {office.office_id} | "
        f"{'WRITE' if args.write else 'DRY-RUN'}"
        f"{' + POST' if args.post else ''} ===")
    if day.weekday() == 6 and not args.date:
        log("  Sunday — no 2nd rounds, nothing to do")
        return 0

    # THE BOB CALLS HAVE TO BE DONE FIRST (Megan, 2026-11-24: "the daily
    # update should be sent out every day, but it can't be sent out until the
    # BOB calls are done. So that's a manual trigger that has to happen").
    #
    # EVERYTHING ELSE STILL RUNS. The sheet is filled and the picture is made
    # either way -- what is held is the POST, because the thing that would be
    # wrong is an office reading its day's record with the answers missing.
    # A recruiter writes the follow-up, who ran it and the BOB during the
    # calls; posted before they finish, the update is a record of nothing.
    #
    # --force-post is the way past it for a day somebody pressed nothing and
    # the office wants it anyway, and it says so in the log rather than being
    # silent about having skipped the gate.
    # The gate is OFF until the button goes live (bob_calls.GATE_LIVE).
    if args.post and not args.force_post:
        from automations.office_admin import bob_calls as BOB
        if BOB.gate_holds(office.key, day):
            log("  HELD — %s has not marked today's BOB calls done, so the "
                "update is not posted. The sheet and the picture are still "
                "made. (--force-post posts anyway.)" % office.key)
            args.post = False

    cands = (seed_from_real(day, office.sheet, office.tab) if args.seed_from_real
             else _harvest_with_retry(day, office.office_id))
    rows = L.build_rows(cands)
    log(f"  {L.summary_line(rows)}")
    for r in rows:
        log(f"    {r['status'] or 'to call':<16} {r['first']} {r['last']:<22} "
            f"2nd: {r['int2']:<22} {r['bob_date']} {r['time']}")
    bad = compare(rows, day, office.sheet, office.tab) if args.compare_real else 0

    if not rows:
        log("  no 2nd rounds for this day — nothing to write or post")
        return 0
    if sheet:
        write_sheet(rows, day, args.write, sheet, test=args.test_sheet,
                    tab=office.tab)
    else:
        log(f"  office {office.key} has no sheet here — Slack post only")

    from automations.raf_daily_update.render import render
    stem = (f"daily_update_{day.isoformat()}" if office.key == "raf"
            else f"daily_update_{office.key}_{day.isoformat()}")
    image = render(rows, OUT_DIR / f"{stem}.png",
                   f"Daily Update {day.month}/{day.day}")
    log(f"  picture: {image}")
    if any(r["status"] != L.NO_SHOW for r in rows):
        if office.text_group:
            # No leaders' Slack room: a group text instead (text_group.py).
            from automations.raf_daily_update import text_group as TG
            # Once per day either way; --force-post is the BOB-gate bypass
            # here, not a resend.
            TG.send(rows, day, image, office, args.post, log=log)
        else:
            post(rows, day, image, channel or "(no channel yet)", args.post,
                 office)
    else:
        log("  nobody showed — no Slack post (never post blank)")
    return 1 if bad and args.compare_real and not args.seed_from_real else 0


if __name__ == "__main__":
    raise SystemExit(main())
