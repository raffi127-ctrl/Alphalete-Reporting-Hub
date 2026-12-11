"""Each evening: the second rounds the Verizon team conducted in Carlos's
ApplicantStream office go on Nicolas's calendar (Carlos 2026-12-06).

Carlos: "every single day at 8 pm, I want you to go through Carlos's applicant
stream and then look at the interviews that were conducted for Verizon and add
them in for the day. Make this a daily automation and do it through one of the
Lucy devices."

    lucy rerun second_round_report --verizon-nightly                    # tonight, PLAN ONLY -> 'AS Nightly Plan'
    lucy rerun second_round_report --verizon-nightly --nightly-day 2026-12-04
    lucy rerun second_round_report --verizon-nightly --nightly-live     # also enters them (calendar_add)

WHO GOES ON NICOLAS'S CALENDAR -- the rule the 2nd-rounds report counts by:
  tonight  a second round that SHOWED today in office 11580 whose Done By is
           on the Verizon Sales Board.
  late     a second round of an earlier day that the Daily Update gives to
           Verizon (its "2nd round" person, else its campaign) and that is not
           on the calendar yet. Carlos 12/6: some are marked under him in
           ApplicantStream on purpose and the Daily Update carries the real
           interviewer, a day behind. The site dates a second round today or
           later, so these land a day late.
  A second round marked under Carlos, or under nobody, WAITS for the Daily Update.

Each person is entered ONCE, ever: anyone already on the 'AS Calendar Adds'
tab (same email, phone or name) is left alone. With a start date
(ApplicantStream's New Starts Scheduled, else the Daily Update's orientation
date) the person is also brought on board; without one they stop at "second
round showed", and are brought on board on the night a start date appears.
The start TIME is the one Carlos's calendar books that start for (its first
day of training list for the start day): Carlos 12/7, after the first 14 all
went in at 8:00 AM, "you should have scheduled them for the time they're
scheduled for". No time on his calendar yet = no start is entered yet.

HIRED A FEW DAYS LATER (Carlos 2026-12-11): "let's say we do a second round on
one day and we don't hire them until the next day or 2 days from then, which
is typically the furthest out ... unless they're following back up with us,
which their status would be marked as letting us know." So everyone on the
adds tab who stopped at "second round only" (Status '2nd only', no start date)
is looked at EVERY night, however long ago their second round was: the night
ApplicantStream lists a start for them (or the Daily Update gives an
orientation date), they are brought on board on their own second-round day.

FIRST DAY OF TRAINING (Carlos 2026-12-11: "those that didn't show up for
training need to be marked no. So everything needs to be updated daily on
Nico's end"): after the adds, every start day of the last LOOK_BACK days that
has starters of ours gets calendar_starts' copy of Carlos's Yes AND No.

This module only READS: office 11580's report, the Daily Update, the boards.
Entering people is calendar_add's job and the training marks calendar_starts',
each with all of its stops; without --nightly-live nothing is entered or
ticked at all.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Callable, Dict, List, Optional

BOOKED = "Total Second Interviews"            # carries Done By 2nd
SHOWED = "Second Interviews Showed Up"        # who showed (no Done By on this list)
STARTS = "Total New Starts Scheduled"         # listed under the START day
PLAN_TAB = "AS Nightly Plan"
PLAN_HEADER = ["Night", "Plan", "Why", "First", "Last", "Phone", "Email", "2nd Round Day", "Done By",
               "Start Date", "Source", "Tab Row", "Planned At"]
LEADERS_TAB = "AS Leaders"                    # A: the name in Carlos's office / the Daily Update, B: the name in 23536's Done By list
#: nothing older than the first night is ever back-filled (Carlos asked for "the day", from here on)
FIRST_NIGHT = dt.date(2026, 12, 7)
LOOK_BACK = 7                                 # days the Daily Update may run behind
LOOK_AHEAD = 21                               # how far out a start date is read (calendar_add's own limit)
JOB_BOARD = "Indeed"
LEGACY_DAY = "2026-12-06"                     # the 14 rows entered before the tab had a Calendar Day column


def labels_for(night: dt.date) -> Callable[[dt.date], List[str]]:
    """Which report rows to open for a day: tonight's second rounds (booked and
    showed), earlier days' bookings (names and numbers for the late ones), and
    the starts scheduled after tonight."""
    return lambda d: [STARTS] if d > night else [BOOKED, SHOWED] if d == night else [BOOKED]


def _loose(s) -> str:
    return re.sub(r"[^a-z]", "", str(s or "").lower())


def ident(first, last, email, phone) -> Dict[str, str]:
    first, last = " ".join(str(first or "").split()), " ".join(str(last or "").split())
    return {"first": first, "last": last, "email": str(email or "").strip().lower(),
            "phone": re.sub(r"\D", "", str(phone or ""))[-10:], "key": _loose(first + last)}


def find(p: Dict, people: List[Dict]) -> Optional[Dict]:
    """The same person in `people`: by email, else ten-digit phone, else whole name."""
    for test in (lambda q: bool(p["email"]) and q["email"] == p["email"],
                 lambda q: len(p["phone"]) == 10 and q["phone"] == p["phone"],
                 lambda q: bool(p["key"]) and q["key"] == p["key"]):
        for q in people:
            if test(q):
                return q
    return None


def _day_rows(pull: List[Dict], label: str) -> List[Dict]:
    out = []
    for x in pull:
        if x.get("Row") != label:
            continue
        try:
            d = dt.date.fromisoformat(x.get("Day", ""))
        except ValueError:
            continue
        p = ident(x.get("First"), x.get("Last"), x.get("Email"), x.get("Phone"))
        p.update(day=d, who2=x.get("Done By 2nd", ""))
        out.append(p)
    return out


def showed_on(pull: List[Dict], day: dt.date) -> List[Dict]:
    """Second rounds that showed on `day`, each with the Done By its booking row carries."""
    from automations.second_round_report.run import _clean_who
    booked = [p for p in _day_rows(pull, BOOKED) if p["day"] == day]
    out = []
    for s in (p for p in _day_rows(pull, SHOWED) if p["day"] == day):
        if find(s, out):
            continue
        b = find(s, booked)
        out.append(dict(s, who2=_clean_who(b["who2"]) if b else ""))
    return out


def start_after(p: Dict, pull: List[Dict], day: dt.date) -> Optional[dt.date]:
    """The person's first scheduled start after `day`, from the pulled report."""
    days = [q["day"] for q in _day_rows(pull, STARTS) if q["day"] > day and find(p, [q])]
    return min(days) if days else None


def leader_for(who: str, aliases: List[List[str]], rosters) -> str:
    """The name to pick in 23536's Done By list for this interviewer: the alias
    tab's spelling when it lists them, else the name as given."""
    from automations.second_round_report.run import same_leader
    for row in aliases:
        row = [str(c).strip() for c in (list(row) + ["", ""])[:2]]
        if row[0] and row[1] and (_loose(row[0]) == _loose(who) or same_leader(who, row[0], rosters)):
            return row[1]
    return who


def build(night: dt.date, pull: List[Dict], du: List[Dict], rosters, on_tab: List[Dict],
          aliases: Optional[List[List[str]]] = None) -> List[Dict]:
    """The night's plan, one dict a person considered: plan = add / bring on
    board / wait / skip, and why. `du` rows are run.read_du rows after
    run.assign_teams; `on_tab` are calendar_add.clean_people rows."""
    from automations.second_round_report import run as R
    aliases = aliases or []
    tab = [dict(ident(t.get("first"), t.get("last"), t.get("email"), t.get("phone")), row=t) for t in on_tab]
    out: List[Dict] = []

    def decide(p: Dict, start: Optional[dt.date]) -> None:
        if find(p, out):
            return
        p["start"] = start.isoformat() if start else ""
        hit = find(p, tab)
        if hit is not None:
            t = hit["row"]
            p["tab_row"] = t.get("rownum", "")
            if str(t.get("status", "")).lower() == "2nd only" and not t.get("start_date") and start and \
                    night <= start <= night + dt.timedelta(days=LOOK_AHEAD):
                p["plan"], p["why"] = "bring on board", "on the calendar already; a start date is set now"
            else:
                p["plan"], p["why"], p["start"] = "skip", "already on Nicolas's calendar", t.get("start_date") or p["start"]
            out.append(p)
            return
        if len(p["phone"]) != 10 or not p["first"] or not p["last"]:
            p["plan"], p["why"] = "skip", "the entry form needs a first name, a last name and a ten-digit phone"
            out.append(p)
            return
        why = []
        if not start:
            why.append("second round only: no start date yet")
        elif start < night:
            why.append("second round only: the start date %s has passed (the site takes today or later)" % start)
            p["start"] = ""
        elif start > night + dt.timedelta(days=LOOK_AHEAD):
            why.append("second round only: the start date %s is more than three weeks out" % start)
            p["start"] = ""
        else:
            why.append("second round, then brought on board for %s" % start)
        if p["day2"] < night:
            why.append("dated tonight, not %s (the site takes today or later)" % p["day2"])
        p["plan"], p["why"] = "add", "; ".join(why)
        out.append(p)

    # 1. tonight, straight from ApplicantStream
    for s in showed_on(pull, night):
        p = dict(s, day2=night, source="ApplicantStream", tab_row="")
        who = p["who2"]
        team, _ = R.team_of(who, rosters) if who else (None, None)
        p["done_by"] = leader_for(who, aliases, rosters) if team == "Verizon" else who
        if team == "Verizon":
            decide(p, start_after(p, pull, night))
            continue
        if not who or R.is_carlos(who):
            p["plan"], p["why"] = "wait", "marked under %s in ApplicantStream; the Daily Update decides" % ("Carlos" if who else "nobody")
        elif team is None:
            p["plan"], p["why"] = "wait", "the Done By name is on neither board; the Daily Update decides"
        else:
            p["plan"], p["why"] = "skip", "Done By is on the AT&T board"
        p["start"] = ""
        out.append(p)

    # 2. late, from the Daily Update: Verizon second rounds not on the calendar yet
    lo = max(FIRST_NIGHT, night - dt.timedelta(days=LOOK_BACK))
    for r in du:
        d2 = r.get("date2")
        if not (r.get("showed") and r.get("team") == "Verizon" and d2 and lo <= d2 <= night):
            continue
        parts = str(r.get("cand") or "").split()
        p = ident(parts[0] if parts else "", " ".join(parts[1:]), r.get("email"), r.get("phone"))
        seen = find(p, [q for q in _day_rows(pull, BOOKED) if q["day"] == d2])
        if seen:                                  # ApplicantStream's own split of the name, and its phone / email
            p = ident(seen["first"], seen["last"], seen["email"] or p["email"], seen["phone"] if len(seen["phone"]) == 10 else p["phone"])
        prior = find(p, out)
        if prior is not None:
            if prior["plan"] == "wait":           # ApplicantStream had them under Carlos; the Daily Update says Verizon
                out.remove(prior)
            else:
                continue
        who = r.get("who") or ""
        p.update(day2=d2, who2=who, source="Daily Update row %s" % r.get("row", "?"), tab_row="",
                 done_by=leader_for(who, aliases, rosters) if R.team_of(who, rosters)[0] == "Verizon" else "")
        start = start_after(p, pull, d2)
        if start is None and r.get("orient") and r["orient"] > d2:
            start = r["orient"]
        decide(p, start)

    # 3. hired later: anyone on the calendar who stopped at "second round only", however
    #    long ago, the night a start date shows up for them
    for t in on_tab:
        if str(t.get("status", "")).strip().lower() != "2nd only" or t.get("start_date"):
            continue
        p = ident(t.get("first"), t.get("last"), t.get("email"), t.get("phone"))
        if find(p, out):
            continue
        try:
            day2 = dt.date.fromisoformat(t.get("calendar_day") or LEGACY_DAY)
        except ValueError:
            continue
        p.update(day2=day2, who2="", done_by=t.get("leader", ""), source="adds tab row %s (second round only)" % t.get("rownum", "?"),
                 tab_row="")
        start = start_after(p, pull, night - dt.timedelta(days=1))
        if start is None:
            r = next((r for r in du if r.get("orient") and r["orient"] >= night and
                      find(p, [ident(*(str(r.get("cand") or "").split(" ", 1) + [""])[:2], r.get("email"), r.get("phone"))])),
                     None)
            start = r["orient"] if r else None
        if start is None:
            continue                               # still waiting on a decision ("letting us know"): nothing to plan
        decide(p, start)
    return out


def start_days(on_tab: List[Dict], night: dt.date) -> List[dt.date]:
    """The first-day-of-training days whose Yes / No the evening pass copies:
    every start day of ours in the last LOOK_BACK days, tonight's included."""
    out = set()
    for t in on_tab:
        if str(t.get("status", "")).strip().lower() != "done":
            continue
        try:
            d = dt.date.fromisoformat(t.get("start_date") or "")
        except ValueError:
            continue
        if night - dt.timedelta(days=LOOK_BACK) <= d <= night:
            out.add(d)
    return sorted(out)


def set_times(plan: List[Dict], first_day: Dict[str, List[Dict]]) -> None:
    """Each planned start gets the time Carlos's calendar books it for.
    `first_day`: ISO day -> that day's first-day rows in office 11580
    (calendar_starts.read_first_day). A start with no time there is not
    entered tonight: the person stops at "second round showed" and a later
    night brings them on board -- never a guessed time."""
    from automations.second_round_report import calendar_starts as CS
    for p in plan:
        if p["plan"] not in ("add", "bring on board") or not p.get("start"):
            continue
        u = CS.find(p, first_day.get(p["start"]) or [])
        t = CS.time_of(u) if u else ""
        if t:
            p["start_time"] = t
            p["why"] += "; start time %s, off Carlos's calendar" % t
        elif p["plan"] == "add":
            rest = [w for w in p["why"].split("; ") if not w.startswith("second round, then brought on board")]
            p["why"] = "; ".join(["second round only: Carlos's calendar shows no time for the %s start yet" % p["start"]] + rest)
            p["start"] = ""
        else:
            p["plan"], p["why"] = "wait", "a start date is set (%s) but Carlos's calendar shows no time for it yet" % p["start"]


def plan_rows(plan: List[Dict], night: dt.date, stamp: str) -> List[List[str]]:
    return [[night.isoformat(), p["plan"], p["why"], p["first"], p["last"], p["phone"], p["email"], p["day2"].isoformat(),
             p.get("done_by", ""), p.get("start", ""), p.get("source", ""), str(p.get("tab_row", "")), stamp] for p in plan]


def add_rows(plan: List[Dict], night: dt.date) -> List[List[str]]:
    """'AS Calendar Adds' rows (A..O) for the people to enter tonight."""
    out = []
    for n, p in enumerate([p for p in plan if p["plan"] == "add"], start=1):
        key = "N %s #%d" % (night.strftime("%m/%d"), n)
        out.append([key, p["first"], p["last"], p["phone"], p["email"], JOB_BOARD, p.get("start", ""),
                    p.get("start_time", "") if p.get("start") else "", "", "", "", "", p.get("done_by", ""), "",
                    night.isoformat()])
    return out


def counts(plan: List[Dict]) -> str:
    c: Dict[str, int] = {}
    for p in plan:
        c[p["plan"]] = c.get(p["plan"], 0) + 1
    return ", ".join("%d %s" % (c[k], k) for k in ("add", "bring on board", "wait", "skip") if c.get(k)) or "nobody"


def run(night: dt.date, live: bool = False, log=print) -> int:
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.second_round_report import appstream_people as AP, calendar_add as CA, run as R
    stamp = dt.datetime.now().isoformat(timespec="seconds")
    lo, hi = max(FIRST_NIGHT, night - dt.timedelta(days=LOOK_BACK)), night + dt.timedelta(days=LOOK_AHEAD)
    lo = min(lo, night)
    raw = AP.pull(lo, hi, R.OFFICE, log=log, labels_for=labels_for(night))
    pull = [dict(zip(AP.HEADER, list(r) + [""] * len(AP.HEADER))) for r in raw]
    van = R._sheet(R.VANTURA)
    rosters = R.read_rosters(van)
    du = R.read_du(van, night.year)
    R.assign_teams(du, rosters)
    book = open_by_key(AP.CONTROL_SHEET)
    ws = book.worksheet(CA.TAB)
    vals = _retry(lambda: ws.get("A1:O400"))
    if not vals or [h.strip() for h in vals[0][:8]] != CA.HEADER[:8]:
        raise RuntimeError("the '%s' tab does not start with %s" % (CA.TAB, CA.HEADER[:8]))
    on_tab = CA.clean_people(vals[1:])
    try:
        aliases = _retry(lambda: book.worksheet(LEADERS_TAB).get("A2:B60"))
    except Exception:  # noqa: BLE001 -- no alias tab: names are used as given
        aliases = []
    plan = build(night, pull, du, rosters, on_tab, aliases)
    days = sorted({p["start"] for p in plan if p["plan"] in ("add", "bring on board") and p.get("start")})
    first_day: Dict[str, List[Dict]] = {}
    if days:                                      # the time each of those starts is really booked for
        try:
            from automations.second_round_report import calendar_starts as CS
            first_day = CS.read_first_day([dt.date.fromisoformat(d) for d in days], log=log)
        except Exception as e:  # noqa: BLE001 -- no times = no start entered tonight, the second rounds still go in
            log("[nightly] could not read start times off Carlos's calendar (%s: %s)" % (type(e).__name__, str(e)[:200]))
    set_times(plan, first_day)
    log("[nightly] %s: %d second round(s) showed in office %s; plan: %s"
        % (night, len(showed_on(pull, night)), R.OFFICE, counts(plan)))
    try:
        pw = book.worksheet(PLAN_TAB)
    except Exception:  # noqa: BLE001 -- first night: make the tab
        pw = book.add_worksheet(title=PLAN_TAB, rows=400, cols=len(PLAN_HEADER))
    old = [r for r in (_retry(lambda: pw.get("A2:M2000")) or []) if r and r[0] != night.isoformat()][-600:]
    _retry(lambda: pw.clear())
    _retry(lambda: pw.update("A1", [PLAN_HEADER] + old + plan_rows(plan, night, stamp), value_input_option="RAW"))
    if not live:
        log("[nightly] plan only: nobody was entered (run with --nightly-live to enter them)")
        return 0
    if (vals[0] + [""] * 15)[14].strip() != CA.DAY_HEADER:
        _retry(lambda: ws.update("O1", [[CA.DAY_HEADER]], value_input_option="RAW"))
    for p in plan:                                # a start date for someone already on the calendar
        if p["plan"] == "bring on board" and p.get("tab_row"):
            n = int(p["tab_row"])
            _retry(lambda: ws.update("G%d:I%d" % (n, n), [[p["start"], p["start_time"], "retry"]], value_input_option="RAW"))
    new = add_rows(plan, night)
    if new:
        first = len(vals) + 1
        if ws.row_count < first + len(new) + 5:
            ws.add_rows(first + len(new) + 5 - ws.row_count)
        _retry(lambda: ws.update("A%d" % first, new, value_input_option="RAW"))
    if not new and not any(p["plan"] == "bring on board" for p in plan):
        log("[nightly] nobody to enter tonight")
    else:
        CA.run(log=log)
        CA.run_doneby(night.isoformat(), log=log)
    # first day of training: Carlos's Yes / No, copied for our starters of the last week
    from automations.second_round_report import calendar_starts as CS
    fresh = CA.clean_people((_retry(lambda: ws.get("A1:O400")) or [[]])[1:])
    for d in start_days(fresh, night):
        try:
            CS.run(d, live=True, log=log)
        except Exception as e:  # noqa: BLE001 -- one day's marks failing leaves the others to run
            log("[nightly] training marks for %s failed: %s: %s" % (d, type(e).__name__, str(e)[:200]))
    return 0
