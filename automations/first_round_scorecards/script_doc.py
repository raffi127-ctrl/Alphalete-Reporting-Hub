"""The whole 1st round script as one plain document, for the day PDF's "View
the script" links (Megan, 2026-12-09: "they can click view the script, and
then it just outlines the entire script in a plain document, and it
highlights the part that we're telling them about").

It is the script Lucy grades against: every office's script is Rafael's word
for word except its pay and schedule lines (grade.py), so the document is the
shared text below -- Raf's ARS doc, "Pestaña 2"
(resources/recruiting-context/ars-processes-2026.md) -- with the office's own
graded lines from grade.build() in the {slots}. An office whose script has
another shape (a grade FORMATS entry, or one read in from Slack) gets its
graded lines in order instead: the shared text would be wrong for it.
"""
from __future__ import annotations

import re
from typing import List, Optional, Tuple

from automations.first_round_scorecards import grade

# ("h", heading) | ("p", paragraph) | ("li", list item); {slot} = the office's
# own graded line (a grade.build() portion), {check_in_N} = its Nth check-in
STANDARD = [
    ("h", "Introduction"),
    ("p", "Hey everyone, hope you're doing great. My name is ____. I'm one of the hiring managers "
          "here at ____. It's great meeting you today."),
    ("p", "Just to let you know, our interview process is going to be really simple today. This is "
          "the first part of a two-step interview process. Just because I'm expecting about 40 "
          "candidates today, this is going to be more like a screening process. It's actually a "
          "chance for me to put a face on the resume that already caught our attention and, "
          "obviously, get to talk to you a little bit more and get to know about your goals and "
          "what you're looking for. I will also give you some information about our company and "
          "what we're looking for, and if those paths align, we can talk about moving into a "
          "second interview."),
    ("p", "That second interview will be for sure one-on-one. That way, we will have more time to "
          "cover all the details of the role, the day-to-day. We will touch base on a lot of "
          "information about advancements and promotions, and obviously give more information "
          "about a schedule and pay, even though we're going to cover that information today too. "
          "Any questions?"),
    ("p", "Great, perfect, so we're going to start with a round of questions for everyone. It's "
          "going to be real simple questions. I'm going to ask everyone the same thing. We're going "
          "to go one by one. I'm not going to go with any particular order; it's just my screen's "
          "order, but I want to give everyone their fair chance to talk, okay?"),
    ("h", "Q&A"),
    ("li", "Tell me a little bit about yourself, your working background and your expectations in "
           "this next role."),
    ("li", "If offered the position, how soon are you looking to start?"),
    ("li", "What caught your attention about this role?"),
    ("p", "(Now, choose one question depending on the candidate's profile.)"),
    ("li", "What's one decision in your career so far that taught you the most about yourself?"),
    ("li", "When pressure builds up, what part of you shows up? Emotion, logic or leadership?"),
    ("li", "What makes you leadership material?"),
    ("li", "How do you bring out the best in others, not just yourself?"),
    ("li", "How do you handle days when your plan doesn't go as expected?"),
    ("h", "Company background - what we do"),
    ("p", "We are a marketing and advertising company, and we've been in business with our top "
          "client, AT&T, for years now."),
    ("p", "As you may see, AT&T handles the front-end - branding, marketing and promotions - while "
          "we manage the back end."),
    ("p", "We focus on marketing, sales, customer service, leadership development, and client "
          "relations."),
    ("p", "We manage their face to face interactions with potential clients to close sales and take "
          "care of the aftermath of it with a personalized customer service experience."),
    ("p", "So, of course, they are the face, but we are the skeleton, the infrastructure that keeps "
          "everything running smoothly. We're looking for individuals with a strong work ethic, "
          "great communication skills, and a student mentality - someone who's eager to learn and "
          "grow."),
    ("p", "The positions we are looking to fill are in-person, full time, where you will be "
          "interacting with potential clients. {face_to_face}"),
    ("p", "We're looking for an individual who can briefly start off at the entry level position, "
          "that way that person can learn the ins and outs of the business rather quickly."),
    ("p", "{management} So, this is a very fast paced environment and with lots of growth "
          "opportunities. So we're definitely looking for someone that can thrive in a fast-paced "
          "environment. {check_in_1}"),
    ("h", "Pay structure"),
    ("p", "So now let's go over the pay."),
    ("p", "{pay_entry}"),
    ("p", "{pay_assistant}"),
    ("p", "{pay_executive}"),
    ("p", "{check_in_2}"),
    ("h", "Schedule"),
    ("p", "{schedule} {check_in_3}"),
    ("p", "{commute}"),
    ("h", "Wrap up"),
    ("p", "This does conclude the first interview. I'll keep on talking with candidates today and "
          "we're only going to select a few people for a 2nd interview."),
    ("p", "{wrap_up}"),
    ("p", "Other than that, it was great meeting you, hopefully we talk again in the future, bye!"),
]
_SLOT = re.compile(r"\{(\w+)\}")
_NEEDS = {"face_to_face", "management", "pay_entry", "pay_assistant", "pay_executive",
          "schedule", "commute", "check_ins", "wrap_up"}

# a block: (kind, [(text, graded line key or "")]); kind "h", "p", "li"
Block = Tuple[str, List[Tuple[str, str]]]


def full(office: str = "") -> bool:
    """True when the office's script is the shared one (only its lines differ)."""
    o = grade.office_for(office) or office
    return (not (grade.OFFICES.get(o) or {}).get("format")
            and _NEEDS <= {k for k, _ in grade.build(o)["portions"]})


def blocks(office: str = "") -> List[Block]:
    """The script for this office, top to bottom, with each graded line marked
    by its key so the PDF can highlight it."""
    lines = dict(grade.build(office)["portions"])
    if not full(office):
        return [("p", [(line, key)]) for key, line in lines.items()]
    checks = [q.strip() for q in lines["check_ins"].split(" / ") if q.strip()]
    out: List[Block] = []
    for kind, text in STANDARD:
        segs: List[Tuple[str, str]] = []
        for i, part in enumerate(_SLOT.split(text)):
            if not i % 2:
                if part:
                    segs.append((part, ""))
                continue
            if part.startswith("check_in_"):
                n = int(part.rsplit("_", 1)[1]) - 1
                if n < len(checks):
                    segs.append((checks[n], "check_ins"))
            elif part in lines:
                segs.append((lines[part], part))
        segs = [(t, k) for t, k in segs if t.strip()]
        if segs:
            out.append((kind, segs))
    return out


def title(office: str = "") -> str:
    o = grade.office_for(office) or office
    return f"1st Round Script · {o}'s office" if o else "1st Round Script"


def note(office: str = "") -> Optional[str]:
    """A line under the title when only the graded lines can be shown."""
    if full(office):
        return None
    return "The lines you're graded on, in order. The full script is in your office's Slack channel."
