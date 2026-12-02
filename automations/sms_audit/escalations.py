# -*- coding: utf-8 -*-
"""The AI's canned answers — AppStream AI Settings -> Escalations (p=1504).

Megan 2026-10-01, having found the page: "I found where we can edit what
their AI responds with in app stream. Help me to give better responses and
not deflections" and "we should also audit this in the Jiriayah audit we're
building".

Each row is one situation the AI recognises, a routing choice (Clarify /
Escalate / Silent / Don't Escalate) and an optional Custom Message. This is
the SOURCE of most of what the message audit sees downstream: a deflection
in a thousand threads is usually one row here, not a thousand mistakes.

WHAT IT CHECKS
  * a situation applicants actually hit, routed Silent with no message —
    the applicant is answered with nothing at all
  * a message that deflects instead of answering (REFUSES / DEFERS)
  * a message that promises a call we may not make
  * pay wording against Raf's ruling: weekly $1,000-$1,500, never a "base",
    never "depending on background/experience"
  * block capitals, and an address that is not this office's

READ-ONLY. Reads output/escalations_<office>.json, written by
pull_escalations.py. No pull, no findings — never a quiet pass.
"""
from __future__ import annotations  # Lucy runs Python 3.9 — keep lazy

import json
import re

from automations.sms_audit import sms_text as _sms
from pathlib import Path

OUTPUT = Path(__file__).resolve().parents[2] / "output"

# Routing words as AppStream spells them.
SILENT = "silent"

# Situations where saying nothing is a real cost, because applicants ask
# these constantly — straight off the complaints the auditor already counts.
MUST_ANSWER = {
    "confusion about role type": "Confused about the job",
    "request for unprovided information": "They think it's a scam",
    "company name confusion": "Confused about the job",
    "compensation": "Pay",
    "schedule": "Hours",
    "location": "Where the office is",
}

WHY = {
    "RETAIL": ("The AI calls it a retail / in-store job",
               "This office's job is door-to-door, not in a store. An "
               "applicant told \u201cretail\u201d or \u201cin-store\u201d "
               "comes in expecting a store job (Aptel, 11/17: applicants "
               "\u201cthought they would be working at a store\u201d)."),
    "SILENT AND BLANK": (
        "The AI answers these with nothing",
        "This situation is set to Silent and has no custom message, so an "
        "applicant who hits it gets no reply at all. Either write a message "
        "or route it to someone who will answer."),
    "NO MESSAGE": (
        "No custom message set",
        "The AI falls back to its own wording here. Write the answer you "
        "want it to give instead of leaving it to guess."),
    "DEFLECTS": (
        "Pushes the question away instead of answering",
        "This tells the applicant someone else will explain later, so "
        "they leave without an answer. Answer the question right here, "
        "then invite them in."),
    "PROMISES A CALL": (
        "Promises a call by a certain time",
        "Handing a phone request to a person is right \u2014 that is what "
        "Escalate is for. The problem is the timing word. Applicants are "
        "already complaining the call never came by when we said. Say we "
        "will call; do not say when."),
    "PAY WORDING": (
        "Pay wording to update",
        "Our pay answer is weekly pay of $1,000–$1,500 plus bonuses or "
        "commission, and never the word “base”. This reply still uses "
        "the older wording."),
    "NOT PLAIN TEXT": (
        "Curly quotes, so the text costs double",
        "AppStream warns about this in its own editor. A curly apostrophe "
        "or dash forces the message into Unicode, where a segment is 70 "
        "characters instead of 160. Retype it as a plain one."),
    "TOO LONG": (
        "Longer than two segments",
        "Two segments is the target. Use the officeAddress1 / officeCity "
        "variables rather than typing the address out."),
    "GRAMMAR": (
        "Reads as a mistake",
        "A canned message goes out hundreds of times, so one slip here is "
        "not one typo \u2014 it is every applicant who hits this situation."),
    "SHOUTING": (
        "Written in block capitals",
        "Block capitals read as shouting and trip spam filters."),
    "WRONG ADDRESS": (
        "Wrong office address",
        "The address here is not where this office interviews."),
}

# Ruling 1 in megan-overrides.md is narrower than I first read it: "Either
# pay answer is fine ... ONLY the word 'base' is ruled out." I had also been
# flagging "depending on background/experience", which is the ARS doc's
# phrasing around the word rather than the word itself. Megan, shown the
# live message on 2026-10-01: "I think this is worded okay." So the check is
# the word "base", and a weekly figure under the $1,000 floor.
PAY_BAD = re.compile(r"(\$\s?[1-9]\d{2}\b(?!\d)|\bbase\b)", re.I)
PAY_TOPIC = re.compile(r"(pay|salar|earn|compensat|\$)", re.I)

# Megan 2026-10-01, correcting me on the phone row: "We shouldn't have them
# pick a time, a recruiter will lose track. It seems an escalation call is
# that the text is highlighted so a recruiter knows to get to it."
#
# So handing a phone request to a person is the RIGHT answer, not a
# deflection — Escalate is the mechanism. What breaks is the TIME WORD.
# "we'll give you a call" is a promise the highlight can keep; "we'll give
# you a call shortly" is the one that produced "no one called me. I waited
# for over an hour." Only the timed version is a finding.
SOON = (r"shortly|soon|today|right away|right now|in a (few|couple)|"
        r"within the (hour|next)|momentarily|asap|straight away|"
        r"in \d+ ?(min|hour)")
ESC_CALL_PROMISE = re.compile(
    r"((give you a call|call you|reach out to you|get back to you|"
    r"(someone|somebody|a member|our team|the team)[^.]{0,40}"
    r"(call|reach out|contact|follow up))[^.!?]{0,30}(" + SOON + r"))"
    r"|((" + SOON + r")[^.!?]{0,30}(give you a call|call you|reach out))",
    re.I)


def load(office):
    """[{name, category, description, message, routing}] or ([], None)."""
    f = OUTPUT / "escalations_{}.json".format(office)
    if f.exists():
        rows = json.loads(f.read_text(encoding="utf-8"))
        src = str(f)
    else:
        # Pulled on Lucy 2, read anywhere: same tab as the settings.
        from automations.sms_audit import ai_settings_tab as TAB
        _i, _p, rows, src = TAB.read(office)
        if not src:
            return [], None
    out = []
    for r in rows:
        out.append({
            "name": (r.get("name") or "").strip(),
            "category": (r.get("category") or "").strip(),
            "description": (r.get("description") or "").strip(),
            "message": (r.get("message") or "").strip(),
            "routing": (r.get("routing") or "").strip(),
        })
    return out, src


def lint(rows, office=None):
    """[(kind, text)] — same shape as templates.lint, so the report renders
    both the same way."""
    from automations.sms_audit import rebuttals as R
    from automations.sms_audit.analyze import CALL_PROMISE
    from automations.sms_audit import analyze as _A
    office = office or {}
    findings = []
    for r in rows:
        where = r["name"] or r["category"] or "(unnamed)"
        msg, routing = r["message"], r["routing"].lower()
        key = r["name"].strip().lower()

        if not msg:
            if routing == SILENT and any(k in key for k in MUST_ANSWER):
                findings.append((
                    "SILENT AND BLANK",
                    "{}: applicants ask this constantly — it is one of the "
                    "complaints the audit counts — and the AI says "
                    "nothing.".format(where)))
            else:
                findings.append(("NO MESSAGE", where))
            continue

        if R.REFUSES.search(msg) or R.DEFERS.search(msg):
            findings.append((
                "DEFLECTS", "{}: “{}”".format(where, msg[:130])))
        if CALL_PROMISE.search(msg) or ESC_CALL_PROMISE.search(msg):
            findings.append((
                "PROMISES A CALL", "{}: “{}”".format(where, msg[:130])))
        if PAY_TOPIC.search(msg) and PAY_BAD.search(msg):
            findings.append((
                "PAY WORDING", "{}: “{}”".format(where, msg[:160])))
        findings += _sms.findings(where, msg)

        for kind, detail in _A.proofread(msg):
            findings.append((
                "GRAMMAR", "{}: {} \u2014 \u201c{}\u201d".format(
                    where, kind, detail)))

        retail = R.says_retail(office.get("office", ""), msg)
        if retail:
            findings.append((
                "RETAIL", "{}: says \u201c{}\u201d \u2014 \u201c{}\u201d".format(
                    where, retail, msg[:130])))
        shout = R.shouts(msg)
        if shout:
            findings.append((
                "SHOUTING", "{}: “{}” in block capitals.".format(
                    where, shout)))
        if office.get("address"):
            bad = R.wrong_address(office.get("office", ""), msg)
            if bad:
                findings.append((
                    "WRONG ADDRESS",
                    "{}: says “{}” — this office is {}.".format(
                        where, bad, office["address"])))
    return findings
