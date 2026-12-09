"""The answers the company has already decided on, and whether we gave them.

Megan 2026-09-27: "I need you to learn how we would actually want things
answered." The standard was never a judgement call — it is written down, in
Raf's ARS Processes 2026 doc under REBUTTALS and the SMS Templates table
(resources/recruiting-context/ars-processes-2026.md, lines ~1028-1090). Every
question applicants actually ask has an approved answer already.

So a reply is not scored by whether it "seems responsive", which is what four
rounds of heuristics kept getting wrong. It is scored against the approved
answer for that question: did we say the thing we decided to say?

  gave_it     the approved facts are in the reply
  deflected   pushed it to the hiring manager or the interview, and the
              approved answer exists, so there was nothing to push
  ignored     the reply never engages with the question at all

SOURCE IS LIVE. The Google Doc is still being edited and this is a snapshot
(see resources/recruiting-context/README.md). Re-pull before treating a
scorecard built from it as final.

`must` is the facts an answer has to carry, not the wording — a recruiter who
says "$16-21 an hour plus commission" in their own words has answered, and
scoring on phrasing would fail every human in the office.
"""
from __future__ import annotations

import re

# name -> (what they asked, approved answer, facts the reply must carry)
REBUTTALS = [
    ("Pay / commission",
     r"\b(pay|paid|salary|wage|hourly|how much|commission|compensat|"
     r"\$\d)\b",
     "We offer weekly pay ranging from $1,000-$1,500 plus bonuses or "
     "commission. Is that something you're okay with? (Raf via Megan, "
     "2026-09-27, asked directly whether bookers should say there is a "
     "BASE weekly pay: \"No, just weekly pay ranging from $1,000-$1500.\" "
     "That overrides the ARS doc's \"base salary is determined on your "
     "background/experience\" wording, which is what bookers were "
     "reading off.)",
     r"(\$\s?\d|\b\d{2}\s*-\s*\d{2}\b|weekly (salary|pay)|base salary|"
     r"bonus|commission|hourly|an hour|paid training)"),

    ("Door-to-door / is it sales",
     r"\b(door.?to.?door|d2d|knock|canvas|outside sales|street)\b",
     "We have different locations available for this role either in office, "
     "in store, Business 2 Business, depending on which one of our clients "
     "you will be working with. Did you have a preference? — and: if D2D "
     "means knocking on random doors, we do not do that, we work with LEADS.",
     r"(in.?office|in.?store|business 2 business|b2b|lead|preference|"
     r"random doors|face to face|f2f|residential)"),

    # Megan's own wording, 2026-09-27, when shown the address replies:
    #   "You applied to our open AT&T Enrollment Associate position. Our
    #    office address is in Irving at 3100 Premier Dr."
    # The SHAPE matters as much as the facts: name the role they applied
    # to first, then the address, in sentence case, and do not pivot
    # straight into asking for their email.
    ("Remote or in person / where",
     r"\b(remote|work from home|wfh|virtual|on.?site|in person|in.?office|"
     r"location|located|where (is|would|are)|which (city|office|location)|"
     r"storefront|in a store)\b",
     "You applied to our open [Role] position. Our office address is "
     "[the office's own address]. (Per account, NOT one address: Raf's "
     "11280/23965/24065 are 3100 Premier Drive, Suite 207, Irving; Carlos's "
     "11580 is 1901 N Highway 360, Suite 610, Grand Prairie \u2014 a different "
     "office. Megan 2026-09-27.)",
     r"(main office|located|location|dfw|metroplex|irving|frisco|grand "
     r"prairie|denton|plano|dallas|fort worth|in.?office|in.?store|"
     r"in person|on.?site|remote|specific city|address)"),

    ("Schedule / hours",
     r"\b(schedule|shift|hours|what days|how many hours|part.?time|"
     r"full.?time)\b",
     "Our shifts range from 8am - 8pm, Monday - Saturday. Was there a "
     "specific schedule you were seeking?",
     r"(8\s?am|8\s?pm|monday|saturday|shift|schedule|full.?time|part.?time|"
     r"\d{1,2}\s?(am|pm)\s?-\s?\d{1,2}\s?(am|pm))"),

    ("What is the role / company",
     r"\b(what (is|s) the (job|role|position)|which (job|role|position)|"
     r"what company|which company|what.?s the company|who are you with|"
     r"tell me more about|more info about (this|the) (job|role|position)|"
     r"job listed under|what position)\b",
     "It looks like you applied to our [ROLE] — in this position you would "
     "be handling customer service, escalations, new sales and up-sales "
     "with our AT&T client. We have different locations available either in "
     "office, in store or B2B.",
     r"(alphalete|vantura|polarity|at&?t|customer service|sales|"
     r"entry level|assistant manager|representative|marketing|role is|"
     r"position is|applied (to|for) our)"),

    ("No experience",
     r"\b(no experience|don'?t have experience|never done|without "
     r"experience|entry level\?)\b",
     "All of our roles are entry-level so we do provide complete paid "
     "training. That pay is also based on your background/experience and "
     "can be negotiated in the meeting as well. Is that okay?",
     r"(entry.?level|paid training|no experience (needed|required)|"
     r"we train|training provided)"),

    ("Advancement",
     r"\b(advancement|promot|grow(th)?|move up|career path)\b",
     "Yes! We fully promote from within our business and provide cross "
     "training in all departments if you are interested in growth.",
     r"(promote from within|advancement|cross.?train|grow(th)?|move up)"),

    ("Group interview",
     r"\b(group interview|others|someone else be there|by myself)\b",
     "Yes, this will be a small group interview. (Megan's wording, "
     "2026-09-27 — lead with yes, soften it, do not clip it to "
     "“It is a group interview”.) It looks like 2 other people also "
     "applied to the same listing; depending on who shows up you may "
     "interview by yourself or with someone else.",
     r"(other people|also applied|by yourself|group)"),

    ("Spam / scam likely",
     r"\b(spam|scam|robocall|fake|is this real|legit)\b",
     "My apologies, I think that's because our office number is not saved "
     "as a contact in your phone.",
     r"(not saved|contact in your phone|apolog|our office number|legit|real)"),

    ("Clients we work with",
     r"\b(what clients|which clients|who (are|is) (your|the) client)\b",
     "Our main client right now is AT&T but we also work with clients in "
     "other industries such as Verizon, T-Mobile, Apple, Google and Samsung.",
     r"(at&?t|verizon|t.?mobile|apple|google|samsung|client)"),
]

# An outright refusal to answer. Checked BEFORE the facts, because the
# refusal usually NAMES the thing it is refusing to discuss — "I am not able
# to go into details about remote or flexible work options" contains the word
# "remote" and scored as a correct answer about remote work on the strength
# of it (Megan 2026-09-27: "this would not be approved"). Saying the word is
# not answering the question; refusing is refusing, whatever words it uses.
REFUSES = re.compile(
    r"((i'?m |i am |we'?re |we are )?not able to (go into|discuss|share|"
    r"provide|give|get into)|"
    r"(can'?t|cannot|unable to) (really )?(go into|discuss|share|say|"
    r"provide|get into|give)|"
    r"(that|this|those) (is|are) (something|details?) "
    r"(i|we) (can'?t|cannot|don'?t))", re.I)

# Pushing the answer away when an approved answer exists.
DEFERS = re.compile(
    r"((hiring )?manager|recruiter|director|hr)\b[^.?!]{0,40}\b"
    r"(can|will|would|is able to|to)\s+"
    r"(go over|go through|run through|explain|cover|discuss|answer|"
    r"clarify|walk|provide|give|share)|"
    r"(i|we)('| wi)?ll have the (hiring )?(manager|recruiter)|"
    r"that'?s something the (hiring )?(manager|recruiter)|"
    r"(go over|discuss|cover) (that|it|those|all of that|the details) "
    r"(on|during|in|at) the (call|interview|zoom|meeting)|"
    r"not able to (go into|discuss|share)|"
    r"(during|in) (the|your) (interview|zoom|meeting)", re.I)

_COMPILED = [(n, re.compile(q, re.I), a, re.compile(m, re.I))
             for n, q, a, m in REBUTTALS]


def match(question):
    """Which approved rebuttals this question is asking for, if any."""
    return [(n, a, m) for n, q, a, m in _COMPILED if q.search(question or "")]


def score(question, reply):
    """(topic, verdict, approved answer) for one exchange, or None.

    verdict: "gave_it" | "deflected" | "ignored"
    """
    hits = match(question)
    if not hits:
        return None
    name, approved, must = hits[0]
    body = " ".join((reply or "").split())
    if REFUSES.search(body):
        return name, "deflected", approved
    if must.search(body):
        return name, "gave_it", approved
    if DEFERS.search(body):
        return name, "deflected", approved
    return name, "ignored", approved


# HOUSE STYLE, not content. Megan 2026-09-27: "I don't like that the company
# is in all caps", then "I don't like an all caps address either" — and the
# standing house rule is title-cased names. A shouted line is a fault whatever
# else the reply gets right, so it is counted apart from whether the question
# was answered. Exclusions are the genuine initialisms; the rest is shouting.
SHOUTING = re.compile(
    r"\b(?!AT&T|ATT|USA|PST|CST|EST|CDT|EDT|ASAP|HR|ID|OK|B2B|D2D|ZIP|TX|"
    r"NY|CA|FL|AM|PM|SMS|FAQ|CEO|COO|LLC|INC)"
    r"[A-Z]{4,}(?:[ ,.&-]+[A-Z0-9]{2,})*")


# "ZOOM: https://..." is a field LABEL in the Directions template, not
# shouting in a sentence, and at 2,065 uses it drowned the fault Megan
# actually named. A capitalised word immediately followed by a colon is a
# label; anything else in block capitals is shouting.
LABEL = re.compile(r"^[A-Z0-9 ]{2,20}:")


# A company signature is not shouting either. "ALPHALETE MARKETING, INC"
# is how the business is spelled, and flagging it told Leticia Robinson she
# shouted five times for typing her employer's name. A run made up ENTIRELY
# of brand words and corporate vocabulary is a name; one word of anything
# else and it is back to being a shout.
CORPORATE = set("""ALPHALETE VANTURA INC LLC CORP CORPORATION LTD CO
COMPANY GROUP MARKETING ENTERPRISES SOLUTIONS HOLDINGS THE AND OF""".split())


def _is_company_name(run):
    words = [w for w in re.split(r"[^A-Z0-9&]+", run.upper()) if w]
    return bool(words) and all(w in CORPORATE for w in words)


# An address or link is not shouting. AppStream echoes the applicant's own
# email back in capitals ("verify that your email address is
# VEGAMARTHA01@GMAIL.COM") and every one of the last three flags was that.
ADDRESSY = re.compile(r"\S+@\S+|https?://\S+|\S+\.(?:com|net|org|io|co|edu)\b",
                      re.I)


def _addressy_spans(body):
    return [(m.start(), m.end()) for m in ADDRESSY.finditer(body)]


_JOB_RE = None


def _is_job_title(run):
    """Is this capitalised run the job NAME rather than shouting?

    AppStream carries the job ad's own title into the templates, and the ads
    are written in capitals: "ENTRY LEVEL CUSTOMER REPRESENTATIVE". Every one
    of Aisha Ceron's 14 "shouts" in 11280 was that string — a recruiter told
    she shouts 14 times would rightly say she wrote none of them. Same trap
    as the 36 "sent people to Grand Prairie" messages that were job-ad
    titles. Single-sourced off analyze.JOB_TITLE so the two lists cannot
    drift; imported late because analyze imports this module."""
    global _JOB_RE
    if _JOB_RE is None:
        from automations.sms_audit.analyze import JOB_TITLE
        _JOB_RE = re.compile(JOB_TITLE, re.I)
    return bool(_JOB_RE.search(run))


def shouts(text):
    """The shouted run in this message, or None."""
    body = " ".join((text or "").split())
    skip = _addressy_spans(body)
    for m in SHOUTING.finditer(body):
        tail = body[m.end():m.end() + 2]
        if tail.startswith(":"):
            continue                      # a field label, not shouting
        if any(a < m.end() and m.start() < b for a, b in skip):
            continue                      # inside an email address or link
        got = m.group(0).strip(" ,.&-")
        if got and not _is_job_title(got) and not _is_company_name(got):
            return got
    return None


# Saying there is a BASE pay is itself a fault, not just an incomplete
# answer (Raf via Megan, 2026-09-27). The ARS doc still carries the older
# "base salary is determined on your background/experience" line, so this
# is a wording bookers are being taught, and it needs naming wherever it
# appears rather than quietly passing as a correct pay answer.
# "touch base on the pay" is not a base pay (Megan 2026-11-15, 11280).
SAYS_BASE = re.compile(r"(?<!touch\s)\bbase\s+(weekly\s+)?(pay|salary|rate)\b|"
                       r"(?<!touch\s)\bbase\b(?=[^.?!]{0,30}\b(pay|salary))",
                       re.I)


# ---------------------------------------------------------- retail

# Megan 2026-11-17: "if they're on Box, B2B, or any door-to-door campaign,
# which is mainly what we'll be working with, no one should ever be saying
# retail. So if the word retail is used or they're saying it's a retail
# position, that should red flag really quickly." Camila (Aptel) the same
# day: applicants "thought they would be working at a store" after the AI
# texted "AT&T Retail Associate" and "Yes, this is an in-store position".
# Every campaign we run is door-to-door, so an office with no campaign on
# file is checked too; only a campaign that IS retail switches it off.
OFFICE_CAMPAIGN = {}
RETAIL_CAMPAIGNS = {"retail", "in-store", "in store", "store"}
_RETAIL = re.compile(
    r"\bretail\b|\bin[- ]store\b"
    r"|\b(?:at|in|inside)\s+(?:an?|the)\s+(?:at&t\s+|att\s+)?store\b"
    r"|\bstore\s+(?:position|job|role)\b", re.I)
# "this is NOT a retail job" is the right answer, not the mistake
_NOT_BEFORE = re.compile(
    r"\b(?:not|isn'?t|aren'?t|never|no|nor|instead of)\b[^.!?]{0,80}$",
    re.I)


# The job ad's own title ("AT&T Retail Associate (Spanish Needed)") rides
# into every template and AI text through adPostingTitle. That is one fix
# at the ad, not a mistake by whoever sent it, so the grade card counts it
# once for the office (retail_titles) and per-person checks skip it.
RETAIL_TITLE = re.compile(
    r"(?:AT&T\s+|ATT\s+)?Retail\s+(?:Sales\s+)?(?:Associate|Representative|"
    r"Rep|Consultant|Specialist)(?:\s*\([^)]{0,30}\))?", re.I)


def retail_titles(texts):
    """Counter of job titles with 'Retail' in them, across `texts`."""
    import collections as _c
    out = _c.Counter()
    for t in texts or ():
        for m in RETAIL_TITLE.finditer(" ".join((t or "").split())):
            out[" ".join(m.group(0).split())] += 1
    return out


def set_campaign(office, campaign):
    if (campaign or "").strip():
        OFFICE_CAMPAIGN[str(office)] = campaign.strip().lower()
    else:
        OFFICE_CAMPAIGN.pop(str(office), None)


def says_retail(office, text, titles_too=True):
    """The words calling a door-to-door job retail / in-store, or None.
    `titles_too=False` ignores the ad's job title (see RETAIL_TITLE)."""
    if OFFICE_CAMPAIGN.get(str(office or "")) in RETAIL_CAMPAIGNS:
        return None
    body = " ".join((text or "").split())
    if not titles_too:
        body = RETAIL_TITLE.sub("the job", body)
    for m in _RETAIL.finditer(body):
        # Nirisy, 11280: "is not based inside Costco, Sam's Club, Walmart,
        # or other retail stores" - the "not" sits 50+ characters back.
        if not _NOT_BEFORE.search(body[max(0, m.start() - 100):m.start()]):
            return m.group(0)
    return None


def says_base_pay(text):
    m = SAYS_BASE.search(" ".join((text or "").split()))
    return m.group(0).strip() if m else None


# The office each account should be naming. Per ACCOUNT, and the SAME at
# every stage of the process: Megan 2026-09-27, "carlos' account has a
# different address than that because he's in another office", and "Raf's
# always go to Irving address regardless of where they are in the interview
# process. Carlos has the same for his location." The ARS doc's separate
# Grand Prairie "2nd Confirmation" address is Carlos's own office, not a
# second-round venue for Raf's candidates.
#
# 24065 has never sent a correct one: 21 "Unit 232", 2 "3000 Premier Drive",
# and 6 sending Raf's candidates to Carlos's Grand Prairie office.
OFFICE_ADDRESS = {
    # Moved to Plano; Megan 2026-11-16: "fully the tennyson one".
    "11280": "5217 Tennyson Pkwy, Suite 100, Plano, Texas 75024",
    "23965": "3100 Premier Drive, Suite 207, Irving, Texas 75063",
    "24065": "3100 Premier Drive, Suite 207, Irving, Texas 75063",
    # Confirmed by Megan in her own words, 2026-09-27.
    "11580": "1901 N Highway 360, Suite 610, Grand Prairie, Texas 75050",
}
# A temporary spot an office used for a while, on top of its real address:
# {office: [(address, last_day_it_was_right or None)]}. A text naming it
# passes if it was sent on or before that day (None = still in use).
# Megan 2026-11-16: 11280's 6865 Windcrest Dr, Suite 200, Plano was
# temporary, and "the address now is fully" 5217 Tennyson Pkwy — so a
# Windcrest text from today on is wrong.
TEMP_ADDRESSES = {
    "11280": [("6865 Windcrest Drive, Suite 200, Plano, Texas 75024",
               __import__('datetime').date(2026, 11, 15))],
}

# \b on BOTH sides of the suffix. Without the leading one, "Rd" matched
# the "rd" inside "forward", so "Meeting ID: 293 507 7152 We look forward
# to speaking with you" was read as a street address and counted against
# the office's wrong-address rule (Megan 2026-10-06: "last one isn't an
# address"). A Zoom meeting id is five figures and a sentence away from
# looking like one.
_STREET = re.compile(r"(\d{3,5})\s+([A-Za-z0-9.' ]{1,28}?)\s*"
                     r"\b(Dr|Drive|St|Street|Rd|Road|Blvd|Hwy|Highway|Ln|Lane)"
                     r"\b[^.!?\n]{0,40}", re.I)
# \b before the keyword, or "Ste" matches inside "yesterday" and captures
# "rday" as the suite number — which is how "The text and email I sent
# yesterday has 3100 Premier Drive Suite 207 Irving" was reported as the
# WRONG address in a week when it was the right one (Megan 2026-10-06:
# "this address was correct on this week").
_UNIT = re.compile(r"\b(Unit|Suite|Ste\.?)\s*(\w+)", re.I)
# A suite written "#100" (Aya Al-Khafaji's 22992 has "6535 E 82nd St #100"
# on file). Only looked for in the address itself, never the whole text:
# "#1 on our list" is not a suite. Without it every correct address there
# read as "left the suite off" — 196 of one recruiter's texts in 5 weeks
# (Megan 2026-12-08).
_HASH_UNIT = re.compile(r"#\s*(\d\w*)")


def _unit(text, street=None):
    """The suite in `text` ("Suite 100", "Ste 200", "Unit 4"), or a "#100"
    inside `street` (the address part of the text; the whole of `text` when
    it is an address on file). None when there is none."""
    u = _UNIT.search(text or "")
    if u:
        return u.group(2)
    h = _HASH_UNIT.search(text if street is None else street)
    return h.group(1) if h else None


# An office that MOVES makes every past message wrong overnight unless the
# audit knows when it moved. Megan 2026-10-01: "we are moving to a new
# frisco locatoin tomorrow". Without this, changing the address would have
# flagged six weeks of correct Irving messages as sending people to the
# wrong building — and once the move lands, a message still saying Irving
# would quietly pass.
#
# {office: [(effective_from or None, address)]}, oldest first. `None` means
# "since forever". Filled from the office row when there is one.
ADDRESS_HISTORY = {}


def address_on(office, when=None):
    """The address this office was using on `when` (a date). Falls back to
    OFFICE_ADDRESS when nothing has moved."""
    hist = ADDRESS_HISTORY.get(office)
    if not hist:
        return OFFICE_ADDRESS.get(office)
    best = None
    for start, addr in hist:
        if start is None or (when is not None and when >= start):
            best = addr
        elif when is None:
            # no date to judge by: the CURRENT address is the last one
            # whose start has already arrived
            import datetime as _dt
            if start <= _dt.date.today():
                best = addr
    return best or OFFICE_ADDRESS.get(office)


def set_address_history(office, current, previous=None, changed=None):
    """Record a move. `changed` is the date `current` took effect."""
    if previous and changed:
        ADDRESS_HISTORY[office] = [(None, previous), (changed, current)]
    elif current:
        ADDRESS_HISTORY[office] = [(None, current)]


def wrong_address(office, text, when=None):
    """The offending address in this message, or None.

    Flags a street number or a suite that is not this office's ON THE DAY
    the message was sent."""
    want = address_on(office, when)
    if not want:
        return None
    body = " ".join((text or "").split())
    m = _STREET.search(body)
    if not m:
        return None
    unit = _unit(body, m.group(0))
    import datetime as _d
    day = when.date() if isinstance(when, _d.datetime) else when
    temps = [a for a, last in TEMP_ADDRESSES.get(office, [])
             if last is None or (day is not None and day <= last)]
    for ok in [want] + temps:
        # A suite is only judged when the address on file has one. 19833's
        # AI Settings say "12727 Featherwood Dr, Houston" with no suite, so
        # every email naming "Suite 106" there was called the wrong
        # address (Megan 2026-11-16: "this is confusing").
        if m.group(1) in ok and not (
                unit and _unit(ok)
                and unit.lower() not in ok.lower()):
            return None
    return m.group(0).strip()


# ---------------------------------------------------------------- Zoom

# Which meeting this office actually uses, per round. Set from the office
# tab (set_zoom) rather than hardcoded: Megan 2026-10-06, "the house rules
# will need to adapt per office. We will need to get their location/how
# they conduct interviews/zoom links/ect".
OFFICE_ZOOM = {}

# A Zoom meeting is 9-11 digits. Match the id wherever it appears — in the
# link, after "Meeting ID:", with or without the spaces Zoom prints.
# A link never has spaces in it, so its id is one unbroken run of digits:
# "…/j/2359226159 10 minutes early" is meeting 2359226159, not 235922615910.
_ZOOM_LINK = re.compile(r"https?://[\w.-]*zoom\.us/\S*?(\d{9,11})(?!\d)",
                        re.I)
_ZOOM_ID = re.compile(r"meeting\s*id[:\s]*(\d[\d\s]{8,14}\d)", re.I)


def _digits(s):
    return re.sub(r"\D", "", s or "")


def _meeting_id(s):
    """The meeting number in a link, a printed Meeting ID, or a bare id.

    Not every digit in a link: "us06web" put a stray 06 in front of
    Figspire's 2359226159 (office 23132), so every correct link it sent
    read as the wrong room — 186 of Jamilyk Zavala's 187 "house rules" for
    the week ending 2026-12-05 (Megan 2026-12-07)."""
    s = s or ""
    m = _ZOOM_LINK.search(s) or _ZOOM_ID.search(s)
    if m:
        return _digits(m.group(1))
    return "" if "zoom.us" in s.lower() else _digits(s)


def set_zoom(office, ids):
    """Record the meeting ids this office is allowed to send. Takes links,
    printed ids or bare digits, in any mix."""
    good = {_meeting_id(i) for i in (ids or []) if _meeting_id(i)}
    if good:
        OFFICE_ZOOM[office] = good
    else:
        OFFICE_ZOOM.pop(office, None)


def wrong_zoom(office, text, when=None):
    """A Zoom meeting in this message that is not one of the office's.

    Silent when the office has not told us its links — a fact nobody
    supplied is never a pass, and `offices.missing_fields` already reports
    the gap. Without that guard every office with a blank config row would
    have every Zoom link it ever sent flagged."""
    good = OFFICE_ZOOM.get(office)
    if not good:
        return None
    body = " ".join((text or "").split())
    for pat in (_ZOOM_LINK, _ZOOM_ID):
        for m in pat.finditer(body):
            if _digits(m.group(1)) not in good:
                return m.group(0).strip()
    return None


# --------------------------------------------------------------- pay range

# What this office actually pays, so the figure check is theirs and not
# Raf's. The WORD "base" is ruled out everywhere (Megan 2026-09-27) and
# stays global; only the numbers are per office.
OFFICE_PAY = {}


def set_pay(office, low=None, high=None):
    try:
        lo = float(str(low).replace(",", "").replace("$", "")) if low else None
        hi = float(str(high).replace(",", "").replace("$", "")) if high else None
    except ValueError:
        return
    if lo or hi:
        OFFICE_PAY[office] = (lo, hi)
    else:
        OFFICE_PAY.pop(office, None)


_WEEKLY_FIGURE = re.compile(
    r"\$\s?([\d,]{3,7})(?:\s*(?:-|to|–)\s*\$?\s?([\d,]{3,7}))?"
    r"(?=[^.?!]{0,40}\b(?:a|per|each|/)\s*week\b|[^.?!]{0,20}\bweekly\b)",
    re.I)


def pay_outside_range(office, text, when=None):
    """A weekly figure this office does not actually pay, or None."""
    rng = OFFICE_PAY.get(office)
    if not rng:
        return None
    lo, hi = rng
    body = " ".join((text or "").split())
    for m in _WEEKLY_FIGURE.search(body), None:
        if not m:
            break
        for grp in (m.group(1), m.group(2)):
            if not grp:
                continue
            try:
                v = float(grp.replace(",", ""))
            except ValueError:
                continue
            if (lo and v < lo) or (hi and v > hi):
                return m.group(0).strip()
    return None
