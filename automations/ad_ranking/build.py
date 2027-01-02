"""The numbers behind Carlos's ad ranking page -- pure functions, no I/O.

Inputs (run.py reads them):
  * the Vantura 'Ad Ledger' (one row per Indeed posting: account, title, city,
    zip, posted, status, daily budget, lifetime spend, last day with spend),
  * the Source Report split by inbox + original subject, one window per
    posting date (ad_sales_board.source_dump),
  * ApplicantStream's per-person lists (second_round_report.appstream_people):
    "Offered Job From Second Round" for past days, "Total Second Interviews"
    and "Total New Starts Scheduled" for today on,
  * the hub's 'Call List' (who applied to which ad, when) to put each of those
    people on an ad.

Why each number is built the way it is (Carlos 2026-12-17, the PDF he asked for
"every morning" on 12/18):
  * Source Report "Second Interviews Booked" counts by the day the booking was
    MADE and "Showed-up" by the interview day, so booked includes people still
    to come. 2nds showed = showed out of booked minus the ones still upcoming.
  * "First Day of Training Booked" includes first days still to come, so the
    page splits it: Showed / scheduled (first days that came) and Scheduled to
    start (first days still ahead).
  * Offers come from ApplicantStream (the Source Report has no offered column);
    a hire booked always counts as an offer.
"""
from __future__ import annotations  # Lucy 2 runs Python 3.9

import datetime as dt
import re
from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# Ads Raf pays for: account -> first posting date that is his (None = every
# posting). Kinetic: Carlos 2026-12-16, "Separate the ads on kinetic because raf
# is paying for those". Maverick from 12/21: "rafs card was on the maverick
# account so we're going to post there" -- the AT&T Sales Rep it already had
# (posted 12/14) stays in Carlos's table.
RAF_PAYS = {"Kinetic": None, "Maverick": dt.date(2026, 12, 21)}


def raf_pays(account: str, posted: dt.date) -> bool:
    if account not in RAF_PAYS:
        return False
    since = RAF_PAYS[account]
    return since is None or posted >= since


# Accounts whose ads are off the page for good, from the day he said so.
# Kinetic: Carlos 2027-01-02, "the ads on kinetic you can remove from the list.
# Even if we fix the account we're not having those ads go live again". From
# that day every Kinetic posting made before it is left out -- the tables, the
# red "no spend since" box and the down list on his Slack copy. A posting made
# on or after the day would show again.
RETIRED = {"Kinetic": dt.date(2027, 1, 2)}


def retired(account: str, posted: dt.date, today: dt.date) -> bool:
    day = RETIRED.get(account)
    return day is not None and today >= day and posted < day
# Ads younger than this sit in "Too new to rank". Carlos 2026-12-19: "You tell me
# when an ad should go from too new to rank to the table". Checked on his own ads
# (Ad Daily spend x 'SL History' 2nds, 39 postings since 10/18 that spent $500+):
# how well cost per 2nd at day N lined up with where the ad ended -- day 3 0.41,
# day 5 0.77, day 7 0.88, and no better through day 14. At day 7 nobody in the
# most expensive third ended in the cheapest third, and 10 of the 12 ads with
# under five 2nds ended in the expensive half -- so a low count is not a reason
# to hold an ad back, it is the answer.
NEW_DAYS = 7
# A closed ad stays on the page (grayed) while it still had spend this many
# days ago or later -- the day after it closes.
CLOSED_SHOW_DAYS = 1
LIVE = {"open", "flagged", "paused"}
# Words dropped from the end of an Indeed account's name for the short name
# ("Peak Sales Strategies" -> "Peak", "Titanium TX" -> "Titanium").
_TAIL = {"sales", "strategies", "specialized", "marketing", "group", "consulting", "inc", "tx",
         "partners", "llc", "co", "solutions", "agency"}
WRAP = re.compile(r"^\[action\s+required\]\s*new\s+application\s+for\s*[:\-]?\s*", re.I)

# Source Report columns -> our names.
COLS = {"apps": "Process Emails", "f1": "First Interviews Booked",
        "s2": "Second Interviews Booked", "s2s": "Second Interviews Showed-up",
        "hire": "First Day of Training Booked", "hs": "First Day of Training Showed Up"}
L_OFFER = "Offered Job From Second Round"
L_2ND = "Total Second Interviews"
L_START = "Total New Starts Scheduled"


def norm(s) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


def letters(s) -> str:
    return re.sub(r"[^a-z]", "", str(s or "").lower())


def digits10(s) -> str:
    return re.sub(r"\D", "", str(s or ""))[-10:]


def short_account(name: str) -> str:
    words = str(name or "").split()
    while len(words) > 1 and words[-1].lower().strip(".,") in _TAIL:
        words.pop()
    return " ".join(words) or str(name or "")


def _num(x) -> float:
    try:
        return float(str(x).replace(",", "").replace("$", "") or 0)
    except ValueError:
        return 0.0


def _date(s) -> Optional[dt.date]:
    s = str(s or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return dt.date(int(m[3]), int(m[1]), int(m[2]))
    return None


def title_head(title: str) -> str:
    """The title before a trailing qualifier: "Verizon Enrollment Representative
    - Entry Level" -> "Verizon Enrollment Representative". Indeed sometimes
    sends an ad's mail under that shorter subject with no city."""
    return re.split(r"\s+[-–—]\s+", str(title or ""), maxsplit=1)[0]


class Ad(dict):
    """One posting on the page (a dict so tests and the template can read it)."""

    @property
    def key(self) -> str:
        return "%s|%s|%s" % (self["account"], self["zip"], self["posted"].isoformat())


def last_spend(daily: Sequence[Sequence]) -> Dict[str, dt.date]:
    """{ledger key: last day with spend} from the 'Ad Daily' tab, header first.
    The ledger's own 'Last Activity' moves on after an ad closes (12/19: an ad
    closed 12/14 read 12/18), so it cannot say when an ad stopped."""
    if not daily:
        return {}
    h = [str(c).strip() for c in daily[0]]
    ki, di, si = h.index("Key"), h.index("Date"), h.index("Spend")
    out: Dict[str, dt.date] = {}
    for r in daily[1:]:
        d = _date(r[di]) if len(r) > si else None
        if d and _num(r[si]) > 0 and d > out.get(r[ki], dt.date.min):
            out[r[ki]] = d
    return out


def ads_from_ledger(rows: Sequence[Sequence], today: dt.date,
                    spent: Optional[Dict[str, dt.date]] = None) -> List[Ad]:
    """Live postings, plus closed ones that still spent yesterday (grayed).
    rows = the 'Ad Ledger' tab, header first; spent = last_spend()."""
    if not rows:
        return []
    h = [str(c).strip() for c in rows[0]]
    ix = {name: h.index(name) for name in h}

    def g(r, name):
        i = ix.get(name)
        return r[i] if i is not None and i < len(r) else ""

    out = []
    for r in rows[1:]:
        posted = _date(g(r, "Posted"))
        status = str(g(r, "Status") or "").strip()
        if not posted or not g(r, "Ad Title"):
            continue
        last = (spent or {}).get(str(g(r, "Key"))) if spent is not None else _date(g(r, "Last Activity"))
        live = status.lower() in LIVE
        closed_recent = (status.lower() == "closed" and last is not None
                         and last >= today - dt.timedelta(days=CLOSED_SHOW_DAYS))
        if not (live or closed_recent):
            continue
        acct = short_account(g(r, "Indeed Account"))
        if retired(acct, posted, today):
            continue
        out.append(Ad(account=acct, full_account=str(g(r, "Indeed Account")), title=str(g(r, "Ad Title")).strip(),
                      city=str(g(r, "City")).strip(), zip=str(g(r, "Zip")).strip(), posted=posted,
                      status=status, live=live, budget=_num(g(r, "Daily Budget")),
                      spend=_num(g(r, "Spend")), applies=int(_num(g(r, "Applies"))), last=last, raf=raf_pays(acct, posted),
                      new=(today - posted).days < NEW_DAYS, updated=str(g(r, "Updated"))))
    return out


def window_label(d: dt.date) -> str:
    return "p%s" % d.strftime("%m%d%y")


# The Source Report answers a period longer than 62 days with NO TABLE (the page
# falls back to the login's home office; ad_sales_board.since_live found it on
# 12/8). 12/19: the first build on Lucy 2 died on an ad posted 10/27, 81 days.
MAX_WINDOW_DAYS = 60


def windows(ads: Iterable[Ad], today: dt.date, ahead_days: int = 28) -> List[Tuple[str, str, str]]:
    """The Source Report periods for each posting date: posted .. today + 28
    (funnel events carry appointment dates, so first days weeks out still
    count), in back-to-back pieces of at most MAX_WINDOW_DAYS. Every piece
    carries the posting date's label, and from_dump adds them up."""
    end = today + dt.timedelta(days=ahead_days)
    out = []
    for d in sorted({a["posted"] for a in ads}):
        lo = d
        while lo <= end:
            hi = min(lo + dt.timedelta(days=MAX_WINDOW_DAYS - 1), end)
            out.append((window_label(d), lo.strftime("%m-%d-%Y"), hi.strftime("%m-%d-%Y")))
            lo = hi + dt.timedelta(days=1)
    return out


def subject_matches(text: str, ad: Ad) -> bool:
    """`text` = a normalized ad subject ("attsalesrepresentativedallastx").
    The title + city, or the title (or its head) alone with no city."""
    t, c = norm(ad["title"]), norm(ad["city"])
    if text.startswith(t + c):
        return True
    bare = text[:-2] if text.endswith("tx") else text
    return bare in (t, norm(title_head(ad["title"])))


def from_dump(ads: Sequence[Ad], header: Sequence[str], rows: Sequence[Sequence], log=print) -> Dict[str, Dict]:
    """{ad key: {apps, f1, s2, s2s, hire, hs}} from the Source Report dump.
    header/rows = source_dump's columns (Window, Start, End, Email Inbox,
    Email Subject Line, <report columns>)."""
    h = list(header)
    wi, ii, si = h.index("Window"), h.index("Email Inbox"), h.index("Email Subject Line")
    ci = {k: h.index(v) for k, v in COLS.items() if v in h}
    got: Dict[str, Dict] = {a.key: {k: 0.0 for k in COLS} for a in ads}
    for r in rows:
        dom = letters(str(r[ii]).split("@")[-1])
        subj = norm(WRAP.sub("", str(r[si]).strip()))
        hits = [a for a in ads if window_label(a["posted"]) == r[wi]
                and letters(a["account"]) in dom and subject_matches(subj, a)]
        if len(hits) > 1:      # same title + city on one account and day: cannot split
            log("[ad_ranking] dump row %r on %s matches %d ads -- counted on the first"
                % (r[si][:60], r[ii], len(hits)))
        for a in hits[:1]:
            for k, i in ci.items():
                got[a.key][k] += _num(r[i] if i < len(r) else 0)
    return got


# ---- people -> ads --------------------------------------------------------------

def call_list_index(rows: Sequence[Sequence], owner: str = "carlos hidalgo") -> Dict[Tuple[str, str], List]:
    """{(kind, key): [(apply date, normalized ad)]} for one owner's Call List
    rows (A owner, B first, C last, D email, E phone, H apply date, I ad)."""
    idx: Dict[Tuple[str, str], List] = defaultdict(list)
    for r in rows:
        r = list(r) + [""] * (9 - len(r))
        if " ".join(str(r[0]).lower().split()) != owner:
            continue
        d = _date(r[7])
        if not d:
            continue
        ad = norm(WRAP.sub("", str(r[8]).strip()))
        for k in (("e", str(r[3]).strip().lower()), ("p", digits10(r[4])), ("n", letters(str(r[1]) + str(r[2])))):
            if k[1]:
                idx[k].append((d, ad))
    return idx


def person_ad(idx: Dict, email: str, phone: str, first: str, last: str, ads: Sequence[Ad],
              by: Optional[dt.date] = None) -> Optional[Ad]:
    """The ad this person applied to: their latest Call List application (on or
    before `by`), which must be on or after that ad's posting date (the current
    version only). Two ads that fit (same title + city on two accounts) go to the
    newer posting; a tie is nobody's."""
    hits: List = []
    for k in (("e", (email or "").strip().lower()), ("p", digits10(phone)), ("n", letters((first or "") + (last or "")))):
        if k[1] and idx.get(k):
            hits = [h for h in idx[k] if by is None or h[0] <= by]
            if hits:
                break
    if not hits:
        return None
    day = max(h[0] for h in hits)
    texts = {h[1] for h in hits if h[0] == day}
    fit = [a for a in ads if a["posted"] <= day and any(subject_matches(t, a) for t in texts)]
    if len(fit) > 1:
        newest = max(a["posted"] for a in fit)
        fit = [a for a in fit if a["posted"] == newest]
    return fit[0] if len(fit) == 1 else None


def people_counts(pull_rows: Sequence[Sequence], idx: Dict, ads: Sequence[Ad], today: dt.date,
                  log=print) -> Dict[str, Dict[str, int]]:
    """{ad key: {off, up2, upst}} -- unique people per ad. pull_rows =
    appstream_people.pull rows (Day ISO, label, first, last, email, phone, ...).
    Offers: days before today. Upcoming 2nds and first days: today on."""
    seen = {L_OFFER: set(), L_2ND: set(), L_START: set()}
    out: Dict[str, Dict[str, int]] = {a.key: {"off": 0, "up2": 0, "upst": 0} for a in ads}
    name = {L_OFFER: "off", L_2ND: "up2", L_START: "upst"}
    lost = defaultdict(int)
    for r in pull_rows:
        day = _date(r[0])
        lbl = r[1]
        if lbl not in name or not day:
            continue
        if (lbl == L_OFFER) != (day < today):
            continue
        first, last, email, phone = (list(r) + [""] * 6)[2:6]
        who = (email or "").strip().lower() or digits10(phone) or letters(first + last)
        if not who or who in seen[lbl]:
            continue
        seen[lbl].add(who)
        a = person_ad(idx, email, phone, first, last, ads, by=day if lbl == L_OFFER else None)
        if a is None:
            lost[lbl] += 1
            continue
        out[a.key][name[lbl]] += 1
    if lost:
        log("[ad_ranking] people not on one of these ads (older ads, other ads, not on the Call List): %s"
            % dict(lost))
    return out


def metrics(ads: Sequence[Ad], funnel: Dict[str, Dict], people: Dict[str, Dict]) -> List[Ad]:
    """Each ad with its page numbers. Counts are clamped so they always add up:
    showed <= due <= booked, first days that came + still ahead = hires booked."""
    out = []
    for a in ads:
        f = funnel.get(a.key) or {}
        p = people.get(a.key) or {}
        s2, s2s = int(f.get("s2", 0)), int(f.get("s2s", 0))
        hire, hs = int(f.get("hire", 0)), int(f.get("hs", 0))
        due2 = min(max(s2 - int(p.get("up2", 0)), s2s), s2) if s2 >= s2s else s2s
        due_st = min(max(hire - int(p.get("upst", 0)), hs), hire) if hire >= hs else hs
        b = Ad(a)
        b.update(apps=int(f.get("apps", 0)), f1=int(f.get("f1", 0)), s2=s2, s2s=s2s, due2=due2,
                 hire=hire, hs=hs, due_st=due_st, sched=max(hire - due_st, 0),
                 off=max(int(p.get("off", 0)), hire))
        out.append(b)
    return out


def cost_per(a: Dict, what: str) -> Optional[float]:
    """Spent so far / a[what] ("s2", "hire", "applies"). None when there is
    nothing to divide by, or no spend has been read yet (never a $0 cost)."""
    n = a.get(what) or 0
    return a["spend"] / n if n and a["spend"] > 0 else None


COUNTS = ("s2", "s2s", "due2", "hire", "off", "hs", "due_st", "sched")
COSTS = ("s2", "hire", "applies")


def totals(ads: Sequence[Ad]) -> Dict:
    """The row under a table: every count added up, the daily budget of the ads
    still running, and "cost" = {what: all the money / all the bookings}.

    The costs are NOT the plain average of the column: an ad with one 2nd round
    at $449 would weigh as much as one with 51. Money spent on an ad with no
    bookings yet still counts; an ad whose spend could not be read ($0) is left
    out of the costs, or its bookings would look free."""
    t: Dict = {k: sum(a[k] for a in ads) for k in COUNTS}
    t["budget"] = sum(a["budget"] for a in ads if a["live"])
    read = [a for a in ads if a["spend"] > 0]
    spend = sum(a["spend"] for a in read)
    t["cost"] = {w: cost_per({"spend": spend, w: sum(a.get(w) or 0 for a in read)}, w) for w in COSTS}
    return t


def sections(ads: Sequence[Ad]) -> Dict[str, List[Ad]]:
    """mine (ranked), new (too new to rank), raf (RAF_PAYS) -- each by cost per
    2nd round booked, the ones without a cost last (most spent first)."""
    def order(a):
        c = cost_per(a, "s2")
        return (c is None, c or 0.0, -a["spend"], -a["apps"])
    return {"mine": sorted([a for a in ads if not a["raf"] and not a["new"]], key=order),
            "new": sorted([a for a in ads if not a["raf"] and a["new"]], key=order),
            "raf": sorted([a for a in ads if a["raf"]], key=order)}


def moving_up(ads: Sequence[Ad]) -> List[Tuple[dt.date, int]]:
    """[(day, how many running ads reach NEW_DAYS that morning)], soonest first."""
    n: Dict[dt.date, int] = defaultdict(int)
    for a in ads:
        if a["new"] and a["live"] and not a["raf"]:
            n[a["posted"] + dt.timedelta(days=NEW_DAYS)] += 1
    return sorted(n.items())


def budgets(ads: Sequence[Ad]) -> Dict[str, Tuple[int, float]]:
    """{mine|raf|all: (running ads, $ a day)} -- running = not closed."""
    run = [a for a in ads if a["live"]]
    m = [a for a in run if not a["raf"]]
    k = [a for a in run if a["raf"]]
    return {"mine": (len(m), sum(a["budget"] for a in m)), "raf": (len(k), sum(a["budget"] for a in k)),
            "all": (len(run), sum(a["budget"] for a in run))}
