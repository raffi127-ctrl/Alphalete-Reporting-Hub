"""Pull one new start's onboarding answers out of their signed Blue Ink packet.

The packet is three documents -- I-9, W-4 and the direct-deposit form -- and
the same fact appears on more than one of them (the address is on both the I-9
and the W-4). So each field is taken from a PREFERRED document and only falls
back to another if the preferred one left it blank, and every value is
re-checked against the shape it is supposed to have before it is handed on.
That second check is the point: `field_map.json` was calibrated in the past, and
if somebody edits a template the keys shift. A shifted key almost always shows
up as a value of the wrong shape -- a phone number where a ZIP should be -- and
that comes back as a REFUSAL to fill rather than a wrong number typed into Apex.

Read-only. This module never creates, sends or cancels anything on Blue Ink;
the only calls it makes are GETs against bundles that are already complete.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field as dfield
from typing import Dict, List, Optional

from automations.blueink_docs import blueink as B
from automations.apex_new_starts import fieldmap as FM

# Which document to believe first, by the substring of its name. The I-9 is the
# federal form: its fields are the ones the person filled in most carefully and
# the ones an auditor would compare against.
DOC_PREFERENCE = ("i9", "i-9", "w4", "w-4", "dd", "direct deposit")

# What each mapped value has to look like before it is allowed through. A field
# with no rule here (city, address, names) is accepted as any non-blank text.
# The W-4's Step 3 boxes are deliberately NOT shape-checked. People write
# '2,000' and '$0.00' and 'N/A' in them, and all three are fine: `run._dollars`
# parses what it can and ignores what it can't, so a dollar amount can never be
# typed wrong. Shape-checking them only produced false alarms -- '2,000' was
# reported as a broken field map, and somebody's 'N/A' had a human chasing a
# form that was filled in correctly.
SHAPE = {
    "ssn": FM._SSN,
    "zip": FM._ZIP,
    "phone": FM._PHONE,
    "state": FM._STATE,
    "routing": FM._ROUTING,
    "account": FM._ACCOUNT,
    "email": re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$"),
    "dob": re.compile(r"^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}$|^\d{4}-\d{2}-\d{2}$"),
}

# A date of birth has to be in the past and belong to somebody old enough to
# be on a payroll. The bounds are wide on purpose: the job here is to catch a
# field read off the wrong line, not to judge anybody.
DOB_YOUNGEST_YEARS = 14
DOB_OLDEST_YEARS = 100


def _impossible_dob(val: str) -> str:
    """Why this cannot be a date of birth, or "" when it could be.

    Returns the REASON, so the person's row says what was wrong with it
    rather than only that something was.
    """
    import datetime as _dt
    raw = str(val or "").strip()
    when = None
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%m-%d-%Y", "%m-%d-%y", "%Y-%m-%d"):
        try:
            when = _dt.datetime.strptime(raw, fmt).date()
            break
        except ValueError:
            continue
    if when is None:
        # The shape rule already passed, so this is a date we cannot read
        # rather than a date that is wrong. Say so and let it through: a
        # false alarm on a real birthday costs somebody their first day.
        return ""
    today = _dt.date.today()
    if when > today:
        return "is in the future"
    years = (today - when).days / 365.25
    if years < DOB_YOUNGEST_YEARS:
        return ("would make them %d years old -- it is probably not a birth "
                "date at all" % int(years))
    if years > DOB_OLDEST_YEARS:
        return "would make them over %d years old" % DOB_OLDEST_YEARS
    return ""


PAGE_SIZE = 50


@dataclass
class NewHire:
    """One person's onboarding answers, ready to be typed into Apex."""
    name: str                      # as the sales board spells it
    bundle_id: str = ""
    packet_name: str = ""          # as Blue Ink spells it
    values: Dict[str, str] = dfield(default_factory=dict)
    rejected: List[tuple] = dfield(default_factory=list)   # (name, why)
    # SAID OUT LOUD, STILL TYPED. A value we doubt but have no right to
    # change -- a date of birth the employee signed for. `rejected` holds it
    # back; this does not.
    flagged: List[tuple] = dfield(default_factory=list)    # (name, why)
    missing_packet: bool = False
    has_ssn: bool = False          # their packet HAS one; see `ssn` below
    matched_on: str = ""           # 'email' (proof) or 'name' (judgement)
    # Only ever set when the CALLER ASKED for it (`keep_ssn=True`), and only on
    # the machine that is about to type it into Apex. A Secret, so a stray
    # print, an f-string, a dict repr or an exception that quotes it shows dots
    # and not a Social. It is deliberately NOT in `values`, so it cannot reach
    # `fillable()`, the setup payload, the batch file or the relay.
    ssn: Optional["Secret"] = None
    # TWO DIFFERENT SOCIALS ON ONE PACKET. Set when the pages of a packet
    # carry Socials that are not the same number. NEVER holds either value --
    # only the fact that they disagree, which is all anybody downstream needs
    # and all that is safe to pass around. See `extract`.
    ssn_conflict: bool = False
    # Which page the kept Social came from, and whether that page is the I-9.
    # The NAME of the document only -- never any part of the number.
    ssn_doc: str = ""
    ssn_from_i9: bool = False

    @property
    def have(self) -> List[str]:
        return [k for k in FM.PERSONAL if self.values.get(k)]

    # THE SOCIAL, AND WHO MAY HOLD ONE.
    #
    # From 2026-09-05 this report did not read Socials out of Blue Ink at all:
    # `extract` saw one, recorded that it EXISTED, and dropped the value.
    #
    # Megan, 2026-11-06, deciding it for the ICD-machine build: "the ICDs relay
    # machine can hold a social ... so it can just disappear from that if they
    # can just access it to fill it in that time". Her argument for it is
    # sound: the operator already previews the signed tax document and copies
    # the number out of it by hand, so the exposure is not new -- what changes
    # is that a machine does the copying.
    #
    # So it is now opt-in and narrow:
    #   * nothing gets a Social unless the caller passes `keep_ssn=True`;
    #   * it arrives as a `Secret` and lives in `ssn`, never in `values`, so
    #     every existing path -- `fillable()`, the setup payload, the batch
    #     file, the relay, the logs -- is unchanged and still cannot carry one;
    #   * it is held for the one run that types it and never written down.
    #
    # The default is still "drop it on the floor". Turning it on is a decision
    # a call site has to make out loud.

    def fillable(self) -> Dict[str, str]:
        return {k: v for k, v in self.values.items()
                if k in FM.PERSONAL and v}


# {id(hire): sha256 of the first Social's digits}. Only ever a digest, only
# for the length of one `extract`, so two pages of a packet can be compared
# without the number being held anywhere.
_ssn_seen: Dict[int, str] = {}


def _norm(s) -> str:
    return " ".join(str(s if s is not None else "").split()).strip()


# Name-shaped noise that must come off before two spellings can be compared.
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
_PUNCT = re.compile(r"[^\w\s]")


def _key(name: str) -> str:
    """Match key: last|first, folded hard.

    The board and Blue Ink spell the same person differently far more often
    than you would expect, and every difference seen so far is punctuation or
    decoration rather than a different person:

        board  "Ja'Vanna Nash"        Blue Ink  "Javanna Nash"
        board  "Jean Urbina Finol"    Blue Ink  "Jean Finol"
        board  "Orlando Marines (Wk 2)"

    So: parentheticals off (`base_name`), accents stripped, punctuation
    removed, suffixes dropped, then FIRST and LAST token only -- middle names
    appear on one side and not the other. Comparison only; nothing is ever
    written from this.
    """
    import unicodedata
    from automations.shared.names import base_name
    folded = unicodedata.normalize("NFKD", base_name(name))
    folded = "".join(c for c in folded if not unicodedata.combining(c))
    parts = [p for p in _PUNCT.sub("", folded.replace("-", " ")).split()
             if p and p not in _SUFFIXES]
    if len(parts) < 2:
        return "|".join(parts)
    return f"{parts[-1]}|{parts[0]}"


def completed_bundles(limit: int = 200, pages: int = 6) -> List[dict]:
    """Recent bundles whose signer has FINISHED, newest first.

    Only 'co' (complete) counts. A packet still out for signature has no
    answers in it, and half a record in Apex is worse than none.
    """
    out: List[dict] = []
    for page in range(1, pages + 1):
        rows = B._results(B._request(
            "GET", "/bundles/", params={"page": page, "per_page": PAGE_SIZE}))
        if not rows:
            break
        for b in rows:
            if str(b.get("status")) == "co":
                out.append(b)
                if len(out) >= limit:
                    return out
    return out


def bundle_data(bundle_id: str) -> List[dict]:
    """Every filled field of one bundle."""
    return B._request("GET", f"/bundles/{bundle_id}/data/") or []


def search_bundles(term: str, limit: int = 20) -> List[dict]:
    """Completed bundles matching `term`, asked of the server.

    The recent sweep only reaches back as far as it pages, and people sign
    weeks before they start: Zahra Muhsen signed on 8/24 and started on 9/7, so
    a sweep of the newest bundles reported her as having no packet at all and
    put a real person on a "chase this" list she didn't belong on.

    Blue Ink's list endpoint takes `search=`, so anyone the sweep misses gets
    looked up by name directly instead of by paging further and hoping.
    """
    term = _norm(term)
    if not term:
        return []
    try:
        rows = B._results(B._request(
            "GET", "/bundles/", params={"search": term, "per_page": limit}))
    except Exception:  # noqa: BLE001  -- a failed search is "not found"
        return []
    return [b for b in rows if str(b.get("status")) == "co"]


def index_by_person(bundles: List[dict]) -> tuple:
    """(by_email, by_name) -- newest wins, since `bundles` is newest-first.

    Two indexes because the packet's EMAIL is the stronger key: it is the
    address the packet was actually delivered to, so a match on it is proof,
    where a name match is a judgement about spelling. A rehire can have two
    signed packets; the one they signed most recently is the one that
    describes them now.
    """
    by_email: Dict[str, dict] = {}
    by_name: Dict[str, dict] = {}
    for b in bundles:
        for p in b.get("packets") or []:
            if str(p.get("status")) != "co":
                continue
            em = _norm(p.get("email")).lower()
            if em and em not in by_email:
                by_email[em] = b
            k = _key(p.get("name") or "")
            if k and k not in by_name:
                by_name[k] = b
    return by_email, by_name


def near_key(board: str, packet: str) -> bool:
    """Same surname, first name spelled a letter or two off.

    Sales Board WE 11.1: the board has 'Ortencia Denice Martinez', her
    paperwork (background check, ATTUID) says 'Ortensia'. `_key` calls those
    two people. A board middle name that is the packet's first name counts
    too ('Ortencia Denice Martinez' signed as 'Denice Martinez')."""
    from difflib import SequenceMatcher
    from automations.shared.names import base_name
    a, b = _key(board).split("|"), _key(packet).split("|")
    if len(a) != 2 or len(b) != 2 or a[0] != b[0]:
        return False
    middles = [p.lower() for p in _norm(base_name(board)).split()[1:-1]]
    return (SequenceMatcher(None, a[1], b[1]).ratio() >= 0.8
            or b[1] in middles)


def _search_for(name: str, email: str = "", near: bool = False) -> Optional[dict]:
    """One person, looked up on the server. Their surname is the query, then
    their whole name; the match is still `_key`, so a search that returns a
    different Williams cannot be mistaken for this one.

    near=True (city check only -- never Apex): with no exact match, also
    search each middle name and take a `near_key` packet, but only when
    exactly ONE person is that close. Two near Martinezes -> no match."""
    want = _key(name)
    parts = [p for p in _norm(name).split() if p]
    terms = [parts[-1]] if len(parts) > 1 else []
    terms.append(_norm(name))
    if email:
        terms.append(email)
    if near:
        terms += parts[1:-1]
    close: Dict[str, dict] = {}
    for term in terms:
        for b in search_bundles(term, limit=50 if near else 20):
            for pkt in b.get("packets") or []:
                if str(pkt.get("status")) != "co":
                    continue
                if _key(pkt.get("name") or "") == want or (
                        email and _norm(pkt.get("email")).lower() == email):
                    return b
                if near and near_key(name, pkt.get("name") or ""):
                    close.setdefault(_key(pkt.get("name") or ""), b)
    return next(iter(close.values())) if len(close) == 1 else None


def _doc_rank(doc_name: str) -> int:
    low = (doc_name or "").lower()
    for i, tag in enumerate(DOC_PREFERENCE):
        if tag in low:
            return i
    return len(DOC_PREFERENCE)


def extract(bundle: dict, mapping: Dict[str, Dict[str, str]],
            name: str, *, keep_ssn: bool = False) -> NewHire:
    """Map one bundle's fields into a NewHire, rejecting wrong-shaped values.

    `keep_ssn` is the only way to come away with a Social, and the caller has
    to ask for it -- see the note on NewHire. Default is to record that one
    exists and discard the value.
    """
    hire = NewHire(name=name, bundle_id=str(bundle.get("id", "")),
                   packet_name=_norm((bundle.get("packets") or [{}])[0].get("name")))
    docs = {d["key"]: _norm(d.get("name")) for d in bundle.get("documents") or []}
    # (semantic name) -> (doc rank, value), best-ranked document wins.
    best: Dict[str, tuple] = {}
    _ssn_seen.pop(id(hire), None)
    for f in bundle_data(hire.bundle_id):
        doc = docs.get(f.get("doc_key")) or ""
        sem = (mapping.get(doc) or {}).get(f.get("field_key"))
        val = _norm(f.get("value"))
        if not sem or not val or val == "[signature]":
            continue
        if sem in FM.SENSITIVE:
            # See the note on NewHire. Recording that one exists is free and
            # always happens; keeping the value is opt-in, wrapped, and goes
            # nowhere near `values`.
            hire.has_ssn = True
            if sem == "ssn":
                # DO THE PAGES AGREE? A packet carries the Social twice --
                # once on the I-9, once on the W-4 -- and two of the 12/14
                # week have two DIFFERENT numbers, one digit apart. That is
                # the one field where being wrong is invisible until payday
                # and cannot be undone, so it has to hold the person.
                #
                # COMPARED AS A DIGEST, never kept. Nothing here, in `values`,
                # in a log or on the wire ever holds the number itself; all
                # that survives is whether two of them differed.
                import hashlib
                digits = "".join(ch for ch in val if ch.isdigit())
                if digits:
                    seen = hashlib.sha256(digits.encode()).hexdigest()
                    if _ssn_seen.get(id(hire)) not in (None, seen):
                        hire.ssn_conflict = True
                    _ssn_seen.setdefault(id(hire), seen)
            if keep_ssn and sem == "ssn":
                # WHICH PAGE'S, DECIDED ON PURPOSE. This used to keep
                # whichever Social the API happened to return first, which is
                # fine while the pages agree and a coin toss when they do not.
                # The I-9 is the page whose Social is checked against the
                # card, so that is the one kept, and `ssn_doc` says out loud
                # where the kept one came from.
                from automations.apex_new_starts.ssn_prompt import Secret
                from_i9 = "I9" in doc.upper().replace("-", "")
                if hire.ssn is None or (from_i9 and not hire.ssn_from_i9):
                    hire.ssn = Secret(val)
                    hire.ssn_from_i9 = from_i9
                    hire.ssn_doc = doc
            continue
        rule = SHAPE.get(sem)
        if rule and not rule.match(val):
            hire.rejected.append(
                (sem, f"{doc} field {f.get('field_key')} doesn't look like a "
                      f"{sem} — field_map.json may be stale, recalibrate"))
            continue
        # A SHAPE IS NOT A VALUE. "5/27/2026" is a perfectly formed date and
        # it was read off Lioney Garcia's packet as a date of BIRTH, six
        # months ago -- a newborn, queued to be typed onto a payroll record
        # (2026-11-23). Every check passed, because every check was about
        # punctuation.
        #
        # So the one field where a wrong value is unmistakable gets asked
        # whether it could be true. Deliberately wide: this is not a view
        # about who may work here, it is the difference between a birth date
        # and a field read off the wrong line.
        if sem == "dob":
            why = _impossible_dob(val)
            if why:
                # FLAGGED, NOT WITHHELD (Megan, 2026-11-23): "we just need to
                # enter in whatever date the employee reported on their DOB
                # even if we know it's incorrect. They are filling out the
                # document legally."
                #
                # The first cut of this held the person back instead, which
                # was the wrong call twice over: it is not our date to
                # correct -- they signed it -- and holding somebody out of
                # payroll over a year typed into a date picker costs them,
                # not us. The house rule is fill and flag, and this is the
                # same thing: the value goes in as given, and the run says
                # out loud that it cannot be true so a person can ask them.
                hire.flagged.append((sem, f"{doc} field "
                                          f"{f.get('field_key')} reads "
                                          f"{val!r}, which {why} — entered as "
                                          f"the employee reported it"))
        rank = _doc_rank(doc)
        if sem not in best or rank < best[sem][0]:
            best[sem] = (rank, val)
    hire.values = {k: v for k, (_, v) in best.items()}
    return hire


def for_people(people, mapping: Optional[dict] = None,
               limit: int = 200, near: bool = False,
               *, keep_ssn: bool = False) -> Dict[str, NewHire]:
    """{board name: NewHire} for everyone we can find a signed packet for.

    `people` is anything with `.name` and `.email` (the board's Candidates), or
    plain name strings.

    ONE sweep of the bundle list for the whole cohort, then one data call per
    person we actually matched -- a per-person search would be ~50 API calls
    for a 13-person week and rate-limit the account.
    """
    mapping = mapping or FM.load()
    by_email, by_name = index_by_person(completed_bundles(limit=limit))
    out: Dict[str, NewHire] = {}
    for person in people:
        name = getattr(person, "name", person)
        email = _norm(getattr(person, "email", "")).lower()
        b = (by_email.get(email) if email else None) or by_name.get(_key(name))
        if not b:
            # Not in the recent sweep -- ask the server directly before
            # declaring somebody has no paperwork. They may simply have signed
            # further back than the sweep reaches.
            b = _search_for(name, email, near=near)
        if not b:
            out[name] = NewHire(name=name, missing_packet=True)
            continue
        hire = extract(b, mapping, name, keep_ssn=keep_ssn)
        hire.matched_on = "email" if email and email in by_email else "name"
        out[name] = hire
    return out


def signed_pdf_url(bundle_id: str, prefer: str = "i9") -> str:
    """A short-lived link to the signed I-9 PDF, for the operator to read the
    SSN off. Blue Ink's own expiring S3 link -- nothing is downloaded here and
    the number never enters this report's output."""
    try:
        files = B._request("GET", f"/bundles/{bundle_id}/files/") or []
    except Exception:  # noqa: BLE001
        return ""
    want = (prefer or "i9").lower().replace("-", "")
    best = ""
    for f in files:
        url = f.get("file_url") or ""
        flat = url.lower().replace("-", "").replace("_", "")
        if want and want in flat:
            return url
        best = best or url
    return best
