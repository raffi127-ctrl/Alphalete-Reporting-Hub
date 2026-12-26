"""Raf's removal rules, as pure functions (see config for the clocks)."""
from __future__ import annotations

import datetime as dt
from typing import Optional, Tuple

from automations.second_round_contacts import config as C

KEEP, WAIT, DELETE, HIRED = "keep", "wait", "delete", "hired"

# Stamped on the state entry as `removed_by` when the EVENING rule is what took
# somebody out. Every removal can be undone now (restore), but each by its own
# mark, so the rule behind it has to be on record -- see `removed_rule`.
EVENING = "evening"


def in_evening_window(sr: dt.date, today: dt.date) -> bool:
    """Is this second round today, or recent enough for the 7pm pass to still
    be looking at it? Never the future: a second round booked for tomorrow has
    not happened, so there is nothing to judge."""
    return 0 <= (today - sr).days <= C.EVENING_LOOKBACK_DAYS


def evening_removal(entry: dict, facts: dict,
                    today: dt.date) -> Optional[str]:
    """Why the 7pm pass takes somebody out, or None.

    THE KEEPER IS THE BOB MARK, nothing else (Megan, 2026-11-17: "anyone that
    isn't marked BOB should be removed"). Showed up is not enough and neither
    is an offer -- plenty of people are marked both and never start, and those
    are exactly the names that fill reception's group with nobody.

    Kept as its own function because `run` needs the same answer to stamp
    `removed_by`, and two copies of this test would drift."""
    sr = dt.date.fromisoformat(entry["second_round"])
    if not in_evening_window(sr, today):
        return None
    # ONLY AFTER THE INTERVIEW (Eve, 2026-12-26). `second_round` starts out as
    # the day it was BOOKED; judged on that, people came off the phone the
    # night before their interview. run.confirm_days sets the real day, and
    # until it has, nobody is taken out here.
    if facts.get("interview_unknown"):
        return None
    if facts.get("bob"):
        return None
    return "second round %s: not marked BOB by the end of the day" % sr


# WHAT TOOK THEM OUT, stamped as `removed_rule` on every removal so the way
# back can be read off it. Older removals carry only the reason text, so
# rule_of() falls back to it -- once, here, next to the messages it reads.
NOT_HIRED, NO_SHOW, NOT_BADGED = "not_hired", "no_show", "not_badged"
_REASON_PREFIX = {NOT_HIRED: "not hired", NO_SHOW: "new start never showed",
                  NOT_BADGED: "never fully badged"}

# How long a removal stays up for review. Past this the mark that would bring
# them back is older than the audit re-reads anyway.
COMEBACK_DAYS = C.RESTORE_DAYS


def rule_of(entry: dict) -> Optional[str]:
    """Which rule took this person out, or None if it cannot be told."""
    if entry.get("removed_by") == EVENING:
        return EVENING
    if entry.get("removed_rule"):
        return entry["removed_rule"]
    reason = (entry.get("reason") or "").lower()
    if "not marked bob" in reason:
        return EVENING
    for rule, prefix in _REASON_PREFIX.items():
        if reason.startswith(prefix):
            return rule
    return None


def removal_rule(verdict_reason: str, evening_why: Optional[str]) -> Optional[str]:
    """The rule behind a DELETE that decide() just returned."""
    if evening_why:
        return EVENING
    return rule_of({"reason": verdict_reason})


def restorable(entry: dict, today: dt.date) -> bool:
    """Is this removal still up for review? ANY rule's removal now (Eve,
    2026-11-19: "what if they get marked BOB later, or end up hired?"), for
    COMEBACK_DAYS after it was made."""
    if entry.get("status") != "removed" or rule_of(entry) is None:
        return False
    try:
        sr = dt.date.fromisoformat(entry["second_round"])
    except (KeyError, ValueError):
        return False
    try:
        when = dt.date.fromisoformat(entry.get("removed") or "")
    except ValueError:
        when = sr
    return 0 <= (today - when).days <= COMEBACK_DAYS and sr <= today


def restore(entry: dict, facts: dict, today: dt.date) -> Tuple[bool, str]:
    """(put them back?, reason). Somebody taken out who has SINCE got the mark
    the removal was waiting for comes back in (Eve, 2026-11-19):

      not marked BOB (the 7pm rule)              -> BOB
      not hired in 7 days                        -> BOB, new start booked,
                                                    or new start showed
      new start never showed                     -> new start showed
      never fully badged                         -> 100% on View Progress

    "Showed up" or "offered" alone never brings anyone back -- the keeper is
    BOB (Megan, 2026-11-17). And nobody comes back only to be taken straight
    out again by the standing rules: if decide() would remove them today, they
    stay out."""
    if not restorable(entry, today):
        return False, ""
    rule = rule_of(entry)
    why = ""
    # The 7pm rule takes out anyone without BOB even when a start is booked,
    # so only BOB can undo it -- a booked start would bring them back at 6am
    # for the 7pm pass to take out again, every day of its window.
    marks = ((("bob", "marked BOB"),) if rule == EVENING else
             (("ns_showed", "new start showed"),
              ("ns_sched", "new start booked"), ("bob", "marked BOB")))
    if rule in (EVENING, NOT_HIRED):
        for f, label in marks:
            if facts.get(f):
                why = "%s on %s, after being taken out" % (label, facts[f])
                break
    elif rule == NO_SHOW and facts.get("ns_showed"):
        why = "new start showed on %s, after being taken out" % facts["ns_showed"]
    elif rule == NOT_BADGED and (facts.get("progress") or 0) >= 100:
        why = "reached 100% on View Progress, after being taken out"
    if not why:
        return False, ""
    verdict, _ = decide(dict(entry, status="tracked"), facts, today)
    if verdict == DELETE:
        return False, ""
    return True, why


# OFFICES WHOSE REMOVALS ARE HELD, and why (2026-11-23).
#
# Every removal rule reads the SAME shape: ApplicantStream shows no BOB, no
# offer and no scheduled start, so the person was not brought on board. That
# is only true where the office MARKS its outcomes. Where it does not, an
# unmarked hire looks exactly like a candidate who said no, and the cards come
# off the owner's phone either way.
#
# How an office lands here: the restore pass put NOBODY back while the same
# pass, on the same day, with the same reader, put 27 back for one office and
# 19 for another. On 2026-11-23 Cyrus's account restored 0 of 91 and held 23,
# against 0 hired and 0 kept out of 111 on --check-marks. One account reading
# empty while others read full is not proof the office hires nobody; it is the
# question this list refuses to answer by deleting.
#
# Holding costs nothing and loses nothing: the person stays on the phone, the
# state file keeps tracking them, and the day they are marked they graduate
# normally. Removing is the move that cannot be checked afterwards, because
# what it leaves behind is an absence.
#
# TAKE AN OFFICE OFF THIS LIST once --check-marks shows it marking, or once
# somebody has asked them. Do not take one off because the list looks long.
# EMPTY, AND THAT IS A DECISION. Megan, 2026-11-24: "as long as eve has
# rules in place you can remove", and then "take cy live as well for
# removals". Cyrus Wade was held because the office restored 0 of 91 on
# 2026-11-23 while two others restored 27 and 19, which looked like an
# office that does not mark BOB in ApplicantStream -- and every removal
# rule reads those marks. That question was not settled by evidence; it
# was overruled, so the hold goes rather than sitting here looking like a
# rule nobody remembers switching off.
#
# WHAT STILL PROTECTS THEM is `decide` below, not this list: an unreadable
# OwnerVille reads WAIT and never DELETE, a scheduled start WAITS, and
# hired-and-badged is kept for good. An office that marks nothing still
# loses cards after NOT_HIRED_DAYS, which is the risk that was being held
# against -- if people come off Cyrus Wade's phone who should not have,
# this is the first place to look.
#
# KAREEM ABDUL-SULTAN (Megan 2026-12-14, "yes, mark him held"). Not a
# marking question: the Lucys have no Office Access to his office in
# OwnerVille (new owner, training in Raf's office), so --release-brake can't
# check one of his people and refuses -- and the brake then failed the
# evening pass for him every night. Held on purpose, the pass stops counting
# him. TAKE HIM OFF once his Office Access is granted, then release him by
# hand (dry run first).
HOLD_REMOVALS = {
    "Kareem Abdul-Sultan": "held on purpose until the Lucys get OwnerVille "
                           "Office Access to his office (Megan 12/14)",
}


def removals_held(owner: str) -> str:
    """Why this owner's removals are held, or "" when they are not."""
    return HOLD_REMOVALS.get((owner or "").strip(), "")


# THE BRAKE (2026-12-01). On 11/30 the 7pm pass read half-drawn pages and
# took 447 contacts off six phones in one go -- 203 of Raf's ~230, 104 of
# Cyrus's 111, all 26 of Vincent's -- almost all on the 7-day "not hired"
# rule, reaching back to 10/31. The next morning put most of them back.
#
# In a normal pass the standing rules only catch the one day's cohort that
# just crossed 7 (or 21) days: the evening BOB rule already took out the
# no-shows on their own day. So when the STANDING rules would take out more
# than BRAKE_SHARE of an owner's tracked people at once, it is the read that
# is wrong, not the candidates -- and the pass holds every removal for that
# owner and says so, instead of acting on it. Put-backs still run.
#
# The evening BOB rule is not counted: emptying today's no-BOB second
# rounds IS its job, and on a big day that is most of them.
BRAKE_SHARE = 0.25
BRAKE_MIN = 10

# ONE NIGHT, ONE OWNER, BY EVE (2026-12-08). Hasan Salame started 12/2, so his
# first full week landed at once: 19 of 72 (11/30 not hired after 7 days +
# 12/7 not BOB), just over BRAKE_SHARE, and the brake held him every night.
# Eve OK'd letting them off: anyone marked BOB or booked later comes back on
# its own for RESTORE_DAYS (restore). Only on that date, and only if the count
# is still at most `max` -- a bad read tonight would be far bigger, and still
# holds. Delete the entry once it has run.
BRAKE_RELEASED_ONCE = {
    # "Hasan Salame": {"date": "2026-12-08", "max": 25},  -- ran 12/8, removed 12/9
}


def brake_released_once(owner: str, today: dt.date, standing: int) -> bool:
    """Has Eve let this owner's brake through for this one date?"""
    r = BRAKE_RELEASED_ONCE.get((owner or "").strip())
    return bool(r) and r["date"] == today.isoformat() and standing <= r["max"]


def removal_brake(standing_removals: int, tracked: int) -> str:
    """Why this pass must hold its removals for an owner, or ""."""
    if standing_removals < BRAKE_MIN or tracked <= 0:
        return ""
    if standing_removals <= BRAKE_SHARE * tracked:
        return ""
    return ("the standing rules would take %d of %d tracked people off at once "
            "(over %d%%) -- that is the shape of a bad read, not of a day's "
            "candidates" % (standing_removals, tracked, round(BRAKE_SHARE * 100)))


def decide(entry: dict, facts: dict, today: dt.date,
           evening: bool = False) -> Tuple[str, str]:
    """(verdict, reason) for one tracked contact.

    facts: showed / offered / bob / ns_sched / ns_showed -> the date that list
    first named the person (or None); progress -> OwnerVille View Progress %
    (int) or None when it could not be read. `showed` is the SECOND ROUND
    showing up, which is what the evening rule reads; `ns_showed` is the new
    start's first day, weeks later.
    """
    if entry.get("status") == "hired":
        return KEEP, "hired and badged -- kept for good (rehires)"
    sr = dt.date.fromisoformat(entry["second_round"])
    # THE EVENING PASS. Their second round has been and gone and nobody
    # marked them showed up or offered, so they are not coming. Only ever on
    # the evening run -- earlier in the day a blank means "nobody has said
    # yet" (Raf, 2026-11-17). The window is today AND yesterday, because
    # recruiters mark late; `restore` is the same window read the other way.
    # The keeper is the BOB mark alone (Megan, 2026-11-17).
    if evening:
        why = evening_removal(entry, facts, today)
        if why:
            return DELETE, why
    showed = facts.get("ns_showed")
    if showed:
        prog = facts.get("progress")
        if prog is not None and prog >= 100:
            return HIRED, "new start showed and OwnerVille progress is 100%"
        if (today - showed).days >= C.BADGE_DAYS:
            if prog is None:
                return WAIT, "showed %s but OwnerVille progress could not be read" % showed
            return DELETE, "never fully badged: %d%% on View Progress %d days after showing up" % (prog, (today - showed).days)
        return WAIT, "new start showed %s, badging in progress" % showed
    sched = facts.get("bob") or facts.get("ns_sched") or facts.get("offered")
    if sched:
        if (today - sched).days >= C.NO_SHOW_DAYS:
            return DELETE, "new start never showed: scheduled %s, %d days ago" % (sched, (today - sched).days)
        return WAIT, "new start scheduled %s, waiting for the start" % sched
    limit = (C.NOT_HIRED_UNKNOWN_DAYS if facts.get("interview_unknown")
             else C.NOT_HIRED_DAYS)
    if (today - sr).days >= limit:
        return DELETE, "not hired / left as a message: second round %s, %d days ago" % (sr, (today - sr).days)
    return WAIT, "second round %s, under %d days" % (sr, limit)
