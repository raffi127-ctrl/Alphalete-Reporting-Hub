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
            row.update(status="skip", why="no phone or email in OwnerVille")
        elif any(kk in contact_names for kk in [k] + b["keys"]):
            other = next(contact_names[kk] for kk in [k] + b["keys"] if kk in contact_names)
            row.update(status="check",
                       why="a card named %s exists with another number" % other)
        else:
            row.update(status="add", why="")
        rows.append(row)
    return rows


def person_body(row: dict, week: str, today: dt.date) -> dict:
    body = {"names": [{"givenName": row["first"], "familyName": row["last"]}],
            "biographies": [{"value": "%s, %s" % (NOTE % week, today.strftime("%m/%d/%Y")),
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
                names.setdefault(name_key(nm), nm)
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

    lines = ["%s (%s)" % (r["name"], r["phone"] or r["email"]) for r in by["add"]]
    extra = ""
    if by["check"] or by["skip"]:
        extra = "\nCheck by hand: " + "; ".join(
            "%s -- %s" % (r["name"], r["why"]) for r in by["check"] + by["skip"])

    if args.dry_run:
        if not args.no_dm:
            _dm_eve("Reception contacts backfill (TEST, nothing added): %d rep(s) on the "
                    "Sales Board are missing from reception's phone: %s%s"
                    % (len(lines), ", ".join(lines) or "none", extra))
        print("DRY RUN -- nothing added")
        return 0
    if len(by["add"]) > MAX_ADDS:
        _dm_eve(":warning: Reception contacts backfill STOPPED: it wanted to add %d "
                "contacts (limit %d). Nothing was added -- something looks off."
                % (len(by["add"]), MAX_ADDS))
        print("STOPPED: %d > %d" % (len(by["add"]), MAX_ADDS))
        return 1
    week = tabs[0].replace("Sales Board ", "")
    for r in by["add"]:
        body = person_body(r, week, today)
        cw._retry(lambda: svc.people().createContact(body=body, personFields="names").execute())
        print("  added %s" % r["name"])
        time.sleep(1)
    if (by["add"] or by["check"] or by["skip"]) and not args.no_dm:
        _dm_eve("Reception contacts backfill: added %d rep(s) from the Sales Board to "
                "reception's phone: %s%s" % (len(lines), ", ".join(lines) or "none", extra))
    print("done: added %d" % len(by["add"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
