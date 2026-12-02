# -*- coding: utf-8 -*-
"""Build and draw the Applicant Stream Grade Card.

Megan 2026-11-12, on the first draft: "This card is crazy long ... The top
should be like the top 3 focuses to fix ASAP ... short, simple. They need
to have action items and then they can click on something to explain why."
And: "just click the recruiter name and have their full scorecard show."

So the page is:

    Fix these first        3 one-line actions; click one -> why + steps
    Your scorecard         one short line per section; click -> numbers
                           and that section's own action list
    Recruiters             names; click one -> their FULL scorecard inline

Nothing else is open by default.

Rules it keeps (from the audit it is built on):
  * A section with no data is GREY — never green.
  * The booking data only holds people who booked, so the AI/recruiter
    split is "of everyone booked".
  * Wrong information (address, Zoom, phone, dead link) ranks first: it
    sends a real applicant to the wrong place today.
"""
from __future__ import annotations  # Lucy runs Python 3.9 — keep lazy

import collections
import datetime as dt
import html
import re

from automations.applicant_stream_card import fixes as F
from automations.applicant_stream_card import setup_page as SP
from automations.applicant_stream_card import changes as CH

GREEN, YELLOW, RED, GREY = "green", "yellow", "red", "grey"
DOT = {GREEN: "#22A35A", YELLOW: "#E8A317", RED: "#D93A3A", GREY: "#9AA0A6"}

# Findings that put wrong information in front of an applicant.
WRONG_INFO = {"WRONG ROOM", "WRONG MEETING ID", "WRONG ADDRESS", "WRONG CITY",
              "CHECK PHONE", "DEAD LINK", "MERGE", "ADDRESS", "RETAIL",
              "RETAIL SAID"}
# A live template whose whole body is "test" is wording, not wrong info,
# but it reaches applicants today, so it ranks with the AI faults.
# The AI answering an applicant with nothing, or the wrong thing.
AI_BROKEN = {"SILENT AND BLANK", "DEFLECTS", "PROMISES A CALL",
             "PAY WORDING", "AI IS A REAL PERSON", "SAME NAME", "ROUTING",
             "RETAIL SAID"}
WORDING = {"SHOUTING", "BASE PAY", "NOT PLAIN TEXT", "TOO LONG", "GRAMMAR",
           "NO OPT-OUT", "TYPO", "HOUSE RULE"}

# A pull older than this is flagged. The AI Settings page changed completely
# on 29-30 Oct; an older pull grades an office on a setup it no longer has.
STALE_DAYS = 7
# Share booked a day or more after being processed.
LATE_OK, LATE_BAD = 15.0, 25.0
# Megan 2026-11-15: the goal is 1st rounds the SAME day as STCL - "22% is a
# low number". Green at 60%+, yellow 40-60, red under 40.
SAME_OK, SAME_BAD = 60.0, 40.0
FOLD_AT = 3
TOP_N = 3


def _pct(x):
    return "-" if x is None else "{:.0f}%".format(x)


def _hrs(h):
    if h is None:
        return "-"
    if h < 1:
        return "{:.0f} min".format(h * 60)
    if h < 48:
        return "{:.1f} hrs".format(h)
    return "{:.1f} days".format(h / 24.0)


def _line(key, icon, title, dot, short, text="", facts=None, items=None,
          action=None):
    """`short` is the front of the card (a few words). `text`, `facts` and
    `items` only show when the line is clicked. `action` is a to-do this
    section adds to "Fix these first" when it is off target."""
    return {"key": key, "icon": icon, "title": title, "dot": dot,
            "short": short, "text": text, "facts": facts or [],
            "items": items or [], "action": action}


# ------------------------------------------------------- one-line actions

ACTION = {
    "WRONG ROOM": "Fix the Zoom link in {w}",
    "WRONG MEETING ID": "Fix the Zoom meeting ID in {w}",
    "WRONG ADDRESS": "Fix the address in {w}",
    "WRONG CITY": "Fix the city in {w}",
    "CHECK PHONE": "Check the phone number in {w}",
    "DEAD LINK": "Retype the broken link in {w}",
    "MERGE": "Fix the blank fill-in field in {w}",
    "PLACEHOLDER": "Replace the “test” message in {w}",
    "ADDRESS": "Send eStream your full address with the suite",
    "NO OPT-OUT": "Add “Reply STOP to opt out” to {w}",
    "SHOUTING": "Take the all-caps out of {w}",
    "BASE PAY": "Take “base pay” out of {w}",
    "RETAIL": "Take “retail” / “in-store” out of {w}",
    "RETAIL TITLE": "Heads up: your job ad title says “Retail”",
    "RETAIL SAID": "Stop telling applicants it's a retail / in-store job",
    "NOT PLAIN TEXT": "Swap curly quotes and long dashes in {w}",
    "TOO LONG": "Shorten {w}",
    "GRAMMAR": "Fix the grammar in {w}",
    "SILENT AND BLANK": "The AI says nothing to “{w}”",
    "DEFLECTS": "Make the AI answer “{w}” instead of dodging",
    "PROMISES A CALL": "Take the call-time promise out of “{w}”",
    "PAY WORDING": "Fix the pay wording in “{w}”",
    "ROUTING": "Not all of our recommended AI replies are active and set "
               "to the right escalation type",
    "AI IS A REAL PERSON": "Rename the AI so it isn't a real teammate",
    "SAME NAME": "Make the escalation contact a real recruiter",
    "NAME MISMATCH": "Match the AI's name to your templates",
    "WRONG TITLE": "Change the escalation title to who really calls",
    "ONE INTERVIEW TYPE": "Set Interview Type to your 1st round",
    "PREF offered_buffer": "Set the AI's offered buffer to 60",
    "PREF accepted_buffer": "Set the AI's accepted buffer to 60",
    "PREF ghosting_threshold": "Set ghosting to 60 minutes",
}


def _short_where(item):
    w = item.get("where") or ""
    if item.get("count"):
        noun = "templates" if item["source"] == "Templates" else "rows"
        return "{} {}".format(item["count"], noun)
    w = w.split(" (the one")[0]
    if item["source"] == "Templates" and " / " in w:
        w = w.split(" / ")[0]
    return "“{}”".format(w) if item["source"] == "Templates" else w


def action_of(item):
    """One plain line; '(you or Aptel)' when Aptel can do it for them."""
    line = _action(item)
    return "{} (you or Aptel)".format(line) if item.get("owner") else line


def _action(item):
    """One plain line for an item, e.g. 'Fix the address in "Directions"'."""
    k = item["kind"]
    if k == "TYPO":
        return "Coach {}: {}".format(item["where"], item["title"].split(
            " — ")[0].lower())
    if k == "HOUSE RULE":
        return "Coach {}: {}".format(item["where"], item["title"].split(
            " — ")[0].lower())
    if k == "RETAIL SAID":
        who = item.get("where") or "them"
        if who.strip().lower() == "ai messaging":
            return ("\u27e6The AI is telling applicants it's a retail / "
                    "in-store job\u27e7")
        return ("\u27e6Coach {}: stop telling applicants it's a retail / "
                "in-store job\u27e7".format(who))
    tpl = ACTION.get(k)
    if not tpl:
        return "{}: {}".format(item["title"], item["where"])
    w = _short_where(item)
    if item["source"] != "Templates":
        w = w.strip("“”")
    return tpl.format(w=w)


# ------------------------------------------------------------ sections

def who_books(st):
    w = (st or {}).get("who") or {}
    t = "AI vs recruiters"
    if not w.get("ok"):
        return _line("who", "\U0001F916", t, GREY, "Not checked")
    ai, hu = w["ai_show"], w["human_show"]
    facts = [
        ("Booked by the AI", "{:.0f}% ({:,})".format(w["ai_share"], w["ai_n"])),
        ("Booked by a recruiter", "{:.0f}% ({:,})".format(
            100 - w["ai_share"], w["human_n"])),
        ("Show-up rate — AI-booked", _pct(ai)),
        ("Show-up rate — recruiter-booked", _pct(hu)),
        ("Same, when booked within a day — AI / recruiter",
         "{} / {}".format(_pct(w.get("ai_fast_show")),
                          _pct(w.get("human_fast_show")))),
        ("Typical time to book — AI / recruiter", "{} / {}".format(
            _hrs(w["ai_median_hours"]), _hrs(w["human_median_hours"]))),
    ]
    if ai is None or hu is None:
        return _line("who", "\U0001F916", t, GREY, "Not enough data", "",
                     facts)
    short = "AI books {:.0f}% · show-ups {:.0f}% AI vs {:.0f}% " \
            "recruiters".format(w["ai_share"], ai, hu)
    real = w.get("p") is not None and w["p"] < 0.05
    action = None
    if real and ai > hu:
        gap_fast = ((w.get("ai_fast_show") or 0)
                    - (w.get("human_fast_show") or 0))
        why = ("It holds even at the same booking speed."
               if gap_fast >= 5 else
               "Part of it is the AI booking them sooner.")
        text = ("AI-booked applicants show up more. {} Fixing the AI's "
                "templates and replies lets it take more of the "
                "booking.".format(why))
        dot = YELLOW if w["ai_share"] < 70 else GREEN
        if w["ai_share"] < 70:
            action = ("Let the AI book more — its people show up "
                      "{:.0f}% vs {:.0f}%".format(ai, hu))
    elif real and hu > ai:
        dot = YELLOW
        text = "Recruiter-booked applicants show up more. Fix the AI's " \
               "replies before moving more booking to it."
    else:
        dot = GREEN
        text = "No real difference in who shows up."
    return _line("who", "\U0001F916", t, dot, short, text, facts,
                 action=action)


# Good / middle / bad colours for a number (Megan 2026-11-13: "color code
# the numbers of what is good (green) what is bad (red) - what is in the
# middle (orange)").
TONE = {"good": "#156E46", "mid": "#b06d00", "bad": "#A8322A"}


def _tone(v, good, bad, higher_is_better=True):
    """'good' / 'mid' / 'bad' for v against two cut-offs, or None."""
    if v is None:
        return None
    if higher_is_better:
        return "good" if v >= good else "bad" if v < bad else "mid"
    return "good" if v <= good else "bad" if v > bad else "mid"


# Time-to-book cut-offs (my first cut; same-day shows 57% vs 42% next day):
#   processed -> booked, average days   good <= 0.5   bad > 1
#   typical (median) hours              good <= 4     bad > 12
#   booked the same day %               good >= 70    bad < 50
#   booked a day or more later %        good <= 10    bad > 20
#   show-up rate %                      good >= 50    bad < 35
#   texts before the 1st round          good <= 3     bad > 6


def speed(st, ttb=None):
    d = (st or {}).get("days") or {}
    t = "Time to book"
    if not d.get("ok"):
        return _line("speed", "⏱️", t, GREY, "Not checked")
    p = d["push_to_book"]
    iv = d.get("interview_gap") or {k: {"share": None, "show": None}
                                     for k in (0, 1, 2)}
    show = lambda v: (_pct(v), _tone(v, 50, 35))
    # Megan 2026-11-15: "resume processed -> booked is a little confusing"
    # - say STCL (sent to call list); "I don't know what typical median
    # is" - say what it means; show-up rows read "1st round retention".
    facts = [
        ("Time from resume sent to call list (STCL) to 1st round booked, "
         "average",
         [("{:.1f} days".format(p["avg_days"]),
           _tone(p["avg_days"], 0.5, 1, False))]),
        # Megan 2026-11-15: "what does half mean?" - a plain share instead
        # Megan 2026-11-15: "84% booked, or 84% showed?" - booked.
        ("Of those booked, % booked within 24 hours of STCL",
         [(_pct(p.get("within_24")), _tone(p.get("within_24"), 70, 50))]),
        None,
        # counted by the day the 1st round is ON, from the STCL day
        ("1st rounds booked for the same day as STCL",
         [(_pct(iv[0]["share"]), _tone(iv[0]["share"], 60, 40))]),
        ("1st rounds booked for the next day", [(_pct(iv[1]["share"]), None)]),
        ("1st rounds booked for 2+ days later",
         [(_pct(iv[2]["share"]), _tone(iv[2]["share"], 10, 20, False))]),
        None,
        ("1st round retention — same day as STCL", [show(iv[0]["show"])]),
        ("1st round retention — next day", [show(iv[1]["show"])]),
        ("1st round retention — 2+ days later", [show(iv[2]["show"])]),
        None,
        ("Average number of texts sent before the 1st round was set",
         [("{:.1f}".format(ttb["average"]),
           _tone(ttb["average"], 3, 6, False))] if ttb
         else "not checked"),
    ]
    same = iv[0]["share"]
    if same is None:
        late = d["late_share"]
        dot = GREEN if late <= LATE_OK else YELLOW if late <= LATE_BAD \
            else RED
    else:
        dot = GREEN if same >= SAME_OK else YELLOW if same >= SAME_BAD \
            else RED
    short = "{} same day · {} 2+ days out".format(
        _pct(iv[0]["share"]), _pct(iv[2]["share"]))
    if ttb:
        short += " · {:.1f} texts".format(ttb["average"])
    action = None if dot == GREEN or same is None else (
        "\u27e6Only {} of your 1st rounds over the last 6 weeks were booked "
        "for the same day the resume was sent to the call list.\u27e7 The "
        "Vitals tab shows it week by week. Work on booking more of them for that "
        "same day: they show up {}, vs {} the next day and {} 2+ days "
        "later.".format(_pct(same), _pct(iv[0]["show"]), _pct(iv[1]["show"]),
                        _pct(iv[2]["show"])))
    # Megan 2026-11-15: the summary line and the retention sentence repeat
    # the rows below - cut both from the card (short stays for the log).
    ln = _line("speed", "⏱️", t, dot, short, "", facts, action=action)
    ln["quiet"] = True
    return ln


# Carrier blocks on the office's own number, as a share of texts sent.
DELIVERY_OK, DELIVERY_BAD = 3.0, 6.0


# What to do about each reason a text didn't arrive (Megan 2026-11-13:
# "Idk what held back by carrier is - can we give ways to fix this?").
# (what it means, what to do, who does it). No STOP line: not house practice.
# Megan 2026-11-15: "app stream controls the settings here for this phone
# number". The number's registration, sending limit and credits are set on
# ApplicantStream's side (Megan: "app stream not aptel for the phone
# number"), so ApplicantStream fixes those; the office only owns
# the wording of its texts.
# Megan 2026-11-15: say what the issue is, not what exactly to ask for -
# "reach out to app stream to see if there's anything we can do to
# decrease this number".
REACH_OUT = ("Reach out to ApplicantStream to see if there's anything that "
             "can be done to bring this number down.")
DELIVERY_FIX = {
    "Blocked by the phone carrier": (
        "The carrier (AT&T, T-Mobile, Verizon) refused the text, usually "
        "because it looks like spam or the number isn't fully registered.",
        REACH_OUT, "ApplicantStream"),
    "Held by the carrier, never delivered": (
        "The carrier slowed this number down and AppStream queued the text "
        "to try again. Almost none get through later.",
        REACH_OUT, "ApplicantStream"),
    "The account ran out of text credits": (
        "AppStream didn't send it because the account had no credits left.",
        REACH_OUT, "ApplicantStream"),
    "Applicant gave a fake number": (
        "The applicant typed in a made-up number.",
        "Nothing to fix on your side.", ""),
    "Not a real phone number": (
        "The number can't receive texts.",
        "Nothing to fix on your side.", ""),
}


def _fixes_html(fixes):
    if not fixes:
        return ""
    out = ["<p class='why'><b>What to do:</b></p><ul class='dfix'>"]
    for label, n, (means, todo, who) in fixes:
        out.append("<li><b>{}</b> <span class='s'>({:,})</span><br>{}<br>"
                   "<b>Fix:</b> {}{}</li>".format(
                       _e(label), n, _e(means), _e(todo),
                       "<br><span class='who'><b>Who:</b> {}</span>".format(
                           _e(who)) if who else ""))
    out.append("</ul>")
    return "".join(out)


def texts_arrived(dv):
    title = "Texts that didn't arrive"
    if not dv or not dv.get("ok"):
        return _line("delivery", "\U0001F4F5", title, GREY, "Not checked")
    span = ""
    if dv.get("first") and dv.get("last"):
        weeks = max(1, round(((dv["last"] - dv["first"]).days + 1) / 7))
        span = " ({}–{}, {} week{})".format(
            "{}/{}".format(dv["first"].month, dv["first"].day),
            "{}/{}".format(dv["last"].month, dv["last"].day),
            weeks, "" if weeks == 1 else "s")
    facts = [("Texts sent" + span, "{:,}".format(dv["sent"])),
             ("Didn't arrive", "{:,} ({:.0f}%)".format(dv["failed"],
                                                      dv["rate"]))]
    facts += [("  " + why, "{:,}".format(n)) for why, n in dv["reasons"]]
    for num, sent, rate in dv["numbers"]:
        facts.append(("From {}".format(num),
                      "{:.0f}% blocked of {:,}".format(rate, sent)))
    r = dv["ours_rate"]
    dot = GREEN if r <= DELIVERY_OK else YELLOW if r <= DELIVERY_BAD else RED
    short = "{:.0f}% never arrived \u00b7 {:.0f}% blocked by carriers".format(
        dv["rate"], r)
    text = ("When texts don't arrive, applicants never hear from you, and a "
            "number the carriers flag starts to look like a scam.")
    action = None if dot == GREEN else (
        "{:.0f}% of your texts never reach applicants".format(r))
    ln = _line("delivery", "\U0001F4F5", title, dot, short, text, facts,
               action=action)
    ln["fixes"] = [(why, n, DELIVERY_FIX[why]) for why, n in dv["reasons"]
                   if why in DELIVERY_FIX and DELIVERY_FIX[why][2]]
    return ln


# Coaching lines for the interview schedule (Megan 2026-11-13: "hey, you're
# not really giving the recruiters a lot of options, or maybe too much").
# My first cut at the numbers, to tune once a few offices are in:
FEW_SLOTS = 2          # under 2 morning or 2 afternoon times a day = few
EMPTY_FILL = 0.25      # under a quarter of seats booked = more than needed
FULL_FILL = 0.85       # over 85% booked = running out


def _share(x):
    return "{:.0f}%".format(100 * x)


def slot_line(sl):
    title = "Interview slots"
    if not sl:
        return _line("slots", "\U0001F4C5", title, GREY,
                     "Not pulled yet")
    am, pm = sl["morning"], sl["afternoon"]
    short = "1st rounds: {:g} times before noon · {:g} after noon a day".format(
        round(am, 1), round(pm, 1))
    facts = [("Days with interviews", "{} a week".format(sl["days"])),
             ("Interview times a day before noon", "{:g}".format(
                 round(am, 1))),
             ("Interview times a day after noon", "{:g}".format(
                 round(pm, 1))),
             ("Seats a day (people the slots can hold)",
              "{:.0f}".format(sl["seats"]))]
    if sl.get("fill") is not None:
        facts.append(("Booked a day, on average", "{:.1f} ({} of seats)".format(
            sl["booked"], _share(sl["fill"]))))
        short += " · {} booked".format(_share(sl["fill"]))
    # Megan 2026-11-16: "what does 7 morning mean?" — say it's interview
    # times, and when they run.
    def _half(n, span, when):
        if not n:
            return "none {}".format(when)
        return "{} time{} {}{}".format(n, "" if n == 1 else "s", when,
                                       " ({})".format(span) if span else "")
    for p in sl["per_day"]:
        facts.append((p["day"], "{} · {}".format(
            _half(p["morning"], p.get("am_span"), "before noon"),
            _half(p["afternoon"], p.get("pm_span"), "after noon"))))
    facts.append(("2nd rounds", "Not pulled yet"))
    action, text, dot = None, "", GREEN
    few = [w for w, n in (("morning", am), ("afternoon", pm)) if n < FEW_SLOTS]
    if few:
        dot = YELLOW
        action = "Add more {} interview times so recruiters have options " \
                 "to offer".format(" and ".join(few))
        text = ("Recruiters and the AI can only offer what's open. With "
                "under {} {} times a day, an applicant who can't make those "
                "gets pushed to another day, and same-day bookings show "
                "up best.".format(FEW_SLOTS, " or ".join(few)))
    elif sl.get("fill") is not None and sl["fill"] < EMPTY_FILL:
        dot = YELLOW
        action = "Fewer interview times would fill the ones you keep"
        text = ("Only {} of seats get booked. Spreading applicants over "
                "many times leaves interviewers waiting on near-empty "
                "slots.".format(_share(sl["fill"])))
    elif sl.get("fill") is not None and sl["fill"] > FULL_FILL:
        dot = YELLOW
        action = "Add interview times: the ones you have are nearly full"
        text = ("{} of seats are booked, so applicants are being pushed to "
                "later days.".format(_share(sl["fill"])))
    return _line("slots", "\U0001F4C5", title, dot, short, text, facts,
                 action=action)


def best_times(st):
    t = (st or {}).get("times") or {}
    title = "Best times"
    if not t.get("ok"):
        return _line("times", "\U0001F552", title, GREY, "Not checked")
    facts = [("Most bookings happen at", ", ".join(
                "{} ({:.0f}%)".format(h, s) for h, _n, s in t["top_hours"])),
             ("Busiest booking day", t["top_day"][0])]
    if t.get("best_slot"):
        facts.append(("Interview time with the best show-up",
                      "{} ({:.0f}%)".format(*t["best_slot"][:2])))
    if t.get("worst_slot"):
        facts.append(("Interview time with the worst show-up",
                      "{} ({:.0f}%)".format(*t["worst_slot"][:2])))
    short = "Most booked at {}".format(t["top_hours"][0][0])
    if t.get("best_slot"):
        short += " · best show-up {} interviews".format(
            t["best_slot"][0])
    return _line("times", "\U0001F552", title, GREEN, short, "", facts)


CHANCE = "too few people to be sure"
SAME = "about the same \u2014 no real difference"


FEW_N = 100     # a gap that isn't real, with a group under this: too few


def _verdict(d):
    """'' when the gap is real; otherwise say WHY it isn't (Megan
    2026-11-15: 54% vs 51% on 1,500+ people "doesn't seem like too few
    people - it just doesn't make a big difference")."""
    if d["real"]:
        return ""
    if min(d["best"][2], d["worst"][2]) < FEW_N:
        return " ({})".format(CHANCE)
    return " ({})".format(SAME)


def _driver_html(d):
    """One factor: top vs bottom on the row; tap for every group."""
    # Megan 2026-11-15: "Indeed's retention is 52%" - the % is 1st round
    # retention, out of the 1st rounds booked.
    rows = ("<tr><th></th><th>1st round retention</th>"
            "<th>1st rounds booked</th></tr>"
            + "".join("<tr><td>{}</td><td>{:.0f}%</td><td>{:,}</td></tr>"
                      .format(_e(v), r, n) for v, r, n in d["groups"]))
    return ("<details class='drv'><summary><span class='t'>{}</span>"
            "<span class='s'>{} {:.0f}% vs {} {:.0f}% 1st round retention{}"
            "</span></summary><div class='body'>{}<table class='list'>{}"
            "</table></div></details>".format(
                _e(d["label"]), _e(d["best"][0]), d["best"][1],
                _e(d["worst"][0]), d["worst"][1], _e(_verdict(d)),
                "<p class='note'>{}</p>".format(_e(DRIVER_NOTE[d["key"]]))
                if d["key"] in DRIVER_NOTE else "", rows))


# Megan 2026-11-15: "idk what this means" (Days from booking to the 1st
# round) - one plain line under each factor that needs it.
DRIVER_NOTE = {
    "processed": "Counted from the day the resume was sent to the call "
                 "list (STCL) to the day of the 1st round.",
}


# Megan 2026-11-15: open Bookings and show-ups with a plain summary - "based
# on the last 6 weeks you should aim to book ... your best show rate is from
# ...". Only gaps big enough to trust go in: a summary that sells noise is
# worse than a short one.
FULL_DAY = {"Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday",
            "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday",
            "Sun": "Sunday"}


def _day(v):
    return FULL_DAY.get(v, v)


# Megan 2026-11-15: say what was compared - "this makes it seem like we only
# looked at Monday and Tuesday" - so each point names the whole set, the
# best AND the worst.
# Megan 2026-11-15: "55 and 46% aren't that far off ... I don't know that we
# should use such drastic verbiage" - under BIG_GAP points the line says
# "a bit better than", not "best ... the worst".
BIG_GAP = 10


def _compare(what, b, w):
    """'X shows up best (55%) and Y the worst (40%)' for a big gap,
    'X shows up a bit better (55%) than Y (48%)' for a small one."""
    if b[1] - w[1] >= BIG_GAP:
        return "{} best ({:.0f}%) and {} the worst ({:.0f}%)".format(
            what.format(b[0]), b[1], w[0], w[1])
    return "{} a bit better ({:.0f}%) than {} ({:.0f}%)".format(
        what.format(b[0]), b[1], w[0], w[1])


ADVICE = {
    "weekday": lambda b, w: "Of all days of the week, " + _compare(
        "{} interviews show up", (_day(b[0]),) + tuple(b[1:]),
        (_day(w[0]),) + tuple(w[1:])) + ".",
    "part": lambda b, w: "Of all interview times, " + _compare(
        "{} slots show up", b, w) + ".",
    "board": lambda b, w: "Of all job boards, " + _compare(
        "candidates from {} show up", b, w) + ".",
    "booker": lambda b, w: (
        "People booked by {} show up {:.0f}%, vs {:.0f}% for {}.".format(
            b[0], b[1], w[1], w[0])),
}


def _processed_point(d, share=None, last_week=None, weeks=None):
    """Same day vs the next day or later, or None.

    `share` is the whole window's same-day share and `last_week` the
    newest week's, the same numbers as the Vitals tile. Megan 2026-11-16,
    11580: "they seem to be having different numbers" - the line said 26%
    "now" while the tile's last week said 36%; 26% was the 6-week average."""
    v = d.get("vs_later")
    if not v or v["p"] is None or v["p"] >= 0.05 \
            or v["same"][0] <= v["later"][0] \
            or not _holds(v["won"], v["weeks"]):
        return None
    span = "over these {} weeks".format(weeks) if weeks else "overall"
    lw = (" ({:.0f}% last week)".format(last_week)
          if last_week is not None else "")
    now = ("\u27e6Only {:.0f}% of your 1st rounds {} were booked for that "
           "same day\u27e7{}. ".format(share, span, lw)
           if share is not None and share < SAME_OK else "")
    return ("Book more 1st rounds for the same day the resume is sent to "
            "the call list: {:.0f}% show up, vs {:.0f}% when it's the next "
            "day or later. {}{}".format(v["same"][0], v["later"][0],
                                        _held(v["won"], v["weeks"]),
                                        (" " + now.strip()) if now else ""))


def _weeks_in(st):
    span = (st or {}).get("span")
    if not span:
        return None
    return max(1, round(((span[1] - span[0]).days + 1) / 7.0))


def _holds(won, weeks):
    """The best group beat the worst in most weeks (at least 2 of 3)."""
    return bool(weeks) and weeks >= 3 and won * 3 >= weeks * 2


def _held(won, weeks):
    return "(Held in {} of {} weeks.)".format(won, weeks)


def advice(st, weeks=None):
    """(heading, [points]) for Bookings and show-ups, or None. Only gaps
    big enough to trust go in: a summary that sells noise is worse than a
    short one."""
    from automations.applicant_stream_card import stream_stats as S
    pts = []
    for d in (st or {}).get("drivers") or []:
        if d["key"] == "processed":
            share = (((st.get("days") or {}).get("interview_gap") or {})
                     .get(0) or {}).get("share")
            days = st.get("same_day_days") or {}
            last_week = None
            if days:
                last = max(days)
                last_week = S.same_day_week(
                    days, last - dt.timedelta(days=(last.weekday() + 1) % 7))
            say = _processed_point(d, share, last_week,
                                   weeks or _weeks_in(st))
            if say:
                pts.append(say)
            continue
        fn = ADVICE.get(d["key"])
        if d["real"] and fn and _holds(d.get("won"), d.get("weeks")):
            say = fn(d["best"], d["worst"])
            if say:
                pts.append("{} {}".format(say, _held(d["won"], d["weeks"])))
    t = (st or {}).get("times") or {}
    b, w = t.get("best_slot"), t.get("worst_slot")
    won, wk = t.get("slot_won") or (0, 0)
    if b and w and _holds(won, wk):
        p = S._p_two(b[1], b[2], w[1], w[2])
        if p is not None and p < 0.05:
            pts.append("Of all interview times, across every day of the "
                       "week, {}. {}".format(_compare("{} shows up", b, w),
                                             _held(won, wk)))
    if not pts:
        return None
    head = ("Based on every 1st round booked in the last {} weeks:".format(
        weeks) if weeks else "Based on every 1st round booked in these "
        "weeks:")
    return head, pts


def drivers(st):
    dr = list((st or {}).get("drivers") or [])
    title = "What moves show-ups most"
    if not dr:
        return _line("drivers", "\U0001F4C8", title, GREY, "Not enough data")
    # Megan 2026-11-15: each row is best vs worst; a tap shows every group.
    # "Could be chance" read as jargon: say what it means.
    text = ("1st round retention (the share of booked 1st rounds that "
            "showed up) over the last 6 weeks, highest group vs lowest. Tap "
            "one to see every group. \u201c{}\u201d means one group is too "
            "small to trust; \u201c{}\u201d means plenty of people, but the "
            "groups show up at almost the same rate.".format(CHANCE, SAME))
    top = [d for d in dr if d["real"]][:1]
    if not top:
        ln = _line("drivers", "\U0001F4C8", title, GREEN,
                   "Nothing stands out yet", text, [])
    else:
        d = top[0]
        short = "{}: {} {:.0f}% vs {} {:.0f}%".format(
            d["label"], d["best"][0], d["best"][1], d["worst"][0],
            d["worst"][1])
        ln = _line("drivers", "\U0001F4C8", title, GREEN, short, text, [])
    ln["extra_html"] = "".join(_driver_html(d) for d in dr[:6])
    return ln


def recruiters(rows):
    title = "Recruiters"
    if rows is None:
        return _line("recruiters", "\U0001F465", title, GREY, "Not checked")
    if not rows:
        return _line("recruiters", "\U0001F465", title, GREY,
                     "Nobody sent enough texts to grade")
    low = [r for r in rows if r["grade"] in ("D", "F")]
    dot = RED if low else YELLOW if any(r["grade"] == "C" for r in rows) \
        else GREEN
    short = "{} graded · {} below a C".format(len(rows), len(low))
    line = _line("recruiters", "\U0001F465", title, dot, short)
    line["people"] = rows
    if low:
        line["action"] = "Sit down with {}".format(
            ", ".join(r["name"] for r in low[:2]))
    return line


def fold(items):
    """Three or more of the same kind from the same source -> one item.

    Thirty "no opt-out" templates are one habit with one fix; listed
    separately they bury the one wrong address."""
    groups, order = {}, []
    for i in items:
        k = (i["source"], i["kind"])
        if k not in groups:
            groups[k] = []
            order.append(k)
        groups[k].append(i)
    out = []
    for k in order:
        g = groups[k]
        if len(g) < FOLD_AT or k[1] in ("TYPO", "HOUSE RULE", "RETAIL SAID"):
            out.extend(g)
            continue
        first = g[0]
        w = first["where"]
        steps = [s.replace("“{}”".format(w), "each one listed")
                 .replace(w, "each one listed") for s in first["steps"]]
        # Each one with what it sends, not just its name (Megan
        # 2026-11-16: a list of five names "is confusing").
        def _line(x):
            m = re.search(r"(?:sends|says) (\u201c[^\u201d]*\u201d|\S+)",
                          x.get("found") or "")
            return "• {}{}".format(x["where"],
                                   " \u2014 sends " + m.group(1) if m else "")
        emails = all("email" in (x["where"] or "").lower() for x in g)
        out.append(dict(first, where="{} {}".format(
                            len(g), "emails" if emails else "of them"),
                        found="\n".join(_line(x) for x in g),
                        steps=steps, count=len(g)))
    return out


def _checked_line(key, icon, title, items, skipped, red_kinds):
    items = fold(items)
    for i in items:
        i["action"] = action_of(i)
    if skipped and not items:
        return _line(key, icon, title, GREY, "Not checked",
                     "Missing: " + "; ".join(skipped))
    if not items:
        return _line(key, icon, title, GREEN, "All good")
    red = any(i["kind"] in red_kinds for i in items)
    n = sum(i.get("count", 1) for i in items)
    return _line(key, icon, title, RED if red else YELLOW,
                 "{} to fix".format(n),
                 ("Not checked: " + "; ".join(skipped)) if skipped else "",
                 items=items)


def _rank(item):
    k = item["kind"]
    # Megan 2026-11-17: the ad title saying Retail is only orange - "they're
    # still going to post the retail ads". A person SAYING retail / in-store
    # is red (RETAIL SAID, in WRONG_INFO).
    if k == "RETAIL TITLE":
        return 4.5
    if k in WRONG_INFO:
        return 0
    if k in AI_BROKEN or k == "PLACEHOLDER":
        return 1
    if k.startswith("PREF"):
        return 3
    if k in ("TYPO", "HOUSE RULE"):
        return 5
    return 4


def todo(lines, n=TOP_N):
    """The top n, as {'text', 'item' or None, 'line'}.

    Wrong information, then the AI, then the booking-speed habit, then the
    AI's buffers, then wording, then individual coaching."""
    cands = []
    for ln in lines:
        for i in ln["items"]:
            if i["kind"] == "RETAIL TITLE":
                continue            # an orange note under the list instead
            cands.append((_rank(i), {"text": i["action"], "item": i,
                                     "line": ln["key"]}))
        if ln.get("action"):
            r = {"delivery": 1.5, "speed": 2, "who": 2.5,
                 "slots": 2.7}.get(ln["key"], 6)
            cands.append((r, {"text": ln["action"], "item": None,
                              "line": ln["key"]}))
    cands.sort(key=lambda c: c[0])
    return [c[1] for c in cands[:n]]


def build(office, stats=None, ttb=None, recruiter_rows=None,
          info_items=(), info_skipped=(), word_items=(), word_skipped=(),
          ai_items=(), ai_skipped=(), sources=(), grading=(), delivery=None,
          setup=None, slots=None, vitals=None, changes=None, now=None):
    """The whole card as data. `sources` is [(what, date or None, where)]."""
    now = now or dt.datetime.now()
    fresh = []
    for what, when, where in sources:
        age = (now.date() - when).days if when else None
        fresh.append({"what": what, "when": when, "where": where,
                      "age": age,
                      "stale": age is None or age > STALE_DAYS})
    lines = [
        _checked_line("info", "\U0001F4CD", "Address, Zoom, phone",
                      list(info_items), list(info_skipped), WRONG_INFO),
        _checked_line("ai", "\U0001F4AC", "AI texts + escalations",
                      list(ai_items), list(ai_skipped), AI_BROKEN),
        _checked_line("words", "✍️", "Grammar + wording",
                      list(word_items), list(word_skipped), set()),
        texts_arrived(delivery),
        who_books(stats),
        speed(stats, ttb),
        best_times(stats),
        slot_line(slots),
        drivers(stats),
        recruiters(recruiter_rows),
    ]
    return {"office": office, "made": now, "lines": lines,
            "span": (stats or {}).get("span"),
            "booked": (stats or {}).get("n"),
            "todo": todo(lines), "sources": fresh,
            "grading": list(grading), "setup": setup,
            "vitals": _with_same_day(vitals, stats),
            "changes": changes,
            "advice": advice(stats, _weeks_in(stats)),
            "stale": [f for f in fresh if f["stale"]]}


# --------------------------------------------------------------- draw

CSS = """
:root{--ink:#1d1d1f;--muted:#6b6b6b;--line:#ece5d3;--card:#fff;
      --bg:#FBF8F1;--gold:#C9A227;--soft:#f6f2e8}
*{box-sizing:border-box}
body{font-family:Georgia,'Times New Roman',serif;color:var(--ink);
     background:var(--bg);max-width:40em;margin:1.6em auto;padding:0 16px;
     line-height:1.45}
h1{font-size:1.45em;margin:0}
.sub{color:var(--muted);font-size:.92em;margin:.15em 0 1.1em}
.stale{color:#A8322A;font-size:.9em;margin:0 0 1em}
h2.k{font-size:.8em;letter-spacing:.08em;text-transform:uppercase;
     color:var(--muted);margin:1.6em 0 .5em}
details{background:var(--card);border:1px solid var(--line);
        border-radius:10px;margin:.45em 0}
details>summary{list-style:none;cursor:pointer;padding:.7em .9em;
        display:flex;gap:.6em;align-items:center}
details>summary::-webkit-details-marker{display:none}
details>summary:after{content:'\\203A';margin-left:auto;color:var(--muted);
        font-size:1.3em;transition:transform .15s}
details[open]>summary:after{transform:rotate(90deg)}
.body{padding:0 .9em .8em 2.4em;font-size:.95em}
.top details{border-color:var(--gold);border-width:2px}
.num{flex:none;width:1.6em;height:1.6em;border-radius:50%;
     background:var(--ink);color:#fff;font-size:.85em;display:flex;
     align-items:center;justify-content:center}
.dot{flex:none;width:.8em;height:.8em;border-radius:50%}
.t{font-weight:bold}
.s{color:var(--muted);font-size:.92em}
.row{display:flex;flex-direction:column}
table{border-collapse:collapse;width:100%;margin:.2em 0 .5em}
td{padding:.3em .3em;border-top:1px solid var(--line);vertical-align:top}
td:last-child{text-align:right;white-space:nowrap}
.found{background:var(--soft);padding:.35em .55em;border-radius:6px;
       font-family:Menlo,Consolas,monospace;font-size:.82em;
       white-space:pre-wrap;word-break:break-word;margin:.3em 0}
.why{color:#444;margin:.3em 0}
ol{margin:.3em 0;padding-left:1.3em}
ul.acts{list-style:none;margin:.2em 0;padding:0}
ul.acts details{border-radius:8px;margin:.3em 0}
ul.acts summary{padding:.45em .7em;font-size:.95em}
ul.acts .body{padding-left:.9em}
.grade{flex:none;width:1.8em;font-weight:bold;text-align:center}
.g-A,.g-B{color:#156E46}.g-C{color:#8a6d00}.g-D,.g-F{color:#A8322A}
.sc{padding:.2em .9em .9em}
.names .sc .fix{background:#fdecea;border-color:#e3a6a0}
.truth{background:#fff;border:2px solid var(--ink);border-radius:10px;
       padding:.7em .9em;margin:0 0 .6em}
.truth td:last-child{text-align:left;white-space:normal;
       word-break:break-word}
.truth td:first-child{width:7.5em;color:var(--muted)}
.names{display:grid;grid-template-columns:1fr 1fr;gap:.35em 1em;
       background:#fff;border:1px solid var(--line);border-radius:10px;
       padding:.7em .9em}
.names details.rc{margin:0;border:0;background:none}
.names details.rc>summary{color:#1a56c4;font-weight:bold;cursor:pointer;
       list-style:none;display:flex;gap:.4em;align-items:baseline;
       padding:.1em 0}
.names details.rc>summary::-webkit-details-marker{display:none}
.names details.rc>summary::after{content:none}
.names details.rc>summary:hover{text-decoration:underline}
.names details.rc[open]{grid-column:1/-1;border:2px solid #1a56c4;
       border-radius:10px;background:#fff;padding:.3em .5em}
.names .grade{width:1.3em}
ol.replies li{margin:.45em 0}
.owner{margin:.4em 0;padding:.35em .6em;background:#eef3fb;
       border-radius:6px}
.vitals details.vital>summary{display:grid;
     grid-template-columns:minmax(0,1fr) auto 6.5em;gap:.7em;
     align-items:center}
.vitals details.vital>summary:after{display:none}
details.drv{margin:.3em 0}
table.grouped tr.g0 td{background:rgba(120,150,120,.10)}
table.grouped tr.g1 td{background:rgba(170,140,70,.12)}
table.grouped tr.g2 td{background:rgba(90,130,180,.10)}
table.grouped tr.g3 td{background:rgba(150,110,160,.10)}
details.drv>summary{flex-wrap:wrap;gap:.2em .6em}
.note{margin:.2em 0 .5em;color:#666;font-size:.92em}
.advice ul{margin:.3em 0 0;padding-left:1.2em}
.advice li{margin:.2em 0}
.advice{background:#f1faf4;border:1px solid #9fd3b5;border-radius:10px;padding:.7em .9em;margin:.4em 0 .6em}
label.go{color:#1a56c4;font-weight:bold;cursor:pointer;text-decoration:underline}
.vn{font-weight:bold}
.vv{text-align:right;display:flex;flex-direction:column;line-height:1.2}
.vv b{font-size:1.2em}
.vv span{font-size:.82em}
.spark{display:block}
.vitals .body{padding:0 .9em .8em}
.weeks{display:grid;gap:.3em;border-top:1px solid var(--line);
     padding-top:.6em}
.wk{text-align:center;padding:.3em .1em;border-radius:6px}
.wk.now{background:var(--soft)}
.wk .wl{display:block;font-size:.75em;color:var(--muted)}
.wk b{font-size:1.05em}
@media (max-width:420px){.vitals details.vital>summary{
     grid-template-columns:minmax(0,1fr) 6.5em}.spark{grid-column:1/-1;
     grid-row:2;width:100%}}
.up{color:#156E46;font-weight:bold}.down{color:#A8322A;font-weight:bold}
.steady{color:#b06d00;font-weight:bold}
.headsup details{border-left:4px solid #E8A317;background:#FFF7E6;border-radius:8px;padding:.5em .8em;margin:.6em 0}.headsup .hu{display:inline-block;background:#E8A317;color:#fff;border-radius:6px;padding:0 .45em;margin-right:.5em;font-size:.85em}.redx{color:#A8322A}
ul.dfix{padding-left:1.1em;margin:.2em 0}
ul.dfix li{margin:.5em 0}
.who{color:#1a56c4}
.foot{color:var(--muted);font-size:.85em;margin-top:2em}
"""


def _e(t):
    return html.escape(str(t if t is not None else ""))


TREND_WEEKS = 6


def _vfmt(v, pct):
    if v is None:
        return "<span class='s'>\u2014</span>"
    return "{:.0f}%".format(v) if pct else "{:.0f}".format(v)


# Megan 2026-11-13: colour along the line by how good each week was — the
# row's lowest weeks red, the middle orange, its best weeks green. Every
# vital here is higher-is-better. The arrow + words still say the direction.
LOW, MID, HIGH = "#c0392b", "#e08a00", "#1f8a4c"
_SPARK_N = [0]


def _mix(a, b, t):
    a = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#{:02x}{:02x}{:02x}".format(*[round(x + (y - x) * t)
                                          for x, y in zip(a, b)])


def _heat(t):
    """0 = the row's worst week (red) .. 1 = its best (green)."""
    t = max(0.0, min(1.0, t))
    return _mix(LOW, MID, t / 0.5) if t < 0.5 else _mix(MID, HIGH,
                                                          (t - 0.5) / 0.5)


def _spark(points, pct, way="steady"):
    """Inline SVG line, red at the row's low weeks, orange in the middle,
    green at its best (a vertical gradient on the stroke). The latest week
    is the big dot. Each point carries a native hover tooltip."""
    W, H, P = 132, 34, 5
    vals = [v for _l, v in points if v is not None]
    if len(vals) < 2:
        return "<span class='s'>not enough weeks</span>"
    lo, hi = min(vals), max(vals)
    flat = hi == lo
    span = (hi - lo) or 1
    n = len(points)
    xy = []
    for i, (lab, v) in enumerate(points):
        x = P + i * (W - 2 * P) / (n - 1)
        if v is None:
            y = None
        elif flat:
            y = H / 2
        else:
            y = H - P - (v - lo) / span * (H - 2 * P)
        xy.append((x, y, lab, v))
    segs, cur = [], []
    for x, y, _l, _v in xy:
        if y is None:
            if len(cur) > 1:
                segs.append(cur)
            cur = []
        else:
            cur.append("{:.1f},{:.1f}".format(x, y))
    if len(cur) > 1:
        segs.append(cur)
    _SPARK_N[0] += 1
    gid = "g{}".format(_SPARK_N[0])
    # A week-on-week flat line has no best or worst: one orange.
    stroke = MID if flat else "url(#{})".format(gid)
    out = ["<svg class='spark' viewBox='0 0 {0} {1}' width='{0}' height='{1}' "
           "role='img' aria-label='trend'>".format(W, H)]
    if not flat:
        out.append("<defs><linearGradient id='{}' gradientUnits='userSpaceOnUse'"
                   " x1='0' y1='{}' x2='0' y2='{}'><stop offset='0' "
                   "stop-color='{}'/><stop offset='.5' stop-color='{}'/>"
                   "<stop offset='1' stop-color='{}'/></linearGradient></defs>"
                   .format(gid, H - P, P, LOW, MID, HIGH))
    for seg in segs:
        out.append("<polyline points='{}' fill='none' stroke='{}' "
                   "stroke-width='2.5' stroke-linejoin='round' "
                   "stroke-linecap='round'/>".format(" ".join(seg), stroke))
    last = max(i for i, p in enumerate(xy) if p[1] is not None)
    for i, (x, y, lab, v) in enumerate(xy):
        if y is None:
            continue
        fill = MID if flat else _heat((v - lo) / span)
        out.append("<circle cx='{:.1f}' cy='{:.1f}' r='{}' fill='{}' "
                   "stroke='#fff' stroke-width='1.5'><title>Week ending {}: {}"
                   "</title></circle>".format(x, y, 4 if i == last else 2.8,
                                               fill, lab,
                                               html.unescape(_vfmt(v, pct))))
    out.append("</svg>")
    return "".join(out)


SAME_DAY_KEY = "pct_same_day_stcl"
# The card's own tile, after RTCL: from the bookings pull, not the
# Retention report, so it is added here and never written to the sheet.
CARD_VITALS_AFTER = ("pct_apps_booked_first",
                     (SAME_DAY_KEY, "1st rounds booked for the same day "
                      "as STCL", True))


def _with_same_day(vitals, stats):
    """Each vitals week + that week's same-day-as-STCL share."""
    from automations.applicant_stream_card import stream_stats as S
    weeks, stamp = vitals or ([], None)
    sd = (stats or {}).get("same_day_days") or {}
    if not weeks or not sd:
        return vitals
    # Each vitals week keys on its first day, whichever day the office's
    # AppStream week starts on.
    return ([(d, dict(v, **{SAME_DAY_KEY: S.same_day_week(sd, d)}))
             for d, v in weeks], stamp)


def _card_vitals(V):
    out = []
    for row in V.VITALS:
        out.append(row)
        if row[0] == CARD_VITALS_AFTER[0]:
            out.append(CARD_VITALS_AFTER[1])
    return out


def trend_html(vitals):
    """Page 0: one tile per key vital — latest week, change, and a line of
    the last weeks for a glance at progression. Click a tile for the
    week-by-week numbers. `vitals` is (weeks, stamp) from vitals.read."""
    from automations.applicant_stream_card import vitals as V
    weeks, stamp = vitals or ([], None)
    if not weeks:
        return ("<h2 class='k'>Key vitals</h2><p class='s'>Not pulled yet. "
                "They come from AppStream's Retention Details report, week by week."
                "</p>")
    weeks = weeks[-TREND_WEEKS:]
    # Each week by the Saturday it ENDS on. "Week of 11/8" (the Sunday it
    # starts) read as the week before, so last week looked unpulled
    # (Megan 2026-11-16: "you didn't pull last week, week ending 11/13").
    ends = [d + dt.timedelta(days=6) for d, _v in weeks]
    labs = ["{}/{}".format(e.month, e.day) for e in ends]
    out = ["<h2 class='k'>Key vitals \u00b7 last {} weeks</h2>".format(
        len(weeks)), "<div class='vitals'>"]
    have_sd = any(v.get(SAME_DAY_KEY) is not None for _d, v in weeks)
    for key, label, pct in (_card_vitals(V) if have_sd else V.VITALS):
        latest, delta = V.trend(weeks, key)
        if latest is None:
            way, chg = "steady", "<span class='s'>no data</span>"
        elif delta is None or abs(delta) < (1 if pct else 0.5):
            way = "steady"
            chg = "<span class='steady'>\u2192 steady</span>"
        else:
            way = "up" if delta > 0 else "down"
            chg = "<span class='{}'>{} {}{}</span>".format(
                way, "\u25b2" if delta > 0 else "\u25bc",
                "+" if delta > 0 else "\u2212",
                "{:.0f}{}".format(abs(delta), " pts" if pct else ""))
        pts = [(lab, v.get(key)) for lab, (_d, v) in zip(labs, weeks)]
        # Opened: the weeks left to right, oldest first, each number in the
        # colour of its dot (red = this vital's weakest week, green = best).
        have = [v for _l, v in pts if v is not None]
        lo, hi = (min(have), max(have)) if have else (0, 0)

        def tone(v):
            if v is None:
                return "#6b6b6b"
            return MID if hi == lo else _heat((v - lo) / (hi - lo))
        rows = "".join(
            "<div class='wk{}'><span class='wl'>{}</span>"
            "<b style='color:{}'>{}</b></div>".format(
                " now" if i == len(pts) - 1 else "", lab, tone(v),
                _vfmt(v, pct))
            for i, (lab, v) in enumerate(pts))
        out.append(
            "<details class='vital'><summary><span class='vn'>{}</span>"
            "{}<span class='vv'><b>{}</b>{}</span></summary>"
            "<div class='body'><div class='weeks' style='grid-template-columns:"
            "repeat({}, minmax(0,1fr))'>{}</div></div></details>".format(
                _e(label), _spark(pts, pct, way), _vfmt(latest, pct), chg,
                len(pts), rows))
    out.append("</div><p class='s'>Tap a vital for its week-by-week numbers. "
               "Weeks run Sunday to Saturday, dated by their Sunday. The "
               "change compares the latest week with the 3 before it.</p>")
    return "".join(out)


# Which tab holds each kind of fix (Megan 2026-11-15: "wouldn't these be on
# the templates section"). A <label> for the tab's radio switches tabs with
# no script and no #link.
TAB_OF = {"Templates": ("pg3", "Templates"), "AI Settings": ("pg2", "AI Settings"),
          "AI replies": ("pg2", "AI Settings")}


# Which tab each scorecard line sits on (Megan 2026-11-15).
HUMAN_KEYS = ("who",)                       # + recruiter typing, recruiters
VITALS_KEYS = ("speed", "times", "drivers")
AI_KEYS = ("slots",)
TEMPLATE_KEYS = ("delivery",)


def _by_recruiter(items):
    """Recruiter typing + wording as ONE row per person, their slips inside
    (Megan 2026-11-15: "This should just have 1 per recruiter with their
    breakdown")."""
    # Megan 2026-11-16: the title says WHY this is its own section - these
    # are repeat mistakes, most likely living in a recruiter's saved reply.
    ln = _checked_line("words", "\u270d\ufe0f",
                       "Likely saved replies to fix ASAP",
                       items, [], {"RETAIL SAID"})
    if not ln["items"]:
        return ln
    people = {}
    for i in ln["items"]:
        people.setdefault(i["where"] or "(not recorded)", []).append(i)
    order = sorted(people, key=lambda w: -len(people[w]))
    html_ = []
    for who in order:
        mine = sorted(people[who], key=_rank)
        kinds = collections.Counter(_slip_kind(i) for i in mine)
        html_.append(
            "<details class='drv'><summary><span class='t'>{}</span>"
            "<span class='s'>{} to fix \u00b7 {}</span></summary>"
            "<div class='body'><ul class='acts'>{}</ul></div></details>"
            .format(_e(who), len(mine), _e(", ".join(
                "{} {}".format(n, k) for k, n in kinds.most_common())),
                "".join("<li><details><summary>{}</summary><div class='body'>"
                        "{}</div></details></li>".format(
                            _e(_slip_kind(i).capitalize()), _fix_body(i))
                        for i in mine)))
    ln["items"] = []
    html_.insert(0, "<p class='note'>These mistakes went out over and over "
                 "(a typo to 3 or more people, or a house rule in 4 or more "
                 "texts), so they most likely live in a recruiter's saved "
                 "reply. Fix the saved copy once and it stops everywhere. "
                 "One-off mistakes are on each recruiter's own scorecard "
                 "below.</p>")
    ln["extra_html"] = "".join(html_)
    ln["short"] = "{} to fix across {} {}".format(
        sum(len(v) for v in people.values()), len(people),
        "person" if len(people) == 1 else "people")
    return ln


def _slip_kind(i):
    """'spelling', 'missing space', 'sent the wrong office address' ..."""
    t = i.get("title") or ""
    return (t.split(" \u2014 ")[0] or i["kind"]).strip().lower()


def _line_html(ln):
    """One scorecard line as a tap-to-open row."""
    out = ["<details><summary><span class='dot' style='background:{}'>"
           "</span><span class='row'><span class='t'>{} {}</span>"
           "<span class='s'>{}</span></span></summary><div class='body'>"
           .format(DOT[ln["dot"]], ln["icon"], _e(ln["title"]),
                   "" if ln.get("quiet") else _e(ln["short"]))]
    if ln["text"]:
        out.append("<p class='why'>{}</p>".format(_e(ln["text"])))
    out.append(_facts(ln["facts"]))
    out.append(ln.get("extra_html") or "")
    out.append(_fixes_html(ln.get("fixes")))
    if ln["items"]:
        out.append("<ul class='acts'>")
        for i in sorted(ln["items"], key=_rank):
            out.append("<li><details><summary>{}</summary><div class='body'>"
                       "{}</div></details></li>".format(
                           _e(i["action"]), _fix_body(i) + _tab_link(i)))
        out.append("</ul>")
    out.append("</div></details>")
    return "".join(out)


# ⟦…⟧ in a summary or to-do line is drawn red (Megan 2026-11-15: "Only 22%
# ... same day now - put this in red").
def _red(x):
    return _e(x).replace("\u27e6", "<b class='redx'>").replace(
        "\u27e7", "</b>")


def _lines_html(card, keys, title, lead=None):
    lines = {ln["key"]: ln for ln in card["lines"]}
    got = [lines[k] for k in keys if k in lines]
    if not got:
        return ""
    box = ""
    if lead:
        head, pts = lead
        box = "<div class='advice'><b>{}</b><ul>{}</ul></div>".format(
            _e(head), "".join("<li>{}</li>".format(_red(x)) for x in pts))
    return "<h2 class='k'>{}</h2>{}{}".format(
        _e(title), box, "".join(_line_html(ln) for ln in got))


def _todo_html(card):
    """The 'Fix these first' tab (Megan 2026-11-15: "we should have like a
    fix these first tab")."""
    if not card["todo"]:
        return ("<h2 class='k'>Fix these first</h2><p class='s'>Nothing "
                "urgent this week.</p>")
    out = ["<h2 class='k'>Fix these first</h2><p class='s'>The few things "
           "that will help most this week. Tap one to see why and how.</p>"
           "<div class='top'>"]
    lines = {ln["key"]: ln for ln in card["lines"]}
    for n, t in enumerate(card["todo"], start=1):
        out.append("<details><summary><span class='num'>{}</span>"
                   "<span class='t'>{}</span></summary><div class='body'>"
                   .format(n, _red(t["text"])))
        if t["item"]:
            out.append(_fix_body(t["item"]) + _tab_link(t["item"]))
        else:
            ln = lines.get(t["line"]) or {}
            out.append("<p class='why'>{}</p>{}{}".format(
                _e(ln.get("text", "")), _facts(ln.get("facts")),
                _fixes_html(ln.get("fixes"))))
        out.append("</div></details>")
    out.append("</div>")
    out.append(_heads_up_html(card))
    return "".join(out)


def _heads_up_html(card):
    """Orange notes: worth knowing, not a fix (Megan 2026-11-17, the retail
    ad title: "it should just orange flag ... because they're still going
    to post the retail ads")."""
    notes = [i for ln in card["lines"] for i in ln["items"]
             if i["kind"] == "RETAIL TITLE"]
    if not notes:
        return ""
    out = ["<div class='headsup'>"]
    for i in notes:
        out.append("<details><summary><span class='hu'>Heads up</span>"
                   "<span class='t'>{}</span></summary><div class='body'>{}"
                   "</div></details>".format(_e(i["title"]), _fix_body(i)))
    out.append("</div>")
    return "".join(out)


def _tab_link(i):
    tab = TAB_OF.get(i.get("source"))
    if not tab:
        return ""
    return ("<p><label class='go' for='{}'>See it on the {} tab \u2192</label>"
            "</p>".format(*tab))


def _marked_text(text, mark):
    """`text` escaped, with the first `mark` in red (Megan 2026-11-15:
    "this should highlight red what the issue is")."""
    if not mark or mark not in text:
        return _e(text)
    a = text.index(mark)
    return "{}<mark>{}</mark>{}".format(
        _e(text[:a]), _e(mark), _e(text[a + len(mark):]))


def _fix_body(i):
    out = []
    if i.get("found"):
        if i.get("source") == "Recruiter texts":
            out.append("<div class='says'>{}</div>".format(
                _marked_text(i["found"], i.get("mark"))))
        else:
            out.append("<div class='found'>{}</div>".format(_e(i["found"])))
    if i.get("why"):
        out.append("<p class='why'><b>Why:</b> {}</p>".format(_e(i["why"])))
    if i.get("owner"):
        out.append("<p class='owner'><b>Who fixes it:</b> {}</p>".format(
            _e(i["owner"])))
    if i.get("replies"):
        out.append("<b>Not set up yet:</b><ol class='replies'>{}</ol>".format(
            "".join("<li value='{}'><b>{}</b>{}</li>".format(
                n, _e(name), SP.options_html(F.reply_versions(name, msg),
                                             F.reply_link(name)))
                for n, name, msg in i["replies"])))
    rec = F.recommend(i)
    if rec:
        out.append("<p class='why'><b>We'd recommend:</b> {}</p>".format(
            _red(rec)))
    link = F.howto(i)
    if link:
        out.append("<p><a class='opts-link' href='{}' target='_blank' "
                   "rel='noopener'>{} \u2197</a></p>".format(
                       _e(link[1]), _e(link[0])))
    return "".join(out)


def _facts(facts):
    if not facts:
        return ""
    def cell(v):
        # A value can be [(text, tone)] parts, each coloured by its tone.
        if isinstance(v, list):
            return "".join(
                "<b style='color:{}'>{}</b>".format(TONE[t], _e(x)) if t
                else _e(x) for x, t in v)
        return _e(v)
    # A None between rows starts a new group; groups alternate shading
    # (Megan 2026-11-15: "color code these sections ... different shading").
    rows, g, grouped = [], 0, None in facts
    for f in facts:
        if f is None:
            g += 1
            continue
        k, v = f
        rows.append("<tr{}><td>{}</td><td>{}</td></tr>".format(
            " class='g{}'".format(g % 4) if grouped else "", _e(k), cell(v)))
    return "<table{}>{}</table>".format(
        " class='grouped'" if grouped else "", "".join(rows))


def _scope_css(css, scope):
    """Prefix every selector of a stylesheet with `scope`, so a recruiter's
    full scorecard can sit inside this page without restyling it."""
    css = re.sub(r"@media[^{]+\{([^{}]*\{[^{}]*\})*\s*\}", "", css)
    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        sels = []
        for s in sel.split(","):
            s = s.strip()
            if not s:
                continue
            sels.append(scope if s == "body" else "{} {}".format(scope, s))
        out.append("{}{{{}}}".format(",".join(sels), body))
    return "\n".join(out)


def render(card, scorecard_css=""):
    L = []
    add = L.append
    span = card.get("span")
    sub = "Office {}".format(_e(card["office"]))
    if span:
        # Weeks end on Saturday, like AppStream (Megan 2026-11-16). The
        # raw first/last interview dates ("10/5 – 11/13") read as a week
        # ending Friday, so the newest week looked missing.
        def _sat(d):
            return d + dt.timedelta(days=(5 - d.weekday()) % 7)
        a, b = _sat(span[0]), _sat(span[1])
        n = (b - a).days // 7 + 1
        # No %-m: it does not exist on Windows.
        sub += " · {} week{} ending {}/{} – {}/{}".format(
            n, "" if n == 1 else "s", a.month, a.day, b.month, b.day)
    add("<!doctype html><html><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Applicant Stream Card {}</title><style>{}{}</style></head>"
        "<body>".format(_e(card["office"]), CSS + SP.CSS + CH.CSS,
                        _scope_css(scorecard_css, ".sc")))
    add("<h1>Applicant Stream Grade Card</h1>")
    add("<div class='sub'>{}</div>".format(sub))
    if card.get("stale"):
        add("<div class='stale'>⚠ Old data: {} — re-pull before "
            "sending.</div>".format(_e(", ".join(
                f["what"].split(" (")[0] for f in card["stale"]))))
    # Page 2 (Megan 2026-11-13): what AppStream is set to. Radio tabs, so the
    # switch works with no script and no #links (dead in the app pane).
    # Trend first (Megan 2026-11-13: "a 'trend' section as the 1st page").
    # Megan 2026-11-15: AppStream setup split into AI Settings + Templates,
    # each tab showing its own flag count.
    setup = card.get("setup")

    def _tab(n):
        return " <span class='fl'>\u2691 {}</span>".format(n) if n else ""
    add("<input type='radio' name='pg' id='pg0' checked>"
        "<input type='radio' name='pg' id='pg1'>"
        "<input type='radio' name='pg' id='pg2'>"
        "<input type='radio' name='pg' id='pg3'>"
        "<input type='radio' name='pg' id='pg4'>"
        "<div class='tabs'><label for='pg0'>Vitals</label>"
        "<label for='pg4'>Fix these first{}</label>"
        "<label for='pg1'>Human Grade Card</label>"
        "<label for='pg2'>AI Settings{}{}</label>"
        "<label for='pg3'>Templates{}</label></div>"
        "<div class='page0'>{}</div>"
        "<div class='page4'>{}</div>"
        "<div class='page1'>".format(
            " <span class='fl'>{}</span>".format(len(card["todo"]))
            if card["todo"] else "",
            _tab(SP.flag_total(setup, SP.AI_PARTS)),
            " <span class='fl'>not set up</span>" if SP.no_ai(setup)
            else "",
            _tab(SP.flag_total(setup, SP.TEMPLATE_PARTS)),
            trend_html(card.get("vitals"))
            + _lines_html(card, VITALS_KEYS, "Bookings and show-ups",
                          card.get("advice"))
            + CH.html(card.get("changes"), card.get("vitals")),
            _todo_html(card)))


    # Megan 2026-11-15: the Human Grade Card grades PEOPLE. Template and AI
    # setup items live on their own tabs (each flag is already shown there,
    # next to the thing it's about); booking timing goes on Vitals.
    lines = {ln["key"]: ln for ln in card["lines"]}
    human = [lines[k] for k in HUMAN_KEYS if k in lines]
    words = lines.get("words")
    if words:
        # People only: "AI Messaging" is the AI's own sender, not a person.
        mine = [i for i in words["items"]
                if i.get("source") == "Recruiter texts"
                and (i.get("where") or "").strip().lower() != "ai messaging"]
        human.append(_by_recruiter(mine))
    add("<h2 class='k'>Your scorecard</h2>")
    for ln in human:
        add(_line_html(ln))

    rc = next((ln for ln in card["lines"] if ln["key"] == "recruiters"), None)
    if rc:
        add("<h2 class='k' id='rcl'>Recruiters — tap a name</h2>")
        people = rc.get("people") or []
        if not people:
            add("<p class='s'>{}</p>".format(_e(rc["short"])))
        # Megan 2026-11-12: "names in blue, super simple bolded list ...
        # 2 columns ... with just their overall score", sorted A to D.
        # Each name is a <details>: click opens their full scorecard right
        # there, across both columns. No links or script, so it works in
        # any viewer (the old #anchor version did nothing in the app pane).
        if people:
            order = "ABCDF"
            people = sorted(people, key=lambda r: order.find(
                r["grade"]) if r["grade"] in order else len(order))
            add("<div class='names'>")
            for r in people:
                add("<details class='rc'><summary><span class='grade g-{0}'>"
                    "{0}</span>{1}</summary><div class='sc'>{2}</div>"
                    "</details>".format(
                        _e(r["grade"]), _e(r["name"]),
                        r.get("body") or "<p class='s'>Booked {} \u00b7 "
                        "showed {}</p>".format(_e(r["booked"]),
                                               _e(r["retention"]))))
            add("</div>")

    if card.get("sources"):
        add("<details class='foot'><summary>Where the numbers come from"
            "</summary><div class='body'><table>")
        for f in card["sources"]:
            add("<tr><td>{}</td><td>{}</td></tr>".format(
                _e(f["what"]),
                "{}/{}/{}".format(f["when"].month, f["when"].day,
                                  f["when"].year)
                if f["when"] else "date unknown"))
        add("</table><p class='s'>Read-only. Grey means not checked, never "
            "passed.</p></div></details>")
    add("</div><div class='page2'>")
    add(_lines_html(card, AI_KEYS, "At a glance"))
    add(SP.render_ai(setup))
    add("</div><div class='page3'>")
    if card.get("grading"):
        # What the template checks grade against (moved off the Human
        # Grade Card, Megan 2026-11-15).
        add("<div class='truth'><b>Make sure these are correct.</b> This is "
            "what we check your templates against.<table>")
        for row in card["grading"]:
            label, value = row[0], row[1]
            add("<tr><td>{}</td><td>{}</td></tr>".format(
                _e(label), _e(value) if value else "<i>not on file</i>"))
        add("</table></div>")
    add(_lines_html(card, TEMPLATE_KEYS, "At a glance"))
    add(SP.render_templates(setup))
    add("</div>{}</body></html>".format(SP.COPY_JS))
    return "\n".join(L)
