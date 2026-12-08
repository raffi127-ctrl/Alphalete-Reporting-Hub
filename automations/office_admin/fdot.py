"""Who started this week: ApplicantStream Calendar -> FIRST DAY OF TRAINING
-> Show Up = Yes.

Megan 2026-11-06, with a screenshot of Raf's real calendar: "Prob anyone marked
as showed up on the training calendar for that week on app stream" ... "it would
only be sent to those marked showed up on that week".

WHY THIS EXISTS. New Starts -> Apex reads its roster off the ORG sales board's
'New Starts/Raf' box and leans on the OBCL for start dates. No other office has
either ("No other office uses the OBCL so we will need to find another way to
pull the correct reps"). The training calendar does: it belongs to an
ApplicantStream account, so it is per-office for free, and it is the same page
`offered.py` already reads for background checks.

ONE CONDITION, AND IT IS NOT THE OBVIOUS ONE. The rows also carry a Follow Up
Status (Cancelled / Confirmed / Booked Today - Confirmed / Called) and it is
tempting to read 'Cancelled' as "did not start". Megan: "it's just if they are
scheduled to start" -- it describes the APPOINTMENT, not the outcome. Show Up
is the outcome. So Show Up = Yes is the whole rule and nothing else is
consulted.

SHOW UP IS A PAIR OF RADIO BUTTONS, not a dropdown. `offered.py` reads a
<select id="sOfferPosition">; this is a different control and none of that code
transfers. The checked radio in the Show Up COLUMN is what is read -- the
column found by its header text, then that cell's radios.

THE SECTION MATTERS MORE THAN USUAL. The same page carries FIRST DAY OF SALES
(empty on the screenshot: "No First Day of Sales found for 11-02-2026") and
other banners. Taking the wrong one would create payroll records for people who
have not started, so a read that cannot find the training banner RAISES. An
empty list means the page was read and nobody showed; it never means "we could
not tell".

A WEEK IS SEVEN READS. The calendar is per-day -- index.cfm?p=102 with
cd=MM/DD/YYYY -- so Monday to Sunday are fetched in turn and pooled,
de-duplicated by email. All seven, not Mon-Sat: Megan, 2026-11-08, "Monday to
Friday, actually all 7 days". A training day nobody expected is exactly the one
that would be missed. Somebody rescheduled inside the week appears twice (No on Monday, Yes on
Wednesday); a Yes on any day wins, and one row per person is what stops a
second payroll record for a real employee.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Dict, List, Optional

SECTION = "FIRST DAY OF TRAINING"

# -> {ok, error, headersSeen, timeBanners,
#     rows: [{first, last, phone, email, show, section, time, had_control}]}
#
# The banner regex and the header-by-text rule are deliberately the same shape
# as offered.READ_JS: one page, two readers, and a layout change should break
# both in the same recognisable way rather than one of them silently.
READ_JS = r"""(want) => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  const banner = /^([A-Z0-9 &]*?(INTERVIEWS?|ORIENTATIONS?|TRAINING|SALES))\b/;
  const out = [];
  let section = '', header = null, sawSection = false;
  // INSTRUMENTED ON PURPOSE. Nobody here can see this page, so a reader that
  // simply found nothing would say only that -- and "no time on the row" and
  // "the time is somewhere this does not look" are different problems with
  // different fixes. These two come back with every read and cost nothing.
  const headersSeen = [];
  const timeBanners = [];
  // A heading that is JUST a clock time ("12:30", "1:00 PM") groups the rows
  // under it on the pages that lay the day out that way.
  const timeRe = /^(\d{1,2}:\d{2}\s*(?:[AaPp][Mm])?)$/;
  let timeSection = '';

  // Yes / No off the CHECKED radio. Its own label where there is one, then the
  // text immediately beside it, then its value -- in that order, because
  // value is the one most likely to be a 1/0 that tells us nothing.
  const radioWord = inp => {
    if (inp.labels && inp.labels.length) {
      const t = norm(inp.labels[0].innerText);
      if (t) return t;
    }
    const lab = inp.closest('label');
    if (lab) {
      const t = norm(lab.innerText);
      if (t) return t;
    }
    let n = inp.nextSibling;
    while (n) {
      const t = norm(n.textContent);
      if (t) return t;
      n = n.nextSibling;
    }
    return norm(inp.value);
  };

  for (const n of document.querySelectorAll('tr, td, th, div, span, h1, h2, h3, h4, b, strong')) {
    if (n.tagName !== 'TR') {
      if (n.querySelector('tr')) continue;
      const tm = norm(n.innerText).match(timeRe);
      if (tm && tm[1] !== timeSection) {
        timeSection = tm[1];
        timeBanners.push(timeSection);
      }
      const m = norm(n.innerText).match(banner);
      if (m && m[1] !== section) {
        section = m[1];
        header = null;
        if (section.indexOf(want) === 0) sawSection = true;
      }
      continue;
    }
    if (n.querySelector('tr')) continue;          // a layout row, not a data row
    const cells = [...n.children];
    const texts = cells.map(c => norm(c.innerText));
    const low = texts.map(t => t.toLowerCase().replace(/[^a-z ]/g, '').trim());
    if (low.includes('first name') && low.includes('email')) {
      if (header) section = '';     // a second header = a banner we missed
      header = {};
      for (const k of ['first name', 'last name', 'phone', 'email', 'show up']) {
        const i = low.indexOf(k);
        if (i >= 0) header[k] = i;
      }
      // WHAT TIME THEY ARE SCHEDULED (Megan, 2026-12-07: "their start time
      // is on applicant stream, whatever time they're scheduled"). The
      // OBCL's Campaign, Classroom and Location all come off this one value
      // through the office's own orientation table, so without it every row
      // reads as AT&T and a Spectrum rep's seven boxes are never ticked.
      // Matched LOOSELY and by header text, because the column is called
      // "Time", "Start Time" or "Appointment Time" on different pages and a
      // fixed index would move the day somebody adds a column.
      const ti = low.findIndex(t => t === 'time' || t.endsWith(' time'));
      if (ti >= 0) header['time'] = ti;
      headersSeen.push(low.filter(t => t).join(' | '));
      continue;
    }
    if (!header) continue;
    // The Show Up control, in the Show Up COLUMN -- not "any radio on the row",
    // which would pick up whatever else the office adds later.
    let show = '', had = false;
    if ('show up' in header && header['show up'] < cells.length) {
      const radios = [...cells[header['show up']].querySelectorAll('input[type=radio]')];
      had = radios.length > 0;
      const on = radios.find(r => r.checked);
      if (on) show = radioWord(on);
    }
    if (!had && !texts.some(t => t)) continue;    // spacer row
    const at = k => (k in header && header[k] < texts.length) ? texts[header[k]] : '';
    const first = at('first name');
    if (!first) continue;
    // The row's own cell first; the heading the row sits under only as a
    // fallback, because a column is per-person and a banner is per-group.
    const rowTime = at('time') || timeSection;
    out.push({first: first, last: at('last name'), phone: at('phone'),
              email: at('email'), show: show, section: section,
              time: rowTime, had_control: had});
  }
  if (!sawSection) {
    /* A day with no training at all is ORDINARY -- Sundays especially -- and
       the page says so in as many words, the same way it does for an empty
       First Day of Sales ("No First Day of Sales found for 11-02-2026"). That
       sentence is the difference between a proven zero and "we could not
       tell", and only the second one may stop a week. */
    const said = norm(document.body.innerText || '');
    const empty = new RegExp('no\\s+' + want.replace(/\s+/g, '\\s+') +
                             '\\s+found', 'i').test(said);
    if (empty) return {ok: true, rows: [], emptyDay: true};
    return {ok: false, error: 'no "' + want + '" banner on the calendar',
            rows: out, headersSeen: headersSeen, timeBanners: timeBanners};
  }
  return {ok: true, rows: out, headersSeen: headersSeen,
          timeBanners: timeBanners};
}"""


# THE WALK'S OWN ROWS, kept so ONE walk can answer both questions it already
# has the answers to. `read` used to return only the people marked Yes and
# throw the rest away, which meant asking "who was marked No" cost a second
# seven-page walk of the same calendar. Keyed by day and overwritten each
# read: this is a hand-off between `read` and `no_shows_for`, never a cache
# anything is allowed to read later.
_LAST_RAW: Dict = {}

#: {folded "first last": the time they are scheduled, as the calendar writes
#: it}. Filled by `week_rows` off the same walk. The OBCL's Campaign,
#: Classroom and Location all come off this one value through the office's
#: own orientation table (Megan, 2026-12-07: "their start time is on
#: applicant stream, whatever time they're scheduled"), and without it every
#: row reads as AT&T -- so a Spectrum rep's seven boxes are never ticked.
_LAST_TIMES: Dict = {}


def times_for_week() -> Dict:
    """What the last `week_rows` walk read as each person's scheduled time.

    EMPTY IS NOT "everybody is unscheduled": it is equally "this page does
    not show a time where the reader looks", which is why `read` logs the
    column headers it saw when it finds none. A caller filling Campaign off
    this must leave the cell alone rather than guess a campaign
    ([[feedback_empty_means_proven_zero]]).
    """
    return dict(_LAST_TIMES)


def no_shows_for(day) -> List[Dict]:
    """Who the last `read` of that day saw marked Show Up = No.

    Empty where the day has not been read, which is indistinguishable from
    "nobody was marked No" ON PURPOSE: this never answers for a day nothing
    looked at, and the caller only asks about days it just read.
    """
    return marked_no_show(_LAST_RAW.get(day) or [])


def _in_section(row: Dict) -> bool:
    return str(row.get("section", "")).upper().startswith(SECTION)


def check_rows(rows: List[Dict]) -> None:
    """Refuse a read we cannot trust.

    Training rows on the page but no Show Up control found in ANY of them means
    the column moved or the markup changed -- not that nobody showed up. The
    difference matters: one is "nobody started this week", the other is a
    silently empty roster.
    """
    mine = [r for r in rows if _in_section(r)]
    if mine and not any(r.get("had_control") for r in mine):
        raise RuntimeError(
            "%d rows under %s but no Show Up control in any of them -- the "
            "column moved or the page changed." % (len(mine), SECTION))


def marked_no_show(rows: List[Dict]) -> List[Dict]:
    """Training rows a recruiter marked Show Up = **No**, one per person.

    The mirror of `showed_up`, and the distinction between them is the whole
    point of reading this at all (Megan, 2026-11-16, on what should stop a send
    off the onboarding board: *"1 would be if they are marked no show in app
    stream"*).

    AN EXPLICIT NO IS NOT AN ABSENCE. Nothing checked means nobody has said yet
    -- the training day may not have happened, or the recruiter has not got to
    it -- and somebody missing on Monday may walk in on the Tuesday. That is
    why the board never marks anyone off for a blank. A checked No is different
    in kind: a person looked at that row and stated they did not come. This
    returns only those, so the two can never be confused.

    It reads the same radio `showed_up` reads and the same walk already loads,
    so this costs no extra page: the answer was being thrown away.
    """
    out, seen = [], set()
    for r in rows:
        if not _in_section(r):
            continue
        if str(r.get("show", "")).strip().lower() != "no":
            continue
        first = str(r.get("first") or "").strip()
        last = str(r.get("last") or "").strip()
        email = str(r.get("email") or "").strip()
        phone = re.sub(r"\D", "", str(r.get("phone") or ""))[-10:]
        if not first:
            continue
        key = email.lower() or (first.lower(), last.lower(), phone)
        if key in seen:
            continue
        seen.add(key)
        out.append({"first_name": first, "last_name": last, "email": email,
                    "phone": phone, "stage": "Marked no show in ApplicantStream"})
    return out


def showed_up(rows: List[Dict]) -> List[Dict]:
    """Training rows marked Show Up = Yes, one per person."""
    out, seen = [], set()
    for r in rows:
        if not _in_section(r):
            continue
        if str(r.get("show", "")).strip().lower() != "yes":
            continue
        first = str(r.get("first") or "").strip()
        last = str(r.get("last") or "").strip()
        email = str(r.get("email") or "").strip()
        phone = re.sub(r"\D", "", str(r.get("phone") or ""))[-10:]
        if not first:
            continue
        # Email where there is one -- it is proof, and the Blue Ink match
        # downstream reports `matched_on` for exactly this reason. Name plus
        # phone is the fallback, not the default.
        key = email.lower() or (first.lower(), last.lower(), phone)
        if key in seen:
            continue
        seen.add(key)
        out.append({"first_name": first, "last_name": last, "email": email,
                    "phone": phone, "stage": "Showed up (first day of training)"})
    return out


def on_the_day(rows: List[Dict]) -> List[Dict]:
    """EVERY first-day-of-training row for a person, whatever Show Up says.

    `showed_up` answers "did they turn up", so it needs a Yes. This answers
    "which day is their first day", which the row states before the day has
    even happened -- so a blank Show Up, or a No, still tells you when they
    were due. Keeping the Yes filter here would leave the whole of a future
    week without a day, which is exactly the week the board is seeded for.
    """
    out, seen = [], set()
    for r in rows:
        if not _in_section(r):
            continue
        first = str(r.get("first") or "").strip()
        last = str(r.get("last") or "").strip()
        email = str(r.get("email") or "").strip()
        phone = re.sub(r"\D", "", str(r.get("phone") or ""))[-10:]
        if not first:
            continue
        key = email.lower() or (first.lower(), last.lower(), phone)
        if key in seen:
            continue
        seen.add(key)
        out.append({"first_name": first, "last_name": last, "email": email,
                    "phone": phone})
    return out


def starts_for(day) -> List[Dict]:
    """Everyone the last `read` of that day saw with a first-day-of-training
    row, whatever Show Up says. Same hand-off as `no_shows_for`: asked right
    after the read of that day, never later."""
    return on_the_day(_LAST_RAW.get(day) or [])


def week_rows(app, office_id: str, week_start: dt.date, log=print,
              days: int = 7):
    """ONE walk of the week, BOTH answers it already holds.

    Returns (showed_up_pooled, {folded name: their first day}).

    THE DAY EXISTS NOWHERE ELSE. The Retention Report's scheduled row says
    which WEEK somebody starts and nothing finer: its "Date and Time" column
    is the APPLICATION timestamp -- blank on 29 of the 31 rows read on
    2026-11-22 and, on the two that had one, 11/03 and 09/10, months before
    the week asked for. So `retention.read_scheduled_week` could only fall
    back to the week's Sunday, and every row on Raf's OBCL 11.23 carried
    Start = 11/22 for 31 different people.

    That is not cosmetic. Blue Ink goes two days before each person's OWN
    start, and the welcome email names their day in words ("at orientation on
    Monday, November 23"), so a Sunday placeholder mails a real person the
    wrong date.

    Both answers off one walk and not two: the walk is seven page loads, it
    already stores its raw rows for `no_shows_for`, and a second walk for the
    days would have doubled the slowest step on the board.

    EARLIEST ROW WINS. "First day of training" is the first one; somebody
    appearing again later in the week is being read twice, not starting twice.

    Raises for the same reason `read` does: a day that cannot be read is not a
    day with nobody in it.
    """
    from automations.shared.onboarding_week import week_start_of

    pooled_raw: List[Dict] = []
    first_day: Dict[str, dt.date] = {}
    sunday = week_start_of(week_start)
    for i in range(days):
        day = sunday + dt.timedelta(days=i)
        pooled_raw.extend(read(app, office_id, day, log=log))
        for person in starts_for(day):
            name = ("%s %s" % (person.get("first_name", ""),
                               person.get("last_name", ""))).strip()
            key = " ".join(name.lower().split())
            if key and (key not in first_day or day < first_day[key]):
                first_day[key] = day
    pooled = showed_up([{"first": p["first_name"], "last": p["last_name"],
                         "phone": p["phone"], "email": p["email"],
                         "show": "Yes", "section": SECTION} for p in pooled_raw])
    # THE SCHEDULED TIME, off the same walk, parked where `no_shows_for` and
    # `on_the_day` already read from. NOT a third return value: `week_rows`
    # is unpacked as a pair by the seed and by its tests, and widening it to
    # carry something only one caller wants is how a signature starts
    # collecting passengers.
    times = {}
    for d in sorted(_LAST_RAW):
        if not (sunday <= d < sunday + dt.timedelta(days=days)):
            continue
        for r in (_LAST_RAW.get(d) or []):
            t = str(r.get("time") or "").strip()
            if not t:
                continue
            key = " ".join(("%s %s" % (r.get("first", ""),
                                       r.get("last", ""))).lower().split())
            # EARLIEST DAY WINS, to match `first_day`: the two are read off
            # one person's one row and must never disagree about which
            # sitting is theirs.
            if key and key not in times:
                times[key] = t
    _LAST_TIMES.clear()
    _LAST_TIMES.update(times)
    log("  week of %s: %d showed up (%d rows before de-duplicating), "
        "%d with a first day on the calendar, %d with a scheduled time"
        % (sunday, len(pooled), len(pooled_raw), len(first_day), len(times)))
    return pooled, first_day


def read(app, office_id: str, day: dt.date, log=print) -> List[Dict]:
    """One day's showed-up training rows for one office.

    `app` is an applicant_tracker ApplicantStream session. RAISES when the
    calendar cannot be read; an empty list means it WAS read and nobody showed.
    """
    from automations.office_admin.cal_nav import CAL_NAV_JS as _CAL_NAV_JS
    app.select_office(office_id)
    app.open_calendar()
    app.page.wait_for_timeout(10000)                   # rows render late
    if day != dt.date.today():
        app.page.evaluate(_CAL_NAV_JS, day.strftime("%m/%d/%Y"))
        app.page.wait_for_timeout(15000)
        want = "found for %s" % day.strftime("%m-%d-%Y")
        on_day = app.page.evaluate("(w) => document.body.innerText.includes(w)", want)
        if not on_day:
            # That phrase only appears for a section with nothing in it, so its
            # absence is not proof of a failed move -- check the date box too
            # before calling it a failure.
            shown = app.page.evaluate(
                "() => { const i = document.querySelector('input[value*=\"-\"]');"
                " return i ? i.value : ''; }")
            if day.strftime("%m-%d-%Y") not in str(shown):
                raise RuntimeError("the calendar would not move to %s" % day)
    got = app.page.evaluate(READ_JS, SECTION)
    if not got.get("ok"):
        raise RuntimeError("training calendar: %s" % got.get("error"))
    rows = got.get("rows") or []
    if got.get("emptyDay"):
        log("  %s: the calendar says no first day of training" % day)
        return []
    check_rows(rows)
    people = showed_up(rows)
    nos = marked_no_show(rows)
    log("  %s: %d training rows, %d showed up, %d marked no show" % (
        day, sum(1 for r in rows if _in_section(r)), len(people), len(nos)))
    # WHAT THE TIME READER SAW, every day, for as long as it is new. The
    # OBCL's Campaign/Classroom/Location all hang off the scheduled time and
    # nobody working on this can open the page, so a reader that found
    # nothing has to say WHY -- "no time column on the row" and "the time is
    # laid out somewhere this does not look" need different fixes.
    with_time = sum(1 for r in rows if str(r.get("time") or "").strip())
    if with_time:
        log("    scheduled time on %d of %d row(s)" % (with_time, len(rows)))
    else:
        log("    NO scheduled time found. Column headers seen: %s. "
            "Time-only headings seen: %s"
            % (" // ".join(got.get("headersSeen") or []) or "(none)",
               ", ".join(got.get("timeBanners") or []) or "(none)"))
    _LAST_RAW[day] = rows
    return people


def read_week(app, office_id: str, week_start: dt.date, log=print,
              days: int = 7) -> List[Dict]:
    """SUNDAY to SATURDAY of one week, pooled and de-duplicated.

    Sunday-start, matching the board AND ApplicantStream itself (Megan,
    2026-11-09: "sun-sat matches the retention details report in app stream" --
    its Retention Report reads a week of 11-08-2026 as 11/08 to 11/14, Sunday
    through Saturday). Training runs on Saturdays, and a Monday-start week puts
    a Saturday classroom in the following week's column -- the person then
    prints on a sheet nobody is holding that day.

    Every day is read. A day that cannot be read raises rather than being
    skipped quietly -- a missing Tuesday is a missing new start, and the first
    anybody would hear of it is a rep with no payroll record.
    """
    from automations.shared.onboarding_week import week_start_of
    sunday = week_start_of(week_start)
    out: List[Dict] = []
    for i in range(days):
        out.extend(read(app, office_id, sunday + dt.timedelta(days=i), log=log))
    pooled = showed_up([{"first": p["first_name"], "last": p["last_name"],
                         "phone": p["phone"], "email": p["email"],
                         "show": "Yes", "section": SECTION} for p in out])
    log("  week of %s: %d showed up (%d rows before de-duplicating)"
        % (sunday, len(pooled), len(out)))
    return pooled


def no_shows_week(app, office_id: str, week_start: dt.date, log=print,
                  days: int = 7) -> List[Dict]:
    """Who was marked Show Up = **No** across that week, de-duplicated.

    ONE WALK ANSWERS BOTH. This reads the same seven pages `read_week` reads
    and keeps the answer it was throwing away, so asking the question costs
    nothing on top of a walk that already happened -- call it straight after
    `read_week` for the same week and it opens no pages at all.

    SOMEBODY MARKED NO ON MONDAY AND YES ON TUESDAY IS NOT A NO SHOW. A person
    rescheduled inside the week appears on the calendar twice, so a Yes
    anywhere in the week beats a No earlier in it. That is the Tuesday
    walk-in, and the board must never record it as an absence.
    """
    from automations.shared.onboarding_week import week_start_of
    sunday = week_start_of(week_start)
    nos, yes_keys = [], set()
    for i in range(days):
        day = sunday + dt.timedelta(days=i)
        if day not in _LAST_RAW:
            read(app, office_id, day, log=log)
        rows = _LAST_RAW.get(day) or []
        for r in showed_up(rows):
            yes_keys.add(_person_key(r))
        nos.extend(marked_no_show(rows))
    dropped = sum(1 for r in nos if _person_key(r) in yes_keys)
    out, seen = [], set()
    for r in nos:
        k = _person_key(r)
        if k in yes_keys or k in seen:
            continue
        seen.add(k)
        out.append(r)
    log("  week of %s: %d marked no show (%d rows before de-duplicating, "
        "%d dropped for a Yes elsewhere in the week)"
        % (sunday, len(out), len(nos), dropped))
    return out


def _person_key(r: Dict):
    email = str(r.get("email") or "").strip().lower()
    return email or (str(r.get("first_name") or "").strip().lower(),
                     str(r.get("last_name") or "").strip().lower(),
                     str(r.get("phone") or "").strip())


def main(argv=None) -> int:
    """Read-only check: who started this week, as this would see it.

        python -m automations.office_admin.fdot --office 11280
        python -m automations.office_admin.fdot --office 11280 --week 2026-11-02
        python -m automations.office_admin.fdot --office 11280 --date 2026-11-02
    """
    import argparse
    ap = argparse.ArgumentParser(
        description="Who showed up for first day of training (read-only).")
    ap.add_argument("--office", required=True, help="ApplicantStream office id, e.g. 11280")
    ap.add_argument("--week", default=None, help="YYYY-MM-DD in the week to read")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD, one day only")
    args = ap.parse_args(argv)
    from automations.applicant_tracker.applicantstream import session
    with session() as app:
        if args.date:
            people = read(app, args.office, dt.date.fromisoformat(args.date))
        else:
            start = (dt.date.fromisoformat(args.week) if args.week
                     else dt.date.today())
            people = read_week(app, args.office, start)
    for p in people:
        print("  %-28s %-12s %s" % ("%s %s" % (p["first_name"], p["last_name"]),
                                    p["phone"], p["email"] or "(no email)"))
    print("%d showed up" % len(people))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
