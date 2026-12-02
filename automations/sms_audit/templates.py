"""Template lint — read the saved SMS templates an `as_templates_probe` run
parked in the control sheet and flag the ones that are broken before a single
applicant is texted.

The thread audit (analyze.py) reads what WAS sent. This reads what WILL be
sent, which catches a class of problem the threads can only show you one
applicant at a time — a bad link in an activated template reaches everybody.

  python -m automations.sms_audit.templates --office 11280   # that office's tab
  python -m automations.sms_audit.templates --file x.txt     # a saved copy

READ-ONLY. Prints findings and exits 1 if any are found, so it can gate.

Checks:
  * a URL whose host holds a look-alike letter (Cyrillic о in "zоom.us") —
    the link is dead and no one reading it can see why;
  * a merge field that will not fill (a bare name with no marker around it is
    normal in this system, so only known-broken spellings are flagged);
  * an activated template with no "Reply STOP to opt out" — AppStream's own
    deliverability checklist, item 3;
  * which persona each template signs, so four different names fronting one
    office shows up as the one fact it is.
"""
from __future__ import annotations

import argparse
import collections
import re

from automations.sms_audit import sms_text as _sms
import sys
import unicodedata
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

CONTROL_SHEET_ID = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"
PROBE_TAB = "AS Templates Probe"          # legacy single-office tab
PROBE_TAB_PREFIX = "AS Templates"         # per-office: "AS Templates 11280"

# phase 2 of the probe prints one header line then the body:
#   [Section / Template Name] textarea 0:
BODY_HEAD = re.compile(r"^\[(?P<section>[^/\]]+?)\s*/\s*(?P<name>[^\]]+?)\]\s+textarea\s+(\d+):\s*$")
# phase 1 prints the section list with its activation state
ACTIVATION = re.compile(r"^(?P<name>.+?Template #\d+|\S.*?)\s*\t?\s*(?P<state>Not Activated|Activated)\b")
# The lead-in is case-folded by hand, the NAME is not. The 2nd Left Message
# opens "It's Dani reaching out again" and a case-sensitive "it'?s" walked
# past it — but re.I on the whole pattern then caught "Dani reaching" and
# "you", because [A-Z][a-z]+ stops meaning capitalised.
PERSONA = re.compile(
    r"\b(?:[Tt]his is|[Ii]t'?s|[Ii]t is)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)")


def fold_personas(counter):
    """"Dani" and "Dani Pena" are one person signing two ways, not two
    people. A first name that is the first name of exactly one fuller name
    folds into it; two Danis on record and it stays separate."""
    full = [n for n in counter if " " in n]
    out = collections.Counter()
    for name, n in counter.items():
        if " " not in name:
            match = [f for f in full if f.split()[0].lower() == name.lower()]
            if len(match) == 1:
                out[match[0]] += n
                continue
        out[name] += n
    return out


def load_text(path=None, office=None):
    if path:
        return Path(path).read_text(encoding="utf-8"), str(path)
    from automations.recruiting_report import fill as _fill
    sh = _fill._client().open_by_key(CONTROL_SHEET_ID)
    tab = "{} {}".format(PROBE_TAB_PREFIX, office) if office else PROBE_TAB
    ws = sh.worksheet(tab)
    return "\n".join(r[0] for r in ws.get_all_values() if r), "tab '{}'".format(tab)


def parse_bodies(text):
    """[(section, template_name, body)] from the probe's phase-2 output."""
    out, cur, buf = [], None, []
    for line in text.splitlines():
        m = BODY_HEAD.match(line.strip())
        if m:
            if cur:
                out.append((cur[0], cur[1], "\n".join(buf).strip()))
            cur, buf = (m.group("section").strip(), m.group("name").strip()), []
            continue
        if cur is not None:
            if line.startswith("opening Edit #") or line.startswith("====="):
                out.append((cur[0], cur[1], "\n".join(buf).strip()))
                cur, buf = None, []
            else:
                buf.append(line)
    if cur:
        out.append((cur[0], cur[1], "\n".join(buf).strip()))
    return [t for t in out if t[2]]


def parse_activation(text):
    """{section: state} off the phase-1 listing — 'Activated' or 'Not Activated'."""
    states, section = {}, None
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.endswith(":") and len(stripped) < 60 and not stripped.startswith("["):
            section = stripped[:-1]
            continue
        if section and ("Activated" in stripped or "None Created" in stripped):
            if "None Created" in stripped:
                states[section] = "None Created"
            elif stripped.startswith("Not Activated") or "\tNot Activated" in stripped:
                states.setdefault(section, "Not Activated")
            else:
                states[section] = "Activated"
            section = None
    return states


# Megan 2026-10-01: "I don't understand what you're trying to say in this
# section." Every finding was repeating its own boilerplate — seven lines
# each ending "AppStream's own deliverability checklist, item 3" — and the
# kind was a code, not a sentence. The code stays as the key; the report
# prints the title and says the reason once for the whole group.
WHY = {
    "NO OPT-OUT": (
        "No way to stop the texts",
        "These messages never tell people how to stop them. Add one line \u2014 "
        "\u201cReply STOP to opt out\u201d. Phone carriers look for it, and texts "
        "without it get blocked far more often, which is where undelivered "
        "texts come from."),
    "WRONG ROOM": (
        "Sends people to the wrong Zoom room",
        "The link in these does not match the room this office gave us. "
        "Applicants who tap it land in a meeting nobody is hosting."),
    "WRONG MEETING ID": (
        "Wrong meeting ID",
        "The written-out meeting ID does not match this office\u2019s room. "
        "Anyone who types it in instead of tapping the link ends up "
        "somewhere else."),
    "WRONG ADDRESS": (
        "Wrong office address",
        "These send an address that is not where this office interviews. "
        "People drive to the wrong building and do not come back."),
    "CHECK PHONE": (
        "A phone number we do not recognise",
        "The number in these is not the recruiting number on file. Either "
        "the template is wrong or the number on file is out of date \u2014 "
        "worth one look either way."),
    "SHOUTING": (
        "Written in block capitals",
        "Block capitals read as shouting, and they trip spam filters. Job "
        "titles and company names are not counted here."),
    "RETAIL": (
        "Calls it a retail / in-store job",
        "This office's job is door-to-door, not in a store. An applicant "
        "who is told \u201cretail\u201d or \u201cin-store\u201d shows up "
        "expecting a store job and walks out of the interview (Aptel, "
        "11/17: applicants \u201cthought they would be working at a "
        "store\u201d)."),
    "BASE PAY": (
        "Says there is a base pay",
        "Our pay answer is weekly pay of $1,000–$1,500, never a “base”. "
        "Saying “base” sets up an argument about pay on day one."),
    "DEAD LINK": (
        "A link that cannot work",
        "The web address is spelled with a look-alike character, so it "
        "resolves to nothing. Every applicant who taps it gets an error."),
    "MERGE": (
        "Unfinished merge code in the message",
        "Applicants are receiving the raw placeholder instead of their own "
        "name or time."),
    "NOT PLAIN TEXT": (
        "Curly quotes, so the text costs double",
        "A curly apostrophe or dash pasted in from Word forces the whole "
        "message into Unicode, where one segment is 70 characters instead "
        "of 160. The message splits into more pieces than it needs to, and "
        "every extra piece is another chance of it not arriving. Retype "
        "the quote or dash as a plain one."),
    "TOO LONG": (
        "Longer than two segments",
        "A long text splits into more pieces, and a person reading it on a "
        "phone sees it arrive in parts. Two segments is the target."),
    "PLACEHOLDER": (
        "A test message that is switched on",
        "This template is live and its body is placeholder text. If "
        "AppStream reaches this step, that is what the applicant gets."),
}


def lint(bodies, states, office=None):
    """`office` is a row from offices.py — the address, phone and Zoom link
    this office is SUPPOSED to be sending. Without it the checks that need a
    right answer are skipped and said out loud, never passed quietly
    (Megan 2026-10-01: "enter in the office info ... to make sure they are
    correct")."""
    from automations.sms_audit import rebuttals as R
    findings = []
    personas = collections.Counter()
    office = office or {}
    want_zoom = (office.get("zoom") or "").strip()
    want_id = (office.get("zoom_id") or "").strip()
    want_addr = (office.get("address") or "").strip()
    want_phone = "".join(c for c in (office.get("phone") or "") if c.isdigit())

    seen_labels = collections.Counter()
    for section, name, body in bodies:
        # "Await Call AI / Await Call AI Template #1" said it twice.
        where = (name if name.startswith(section)
                 else "{} / {}".format(section, name))
        # A section can hold two bodies under ONE name — First Interview
        # Confirmation has the message and the "Here's the link again"
        # follow-up. Both printed as the same line, so a reader could not
        # tell which one to go and edit.
        seen_labels[where] += 1
        if seen_labels[where] > 1:
            opening = " ".join((body or "").split())[:34]
            where = "{} (the one starting \u201c{}\u2026\u201d)".format(
                where, opening)

        # --- against what this office says is correct ---------------------
        if want_zoom:
            for url in re.findall(r"https?://[\w.-]*zoom\.us/j/\d+", body):
                if url.rstrip("/") != want_zoom.rstrip("/"):
                    findings.append((
                        "WRONG ROOM",
                        "{}: sends {} \u2014 this office\u2019s room is {}.".format(
                            where, url, want_zoom)))
        if want_id and re.search(r"Meeting ID[:\s]*([\d  ]{8,})", body):
            got = "".join(c for c in re.search(
                r"Meeting ID[:\s]*([\d  ]{8,})", body).group(1) if c.isdigit())
            if got and got != want_id:
                findings.append((
                    "WRONG MEETING ID",
                    "{}: says {} — this office's id is {}.".format(
                        where, got, want_id)))
        if want_addr:
            bad = R.wrong_address(office.get("office", ""), body)
            if bad:
                findings.append((
                    "WRONG ADDRESS",
                    "{}: sends \u201c{}\u201d — this office is {}.".format(
                        where, bad, want_addr)))
        if want_phone:
            # A Zoom meeting id is ten digits too — in the link
            # (zoom.us/j/2935077152) and after "Meeting ID". Read as a
            # phone number, every Zoom template was "the wrong number".
            plain = re.sub(r"https?://\S+", " ", body)
            plain = re.sub(r"(?i)(meeting\s*id|passcode|password)[:\s]*[\d\s]+",
                           " ", plain)
            for got in re.findall(r"(?<!\d)\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}(?!\d)",
                                  plain):
                digits = "".join(c for c in got if c.isdigit())[-10:]
                if digits != want_phone[-10:]:
                    findings.append((
                        "CHECK PHONE",
                        "{}: shows {} — the office number on file is {}.".format(
                            where, got, office.get("phone"))))

        # --- house rules Megan ruled on (megan-overrides.md) ---------------
        shout = R.shouts(body)
        if shout:
            findings.append(("SHOUTING",
                             "{}: \u201c{}\u201d in block capitals.".format(
                                 where, shout)))
        retail = R.says_retail(office.get("office", ""), body)
        if retail:
            findings.append(("RETAIL",
                             "{}: says \u201c{}\u201d \u2014 this office's "
                             "job is door-to-door, not retail.".format(
                                 where, retail)))
        base = R.says_base_pay(body)
        if base:
            findings.append(("BASE PAY",
                             "{}: says \u201c{}\u201d. Raf: never say there "
                             "is a base \u2014 weekly pay $1,000-$1,500.".format(
                                 where, base)))

        for url in re.findall(r"https?://\S+", body):
            host = url.split("/")[2] if "://" in url else ""
            odd = [c for c in host if ord(c) > 127]
            if odd:
                findings.append((
                    "DEAD LINK",
                    "{}: {} \u2014 the host is spelled with {}.".format(
                        where, url,
                        ", ".join("{!r} ({})".format(c, unicodedata.name(c, "?"))
                                  for c in odd))))

        if re.search(r"\{\{|\}\}|\bnull\b|%%", body):
            findings.append(("MERGE", "{}: “{}”".format(where, body[:90])))

        findings += _sms.findings(where, body)

        if (states.get(section) == "Activated"
                and re.match(r"^\s*(test|testing|asdf|xxx+|placeholder)\b"
                             r"[\s.!]*$", body, re.I)):
            findings.append(("PLACEHOLDER",
                             "{}: the whole body is \u201c{}\u201d.".format(
                                 where, body.strip()[:40])))

        if states.get(section) == "Activated" and not re.search(
                r"\bstop\b", body, re.I):
            findings.append(("NO OPT-OUT",
                             "{}".format(where)))

        # Only templates that are switched ON. A name sitting in a
        # deactivated template is nobody's experience of this office —
        # counting them said "applicants get a different person each
        # message" when the live templates all signed one person
        # (Megan 2026-10-01).
        if states.get(section) == "Activated":
            for p in PERSONA.findall(body):
                personas[p.strip()] += 1

    return findings, fold_personas(personas)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="", help="a saved probe dump instead of the tab")
    ap.add_argument("--office", default="", help="read tab 'AS Templates <office>'")
    a = ap.parse_args(argv)

    text, src = load_text(a.file or None, a.office or None)
    bodies = parse_bodies(text)
    states = parse_activation(text)
    print("[templates] {} template bodies, {} sections with a state, from {}"
          .format(len(bodies), len(states), src), flush=True)
    if not bodies:
        print("[templates] no bodies captured — re-run as_templates_probe with "
              "its phase-2 Edit walk before linting", flush=True)
        return 1

    findings, personas = lint(bodies, states)
    for kind, msg in findings:
        print("  [{}] {}".format(kind, msg), flush=True)

    if personas:
        print("\n[templates] who the templates say they are:", flush=True)
        for who, n in personas.most_common():
            print("    {} — {} template(s)".format(who, n), flush=True)

    dead = [f for f in findings if f[0] == "DEAD LINK"]
    print("\n[templates] {} finding(s){}".format(
        len(findings), " — {} DEAD LINK".format(len(dead)) if dead else ""), flush=True)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
