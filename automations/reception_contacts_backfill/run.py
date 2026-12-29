"""Daily safety net: every rep on Raf's Sales Board is on reception's phone.

Raf, 2026-11-28 (#l10-alphalete): "some individuals aren't being added to the
contact list ... Current reps on our sales board I don't have phone number
saved" -- Erica Garcia, Brian Sigman, Chrisjen Davis, Bryson Knowles. They got
in through doors the other jobs don't watch: second rounds from before an
office's row existed on `2R Contacts`, a funnel nobody reads, a hire that
never went through a second round. Patching each door one at a time is how
the next one gets missed, so this checks the END of the line instead (Eve,
2026-11-28: "una regla de recuperar contactos para evitar repeticiones").

THE RULE
  * WHO: every rep row on the two newest weekly tabs of the Alphalete SALES
    BOARD 2025 ("Sales Board WE mm.dd"; rep column headed "WE mm/dd - mm/dd",
    email column headed "Email"), found as an ACTIVE rep in OwnerVille by
    the board's email, else by name -- "(Wk 3)" dropped, a "(nickname)"
    tried as the first name. The board says who works here; OwnerVille has
    the phone. A board rep OwnerVille can't place is only logged.
  * ALREADY THERE: same phone (last 10 digits) or same email on any card ->
    nothing to do.
  * SAME NAME, DIFFERENT NUMBER: never a second card (two cards for one
    person is what breaks texting) -- listed in Eve's DM to check by hand.
  * TWO OWNERVILLE RECORDS WITH DIFFERENT PHONES: skipped and listed, a
    wrong number is worse than none.
  * Otherwise a card is created in the general list: name, phone, email, and
    a note. The note matters twice: it says where the card came from, and the
    monthly cleanup (reception_contacts_cleanup) never deletes a card that has
    one. It deliberately has no interview date in it, so cleanup rule A
    cannot read it as an applicant.

SECOND SOURCE: RAF'S OBCL (Eve, 2026-11-28). The board only shows a rep
once they are selling, so a new start whose phone fell through still starts
with no number on reception's phone. Three 11280 new starts found 11/28
were brought on in October, never started, and were
rescheduled to the 11/30 class: AppStream still shows the October BOB, so the
second-round job reads them as no-shows and never puts them back. The OBCL is
where the team writes who starts THIS week and NEXT, with phone and email on
the row -- so every person on the dated "D2D OBCL m.d" tabs from the last 6
days to the next 9 (this week's class and next week's) gets the same
treatment as a board rep: already there by phone/email -> nothing; a card
with the same name and another number -> check by hand; otherwise a card.
Rows marked terminated / failed / no show / quit are left alone, and so is
a row with neither phone nor email. An OBCL that cannot be read is logged
and the board half still runs.

Safety: --dry-run writes nothing; more than MAX_ADDS in one run = something
is off (a half-read board, a different OwnerVille login) -> nothing is
added and Eve gets a DM.

    python -m automations.reception_contacts_backfill.run --dry-run
    python -m automations.reception_contacts_backfill.run
"""
from __future__ import annotations  # Lucy runs Python 3.9

import argparse
import datetime as dt
import re
import time
from typing import Dict, Iterable, List, Optional, Set, Tuple

ACCOUNT = "alphaletereception@gmail.com"
EVE = "U088E2KJEV8"
BOARD_KEY = "1MC9pfKryQrRtcMthUBL2hOciDCaa83U059pz0N2CmHc"  # Alphalete SALES BOARD 2025
BOARD_WEEKS = 2
MAX_ADDS = 60
NOTE = "Rep on the Sales Board (%s) - added by the reception contacts backfill"
OBCL_NOTE = "New start on the OBCL (%s) - added by the reception contacts backfill"
OBCL_PAST_DAYS = 6       # this week's class (the tab is dated its Monday)
OBCL_AHEAD_DAYS = 9      # next week's class, once the team has built the tab
_OBCL_SKIP_STATUS = ("terminat", "fail", "no show", "no-show", "quit", "declin",
                     "did not", "didn't", "not starting", "withdr")
_SUFFIX = {"jr", "sr", "ii", "iii", "iv", "rt"}
_PLACEHOLDER_PHONES = {"1111111111", "0000000000"}
_WEEK_TAB = re.compile(r"^\s*sales board we\s+(\d{1,2})\.(\d{1,2})\s*$", re.I)


# ---------- pure rules (tested) ----------

def norm(s) -> str:
    return " ".join(re.sub(r"[^a-z ]", " ", str(s or "").lower()).split())


def name_key(s) -> str:
    """Lower-case words with suffixes dropped: 'Roman Albert RT' -> 'roman albert'."""
    return " ".join(w for w in norm(s).split() if w not in _SUFFIX)


def phone10(s) -> str:
    d = re.sub(r"\D", "", str(s or ""))
    if len(d) == 11 and d.startswith("1"):
        d = d[1:]
    return d if len(d) == 10 and d not in _PLACEHOLDER_PHONES else ""


def week_tabs(titles: Iterable[str], today: dt.date, n: int = BOARD_WEEKS) -> List[str]:
    """The n newest 'Sales Board WE mm.dd' tabs that end no later than a week
    from today. The tab names carry no year, so each gets the year that puts
    it nearest to today."""
    dated = []
    for t in titles:
        m = _WEEK_TAB.match(t or "")
        if not m:
            continue
        mo, dy = int(m.group(1)), int(m.group(2))
        best = None
        for y in (today.year - 1, today.year, today.year + 1):
            try:
                d = dt.date(y, mo, dy)
            except ValueError:
                continue
            if best is None or abs((d - today).days) < abs((best - today).days):
                best = d
        if best is not None and best <= today + dt.timedelta(days=7):
            dated.append((best, t))
    dated.sort(reverse=True)
    return [t for _, t in dated[:n]]


_WEEK_HEADER = re.compile(r"^\s*we\s+\d{1,2}/\d{1,2}", re.I)
_PARENS = re.compile(r"\(([^)]*)\)")
_WK_TAG = re.compile(r"^\s*wk\s*\d+\s*$", re.I)


def name_keys(cell) -> List[str]:
    """Every way a board cell can name somebody, as name_keys.

    'Brian Sigman (Wk 3)'         -> ['brian sigman']
    'Eric (Lioney) Garcia (Wk 2)' -> ['eric garcia', 'lioney garcia']
    'Gabriel  (Gabe) Caldwell'    -> ['gabriel caldwell', 'gabe caldwell']
    The '(Wk n)' tag is dropped; any other parenthesis is a nickname that can
    stand in for the first name."""
    raw = str(cell or "")
    nicks = [m.strip() for m in _PARENS.findall(raw) if m.strip() and not _WK_TAG.match(m)]
    base = name_key(_PARENS.sub(" ", raw))
    out = [base] if 2 <= len(base.split()) <= 5 else []
    words = base.split()
    for n in nicks:
        if out:
            k = name_key("%s %s" % (n, words[-1]))
            if k and k not in out:
                out.append(k)
    return out


def board_reps(rows: List[List]) -> List[dict]:
    """[{'cell', 'keys', 'email'}] off one weekly tab, columns found by header:
    the rep column is headed 'WE mm/dd - mm/dd', the email column 'Email'."""
    name_col = email_col = head_row = None
    for i, row in enumerate(rows[:10]):
        for j, c in enumerate(row):
            t = str(c or "").strip()
            if name_col is None and _WEEK_HEADER.match(t):
                name_col, head_row = j, i
            if email_col is None and t.lower() == "email":
                email_col = j
    if name_col is None:
        raise RuntimeError("no 'WE mm/dd - mm/dd' header on the board tab")
    out = []
    for row in rows[head_row + 1:]:
        cell = row[name_col] if len(row) > name_col else ""
        keys = name_keys(cell)
        if not keys:
            continue
        em = ""
        if email_col is not None and len(row) > email_col:
            em = str(row[email_col] or "").strip().lower()
            em = em if "@" in em else ""
        out.append({"cell": str(cell).strip(), "keys": keys, "email": em})
    return out


def plan(board: List[dict], reps: List[dict], phones: Dict[str, str],
         emails: Dict[str, str], contact_names: Dict[str, str]) -> List[dict]:
    """One row per board rep: {'name', 'phone', 'email', 'start', 'status',
    'why'}. The rep is found ACTIVE in OwnerVille by the board's email, else
    by name. status: 'add' | 'exists' | 'check' | 'skip' | 'unmatched' (a
    board rep OwnerVille can't place: no phone to add, only logged)."""
    active = [r for r in reps if (r.get("roster") or "") == "active"]
    by_email: Dict[str, List[dict]] = {}
    by_name: Dict[str, List[dict]] = {}
    for r in active:
        e = (r.get("email") or "").strip().lower()
        if "@" in e:
            by_email.setdefault(e, []).append(r)
        by_name.setdefault(name_key("%s %s" % (r.get("first", ""), r.get("last", ""))),
                           []).append(r)
    with_phone = set(phones.values())
    rows, seen = [], set()
    for b in board:
        recs = list(by_email.get(b["email"], [])) if b["email"] else []
        if not recs:
            for k in b["keys"]:
                recs = list(by_name.get(k, []))
                if recs:
                    break
        if not recs:
            if b["keys"][0] not in seen:
                seen.add(b["keys"][0])
                rows.append({"name": b["cell"], "first": "", "last": "", "phone": "",
                             "email": b["email"], "start": "", "status": "unmatched",
                             "why": "not an active rep in OwnerVille (by email or name)"})
            continue
        k = name_key("%s %s" % (recs[0].get("first", ""), recs[0].get("last", "")))
        if k in seen:
            continue
        seen.add(k)
        recs = by_name.get(k, recs)       # every active OwnerVille record of this person
        nums = sorted({phone10(r.get("phone")) for r in recs} - {""})
        mails = sorted({(r.get("email") or "").strip().lower() for r in recs
                        if "@" in (r.get("email") or "")}
                       | ({b["email"]} if b["email"] else set()))
        r0 = recs[0]
        row = {"name": "%s %s" % (r0.get("first", "").strip(), r0.get("last", "").strip()),
               "first": r0.get("first", "").strip(), "last": r0.get("last", "").strip(),
               "phone": nums[0] if len(nums) == 1 else "",
               "email": b["email"] or (mails[0] if len(mails) == 1 else ""),
               "start": r0.get("start", "")}
        if any(n in phones for n in nums) or any(m in emails for m in mails):
            hit = next((phones[n] for n in nums if n in phones), None) or \
                next(emails[m] for m in mails if m in emails)
            row.update(status="exists", why="already saved as %s" % hit)
        elif len(nums) > 1:
            row.update(status="skip", why="OwnerVille has %d different phones" % len(nums))
        elif not nums and not row["email"]:
            # OwnerVille has nothing to compare, but reception may already have
            # them: Jay Turnage is saved as "James (Jay) Turnage" (2026-12-29).
            # Only a card that has a phone counts.
            other = next((contact_names[kk] for kk in [k] + b["keys"]
                          if contact_names.get(kk) in with_phone), None)
            if other:
                row.update(status="exists", why="already saved as %s (by name)" % other)
            else:
                row.update(status="skip", why="no phone or email in OwnerVille")
        elif any(kk in contact_names for kk in [k] + b["keys"]):
            other = next(contact_names[kk] for kk in [k] + b["keys"] if kk in contact_names)
            row.update(status="check",
                       why="a card named %s exists with another number" % other)
        else:
            row.update(status="add", why="")
        rows.append(row)
    return rows


def obcl_tabs_for(titles: Iterable[str], today: dt.date) -> List[str]:
    """The dated 'D2D OBCL m.d' tabs for this week's class and next week's:
    dated from OBCL_PAST_DAYS ago to OBCL_AHEAD_DAYS ahead, newest first."""
    from automations.shared import obcl_tabs
    lo = today - dt.timedelta(days=OBCL_PAST_DAYS)
    hi = today + dt.timedelta(days=OBCL_AHEAD_DAYS)
    return [t for d, t in obcl_tabs.dated(titles, today) if lo <= d <= hi]


def obcl_rows(rows: List[List], tab: str = "") -> List[dict]:
    """[{'first', 'last', 'phone', 'email', 'tab'}] off one OBCL week tab.
    Columns by header ('Name', 'Last Name', 'Phone', 'Email', 'Final Status'),
    never by position. Rows with no phone and no email (the name-only helper
    block some tabs carry under the class) and rows whose final status says
    the person is out are dropped."""
    head, col = None, {}
    for i, row in enumerate(rows[:10]):
        low = [str(c or "").strip().lower() for c in row]
        if "name" in low and "last name" in low and "phone" in low:
            head = i
            col = {h: low.index(h) for h in ("name", "last name", "phone", "email", "final status")
                   if h in low}
            break
    if head is None:
        raise RuntimeError("no Name / Last Name / Phone header on OBCL tab %s" % tab)

    def at(row, h):
        j = col.get(h)
        return str(row[j] or "").strip() if j is not None and len(row) > j else ""

    out = []
    for row in rows[head + 1:]:
        first, last = at(row, "name"), at(row, "last name")
        if not (first or last):
            continue
        status = at(row, "final status").lower()
        if any(w in status for w in _OBCL_SKIP_STATUS):
            continue
        em = at(row, "email").lower()
        em = em if "@" in em else ""
        ph = phone10(at(row, "phone"))
        if not (ph or em):
            continue
        out.append({"first": first, "last": last, "phone": ph, "email": em, "tab": tab})
    return out


def plan_obcl(people: List[dict], phones: Dict[str, str], emails: Dict[str, str],
              contact_names: Dict[str, str]) -> List[dict]:
    """Same statuses as plan() ('add' | 'exists' | 'check'), one row per
    person (the same phone/email on two tabs counts once)."""
    rows, seen = [], set()
    for p in people:
        ident = p["phone"] or p["email"]
        if ident in seen:
            continue
        seen.add(ident)
        k = name_key("%s %s" % (p["first"], p["last"]))
        row = {"name": "%s %s" % (p["first"], p["last"]), "first": p["first"],
               "last": p["last"], "phone": p["phone"], "email": p["email"],
               "start": "", "tab": p["tab"]}
        if (p["phone"] and p["phone"] in phones) or (p["email"] and p["email"] in emails):
            hit = phones.get(p["phone"]) or emails.get(p["email"])
            row.update(status="exists", why="already saved as %s" % hit)
        elif k in contact_names:
            row.update(status="check",
                       why="a card named %s exists with another number" % contact_names[k])
        else:
            row.update(status="add", why="")
        rows.append(row)
    return rows


def person_body(row: dict, week: str, today: dt.date, note: str = NOTE) -> dict:
    body = {"names": [{"givenName": row["first"], "familyName": row["last"]}],
            "biographies": [{"value": "%s, %s" % (note % week, today.strftime("%m/%d/%Y")),
                             "contentType": "TEXT_PLAIN"}]}
    if row.get("phone"):
        body["phoneNumbers"] = [{"value": "+1" + row["phone"], "type": "mobile"}]
    if row.get("email"):
        body["emailAddresses"] = [{"value": row["email"]}]
    return body


# ---------- I/O ----------

def _contacts(svc, cw) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str]]:
    """({phone10: name}, {email: name}, {name_key: name}) for every card."""
    phones: Dict[str, str] = {}
    emails: Dict[str, str] = {}
    names: Dict[str, str] = {}
    tok = None
    while True:
        r = cw._retry(lambda: svc.people().connections().list(
            resourceName="people/me", pageSize=1000, pageToken=tok,
            personFields="names,phoneNumbers,emailAddresses").execute())
        for p in r.get("connections", []) or []:
            nm = ((p.get("names") or [{}])[0].get("displayName") or "").strip()
            for ph in p.get("phoneNumbers") or []:
                d = phone10(ph.get("value"))
                if d:
                    phones.setdefault(d, nm or d)
            for e in p.get("emailAddresses") or []:
                v = (e.get("value") or "").strip().lower()
                if v:
                    emails.setdefault(v, nm or v)
            if nm:
                for k in [name_key(nm)] + name_keys(nm):   # "(nickname)" too
                    names.setdefault(k, nm)
        tok = r.get("nextPageToken")
        if not tok:
            return phones, emails, names


def _board(today: dt.date) -> Tuple[List[dict], List[str]]:
    from automations.recruiting_report.fill import open_by_key
    ss = open_by_key(BOARD_KEY)
    tabs = week_tabs([w.title for w in ss.worksheets()], today)
    if not tabs:
        raise RuntimeError("no 'Sales Board WE mm.dd' tab found on the board")
    res = ss.values_batch_get(["'%s'" % t.replace("'", "''") for t in tabs])
    reps: List[dict] = []
    for vr in res.get("valueRanges", []):
        reps += board_reps(vr.get("values", []))
    if len(reps) < 50:
        raise RuntimeError("only %d reps read off %s -- refusing to work off a "
                           "half-read board" % (len(reps), ", ".join(tabs)))
    return reps, tabs


def _obcl(today: dt.date) -> Tuple[List[dict], List[str]]:
    from automations.recruiting_report.fill import open_by_key
    from automations.shared.workbooks import ALL_IN_ONE_RAF
    ss = open_by_key(ALL_IN_ONE_RAF)
    tabs = obcl_tabs_for([w.title for w in ss.worksheets()], today)
    if not tabs:
        return [], []
    res = ss.values_batch_get(["'%s'" % t.replace("'", "''") for t in tabs])
    people: List[dict] = []
    for t, vr in zip(tabs, res.get("valueRanges", [])):
        people += obcl_rows(vr.get("values", []), t)
    return people, tabs


def _dm_eve(text: str) -> None:
    try:
        from automations.shared import slack_metrics_post as sp
        sp._client().chat_postMessage(channel=EVE, text=text)
    except Exception as e:  # noqa: BLE001 -- the log still has the summary
        print("slack DM failed: %s" % e)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-dm", action="store_true", help="print only, no Slack DM")
    args = ap.parse_args(argv)
    from dataclasses import asdict
    from automations.fiber_owners_distro import contacts_write as cw
    from automations.mobrium_list import ownerville

    today = dt.date.today()
    board, tabs = _board(today)
    print("sales board tabs: %s (%d rep rows)" % (", ".join(tabs), len(board)))
    reps = [asdict(r) for r in ownerville.load().reps]
    print("ownerville reps: %d" % len(reps))
    svc = cw._service(ACCOUNT)
    phones, emails, names = _contacts(svc, cw)
    print("reception contacts: %d phones, %d emails" % (len(phones), len(emails)))

    rows = plan(board, reps, phones, emails, names)
    by = {s: [r for r in rows if r["status"] == s]
          for s in ("add", "exists", "check", "skip", "unmatched")}
    print("on the board + active in OwnerVille: %d" % len(rows))
    for s in ("add", "check", "skip"):
        for r in by[s]:
            print("  %-6s %-28s %-12s %-30s %s" % (s, r["name"], r["phone"], r["email"], r["why"]))
    print("  exists: %d" % len(by["exists"]))
    for r in by["unmatched"]:
        print("  unmatched  %-34s %s" % (r["name"], r["email"]))

    # Second source: this week's and next week's class on Raf's OBCL.
    obcl_add, obcl_check = [], []
    try:
        people, otabs = _obcl(today)
        print("OBCL tabs: %s (%d people with a phone or email)"
              % (", ".join(otabs) or "none in range", len(people)))
        board_ids = ({r["phone"] for r in by["add"] if r["phone"]}
                     | {r["email"] for r in by["add"] if r["email"]})
        for r in plan_obcl(people, phones, emails, names):
            if r["status"] == "add" and (r["phone"] in board_ids or r["email"] in board_ids):
                continue                   # the board half already adds them
            if r["status"] == "add":
                obcl_add.append(r)
            elif r["status"] == "check":
                obcl_check.append(r)
        for r in obcl_add + obcl_check:
            print("  obcl %-6s %-28s %-12s %-30s %s" % (r["status"], r["name"], r["phone"],
                                                        r["email"], r["why"]))
    except Exception as e:  # noqa: BLE001 -- the board half still runs
        print("OBCL read failed (%s: %s) -- board only today" % (type(e).__name__, str(e)[:200]))
    by["check"] += obcl_check

    lines = ["%s (%s)" % (r["name"], r["phone"] or r["email"]) for r in by["add"] + obcl_add]
    extra = ""
    if by["check"] or by["skip"]:
        extra = "\nCheck by hand: " + "; ".join(
            "%s -- %s" % (r["name"], r["why"]) for r in by["check"] + by["skip"])

    if args.dry_run:
        if not args.no_dm:
            _dm_eve("Reception contacts backfill (TEST, nothing added): %d rep(s) on the "
                    "Sales Board / OBCL are missing from reception's phone: %s%s"
                    % (len(lines), ", ".join(lines) or "none", extra))
        print("DRY RUN -- nothing added")
        return 0
    n_add = len(by["add"]) + len(obcl_add)
    if n_add > MAX_ADDS:
        _dm_eve(":warning: Reception contacts backfill STOPPED: it wanted to add %d "
                "contacts (limit %d). Nothing was added -- something looks off."
                % (n_add, MAX_ADDS))
        print("STOPPED: %d > %d" % (n_add, MAX_ADDS))
        return 1
    week = tabs[0].replace("Sales Board ", "")
    for r in by["add"]:
        body = person_body(r, week, today)
        cw._retry(lambda: svc.people().createContact(body=body, personFields="names").execute())
        print("  added %s" % r["name"])
        time.sleep(1)
    for r in obcl_add:
        body = person_body(r, r["tab"], today, OBCL_NOTE)
        cw._retry(lambda: svc.people().createContact(body=body, personFields="names").execute())
        print("  added %s (OBCL)" % r["name"])
        time.sleep(1)
    if (lines or by["check"] or by["skip"]) and not args.no_dm:
        _dm_eve("Reception contacts backfill: added %d rep(s) from the Sales Board / OBCL to "
                "reception's phone: %s%s" % (len(lines), ", ".join(lines) or "none", extra))
    print("done: added %d (%d board, %d OBCL)" % (len(lines), len(by["add"]), len(obcl_add)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
