"""One PDF per interviewer per day: page 1 = her overall grade, then a tab (page) per interview.

Megan, 2026-12-09: "1 PDF with a 'tab' for each interview done and then the 1st
page be an overall grade". The tabs are a row of links across the top of every
page (Overall · 1 · 2 · 3 ...) plus the PDF's own bookmarks, so the sidebar of
any PDF viewer lists them too. Every link works: the tab row, the interview
list on page 1, each timestamp (@06:12 -> that moment of the recording), the
full audit doc and the recording.

Built from what run.py already has for the day (meeting, result, skipped
reason): no extra reads, no AI. Rendered with the same headless Chromium the
other picture/PDF reports use; any failure returns None and run.py posts the
old text replies instead.

Megan, 2026-12-09: "nice to look at with good colors" -- the cream + gold of the
sales boards she likes, a score ring -- and written to
"you": the interviewer reads it herself. The audit notes say "she"; they are
turned to "you" here, word for word otherwise (no AI, nothing regraded).
"""
from __future__ import annotations

import datetime as dt
import html
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from automations.first_round_scorecards import appstream, fathom, grade, script_doc

_TS = re.compile(r"@(\d{1,2}):(\d{2})(?::(\d{2}))?")
# One colour scale for every score and percentage in the PDF -- the tabs, the
# rings, the tiles (Megan, 2026-12-09: "they all line up", "on every single
# one"): under 50 red, 50-59 orange, 60-89 yellow, and green only at 90+, so it
# matches the "Interviews at 90+" tile. Red is solid with white text so it never
# reads as the orange ("too close together").
# (from, tab background, tab text, tile background, tile text, solid fill for
#  meters, the ring + number on the blue header)
SCORE_SCALE = [(0, "#d63a2f", "#ffffff", "#fbdcd8", "#b3261e", "#d63a2f", "#ff6b5e"),
               (50, "#ffad4d", "#5a2a00", "#ffe6c7", "#a14f00", "#ff9a2e", "#ffa53d"),
               (60, "#f8e391", "#5c4600", "#fbf1c7", "#7a5c00", "#e8b923", "#ffd84a"),
               (90, "#bfe6c8", "#14532d", "#dff2e4", "#1d6b3d", "#2f9e5f", "#7fe0a6")]


def _step(score: float) -> Tuple[str, ...]:
    return next(x for x in reversed(SCORE_SCALE) if score >= x[0])


def _pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}%" if whole else "—"


def _pct_style(part: int, whole: int) -> str:
    """A tile on SCORE_SCALE by its percentage: 64% is yellow like a 64 score."""
    st = _step(100 * part / whole if whole else 0)
    return f"background:{st[3]};color:{st[4]};--solid:{st[5]}"


_must_style = _scale_style = _pct_style     # Must-dos done, Interviews at 90+


# "What to fix first" bars (Megan, 2026-12-09): the colour follows how many
# interviews had the miss -- yellow when it's rare, through orange, to red when
# it happened in every one. Never green: a miss is still wrong ("maybe not that
# green because it's still incorrect"). Red flag or must-do doesn't change it.
HEAT = [(0.0, (232, 194, 58)), (1 / 3, (230, 161, 42)), (2 / 3, (224, 112, 42)),
        (1.0, (198, 47, 34))]


# "Your 3 for tomorrow" (Megan, 2026-12-09): the 3 misses that matter most for
# 2nd rounds showing up, so she isn't handed everything at once. The 12/5 study
# (output/1st-round-grade-vs-show-2026-12-05/FULL-SCOPE.md) found two things on
# a 1st round tied to show-up: booking them for tomorrow with a firm close (#14,
# #17 -- the wrap-up) and telling them it's OK to cancel (#12). No other item
# predicted show-up (#15), so after those two: most-missed first, a red flag
# winning a tie.
SHOWUP_FIRST = ("wrap_up", "cancel_ok")
FOCUS = {
    # Megan, 12/9: pre-prep them to come in tomorrow -- say why, link the script.
    # Never worded as a promise: the script is "IF you're selected ... we'll aim
    # for tomorrow" (Megan: "we're not necessarily giving them a guarantee").
    "wrap_up": ("Prep them for tomorrow, if they're selected",
                "Go through the wrap-up: if they're selected, the call comes before 5pm and we aim "
                "for tomorrow. Ask morning or afternoon, and say what to wear and bring."),
    # Megan, 12/9: on the 1st round we only ask morning or afternoon -- no time is
    # offered, so cancelling or rescheduling should never come up
    "cancel_ok": ("Never say it's OK to cancel or reschedule",
                  "On the 1st round we only ask if morning or afternoon is better. No time is set "
                  "yet, so cancelling or rescheduling shouldn't come up."),
    "pay": ("Explain all the pay", "Entry-level weekly pay, the assistant manager salary, and executive pay."),
    "pushed_to_2nd": ("Answer it on this call",
                      "Never push a question off to management or the 2nd interview. We're the HR team: "
                      "we have the answers."),
    "off_script_pay": ("Say the pay like the script", "Use the script's numbers, word for word."),
    "base_pay": ("Never talk about a base pay",
                 "Present the pay for every level the way the script lays it out."),
    "nine_to_five": ("Never say 9-5", "Full time, day shifts, 40+ hours, some Saturdays."),
    "mon_fri": ("Mention Saturdays", "Never say Monday to Friday only."),
    "retail": ("Not in a store", "It's face to face with customers, never inside a retail store."),
    "office_job": ("Not an office job", "It's in person, face to face with customers."),
    "schedule": ("Read the schedule part", "Full time, in person, day shifts, 40+ hours, some Saturdays."),
    "management": ("Say the management goal",
                   "Their own team within 6-8 months, after learning the whole management training "
                   "program from the ground up."),
    "commute": ("Check the commute", "Say where the office is and ask if that commute works every day."),
    "check_ins": ("Ask the check-ins", "Does this fit what you want? Is the pay OK? Does the schedule work?"),
}


# The "why" under a focus point, by the card's lead item (Megan, 12/9: "that way
# we have a why behind what we're saying").
WHY = {
    # FULL-SCOPE.md #5: next day 65% vs later 42% (2nd rounds 9/28-11/28)
    "wrap_up": ("💡", "Why: set the expectation right out the gate. Get tomorrow in their head so "
                      "they're already planning to come in if they're selected. Next-day 2nd interviews "
                      "show up 65% of the time, vs 42% when booked further out."),
    "pay": ("💡", "Why: these numbers are approved by the management team. When someone leaves the "
                  "1st round with questions about pay, fewer show up to the 2nd round, and the ones who "
                  "come in are already on the defense."),
    "management": ("💡", "Why: 6-8 months keeps it believable, not too good to be true, and explains why "
                         "everyone starts at the ground level. Talking growth and opportunity keeps them "
                         "from fixating on the entry-level role and getting turned off."),
}
# Megan, 12/9
WHY["pushed_to_2nd"] = ("💡", "Why: an applicant who walks away with unanswered questions goes into the 2nd "
                             "interview skeptical, and that doesn't set it up right. We have all the "
                             "answers; we just need to be on point knowing them, so we deliver them "
                             "correctly and accurately to the candidate.")
WHY["base_pay"] = ("💡", "Why: when the pay for every level is presented the way the script lays it out, "
                        "the base-pay question doesn't come up.")
WHY["schedule"] = ("💡", "Why: a schedule is basic interview info at any company. It sets the right "
                        "expectations: full time, and some weekends.")
WHY["nine_to_five"] = ("💡", "Why: we're not a 9-5. Saying it sets the wrong expectations.")
WHY["mon_fri"] = ("💡", "Why: it's 40 hours a week with some weekend work. Say the schedule the way the "
                       "script lays it out and you won't be on the defense.")
WHY["retail"] = ("💡", "Why: we're not in a store. It's always face to face with customers, and the "
                      "pitch says so. Stay on script and this won't come up.")
WHY["office_job"] = ("💡", "Why: it isn't true. It might get them hired, but once they find out it's "
                          "door to door it's a huge turnoff, bad press for the company, and an "
                          "inaccurate picture of the job.")
WHY["commute"] = ("💡", "Why: be clear on where our office is. It's in the script, so staying on it "
                       "answers the question before they ask.")
WHY["check_ins"] = ("💡", "Why: so we're not just talking at the applicant. Check-ins turn it into a "
                         "conversation and start building a relationship.")
WHY["cancel_ok"] = ("💡", "Why: being that flexible makes us look flaky.")
WHY["off_script_pay"] = WHY["pay"]      # same part of the script, same why

# Valentina's new script (Megan 2026-12-14, grade.NEW): its own parts, and the
# shared items said the way the new script says them. The whys for the new
# parts are drafts from the script itself, for Megan to reword.
FOCUS.update({
    "intro": ("Do the whole intro",
              "Your name, what today looks like, and that the next step is a one-on-one where "
              "they get the schedule, pay and day-to-day."),
    "chit_chat": ("Take 5-7 minutes to get to know them",
                  "Where they're joining from, the weekend (you go first), the best job they've had, "
                  "and what stood out on our website or social media."),
    "strengths": ("Ask each person about strengths and leading",
                  "By name: their biggest strength in a program like this, then one question about "
                  "leading, from their resume."),
    "looking_for": ("Go over the 4 things we look for",
                    "Work ethic, professionalism, being a good student and a positive attitude, with "
                    "a check after each."),
    "start_date": ("Get everyone's start date",
                   "Before the wrap-up, go around by name: how soon could you start?"),
})
NEW_FOCUS = {**FOCUS,
             "pay": ("Explain all the pay",
                     "Entry-level weekly pay, the management salary, and senior management."),
             "schedule": ("Read the schedule part",
                          "Full time, in person, face to face, 40 hours, some weekend hours."),
             "nine_to_five": ("Never say 9-5", "Full time, 40 hours a week, some weekend hours."),
             "mon_fri": ("Mention the weekend hours", "Never say Monday to Friday only."),
             "check_ins": ("Ask the check-ins",
                           "Could you see yourself progressing? Does the pay line up? Looking for full time?"),
             "pushed_to_2nd": ("Answer what the script covers",
                               "Pay, schedule and where the office is get answered on this call. Only "
                               "the deeper details wait for the one-on-one.")}
WHY.update({
    "intro": ("💡", "Why: it tells them what to expect today, and that pay and schedule details come in "
                    "the one-on-one, so they can relax and get to know you."),
    "chit_chat": ("💡", "Why: it's the relationship-building part of the new script. Getting them talking "
                        "about themselves first turns the call into a conversation."),
    "strengths": ("💡", "Why: it gets each person picturing themselves as a leader in the program, which "
                        "is what the management track is about."),
    "looking_for": ("💡", "Why: it sets the bar before the pay comes up: work ethic, professionalism, "
                          "learning every day and a positive attitude."),
    "start_date": ("💡", "Why: it gets each person thinking about starting, right before you talk about "
                         "tomorrow."),
})


def _fgroup(key: str) -> str:
    """Misses that point at the same part of the script are one focus point
    (Megan, 12/9: "Explain all the pay" + "Say the pay like the script" -- "isn't
    this the same?"): pay, schedule, face to face, the close."""
    return _group((ITEM_LINES.get(key) or [key])[0])


# The script's parts in order, and the graded lines in each (by _fgroup).
# Intro and Q&A have nothing Lucy grades (Megan, 2026-12-09: keep them on the
# chart as "not graded"; grading them waits for her new script). "Pushed to the
# 2nd interview" can happen anywhere, so it sits in no part.
SECTIONS = [("Intro", ()), ("Q&A", ()),
            ("Company background", ("face_to_face", "management", "check_ins")),
            ("Pay structure", ("pay",)), ("Schedule", ("schedule", "commute")),
            ("Wrap up", ("wrap_up",))]
# The new script's parts, in its order (Valentina, grade.NEW). Face to face is
# said in its schedule part, so a retail / office-job flag counts there.
NEW_SECTIONS = [("Intro", ("intro",)), ("Chit-chat", ("chit_chat",)),
                ("Company and growth", ("management", "strengths", "check_ins")),
                ("What we look for", ("looking_for",)), ("Pay", ("pay",)),
                ("Schedule", ("schedule", "commute", "face_to_face")),
                ("Wrap up", ("start_date", "wrap_up"))]

# Megan, 2026-12-09: a short interview = no time was taken to build a
# relationship. Recording length; a recording that started after the intro
# (missed_start) is shorter than the interview, so it isn't flagged. A
# recording with no length (0) isn't flagged either.
# ON from 12/14 at 20 minutes or less (Megan: "let's add a 20min or less
# flag back on"). Flag only, never in the score (Megan 12/9).
SHORT_ON = True
SHORT_MIN = 20
SHORT_WHY = "20 minutes or less means no time was taken to build a relationship."


def _late(r: Dict) -> bool:
    """The recording began after the interview had started, so its length
    is shorter than the interview."""
    # the new script (grade.NEW) also says when the recording started
    return bool(r.get("missed_start") or (
        grade.is_new(r) and (r.get("recording_started") or "at_start") != "at_start"))


def _short(m: Dict, r: Optional[Dict]) -> bool:
    if not (SHORT_ON and r):
        return False
    return not _late(r) and 0 < fathom.minutes(m) <= SHORT_MIN


def _avg_minutes(scored) -> Optional[int]:
    """Megan, 2026-12-14: the average interview length on the overall page,
    to watch them get to 20+ minutes. Leaves out a recording with no length
    or one that started late (shorter than the interview)."""
    mins = [fathom.minutes(m) for m, r, _ in scored if not _late(r) and fathom.minutes(m) > 0]
    return round(sum(mins) / len(mins)) if mins else None


def _section_scores(per: Sequence[Dict]) -> List[Tuple[str, int, int]]:
    """[(part, interviews that got all of it right, interviews where it applies)]."""
    out = []
    new = any(sc.get("script") == grade.NEW for sc in per)
    for name, groups in (NEW_SECTIONS if new else SECTIONS):
        keys = {k for k, _, _ in grade.ALL_ITEMS if _fgroup(k) in groups}
        right = of = 0
        for sc in per:
            counted = set(sc["counted"]) if "counted" in sc else \
                {k for k, _, _ in grade.ITEMS} - set(sc.get("na") or ())
            if not keys & counted:
                continue                       # not in this interview's script
            of += 1
            right += not any(k in keys for k in sc["missed"])
        out.append((name, right, of))
    return out


PART_NAMES = {"wrap_up": "Wrap-up", "pay": "Pay", "management": "Management", "schedule": "Schedule",
              "face_to_face": "Face to face", "commute": "Commute", "check_ins": "Check-ins",
              "pushed_to_2nd": "Pushed to 2nd interview", "intro": "Intro", "chit_chat": "Chit-chat",
              "strengths": "Strengths and leadership", "looking_for": "What we look for",
              "start_date": "Start date"}


def _part_counts(per: Sequence[Dict]) -> Tuple[Counter, Dict[str, Counter]]:
    """Per part of the script: interviews that missed anything in it, and which items."""
    n: Counter = Counter()
    items: Dict[str, Counter] = {}
    for sc in per:
        n.update({_fgroup(k) for k in sc["missed"]})
        for k in sc["missed"]:
            items.setdefault(_fgroup(k), Counter())[k] += 1
    return n, items


def _cap(t: str) -> str:
    return t[:1].upper() + t[1:]


def _next_day(day: dt.date) -> str:
    """When she interviews next: "tomorrow", or "Monday" after a Friday (or a weekend)."""
    return "Monday" if day.weekday() >= 4 else "tomorrow"


def _top3(per: Sequence[Dict], kind: Dict[str, str]) -> List[Tuple[List[str], int]]:
    """[(the items missed in that part, most-missed first), interviews missing any of them]."""
    n, items = _part_counts(per)
    def rank(g: str):
        ks = items[g]
        return (not any(k in SHOWUP_FIRST for k in ks), -n[g],
                not any(kind.get(k) == "red" for k in ks), g)
    out = []
    for g in sorted(n, key=rank)[:3]:
        ks = sorted(items[g], key=lambda k: (k not in SHOWUP_FIRST, -items[g][k], kind.get(k) != "red", k))
        out.append((ks, n[g]))
    return out


# Megan, 2026-12-14: "a 'Your biggest strength' section above the top 3 focus
# so they get a positive - we want to focus on progression the most". The
# must-do she did in the most interviews (never one of her top 3 to fix), and
# when an earlier day is saved, the must-do that jumped the most since then.
# Counted from the grades already made: no AI.
STRENGTH = {"wrap_up": "Prepping them for tomorrow", "pay": "Explaining all the pay",
            "management": "Saying the management goal", "schedule": "Reading the schedule part",
            "commute": "Checking the commute", "check_ins": "Asking the check-ins",
            "face_to_face": "Explaining it's face to face", "intro": "The whole intro",
            "chit_chat": "Getting to know them", "strengths": "Asking about strengths and leading",
            "looking_for": "Going over the 4 things we look for",
            "start_date": "Getting everyone's start date"}
JUMP_MIN = 0.2              # "most improved" = up at least 20 points of the interviews


def _done_counts(per: Sequence[Dict], kind: Dict[str, str]) -> Dict[str, Tuple[int, int]]:
    """{must-do: (interviews that did it, interviews it counted in)}."""
    out: Dict[str, Tuple[int, int]] = {}
    for sc in per:
        for k in sc["counted"]:
            if kind.get(k) == "must" and k in STRENGTH:
                d, n = out.get(k, (0, 0))
                out[k] = (d + (k not in sc["missed"]), n + 1)
    return out


def _strength(per, kind, fixing=()) -> Optional[Tuple[str, int, int]]:
    """(must-do, did it, of) -- the best one that isn't on her list to fix."""
    order = list(STRENGTH)
    got = [(k, d, n) for k, (d, n) in _done_counts(per, kind).items() if d and k not in fixing]
    if not got:
        return None
    return max(got, key=lambda c: (c[1] / c[2], c[2], c[0] in SHOWUP_FIRST, -order.index(c[0])))


def _jump(per, prev_per, kind) -> Optional[Tuple[str, int, int, int, int]]:
    """(must-do, did it, of, did it before, of before) -- the biggest gain."""
    now, before = _done_counts(per, kind), _done_counts(prev_per, kind)
    got = []
    for k, (d, n) in now.items():
        if k in before and d:
            pd, pn = before[k]
            if d / n - pd / pn >= JUMP_MIN:
                got.append((d / n - pd / pn, n, k, d, pd, pn))
    if not got:
        return None
    _, n, k, d, pd, pn = max(got)
    return k, d, n, pd, pn


def _when(prev_day: dt.date, day: dt.date) -> str:
    return f"on {prev_day:%A}" if 0 < (day - prev_day).days < 7 else f"on {prev_day:%b} {prev_day.day}"


def _strength_html(s: Dict, kind: Dict[str, str], fixing, day: dt.date, prev) -> str:
    best = _strength(s["per"], kind, fixing)
    jump = None
    if prev and prev[1]:
        pscored = [grade.score(r) for _, r, why in prev[1] if r and not why]
        jump = _jump(s["per"], pscored, kind) if pscored else None
    if not best and not jump:
        return ""
    out = ['<div class=h3>Your biggest strength</div><div class="strong">']
    if best:
        k, d, n = best
        line = f"You did it in {d} of {n} interview{'' if n == 1 else 's'}."
        if jump and jump[0] == k:        # her best is also her biggest gain: one row
            line += f" 📈 Up from {jump[3]} of {jump[4]} {_when(prev[0], day)}."
            jump = None
        out.append(f'<div class="sr"><div class="si">💪</div><div><b>{html.escape(STRENGTH[k])}</b>'
                   f'<div class="sd">{html.escape(line)}</div></div></div>')
    if jump:
        k, d, n, pd, pn = jump
        out.append(f'<div class="sr"><div class="si">📈</div><div><b>Most improved: '
                   f'{html.escape(STRENGTH[k][:1].lower() + STRENGTH[k][1:])}</b>'
                   f'<div class="sd">{d} of {n} interviews, up from {pd} of {pn} {_when(prev[0], day)}.'
                   '</div></div></div>')
    out.append("</div>")
    return "".join(out)


# the short name under each "What to fix first" bar
BAR_NAMES = {"wrap_up": "Wrap-up", "pay": "Explaining pay", "management": "Management",
             "schedule": "Schedule", "commute": "Commute", "check_ins": "Check-ins",
             "off_script_pay": "Pay off script", "base_pay": "Offered base pay",
             "nine_to_five": "Said 9-5", "mon_fri": "Said Mon-Fri only", "retail": "Said retail store",
             "office_job": "Called it an office job", "cancel_ok": "OK to cancel",
             "pushed_to_2nd": "Pushed to 2nd interview", "intro": "Intro", "chit_chat": "Chit-chat",
             "strengths": "Strengths and leadership", "looking_for": "What we look for",
             "start_date": "Start date"}


def _heat(part: int, whole: int) -> str:
    r = max(0.0, min(1.0, part / whole)) if whole else 0.0
    for (a, ca), (b, cb) in zip(HEAT, HEAT[1:]):
        if r <= b:
            t = (r - a) / (b - a)
            return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb))
    return "#c62f22"


# ---- the words: written to "you" ----------------------------------------------
_QUOTED = re.compile(r'("[^"]*"|“[^”]*”)')
_SUBJ = [(r"\bThe interviewer's\b", "Your"), (r"\bthe interviewer's\b", "your"),
         (r"\bThe interviewer\b", "You"), (r"\bthe interviewer\b", "you"),
         (r"\bShe's\b", "You're"), (r"\bshe's\b", "you're"), (r"\bShe'd\b", "You'd"),
         (r"\bshe'd\b", "you'd"), (r"\bShe\b", "You"), (r"\bshe\b", "you"),
         (r"\bherself\b", "yourself")]
_AGREE = {"is": "are", "was": "were", "has": "have", "does": "do", "doesn't": "don't",
          "isn't": "aren't", "wasn't": "weren't", "hasn't": "haven't", "says": "say",
          "asks": "ask", "gives": "give", "covers": "cover", "mentions": "mention",
          "explains": "explain", "goes": "go", "uses": "use", "tells": "tell", "skips": "skip"}
# "her" before one of these is the person ("encourage her to ..." -> "you to"),
# before anything else it's "your" ("her pitch" -> "your pitch")
_HER_VERB = {"to", "that", "the", "a", "an", "and", "or", "but", "if", "when", "about", "on",
             "in", "at", "for", "with", "from", "by", "so", "how", "what", "why", "it", "back",
             "again", "through", "up", "down", "out", "off", "over", "now", "then", "more",
             "before", "after", "know", "feel", "think", "slow", "keep", "focus", "practice",
             "explain", "say", "ask", "do", "cover", "go", "give", "tell", "read", "use",
             "answer", "mention", "book", "offer", "skip", "check"}


def _you(text: str) -> str:
    """The audit's "she" turned to "you" (Megan, 2026-12-09: "the interviewer
    reads this directly"). Quotes are left alone: they are what was said."""
    def turn(part: str) -> str:
        for pat, to in _SUBJ:
            part = re.sub(pat, to, part)
        part = re.sub(r"\b([Yy]ou)((?: never| only| also| just| still| then| first)?) (" +
                      "|".join(map(re.escape, _AGREE)) + r")\b",
                      lambda m: f"{m.group(1)}{m.group(2)} {_AGREE[m.group(3)]}", part)
        part = re.sub(r"\b([Hh])er\b(\s+(\w+))?",
                      lambda m: (("Y" if m.group(1) == "H" else "y")
                                 + ("ou" if not m.group(3) or m.group(3).lower() in _HER_VERB
                                    else "our") + (m.group(2) or "")), part)
        return part
    return "".join(p if i % 2 else turn(p) for i, p in enumerate(_QUOTED.split(text or "")))


# the script line(s) behind each item: where its "View the script" button lands
ITEM_LINES = {"wrap_up": ["wrap_up"], "check_ins": ["check_ins"],
              "pay": ["pay_entry", "pay_assistant", "pay_executive"],
              "off_script_pay": ["pay_entry", "pay_assistant", "pay_executive"],
              "base_pay": ["pay_entry"], "management": ["management"], "commute": ["commute"],
              "schedule": ["schedule"], "nine_to_five": ["schedule"], "mon_fri": ["schedule"],
              "retail": ["face_to_face"], "office_job": ["face_to_face"], "cancel_ok": ["wrap_up"]}
# the new script's (grade.NEW): face to face is in its schedule part, its pay
# lines are management / senior management, and its own parts have their spot
NEW_ITEM_LINES = {**ITEM_LINES,
                  "pay": ["pay_entry", "pay_manager", "pay_senior"],
                  "off_script_pay": ["pay_entry", "pay_manager", "pay_senior"],
                  "retail": ["schedule"], "office_job": ["schedule"]}
for _k in ("intro", "chit_chat", "strengths", "looking_for", "start_date"):
    ITEM_LINES[_k] = NEW_ITEM_LINES[_k] = [_k]
# every spot on the new script page, in its order
NEW_ORDER = ["intro", "chit_chat", "company", "management", "check_ins", "strengths",
             "looking_for", "pay_entry", "pay_manager", "pay_senior", "schedule", "commute",
             "start_date", "wrap_up"]


def _skey(r: Optional[Dict]) -> str:
    """Whose script page an interview points at: grade.NEW, or its office."""
    return grade.NEW if grade.is_new(r or {}) else ((r or {}).get("script_office") or "")


def _lines_of(key: str, skey: str) -> List[str]:
    return (NEW_ITEM_LINES if skey == grade.NEW else ITEM_LINES).get(key, [])


def _spots(skey: str) -> List[str]:
    """The script's graded spots, in order."""
    if skey == grade.NEW:
        return list(NEW_ORDER)
    return [k for k, _ in grade.build(skey)["portions"]]


def _focus(skey: str) -> Dict:
    return NEW_FOCUS if skey == grade.NEW else FOCUS


PORTION_NAMES = {"face_to_face": "Face to face", "management": "Management",
                 "pay_entry": "Pay: entry level", "pay_assistant": "Pay: assistant manager",
                 "pay_executive": "Pay: executive manager", "schedule": "Schedule",
                 "commute": "Commute", "check_ins": "Check-ins", "wrap_up": "Wrap-up",
                 "pay_manager": "Pay: management salary", "pay_senior": "Pay: senior management",
                 "company": "Company and growth", "intro": "Intro", "chit_chat": "Chit-chat",
                 "strengths": "Strengths and leadership", "looking_for": "What we look for",
                 "start_date": "Start date"}


def _pname(key: str) -> str:
    return PORTION_NAMES.get(key) or key.replace("_", " ").capitalize()


def _sid(office: str, key: str) -> str:
    """Where a script line sits on the "Your script" page."""
    return "script-" + (re.sub(r"[^a-z0-9]+", "-", office.lower()).strip("-") or "std") + "-" + key


def _portion_kinds(r: Dict) -> Dict[str, str]:
    """{script line: "missed" | "words"} for one interview, in script order.
    missed = a missed item's line(s) or a skipped line; words = said, but with
    the wrong words ("six months" for "6-8 months"). Check-ins that passed
    aren't either, whatever the wording (Megan, 2026-12-09)."""
    s = grade.score(r)
    sk = _skey(r)
    missed, words = set(), {g[0] for g in grade.verbiage(r)}
    for k in s["missed"]:
        missed.update(_lines_of(k, sk))
    missed.update(g[0] for g in grade.skipped(r))
    if ((r.get("items") or {}).get("check_ins") or {}).get("happened"):
        missed.discard("check_ins")
        words.discard("check_ins")
    return {k: ("missed" if k in missed else "words")
            for k in _spots(sk) if k in missed | words}


def _portion_misses(r: Dict) -> List[str]:
    """The script lines this interview got wrong, in script order."""
    return list(_portion_kinds(r))
_NEG = re.compile(r"\b(never|didn'?t|did not|not|no|none|instead of|only|missing|left out|"
                  r"skipped|without|wrong|forgot|ended before)\b", re.I)


def _breakdown(note: str) -> Tuple[List[str], List[str]]:
    """The audit's note, one line per point: (what went wrong, what you did
    right). Same words, nothing re-graded (Megan, 2026-12-09: "clean up
    verbiage, not regrade"). "The script says..." goes: the Say-this box has it."""
    note = re.sub(r"\s+", " ", note or "").strip()
    sents = re.split(r'(?<=[.!?])\s+(?=[A-Z"“])', note) if note else []
    bad, good = [], []
    for t in sents:
        if re.match(r"(?i)the script (says|calls for)", t):
            continue
        # "You asked X, but never asked Y" -> one right, one wrong
        for i, piece in enumerate(re.split(r",? but (?=[a-z])", t, maxsplit=1)):
            piece = piece.strip().rstrip(".") + "."
            if i and not piece[0].isupper():
                piece = "You " + piece
            (bad if _NEG.search(piece) else good).append(piece)
    return bad, good


def _start_text(m: Dict, tz: str = "") -> str:
    """The interview's clock. An uploaded file without its own start time
    (uploaded.py) shows the booked slot, or no clock at all."""
    if m.get("time_known", True) or m.get("scheduled_ct"):
        return _clock(fathom.start_ct(m)) + tz
    return "Uploaded"


def _clock(t: dt.datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0")          # no %-I: breaks on Windows


def _linked(text: str, share: str) -> str:
    """Escape, and turn every '@12:29' into a link to that moment."""
    def go(m):
        h, mi, se = m.group(1), m.group(2), m.group(3)
        secs = int(h) * 3600 + int(mi) * 60 + int(se) if se else int(h) * 60 + int(mi)
        return f'<a class="ts" href="{html.escape(share)}?timestamp={secs}">{m.group(0)}</a>'
    return _TS.sub(go, html.escape(text or "")) if share else html.escape(text or "")


def _who(result: Optional[Dict], most: int = 0) -> str:
    names = [a for a in (result or {}).get("applicants") or [] if a.strip()]
    if most and len(names) > most:
        return ", ".join(names[:most]) + f" +{len(names) - most}"
    return ", ".join(names)


def _kind() -> Dict[str, str]:
    return {key: k for key, _, k in grade.ALL_ITEMS}


def _title(key: str, kind: str) -> str:
    what = grade.SHORT.get(key, key)
    return (what[0].upper() + what[1:]) if kind == "red" else "Missed: " + what


# ---- the numbers -------------------------------------------------------------
def summary(rows: Sequence[Tuple[Dict, Optional[Dict], str]]) -> Dict:
    """Overall grade for the day: average score, red flags, must-dos, and how
    many interviews each miss happened in (most common first)."""
    scored = [(m, r, grade.score(r)) for m, r, why in rows if r and not why]
    n = len(scored)
    misses: Counter = Counter()
    for _, _, s in scored:
        misses.update(s["missed"])
    return {
        "n": n,
        "not_scored": len(rows) - n,
        "avg": round(sum(s["score"] for *_, s in scored) / n) if n else None,
        "red_hit": sum(s["red_hit"] for *_, s in scored),
        "n_red": sum(s["n_red"] for *_, s in scored),
        "musts_done": sum(s["musts_done"] for *_, s in scored),
        "n_must": sum(s["n_must"] for *_, s in scored),
        "clean": sum(1 for *_, s in scored if s["score"] >= 90),
        "short": sum(1 for m, r, _ in scored if _short(m, r)),
        "avg_min": _avg_minutes(scored),
        "misses": misses.most_common(),
        "per": [s for *_, s in scored],
    }


# ---- the page ------------------------------------------------------------------
CSS = """
/* VOICE work: a report card the interviewer reads about her own day
   IDEA the house sales board: cream paper, gold, an espresso header bar
   PICTURE the score ring + the three figure tiles
   COLOUR cream #fbf6ea, espresso #2e2219, gold #c9a13b, green/amber/coral for the bands
   TYPE Georgia for names and big numbers + the system sans for text
   LAYOUT header bar, three figure tiles, then the lists; one page per interview */
@page { size: 6.5in 13.5in; margin: 0.35in; }   /* = PAGE_W x PAGE_H and render()'s margins */
:root { color-scheme: light; }
* { box-sizing: border-box; min-width: 0; }
body { margin: 0; background: #fff; color: #2b2117; font: 11pt/1.45 -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif; }
a { color: #1c5d99; text-decoration: none; font-weight: 600; }
a.ts { font-size: 9pt; color: #9a6b0a; background: #fbf1d8; padding: 0 4px; border-radius: 4px; white-space: nowrap; }
.page { page-break-after: always; }
.page:last-child { page-break-after: auto; }
.tabs { display: flex; flex-wrap: wrap; gap: 5px; margin-bottom: 9px; }
.tabs a { font-size: 8.5pt; padding: 4px 10px; border-radius: 999px; background: #f6eedb; color: #5c4826; font-weight: 600; border: 2px solid transparent; display: inline-flex; align-items: center; gap: 5px; white-space: nowrap; }
.tabs a.on { background: #f2c14e; color: #2b2117; }
.tabhint { font-size: 8.5pt; color: #9a7a3c; font-weight: 600; margin: -5px 0 8px; }
.tabs .sc { font-weight: 800; }
.tabs a.on { border-color: #2b2117; }
.tabs a[href="#overall"].on, .tabs a.script.on { border-color: transparent; }
/* Megan, 2026-12-09: not brown, not washed-out cream -- a blue bar */
.head { background: linear-gradient(135deg, #1f4e8c, #173a6b); color: #dbe7f6; padding: 13px 20px; border-radius: 16px; display: flex; justify-content: space-between; align-items: center; gap: 18px; }
.head .kick { font-size: 9pt; color: #ffd27a; font-weight: 700; }
.head h2 { font-family: Georgia, 'Times New Roman', serif; font-size: 21pt; line-height: 1.1; margin: 4px 0 0; color: #fff; font-weight: 700; letter-spacing: -.01em; }
.head .meta { font-size: 9.5pt; margin-top: 5px; color: #c4d6ee; }
.head .count { display: inline-block; margin-top: 8px; font-size: 10.5pt; font-weight: 700; color: #2b2117; background: #f2c14e; padding: 3px 11px; border-radius: 999px; }
.head .count span { font-weight: 500; }
.head .len { display: table; margin-top: 6px; font-size: 10.5pt; font-weight: 700; padding: 3px 11px; border-radius: 999px; }
.head .len span { font-weight: 500; }
.head .len.low { background: #fbdcd8; color: #b3261e; }
.head .len.ok { background: #d6f0dc; color: #1e7a3a; }
.btns { display: flex; flex-wrap: wrap; gap: 7px; margin-top: 8px; }
.btns a { color: #fff; border: 1.5px solid #7fa3d6; padding: 3px 11px; border-radius: 999px; font-size: 9pt; }
.ringbox { text-align: center; flex: none; }
.ring { position: relative; width: 90px; height: 90px; margin: 0 auto; }
.ring svg { position: absolute; inset: 0; width: 100%; height: 100%; }
.ring .rn { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; font-family: Georgia, serif; font-size: 26pt; font-weight: 700; }
.ringbox .rl { font-size: 8.5pt; margin-top: 4px; color: #c4d6ee; }
.tiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; margin: 10px 0 0; }
.tiles.two { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.tile { border-radius: 12px; padding: 8px 13px 9px; }
.tile .v { font-family: Georgia, serif; font-size: 17pt; font-weight: 700; line-height: 1.1; }
.tile .l { font-size: 9pt; font-weight: 700; margin-top: 2px; }
.tile.flag { background: #fbdcd8; color: #b3261e; }
.tile.flag.none { background: #dff2e4; color: #1d6b3d; }
.pips { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 7px; }
.pip { width: 11px; height: 11px; border-radius: 3px; border: 1.5px solid currentColor; opacity: .45; }
.pip.on { background: currentColor; opacity: 1; }
.meter { height: 8px; border-radius: 4px; background: rgba(255,255,255,.75); margin-top: 8px; overflow: hidden; }
.meter i { display: block; height: 100%; background: var(--solid, currentColor); border-radius: 4px; }
.h3 { font-family: Georgia, serif; font-size: 12.5pt; font-weight: 700; margin: 12px 0 5px; color: #2e2219; display: flex; align-items: baseline; gap: 8px; }
.strong { border-top: 1px solid #eee5d3; border-bottom: 1px solid #eee5d3; margin-top: 4px; }
.sr { display: grid; grid-template-columns: 26px minmax(0, 1fr); gap: 16px; padding: 10px 4px; border-left: 3px solid #2e9e5b; padding-left: 10px; background: #f3faf5; }
.sr + .sr { border-top: 1px solid #e1efe5; }
.sr .si { font-size: 13pt; line-height: 1.2; }
.sr b { font-size: 11pt; color: #1e5c36; }
.sr .sd { font-size: 9.5pt; color: #3c5a46; margin-top: 2px; }
.h3 .muted { font-family: -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif; font-size: 9.5pt; font-weight: 600; color: #9a7a3c; }
.focus { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.fc { display: flex; gap: 10px; border: 1.5px solid #c9d8ee; border-top: 4px solid #1f4e8c; border-radius: 12px; padding: 9px 11px; background: #fff; }
.fn { flex: none; width: 26px; height: 26px; border-radius: 50%; background: #1f4e8c; color: #fff; font-family: Georgia, serif; font-weight: 700; font-size: 12pt; display: flex; align-items: center; justify-content: center; }
.fc b { font-size: 10.5pt; color: #2b2117; }
.fd { font-size: 9pt; color: #4a3d2a; line-height: 1.35; margin-top: 2px; }
.fs { font-size: 8.5pt; font-weight: 700; color: #1f4e8c; background: #eaf1fb; border-radius: 7px; padding: 3px 7px; margin-top: 5px; line-height: 1.3; }
.fmiss { color: #c62f22; font-weight: 800; }   /* Megan, 12/9: red, so it stands out */
.fm { font-size: 8.5pt; color: #8a7652; font-weight: 700; margin-top: 5px; display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.vb { display: flex; justify-content: center; gap: 22px; padding-top: 22px; border-bottom: 1.5px solid #d8c69c; margin: 0 20px; }
.vc { width: 84px; display: flex; flex-direction: column; align-items: center; }
.vt { height: 120px; width: 100%; display: flex; align-items: flex-end; }
.vbar { width: 100%; border-radius: 8px 8px 0 0; position: relative; }
.vbar.none { height: 0; }
.vbar.none span { color: #a89a7c; font-weight: 600; }
.vbar span { position: absolute; top: -18px; left: -10px; right: -10px; text-align: center; font-weight: 800; font-size: 9.5pt; color: #2b2117; white-space: nowrap; }
.vls { display: flex; justify-content: center; gap: 22px; margin: 5px 20px 0; }
.vls div { width: 84px; text-align: center; font-size: 8.5pt; font-weight: 700; color: #5c4826; line-height: 1.25; }
.tbl { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 9.5pt; }
th { text-align: left; font-size: 8.5pt; color: #8a6a2c; font-weight: 700; border-bottom: 1.5px solid #d8c69c; padding: 4px 6px; }
td { padding: 4px 6px; vertical-align: top; border-bottom: 1px solid #f1e8d2; }
tr:nth-child(even) td { background: #fdf9f0; }
td.t { white-space: nowrap; font-variant-numeric: tabular-nums; }
.sp { display: inline-block; min-width: 34px; text-align: center; font-weight: 800; border-radius: 999px; padding: 1px 8px; white-space: nowrap; }
.why { color: #5c4826; }
.card { border: 1px solid #ecdfc0; border-radius: 12px; padding: 7px 12px 8px; margin: 6px 0; background: #fff; page-break-inside: avoid; }
.ch { display: flex; align-items: center; gap: 8px; font-size: 11pt; }
.ch b { flex: 1; }
.ic { width: 20px; height: 20px; border-radius: 50%; color: #fff; font-size: 10pt; font-weight: 800; display: inline-flex; align-items: center; justify-content: center; flex: none; }
.ic.must { background: #d9533f; } .ic.red { background: #a3291c; }
.kind { font-size: 8pt; font-weight: 700; padding: 2px 8px; border-radius: 999px; white-space: nowrap; }
.kind.must { background: #fdeccf; color: #a2560c; } .kind.red { background: #fbe4df; color: #a3291c; }
.card.soft { background: #fffaee; border-color: #efd8a0; }
.ic.soft { background: #e0a526; } .kind.soft { background: #fcefc8; color: #8a5d00; }
.ln { display: flex; gap: 8px; font-size: 9.5pt; line-height: 1.35; margin: 3px 0 0 28px; }
.g { flex: none; width: 15px; font-weight: 800; }
.g.no { color: #c43c28; } .g.yes { color: #2f9e5f; }
.ln.ok { color: #6b5a3e; }
.tabs a.script { background: #fff3c4; color: #6b4a00; }
/* Megan, 2026-12-09: "all the data is good, it's just hard to look at" --
   the same content with fewer boxes, fewer colours and more air */
.focus { grid-template-columns: 1fr; gap: 0; border-top: 1px solid #eee5d3; margin-top: 4px; }
.fc { display: grid; grid-template-columns: 26px minmax(0, 1.15fr) minmax(0, 1fr); gap: 16px; border: 0; border-bottom: 1px solid #eee5d3; border-radius: 0; padding: 12px 4px; background: none; }
.fn { width: 24px; height: 24px; font-size: 11pt; }
.fc b { font-size: 11pt; }
.fd { font-size: 9.5pt; color: #5a4d3a; line-height: 1.45; margin-top: 3px; }
.fs { font-size: 9pt; font-weight: 400; color: #46566e; background: none; border-left: 2px solid #c9d8ee; border-radius: 0; padding: 1px 0 1px 12px; margin: 0; line-height: 1.45; }
.fs b { font-size: 9pt; color: #1f4e8c; display: block; margin-bottom: 1px; }
.fm { margin-top: 7px; gap: 10px; }
.card { border: 0; border-bottom: 1px solid #eee5d3; border-radius: 0; padding: 10px 2px 11px; margin: 0; }
.card:first-of-type { border-top: 1px solid #eee5d3; }
.kind, .kind.must, .kind.red { background: none; color: #9a8a6a; font-weight: 600; padding: 0; }
.ln { margin-top: 5px; line-height: 1.45; }
.h3 { margin-top: 18px; }
a.view { font-size: 8.5pt; color: #2b2117; font-weight: 700; white-space: nowrap; padding: 1px 8px; border-radius: 999px; }
.doc { color: #111; font-size: 9.5pt; line-height: 1.36; }
.doc .dt { font-family: Georgia, serif; font-size: 16pt; font-weight: 700; margin: 2px 0 1px; color: #111; }
.doc .dn { font-size: 8.5pt; color: #666; margin-bottom: 6px; }
.doc h4 { font-size: 9pt; text-transform: uppercase; letter-spacing: .03em; margin: 8px 0 2px; color: #111; }
.doc p { margin: 0 0 4px; }
.doc ul { margin: 0 0 4px; padding-left: 20px; }
.doc li { margin: 0; }
.doc mark { color: #111; padding: 1px 2px; border-radius: 2px; }
.tabs a.script.on { background: #f2c14e; color: #2b2117; }
.score-lines { margin-top: 2px; border-top: 1px solid #eadfc6; }
.sline { display: flex; gap: 12px; font-size: 10pt; line-height: 1.45; padding: 6px 2px; border-bottom: 1px solid #eadfc6; }
.sline .sh { width: 150px; flex: none; font-weight: 800; color: #5c4826; display: flex; justify-content: space-between; padding-right: 14px; }
.sline .sh i { font-style: normal; font-weight: 600; color: #9a8a6a; }
.sline .bad { color: #b3261e; font-weight: 700; } .sline .good { color: #1d6b3d; font-weight: 700; }
.sline .dot { color: #b9a77f; margin: 0 7px; }
.row { padding: 3px 0; border-bottom: 1px solid #f1e8d2; line-height: 1.4; font-size: 9.5pt; }
.row:last-child { border-bottom: none; }
.q { color: #6b5a3e; font-size: 9pt; }
.warn.short { background: #fbdcd8; color: #b3261e; }
.gap { height: 18px; }
.warn { margin-top: 10px; background: #fdeccf; color: #a2560c; font-weight: 700; font-size: 10pt; padding: 6px 12px; border-radius: 9px; }
.ok-note { background: #e2f3e8; color: #1d6b3d; font-weight: 700; padding: 8px 12px; border-radius: 10px; }
.foot { margin-top: 12px; font-size: 8.5pt; color: #8a7652; }
@media screen {
  body { background: #ebe3d1; padding: 16px 10px 40px; }
  .page { background: #fff; max-width: 8.5in; margin: 0 auto 22px; padding: 0.45in 0.5in; border-radius: 6px; box-shadow: 0 1px 4px rgba(46,34,25,.18); }
  html { scroll-padding-top: 12px; }
}
@media screen and (max-width: 640px) {
  .page { padding: 18px 16px; }
  .head { flex-direction: column; align-items: flex-start; }
  .ringbox { align-self: center; }
  .tiles, .tiles.two, .focus { grid-template-columns: minmax(0, 1fr); }
  .vb, .vls { gap: 10px; margin: 0; } .vc, .vls div { width: 56px; }
  .ln { margin-left: 0; }
  table { font-size: 8.5pt; }
}
/* Megan, 2026-12-09: the tab pills "look like a lot" -- plain outlined tabs,
   the score's colour only on a small dot, the open tab filled blue like the header */
.tabs { gap: 4px; }
.tabs a, .tabs a.script { background: #fff; color: #5c4826; border: 1px solid #e3d8c0; padding: 3px 9px; font-weight: 600; }
.tabs a.on, .tabs a.script.on, .tabs a[href="#overall"].on { background: #1f4e8c; color: #fff; border-color: #1f4e8c; }
.tabs .dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; flex: none; }
.tabs a.on .dot { box-shadow: 0 0 0 1.5px #fff; }
.tabhint { color: #a8997a; font-weight: 500; }
/* the narrow printed page (PAGE_W): one column where three won't fit */
@media print {
  .fc { grid-template-columns: 24px minmax(0, 1fr); gap: 2px 12px; }
  .fs { grid-column: 2; margin-top: 8px; }
  .vb, .vls { gap: 10px; margin-left: 0; margin-right: 0; } .vc, .vls div { width: 62px; }
  .sline .sh { width: 150px; white-space: nowrap; }
  .head { padding: 12px 16px; }
  .h3 { flex-direction: column; align-items: flex-start; gap: 1px; }
}
/* the office channels' copy: no score anywhere (Camila, 2026-12-01: "I prefer
   for Perla and I to have the scores, but not the interviewers") */
.noscore .ringbox, .noscore .tabs .sc, .noscore .tabs .dot { display: none; }
"""


def _ring(score: Optional[int], label: str) -> str:
    """The score drawn as a ring on the header."""
    c = 2 * 3.14159 * 42
    pct = 0 if score is None else max(0, min(100, score))
    col = ink = "#ffd84a" if score is None else _step(score)[6]
    arc = (f'<circle cx="50" cy="50" r="42" fill="none" stroke="{col}" stroke-width="9" '
           f'stroke-linecap="round" stroke-dasharray="{c * pct / 100:.1f} {c:.1f}" '
           f'transform="rotate(-90 50 50)"/>') if pct else ""
    num = "—" if score is None else str(score)
    return (f'<div class="ringbox"><div class="ring"><svg viewBox="0 0 100 100">'
            f'<circle cx="50" cy="50" r="42" fill="none" stroke="rgba(255,255,255,.18)" '
            f'stroke-width="9"/>{arc}</svg><div class="rn" style="color:{ink}">{num}</div></div>'
            f'<div class="rl">{label}</div></div>')


def _tab_style(r: Optional[Dict], why: str) -> str:
    """The tab's score dot in its score's colour (SCORE_SCALE). Megan, 2026-12-09:
    the coloured pills "look like a lot" -- the tab is plain, only the dot is coloured."""
    if why or not r:
        return "background:#d8cfbb"
    return f"background:{_step(grade.score(r)['score'])[5]}"


def _dot(r: Optional[Dict], why: str) -> str:
    """The interview's score on its tab ("—" = not scored), after its colour dot."""
    return (f'<i class="dot" style="{_tab_style(r, why)}"></i>'
            f'<span class="sc">{"—" if why or not r else grade.score(r)["score"]}</span>')


def _tabs(rows, on: int) -> str:
    """The row of tabs on top of every page. 0 = Overall, n = the nth interview,
    -1 = the script page (there when anything was scored)."""
    out = [f'<a href="#overall" class="{"on" if on == 0 else ""}">Overall</a>']
    for i, (m, r, why) in enumerate(rows, 1):
        out.append(f'<a href="#call-{i}" class="{"on" if on == i else ""}">'
                   f'{_start_text(m)} {_dot(r, why)}</a>')
    if any(r and not why for _, r, why in rows):
        out.append(f'<a href="#script" class="script{" on" if on == -1 else ""}">📜 Script</a>')
    return f'<div class="tabs">{"".join(out)}</div>'


def _length(avg_min: Optional[int]) -> str:
    """'Average interview: 11 min · goal 20+' -- red under the goal, green
    over it (20 or less is the short flag)."""
    if not avg_min:
        return ""
    ok = avg_min > SHORT_MIN
    return (f'<div class="len {"ok" if ok else "low"}">⏱ Average interview: {avg_min} min'
            f' <span>· goal {SHORT_MIN}+</span></div>')


def _overview(name: str, day: dt.date, rows, s: Dict, prev=None) -> str:
    kind = _kind()
    avg = s["avg"]
    offices = sorted({m.get("owner") for m, _, _ in rows if m.get("owner")})
    meta = f"{day:%A, %B} {day.day}, {day.year}" + (f' · {html.escape(", ".join(offices))}' if offices else "")
    count = (f'{s["n"]} interview{"" if s["n"] == 1 else "s"} graded'
             + (f' <span>· {s["not_scored"]} not scored</span>' if s["not_scored"] else ""))
    out = [f'<div class="page" id="overall">', _tabs(rows, 0),
           '<div class="head"><div><div class="kick">1st Round Scorecard · your day</div>'
           f'<h2>{html.escape(name)}</h2><div class="meta">{meta}</div>'
           # Megan, 2026-12-09: the count belongs in the brown bar, not the tiles
           f'<div class="count">{count}</div>{_length(s.get("avg_min"))}</div>'
           f'{_ring(avg, "your overall grade")}</div>',
           # Megan, 2026-12-09: no red flag / must-do / 90+ tiles here -- redundant
           # with the ring and the tabs; white space instead, so it isn't cluttered
           '<div class="gap"></div>']
    if s.get("short"):
        out.append(f'<div class="warn short">⏱ {s["short"]} of {s["n"]} interview'
                   f'{"" if s["n"] == 1 else "s"} {"was" if s["short"] == 1 else "were"} '
                   f'{SHORT_MIN} minutes or less. That means no time was taken to build a relationship.</div>')
    office = next((_skey(r) for _, r, why in rows if r and not why), "")
    focus = _focus(office)
    top = _top3(s["per"], kind) if s["misses"] else []
    if s["n"]:
        out.append(_strength_html(s, kind, {k for ks, _ in top for k in ks}, day, prev))
    if s["misses"]:
        out.append(f'<div class=h3>Your top 3 to focus on {_next_day(day)} <span class="muted">what will raise '
                   'your 2nd Rd Showed Retention the most</span></div><div class="focus">')
        for i, (keys, n) in enumerate(top, 1):
            title = focus.get(keys[0], (_title(keys[0], kind.get(keys[0], "")), ""))[0]
            how = " ".join(focus[k][1] for k in keys[:2] if k in focus)
            at = (_lines_of(keys[0], office) or [""])[0]
            view = (f'<a class="view" style="background:{_hue(at)}" href="#{_sid(office, at)}">'
                    f'View the script →</a>') if at else ""
            why = WHY.get(keys[0])
            # Megan, 2026-12-09: same data, calmer -- one full-width row each:
            # what to do on the left, the why on the right
            out.append(f'<div class="fc"><div class="fn">{i}</div><div><b>{html.escape(title)}</b>'
                       f'<div class="fd">{html.escape(how)}</div>'
                       f'<div class="fm"><span class="fmiss">Missed in {n} of {s["n"]}</span> {view}</div></div>'
                       + (f'<div class="fs"><b>Why</b> {html.escape(_cap(why[1].removeprefix("Why: ")))}</div>'
                          if why else "<div></div>") + '</div>')
        out.append("</div>")
    # Megan, 2026-12-09: the chart follows the script, part by part, in order
    # (intro, Q&A, company background, pay, schedule, wrap-up), each bar = how
    # many interviews got that part right, so the lowest bar is the weak spot
    if s["n"]:
        # Megan, 2026-12-09: didn't like "Your script, part by part / interviews that
        # got each part right, in script order · the lowest bar is where to focus"
        # ...and then (same day) no grey line under it at all
        out.append('<div class=h3>How you did on each part of the script</div>'
                   '<div class="vb">')
        cols = _section_scores(s["per"])
        for name, right, of in cols:
            if not of:
                out.append('<div class="vc"><div class="vt"><div class="vbar none">'
                           '<span>not graded</span></div></div></div>')
                continue
            pct = 100 * right / of
            out.append(f'<div class="vc"><div class="vt"><div class="vbar" style="height:{max(4, round(pct))}%;'
                       f'background:{_step(pct)[5]}"><span>{right} of {of}</span></div></div></div>')
        out.append('</div><div class="vls">' + "".join(f"<div>{html.escape(n)}</div>" for n, _, _ in cols)
                   + "</div>")
    # Megan, 2026-12-09: no "Every interview" list -- the tabs on top already
    # list them, each with its score
    out.append("</div>")
    return "".join(out)


def _call_page(i: int, rows, name: str, doc_link: str) -> str:
    m, r, why = rows[i - 1]
    share = m.get("share_url") or m.get("url") or ""
    start = fathom.start_ct(m)
    kick = (f"Interview {i} of {len(rows)} · {start:%a %b} {start.day} · {_start_text(m, ' CT')} · "
            f"{fathom.minutes(m)} min")
    if m.get("owner"):
        kick += f" · {html.escape(m['owner'])}'s office"
    # Megan, 2026-12-09: no "Full audit doc" button -- this page IS the audit
    btns = f'<a href="{html.escape(share)}">▶ Watch the recording</a>' if share else ""
    title = f"{_start_text(m)} · {_who(r) or 'Applicant'}"
    if why or not r:
        return (f'<div class="page" id="call-{i}">{_tabs(rows, i)}'
                f'<div class="head"><div><div class="kick">{kick}</div><h2>{html.escape(title)}</h2>'
                f'<div class="btns">{btns}</div></div>{_ring(None, "not scored")}</div>'
                f'<p>Not scored — {html.escape(why or "no result")}.</p></div>')
    s = grade.score(r)
    kind = _kind()
    items = r.get("items") or {}
    early = appstream.early_by(m)
    out = [f'<div class="page" id="call-{i}">', _tabs(rows, i),
           f'<div class="head"><div><div class="kick">{kick}</div><h2>{html.escape(title)}</h2>'
           f'<div class="btns">{btns}</div></div>{_ring(s["score"], "out of 100")}</div>']
    if early:
        out.append(f'<div class="warn">⚠️ You started {early} min before the scheduled time</div>')
    if _short(m, r):
        out.append(f'<div class="warn short">⏱ This interview was {fathom.minutes(m)} minutes. '
                   f'{SHORT_WHY}</div>')
    # Megan, 2026-12-09: no tiles -- their counts sit in the scorecard lines
    # Megan, 2026-12-09: the chips were "way too busy" (and a red flag with a
    # green check read as if she said it). Three plain lines: what you did,
    # what you missed, which red flags happened. Items her script leaves out
    # aren't listed.
    done, missed, flagged = [], [], []
    for key, _q, kk in grade.items_for(r):
        if key in s["na"] or (key in grade.ADDED and key not in items):
            continue                    # not in her script, or graded before it existed
        label = html.escape(grade.SHORT.get(key, key))
        label = label[:1].upper() + label[1:]
        hit = bool((items.get(key) or {}).get("happened"))
        if kk == "must":
            (done if hit else missed).append(label)
        elif hit:
            flagged.append(label)
    sep = '<span class="dot">·</span>'
    out.append('<div class=h3>Your scorecard</div><div class="score-lines">'
               f'<div class="sline"><span class="sh">✅ Done<i>{len(done)} of {len(done) + len(missed)}</i></span>'
               f'<span>{sep.join(done) or "—"}</span></div>'
               f'<div class="sline"><span class="sh">❌ Missed<i>{len(missed)}</i></span>'
               f'<span class="{"bad" if missed else "good"}">{sep.join(missed) or "Nothing"}</span></div>'
               f'<div class="sline"><span class="sh">🚩 Red flags<i>{len(flagged)} of {s["n_red"]}</i></span>'
               f'<span class="{"bad" if flagged else "good"}">{sep.join(flagged) or "None"}</span></div></div>')
    wrong = list(s["missed"])
    office = _skey(r)
    lines = set(_spots(office))
    parts = {k: _breakdown(_you((items.get(k) or {}).get("note") or "")) for k in wrong}
    # the script lines a missed item's card doesn't already point at
    shown = {p for k in wrong for p in _lines_of(k, office) if p in lines}
    if (items.get("check_ins") or {}).get("happened"):
        shown.add("check_ins")
    gaps = [g for g in grade.skipped(r) if g[0] not in shown]
    verb = [g for g in grade.verbiage(r) if g[0] not in shown]
    # Megan, 2026-12-09: one list, one card per thing to fix -- the script lines
    # look just like the missed items (no separate "Other script lines")
    n_fix = len(wrong) + len(gaps) + len(verb)
    out.append("<div class=h3>What went wrong"
               + (f' <span class="muted">{n_fix} thing{"" if n_fix == 1 else "s"} to fix</span>'
                  if n_fix else "") + "</div>")
    if not n_fix:
        out.append('<div class="ok-note">🟢 Nothing — every item passed.</div>')
    for k in wrong:
        red = kind[k] == "red"
        bad, good = parts[k]
        if red:                          # a red flag: everything you said there is the problem
            bad, good = bad + good, []
        # Megan, 2026-12-09: no "Say this next time" box -- the button opens
        # the script on that part, highlighted in the button's colour
        say_at = next((p for p in _lines_of(k, office) if p in lines), "")
        view = (f'<a class="view" style="background:{_hue(say_at)}" href="#{_sid(office, say_at)}">'
                f'View the script →</a>') if say_at else ""
        out.append(f'<div class="card"><div class="ch"><span class="ic {"red" if red else "must"}">'
                   f'{"!" if red else "✗"}</span><b>{html.escape(_title(k, kind[k]))}</b>{view}'
                   f'<span class="kind {"red" if red else "must"}">{"Red flag" if red else "Must-do"}</span></div>')
        for t in bad or ["Not done."]:
            out.append(f'<div class="ln"><span class="g no">✗</span><span>{_linked(t, share)}</span></div>')
        for t in good:
            out.append(f'<div class="ln ok"><span class="g yes">✓</span><span>{_linked(t, share)}</span></div>')
        out.append("</div>")
    # Megan, 2026-12-09: no coaching paragraphs ("word vomit") -- each line to
    # work on links to the whole script with that part highlighted. "Correct
    # verbiage", not "Different words".
    def line_card(key: str, title: str, badge: str, body: str) -> str:
        return (f'<div class="card"><div class="ch"><span class="ic must">✗</span>'
                f'<b>{html.escape(title)}</b><a class="view" style="background:{_hue(key)}" '
                f'href="#{_sid(office, key)}">View the script →</a>'
                f'<span class="kind must">{badge}</span></div>'
                f'<div class="ln"><span class="g no">✗</span><span>{body}</span></div></div>')
    for key, _line, note in gaps:
        out.append(line_card(key, f"Missed: {_pname(key).lower()}", "Script line",
                             _linked(_you(note) or "You skipped this part.", share)))
    for key, _line, note in verb:
        said = _you(note)
        label = "" if said.startswith("You ") else "You said "
        out.append(line_card(key, f"Correct verbiage: {_pname(key).lower()}", "Verbiage",
                             html.escape(label) + _linked(said, share)))
    out.append("</div>")
    return "".join(out)


def _group(key: str) -> str:
    """The three pay lines are one part of the script; every other line is its own."""
    return "pay" if key.startswith("pay_") else key


# Megan, 2026-12-09: "just 1 script and each one is color coded a certain color
# to match that interview reference" -- each part of the script has its own
# highlighter colour, and the "View the script" link on an interview page wears
# the same colour.
PART_COLORS = {"face_to_face": "#e4d9ff", "management": "#c8efd6", "pay": "#ffd3e3",
               "schedule": "#ffd9b8", "commute": "#cfe6ff", "check_ins": "#c4efe9",
               "wrap_up": "#fff09e",
               # the new script's own parts (grade.NEW)
               "intro": "#dfe7ef", "chit_chat": "#ffe0f7", "company": "#e4d9ff",
               "strengths": "#d9f2c2", "looking_for": "#fbe3c7", "start_date": "#d6ecff"}


def _hue(key: str) -> str:
    return PART_COLORS.get(_group(key), "#fff09e")


def _script_page(rows) -> str:
    """The whole script, once, as a plain document. The parts the day's
    scorecards point to are highlighted, each part in its own colour; every
    graded line has its own spot, so a "View the script" link lands on it."""
    scored = [r for _, r, why in rows if r and not why]
    offices: List[str] = []
    for r in scored:
        if _skey(r) not in offices:
            offices.append(_skey(r))
    if not offices:
        return ""
    out = ['<div class="page doc" id="script">', _tabs(rows, -1)]
    for o in offices:
        hot = {k for r in scored if _skey(r) == o for k in _portion_misses(r)}
        out.append(f'<h2 class="dt">{html.escape(script_doc.title(o))}</h2>')
        note = script_doc.note(o)
        out.append('<div class="dn">Each colour matches a “View the script” link on your interview pages.'
                   + (" " + html.escape(note) if note else "") + "</div>")
        placed, items_open = set(), False
        for kind, segs in script_doc.blocks(o):
            if kind == "li" and not items_open:
                out.append("<ul>")
                items_open = True
            elif kind != "li" and items_open:
                out.append("</ul>")
                items_open = False
            parts = []
            for text, key in segs:
                t = html.escape(text)
                if key:
                    at = "" if key in placed else f' id="{_sid(o, key)}"'
                    placed.add(key)
                    t = (f'<mark{at} style="background:{_hue(key)}">{t}</mark>' if key in hot
                         else f"<span{at}>{t}</span>")
                parts.append(t)
            body = " ".join(parts)
            out.append({"h": f"<h4>{body}</h4>", "li": f"<li>{body}</li>"}.get(kind, f"<p>{body}</p>"))
        if items_open:
            out.append("</ul>")
    out.append("</div>")
    return "".join(out)


def build_html(name: str, day: dt.date, rows: Sequence[Tuple[Dict, Optional[Dict], str]],
               doc_links: Optional[Dict[str, str]] = None, *, scores: bool = True,
               prev: Optional[Tuple[dt.date, Sequence]] = None) -> str:
    """rows: (meeting, result or None, skipped reason), any order (shown by start
    time). doc_links: {recording_id: audit doc URL}. scores=False: no score
    anywhere (the rings and the tabs' numbers), for the office channels."""
    rows = sorted(rows, key=lambda x: fathom.start_ct(x[0]))
    links = doc_links or {}
    # prev = (her last earlier day, its rows), for "Most improved"
    pages = [_overview(name, day, rows, summary(rows), prev)]
    pages += [_call_page(i, rows, name, links.get(str(rows[i - 1][0].get("recording_id")), ""))
              for i in range(1, len(rows) + 1)]
    pages.append(_script_page(rows))
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>'
            f'{html.escape(name)} — 1st Round Scorecard — {day:%b} {day.day}</title>'
            f"<style>{CSS}</style></head><body{'' if scores else ' class=noscore'}>"
            f"{''.join(pages)}</body></html>")


def file_name(name: str, day: dt.date) -> str:
    safe = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "interviewer"
    return f"{safe}-1st-round-scorecard-{day.isoformat()}.pdf"


# tall enough for the overall page and a busy interview (12/8: 11.9in and 11.4in
# of content); only the script runs onto a second page
PAGE_W, PAGE_H = "6.5in", "13.5in"
# Megan, 2026-12-10: a long interview (7-8 things to fix) ran onto a second page
# -- 20 pages for 10 interviews. "I don't want more pages": one tab = one page,
# however tall; MAX_H_IN is only a guard.
MARGIN_IN, MIN_H_IN, MAX_H_IN = 0.35, 8.0, 40.0

# Megan, 2026-12-09: Slack's viewer shrinks each page to fit the window and can't
# zoom, and she doesn't want more pages -- so each page is cut to the height of
# what is on it (a 9in interview no longer sits on a 13.5in page) and shows bigger.
_FIT_PAGES = """([w, margin, lo, hi]) => {
  const css = [];
  document.querySelectorAll('.page').forEach((p, i) => {
    const h = Math.min(hi, Math.max(lo, p.getBoundingClientRect().height / 96 + 2 * margin + 0.15));
    p.style.page = 'fit' + i;
    css.push(`@page fit${i} { size: ${w} ${h.toFixed(2)}in; margin: ${margin}in; }`);
  });
  const s = document.createElement('style');
  s.textContent = css.join('\\n');
  document.head.appendChild(s);
  return css.length;
}"""


def render(page_html: str, out: Path) -> Path:
    """HTML -> PDF with headless Chromium (bookmarks = the tabs, in the PDF's sidebar)."""
    from patchright.sync_api import sync_playwright
    out.parent.mkdir(parents=True, exist_ok=True)
    src = out.with_suffix(".html")
    src.write_text(page_html, encoding="utf-8")
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=True)
        try:
            # the printed text column, so the heights measured are the printed ones
            pg = b.new_page(viewport={"width": round((6.5 - 2 * MARGIN_IN) * 96), "height": 1000})
            pg.emulate_media(media="print")
            pg.goto(src.resolve().as_uri(), wait_until="load", timeout=30000)
            pg.evaluate(_FIT_PAGES, [PAGE_W, MARGIN_IN, MIN_H_IN, MAX_H_IN])
            # Megan, 2026-12-09: "I can't zoom in so it's hard to read" -- Slack and
            # phones fit the page to the screen's width, so a narrow page at full
            # size reads ~1.6x bigger than Letter at 80%
            m = f"{MARGIN_IN}in"
            opts = dict(path=str(out), width=PAGE_W, height=PAGE_H, print_background=True,
                        scale=1.0, prefer_css_page_size=True,
                        margin={"top": m, "bottom": m, "left": m, "right": m})
            try:
                pg.pdf(**opts, outline=True, tagged=True)
            except TypeError:                          # older Chromium wrapper: no bookmarks
                pg.pdf(**opts)
        finally:
            b.close()
    try:
        src.unlink()
    except OSError:
        pass
    return out


def make(name: str, day: dt.date, rows, doc_links=None, out_dir: Optional[Path] = None,
         *, scores: bool = True, prev=None) -> Optional[Path]:
    """The day's PDF for one interviewer, or None (printed) if it can't be made."""
    out_dir = out_dir or Path(__file__).resolve().parents[2] / "output" / "first_round_scorecards" / "pdf"
    try:
        return render(build_html(name, day, rows, doc_links, scores=scores, prev=prev),
                      out_dir / file_name(name, day))
    except Exception as exc:  # noqa: BLE001
        print(f"  {name}: day PDF not made ({type(exc).__name__}: {exc}) -- text replies instead")
        return None
