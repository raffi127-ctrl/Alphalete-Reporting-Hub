"""New AT&T owners -> saved contacts, and a DM to Raf on their first sale.

WHY: Raf, #l10-alphalete 2026-10-22: "every time a new owner on AT&T Fiber or
AT&T NDS gets onboarded, I get their phone number saved in my contacts ... I get
a Slack message saying 'Hey, Shaylee Miller got a sale in her codes for the
first time' ... so I can text this owner 'Congratulations'". Eve, 2026-10-24,
split it in two:

  * ANY owner on Kelly's roster / in Nelrose's onboarding mails (the whole AT&T
    program, not just us) -> a contact in alphaletemarketing ONLY.
  * an owner of OUR org (on the Org workbook's "New Owners" tab, gid
    1674280247 — Eve's list) -> also a contact WITH PHONE in raffi127, and a DM
    from Lucy to Raf the day their codes log a first sale. Kelly's roster
    carries the whole program, so "on the roster" never means "ours" — the
    New Owners tab is the filter (Eve 2026-10-24: it was the Org Tree first).
    A row Eve marked Skip does not count.

  Eve, 2026-11-28 — after Raf asked why Kareem Abdul Sultan (under Austin
  Eldredge) and Jaden Prevost (under Chan Park) got no message: "prende el
  aviso para que avise de todos los nuevos owners en la campaña, no solo los
  de nuestra org". So EVERY owner in a Nelrose onboarding mail is watched now
  (ALL_ONBOARDINGS); the New Owners tab still adds the rows that never had a
  mail (Hasan, Algemar, Vincent).

WHERE THE DATA COMES FROM (both land in raffi127, read over IMAP like
fiber_owners_distro):
  Nelrose Lizada (nlizada@thesmartcircle.com), one mail per new owner:
      "AT&T NDS | Important Campaign Info (ICD Owner: X, ICD Company: Y)"
      -> name, company, campaign; the owner is the FIRST To address (the rest
      are their upline). NO phone in it.
  Nelrose's weekly "RES ATT Participants <dates>" (Fiber), one mail a week:
      a table ICD OWNER | ICD COMPANY | EMAIL | NUMBER -> name, email AND phone.
  Kelly Pavone's Friday "AT&T ICD Owner Roster" xlsx, every tab
      -> name, email, PHONE. So a phone can lag the onboarding by up to a week:
      the contact is saved without it and the phone is filled in the run after
      the roster that has it.

FIRST SALE = the first order under the owner's name in the order log:
  Fiber: ATT Tracker 2.1 - D2D > ORDERLOG > ALLREPS ('Owner Name')
  NDS:   NDS-SNRES-ATT-OOFWorkbook > ORDERLOG ('Owner & Office')
Only owners WATCHED from onboarding are judged, so "first" is honest: someone
picked up at setup who already has orders is marked as selling, never DM'd.

State: output/new_owner_contacts/state.json (one Lucy runs this).

  python -m automations.new_owner_contacts.run --dry-run   # read all, write nothing
  python -m automations.new_owner_contacts.run --apply     # the scheduled pass
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import email
import email.utils
import imaplib
import io
import json
import platform
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

REPO_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = REPO_ROOT / "output" / "new_owner_contacts"
STATE_PATH = OUT_DIR / "state.json"

RAF_USER_ID = "U045Z8N0ZQC"           # Rafael Hidalgo
MARKETING_ACCOUNT = "alphaletemarketing@gmail.com"
RAF_ACCOUNT = "raffi127@gmail.com"

ONBOARD_SENDER = "nlizada@thesmartcircle.com"
ONBOARD_SUBJECT = "Important Campaign Info"
# Fiber has no per-owner mail: Nelrose sends ONE weekly "RES ATT Participants
# <dates>" to alphaletereporting + raffi127 + Maud, a table of that week's
# onboardings WITH phone (Eve 2026-10-24).
WEEKLY_SUBJECT = "Participants"
LOOKBACK_DAYS = 45      # how far back to read onboarding mails each pass
ORG_RECHECK_DAYS = 30   # an onboarding not on New Owners is re-checked this long (Eve may add the row late)
SALES_WINDOW_DAYS = 14  # order-log window read for first sales
# Eve 2026-11-28: every onboarding is watched, not only New Owners rows.
ALL_ONBOARDINGS = True
# An owner picked up AFTER they started selling (the day ALL_ONBOARDINGS went
# on, or a mail read late) is still news if the first sale is this recent;
# older than this = they were already selling, recorded with no DM.
FRESH_DAYS = 7
EVE_USER_ID = "U088E2KJEV8"           # --preview-shot goes to Eve, never Raf
# Eve 2026-12-04, after asking "did Raf get Hasan's and Jaden's?": "quiero que
# ese aviso me llegue a mi tambien, pero aparte, y que si falla me alerte".
#   * every first-sale DM to Raf -> the same DM to Eve, in her OWN DM with Lucy
#     (not a group with Raf). DMs to Raf from before this date are not re-sent.
#   * anything that stops Raf's DM -> a warning DM to Eve: the DM failing, the
#     pass crashing, an owner selling for the first time who was never watched
#     (Jaden, 11/2026), and the pass not having run by WATCHDOG_BY (--watchdog,
#     run from ANOTHER Lucy, because a stuck Lucy 1 can't report itself).
EVE_COPY_SINCE = "2026-12-04"
# Under Eve's copy when the seller wasn't on the New Owners tab (Eve 2026-12-11).
UNWATCHED_NOTE = ("_Not on the New Owners tab: most likely an owner already "
                  "running another program. If they're brand new, add them "
                  "to the New Owners tab._")
WATCHDOG_BY = "8:30 CT"

# The picture under the DM (Raf 2026-11-24: "can we also have it take a small
# screenshot with a circle of their name?"). It is cut from the morning's
# country tracker in #alphalete-sales - the board Raf reads - so it works from
# Lucy 1 even though the trackers are captured on Lucy 3.
TRACKER_CHANNEL = "C068PH3RFSM"       # #alphalete-sales
TRACKER_BOARDS = {"Fiber": ["att_country", "att_country_internet_only"],
                  "NDS": ["nds"]}
SHOT_ROWS = 4                         # rows kept above and below the owner

_SUBJECT = re.compile(
    r"^\s*(?:\[[^\]]*\]\s*)?(?P<camp>[^|]+?)\s*\|\s*Important Campaign Info\s*"
    r"\(\s*ICD Owner:\s*(?P<owner>[^,]+?)\s*,\s*ICD Company:\s*(?P<co>.+?)\s*\)\s*$",
    re.I)


# --------------------------------------------------------------------------
# parsing (pure — tested)
# --------------------------------------------------------------------------

def norm_name(s: str) -> str:
    return " ".join(re.sub(r"[^a-z ]", " ", (s or "").lower()).split())


def parse_subject(subject: str) -> Optional[Dict[str, str]]:
    """Nelrose's onboarding subject -> {campaign, program, owner, company}.
    Replies/forwards are not onboardings (the original already counted)."""
    s = (subject or "").strip()
    if re.match(r"^(re|fw|fwd)\s*:", s, re.I):
        return None
    m = _SUBJECT.match(s)
    if not m:
        return None
    camp = " ".join(m.group("camp").split())
    return {"campaign": camp,
            "program": "NDS" if re.search(r"\bNDS\b", camp, re.I) else "Fiber",
            "owner": " ".join(m.group("owner").split()),
            "company": " ".join(m.group("co").split())}


class _Tables(HTMLParser):
    """Every <table> in an HTML mail as rows of cell text."""
    def __init__(self):
        super().__init__()
        self.tables: List[List[List[str]]] = []
        self._cell: Optional[List[str]] = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.tables.append([])
        elif tag == "tr" and self.tables:
            self.tables[-1].append([])
        elif tag in ("td", "th"):
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            if self.tables and self.tables[-1]:
                self.tables[-1][-1].append(" ".join("".join(self._cell).split()))
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data.replace("\xa0", " "))


def parse_participants(html: str) -> List[Dict[str, str]]:
    """The weekly 'RES ATT Participants' table -> [{owner, company, email,
    phone}]. Columns found by header label (ICD OWNER / ICD COMPANY / EMAIL /
    NUMBER), never by position."""
    p = _Tables()
    p.feed(html or "")
    out = []
    for rows in p.tables:
        hdr_i = next((i for i, r in enumerate(rows)
                      if any(c.strip().upper() == "ICD OWNER" for c in r)), None)
        if hdr_i is None:
            continue
        col = {c.strip().upper(): j for j, c in enumerate(rows[hdr_i])}

        def g(r, label):
            j = col.get(label)
            return r[j].strip() if j is not None and j < len(r) else ""
        for r in rows[hdr_i + 1:]:
            owner = " ".join(g(r, "ICD OWNER").split())
            if not owner:
                continue
            out.append({"owner": owner, "company": g(r, "ICD COMPANY"),
                        "email": g(r, "EMAIL").lower(),
                        "phone": clean_phone(g(r, "NUMBER"))})
    return out


def clean_phone(raw) -> str:
    """Roster phone cell -> '(555) 123-4567' when it is a plain US number,
    else the cell as typed. openpyxl hands a numeric cell back as '5551234567.0'."""
    s = str(raw or "").strip()
    if re.fullmatch(r"\d+\.0", s):
        s = s[:-2]
    digits = re.sub(r"\D", "", s)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return s


def split_name(full: str) -> Tuple[str, str]:
    parts = (full or "").split()
    if not parts:
        return "", ""
    return parts[0], " ".join(parts[1:])


def new_owner_names(rows) -> set:
    """Every name on Eve's New Owners tab, normalized — minus her Skip rows."""
    from automations.new_owners.bank import SKIP
    return {norm_name(r.name) for r in rows
            if r.name and r.status.strip().lower() != SKIP.lower()}


def tab_program(campaign: str) -> Optional[str]:
    """New Owners 'Campaign' -> the order log to watch. Only Fiber and NDS have
    one (Raf asked for those two); B2B / Retail JE rows -> None."""
    c = (campaign or "").lower()
    if "nds" in c:
        return "NDS"
    if "fiber" in c:
        return "Fiber"
    return None


def tab_watch_rows(rows) -> List[Tuple[str, str]]:
    """(name, program) for every Fiber/NDS row on the tab, minus Skip. These are
    watched even with NO Nelrose mail — Hasan Salame, Algemar Kennel and Vincent
    Dodson never had one (Eve 2026-10-24)."""
    from automations.new_owners.bank import SKIP
    out = []
    for r in rows:
        prog = tab_program(r.campaign)
        if r.name and prog and r.status.strip().lower() != SKIP.lower():
            out.append((" ".join(r.name.split()), prog))
    return out


def in_org(name: str, tree: set, aliases: Optional[dict] = None) -> bool:
    if norm_name(name) in tree:
        return True
    if aliases:
        from automations.focus_office_att.aliases import alias_to_canonical
        return norm_name(alias_to_canonical(name, aliases)) in tree
    return False


def _rows(text: str) -> List[List[str]]:
    first = text.split("\n", 1)[0]
    delim = "\t" if "\t" in first else ","
    return list(csv.reader(io.StringIO(text), delimiter=delim))


def _decode(raw: bytes) -> str:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _parse_date(s: str) -> Optional[dt.date]:
    s = (s or "").strip().split(" ")[0]
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


ORDER_DATE_HEADERS = ("sp.order date (copy)", "sp.order date", "order date")


def first_orders(text: str, owner_headers=("Owner Name",),
                 owner_prefix: bool = False) -> Dict[str, dt.date]:
    """{normalized owner: earliest order date} from an order-log export.

    Columns by header label. `owner_prefix` is for NDS's 'Owner & Office'
    ('JANE DOE\\n[Tampa, FL]'): the owner is the text before the bracket
    (same cut as opt_nds._norm_owner)."""
    rows = _rows(text)
    if not rows:
        return {}
    head = [" ".join((h or "").lower().split()) for h in rows[0]]
    want = {" ".join(h.lower().split()) for h in owner_headers}
    oi = next((i for i, h in enumerate(head) if h in want), None)
    if oi is None and owner_prefix:
        oi = next((i for i, h in enumerate(head) if h.startswith("owner")), None)
    # The ORDER date, by exact label first. The NDS .csv export lists headers
    # alphabetically, so a bare "contains 'order date'" landed on 'Order date
    # to Install Date Days' (a day count, index 14) ahead of 'sp.Order Date
    # (copy)' (24): '5' never parses, every NDS first sale fell back to TODAY,
    # and a late-watched owner who'd sold for weeks read as fresh news.
    di = next((head.index(w) for w in ORDER_DATE_HEADERS if w in head), None)
    if di is None:
        di = next((i for i, h in enumerate(head)
                   if "order date" in h and "days" not in h), None)
    if oi is None:
        raise ValueError(f"order log has no owner column: {rows[0][:6]}")
    out: Dict[str, dt.date] = {}
    for r in rows[1:]:
        if oi >= len(r):
            continue
        who = (r[oi] or "").strip()
        if owner_prefix:
            who = re.split(r"[\[\n]", who, maxsplit=1)[0]
        key = norm_name(who)
        if not key or key in ("total", "grand total"):
            continue
        d = _parse_date(r[di]) if di is not None and di < len(r) else None
        d = d or dt.date.today()
        if key not in out or d < out[key]:
            out[key] = d
    return out


def first_sale_for(w: dict, firsts: Dict[str, Dict[str, dt.date]],
                   aliases: Optional[dict] = None) -> Tuple[Optional[dt.date], str]:
    """(earliest order, program it was in) across every order log pulled, or
    (None, the owner's mail program). Pure — tested."""
    names = [w["name"]]
    if aliases:
        from automations.focus_office_att.aliases import get_search_candidates
        names += list(get_search_candidates(w["name"], aliases))
    best: Tuple[Optional[dt.date], str] = (None, w.get("program", ""))
    for prog, got in firsts.items():
        for n in names:
            day = got.get(norm_name(n))
            if day is not None and (best[0] is None or day < best[0]):
                best = (day, prog)
    return best


def message(w: dict, sale_day: dt.date) -> str:
    """The DM to Raf. English — it is a Slack post (feedback_slack-channel-posts-in-english)."""
    lines = [f"Hey Raf, *{w['name']}* got a sale in their codes for the first "
             f"time ({w['program']}, {sale_day.month}/{sale_day.day})."]
    if w.get("phone"):
        lines.append(f"Phone: {w['phone']} (saved in your contacts)")
    else:
        lines.append("No phone on Kelly's roster yet.")
    if w.get("company"):
        lines.append(f"Company: {w['company']}")
    return "\n".join(lines)


# --------------------------------------------------------------------------
# sources
# --------------------------------------------------------------------------

def fetch_onboardings(days: int = LOOKBACK_DAYS) -> List[dict]:
    """Nelrose's onboarding mails from the last `days` days, oldest first."""
    from automations.fiber_owners_distro import roster as R
    since = (dt.date.today() - dt.timedelta(days=days)).strftime("%d-%b-%Y")
    M = imaplib.IMAP4_SSL(R.IMAP_HOST)
    M.login(R.ACCOUNT, R._app_password())
    out: List[dict] = []
    try:
        M.select('"[Gmail]/All Mail"', readonly=True)
        _typ, data = M.search(None, f'(FROM "{ONBOARD_SENDER}" '
                                    f'SUBJECT "{ONBOARD_SUBJECT}" SINCE {since})')
        for mid in (data[0] or b"").split():
            _t, md = M.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (SUBJECT TO DATE)])")
            msg = email.message_from_bytes(md[0][1])
            info = parse_subject(R._decode(msg.get("Subject", "")))
            if not info:
                continue
            to = [a for _n, a in email.utils.getaddresses([msg.get("To", "")]) if a]
            info["email"] = (to[0].strip().lower() if to else "")
            try:
                info["date"] = email.utils.parsedate_to_datetime(
                    msg.get("Date")).date().isoformat()
            except Exception:  # noqa: BLE001
                info["date"] = dt.date.today().isoformat()
            out.append(info)
        _typ, data = M.search(None, f'(FROM "{ONBOARD_SENDER}" '
                                    f'SUBJECT "{WEEKLY_SUBJECT}" SINCE {since})')
        for mid in (data[0] or b"").split():
            _t, md = M.fetch(mid, "(BODY.PEEK[])")
            msg = email.message_from_bytes(md[0][1])
            subject = R._decode(msg.get("Subject", ""))
            if re.match(r"^(re|fw|fwd)\s*:", subject.strip(), re.I):
                continue
            html = next((part.get_payload(decode=True).decode(
                            part.get_content_charset() or "utf-8", "replace")
                         for part in msg.walk()
                         if part.get_content_type() == "text/html"), "")
            try:
                day = email.utils.parsedate_to_datetime(msg.get("Date")).date().isoformat()
            except Exception:  # noqa: BLE001
                day = dt.date.today().isoformat()
            nds = bool(re.search(r"\bNDS\b", subject, re.I))
            for row in parse_participants(html):
                out.append({**row, "date": day,
                            "campaign": "AT&T NDS" if nds else "RES ATT",
                            "program": "NDS" if nds else "Fiber"})
    finally:
        M.logout()
    return out


def roster_owners() -> Tuple[List, str]:
    """Every owner on every tab of Kelly's latest roster, + the roster's date."""
    import openpyxl
    from automations.fiber_owners_distro import roster as R
    path, edate = R.fetch_latest_roster(save_dir=OUT_DIR, verbose=False)
    wb = openpyxl.load_workbook(str(path), read_only=True)
    tabs = list(wb.sheetnames)
    wb.close()
    owners = []
    for tab in tabs:
        try:
            owners += R.parse_tab(path, tab)
        except RuntimeError as e:          # a tab with no Email column
            print(f"  roster tab {tab!r} skipped: {e}")
    return owners, edate.date().isoformat()


def read_new_owners() -> list:
    from automations.new_owners import bank as B
    _cmap, rows = B.read(B.open_bank(create=False))
    return rows


def pull_first_orders(programs: set, days: int = SALES_WINDOW_DAYS) -> Dict[str, Dict[str, dt.date]]:
    """{program: {owner: earliest order}} over the last `days` days."""
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    out: Dict[str, Dict[str, dt.date]] = {}
    if "Fiber" in programs:
        from automations.uploaded.order_log import ALLREPS_VIEW_URL_TMPL, CROSSTAB_SHEET
        from automations.shared.tableau_patchright import (
            download_crosstab_patchright, tableau_session)
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        tmp = OUT_DIR / "fiber_orderlog.csv"
        with tableau_session(headless=True, verbose=False) as page:
            download_crosstab_patchright(
                ALLREPS_VIEW_URL_TMPL.format(start=start.isoformat(),
                                             end=end.isoformat()),
                CROSSTAB_SHEET, tmp, verbose=False, page=page)
        out["Fiber"] = first_orders(_decode(tmp.read_bytes()), ("Owner Name",))
    if "NDS" in programs:
        from automations.office_metrics import nds_orderlog
        # fresh: the export is cached per DAY, so the 15:00 pass would re-read
        # the 7:15 file and never see a sale loaded in between.
        p = nds_orderlog.pull(days=days, fresh=True)
        out["NDS"] = first_orders(_decode(p.read_bytes()),
                                  ("Owner & Office", "Owner Name"), owner_prefix=True)
    for prog, m in out.items():
        print(f"  {prog} order log: {len(m)} owners with orders "
              f"({start}..{end})")
        if not m:
            raise ValueError(f"{prog} order log came back empty — not trusting it")
    return out


# --------------------------------------------------------------------------
# contacts
# --------------------------------------------------------------------------

def _contacts_index(svc) -> Dict[str, dict]:
    """canonical email -> {resourceName, etag, phones} for every contact."""
    from automations.fiber_owners_distro.contacts_write import _retry
    from automations.fiber_owners_distro.roster import canonical
    out, token = {}, None
    while True:
        resp = _retry(lambda: svc.people().connections().list(
            resourceName="people/me", pageSize=1000,
            personFields="emailAddresses,phoneNumbers",
            pageToken=token).execute())
        for p in resp.get("connections", []) or []:
            rec = {"resourceName": p.get("resourceName"), "etag": p.get("etag"),
                   "phones": [x.get("value") for x in p.get("phoneNumbers") or []]}
            for e in p.get("emailAddresses") or []:
                v = (e.get("value") or "").strip()
                if v:
                    out.setdefault(canonical(v), rec)
        token = resp.get("nextPageToken")
        if not token:
            return out


def plan_contacts(index: Dict[str, dict], people: List[dict]) -> Tuple[List[dict], List[dict]]:
    """(to create, to give a phone) — pure, tested. A contact that already has
    ANY phone is left alone: someone may have typed a better one by hand."""
    from automations.fiber_owners_distro.roster import canonical
    create, phone = [], []
    seen = set()
    for p in people:
        key = canonical(p["email"])
        if not key or key in seen:
            continue
        seen.add(key)
        rec = index.get(key)
        if rec is None:
            create.append(p)
        elif p.get("phone") and not rec["phones"]:
            phone.append({**p, **rec})
    return create, phone


def upsert_contacts(account: str, people: List[dict], *, apply: bool) -> dict:
    from automations.fiber_owners_distro.contacts_write import _retry, _service
    svc = _service(account)
    create, phone = plan_contacts(_contacts_index(svc), people)
    print(f"  {account}: {len(create)} new contact(s), {len(phone)} get a phone")
    for p in create[:15]:
        print(f"    + {p['name']} <{p['email']}> {p.get('phone') or ''}")
    if len(create) > 15:
        print(f"    ... and {len(create) - 15} more")
    for p in phone[:15]:
        print(f"    ☎ {p['name']} <{p['email']}> {p['phone']}")
    if not apply:
        return {"create": len(create), "phone": len(phone)}
    for i in range(0, len(create), 200):
        batch = []
        for p in create[i:i + 200]:
            given, family = split_name(p["name"])
            person = {"names": [{"givenName": given or p["email"],
                                 "familyName": family}],
                      "emailAddresses": [{"value": p["email"]}]}
            if p.get("company"):
                person["organizations"] = [{"name": p["company"]}]
            if p.get("phone"):
                person["phoneNumbers"] = [{"value": p["phone"], "type": "mobile"}]
            batch.append({"contactPerson": person})
        _retry(lambda: svc.people().batchCreateContacts(
            body={"contacts": batch, "readMask": "names"}).execute())
    for i in range(0, len(phone), 200):
        chunk = phone[i:i + 200]
        body = {"contacts": {p["resourceName"]: {
                    "etag": p["etag"],
                    "phoneNumbers": [{"value": p["phone"], "type": "mobile"}]}
                for p in chunk},
                "updateMask": "phoneNumbers", "readMask": "names"}
        _retry(lambda: svc.people().batchUpdateContacts(body=body).execute())
    return {"create": len(create), "phone": len(phone)}


# --------------------------------------------------------------------------
# state + Slack
# --------------------------------------------------------------------------

def load_state() -> dict:
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — no file = first run
        return {}


def save_state(state: dict) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=1, sort_keys=True),
                          encoding="utf-8")


def circle_crop(png: Path, band, dest: Path, rows: int = SHOT_ROWS) -> Path:
    """A small cut of the board around `band` (top, bot, segs) with a red ring
    drawn round that row. Full board width, `rows` rows above and below."""
    from PIL import Image, ImageDraw
    im = Image.open(png).convert("RGB")
    W, H = im.size
    top, bot, segs = band
    h = max(12, bot - top)
    y0, y1 = max(0, top - rows * h - h), min(H, bot + rows * h + h)
    x0 = min((a for a, _ in segs), default=0)
    x1 = min(W - 1, max((b for _, b in segs), default=W - 1))
    pad = max(16, h)                  # white margin so the ring is never cut
    cut = Image.new("RGB", (x1 - x0 + 1 + 2 * pad, y1 - y0), "white")
    cut.paste(im.crop((x0, y0, x1 + 1, y1)), (pad, 0))
    d = ImageDraw.Draw(cut)
    # A pill, not an ellipse: a row is ~50x wider than tall, and an ellipse
    # that wide pinches in at the ends and runs through the name.
    y_a, y_b = top - y0 - h * 0.45, bot - y0 + h * 0.45
    d.rounded_rectangle([(pad // 3, y_a), (cut.size[0] - pad // 3, y_b)],
                        radius=(y_b - y_a) / 2, outline=(220, 0, 0),
                        width=max(3, h // 5))
    dest.parent.mkdir(parents=True, exist_ok=True)
    cut.save(dest)
    return dest


def _download_png(client, f: dict, dest: Path) -> Optional[Path]:
    import requests
    url = f.get("url_private_download") or f.get("url_private")
    r = requests.get(url, headers={"Authorization": f"Bearer {client.token}"},
                     timeout=60)
    r.raise_for_status()
    if not r.content.startswith(b"\x89PNG"):
        print("   shot: download was not a PNG (token lacks files:read?)")
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(r.content)
    return dest


def tracker_shot(client, name: str, program: str,
                 day: Optional[dt.date] = None) -> Optional[Path]:
    """The circled cut of today's tracker with `name` on it, or None.

    NEVER blocks the DM: no thread yet, no files:read, no API key, name not on
    the board -> None, and the DM goes out as text like before."""
    try:
        from automations.tableau_screenshots import highlight as hl
        from automations.tableau_screenshots import pages as pages_mod
        from automations.tableau_screenshots import slack_post as sp
        day = day or dt.date.today()
        msgs = []
        for ts in sp.find_today_threads(client, TRACKER_CHANNEL, day):
            msgs += sp._image_replies(client, TRACKER_CHANNEL, ts)
        if not msgs:
            print(f"   shot: no tracker thread in #alphalete-sales for {day}")
            return None
        people = {name: hl.spellings(name)}
        folder = OUT_DIR / "shots" / day.isoformat()
        for pid in TRACKER_BOARDS.get(program, []):
            spec = pages_mod.by_id(pid)
            m = spec and next((m for m in reversed(msgs)
                               if sp._reply_matches(m, spec, day)), None)
            if not m:
                continue
            png = _download_png(client, m["files"][0], folder / f"{pid}.png")
            if png is None:
                return None
            bands = hl.locate(png, people).get(name) or []
            if bands:
                dest = folder / f"{norm_name(name).replace(' ', '_')}_{pid}.png"
                return circle_crop(png, bands[0], dest)
            print(f"   shot: {name} not found on {spec['title']}")
        return None
    except Exception as e:  # noqa: BLE001 - the text DM still goes
        print(f"   shot: skipped ({type(e).__name__}: {e})")
        return None


def _lucy_client():
    """Lucy's Slack client, or None from Windows / a non-Lucy token
    (atef_nds_watch)."""
    if platform.system() == "Windows":
        print("! not sending from Windows (token here is a person, not Lucy).")
        return None
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    who = ""
    try:
        who = client.auth_test().get("user", "")
    except Exception:  # noqa: BLE001
        pass
    if who and "lucy" not in who.lower():
        print(f"! this machine posts as {who}, not Lucy - not sending.")
        return None
    return client


def _dm(client, to: str, text: str, shot: Optional[Path]) -> None:
    ch = client.conversations_open(users=to)["channel"]["id"]
    if shot is not None:
        try:
            client.files_upload_v2(channel=ch, file=str(shot),
                                   filename=shot.name, initial_comment=text)
            return
        except Exception as e:  # noqa: BLE001 - fall back to the text
            print(f"   shot: upload failed ({type(e).__name__}: {e}) - text only")
    client.chat_postMessage(channel=ch, text=text)


def send(text: str, *, name: str = "", program: str = "",
         to: str = RAF_USER_ID, eve_copy: bool = False,
         eve_note: str = "") -> Tuple[bool, bool]:
    """DM `to` (Raf) as Lucy, with the circled tracker cut when it can be made.
    eve_copy: the same DM (same picture) to Eve, in her own DM; eve_note is
    added under Eve's copy only.
    -> (sent to `to`, copy sent to Eve). Never raises."""
    try:
        client = _lucy_client()
        if client is None:
            return False, False
        shot = tracker_shot(client, name, program) if name else None
        _dm(client, to, text, shot)
    except Exception as e:  # noqa: BLE001 - the caller warns Eve
        print(f"! DM failed: {type(e).__name__}: {e}")
        return False, False
    if not eve_copy:
        return True, False
    try:
        copy = eve_copy_text(text) + (f"\n{eve_note}" if eve_note else "")
        _dm(client, EVE_USER_ID, copy, shot)
        return True, True
    except Exception as e:  # noqa: BLE001 - retried next pass
        print(f"! copy to Eve failed: {type(e).__name__}: {e}")
        return True, False


def eve_copy_text(text: str) -> str:
    return "Copy - Raf just got this first-sale DM:\n" + text


def alert_eve(text: str) -> bool:
    """A warning DM to Eve (text only). Never raises."""
    try:
        client = _lucy_client()
        if client is None:
            return False
        _dm(client, EVE_USER_ID, ":warning: " + text, None)
        print(f"  warned Eve: {text.splitlines()[0]}")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"! could not warn Eve: {type(e).__name__}: {e}")
        return False


def unwatched_first_sellers(firsts: Dict[str, Dict[str, dt.date]],
                            known: set, watch: Dict[str, dict],
                            aliases: Optional[dict] = None) -> List[Tuple[str, str, dt.date]]:
    """Owners in today's order logs that Lucy has never seen selling AND is not
    watching -> [(name as in the log, program, first order)]. These are the
    ones Raf would never hear about (Jaden Prevost, 11/2026). Pure — tested."""
    covered = set()
    for w in watch.values():
        covered.add(norm_name(w["name"]))
        if aliases:
            from automations.focus_office_att.aliases import get_search_candidates
            covered |= {norm_name(n) for n in get_search_candidates(w["name"], aliases)}
    out: Dict[str, Tuple[str, str, dt.date]] = {}
    for prog, got in firsts.items():
        for n, day in got.items():
            if n in known or n in covered:
                continue
            if n not in out or day < out[n][2]:
                out[n] = (n.title(), prog, day)
    return sorted(out.values(), key=lambda t: (t[2], t[0]))


# --------------------------------------------------------------------------
# the pass
# --------------------------------------------------------------------------

def run(*, apply: bool, skip_sales: bool = False) -> int:
    from automations.fiber_owners_distro.roster import canonical
    today = dt.date.today()
    state = load_state()
    first_run = not state
    watch: Dict[str, dict] = state.setdefault("watch", {})
    pending: Dict[str, dict] = state.setdefault("pending_org", {})

    onboard = fetch_onboardings()
    print(f"onboarding mails (Nelrose, last {LOOKBACK_DAYS}d): {len(onboard)}")
    owners, roster_date = roster_owners()
    print(f"Kelly's roster {roster_date}: {len(owners)} owner rows")
    phones, emails, companies = {}, {}, {}
    for o in owners:
        if o.company:
            companies.setdefault(norm_name(o.name), o.company.strip())
        if o.email:
            emails.setdefault(norm_name(o.name), o.email.strip().lower())
        ph = clean_phone(o.phone)
        if ph:
            phones.setdefault(canonical(o.email), ph)
            phones.setdefault(norm_name(o.name), ph)

    def phone_for(email_: str, name: str, own: str = "") -> str:
        return own or phones.get(canonical(email_)) or phones.get(norm_name(name)) or ""

    # 1) everyone -> alphaletemarketing
    people = [{"name": o.name or o.email, "email": o.email, "company": o.company,
               "phone": clean_phone(o.phone)} for o in owners]
    people += [{"name": ob["owner"], "email": ob["email"], "company": ob["company"],
                "phone": phone_for(ob["email"], ob["owner"], ob.get("phone", ""))}
               for ob in onboard if ob["email"]]
    upsert_contacts(MARKETING_ACCOUNT, people, apply=apply)

    # 2) ours -> watch list (+ raffi127 below)
    tab_rows = read_new_owners()
    tree = new_owner_names(tab_rows)
    try:
        from automations.focus_office_att.aliases import load_aliases
        aliases = load_aliases()
    except Exception as e:  # noqa: BLE001 — the tree alone still works
        print(f"  (aliases unavailable: {e})")
        aliases = None
    print(f"New Owners tab: {len(tree)} names")
    def watched_as(name: str) -> Optional[str]:
        n = norm_name(name)
        return next((k for k, w in watch.items() if norm_name(w["name"]) == n), None)

    for ob in onboard:
        key = canonical(ob["email"]) or norm_name(ob["owner"])
        old = watched_as(ob["owner"])
        if key not in watch and old is not None:
            # Watched off the tab first; the mail brings the email -> re-key.
            watch[key] = watch.pop(old)
            watch[key]["email"] = watch[key].get("email") or ob["email"]
            watch[key]["company"] = watch[key].get("company") or ob["company"]
        if key in watch:
            watch[key]["phone"] = watch[key].get("phone") or phone_for(ob["email"], ob["owner"], ob.get("phone", ""))
            continue
        if ALL_ONBOARDINGS or in_org(ob["owner"], tree, aliases):
            # 'late' = the mail is older than the normal sales window, so the
            # owner may have sold before this pass ever saw them: judged
            # against the whole look-back, DM'd only if the first sale is fresh.
            # A key in `pending` was seen before as 'not ours' -> also late.
            late = (key in pending or
                    (today - dt.date.fromisoformat(ob["date"])).days > SALES_WINDOW_DAYS)
            watch[key] = {"name": ob["owner"], "email": ob["email"],
                          "company": ob["company"], "program": ob["program"],
                          "onboarded": ob["date"], "added": today.isoformat(),
                          "phone": phone_for(ob["email"], ob["owner"], ob.get("phone", "")),
                          "seeded": first_run, "late": late and not first_run}
            pending.pop(key, None)
            print(f"  watching {ob['owner']} ({ob['program']}, onboarded {ob['date']})")
        else:
            age = (today - dt.date.fromisoformat(ob["date"])).days
            if age <= ORG_RECHECK_DAYS:
                pending[key] = {"name": ob["owner"], "date": ob["date"]}
            else:
                pending.pop(key, None)
    # Every Fiber/NDS row on the tab is watched too, mail or no mail. Always
    # seeded: an owner already selling when the watch starts (Algemar was
    # active in September) must not read as a 'first' sale.
    for name, prog in tab_watch_rows(tab_rows):
        if watched_as(name) is not None:
            continue
        email_ = emails.get(norm_name(name), "")
        key = canonical(email_) if email_ else "name:" + norm_name(name)
        if key in watch:
            continue
        watch[key] = {"name": name, "email": email_, "company": "",
                      "program": prog, "onboarded": "", "added": today.isoformat(),
                      "phone": phone_for(email_, name), "seeded": True}
        print(f"  watching {name} ({prog}, from the New Owners tab)")
    if pending:
        print(f"  not ours (not on New Owners): "
              f"{', '.join(sorted(v['name'] for v in pending.values()))}")

    open_watch = {k: w for k, w in watch.items() if not w.get("first_sale")}
    raf_people = [{"name": w["name"], "email": w["email"], "company": w["company"],
                   "phone": w.get("phone", "")} for w in watch.values() if w.get("email")]
    if raf_people:
        upsert_contacts(RAF_ACCOUNT, raf_people, apply=apply)

    # 3) first sales -> DM Raf (+ the same DM to Eve)
    rc = 0
    # Every owner ever seen in an order log. Seeded from the whole look-back on
    # the first pass that has none, so only someone NEW to the logs is news.
    known_list = state.get("sellers")
    known = set(known_list or [])
    if not skip_sales:
        # A seeded owner is judged against the whole look-back, so an order
        # from before the watch existed can't later read as a 'first' sale.
        seeding = (known_list is None or
                   any(w.get("seeded") or w.get("late") for w in open_watch.values()))
        # BOTH order logs, always: Nelrose's subject says "AT&T NDS" on owners
        # whose body says RES-ATT and who sell fiber (Kareem Abdul Sultan,
        # Jaden Prevost, 11/2026), so the mail's program can't pick the log.
        firsts = pull_first_orders({"Fiber", "NDS"},
                                   days=LOOKBACK_DAYS if seeding else SALES_WINDOW_DAYS)
        for key, w in sorted(open_watch.items()):
            day, prog = first_sale_for(w, firsts, aliases)
            if day is None:
                print(f"  {w['name']}: no sale yet")
                continue
            w["first_sale"] = day.isoformat()
            w["program"] = prog
            if w.get("seeded"):
                w["dm"] = "skipped: already selling when the watch started"
                print(f"  {w['name']}: already selling at setup ({day}) - no DM")
                continue
            if w.get("late") and (today - day).days > FRESH_DAYS:
                w["dm"] = f"skipped: first sale {day} was before Lucy watched them"
                print(f"  {w['name']}: first sale {day}, older than "
                      f"{FRESH_DAYS}d when first watched - no DM")
                continue
            text = message(w, day)
            if not apply:
                print(f"\n--- would DM Raf (+ copy to Eve) ---\n{text}\n")
                continue
            to_raf, to_eve = send(text, name=w["name"], program=w["program"],
                                  eve_copy=True)
            if to_raf:
                w["dm"] = today.isoformat()
                print(f"  DM'd Raf: {w['name']} first sale {day}")
                if to_eve:
                    w["dm_eve"] = today.isoformat()
                    print(f"  copied Eve: {w['name']}")
            else:
                w.pop("first_sale", None)     # retry next pass
                rc = 1
                alert_eve(f"Lucy could NOT send Raf the first-sale DM for "
                          f"*{w['name']}* ({prog}, first sale {day.month}/{day.day}). "
                          f"She tries again on the next pass (daily 7:15 and 15:00 CT). "
                          f"Lucy 1 log: new_owner_contacts.")
        for w in open_watch.values():         # judged once: from now on a sale is news
            if not w.get("first_sale"):
                w["seeded"] = False
                w["late"] = False

        # Owners selling for the first time whom nobody was watching: no
        # onboarding mail in the look-back and not on the New Owners tab.
        # Usually an owner who already ran another program (Box, ...) and just
        # made their first Fiber/NDS sale - Raf wants that DM too (Eve
        # 2026-12-11: Ryan McSpadden + Dayton Dubs). Eve's copy says they
        # weren't on the tab, in case one is a brand-new owner. A sale older
        # than FRESH_DAYS is stale news: Eve gets the old warning, Raf nothing.
        if known_list is None:
            print(f"  sellers seeded: {sum(len(g) for g in firsts.values())} "
                  f"owner(s) in the order logs - no warnings this pass")
            for got in firsts.values():
                known |= set(got)
        else:
            unsaid = set()                    # warning didn't go -> retry next pass
            for name, prog, day in unwatched_first_sellers(firsts, known, watch, aliases):
                if (today - day).days <= FRESH_DAYS:
                    w = {"name": name, "program": prog,
                         "phone": phones.get(norm_name(name), ""),
                         "company": companies.get(norm_name(name), "")}
                    text = message(w, day)
                    if not apply:
                        print(f"\n--- would DM Raf (+ copy to Eve) ---\n{text}\n")
                        continue
                    to_raf, to_eve = send(text, name=name, program=prog,
                                          eve_copy=True, eve_note=UNWATCHED_NOTE)
                    if to_raf:
                        print(f"  DM'd Raf: {name} first {prog} sale {day} (unwatched)")
                        if not to_eve:
                            alert_eve(f"{eve_copy_text(text)}\n{UNWATCHED_NOTE}")
                        continue
                    alert_eve(f"Lucy could NOT send Raf the first-sale DM for "
                              f"*{name}* ({prog}, first sale {day.month}/{day.day}). "
                              f"She tries again on the next pass.")
                    unsaid.add(norm_name(name))         # retried next pass
                    rc = 1
                    continue
                text = (f"*{name}* shows up in the {prog} order log for the first "
                        f"time ({day.month}/{day.day}), but Lucy wasn't watching "
                        f"them, so Raf got NO first-sale DM. No onboarding mail "
                        f"from Nelrose and not on the New Owners tab. If they're "
                        f"a new owner, add them to the New Owners tab or tell "
                        f"Claude.")
                if not apply:
                    print(f"\n--- would warn Eve ---\n{text}\n")
                    continue
                if not alert_eve(text):
                    unsaid.add(norm_name(name))
                    rc = 1
            for got in firsts.values():
                known |= set(got) - unsaid
        state["sellers"] = sorted(known)
    if not open_watch:
        print("nobody waiting on a first sale")

    # A copy to Eve that failed on the pass that DM'd Raf goes out now.
    if apply:
        for w in watch.values():
            d = w.get("dm", "")
            if (re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) and d >= EVE_COPY_SINCE
                    and not w.get("dm_eve") and w.get("first_sale")):
                text = message(w, dt.date.fromisoformat(w["first_sale"]))
                if alert_eve(f"Late copy - Raf got this first-sale DM on {d}:\n{text}"):
                    w["dm_eve"] = today.isoformat()

    if apply:
        save_state(state)
    return rc


def watchdog() -> int:
    """Run from ANOTHER Lucy at WATCHDOG_BY: if the first-sale pass hasn't
    finished clean today (Hub Activity, any machine), warn Eve. A stuck Lucy 1
    (12/1: recruiting-day-texts held it from 7:16) can't say so itself."""
    from automations.day_orchestrator import hub_publish
    if hub_publish.ran_ok_today("new_owner_contacts"):
        print("first-sale pass ran clean today - nothing to say")
        return 0
    ok = alert_eve(f"The first-sale check (new owner -> DM to Raf) has NOT run "
                   f"clean today, and it's past {WATCHDOG_BY}. Until it does, Raf "
                   f"gets no first-sale DMs. It lives on Lucy 1 "
                   f"(`lucy rerun new_owner_contacts`).")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true",
                    help="write contacts, DM Raf, save state (the scheduled pass)")
    ap.add_argument("--dry-run", action="store_true",
                    help="read everything, print what would happen, write nothing")
    ap.add_argument("--skip-sales", action="store_true",
                    help="contacts only — don't pull the order logs")
    ap.add_argument("--preview-shot", nargs=2, metavar=("NAME", "PROGRAM"),
                    help='DM Eve (not Raf) the circled tracker cut for NAME '
                         '(PROGRAM Fiber or NDS), e.g. --preview-shot "Hasan Salame" Fiber')
    ap.add_argument("--resend", metavar="NAME",
                    help="DM Raf again (with the tracker picture) for an owner "
                         "whose first sale was already found, e.g. "
                         '--resend "Hasan Salame". Runs nothing else.')
    ap.add_argument("--watchdog", action="store_true",
                    help=f"(another Lucy, {WATCHDOG_BY}) warn Eve if today's "
                         f"pass hasn't run clean. Runs nothing else.")
    a = ap.parse_args(argv)
    if a.watchdog:
        return watchdog()
    if a.resend:
        w = next((w for w in load_state().get("watch", {}).values()
                  if norm_name(w["name"]) == norm_name(a.resend)
                  and w.get("first_sale")), None)
        if w is None:
            print(f"! {a.resend}: no first sale on file - nothing to resend")
            return 1
        text = message(w, dt.date.fromisoformat(w["first_sale"]))
        ok, _ = send(text, name=w["name"], program=w["program"])
        return 0 if ok else 1
    if a.preview_shot:
        name, prog = a.preview_shot
        ok, _ = send(f"PREVIEW (goes to Raf like this): *{name}* first sale ({prog})",
                     name=name, program=prog, to=EVE_USER_ID)
        return 0 if ok else 1
    apply = a.apply and not a.dry_run
    try:
        return run(apply=apply, skip_sales=a.skip_sales)
    except Exception as e:  # noqa: BLE001 - Eve hears it, then it still fails
        if apply:
            alert_eve(f"The first-sale check crashed on Lucy 1, so Raf's "
                      f"first-sale DMs did NOT go out this pass.\n"
                      f"`{type(e).__name__}: {str(e)[:200]}`\n"
                      f"It tries again on the next pass (daily 7:15 and 15:00 CT).")
        raise


if __name__ == "__main__":
    sys.exit(main())
