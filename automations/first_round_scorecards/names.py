"""Who really ran a 1st round: the ARS Interview Tracker, not only the name Lucy hears.

Megan, 2026-12-09. Before this, the thread an interview went in was the first
word of the intro the AI heard ("My name is ___"). Recordings that start after
the intro landed under the Zoom's name (23% of the board, 9/28-11/23: ZOOM 20 =
Carmen, ZOOM 13 = Amy...), and every mishearing made a new person (Nayara for
Naiara, Eugenia for Maru, Gabby for Gabriela).

The team types every applicant into the ARS Interview Tracker (Camila's web)
the same day: office, Date 1st Rd, 1st Round Interviewer, Full Name. So:

  1. the TRACKER: the applicants the AI heard on the call, looked up among that
     day's rows for that office -> the interviewer typed there. Checked on
     11/30-12/08 (1,381 audits): where the heard name was a real interviewer,
     the tracker agreed 755 times of 761; it names the person behind 305 of 347
     Zoom-name audits and 116 of 149 misheard names.
  2. else the HEARD name, if it is someone on the tracker's 'Interviewers' tab
     (exact first name, Camila's 'NameMatches' short names, or one letter off
     for someone who interviewed for that office in the last 14 days).
  3. else None: run.py keeps the heard name / the Zoom's name, as before.

Names shown: the first name, as on the 'Interviewers' tab -- the thread and
board names people already know. Two interviewers who share a first name
(Ludmila Abril / Ludmila Alvarellos) show with the whole name, so they stop
being one person on the board.

One read of the tracker per run; any failure = None everywhere (old behaviour).
"""
from __future__ import annotations

import datetime as dt
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional, Set

TRACKER_SHEET = "1hdsOTlu-HLVjybwOzDPVg07EgvXTHZfQhgsTTu7q8mY"   # ARS Interview Tracker - data
ROWS_RANGE = "Interviews!A:E"       # id | office | Date 1st Rd | 1st Round Interviewer | Full Name
ROSTER_RANGE = "Interviewers!A:A"   # Interviewer
ALIAS_RANGE = "NameMatches!A:C"     # office | name as loaded | full name
OFFICES_RANGE = "Offices!A:B"       # id | name
LOOKBACK_DAYS = 14                  # "interviewed for this office lately" (one-letter-off names)
MIN_SHARE = 0.75                    # the tracker's pick must carry 3/4 of the matched applicants


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z ]+", " ", s)).strip().lower()


def _off_by_one(a: str, b: str) -> bool:
    """One letter changed, added or dropped (Nayara/Naiara, Ludmilla/Ludmila)."""
    if a == b or abs(len(a) - len(b)) > 1:
        return a == b
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    s, t = (a, b) if len(a) < len(b) else (b, a)
    return any(t[:i] + t[i + 1:] == s for i in range(len(t)))


class Tracker:
    """The tracker's rows around one day, its interviewer list and short names."""

    def __init__(self, rows: List[List[str]], roster: Iterable[str],
                 aliases: List[List[str]] = (), offices: List[List[str]] = ()):
        self.by_day: Dict[str, List[tuple]] = defaultdict(list)
        for r in rows:
            r = (list(r) + [""] * 5)[:5]
            if r[2].strip() and r[3].strip():
                self.by_day[r[2].strip()].append((r[1].strip(), r[3].strip(), fold(r[4])))
        self.roster = [n.strip() for n in roster if n and n.strip()]
        self.firsts: Dict[str, List[str]] = defaultdict(list)
        for n in self.roster:
            self.firsts[fold(n).split()[0]].append(n)
        self.aliases: Dict[str, Set[str]] = defaultdict(set)
        for a in aliases:
            a = (list(a) + ["", "", ""])[:3]
            if a[1].strip() and a[2].strip():
                self.aliases[fold(a[1])].add(a[2].strip())
        self.offices = {fold(n): i.strip() for i, n in ((list(o) + ["", ""])[:2] for o in offices)
                        if i.strip() and n.strip()}

    # ---- names ----------------------------------------------------------------
    def display(self, person: str) -> str:
        """First name as on the list; the whole name when the first is shared."""
        first = person.split()[0]
        return person if len(self.firsts.get(fold(first), [])) > 1 else first

    def _known(self, name: str) -> Optional[str]:
        """A tracker spelling ('Naiara Ruiz Diaz', 'Mavi') -> the list's name."""
        f = fold(name)
        for n in self.roster:
            if fold(n) == f:
                return n
        firsts = self.firsts.get(f.split()[0] if f else "", [])
        if len(firsts) == 1:
            return firsts[0]
        return name.strip()           # typed but not on the list: shown as typed

    # ---- office -----------------------------------------------------------------
    def office(self, owner: str) -> Optional[str]:
        """ZOOMS INFO's owner -> the tracker's office id. The two spell owners
        differently ('Nii Tagoe' / 'Nii Teiko', 'Joe' / 'Joseph Logan',
        'Jamis Garay' / 'Jamis Garay new'): grade.OWNER_ALIASES first, then the
        same surname (a letter off is fine) and the same first two letters."""
        from automations.first_round_scorecards.grade import OWNER_ALIASES
        first = (owner or "").split("\n")[0]
        first = OWNER_ALIASES.get(" ".join(first.lower().split()), first)
        plain = lambda x: re.sub(r"\bnew\b", "", fold(x)).split()  # noqa: E731
        o = plain(first)
        if not o:
            return None
        hits = set()
        for name, oid in self.offices.items():
            k = plain(name)
            if k == o:
                return oid
            if (len(k) >= 2 and len(o) >= 2 and k[0][:2] == o[0][:2]
                    and (k[-1][:4] == o[-1][:4] or _off_by_one(k[-1], o[-1]))):
                hits.add(oid)
        return hits.pop() if len(hits) == 1 else None

    # ---- 1. the tracker -----------------------------------------------------------
    def _rows(self, day: str, office: Optional[str]) -> List[tuple]:
        rows = self.by_day.get(day, [])
        return [r for r in rows if r[0] == office] if office else rows

    @staticmethod
    def _same_person(heard: str, typed: str) -> bool:
        """'Mike' / 'Michael Bolden'? First name equal (or one letter off, 5+
        letters); a surname, when both have one, close too."""
        h, t = heard.split(), typed.split()
        if not h or not t:
            return False
        if not (h[0] == t[0] or (len(h[0]) >= 5 and _off_by_one(h[0], t[0]))):
            return False
        if len(h) > 1 and len(t) > 1:
            return any(x[:4] == y[:4] or _off_by_one(x, y) for x in h[1:] for y in t[1:])
        return True

    def vote(self, day: str, owner: str, applicants: Iterable[str]) -> Optional[str]:
        """The interviewer the tracker has for these applicants that day."""
        office = self.office(owner)
        got = self._vote(self._rows(day, office), applicants)
        if got is None and office:
            # typed under another office id (a 2nd/3rd funnel): the whole day
            got = self._vote(self._rows(day, None), applicants)
        return got

    def _vote(self, rows: List[tuple], applicants: Iterable[str]) -> Optional[str]:
        w: Counter = Counter()
        for a in applicants:
            # 'Mike (Michael Bolden)', 'Jason (joined as "iPhone")': try both parts
            parts = [fold(p) for p in re.split(r"[()]", a or "") if fold(p)]
            who = {r[1] for r in rows for p in parts if self._same_person(p, r[2])}
            for x in who:
                w[x] += 1 / len(who)
        if not w:
            return None
        top, got = w.most_common(1)[0]
        if got < 1 or got / sum(w.values()) < MIN_SHARE:
            return None
        return self._known(top)

    # ---- 2. the heard name ---------------------------------------------------------
    def _lately(self, day: str, office: Optional[str]) -> Set[str]:
        """Who the tracker has interviewing for this office in the last 14 days."""
        try:
            d0 = dt.date.fromisoformat(day)
        except ValueError:
            return set()
        out = set()
        for k in range(LOOKBACK_DAYS + 1):
            for r in self._rows((d0 - dt.timedelta(days=k)).isoformat(), office):
                out.add(self._known(r[1]))
        return out

    def heard(self, day: str, owner: str, said: str) -> Optional[str]:
        """The name she introduced herself with -> someone on the list, or None."""
        f = fold(said).split()
        if not f:
            return None
        f = f[0]
        office = self.office(owner)
        same = self.firsts.get(f, [])
        if len(same) == 1:
            return same[0]
        if len(same) > 1:             # two Ludmilas: the one working this office lately
            lately = [n for n in same if n in self._lately(day, office)]
            return lately[0] if len(lately) == 1 else None
        short = self.aliases.get(f, set())
        if len(short) == 1:
            return self._known(next(iter(short)))
        if len(f) >= 5:
            near = [n for k, ns in self.firsts.items() if _off_by_one(f, k) for n in ns]
            lately = [n for n in near if n in self._lately(day, office)] if office else []
            if len(lately) == 1:
                return lately[0]
        return None

    def resolve(self, day: str, owner: str, said: str, applicants: Iterable[str]) -> Optional[str]:
        """The name the interview is filed under, or None (run.py's old way)."""
        who = self.vote(day, owner, applicants) or self.heard(day, owner, said)
        return self.display(who) if who else None


def load(day: dt.date, svc=None, start: Optional[dt.date] = None) -> Tracker:
    """One read of the tracker: rows from 14 days before `day` (or before
    `start`, for a span of weeks: the board's Week over Week tab) to the day after."""
    if svc is None:
        from googleapiclient.discovery import build
        from automations.first_round_scorecards import drive_auth
        svc = build("sheets", "v4", credentials=drive_auth.load_credentials(),
                    cache_discovery=False)
    got = svc.spreadsheets().values().batchGet(
        spreadsheetId=TRACKER_SHEET,
        ranges=[ROWS_RANGE, ROSTER_RANGE, ALIAS_RANGE, OFFICES_RANGE]).execute()
    rows, roster, aliases, offices = [v.get("values", []) for v in got["valueRanges"]]
    lo = ((start or day) - dt.timedelta(days=LOOKBACK_DAYS)).isoformat()
    hi = (day + dt.timedelta(days=1)).isoformat()
    rows = [r for r in rows[1:] if len(r) > 2 and lo <= str(r[2]).strip() <= hi]
    return Tracker(rows, [r[0] for r in roster[1:] if r], aliases[1:], offices[1:])


def display_names(svc=None) -> Set[str]:
    """Every interviewer on the list, as the board shows them (one small read)."""
    if svc is None:
        from googleapiclient.discovery import build
        from automations.first_round_scorecards import drive_auth
        svc = build("sheets", "v4", credentials=drive_auth.load_credentials(),
                    cache_discovery=False)
    got = svc.spreadsheets().values().get(spreadsheetId=TRACKER_SHEET,
                                          range=ROSTER_RANGE).execute().get("values", [])
    t = Tracker([], [r[0] for r in got[1:] if r])
    return {t.display(n) for n in t.roster}


def load_safe(day: dt.date, tries: int = 4, wait: float = 30.0,
              start: Optional[dt.date] = None) -> Optional[Tracker]:
    """load(), or None when the tracker can't be read (names fall back to the old way).
    Google's read cap is per minute and shared by every Lucy, so a 429 is waited
    out (30s, 60s, 90s) instead of costing the whole night its real names."""
    import time
    for k in range(tries):
        try:
            return load(day) if start is None else load(day, start=start)
        except Exception as exc:  # noqa: BLE001
            busy = any(x in str(exc) for x in ("429", "RATE_LIMIT", "Quota exceeded", "503", "500"))
            if busy and k < tries - 1:
                time.sleep(wait * (k + 1))
                continue
            print(f"  ARS Interview Tracker not read ({type(exc).__name__}: {str(exc)[:200]}) -- "
                  "interviewer names come from the recordings only today")
            return None
    return None
