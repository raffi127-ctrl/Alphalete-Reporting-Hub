"""Rep contact details out of OwnerVille — the only place the PHONE numbers live.

The sales board carries a new start's email (sometimes) and never their phone,
so the Mobrium List's Phone column can only come from here.

WHERE IT COMES FROM: OwnerVille 'Sales Reps' (index.cfm?p=20), the DataTable
`#table-rep-user-list` — columns ID | First | Last | Full Name | Module Access |
Email | Phone | Start Date | Retired Date | Status. Its four toggle buttons
(Active / Inactive / Admin / Lead) are four `repType` values against ONE
server-side endpoint:

    POST https://v2.ownerville.com/components/users.cfc
    extraParams=<DataTables JSON>&method=getRepList&rqst=<TOKEN>&repType=<TYPE>

WE CALL THAT ENDPOINT DIRECTLY instead of driving the table, for two reasons.
It is server-side paginated, so the rendered <tbody> only ever holds the current
25 rows — scraping the DOM would have silently returned 25 of 420 active reps.
And patchright evaluates in an isolated world, so `window.$('#table-rep-user-list')
.DataTable()` is invisible to us (the same limitation car_rides and
applicant_tracker document); the DataTables API route isn't available at all.
One POST with length=2000 returns every active rep in a single response.

`repType=inactiveReps` is 10k+ rows of everyone ever retired, so it is paged and
only fetched when a caller asks for it.

The JSON's cells are HTML fragments (`<span class="center">08-03-2026</span>`),
so every value is tag-stripped on the way in. Email and Phone come through
clean, and the phone already arrives formatted `(817) 600-2840` — which is the
dominant style on the Mobrium List, so nothing has to be re-formatted.

A NAME MISS HERE IS NOT EVIDENCE OF ANYTHING. A miss can mean the person
genuinely isn't in OwnerVille, or that their name is spelled differently enough
to defeat both matching passes — and there is no way to tell those apart from
the outside. So this module is a CONTACT LOOKUP only: presence in a live roster
is allowed to VETO a removal (it proves a rehire), absence is never allowed to
cause one.

That rule earned itself immediately. The first version matched names exactly and
reported Andrew Sanborn, Deavion Allen and Carlo Ferrino as having no OwnerVille
record at all. All three were there — as 'Andrew Sanborn Roadtrip', 'Deavion
Hunter Allen' and 'Carlo Plata Ferrino'. Had absence been wired to removal, that
bug would have deleted working reps from the list.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional
from urllib.parse import urlencode

V2_URL = "https://v2.ownerville.com/index.cfm"
ENDPOINT = "https://v2.ownerville.com/components/users.cfc"

# OUR OWN Chrome profile, like other_office_knocks' and knocks_access_watch's.
# The shared one (automations/uploaded/.browser_profile) is first-come,
# first-served, and a launch that finds it taken WAITS UP TO 30 MINUTES for the
# holder (tableau_patchright._PROFILE_LOCK_WAIT_S) — while this report's
# orchestrator timeout is 12. So a collision here can never be survived: the run
# is killed mid-wait, having written nothing, and the log says nothing about why
# (2026-08-28: two 12m attempts died in a row, both silent, right after the
# board and the tracker had already been read fine). Login comes from the shared
# ownerville storage_state, not from the profile, so a separate dir
# authenticates identically and needs no seeding of its own.
PROFILE_DIR = (Path(__file__).resolve().parents[1] / "uploaded"
               / ".browser_profile_mobrium")

# The column list the page itself posts, in order. Sent verbatim: the endpoint
# echoes DataTables' contract and sorts by `sortColumnName`, so a short or
# reordered list changes what comes back.
COLUMNS = ["personchecked", "personpk", "fname", "lname", "repnamelink",
           "moduleAccess", "email", "phone", "fechabob", "retireddate",
           "status", "profile", "action"]

# The four toggle buttons on p=20. 'active' is the working roster; 'lead' and
# 'admin' are small and hold owners/leaders who never appear under 'active'.
ROSTERS = {"active": "activeReps", "lead": "leadReps", "admin": "adminReps"}
INACTIVE = "inactiveReps"

PAGE_SIZE = 2000                 # the endpoint caps a response near 2000 rows
INACTIVE_PAGE_SIZE = 500
_TAG = re.compile(r"<[^>]+>")
_RQST = re.compile(r"rqst=([A-Za-z0-9_-]+)")


class OwnervilleError(RuntimeError):
    """The session is gone or the endpoint stopped answering. Raised rather than
    returning an empty directory — an empty directory would look exactly like
    'nobody has a phone number' and quietly write 12 blank rows."""


# The page prints its dates MM-DD-YYYY ('08-03-2026'); the other two forms are
# there because one hand-edited record is all it takes, and an unparseable date
# has to read as "no date", never as an exception.
_DATE_FORMATS = ("%m-%d-%Y", "%m/%d/%Y", "%Y-%m-%d", "%m-%d-%y", "%m/%d/%y")


def to_date(value) -> Optional[dt.date]:
    """An OwnerVille date cell -> a date, or None for anything unreadable."""
    text = " ".join(str(value or "").split())
    for fmt in _DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


@dataclass(frozen=True)
class Rep:
    first: str
    last: str
    email: str
    phone: str
    start: str
    retired: str
    roster: str          # 'active' | 'lead' | 'admin' | 'inactive'

    @property
    def full(self) -> str:
        return f"{self.first} {self.last}".strip()

    @property
    def working(self) -> bool:
        return self.roster in ROSTERS

    @property
    def started(self) -> Optional[dt.date]:
        return to_date(self.start)


# Parenthetical tags the board and OwnerVille both sprinkle on names — week
# markers, '(NC)' for a new captain, and so on. They are noise for matching AND
# for writing, so they come off in both places.
_PAREN = re.compile(r"\([^)]*\)")

# An apostrophe CLOSES UP, it does not split. "La'mya" has to fold to the same
# thing as the "Lamya" the sales board types, or she reads as a different person
# in every direction at once: OwnerVille never finds her (so no email, no
# phone), and next week's run doesn't recognise her own row on the list and adds
# her a second time. Straight and curly both, plus the two stray accent marks
# keyboards produce. [[la'mya joseph, 2026-08-14]]
_APOS = re.compile(r"[’'`´]")


def norm_name(s) -> str:
    """Fold a name to compare it. Closes up apostrophes, then drops
    parentheticals, punctuation, digits and the non-breaking spaces pasted names
    carry."""
    s = _APOS.sub("", str(s or ""))
    s = _PAREN.sub(" ", s.replace("\xa0", " ").replace("\t", " ").lower())
    return " ".join(re.sub(r"[^a-z ]+", " ", s).split())


def name_tokens(s) -> List[str]:
    """Every word a name answers to, INCLUDING what's in parentheses.

    'Qilu(Timothy) Zhao' -> ['qilu', 'timothy', 'zhao']. The parenthetical is
    dropped from the written name but kept here, because it is often the name
    the person's own email is built from (timothy54188@gmail.com).
    """
    s = _APOS.sub("", str(s or "")).replace("\xa0", " ").lower()
    return [t for t in re.sub(r"[^a-z ]+", " ", s).split() if t]


def _clean(value) -> str:
    """A JSON cell -> plain text. The endpoint wraps most values in markup."""
    return " ".join(_TAG.sub(" ", str(value or "")).split())


def _payload(rqst: str, rep_type: str, start: int, length: int) -> str:
    extra = {
        "draw": 1, "length": length, "start": start, "search": "",
        "sortDirection": "asc", "sortColumnNumber": 3, "sortColumnName": "lname",
        "columns": [{"data": c, "name": "", "searchable": True, "orderable": True,
                     "search": {"value": "", "regex": False}} for c in COLUMNS],
    }
    return urlencode({"extraParams": json.dumps(extra), "method": "getRepList",
                      "rqst": rqst, "repType": rep_type})


def _post(page, rqst: str, rep_type: str, start: int, length: int) -> dict:
    resp = page.request.post(
        ENDPOINT, data=_payload(rqst, rep_type, start, length),
        headers={"Content-Type": "application/x-www-form-urlencoded",
                 "X-Requested-With": "XMLHttpRequest"},
        # 30s default isn't enough for the retired list: a 2000-row page of
        # inactiveReps timed out on Lucy 1 (2026-11-19, ov_roster_dump).
        timeout=120_000)
    if resp.status != 200:
        raise OwnervilleError(
            f"getRepList({rep_type}) answered HTTP {resp.status} — the "
            "OwnerVille session is probably stale on this machine.")
    body = resp.text()
    try:
        return json.loads(body)
    except ValueError:
        # An expired session serves the login page with a 200.
        raise OwnervilleError(
            f"getRepList({rep_type}) didn't answer JSON — session likely "
            f"expired. First 200 chars: {body[:200]!r}") from None


def _rows(page, rqst: str, rep_type: str, roster: str, *, paged: bool,
          logfn) -> List[Rep]:
    out: List[Rep] = []
    start = 0
    while True:
        # The 10k-row retired list goes in smaller pages -- 2000 at once timed
        # out server-side (2026-11-19). The live rosters stay one request.
        data = _post(page, rqst, rep_type, start,
                     INACTIVE_PAGE_SIZE if paged else PAGE_SIZE)
        chunk = data.get("data") or []
        total = int(data.get("recordsTotal") or 0)
        for d in chunk:
            out.append(Rep(
                first=_clean(d.get("fname")), last=_clean(d.get("lname")),
                email=_clean(d.get("email")), phone=_clean(d.get("phone")),
                start=_clean(d.get("fechabob")), retired=_clean(d.get("retireddate")),
                roster=roster))
        start += len(chunk)
        if not paged or not chunk or start >= total:
            logfn(f"  ownerville {rep_type}: {len(out)} of {total}")
            if start < total:
                # Never silently short a roster — a partial 'active' list would
                # turn working reps into removal candidates.
                raise OwnervilleError(
                    f"only got {start} of {total} {rep_type} rows")
            return out


class Directory:
    """Everyone OwnerVille knows, indexed by folded name.

    A name can legitimately map to more than one record (a rehire has an old
    inactive row and a new active one), so lookups keep the WORKING record when
    there is one — that is the row whose email and phone are current.

    MATCHING IS TWO-PASS, because an exact match misses a lot of real people.
    OwnerVille carries the full legal name and the board carries what people
    are called: 47 of its 479 records have a multi-word first or last name.
    'Carlo Ferrino' on the board is 'Carlo' / 'Plata Ferrino' here; 'Justin
    Avila' is 'Justin' / 'Carlos Avila'; several carry a trailing ' RT' tag.
    Every one of those came back as "no OwnerVille record", which for Carlo
    meant a row written with no phone and no email at all.

    So: exact folded match first, then a LOOSE pass — one name's words are a
    subset of the other's AND they share a first name. That covers middle
    names, second surnames and the RT tag in one rule, without a list of tags
    to maintain, and it can't fuse 'Chris Martin' with 'Chris Martinez'
    (whole words, not prefixes).

    An ambiguous loose hit — two different people who both fit — resolves to
    NOTHING rather than a guess. Writing one person's phone number next to
    another person's name is the failure this whole module is built to avoid.
    """

    def __init__(self, reps: Iterable[Rep]):
        self.reps: List[Rep] = list(reps)
        self._by_name: Dict[str, List[Rep]] = {}
        for r in self.reps:
            self._by_name.setdefault(norm_name(r.full), []).append(r)

    def _loose(self, name: str) -> List[Rep]:
        """Records whose words are a superset or subset of `name`'s, sharing a
        first name. Returns [] when more than one distinct person fits."""
        want = norm_name(name).split()
        if len(want) < 2:
            # A single word is far too weak to match on loosely.
            return []
        want_set = set(want)
        want_joined = "".join(want)
        out: List[Rep] = []
        for key, reps in self._by_name.items():
            have = key.split()
            if not have:
                continue
            # Same name, spaced differently ("O Neal" / "O'Neal", "De La Cruz")
            # never shares a first token, so it can't get past the check below.
            if "".join(have) == want_joined:
                out.extend(reps)
                continue
            if have[0] != want[0]:
                continue
            have_set = set(have)
            if want_set <= have_set or have_set <= want_set:
                out.extend(reps)
        # Two records for ONE person (a rehire) is fine; two people is not.
        if len({norm_name(r.full) for r in out}) > 1:
            return []
        return out

    def _candidates(self, name: str) -> List[Rep]:
        return self._by_name.get(norm_name(name)) or self._loose(name)

    def find(self, name: str) -> Optional[Rep]:
        hits = self._candidates(name)
        if not hits:
            return None
        working = [r for r in hits if r.working]
        pool = working or hits
        # Prefer a record that actually carries contact details.
        with_contact = [r for r in pool if r.phone or r.email]
        return (with_contact or pool)[0]

    def started_after(self, name: str, when) -> bool:
        """Does a LIVE OwnerVille record say they started after `when`?

        This is what tells a rehire from an account nobody retired. Retiring
        somebody in OwnerVille is a human's job (it's the tracker's own
        'Ownerville' checkbox), so a live record proves nothing by itself — but
        a start date later than the termination is a second onboarding, which
        is exactly what a rehire is. [[see plan.rehired]]
        """
        return any(r.started is not None and r.started > when
                   for r in self._candidates(name) if r.working)

    def is_working(self, name: str) -> bool:
        """True when OwnerVille still lists this person on a live roster.

        This is the ONLY thing absence-vs-presence is trusted for, and only in
        one direction: True vetoes a removal, False proves nothing.
        """
        return any(r.working for r in self._candidates(name))

    def __len__(self) -> int:
        return len(self.reps)


def load(*, include_inactive: bool = False, headless: bool = True,
         verbose: bool = True, logfn=print) -> Directory:
    """Open an OwnerVille session and read the rep rosters.

    `verbose` defaults ON, and stays on for the scheduled run: this is the only
    step of the report that opens a browser, and it is the step that fails. With
    it off, a launch that waits on a busy profile prints nothing at all and the
    orchestrator log just stops mid-run.

    `include_inactive` pages through the 10k-row retired list. Off by default:
    it costs five extra round-trips and this module never needs it (a removal is
    decided by the tracker tab, not by OwnerVille). It's there for `--audit`.
    """
    from automations.shared import tableau_patchright as tp

    reps: List[Rep] = []
    with tp.ownerville_session(headless=headless, verbose=verbose,
                              profile_dir=PROFILE_DIR) as page:
        page.goto(V2_URL, wait_until="domcontentloaded")
        page.wait_for_timeout(6_000)
        # v2 mints the request token off the login cookie; every call needs it.
        m = _RQST.search(page.url or "")
        if not m:
            href = page.evaluate(
                "() => { const a=[...document.querySelectorAll('a')]"
                ".find(x=>/rqst=/.test(x.getAttribute('href')||'')); "
                "return a ? a.getAttribute('href') : ''; }")
            m = _RQST.search(href or "")
        if not m:
            raise OwnervilleError(
                "no rqst token on v2.ownerville.com — the OwnerVille login "
                "didn't land on this machine (the session opens and logs in on "
                "its own; see resources/lucy-login-standard.md). Re-run it; if "
                "it fails twice, check this machine's OwnerVille login.")
        rqst = m.group(1)

        for roster, rep_type in ROSTERS.items():
            reps += _rows(page, rqst, rep_type, roster, paged=False, logfn=logfn)
        if include_inactive:
            reps += _rows(page, rqst, INACTIVE, "inactive", paged=True, logfn=logfn)

    return Directory(reps)
