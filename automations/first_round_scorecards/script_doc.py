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
# Megan's NEW script (2026-12-10 final, output/1st-round-script/), the one
# Valentina is graded on (grade.NEW, 2026-12-14). (kind, text, graded spot);
# {slot} = that line from grade.build_new(). Directions are in (brackets).
NEW_SCRIPT = [
    ("h", "Intro", ""),
    ("p", "Hey everyone, hope you're doing great! My name is ____. I'm one of the hiring managers "
          "here at ____. A little bit about me: I've been here about ____ years, and my background "
          "is in ____. I love it, and I'm super excited about all the growth we've seen. I'm really "
          "excited to meet all of you and talk more about it.", "intro"),
    ("p", "So here's what today looks like, just so you know what to expect. Honestly, today is "
          "about getting to know you better. We've already looked at your resumes, and you "
          "definitely caught our attention, so now I get to put a face to the name. Then I'll tell "
          "you a little more about our company and what we're looking for.", "intro"),
    ("p", "From here, if it's a good fit, the next step is a one-on-one interview with one of our "
          "hiring managers. That's where you'll get all the details: the schedule, pay and the "
          "day-to-day. So if any questions pop up today, go ahead and jot those down, and we'll "
          "make sure we get them covered for you.", "intro"),
    ("p", "Does that sound good? Does anyone have any questions before we jump in?", ""),
    ("h", "Chit-Chat (5 to 7 Minutes)", ""),
    ("p", "Before we get into anything, where's everyone joining from today? Are you guys close to "
          "our ____ office?", "chit_chat"),
    ("p", "All right, awesome! I'll go first so no one's put on the spot: what's something you guys "
          "are looking forward to this weekend? For me, ____.", "chit_chat"),
    ("p", "All right, one more: what's the best job you guys have ever had, and what made it so "
          "great?", "chit_chat"),
    ("p", "Last question for the whole group: did anybody get a chance to look at our website or "
          "social media? What stood out?", "chit_chat"),
    ("p", "(Go to every person who says yes, one at a time, by name. Keep the whole chit-chat to "
          "about 5 to 7 minutes.)", ""),
    ("h", "Company and Growth", ""),
    ("p", "A little bit about us: we're a marketing and sales company. We started back in the early "
          "2000s with just a few people in a few locations, and thankfully, we've grown a lot since "
          "then. One of those expansion locations is our ____ office.", "company"),
    ("p", "One of our top clients, who we're really excited to be working with, is AT&T, and we've "
          "actually worked with them for a few years now.", "company"),
    ("p", "A big reason for our growth is that we've been able to help our clients increase their "
          "revenue and really drive their bottom line by taking over a whole department for them, "
          "things like HR, sales, customer service and client management. And they love that.",
          "company"),
    ("p", "Right now, they want to give us even more contracts, and other clients want to work with "
          "us too, because they've seen what we can do. But we only want to take those on if we "
          "have the right person in place to manage it. We really want our clients to have a "
          "first-class experience, and that's why we 100% promote from within.", "management"),
    ("p", "We've actually built a management training program where everyone starts in an "
          "entry-level role and learns the business from the ground up. The goal is for that "
          "individual to be managing their own team for that client within 6 to 8 months.",
          "management"),
    ("p", "It's a very fast-paced program, but with the proper training, does that sound like "
          "something you guys could see yourselves progressing through?", "check_ins"),
    ("p", "Okay, awesome! ____, what do you think your biggest strength would be in a program like "
          "that? Okay, and ____, how about you?", "strengths"),
    ("p", "So a big part of what we look for is leadership, and that doesn't necessarily have to "
          "mean a title in management. What about you, ____? I saw your background, and it looks "
          "like you oversaw a team at ____. What kind of tasks did you oversee there? (If nothing "
          "on their resume fits: tell me about a time you took the lead on something.)", "strengths"),
    ("h", "What We're Looking For", ""),
    ("p", "First and foremost is work ethic. This isn't a job where someone takes 8 hours of work "
          "and stretches it out to 40. Our people love being here, and they love growing with the "
          "company, so they're excited to progress and help the company grow. How do you guys "
          "think you'd do with that?", "looking_for"),
    ("p", "Next is professionalism. We like to have a lot of fun, and if you've seen our social "
          "media, you can tell by the culture that we're a close-knit team. But we do represent "
          "billion-dollar corporations, so we do keep a high level of professionalism in the way "
          "we speak and the way we dress. Everyone dresses business professional. Does anyone have "
          "an issue with that?", "looking_for"),
    ("p", "Third is being a good student. We invest a lot in continued education, so every day "
          "there's about 2 to 3 hours of ongoing personal development. Like I said, the goal is to "
          "progress through this program in 6 to 8 months. Would any of you have an issue with "
          "that?", "looking_for"),
    ("p", "And the last thing is a positive attitude. Because we're always taking on new clients "
          "and contracts, things change a lot. So we look for someone who sees the opportunity, "
          "not just the problems that are inevitably going to come up. Does anyone have an issue "
          "with a positive work environment?", "looking_for"),
    ("h", "Pay", ""),
    ("p", "All right, now what everybody likes to talk about: compensation!", ""),
    ("p", "{pay_entry}", "pay_entry"),
    ("p", "{pay_manager}", "pay_manager"),
    ("p", "{pay_senior}", "pay_senior"),
    ("p", "So overall, starting off, does that line up with what you're looking for?", "check_ins"),
    ("h", "Schedule", ""),
    ("p", "{schedule}", "schedule"),
    ("p", "Is everyone here looking for a full-time position?", "check_ins"),
    ("p", "{commute}", "commute"),
    ("h", "Wrap Up", ""),
    ("p", "All right, and before we wrap up, I just want to get everyone's available start date. "
          "So if you were offered the role, how soon would you be looking to start? (Go around by "
          "name.)", "start_date"),
    ("p", "Okay, perfect! Well, that wraps up today. I really appreciate you guys jumping on. Next "
          "steps, like I said, will be meeting in person with a member of our management team.", ""),
    ("p", "If you're selected for that second interview, you'll get a call from us today before "
          "5 PM to schedule your one-on-one meeting.", "wrap_up"),
    ("p", "We're aiming to do that second interview tomorrow, since we're looking to fill this "
          "position ASAP. Would a morning or afternoon time work better for you tomorrow, just so I "
          "can let them know? (Get an answer from everyone, by name.)", "wrap_up"),
    ("p", "Awesome. And that one-on-one would be at our office. You'd meet with one of our hiring "
          "managers, really see what the day-to-day looks like, and get into more of the details. "
          "Make sure you dress business professional, and bring a pen and a notebook and any "
          "questions that you jotted down.", "wrap_up"),
    ("p", "And if you don't get a call from us today, it just means we went in a different "
          "direction.", "wrap_up"),
    ("p", "But thank you all so much for your time today. It's great getting to know each of you, "
          "and I really hope to see some of you tomorrow!", ""),
]
_SLOT = re.compile(r"\{(\w+)\}")
_NEEDS = {"face_to_face", "management", "pay_entry", "pay_assistant", "pay_executive",
          "schedule", "commute", "check_ins", "wrap_up"}

# a block: (kind, [(text, graded line key or "")]); kind "h", "p", "li"
Block = Tuple[str, List[Tuple[str, str]]]


def full(office: str = "") -> bool:
    """True when the office's script is the shared one (only its lines differ)."""
    if office == grade.NEW:
        return True
    o = grade.office_for(office) or office
    return (not (grade.OFFICES.get(o) or {}).get("format")
            and _NEEDS <= {k for k, _ in grade.build(o)["portions"]})


def blocks(office: str = "") -> List[Block]:
    """The script for this office, top to bottom, with each graded line marked
    by its key so the PDF can highlight it."""
    if office == grade.NEW:
        lines = dict(grade.build_new()["portions"])
        return [(kind, [(_SLOT.sub(lambda m: lines.get(m.group(1), m.group(0)), text), key)])
                for kind, text, key in NEW_SCRIPT]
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
    if office == grade.NEW:
        return "New 1st Round Script"
    o = grade.office_for(office) or office
    return f"1st Round Script · {o}'s office" if o else "1st Round Script"


def note(office: str = "") -> Optional[str]:
    """A line under the title when only the graded lines can be shown."""
    if full(office):
        return None
    return "The lines you're graded on, in order. The full script is in your office's Slack channel."
