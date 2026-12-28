"""Second rounds -> each new owner's reception Google Contacts, + the audit.

    python -m automations.second_round_contacts.run                 # dry: plan the adds
    python -m automations.second_round_contacts.run --write         # create the contacts
    python -m automations.second_round_contacts.run --audit         # dry: what the audit would do
    python -m automations.second_round_contacts.run --audit --write # remove / graduate
    options: --owner "Name" (one roster row), --date YYYY-MM-DD (one day),
             --no-ownerville (audit without the badging check)

DRY RUN IS THE DEFAULT. The Lucy 1 cards pass --write (12:00 and 15:30 for the
adds -- owners update ApplicantStream late, Carlos 2026-10-31 -- and 06:00 for
the audit). Every pass re-reads this week (Sunday on, Saturday too on Sunday),
so a late-marked second round goes in on the next pass; "already there" = the
same phone or email anywhere in that account, so nothing is ever doubled.

Exit codes: 0 clean · 1 something failed (Hub card red) · 2 bad arguments.
Python 3.9-safe (Lucy 1).
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import re
import sys
import time
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.second_round_contacts import config as C
from automations.second_round_contacts import contacts as K
from automations.second_round_contacts import roster as R
from automations.second_round_contacts import rules
from automations.second_round_contacts import state as S


def _log(msg: str) -> None:
    print(msg, flush=True)


# ------------------------------------------------------- which office --

# How many times one office is read again when ApplicantStream turns out to be
# on another office. Same number the Daily Focus post settled on.
OFFICE_TRIES = 3
# An owner whose office another job kept switching is read ONCE more at the end
# of the audit, after this wait, instead of failing the pass (12/15 7 PM:
# Vincent and Algemar both lost their office to another Lucy 1 job, the audit
# skipped them and the whole evening pass went red). By then the other job has
# usually let go of the session.
WRONG_OFFICE_WAIT_S = 120
_OFFICE_BANNER = re.compile(r"Office ID:\s*(\d+)")


class WrongOffice(RuntimeError):
    """ApplicantStream kept showing another office while this one was read."""


def office_shown(app) -> str:
    """The office the page in front says it is on -- the console header's
    'Office ID: 24290' -- or '' when the page has no such header (a p=715
    detail page is a bare table)."""
    try:
        txt = app.page.evaluate(
            "() => ((document.body && document.body.innerText) || '').slice(0, 8000)")
    except Exception:  # noqa: BLE001 -- a look must never sink the read
        return ""
    m = _OFFICE_BANNER.search(txt or "")
    return m.group(1) if m else ""


# The page looked at when the one in front has no Office ID: the Weekly
# Calendar, whose header the Daily Focus post already reads the office off
# (daily_focus_post/schedule.py). NOT the Retention Report -- a big office's
# takes a minute to load.
CHECK_PAGE = 105


def _confirm_office(app) -> str:
    """office_shown, off CHECK_PAGE when the page in front has no header."""
    shown = office_shown(app)
    if shown:
        return shown
    try:
        app.goto_page(CHECK_PAGE)
    except Exception:  # noqa: BLE001
        return ""
    return office_shown(app)


def on_office(app, office: str, read):
    """read(owner), with ApplicantStream confirmed on `office` BEFORE and AFTER.

    WHY (2026-12-11). The AppStream office is ONE per login, shared by every
    job on the Lucy that has the session open: choosing an office in one job
    chooses it for all of them. At 7 PM on 12/10 another job switched it
    while this one was on Vincent Dodson's 24290. The adds read 0 second
    rounds, and the audit read ANOTHER office's weeks -- nobody offered, none
    of his people booked or started -- so 23 of his 46 looked "not hired" and
    only the brake kept them on the phone. At 11 AM the same weeks read 21
    offered, and 10 of those 23 as new starts. The Daily Focus post was hit
    the same way on 12/7 (daily_focus_post/schedule.py, OFFICE_TRIES).

    A read that starts or ends on another office is thrown away and done
    again; after OFFICE_TRIES it RAISES, so the audit skips the owner and the
    adds log the office as failed -- another office's people are never filed
    under this one. A page with no Office ID either side cannot be checked:
    that is said, and the read stands, as it always did."""
    office = str(office)
    seen: List[str] = []
    for attempt in range(1, OFFICE_TRIES + 1):
        owner = app.select_office(office)
        before = _confirm_office(app)
        if before and before != office:
            seen.append(before)
            _log("  ~ [%s] ApplicantStream is on office %s -- another job on "
                 "this Lucy switched it; selecting %s again (%d/%d)"
                 % (office, before, office, attempt, OFFICE_TRIES))
            continue
        out = read(owner)
        after = _confirm_office(app)
        if after and after != office:
            seen.append(after)
            _log("  ~ [%s] the office changed to %s while it was being read -- "
                 "another job on this Lucy switched it; reading it again (%d/%d)"
                 % (office, after, attempt, OFFICE_TRIES))
            continue
        if not before and not after:
            _log("  ~ [%s] no Office ID on the page -- the office could not be "
                 "confirmed" % office)
        return out
    raise WrongOffice(
        "office %s: ApplicantStream kept showing another office (%s) -- another "
        "job on this Lucy is switching it; not read, so nothing is decided "
        "from it" % (office, ", ".join(sorted(set(seen)))))


# ------------------------------------------------------------ AppStream --

def read_lists(app, office: str, labels, days: List[dt.date]) -> List[Tuple[str, dt.date, dict]]:
    """[(label, day, applicant)] off ONE Retention Details load for `office`,
    confirmed to be that office (on_office)."""
    from automations.linkedin_2nd_round_contacts.run import (_READ_TABLE, _count,
                                                              date_header, to_applicants)
    # `days` may be ONE list for every label, or {label: days} when a label
    # needs its own window -- the BOB mark is filed under the START date, so it
    # is the one metric that has to be read into the future.
    per_label = days if isinstance(days, dict) else {lab: days for lab in labels}

    def _read(owner):
        _log("  [%s] %s" % (office, owner))
        app.open_retention_details()
        hrefs = [(label, d, app.detail_href(label, date_header(d)))
                 for label in labels for d in per_label.get(label, [])]
        out: List[Tuple[str, dt.date, dict]] = []
        for label, d, href in hrefs:
            if not _count(href):
                continue
            app._goto_detail(href)
            t = app.page.evaluate(_READ_TABLE)
            people = to_applicants(t["header"], t["rows"])
            _log("    %s %s: %d" % (label, date_header(d), len(people)))
            out.extend((label, d, p) for p in people)
        return out

    return on_office(app, office, _read)


def read_weeks(app, office: str, labels, weeks: List[dt.date],
               today: Optional[dt.date] = None):
    """[(label, day, applicant)] for whole WEEKS, via office_admin.retention.

    WHY NOT THE DAY COLUMNS. `detail_href` reads a date column off the
    report as drawn, and the report draws ONE WEEK: its week box is
    readonly and its URL parameters are ignored. So asking for 35 days of
    columns silently found only the handful on screen -- probed 2026-11-22
    on Raf's own office, 11/21 and 11/22 had links and every earlier day
    had none. On a Sunday that is two weekend days, both zero, and the
    audit concluded nobody in the fleet had been marked anything.

    WHY THIS IS A LOOP AND NOT A READER. `retention.read_week` already
    opens the report, finds the row by label, retargets the week and parses
    the people, and it takes the row label as an argument -- which is the
    whole of what this needs. The first version of this function walked the
    pages itself and was a second copy of that, which is how two readers of
    one report drift until they disagree about what the page says. Megan
    spotted it: "I feel like we're building something that's already been
    built out."

    DATED AT THE WEEK'S END, capped at today. A week range cannot say which
    day inside it, and every rule reading these dates measures an AGE -- 21
    days to badge, 21 to show. The earliest day would overstate every age
    and remove people early; the latest understates it, so the only mistake
    left is waiting too long, which is the mistake this job should make.
    """
    from automations.office_admin import retention as RET

    today = today or dt.date.today()

    def _read(owner):
        _log("  [%s] %s" % (office, owner))
        # ONE load of the report per office, not one per (row, week): 5 rows
        # x 6 weeks re-opened the report 30 times an office and the audit was
        # killed at its timeout 11/23-11/25 having read 3 of 9 offices.
        return RET.read_weeks(app, office, labels, weeks, log=lambda *a: None)

    # Confirmed to be `office` before and after (on_office): on 12/10 this
    # read another office's weeks under Vincent Dodson's 24290.
    got = on_office(app, office, _read)
    out: List[Tuple[str, dt.date, dict]] = []
    for label in labels:
        if got.get(label) is None:
            _log("    %s: no such row on the report" % label)
            continue
        for week_start in weeks:
            people = got[label].get(week_start) or []
            if not people:
                continue
            when = min(week_start + dt.timedelta(days=6), today)
            _log("    %s week of %s: %d" % (label, week_start, len(people)))
            out.extend((label, when, p) for p in people)
    return out


def interview_week(today: dt.date) -> List[dt.date]:
    """Sunday..Saturday around `today`: every day column the report draws."""
    sunday = today - dt.timedelta(days=(today.weekday() + 1) % 7)
    return [sunday + dt.timedelta(days=i) for i in range(7)]


def interview_days(app, offices: List[str], today: dt.date) -> Dict[str, dt.date]:
    """{key: the day of their second round}, for this week's interviews.

    "Second Interviews Booked" lists people on the day they were BOOKED;
    "Total Second Interviews" on the day of the INTERVIEW. Somebody on two
    days was moved, so the latest counts. A failed read RAISES."""
    out: Dict[str, dt.date] = {}
    for office in offices:
        for _label, d, a in read_lists(app, office, (C.LABEL_HELD,),
                                       interview_week(today)):
            k = S.key_for(a)
            if k not in out or d > out[k]:
                out[k] = d
    return out


def confirm_days(app, owner: R.Owner, entries: Dict[str, dict],
                 facts: Dict[str, dict], today: dt.date) -> bool:
    """Put the real interview day on each tracked person, and flag in `facts`
    whoever's day is still not known, so no rule judges them on the day they
    were booked (Eve, 2026-12-26). False when the list could not be read:
    the evening rule then removes nobody it has no day for."""
    ok, days = True, {}
    try:
        days = interview_days(app, owner.offices, today)
        _log("  %s: %d interview day(s) read for this week" % (owner.owner, len(days)))
    except Exception as e:  # noqa: BLE001
        ok = False
        _log("  %s: interview days not read (%s) -- nobody is removed tonight "
             "on the day they were only booked" % (owner.owner, type(e).__name__))
    for k, f in facts.items():
        e = entries.get(k) or {}
        if e.get("status") != S.TRACKED:
            continue
        if k in days:
            e["interview"] = e["second_round"] = days[k].isoformat()
        # Read again every pass: with the list unread, a day saved earlier may
        # have moved since.
        if not e.get("interview") or not ok:
            f["interview_unknown"] = True
    return ok


def read_offices(app, offices: List[str], labels, days: List[dt.date]):
    """(found, errors) across an owner's offices. For the ADDS only: one office
    this login cannot open must not stop the numbers from the other one."""
    from automations.applicant_tracker.applicantstream import OfficeNotAvailable
    found: List[Tuple[str, dt.date, dict]] = []
    errors: List[str] = []
    for office in offices:
        try:
            found.extend(read_lists(app, office, labels, days))
        except OfficeNotAvailable as e:
            _log("  ApplicantStream office %s not available (%s)" % (office, e))
            errors.append("office %s not available" % office)
        except Exception as e:  # noqa: BLE001 -- one office never sinks the other
            _log("  ApplicantStream office %s read failed (%s: %s)" % (office, type(e).__name__, str(e)[:160]))
            errors.append("office %s %s" % (office, type(e).__name__))
    return found, errors


def plan_adds(found: List[Tuple[str, dt.date, dict]], phones: Dict[str, str],
              emails: Dict[str, str]) -> List[dict]:
    """plan() rows with the EARLIEST day a person appeared attached."""
    from automations.applicant_contacts import contacts as AC
    found = sorted(found, key=lambda x: x[1])
    first_day: Dict[str, dt.date] = {}
    applicants = []
    for _label, d, a in found:
        k = S.key_for(a)
        if k in first_day:
            continue
        first_day[k] = d
        applicants.append(a)
    # The interview day wins over the day they were booked; found is sorted,
    # so somebody who was moved ends on the latest one.
    for label, d, a in found:
        if label == C.LABEL_HELD:
            first_day[S.key_for(a)] = d
    held: Dict[str, dt.date] = {}
    for label, d, a in found:
        if label == C.LABEL_HELD:
            held[S.key_for(a)] = d
    rows = AC.plan(applicants, phones, emails)
    for r in rows:
        r["day"] = first_day.get(S.key_for(r["applicant"]))
        r["interview"] = held.get(S.key_for(r["applicant"]))
    return rows


def new_interview(prior: dict, interview: Optional[dt.date], today: dt.date) -> bool:
    """Was somebody taken out BEFORE an interview that is still to come (or is
    today)? Then the removal was about something else -- the day they were
    booked, or an earlier second round -- and they go back on the phone (Eve,
    2026-12-28: 42 people that week were left out this way)."""
    if not interview or interview < today:
        return False
    try:
        return dt.date.fromisoformat(prior.get("removed") or "") < interview
    except ValueError:
        return False


# ----------------------------------------------------------------- pass --

def lookback_found(app, offices: List[str], today: dt.date):
    """[(label, day, applicant)] for the last ADD_LOOKBACK_DAYS, marks that
    say somebody was brought on (C.LOOKBACK_LABELS), by whole weeks -- the
    same reader the audit uses. A failure only loses the look-back: it is
    logged and the ordinary adds still run."""
    from automations.shared.onboarding_week import week_start_of

    weeks, w = [], week_start_of(today - dt.timedelta(days=C.ADD_LOOKBACK_DAYS))
    while w <= today:
        weeks.append(w)
        w += dt.timedelta(days=7)
    out: List[Tuple[str, dt.date, dict]] = []
    for office in offices:
        try:
            out.extend(read_weeks(app, office, C.LOOKBACK_LABELS, weeks, today))
        except Exception as e:  # noqa: BLE001
            _log("  look-back: office %s read failed (%s) -- this week's adds still run"
                 % (office, type(e).__name__))
    return out


def lookback_keepers(back: List[Tuple[str, dt.date, dict]], today: dt.date):
    """The look-back rows of the people whom the
    standing rules would NOT take straight out again -- adding somebody at 6am
    for the audit to delete is noise on the owner's phone."""
    slot = {C.LABEL_BOB: "bob", C.LABEL_NS_SCHED: "ns_sched", C.LABEL_NS_SHOWED: "ns_showed"}
    facts: Dict[str, dict] = {}
    first: Dict[str, dt.date] = {}
    for label, d, a in back:
        k = S.key_for(a)
        f = facts.setdefault(k, {})
        if label in slot and (f.get(slot[label]) is None or d < f[slot[label]]):
            f[slot[label]] = d
        if k not in first or d < first[k]:
            first[k] = d
    keep = set()
    for k, f in facts.items():
        verdict, _ = rules.decide({"status": S.TRACKED, "second_round": first[k].isoformat()},
                                  f, today)
        if verdict != rules.DELETE:
            keep.add(k)
    return [(lab, d, a) for lab, d, a in back if S.key_for(a) in keep]


def run_pass(owners: List[R.Owner], days: List[dt.date], *, write: bool,
             ws=None, lookback: bool = False, today: Optional[dt.date] = None) -> int:
    from automations.applicant_tracker.applicantstream import session
    today = today or dt.date.today()
    st = S.load()
    failed = 0
    with session() as app:
        for o in owners:
            if not K.has_token(o.account):
                msg = "no Contacts token for %s (%s) -- authorize it once on this machine" % (o.account, K.token_file(o.account))
                _log("  %s: %s" % (o.owner, msg))
                if ws is not None and write:
                    R.stamp(ws, o, "SKIPPED: " + msg)
                continue
            # The interviews still to come this week too, so a new card
            # carries the day of the interview and not the day it was booked.
            ahead = [d for d in interview_week(today) if d > max(days)] \
                if today in days else []
            found, errors = read_offices(app, o.offices, C.ADD_LABELS,
                                         {C.LABEL_BOOKED: days,
                                          C.LABEL_HELD: list(days) + ahead})
            failed += len(errors)
            if lookback:
                back = lookback_keepers(lookback_found(app, o.offices, today), today)
                _log("  look-back %d days: %d row(s) with BOB / a start" % (C.ADD_LOOKBACK_DAYS, len(back)))
                found = found + back
            if len(errors) == len(o.offices):      # nothing was read at all
                if ws is not None and write:
                    R.stamp(ws, o, "FAILED: " + "; ".join(errors))
                continue
            try:
                svc = K.service(o.account)
                phones, emails = K.existing_index(svc)
                group = K.ensure_group(svc, C.GROUP) if write else None
            except Exception as e:  # noqa: BLE001
                _log("  %s: Google Contacts (%s) failed: %s: %s" % (o.owner, o.account, type(e).__name__, str(e)[:160]))
                failed += 1
                if ws is not None and write:
                    R.stamp(ws, o, "FAILED: contacts %s" % type(e).__name__)
                continue
            rows = plan_adds(found, phones, emails)
            added = exists = skipped = removed = 0
            # THE MEMORY, FROM THE ACCOUNT IF THIS MACHINE HAS NONE. The
            # state file is local, so a box that has never run this job
            # starts blank -- and blank means the REMOVED check below sees
            # nobody, so everyone the audit has ever taken out goes straight
            # back on the owner's phone. The cards carry their own note, so
            # the slice is read back off the account rather than off whoever
            # happened to run it last (2026-11-22, moving this step onto the
            # office's own machine).
            if o.account not in st:
                try:
                    got = S.rebuild(svc)
                except Exception as e:                      # noqa: BLE001
                    # Better to add a duplicate than to drop the pass: say so
                    # loudly, because this is the one path that can double a
                    # contact list.
                    _log("  %s: could not read this account's own cards (%s) "
                         "-- running with no memory, duplicates possible"
                         % (o.owner, type(e).__name__))
                else:
                    if got:
                        _log("  %s: no local record -- rebuilt %d card(s) off "
                             "the account itself" % (o.owner, len(got)))
                        st[o.account] = got
                        S.save(st)
            acct = st.setdefault(o.account, {})
            for r in rows:
                a = r["applicant"]
                name = " ".join(x for x in (a.get("first_name"), a.get("last_name")) if x)
                # A REMOVAL STAYS A REMOVAL. plan() only dedupes against the
                # live contacts, so the moment the audit takes somebody out
                # they look brand new to this pass and the next run puts them
                # straight back -- out at 7pm, in at 6am, every day until the
                # week rolls past. The state is the memory of that decision.
                # Only the audit puts one back, when the missing mark shows up
                # (rules.restore) -- or when they have an interview still to
                # come that is later than the removal (new_interview).
                prior = acct.get(S.key_for(a))
                returning = bool(prior) and prior.get("status") == S.REMOVED \
                    and new_interview(prior, r.get("interview"), today)
                if returning:
                    _log("    %s: taken out %s, but has a second round on %s -- goes back"
                         % (name, prior.get("removed", "?"), r["interview"]))
                if prior and prior.get("status") == S.REMOVED and not returning:
                    removed += 1
                    _log("    skip %s: taken out %s (%s)" % (
                        name, prior.get("removed", "?"), prior.get("reason", "")))
                    continue
                if r["status"] == "exists":
                    exists += 1
                    continue
                if r["status"] == "skip":
                    skipped += 1
                    _log("    skip %s: %s" % (name, r["why"]))
                    continue
                day = r["day"] or dt.date.today()
                display = K.display_name(a, day)
                if not write:
                    _log("    would add %s  (%s / %s)" % (display, a.get("phone", ""), a.get("email", "")))
                    added += 1
                    continue
                try:
                    rn = K.create(svc, group, a, display=display, note=K.note_for(o.owner, o.office, day))
                except Exception as e:  # noqa: BLE001
                    _log("    FAILED %s: %s" % (display, str(e)[:160]))
                    failed += 1
                    continue
                acct[S.key_for(a)] = S.entry(a, resource_name=rn, owner=o.owner, office=o.office,
                                             second_round=day, display=display)
                S.save(st)
                added += 1
                _log("    + %s" % display)
            res = "%d added, %d already there, %d skipped, %d left out (%d second-round rows read)%s%s" % (
                added, exists, skipped, removed, len(found), "" if write else " [DRY RUN]",
                "".join(" -- FAILED: %s" % e for e in errors))
            _log("  %s: %s" % (o.owner, res))
            if ws is not None and write:
                R.stamp(ws, o, res)
    return failed


# ---------------------------------------------------------------- audit --

def from_old_office(owner: R.Owner, entries: Dict[str, dict]) -> set:
    """Tracked contacts added from an office that is no longer on the owner's
    row. Their office is gone (Omar's 24153, closed 2026-11-04), so the audit
    cannot see what happened to them: they are KEPT for good, never removed on
    missing data (Eve 2026-11-05)."""
    return {k for k, e in entries.items()
            if e.get("status") == S.TRACKED and e.get("office")
            and e.get("office") not in owner.offices}


def gather_facts(app, offices: List[str], keys: set, today: dt.date) -> Dict[str, dict]:
    """{key: {offered, bob, ns_sched, ns_showed}} for the tracked people, across
    every office. A read that fails RAISES: the audit then skips this owner,
    because a person whose office went unread would look not hired and get
    deleted."""
    # BY WHOLE WEEKS, because the report renders one week at a time and
    # ignores any attempt to move it -- see read_weeks. The lookback is the
    # same span, asked for in the unit the page will actually answer.
    from automations.shared.onboarding_week import week_start_of

    first = week_start_of(today - dt.timedelta(days=C.AUDIT_LOOKBACK_DAYS))
    weeks = []
    w = first
    while w <= today:
        weeks.append(w)
        w += dt.timedelta(days=7)
    found: List[Tuple[str, dt.date, dict]] = []
    for office in offices:
        found.extend(read_weeks(app, office, C.AUDIT_LABELS, weeks, today))
    facts: Dict[str, dict] = {k: {} for k in keys}
    slot = {C.LABEL_OFFERED: "offered", C.LABEL_BOB: "bob", C.LABEL_NS_SCHED: "ns_sched",
            C.LABEL_NS_SHOWED: "ns_showed", C.LABEL_SHOWED: "showed"}
    # Which labels came back with ANYBODY on them, across every office and day
    # of this read -- whether or not the person is one we track. An empty
    # keeper list is the difference between "nobody was BOB'd" and "we did not
    # manage to read who was", and those must never look the same: the second
    # one would take every contact out at once.
    seen = {label for label, _d, _a in found}
    for label, d, a in found:
        k = S.key_for(a)
        if k not in facts:
            continue
        f = slot.get(label)
        if f and (facts[k].get(f) is None or d < facts[k][f]):
            facts[k][f] = d
    return facts, seen


def standing_removals(entries: Dict[str, dict], facts: Dict[str, dict],
                      progress: Dict[str, Optional[int]], today: dt.date, *,
                      evening: bool) -> Tuple[int, int]:
    """(people the STANDING rules would remove, tracked people audited) for
    one account -- the brake's two numbers. The evening BOB rule's removals
    are left out on purpose: see rules.BRAKE_SHARE."""
    removing = tracked = 0
    for k, f in facts.items():
        e = entries.get(k) or {}
        if e.get("status") != S.TRACKED:
            continue
        tracked += 1
        name = " ".join(x for x in (e.get("first_name"), e.get("last_name")) if x)
        f = dict(f, progress=progress.get(name))
        verdict, _why = rules.decide(e, f, today, evening=evening)
        if verdict != rules.DELETE:
            continue
        if evening and rules.evening_removal(e, f, today):
            continue
        removing += 1
    return removing, tracked


# --release-brake's two extra locks (Eve 2026-12-07). A second round newer
# than this is left to the normal nightly cleanup: a hire that recent may not
# be in OwnerVille yet. And anyone on a recent OBCL is a new start whatever
# ApplicantStream or OwnerVille say -- on 12/7 digi_docs had 72 OBCL people
# NOT added to OwnerVille (no Campaign picked), invisible to the first check.
RELEASE_MIN_DAYS = 14
RELEASE_OBCL_PAST_DAYS = 60
RELEASE_OBCL_AHEAD_DAYS = 14


def _obcl_keys(today: dt.date) -> set:
    """Phones, emails and 'first last' names off every D2D OBCL tab dated
    from RELEASE_OBCL_PAST_DAYS ago to RELEASE_OBCL_AHEAD_DAYS ahead.
    Raises when the OBCL can't be read -- the caller must not release then."""
    from automations.recruiting_report.fill import open_by_key
    from automations.shared import obcl_tabs
    from automations.shared.workbooks import ALL_IN_ONE_RAF
    from automations.reception_contacts_backfill import run as BF
    ss = open_by_key(ALL_IN_ONE_RAF)
    lo = today - dt.timedelta(days=RELEASE_OBCL_PAST_DAYS)
    hi = today + dt.timedelta(days=RELEASE_OBCL_AHEAD_DAYS)
    tabs = [t for d, t in obcl_tabs.dated([w.title for w in ss.worksheets()], today)
            if lo <= d <= hi]
    if not tabs:
        raise RuntimeError("no D2D OBCL tab in range")
    res = ss.values_batch_get(["'%s'" % t.replace("'", "''") for t in tabs])
    keys: set = set()
    for t, vr in zip(tabs, res.get("valueRanges", [])):
        for p in BF.obcl_rows(vr.get("values", []), t):
            if p["phone"]:
                keys.add("p:" + p["phone"])
            if p["email"]:
                keys.add("e:" + p["email"])
            nm = " ".join((p["first"] + " " + p["last"]).lower().split())
            if nm:
                keys.add("n:" + nm)
    _log("  OBCL check: %d tab(s) read (%s .. %s)" % (len(tabs), tabs[-1], tabs[0]))
    return keys


def _on_obcl(e: dict, keys: set) -> bool:
    ph = "".join(c for c in str(e.get("phone") or "") if c.isdigit())[-10:]
    em = str(e.get("email") or "").strip().lower()
    nm = " ".join(("%s %s" % (e.get("first_name") or "", e.get("last_name") or "")).lower().split())
    return bool((ph and "p:" + ph in keys) or (em and "e:" + em in keys)
                or (nm and "n:" + nm in keys))


def set_release_min_days(n: int) -> int:
    """--release-min-days: never under the nightly rule's own age."""
    global RELEASE_MIN_DAYS
    RELEASE_MIN_DAYS = max(int(n), C.NOT_HIRED_DAYS)
    return RELEASE_MIN_DAYS


def _too_recent(e: dict, today: dt.date) -> bool:
    try:
        sr = dt.date.fromisoformat(str(e.get("second_round") or ""))
    except ValueError:
        return True
    return (today - sr).days < RELEASE_MIN_DAYS


def run_audit(owners: List[R.Owner], *, write: bool, ownerville: bool = True,
              evening: bool = False, restore_only: bool = False,
              release_brake: bool = False,
              ws=None, today: Optional[dt.date] = None) -> int:
    from automations.applicant_tracker.applicantstream import session
    today = today or dt.date.today()
    st = S.load()
    by_account = {o.account: o for o in owners}
    # THE AUDIT ONLY SEES WHAT THE STATE HOLDS, so on a machine that has
    # never run this job it sees nothing and audits nobody -- every card
    # already on the owner's phone would sit there for ever. The cards carry
    # their own note, so an account with no slice is read back off the
    # account before the loop below, not instead of it (2026-11-22, moving
    # this step onto the office's own machine).
    filled = False
    for o in owners:
        if o.account in st or not K.has_token(o.account):
            continue
        try:
            got = S.rebuild(K.service(o.account))
        except Exception as e:                              # noqa: BLE001
            _log("  %s: could not read this account's own cards (%s) -- "
                 "nothing of theirs is audited this pass"
                 % (o.owner, type(e).__name__))
            continue
        if got:
            _log("  %s: no local record -- rebuilt %d card(s) off the "
                 "account itself" % (o.owner, len(got)))
            st[o.account] = got
            filled = True
    if filled and write:
        S.save(st)
    failed = 0
    # 1. ApplicantStream facts, one session for every office
    facts_all: Dict[str, Dict[str, dict]] = {}
    seen_all: Dict[str, set] = {}
    later: List[tuple] = []           # (account, owner, offices, keys) — WrongOffice
    with session() as app:
        for account, entries in list(st.items()):
            o = by_account.get(account)
            if not o:
                continue
            old = from_old_office(o, entries)
            for k in sorted(old):
                e = entries[k]
                _log("    %s %s: added from office %s, no longer on the row -- kept for good" % (
                    "keep" if write else "would keep", e.get("display", k), e.get("office")))
                if write:
                    e["status"] = S.KEPT
                    e["kept"] = today.isoformat()
                    e["reason"] = "office %s left the roster row" % e.get("office")
            if old and write:
                S.save(st)
            keys = {k for k, e in entries.items() if e.get("status") == S.TRACKED} - old
            # The way back. Somebody taken out is no longer TRACKED, so
            # without this their late mark is never read and they can never
            # come back (Megan 2026-11-17 for the 7pm rule; Eve 2026-11-19 for
            # every rule).
            keys |= {k for k, e in entries.items()
                     if rules.restorable(e, today)} - old
            if not keys:
                continue
            try:
                facts_all[account], seen_all[account] = gather_facts(
                    app, o.offices, keys, today)
                if not confirm_days(app, o, entries, facts_all[account], today):
                    failed += 1
            except WrongOffice:
                _log("  %s: another job kept switching the office -- trying "
                     "this owner again at the end" % o.owner)
                later.append((account, o.owner, o.offices, keys))
            except Exception as e:  # noqa: BLE001
                _log("  %s: ApplicantStream read failed (%s) -- audit skipped for this owner" % (o.owner, type(e).__name__))
                failed += 1
        if later:
            _log("  waiting %ds for the other job to let go of the office, then "
                 "%d owner(s) again" % (WRONG_OFFICE_WAIT_S, len(later)))
            time.sleep(WRONG_OFFICE_WAIT_S)
        for account, owner, offices, keys in later:
            try:
                facts_all[account], seen_all[account] = gather_facts(
                    app, offices, keys, today)
                if not confirm_days(app, by_account[account], st[account],
                                    facts_all[account], today):
                    failed += 1
                _log("  %s: read fine on the second try" % owner)
            except Exception as e:  # noqa: BLE001
                _log("  %s: ApplicantStream read failed (%s) -- audit skipped for this owner" % (owner, type(e).__name__))
                failed += 1
    # 2. OwnerVille progress, only for the people who showed up to a start
    progress: Dict[str, Optional[int]] = {}
    ov_errors: set = set()
    want: Dict[str, list] = collections.defaultdict(list)
    controls: Dict[str, set] = collections.defaultdict(set)
    for account, facts in facts_all.items():
        o = by_account[account]
        for k, f in facts.items():
            if f.get("ns_showed"):
                e = st[account][k]
                nm = " ".join(x for x in (e.get("first_name"), e.get("last_name")) if x)
                want[o.ov_campaign].append(nm)
                controls[account].add(nm)
    # RELEASING THE BRAKE, ONCE, BY HAND (Eve 2026-12-07). The 11/30 put-back
    # returned people the 7-day rule rightly wanted off, and from 12/1 the
    # brake counted that backlog as "a bad read" every night: Omar, Vincent,
    # Algemar and then Hasan held for good, the evening pass failing each time.
    # --release-brake lets a held owner's removals through -- but only for
    # people OwnerVille has been ASKED about and does not know. Anyone it does
    # know (any Progress %) was hired whatever ApplicantStream says, and stays.
    released: Dict[str, str] = {}
    inside: Dict[str, tuple] = {}         # owner -> (campaign, names), impersonated
    obcl_keys: set = set()
    if release_brake:
        try:
            obcl_keys = _obcl_keys(today)
        except Exception as e:  # noqa: BLE001
            _log("  OBCL unreadable (%s: %s) -- brake NOT released for anyone"
                 % (type(e).__name__, str(e)[:120]))
            release_brake = False
    if release_brake:
        for account, facts in facts_all.items():
            o = by_account[account]
            if rules.removals_held(o.owner) or not seen_all.get(account):
                continue
            ev = evening and C.EVENING_KEEPER in seen_all.get(account, set())
            brake = rules.removal_brake(*standing_removals(
                st[account], facts, {}, today, evening=ev))
            if not brake:
                continue
            released[account] = brake
            # LOOKED UP INSIDE THEIR OWN OFFICE (Eve 2026-12-07). The session's
            # home office holds almost none of Omar's, Vincent's or Hasan's
            # people -- the 12/7 probe found 0 of 9 of their starters on any of
            # its campaigns -- so a released owner is searched after "View" on
            # Office Access (impersonation), controls included. Anyone not
            # found there is asked again at home (2026-12-13: Algemar's people
            # are onboarded under the home office) -- ownerville._home_second_look.
            mine = inside.setdefault(o.owner, (o.ov_campaign, []))[1]
            mine.extend(sorted(controls[account]))
            for k, f in facts.items():
                e = st[account][k]
                if e.get("status") != S.TRACKED:
                    continue
                if _too_recent(e, today) or _on_obcl(e, obcl_keys):
                    continue
                if rules.decide(e, dict(f, progress=None), today, evening=ev)[0] == rules.DELETE:
                    mine.append(
                        " ".join(x for x in (e.get("first_name"), e.get("last_name")) if x))
        moved = set()
        for account in released:
            moved |= controls[account]
        for c in list(want):
            want[c] = [n for n in dict.fromkeys(want[c]) if n not in moved]
        for owner, (camp, names) in list(inside.items()):
            inside[owner] = (camp, list(dict.fromkeys(names)))
    if (any(want.values()) or inside) and ownerville:
        from automations.second_round_contacts import ownerville as OV
        try:
            progress = OV.progress_many(dict(want), log=_log, errors=ov_errors,
                                        inside=inside or None)
        except Exception as e:  # noqa: BLE001
            _log("  OwnerVille unavailable (%s) -- badging rule waits" % type(e).__name__)
    # 3. decide + apply
    for account, facts in facts_all.items():
        o = by_account[account]
        # One owner's Google answering slowly is that owner's miss, not the
        # pass's: 12/4 7 PM a socket.timeout here ended the whole evening
        # cleanup for every office. One retry, then skip them -- their cards
        # are untouched and the next pass reads them again.
        svc = group = None
        if write:
            for attempt in (1, 2):
                try:
                    svc = K.service(o.account)
                    group = K.ensure_group(svc, C.GROUP)
                    break
                except Exception as e:                      # noqa: BLE001
                    svc = group = None
                    if attempt == 2:
                        _log("  %s: Google Contacts didn't answer (%s) -- nothing of "
                             "theirs changed this pass" % (o.owner, type(e).__name__))
                    else:
                        time.sleep(10)
            if group is None:
                failed += 1
                continue
        # THE KEEPER HAS TO HAVE BEEN READ. The evening rule removes everybody
        # who is not marked BOB, so a read that returned no BOB rows at all
        # does not mean "nobody was brought on board" -- it means we could not
        # tell, and acting on it would empty the whole group in one pass. A
        # blank is only an answer when the data proves it is one.
        held_why = rules.removals_held(o.owner)
        if held_why:
            _log("  %s: removals HELD for this office -- %s" % (o.owner, held_why))
        keeper_read = C.EVENING_KEEPER in seen_all.get(account, set())
        if evening and not keeper_read:
            # Says what it DOES (2026-12-01): only tonight's BOB rule is off.
            # This line used to say nobody was being removed, while the 7-day
            # rules below went on removing -- 27 of Algemar's on 11/30.
            _log("  %s: tonight's BOB rule is OFF for this owner -- '%s' came "
                 "back empty for every office and day read, so a missing mark "
                 "cannot be told apart from a missing read"
                 % (o.owner, C.EVENING_KEEPER))
            # Not a failure when this office's removals are HELD on purpose
            # (2026-12-15): nobody of theirs is removed tonight anyway, so a
            # blank BOB read costs nothing -- and counting it turned the card
            # red every night (Kareem, held by Megan 12/14) with nothing wrong.
            # Once the hold lifts this counts again, which is when it matters.
            if not held_why:
                failed += 1
        # AND THE SAME RULE FOR THE DAYTIME PASS (2026-11-22). The guard
        # above was written for the evening keeper and never covered the
        # read as a whole, so a pass that found NOBODY on ANY list -- not
        # one BOB, not one offer, not one scheduled start, across every
        # office and 35 days back -- still ran the 7-day "not hired / left
        # as a message" rule against facts that were empty because nothing
        # was read, and deleted every tracked person older than a week.
        #
        # Measured that day on Raf's own office, which certainly marks BOB:
        # "lists with anybody on them: NONE". His list carried 155 removals
        # and Cyrus's 91, almost all of them that rule, bunched on a few
        # days -- 57 on 11/19, 53 on 11/20. That is the shape of a blank
        # read, not of a fortnight of candidates saying no.
        #
        # A blank is only an answer when the data proves it is one.
        if not seen_all.get(account):
            _log("  %s: NOT AUDITING -- the read came back with nobody on "
                 "ANY list, for any office or day. A missing mark and a "
                 "missing read look identical from here, and acting on it "
                 "empties the owner's phone." % o.owner)
            failed += 1
            continue
        # THE BRAKE, decided before anyone is touched (see rules.BRAKE_SHARE).
        # decide() is pure, so this is the same verdict the loop below would
        # reach -- counted first, so a bad read can't take half a phone with
        # it before anything notices.
        ov_checked = False
        if not held_why and account in released:
            # THE CONTROL: OwnerVille has to be able to SEE this office. People
            # ApplicantStream says showed up to a start must turn up there; if
            # not one of them does, every "not found" below means nothing.
            seen = [n for n in controls.get(account, ()) if progress.get(n) is not None]
            if not seen:
                _log("  %s: removals HELD -- brake NOT released: OwnerVille found "
                     "none of the %d people this office started, so a name it "
                     "can't find proves nothing" % (o.owner, len(controls.get(account, ()))))
                held_why = released[account]
                failed += 1
            else:
                _log("  %s: brake RELEASED by hand (%s). OwnerVille control: %d of "
                     "%d started people found. Anyone OwnerVille knows is kept."
                     % (o.owner, released[account], len(seen), len(controls[account])))
                ov_checked = True
        if not held_why and not ov_checked:
            standing, tracked = standing_removals(
                st[account], facts, progress, today,
                evening=evening and keeper_read)
            brake = rules.removal_brake(standing, tracked)
            if brake and rules.brake_released_once(o.owner, today, standing):
                _log("  %s: brake RELEASED for today by Eve (%s)" % (o.owner, brake))
                brake = ""
            if brake:
                _log("  %s: removals HELD this pass -- %s" % (o.owner, brake))
                held_why = brake
                failed += 1
        deleted = hired = waiting = restored = held = 0
        on_phone = None          # K.card_index, read once, only if somebody comes back

        for k, f in facts.items():
            e = st[account][k]
            name = " ".join(x for x in (e.get("first_name"), e.get("last_name")) if x)
            f = dict(f, progress=progress.get(name))
            # ALREADY OUT. Back in only if the mark its removal was missing
            # has since shown up -- rules.restore says which mark, per rule.
            if e.get("status") == S.REMOVED:
                back, why = rules.restore(e, f, today)
                if not back:
                    continue
                restored += 1
                _log("    %s %s: %s" % (
                    "put back" if write else "would put back",
                    e.get("display", name), why))
                if write:
                    # ALREADY BACK ON THE PHONE ANOTHER WAY (2026-11-28): adopt
                    # that card, never make a second one -- see K.card_index.
                    if on_phone is None:
                        try:
                            on_phone = K.card_index(svc)
                        except Exception as ex:  # noqa: BLE001
                            # Same call as run_pass: better a possible
                            # duplicate than a skipped put-back -- said loudly.
                            _log("    could not read %s's cards (%s) -- putting back "
                                 "without the duplicate check" % (o.owner, type(ex).__name__))
                            on_phone = {}
                    have = K.already_on_phone(on_phone, e)
                    # KEPT, not TRACKED: that card is not this job's (typed by
                    # hand, or the backfill's), so none of this job's removal
                    # rules may ever delete it.
                    if have:
                        _log("    %s is already on the phone (added another way) "
                             "-- kept, no second card" % e.get("display", name))
                        e["resourceName"] = have
                        e["status"] = S.KEPT
                        e["kept"] = today.isoformat()
                        e["restored"] = today.isoformat()
                        e["reason"] = why
                        e.pop("removed", None)
                        e.pop("removed_by", None)
                        e.pop("removed_rule", None)
                        continue
                    try:
                        rn = K.create(svc, group, e,
                                      display=e.get("display") or name,
                                      note=K.note_for(e.get("owner", o.owner),
                                                      e.get("office", ""),
                                                      dt.date.fromisoformat(e["second_round"])))
                        # A new card means a NEW resourceName; keeping the old
                        # one would point every later rule at a contact that
                        # no longer exists.
                        e["resourceName"] = rn
                        e["status"] = S.TRACKED
                        e["restored"] = today.isoformat()
                        e["reason"] = why
                        e.pop("removed", None)
                        e.pop("removed_by", None)
                        e.pop("removed_rule", None)
                    except Exception as ex:  # noqa: BLE001
                        _log("    FAILED putting %s back: %s" % (name, str(ex)[:160]))
                        failed += 1
                continue
            verdict, why = rules.decide(e, f, today,
                                        evening=evening and keeper_read)
            if verdict == rules.DELETE:
                deleted += 1
                # PUT PEOPLE BACK, TAKE NOBODY OFF (Megan, 2026-11-22: "run
                # the audit for the other five but don't remove anything
                # yet"). The read was broken for weeks and has been right
                # for an hour; the restores are provably safe because every
                # one of them is a mark we can now see, while a removal is
                # an absence -- and an absence is exactly what was wrong
                # before. So the half that gives people back runs, and the
                # half that takes them away waits for somebody to look.
                if restore_only:
                    _log("    HELD %s: %s" % (e.get("display", name), why))
                    continue
                # AND HELD FOR THIS OFFICE WHATEVER THE MODE (2026-11-23).
                # Every removal rule reads "ApplicantStream shows no BOB, no
                # offer, no start", which is only an answer where the office
                # marks its outcomes. rules.HOLD_REMOVALS names the ones where
                # that is in doubt and says why. Unlike --restore-only this
                # also binds the 7pm scheduled pass, which is the one that
                # would actually take the cards off.
                if held_why:
                    _log("    HELD %s: %s (office held: %s)"
                         % (e.get("display", name), why, held_why))
                    held += 1
                    continue
                if ov_checked:
                    if _too_recent(e, today):
                        _log("    KEEP %s: %s -- second round under %d days ago, "
                             "left to the normal nightly cleanup"
                             % (e.get("display", name), why, RELEASE_MIN_DAYS))
                        held += 1
                        continue
                    if _on_obcl(e, obcl_keys):
                        _log("    KEEP %s: %s -- but they are on the OBCL: new start, stays"
                             % (e.get("display", name), why))
                        held += 1
                        continue
                    if name not in progress or name in ov_errors:
                        _log("    KEEP %s: %s -- not checked in OwnerVille, so not removed"
                             % (e.get("display", name), why))
                        held += 1
                        continue
                    if progress[name] is not None:
                        _log("    KEEP %s: %s -- but OwnerVille has them (%d%%): hired, stays"
                             % (e.get("display", name), why, progress[name]))
                        held += 1
                        continue
                _log("    %s %s: %s" % ("remove" if write else "would remove", e.get("display", name), why))
                if write:
                    try:
                        # A 404 ON THE STORED ID IS NOT PROOF THEY ARE OFF
                        # THE PHONE. A card re-created since carries a new
                        # resourceName, and the old one is all the file has
                        # -- so "gone" gets written while the live card
                        # stays, and nothing looks at them again. Ask the
                        # account by the key everything else dedupes on
                        # before concluding anything (2026-11-22).
                        rn = e["resourceName"]
                        if K.still_exists(svc, rn):
                            K.delete(svc, rn)
                        else:
                            again = K.find_ours(svc, k)
                            if again:
                                _log("      (its card came back under a new "
                                     "id — removing that one)")
                                K.delete(svc, again)
                                e["resourceName"] = again
                        e["status"] = S.REMOVED
                        e["removed"] = today.isoformat()
                        e["reason"] = why
                        # Which rule did it, so the 7pm pass knows what it may
                        # undo. Only ever the evening one.
                        ev = evening and keeper_read and rules.evening_removal(e, f, today)
                        if ev:
                            e["removed_by"] = rules.EVENING
                        else:
                            e.pop("removed_by", None)
                        rule = rules.removal_rule(why, ev or None)
                        if rule:
                            e["removed_rule"] = rule
                    except Exception as ex:  # noqa: BLE001
                        _log("    FAILED removing %s: %s" % (name, str(ex)[:160]))
                        failed += 1
            elif verdict == rules.HIRED:
                hired += 1
                _log("    %s: %s" % (e.get("display", name), why))
                if write:
                    e["status"] = S.HIRED
                    e["hired"] = today.isoformat()
            else:
                waiting += 1
        if write:
            S.save(st)
        # `deleted` is incremented when the RULE says remove, before either
        # hold is applied, so the headline number has to take the held ones
        # back out. A summary that counts a person we deliberately kept as a
        # person we removed is how a held pass gets filed as a finished one.
        res = "audit: %d %s, %d put back, %d graduated (hired+badged), %d waiting%s%s" % (
            deleted - held, "held back from removal" if restore_only else "removed",
            restored, hired, waiting,
            (", %d held (this office's removals are on hold)" % held) if held else "",
            "" if write else " [DRY RUN]")
        _log("  %s: %s" % (o.owner, res))
        if ws is not None and write:
            R.stamp(ws, o, res)
    return failed


def unstick_removals(owners: List[R.Owner], *, write: bool) -> int:
    """People the file calls removed whose card is still on the account.

    THE ONES ALREADY STUCK. `still_exists` used to answer False for every
    error, not just a 404, so a rate-limited pass marked people REMOVED
    without deleting anything -- 22 of them on Raf's account on
    2026-11-22, every one a second round between 11/9 and 11/12, which is
    what one bad pass on the biggest account looks like. The fix stops new
    ones; it cannot clear these, because nothing looks at a removed person
    again.

    IT PUTS THEM BACK TO TRACKED RATHER THAN DELETING THEM. The audit's
    rules decide who comes off a phone, and they have had a fortnight of
    new facts since: somebody here may have been rehired, or shown up
    late. Deleting them from here would be this function overruling the
    rules on 22 real people. Tracked is the state they were in before the
    bad pass, so the next audit simply decides them again -- and now the
    delete either happens or says it failed.
    """
    st = S.load()
    found = 0
    for o in owners:
        if not K.has_token(o.account):
            _log("  %s: no Contacts token on this machine -- cannot check"
                 % o.owner)
            continue
        entries = st.get(o.account) or {}
        gone = {k: e for k, e in entries.items()
                if e.get("status") == S.REMOVED}
        if not gone:
            continue
        try:
            on_account = set(S.rebuild(K.service(o.account)))
        except Exception as e:                              # noqa: BLE001
            _log("  %s: Contacts read failed (%s) -- skipped"
                 % (o.owner, type(e).__name__))
            continue
        stuck = sorted(set(gone) & on_account)
        # NAMED AS THE ACCOUNT, NOT THE PERSON. "Cyrus Wade: 91 marked
        # removed" reads as Cyrus being removed -- Megan, 2026-11-22: "cy
        # shouldn't be removed. he started years ago and is now an ICD".
        # These are the APPLICANTS in that owner's reception account, and
        # the owner is whose phone the list is on.
        _log("  %s's reception list (%s): %d applicants marked removed, "
             "%d of them still on the account"
             % (o.owner, o.account, len(gone), len(stuck)))
        for k in stuck:
            e = entries[k]
            _log("    %s %s — removed %s (%s)"
                 % ("putting back" if write else "would put back",
                    e.get("display", k), e.get("removed", "?"),
                    e.get("reason", "")))
            if write:
                e["status"] = S.TRACKED
                for f in ("removed", "removed_by", "removed_rule", "reason"):
                    e.pop(f, None)
                e["unstuck"] = dt.date.today().isoformat()
        found += len(stuck)
        if stuck and write:
            S.save(st)
    if not write:
        _log("  [DRY RUN] nothing changed. --write puts them back to tracked, "
             "and the next audit decides them again.")
    return 0 if found == 0 else 0


_RULE_NAMES = {
    "not_hired": "no BOB, offer or start 7 days after the second round",
    "no_show": "new start never showed",
    "not_badged": "never fully badged",
}


# ------------------------------------------------------------- the doctor --
#
# ONE READ-ONLY COMMAND, THREE QUESTIONS. These went in one at a time on
# 2026-11-22 while chasing why the audit was deleting contacts nobody had
# decided to delete, and each answered the question the previous one raised:
# does the memory survive without the file, which rule took these people
# off, and does ApplicantStream agree. Left as three flags they are three
# things to remember and to maintain, for questions that are now answered.
#
# Kept because the next time this job looks wrong they are the first three
# things to ask, and asking them together is how the answers are read:
# "91 removed" means nothing until you know which rule, and the rule means
# nothing until you know whether the read found anything at all.
#
# Writes nothing anywhere: no contact, no state, no sheet, no Hub row.

def _rule_name(entry: dict) -> str:
    """Which rule removed them, in words, however old the entry is."""
    said = str(entry.get("reason", "") or "")
    if "not marked BOB by the end of the day" in said:
        return "not marked BOB by the end of that day (evening pass)"
    rule = rules.rule_of(entry)
    if rule in _RULE_NAMES:
        return _RULE_NAMES[rule]
    return said.split(":")[0].strip() or "?"


def check_rebuild(owners: List[R.Owner]) -> int:
    """READ-ONLY: does the account's own cards say what the file says?

    The whole case for moving this job onto the office's own computer is
    that the memory can be read back off the account, so a machine without
    the file is not a machine without the memory. That is a CLAIM until it
    is run where both exist -- Lucy 1, which has the file and the tokens --
    and the only answer that settles it is a diff.

    Writes nothing: no contact, no file, no sheet. It reads Contacts and
    prints.
    """
    st = S.load()
    worst = 0
    for o in owners:
        if not K.has_token(o.account):
            _log("  %s: no Contacts token on this machine -- cannot check"
                 % o.owner)
            continue
        have = st.get(o.account) or {}
        try:
            got = S.rebuild(K.service(o.account))
        except Exception as e:                              # noqa: BLE001
            _log("  %s: Contacts read failed: %s: %s"
                 % (o.owner, type(e).__name__, str(e)[:160]))
            worst = max(worst, 1)
            continue
        # WHAT SHOULD BE ON THE ACCOUNT, by status. Comparing against
        # TRACKED alone called every KEPT card "extra", and a KEPT card is
        # one we deliberately leave on the owner's phone -- somebody who
        # left, who Raf may rehire months down the road. Fifteen lines of
        # correct behaviour reported as findings is how a check stops being
        # read.
        live = {k for k, e in have.items() if e.get("status") == S.TRACKED}
        kept = {k for k, e in have.items() if e.get("status") == S.KEPT}
        gone = {k for k, e in have.items()
                if e.get("status") in (S.REMOVED, S.HIRED)}
        found = set(got)
        missed = sorted((live | kept) - found)
        extra = sorted(found - live - kept - gone)
        undead = sorted(found & gone)
        _log("  %s's reception list (%s): file has %d tracked + %d kept "
             "applicants, the account gives back %d"
             % (o.owner, o.account, len(live), len(kept), len(found)))
        for k in missed:
            e = have[k]
            _log("    NOT REBUILT  %s (%s) — on file, not readable off the "
                 "card" % (e.get("display", k), e.get("status", "?")))
        for k in extra:
            _log("    EXTRA        %s — on the account, nothing on file"
                 % got[k].get("display", k))
        for k in undead:
            e = have[k]
            # Not a rebuild fault: the file says this card was deleted and
            # it is still there, which is a removal that did not happen.
            _log("    STILL THERE  %s — file says %s on %s, card is still "
                 "on the account"
                 % (got[k].get("display", k), e.get("status"),
                    e.get("removed") or e.get("hired") or "?"))
        for k in sorted(live & found):
            was, now = have[k], got[k]
            for field in ("second_round", "office", "owner"):
                if str(was.get(field, "")) != str(now.get(field, "")):
                    _log("    DISAGREES    %s %s: file %r, card %r"
                         % (was.get("display", k), field,
                            was.get(field), now.get(field)))
                    worst = max(worst, 1)
        # EXTRA and STILL THERE are worth reading and are not rebuild
        # failures: one is a card nobody recorded, the other a removal that
        # did not happen. Only a card the file has and the rebuild cannot
        # give back says the memory does not survive the move.
        if missed:
            worst = max(worst, 1)
    return worst


def why_removed(owners: List[R.Owner]) -> int:
    """READ-ONLY: which rule took each account's people off the phone.

    Reads the local state file and nothing else -- no Contacts, no
    ApplicantStream. Asked because a count on its own cannot be judged:
    Cyrus's account showed 91 removed against 20 still tracked on
    2026-11-22, where Raf's was 177 against 143 and Hasan's 13 against 24.
    A ratio that far out is either a lot of second rounds that went nowhere
    or a rule firing on missing data, and those two want opposite actions.

    "not hired / left as a message" is the one to watch: it fires seven days
    after a second round when ApplicantStream shows no BOB, no offer and no
    scheduled start. An office that does not mark its outcomes looks exactly
    like an office whose candidates all said no.
    """
    import collections
    st = S.load()
    for o in owners:
        entries = st.get(o.account) or {}
        if not entries:
            _log("  %s: nothing on file on this machine" % o.owner)
            continue
        by_status = collections.Counter(e.get("status", "?")
                                        for e in entries.values())
        why = collections.Counter()
        when = collections.Counter()
        for e in entries.values():
            if e.get("status") != S.REMOVED:
                continue
            # BY RULE, NOT BY DATE. Splitting the reason on its first colon
            # broke the evening rule -- "second round 2026-11-18: not marked
            # BOB by the end of the day" -- into one bucket per date, so the
            # single commonest rule in the fleet read as a dozen small ones
            # and the summary said nothing (2026-11-22).
            why[_rule_name(e)] += 1
            when[str(e.get("removed", "?"))[:10]] += 1
        _log("  %s's reception list (%s): %s applicants"
             % (o.owner, o.account,
                ", ".join("%s %d" % (k, v)
                          for k, v in sorted(by_status.items()))))
        for r, n in why.most_common():
            _log("      %-56s %d" % (r, n))
        busiest = when.most_common(3)
        if busiest:
            _log("      busiest removal days: %s"
                 % ", ".join("%s (%d)" % (d, n) for d, n in busiest))
    return 0


def check_marks(owners: List[R.Owner], limit: int = 0) -> int:
    """READ-ONLY: what ApplicantStream says NOW about the people we removed.

    Every removal in the fleet comes down to one thing -- nobody marked BOB
    -- and that has two completely different causes. Either those people
    genuinely were not brought on board, or the office does not mark its
    outcomes and the rules are reading silence as "no". The counts cannot
    tell them apart; only ApplicantStream can.

    Measured 2026-11-22: Cyrus's list is 0 hired and 0 kept out of 111
    people, where every other account has at least one of each. That is the
    shape both causes make.

    Reads the same facts the audit reads (`gather_facts`) and writes
    nothing: no contact, no state, no sheet, no Hub row.
    """
    from automations.applicant_tracker.applicantstream import session

    st = S.load()
    today = dt.date.today()
    with session() as app:
        for o in owners:
            entries = st.get(o.account) or {}
            removed = {k: e for k, e in entries.items()
                       if e.get("status") == S.REMOVED}
            if not removed:
                _log("  %s's reception list: nothing removed" % o.owner)
                continue
            keys = set(list(removed)[:limit] if limit else removed)
            try:
                facts, seen = gather_facts(app, o.offices, keys, today)
            except Exception as e:                          # noqa: BLE001
                _log("  %s: ApplicantStream read failed (%s)"
                     % (o.owner, type(e).__name__))
                continue
            # WHICH LISTS CAME BACK WITH ANYBODY ON THEM -- the difference
            # between "nobody was marked" and "we did not read who was".
            # Without it this report cannot tell an office that does not
            # mark from a read of ours that finds nothing, and those two
            # want opposite actions (2026-11-22: Raf's 40 came back as
            # blank as Cyrus's 91, and Raf's office certainly marks).
            _log("      lists with anybody on them: %s"
                 % (", ".join(sorted(seen)) if seen else "NONE — the read "
                    "found nobody at all, on any list, for any day"))
            bob = [k for k in keys if (facts.get(k) or {}).get("bob")]
            offered = [k for k in keys
                       if (facts.get(k) or {}).get("offered") and k not in bob]
            sched = [k for k in keys
                     if (facts.get(k) or {}).get("ns_sched")
                     and k not in bob and k not in offered]
            blank = [k for k in keys
                     if k not in bob and k not in offered and k not in sched]
            _log("  %s's reception list (%s): %d removed, %d checked"
                 % (o.owner, o.account, len(removed), len(keys)))
            _log("      marked BOB in ApplicantStream              %d" % len(bob))
            _log("      marked offered, never BOB                  %d" % len(offered))
            _log("      a start scheduled, never BOB               %d" % len(sched))
            _log("      nothing marked at all                      %d" % len(blank))
            # THE ONE THAT WOULD BE OUR FAULT. A person the office DID mark
            # BOB and we removed anyway is a card taken off a phone for
            # somebody who was hired -- the opposite of what the audit is
            # for. Named, not counted.
            for k in bob[:20]:
                _log("      WAS MARKED BOB: %s (removed %s)"
                     % (removed[k].get("display", k),
                        removed[k].get("removed", "?")))
    return 0




def doctor(owners: List[R.Owner], *, limit: int = 0) -> int:
    """All three, in the order they make sense to read."""
    _log("=== 1. which rule took people off the phone (local file)")
    why_removed(owners)
    _log("")
    _log("=== 2. what ApplicantStream says about them now")
    worst = check_marks(owners, limit=limit)
    _log("")
    _log("=== 3. can this account's memory be rebuilt without the file")
    return max(worst, check_rebuild(owners))


# ----------------------------------------------------------------- main --

def main(argv=None) -> int:
    from automations.linkedin_2nd_round_contacts.run import days_to_read
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="create / remove contacts (default: dry run)")
    ap.add_argument("--audit", action="store_true", help="run Raf's removal rules instead of the adds")
    ap.add_argument("--restore-only", action="store_true",
                    help="apply the put-backs and REMOVE NOBODY. For a pass "
                         "straight after a read was fixed: a restore is a "
                         "mark we can now see, a removal is an absence, and "
                         "an absence is what was wrong before.")
    ap.add_argument("--dry-run", dest="dry_run", action="store_true",
                    help="turn --write OFF, whatever else asked for it. The "
                         "only way to queue a dry pass: this report's "
                         "schedule handle carries --write in base_args, and "
                         "`lucy rerun` appends, so a rerun can add flags but "
                         "never take one away.")
    ap.add_argument("--release-brake", action="store_true",
                    help="audit: let an owner held by the mass-removal brake "
                         "through, ONCE, by hand -- removing only people "
                         "OwnerVille was asked about and does not know. "
                         "Dry unless --write. Pair with --owner.")
    ap.add_argument("--release-min-days", type=int, default=None, metavar="N",
                    help="--release-brake: also let through second rounds at "
                         "least N days old (default %d). Never under the "
                         "nightly rule's own %d days." % (RELEASE_MIN_DAYS, C.NOT_HIRED_DAYS))
    ap.add_argument("--evening", action="store_true",
                    help="the end-of-day pass: also drop today's second rounds "
                         "that were marked neither showed up nor offered. "
                         "Never pass this before the day is over -- earlier, a "
                         "blank only means nobody has marked it yet.")
    ap.add_argument("--owner", default=None, help="only this roster row (name as on the tab)")
    ap.add_argument("--lookback", action="store_true",
                    help="adds: also read the last %d days for people marked "
                         "BOB / with a start who are not on the phone yet "
                         "(the 6am pass)" % C.ADD_LOOKBACK_DAYS)
    ap.add_argument("--date", default=None, help="adds: read only this day (YYYY-MM-DD)")
    ap.add_argument("--no-ownerville", action="store_true", help="audit without the View Progress check")
    ap.add_argument("--doctor", action="store_true",
                    help="READ-ONLY: why this job looks wrong. Which rule "
                         "removed each account's people, what "
                         "ApplicantStream says about them now, and whether "
                         "the memory survives without the local file. "
                         "Writes nothing.")
    ap.add_argument("--limit", type=int, default=0,
                    help="--doctor: only this many people per owner on the "
                         "ApplicantStream half (it is the slow one)")
    ap.add_argument("--unstick-removals", action="store_true",
                    help="people the file calls removed whose card is still "
                         "on the account. Dry by default; --write puts them "
                         "back to tracked so the next audit decides them "
                         "again. It never deletes a contact itself.")
    ap.add_argument("--probe-ov", action="append", default=[], metavar="OWNER:NAME,NAME",
                    help="READ-ONLY: which OwnerVille owner/campaign holds these starters; "
                         "changes nothing, exits after")
    args = ap.parse_args(argv)
    # A BACKLOG UNDER 14 DAYS (Megan 2026-12-14, "clear them now"). The release
    # leaves second rounds under RELEASE_MIN_DAYS to the nightly cleanup -- but
    # the nightly cleanup is exactly what the brake holds, so a big one-day
    # cohort (Vincent's and Algemar's 12/5) kept the office held, and the
    # evening pass red, every night until it aged past 14. This lets a release
    # by hand use the nightly rule's own age instead; OwnerVille and the OBCL
    # still keep anyone they know.
    if args.release_min_days is not None:
        set_release_min_days(args.release_min_days)
    if args.probe_ov:
        from automations.second_round_contacts import ownerville as OVP
        want = {}
        for spec in args.probe_ov:
            owner, _, names = spec.partition(":")
            want[owner.strip()] = [n.strip() for n in names.split(",") if n.strip()]
        OVP.probe(want, log=_log)
        return 0
    # The evening rule is a REMOVAL rule, and removals only happen on the audit
    # side. Passing --evening on an adds run used to be silently ignored, which
    # reads as "the 7pm cleanup ran and found nothing" -- so it implies --audit
    # instead of doing nothing.
    # --dry-run WINS, said out loud. It exists because the handle's
    # base_args are ['--write'] and `lucy rerun` only ever appends, so
    # without this there is no way to ask the fleet for a dry pass of a job
    # that deletes contacts off people's phones.
    if args.dry_run and args.write:
        args.write = False
        _log("--dry-run: --write ignored, nothing will be changed")
    if args.release_brake and not args.audit:
        args.audit = True
        _log("--release-brake implies --audit")
    if args.release_brake and args.no_ownerville:
        print("--release-brake needs OwnerVille: it is the check", file=sys.stderr)
        return 2
    if args.evening and not args.audit:
        args.audit = True
        _log("--evening implies --audit (removals only happen on the audit pass)")
    C.OUT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        ws = R.open_tab()
        owners = R.read(ws)
    except Exception as e:  # noqa: BLE001
        print("roster tab unreadable: %s: %s" % (type(e).__name__, str(e)[:200]), file=sys.stderr)
        return 1
    if args.owner:
        owners = [o for o in owners if o.owner.lower() == args.owner.strip().lower()]
        if not owners:
            print("no roster row named %r" % args.owner, file=sys.stderr)
            return 2
    active = [o for o in owners if o.active]
    if args.doctor:
        # --write IS TURNED OFF HERE, OUT LOUD. The handle's base_args are
        # ['--write'] and `lucy rerun` only appends, so the probe always
        # arrives as `--write --doctor`. It writes nothing either way;
        # saying so beats relying on the order of two statements, on a job
        # that deletes contacts off people's phones.
        if args.write:
            args.write = False
            _log("--doctor is read-only: --write ignored")
        # A QUESTION IS NOT A DELIVERY: a read-only probe that marks the
        # card green says the job ran when it did not.
        try:
            from automations.shared import hub_autopublish as HA
            HA.nothing_to_report()
        except Exception:                                   # noqa: BLE001
            pass
        return doctor(active, limit=args.limit)
    if args.unstick_removals:
        try:
            from automations.shared import hub_autopublish as HA
            HA.nothing_to_report()
        except Exception:                                   # noqa: BLE001
            pass
        _log("=== stuck removals%s" % ("" if args.write else " (DRY RUN)"))
        return unstick_removals(active, write=args.write)
    _log("=== 2nd rounds -> reception contacts%s: %d active owner(s) on '%s' ===" % (
        " [AUDIT]" if args.audit else "", len(active), C.ROSTER_TAB))
    for o in owners:
        _log("  %s%s%s" % (o.label, "" if o.active else "  (inactive)",
                            "" if K.has_token(o.account) else "  (no token yet)"))
    if not active:
        _log("nothing to do")
        return 0
    if args.audit:
        failed = run_audit(active, write=args.write,
                         restore_only=args.restore_only,
                           ownerville=not args.no_ownerville,
                           evening=args.evening, ws=ws,
                           release_brake=args.release_brake)
    else:
        try:
            days = [dt.date.fromisoformat(args.date)] if args.date else days_to_read(dt.date.today())
        except ValueError:
            print("bad --date, use YYYY-MM-DD", file=sys.stderr)
            return 2
        failed = run_pass(active, days, write=args.write, ws=ws, lookback=args.lookback)
    if not args.write:
        _log("DRY RUN -- re-run with --write to apply")
    print("=== done ===", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
