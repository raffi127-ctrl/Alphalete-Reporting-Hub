"""The auditor of the second-round contacts: does what was saved match ApplicantStream?

Runs after EVERY second-round load, 6:00 / 11:30 / 7pm (Eve, 2026-12-26: "un
auditor que coteje todos los dias en cada corrida"). It looks and tells, and it
corrects ONE thing: the email (Eve, 2026-12-30: "lucy updates the email to match
appstream's"; the team can edit it there at any time, and a contact keeps the
one it was saved with). Everything else is only told.

When an email is corrected (email_fixes): the number and the name match, the
card has at most one email, and that person's NEWEST ApplicantStream row has
one clear email. Never one already told about: those were settled by hand, some
because ApplicantStream was the one misspelled. Not on a run with a failed read.

Raf, 2026-12-26: an applicant's number came up under another person's name.
Two people's cards had been joined into one, and no job noticed: every writer
stops at "that phone is already saved" and never looks at the name on it.

READ-ONLY on ApplicantStream. It DMs Eve, once per problem:
  * WRONG NAME: a phone from ApplicantStream (second rounds of the last
    WEEKS weeks, Raf's offices on the `2R Contacts` tab) or from this week's / next
    week's OBCL sits on a card whose first name is somebody else's. The first
    name decides: a shared last name is not enough (a parent's card).
  * WRONG EMAIL: the number and the name match but the card has another
    email, or the email sits on somebody else's card (the BGC goes to it).
    An address misspelled the same way in every source cannot be seen here.
  * WRONG PHONE: the email and the name match but the card has another number.
  * NO CARD: a second round still ahead this week, by the day of the interview,
    with nobody saved under that phone or email. From 7pm on (--evening) today
    no longer counts: the cleanup has just taken out who wasn't brought on.
  * NO PHONE: an imported card with no phone number on it, so a call from that
    person shows no name (12/24's import: 20 cards, email only).

  * OBCL vs APPLICANTSTREAM (Eve, 2026-12-26): the same person with another
    phone, email or name on the OBCL than on ApplicantStream.

ApplicantStream is the source. Against the contacts, the OBCL only fills in new starts who are not
on ApplicantStream's list for those weeks (an older second round).

    python -m automations.reception_contacts_check.run --dry-run  # prints only
    python -m automations.reception_contacts_check.run            # DM what is new
    --no-appstream: OBCL and contacts only

Exit codes: 0 clean, 1 a source could not be read.
"""
from __future__ import annotations  # Lucy runs Python 3.9

import argparse
import datetime as dt
import difflib
import json
import re
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from typing import Dict, List, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.applicant_contacts.extract import phone10, pretty_phone

ACCOUNT = "alphaletereception@gmail.com"
STATE = Path(__file__).resolve().parents[2] / "output" / "reception_contacts_check" / "told.json"
SEEN = STATE.with_name("emails_seen.json")   # when each ApplicantStream email was first / last read
MAX_LINES = 25
PLACEHOLDERS = {"1111111111", "0000000000"}   # typed when there is no number
WEEKS = 5        # a start on the OBCL often had the second round weeks ago
_TAG = re.compile(r"\((?:2R|Wk)\b[^)]*\)", re.I)


# ---------- pure rules (tested) ----------

def tokens(name: str) -> List[str]:
    s = unicodedata.normalize("NFKD", _TAG.sub(" ", name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"['’.]", "", s)
    return re.findall(r"[a-z]+", s)


def _alike(a: str, b: str) -> bool:
    if a == b:
        return True
    if min(len(a), len(b)) == 1 and a[0] == b[0]:
        return True                          # an initial: "Reyes" / "R."
    if min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)):
        return True
    if min(len(a), len(b)) >= 3 and a[:3] == b[:3]:
        return True                          # Nicholas / Nickolas, Nate / Nathan
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.75


def same_person(source: str, card: str) -> bool:
    """The source's first name is somewhere on the card, or the card's first
    name is somewhere in the source. Blank on either side = can't tell."""
    a, b = tokens(source), tokens(card)
    if not a or not b:
        return True
    return any(_alike(a[0], t) for t in b) or any(_alike(b[0], t) for t in a)


def to_card(p: dict, groups: Dict[str, str]) -> dict:
    labels = [groups.get((m.get("contactGroupMembership") or {})
                         .get("contactGroupResourceName", ""), "")
              for m in p.get("memberships") or []]
    return {"id": p.get("resourceName", ""),
            "name": ((p.get("names") or [{}])[0].get("displayName") or "").strip(),
            "phones": sorted({phone10(x.get("value", "")) for x in p.get("phoneNumbers") or []}
                             - {""} - PLACEHOLDERS),
            "raw_phone": bool(p.get("phoneNumbers")),
            "emails": sorted({(x.get("value") or "").strip(" .,;").lower()
                              for x in p.get("emailAddresses") or []} - {""}),
            "imported": next((g for g in labels if g.startswith("Imported on")), "")}


def fill_in(main: List[dict], extra: List[dict]) -> List[dict]:
    """ApplicantStream rules (Eve, 2026-12-26). An OBCL row counts only for
    somebody ApplicantStream's list doesn't have, by phone or by email."""
    phones = {p["phone"] for p in main} - {""}
    mails = {(p.get("email") or "").lower() for p in main} - {""}
    return main + [p for p in extra if p["phone"] not in phones
                   and (p.get("email") or "").lower() not in mails]


def wrong_names(people: List[dict], cards: List[dict]) -> List[dict]:
    """people = [{'name', 'phone', 'where'}]. A number is fine when ANY card
    that carries it has the right name."""
    by_phone: Dict[str, List[dict]] = {}
    for c in cards:
        for ph in c["phones"]:
            by_phone.setdefault(ph, []).append(c)
    out, seen = [], set()
    for p in people:
        hits = by_phone.get(p["phone"]) or []
        if not hits or any(same_person(p["name"], c["name"]) for c in hits):
            continue
        c = hits[0]
        key = "name|%s|%s|%s" % (p["phone"], " ".join(tokens(p["name"])), " ".join(tokens(c["name"])))
        if key in seen:
            continue
        seen.add(key)
        out.append({"key": key, "phone": p["phone"], "name": p["name"], "where": p["where"],
                    "card": c["name"], "joined": len(c["phones"]) > 1})
    return out


def wrong_emails(people: List[dict], cards: List[dict]) -> List[dict]:
    """Same number + same name but none of the card's emails is the source's;
    or the source's email is only on cards with somebody else's name."""
    by_phone: Dict[str, List[dict]] = {}
    by_email: Dict[str, List[dict]] = {}
    for c in cards:
        for ph in c["phones"]:
            by_phone.setdefault(ph, []).append(c)
        for em in c["emails"]:
            by_email.setdefault(em, []).append(c)
    out, seen = [], set()
    for p in people:
        em = (p.get("email") or "").strip(" .,;").lower()
        if not em:
            continue
        owners = by_email.get(em) or []
        mine = [c for c in by_phone.get(p["phone"]) or [] if same_person(p["name"], c["name"])]
        if owners and not any(same_person(p["name"], c["name"]) for c in owners):
            kind, card, has = "other", owners[0]["name"], em
        elif mine and not any(em in c["emails"] for c in mine):
            kind, card = "differs", mine[0]["name"]
            has = ", ".join(e for c in mine for e in c["emails"])
        else:
            continue
        key = "email|%s|%s|%s|%s" % (kind, p["phone"], em, has)
        if key in seen:
            continue
        seen.add(key)
        out.append({"key": key, "kind": kind, "name": p["name"], "email": em,
                    "phone": p["phone"], "where": p["where"], "card": card, "has": has})
    return out


def newest_only(people: List[dict]) -> List[dict]:
    """One person (phone + name) with several ApplicantStream rows: only the
    rows of the latest day speak for the email. An older application with
    another address is not a difference. Rows with no "day" stay as they are."""
    last: Dict[str, List[dict]] = {}
    for p in people:
        if p.get("day") and p.get("email"):
            last.setdefault(p["phone"], []).append(p)
    return [p for p in people if not p.get("day") or not any(
        q["day"] > p["day"] and same_person(q["name"], p["name"])
        for q in last.get(p["phone"], []))]


def email_fixes(mails: List[dict], people: List[dict], cards: List[dict],
                told=frozenset()) -> List[dict]:
    """The email differences that can be corrected: [{**mail, 'id'}]. `people`
    is newest_only(). Anything unclear stays a notice."""
    out = []
    for m in mails:
        if m["kind"] != "differs" or m["where"] != "ApplicantStream" or m["key"] in told:
            continue
        if not re.fullmatch(r"[^@\s,;]+@[^@\s,;]+\.[a-z]{2,}", m["email"]):
            continue
        rows = {(p.get("email") or "").strip(" .,;").lower() for p in people
                if p["phone"] == m["phone"] and p["where"] == "ApplicantStream"
                and same_person(p["name"], m["name"])} - {""}
        mine = [c for c in cards if m["phone"] in c["phones"]]
        if rows == {m["email"]} and len(mine) == 1 and len(mine[0]["emails"]) <= 1:
            out.append(dict(m, id=mine[0]["id"]))
    return out


def note_emails(seen: Dict[str, dict], people: List[dict], now: str) -> Dict[str, dict]:
    """{phone|email: {"first", "last"}}: when this check first and last read that
    email on ApplicantStream. The lists carry no edit date, so this is how a
    change gets dated: between two runs."""
    out = {k: dict(v) for k, v in seen.items()}
    for p in people:
        em = (p.get("email") or "").strip(" .,;").lower()
        if p["where"] == "ApplicantStream" and p["phone"] and em:
            out.setdefault("%s|%s" % (p["phone"], em), {"first": now})["last"] = now
    return out


def when_changed(m: dict, seen: Dict[str, dict], people: List[dict]) -> str:
    """One line on where the two emails come from and since when. `seen` is
    from BEFORE this run. Says it when it can't be known."""
    def clock(iso):
        d = dt.datetime.fromisoformat(iso)
        return "%d/%d %d:%02d %s CT" % (d.month, d.day, d.hour % 12 or 12, d.minute,
                                        "AM" if d.hour < 12 else "PM")

    has = m["has"].split(", ") if m["has"] else []
    older = [p for p in people if p["where"] == "ApplicantStream" and p["phone"] == m["phone"]
             and (p.get("email") or "").strip(" .,;").lower() in has]
    if older:
        return "both are in ApplicantStream today, so probably applied more than once"
    before = [seen["%s|%s" % (m["phone"], e)] for e in has if "%s|%s" % (m["phone"], e) in seen]
    new = seen.get("%s|%s" % (m["phone"], m["email"]))
    if before:
        last = max(b["last"] for b in before)
        if not new:
            return "changed in ApplicantStream after %s" % clock(last)
        if new["first"] > last:
            return "changed in ApplicantStream between %s and %s" % (clock(last), clock(new["first"]))
    if new:
        return "in ApplicantStream since %s or before; change date unknown" % clock(new["first"])
    return "change date unknown"


def wrong_phones(people: List[dict], cards: List[dict]) -> List[dict]:
    """Same email + same name, and the card's number is another one. Quiet when
    any ApplicantStream row of that person has the card's number."""
    rows: Dict[str, List[dict]] = {}
    for p in people:
        em = (p.get("email") or "").strip(" .,;").lower()
        if em and p["phone"] and p["phone"] not in PLACEHOLDERS:
            rows.setdefault(em, []).append(p)
    saved = {ph for c in cards for ph in c["phones"]}
    out = []
    for c in cards:
        mine = [p for em in c["emails"] for p in rows.get(em, []) if same_person(p["name"], c["name"])]
        nums = sorted({p["phone"] for p in mine})
        if not c["phones"] or not nums or set(nums) & saved:
            continue
        out.append({"key": "phone|%s|%s" % (c["id"], ",".join(nums)), "name": mine[0]["name"],
                    "where": mine[0]["where"], "phone": nums[0], "has": c["phones"]})
    return out


def no_card(coming: List[dict], cards: List[dict]) -> List[dict]:
    """People with a second round still ahead whom nobody saved."""
    have = {x for c in cards for x in c["phones"] + c["emails"]}
    out, seen = [], set()
    for p in coming:
        em = (p.get("email") or "").strip(" .,;").lower()
        key = "nocard|%s|%s" % (p["phone"] or em, p["when"])
        if p["phone"] in have or em in have or key in seen:
            continue
        seen.add(key)
        out.append(dict(p, key=key))
    return out


def same_name(a: str, b: str) -> bool:
    """First AND last name agree (both sides are typed by the team, so a
    different last name is worth a look here)."""
    x, y = tokens(a), tokens(b)
    if not x or not y:
        return True
    return same_person(a, b) and (any(_alike(x[-1], t) for t in y)
                                  or any(_alike(y[-1], t) for t in x))


def obcl_diffs(obcl: List[dict], stream: List[dict]) -> Tuple[List[dict], int]:
    """([differences], how many OBCL people ApplicantStream's list has). The
    person is found by phone, else email, else the exact full name. Several
    ApplicantStream rows for one person: any of them agreeing is enough."""
    def mail(p):
        return (p.get("email") or "").strip(" .,;").lower()

    out, found, seen = [], 0, set()
    for o in obcl:
        em = mail(o)
        rows = [a for a in stream if o["phone"] and a["phone"] == o["phone"]]
        # A phone two people share: the row with the right name is the person.
        rows = [a for a in rows if same_person(o["name"], a["name"])] or rows
        rows = rows or [a for a in stream if em and mail(a) == em]
        rows = rows or [a for a in stream if len(tokens(o["name"])) > 1
                        and tokens(a["name"]) == tokens(o["name"])]
        if not rows:
            continue
        found += 1
        diffs = []
        if not any(same_name(o["name"], a["name"]) for a in rows):
            diffs.append(("name", o["name"], rows[0]["name"]))
        for field, mine, theirs in (("phone", o["phone"], [a["phone"] for a in rows]),
                                    ("email", em, [mail(a) for a in rows])):
            theirs = sorted(set(theirs) - {""})
            if mine != "" and theirs and mine not in theirs:
                diffs.append((field, mine, ", ".join(theirs)))
            elif mine == "" and theirs:
                diffs.append((field, "", ", ".join(theirs)))
        for field, mine, theirs in diffs:
            key = "obcl|%s|%s|%s|%s" % (field, " ".join(tokens(o["name"])), mine, theirs)
            if key not in seen:
                seen.add(key)
                out.append({"key": key, "name": o["name"], "field": field,
                            "obcl": mine, "stream": theirs})
    return out, found


def no_phone_cards(cards: List[dict], people: List[dict] = ()) -> List[dict]:
    """Imported cards with no number, each with the number the source has for
    that same email AND name, when there is exactly one."""
    by_email: Dict[str, List[dict]] = {}
    for p in people:
        em = (p.get("email") or "").strip(" .,;").lower()
        if em and p["phone"]:
            by_email.setdefault(em, []).append(p)
    out = []
    for c in cards:
        if not c["imported"] or c["raw_phone"]:
            continue
        nums = {p["phone"] for em in c["emails"] for p in by_email.get(em, [])
                if same_person(p["name"], c["name"])}
        out.append({"key": "nophone|" + c["id"], "name": c["name"], "imported": c["imported"],
                    "phone": nums.pop() if len(nums) == 1 else ""})
    return out


def two_emails(m: dict, card: str, note: str = "") -> List[str]:
    """Which email is whose, each on its own line, so Eve can ask the team."""
    source = "OBCL" if m["where"] == "the OBCL" else m["where"]
    return ["• *%s*" % m["name"],
            "    %s: %s%s" % (source, m["email"], note),
            "    %s: %s" % (card, m["has"] or "no email")] + (
            ["    When: %s" % m["changed"]] if m.get("changed") else [])


def message(wrong: List[dict], empty: List[dict], mails: List[dict] = (),
            obcl: List[dict] = (), limit: int = MAX_LINES, phones: List[dict] = (),
            missing: List[dict] = (), fixed: List[dict] = ()) -> str:
    lines = ["*Reception contacts check* (alphaletereception)"]
    if fixed:
        lines.append("*Email updated to match ApplicantStream: %d*" % len(fixed))
        for m in fixed[:limit]:
            lines += two_emails(m, "Contact had", " (saved now)")
        if len(fixed) > limit:
            lines.append("• and %d more in the log" % (len(fixed) - limit))
    if wrong:
        lines.append("*Wrong name on the number: %d*" % len(wrong))
        for w in wrong[:limit]:
            lines.append("• %s is *%s* in %s, but the contact says *%s*%s" % (
                pretty_phone(w["phone"]), w["name"], w["where"], w["card"],
                " (that card has more than one number, maybe two people joined)" if w["joined"] else ""))
        if len(wrong) > limit:
            lines.append("• and %d more in the log" % (len(wrong) - limit))
    if missing:
        lines.append("*Second round coming up, not in contacts: %d*" % len(missing))
        for p in missing[:limit]:
            lines.append("• *%s* (2nd round %s): %s" % (
                p["name"], p["when"], pretty_phone(p["phone"]) if p["phone"] else p["email"]))
        if len(missing) > limit:
            lines.append("• and %d more in the log" % (len(missing) - limit))
    if phones:
        lines.append("*Phone doesn't match: %d*" % len(phones))
        for p in phones[:limit]:
            lines.append("• *%s*: %s in %s, the contact has %s" % (
                p["name"], pretty_phone(p["phone"]), p["where"],
                ", ".join(pretty_phone(x) for x in p["has"])))
        if len(phones) > limit:
            lines.append("• and %d more in the log" % (len(phones) - limit))
    if mails:
        lines.append("*Email doesn't match: %d*" % len(mails))
        for m in mails[:limit]:
            if m["kind"] == "other":
                lines.append("• *%s*: %s in %s, but that email is on *%s*'s contact"
                             % (m["name"], m["email"], m["where"], m["card"]))
            else:
                lines += two_emails(m, "Contact has")
        if len(mails) > limit:
            lines.append("• and %d more in the log" % (len(mails) - limit))
    if obcl:
        lines.append("*OBCL doesn't match ApplicantStream: %d*" % len(obcl))
        for d in obcl[:limit]:
            lines.append("• *%s*, %s: OBCL has %s, ApplicantStream has %s"
                         % (d["name"], d["field"], d["obcl"] or "nothing", d["stream"]))
        if len(obcl) > limit:
            lines.append("• and %d more in the log" % (len(obcl) - limit))
    if empty:
        by: Dict[str, List[str]] = {}
        for e in empty:
            by.setdefault(e["imported"], []).append(
                e["name"] + (" (should be %s)" % pretty_phone(e["phone"]) if e["phone"] else ""))
        lines.append("*Imported with no phone number: %d*" % len(empty))
        for label, names in sorted(by.items()):
            lines.append("• %s: %s%s" % (label, ", ".join(names[:limit]),
                                          " and %d more" % (len(names) - limit)
                                          if len(names) > limit else ""))
    if any(m.get("changed") for m in list(fixed) + list(mails)):
        # The dialog's Action History logs edits as "Edit App | At | By".
        lines.append("_Who edited it and when: ApplicantStream > Applicant History > "
                     "Action History > \"Edit App\"._")
    lines.append("_Nothing else was changed._" if fixed else "_Nothing was changed._")
    return "\n".join(lines)


# ---------- I/O ----------

def read_cards(svc, cw) -> List[dict]:
    got = cw._retry(lambda: svc.contactGroups().list(pageSize=1000).execute())
    groups = {g["resourceName"]: g.get("name", "") for g in got.get("contactGroups", [])}
    out, tok = [], None
    while True:
        r = cw._retry(lambda: svc.people().connections().list(
            resourceName="people/me", pageSize=1000, pageToken=tok,
            personFields="names,phoneNumbers,emailAddresses,memberships").execute())
        out += [to_card(p, groups) for p in r.get("connections", []) or []]
        tok = r.get("nextPageToken")
        if not tok:
            return out


def set_email(svc, cw, fix: dict) -> None:
    """Replace the card's email, only if it still has the one we read."""
    got = cw._retry(lambda: svc.people().get(
        resourceName=fix["id"], personFields="emailAddresses,metadata").execute())
    now = ", ".join(sorted((x.get("value") or "").strip(" .,;").lower()
                           for x in got.get("emailAddresses") or []))
    if now != fix["has"]:
        raise RuntimeError("the card changed meanwhile")
    cw._retry(lambda: svc.people().updateContact(
        resourceName=fix["id"], updatePersonFields="emailAddresses",
        body={"etag": got["etag"], "emailAddresses": [{"value": fix["email"]}]}).execute())


def read_obcl(today: dt.date) -> List[dict]:
    from automations.reception_contacts_backfill import run as BF
    people, tabs = BF._obcl(today)
    print("OBCL tabs: %s (%d people)" % (", ".join(tabs) or "none", len(people)))
    return [{"name": "%s %s" % (p["first"], p["last"]), "phone": p["phone"],
             "email": p["email"], "where": "the OBCL"} for p in people]


def read_coming(app, offices: List[str], first: dt.date, today: dt.date) -> List[dict]:
    """Second rounds from `first` to Saturday, by the day of the interview."""
    from automations.second_round_contacts import config as C
    from automations.second_round_contacts.run import interview_week, read_lists
    days = [d for d in interview_week(today) if d >= first]
    return [{"name": "%s %s" % (a["first_name"], a["last_name"]), "phone": a["phone"],
             "email": a["email"], "when": "%d/%d" % (d.month, d.day), "day": d.isoformat()}
            for office in offices
            for _lab, d, a in read_lists(app, office, (C.LABEL_HELD,), days)
            if a.get("phone") or a.get("email")]


# The hourly retention feed walks every office (~25 min from :07) on the same
# login, and the office is ONE per login: nothing here can be read meanwhile.
OFFICE_WALKER = "automations.second_round_retention.run"
WALKER_WAIT_S = 30 * 60      # for the whole run, not per wait
WALKER_LOOK_S = 30


def walker_running() -> bool:
    """Is the hourly retention feed running on this machine? False where it
    can't be told (no pgrep on Windows, where it never runs)."""
    try:
        return subprocess.run(["pgrep", "-f", OFFICE_WALKER], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


def wait_for_walker(left: float) -> float:
    """Wait until the feed is done, at most `left` seconds. Returns what is left."""
    if left > 0 and walker_running():
        print("the hourly retention feed is switching offices: waiting for it", flush=True)
        while left > 0 and walker_running():
            time.sleep(WALKER_LOOK_S)
            left -= WALKER_LOOK_S
        print("retention feed %s" % ("still running, reading anyway" if walker_running()
                                     else "finished"), flush=True)
    return left


def read_all(session, reads) -> List[str]:
    """Run [(what, read(app))]; one that fails doesn't stop the rest. WrongOffice
    = another job on this Lucy was switching the office (12/27/2026, 7pm: all
    three reads): wait once, then those again. Returns what stayed unread.

    Every wait is with the session CLOSED, so nobody queues behind it."""
    from automations.second_round_contacts.run import WRONG_OFFICE_WAIT_S, WrongOffice
    errors, later = [], []
    left = wait_for_walker(WALKER_WAIT_S)
    with session() as app:
        for what, read in reads:
            try:
                read(app)
            except WrongOffice:
                later.append((what, read))
            except Exception as e:  # noqa: BLE001 -- the other reads still count
                errors.append("%s: %s" % (what, type(e).__name__))
    if not later:
        return errors
    print("another job is switching the office: waiting %ds, then %d read(s) again"
          % (WRONG_OFFICE_WAIT_S, len(later)), flush=True)
    time.sleep(WRONG_OFFICE_WAIT_S)
    wait_for_walker(left)
    with session() as app:
        for what, read in later:
            try:
                read(app)
            except Exception as e:  # noqa: BLE001
                errors.append("%s: %s" % (what, type(e).__name__))
    return errors


def read_appstream(today: dt.date, evening: bool = False) -> Tuple[List[dict], List[dict], List[str]]:
    from automations.applicant_tracker.applicantstream import session
    from automations.second_round_contacts import config as C
    from automations.second_round_contacts import roster as R
    from automations.second_round_contacts.run import read_weeks
    from automations.shared.onboarding_week import week_start_of

    offices = [x for o in R.read() if o.account.lower() == ACCOUNT for x in o.offices]
    if not offices:
        raise RuntimeError("no row for %s on the 2R Contacts tab" % ACCOUNT)
    this = week_start_of(today)
    weeks = [this - dt.timedelta(days=7 * i) for i in reversed(range(WEEKS))]
    out: List[dict] = []
    coming: List[dict] = []

    def held(app, office):
        out.extend({"name": "%s %s" % (a["first_name"], a["last_name"]),
                    "phone": a["phone"], "email": a["email"], "where": "ApplicantStream",
                    "day": day.isoformat()}
                   for _lab, day, a in read_weeks(app, office, C.ADD_LABELS, weeks, today)
                   if a.get("phone") or a.get("email"))

    def ahead(app):
        coming.extend(read_coming(app, offices, today + dt.timedelta(days=int(evening)), today))

    errors = read_all(session, [("ApplicantStream %s" % o, lambda app, o=o: held(app, o))
                                for o in offices] + [("second rounds coming up", ahead)])
    return out, coming, errors


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="print only: no DM, nothing remembered")
    ap.add_argument("--no-appstream", action="store_true")
    ap.add_argument("--evening", action="store_true",
                    help="after the 7pm cleanup: today's second rounds may be gone already")
    args = ap.parse_args(argv)
    from automations.fiber_owners_distro import contacts_write as cw

    today = dt.date.today()
    people: List[dict] = []
    diffs: List[dict] = []
    coming: List[dict] = []
    errors: List[str] = []
    if not args.no_appstream:
        try:
            got, coming, errs = read_appstream(today, args.evening)
            people += got
            errors += errs
            print("ApplicantStream: %d second-round rows, %d still ahead this week" % (len(got), len(coming)))
        except Exception as e:  # noqa: BLE001
            errors.append("ApplicantStream: %s: %s" % (type(e).__name__, str(e)[:160]))
    try:
        obcl = read_obcl(today)
        diffs, found = obcl_diffs(obcl, people)
        if people:
            print("OBCL people found on ApplicantStream: %d of %d" % (found, len(obcl)))
        people = fill_in(people, obcl)
    except Exception as e:  # noqa: BLE001
        errors.append("OBCL: %s: %s" % (type(e).__name__, str(e)[:160]))
    svc = cw._service(ACCOUNT)
    cards = read_cards(svc, cw)
    wrong, empty = wrong_names(people, cards), no_phone_cards(cards, people)
    # The rows still ahead carry the interview's own day, so they are the newest.
    latest = newest_only(people + [dict(p, where="ApplicantStream") for p in coming])
    mails = wrong_emails(latest, cards)
    phones, missing = wrong_phones(people, cards), no_card(coming, cards)
    print("contacts: %d | wrong name: %d | wrong email: %d | no phone: %d "
          "| OBCL vs ApplicantStream: %d | wrong phone: %d | not saved: %d"
          % (len(cards), len(wrong), len(mails), len(empty), len(diffs), len(phones), len(missing)))

    try:
        told = set(json.loads(STATE.read_text(encoding="utf-8")))
    except FileNotFoundError:
        told = set()
    try:
        seen = json.loads(SEEN.read_text(encoding="utf-8"))
    except FileNotFoundError:
        seen = {}
    rows = people + [dict(p, where="ApplicantStream") for p in coming]
    for m in mails:
        if m["kind"] == "differs" and m["where"] == "ApplicantStream":
            m["changed"] = when_changed(m, seen, rows)
    if not args.dry_run:
        SEEN.parent.mkdir(parents=True, exist_ok=True)
        SEEN.write_text(json.dumps(note_emails(seen, rows, dt.datetime.now().isoformat(timespec="minutes"))),
                        encoding="utf-8")
    fixes = email_fixes(mails, latest, cards, told)
    fixed: List[dict] = []
    if errors and fixes:
        # A newer row may be in the part that wasn't read: next run decides.
        print("%d email(s) left for the next run: a read failed" % len(fixes))
        mails = [m for m in mails if m["key"] not in {f["key"] for f in fixes}]
    elif args.dry_run:
        for f in fixes:
            print("would update %s: %s -> %s" % (f["name"], f["has"] or "empty", f["email"]))
    else:
        for f in fixes:
            try:
                set_email(svc, cw, f)
                fixed.append(f)
                print("updated %s: %s -> %s" % (f["name"], f["has"] or "empty", f["email"]), flush=True)
            except Exception as e:  # noqa: BLE001 -- stays in the DM as a difference
                errors.append("email of %s: %s: %s" % (f["name"], type(e).__name__, str(e)[:120]))
        mails = [m for m in mails if m["key"] not in {f["key"] for f in fixed}]
    if args.dry_run:
        told = set()                         # a preview lists everything
    new_w = [w for w in wrong if w["key"] not in told]
    new_e = [e for e in empty if e["key"] not in told]
    new_m = [m for m in mails if m["key"] not in told]
    new_d = [d for d in diffs if d["key"] not in told]
    new_p = [p for p in phones if p["key"] not in told]
    new_c = [c for c in missing if c["key"] not in told]
    if fixed or new_w or new_e or new_m or new_d or new_p or new_c:
        text = message(new_w, new_e, new_m, new_d, phones=new_p, missing=new_c, fixed=fixed)
        print(message(new_w, new_e, new_m, new_d, limit=100000, phones=new_p, missing=new_c, fixed=fixed))   # the log has them all
        if not args.dry_run:
            from automations.reception_contacts_backfill.run import EVE
            from automations.shared import slack_metrics_post as sp
            # Remembered only after the DM went out; a failed DM raises.
            sp._client().chat_postMessage(channel=EVE, text=text)
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps(sorted(told | {x["key"] for x in new_w + new_e + new_m + new_d + new_p + new_c})),
                             encoding="utf-8")
    else:
        print("nothing new")
    for e in errors:
        print("FAILED: %s" % e, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
