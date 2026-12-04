"""Hand an office Mac the SaraPlus code it is waiting for. Runs on Lucy 1.

WHY (Eve/Megan, 2026-10-29). Four SaraPlus accounts -- Eveliz, Luke, Rashad,
Tre -- are asked for an emailed code on EVERY fresh login, and SaraPlus ends
the session every 2-4 days whatever the keep-alive does. Each time the office
went dark until a person found the email and typed the code, and everybody got
a DM in the meantime. The code is the only thing missing, and it is sitting in
an inbox.

HOW, in three hops, none of them new:

  1. The office Mac hits the code screen, presses Get Code, and files a
     `probe-code-request` row on ICD Faults (the one road home it already
     has; probes are never posted). The summary carries the instant it asked.
  2. HERE, once a minute inside the poster: for each open request, ONE look
     in the reporting inbox for a SaraPlus code mailed to that office's own
     address after that instant. The owner forwards those mails to us -- the
     same forward Carlos has had since 2026-09-03 (rc_contact_sync). Found ->
     written to 'Code Answers'. Not yet -> left for the next tick. Never a
     wait inside the poster.
  3. The Mac asks the relay for its answer (relay `code_poll`, keyed like
     every other call) and types it in.

WHICH CODE IS WHOSE. One inbox, several offices, so a code is matched on the
address SaraPlus sent it TO (the forward keeps the original headers) and on
time. That address is a row on 'SaraPlus Code Mail', filled in by us when the
owner sets the forward up -- NOT in the repo, which is public. An office with
no row is answered "none" at once, so its Mac stops waiting and falls back to
the DM it always got.

THE GMAIL CONFIRMATION IS OURS TO CLICK, AND WE CLICK IT (Eve 2026-11-02).
Gmail will not forward until the receiving inbox accepts, and that step waited
on Megan or Eve. confirm_forwards accepts it, only for an address an office
filed on MAIL_TAB. check_forward_scope tells us if an address starts sending
more than SaraPlus's codes: the owner's filter is supposed to be the only
forward, and alphaletegp's whole-inbox forward shows how that one goes.

COST. Nothing at all while no Mac is asking -- one read of a tab the poster
already reads. While one is asking, one IMAP search a minute, for at most
REQUEST_MAX_MIN minutes.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import email
import imaplib
import re
from pathlib import Path
from email.header import decode_header, make_header
from typing import Dict, Iterable, List, Optional, Tuple

REQUEST_STAGE = "probe-code-request"
SUMMARY_PREFIX = "SaraPlus code request "

CODES_TAB = "Code Answers"
CODES_HEADER = ["Office", "Requested At", "Code", "Written At", "Taken At", "Status"]
MAIL_TAB = "SaraPlus Code Mail"
MAIL_HEADER = ["Office", "Forwards From", "Added", "Note"]

# How long a request is worth answering. The Mac waits CODE_WAIT_MIN (9) for
# its answer; a code found after that is typed into nothing.
REQUEST_MAX_MIN = 12

STATUS_READY = "ready"
STATUS_NONE = "none"

# Setup's half (code_forward): the address SaraPlus mails this office's codes
# to, typed by the owner on the Zoom. Moved from ICD Faults onto MAIL_TAB here.
FORWARD_STAGE = "probe-code-forward"
FORWARD_PREFIX = "SaraPlus codes go to "


# STERLING TOO (Megan 2026-11-03). The office admin page's background checks
# are sent from the office's own computer, signed in to the office's Sterling
# account, and Sterling emails a code on every login -- the same problem
# SaraPlus had, so the same three hops. Read off the real mail 2026-11-03:
# noreply@us.fadv.co, subject "Authentication Request", body "Your
# authentication code is 966828." That sender also mails every candidate's
# RESULT, so the owner's filter forwards the code mails ONLY (subject), never
# the results -- and the scope check below counts results as "too wide".
SARAPLUS = "saraplus"
STERLING = "sterling"
# STERLING RESULTS (Megan 2026-11-08): each ICD forwards Sterling's background-
# check RESULT mails -- never their codes -- to a separate inbox Lucy 1 reads,
# lucysterlingreports@gmail.com, so applicants' outcomes never sit in the
# reporting inbox. Same forward road as the codes: the address goes home,
# lands on its own tab, and Lucy 1 confirms Gmail's forward -- in THAT inbox.
STERLING_RESULTS = "sterling_results"
RESULTS_INBOX = "lucysterlingreports@gmail.com"
RESULTS_APP_PW = Path.home() / ".config" / "recruiting-report" / "gmail-app-password-lucysterling"
RESULTS_FORWARD_STATE = "results-forward-confirmed"
SERVICES = {
    SARAPLUS: {"prefix": SUMMARY_PREFIX, "tab": MAIL_TAB, "name": "SaraPlus",
               # EITHER HOP (Khalil 2026-12-04): SaraPlus mails the owner's own
               # Gmail, which passed it to the box he set up the forward on, which
               # passed it to us. "to:" is only the first box, so a two-step chain
               # never matched and three codes in a row expired unanswered.
               "query": "from:security.info@saraplus.com {to:%s deliveredto:%s} newer_than:1d"},
    STERLING: {"prefix": "Sterling code request ", "tab": "Sterling Code Mail",
               "name": "Sterling",
               "query": "from:noreply@us.fadv.co subject:authentication to:%s newer_than:1d"},
    # Never asked for a code: the prefix is only here so nothing else claims it.
    STERLING_RESULTS: {"prefix": "Sterling results request ", "tab": "Sterling Results Mail",
                       "name": "Sterling results", "inbox": RESULTS_INBOX,
                       "query": "from:noreply@us.fadv.co to:%s newer_than:1d"},
}
STERLING_MAIL_TAB = SERVICES[STERLING]["tab"]


def summary_for(since: dt.datetime, service: str = SARAPLUS) -> str:
    """The fault summary a request is filed under. The instant rides in it
    because the relay folds same-summary rows into one -- two requests must
    never share a row."""
    return SERVICES[service]["prefix"] + since.isoformat(timespec="seconds")


def service_of(summary: str) -> str:
    """Which service a request summary is for ('' if neither)."""
    s = (summary or "").strip()
    for svc, cfg in SERVICES.items():
        if s.startswith(cfg["prefix"]):
            return svc
    return ""


def since_of(summary: str) -> Optional[dt.datetime]:
    """The instant a request was made, back out of its summary."""
    s = (summary or "").strip()
    svc = service_of(s)
    if not svc:
        return None
    prefix = SERVICES[svc]["prefix"]
    word = s[len(prefix):].split()[0] if s[len(prefix):].strip() else ""
    try:
        when = dt.datetime.fromisoformat(word)
    except ValueError:
        return None
    return when if when.tzinfo else when.astimezone()


# Sterling's setup step (sterling_forward) sends its address home the same
# way, under its own prefix, so it lands on the Sterling tab.
STERLING_FORWARD_PREFIX = "Sterling codes go to "
STERLING_RESULTS_PREFIX = "Sterling results go to "
_FORWARD_PREFIXES = {SARAPLUS: FORWARD_PREFIX, STERLING: STERLING_FORWARD_PREFIX,
                     STERLING_RESULTS: STERLING_RESULTS_PREFIX}


def forward_summary(address: str, service: str = SARAPLUS) -> str:
    return _FORWARD_PREFIXES[service] + address.strip()


def forward_service_of(summary: str) -> str:
    s = (summary or "").strip()
    for svc, prefix in _FORWARD_PREFIXES.items():
        if s.startswith(prefix):
            return svc
    return ""


def address_of(summary: str) -> str:
    s = (summary or "").strip()
    svc = forward_service_of(s)
    if not svc:
        return ""
    word = s[len(_FORWARD_PREFIXES[svc]):].strip().split()
    return word[0] if word and "@" in word[0] else ""


def query_for(address: str, service: str = SARAPLUS) -> str:
    """Gmail search for one service's codes mailed to ONE office's address."""
    return SERVICES[service]["query"].replace("%s", address.strip())


def _tab(book, title: str, header: List[str]):
    try:
        return book.worksheet(title)
    except Exception:  # noqa: BLE001 -- first use: make it, headed
        sh = book.add_worksheet(title=title, rows=200, cols=len(header))
        sh.update("A1", [header])
        return sh


def forwarding_addresses(book, service: str = SARAPLUS) -> Dict[str, str]:
    """office -> the address that service mails its codes to."""
    try:
        rows = book.worksheet(SERVICES[service]["tab"]).get_all_values()
    except Exception:  # noqa: BLE001 -- no tab yet: nobody is set up
        return {}
    out = {}
    for r in rows[1:]:
        if len(r) >= 2 and r[0].strip() and "@" in r[1]:
            out[r[0].strip().lower()] = r[1].strip()
    return out


def _newest_code(since: dt.datetime, query: str, service: str = SARAPLUS):
    """One look for the code. Imported late: only Lucy 1 has it.

    STERLING looks in the Sterling inbox FIRST (Megan 2026-11-09: one forward,
    everything from Sterling -> lucysterlingreports@), then the reporting inbox
    -- where offices set up before that (Raf) still send their codes."""
    from automations.rc_contact_sync import verify_code as VC
    if service == STERLING and RESULTS_APP_PW.exists():
        try:
            hit = _sterling_inbox_code(since, query)
        except Exception:  # noqa: BLE001 -- that inbox down: the reporting one still counts
            hit = None
        if hit:
            return hit
    return VC._newest_code(since, query)


def _forwarded_by(query: str) -> str:
    """The office address out of a Sterling code query ('... to:<addr> ...')."""
    m = re.search(r"\bto:(\S+)", query or "")
    return m.group(1).strip().lower() if m else ""


def _sterling_inbox_code(since: dt.datetime, query: str):
    """The newest Sterling code in the Sterling inbox that THIS office's Gmail
    forwarded (X-Forwarded-For), mailed after `since`.

    NOT BY "To:" (Cody, 2026-11-09): Sterling addresses the code to the email on
    the Sterling login (codycannon1993@), that Gmail passes it on, and the
    office's own Gmail (aeonreception9@) forwards it to us. Only the forwarder
    is ours to match on -- and matching it keeps two offices' codes apart."""
    from email.utils import parsedate_to_datetime
    from automations.rc_contact_sync import verify_code as VC
    who = _forwarded_by(query)
    M = _imap(results=True)
    try:
        ids = _search(M, "from:noreply@us.fadv.co subject:authentication newer_than:1d")
        for uid in reversed(ids):                         # newest first
            typ, data = M.fetch(uid, "(BODY.PEEK[])")
            if typ != "OK" or not data or not data[0]:
                continue
            msg = email.message_from_bytes(data[0][1])
            # Either hop counts (Megan 2026-11-09: most ICDs will run a
            # reception inbox): the Gmail that forwarded it to us, or the
            # Sterling-login email it was first sent to.
            if who and who not in ((msg.get("X-Forwarded-For") or "") + " " + (msg.get("To") or "")).lower():
                continue
            try:
                when = parsedate_to_datetime(msg.get("Date"))
            except Exception:  # noqa: BLE001
                continue
            if when is None:
                continue
            if when.tzinfo is None:
                when = when.astimezone()
            if when < since:
                return None
            code = VC.extract_code(VC._body_text(msg))
            if code:
                return code, when
        return None
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass


def _forwarding_seen(address: str) -> bool:
    """Has any Sterling mail already come through THIS address's forward into
    the Sterling inbox? Proof the forward works, however it was confirmed."""
    M = _imap(results=True)
    try:
        for uid in _search(M, "from:noreply@us.fadv.co newer_than:30d"):
            typ, data = M.fetch(uid, "(BODY.PEEK[HEADER.FIELDS (X-FORWARDED-FOR TO)])")
            if typ == "OK" and data and data[0] and address.lower() in data[0][1].decode("utf-8", "replace").lower():
                return True
        return False
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass


def answer_requests(book=None, *, send: bool = False,
                    now: Optional[dt.datetime] = None, newest_code=None,
                    log=print) -> List[Dict]:
    """Answer every open code request that can be answered. Never raises.

    Returns what was decided, one dict per request looked at.
    """
    from automations.icd_alerts import post as P

    newest_code = newest_code or _newest_code
    now = now or dt.datetime.now().astimezone()
    try:
        if book is None:
            from automations.recruiting_report.fill import open_by_key
            book = open_by_key(P.RELAY_SPREADSHEET_ID)
        faults = [f for f in P.open_faults(now.date(), book=book)
                  if f["stage"] == REQUEST_STAGE]
    except Exception as e:  # noqa: BLE001 -- never cost the poster its tick
        log("code requests: could not read faults: %s" % type(e).__name__)
        return []
    if not faults:
        return []

    addresses = {svc: forwarding_addresses(book, svc) for svc in SERVICES}
    done = []
    try:
        codes = _tab(book, CODES_TAB, CODES_HEADER) if send else None
        faults_tab = book.worksheet(P.FAULTS_TAB) if send else None
    except Exception as e:  # noqa: BLE001
        log("code requests: could not open the tabs: %s" % type(e).__name__)
        return []
    stamp = now.isoformat(timespec="seconds")

    def _close(f, why):
        if send:
            try:
                faults_tab.update_cell(f["rownum"], P.F_POSTED + 1, "%s %s" % (stamp, why))
            except Exception as e:  # noqa: BLE001
                log("code requests: could not mark row %d: %s" % (f["rownum"], type(e).__name__))

    def _answer(office, since, code, status):
        if send:
            codes.append_row([office, since.isoformat(timespec="seconds"), code,
                              stamp, "", status], value_input_option="RAW")

    for f in faults:
        office = f["office"]
        since = since_of(f["summary"])
        if since is None:
            _close(f, "unreadable request")
            done.append({"office": office, "status": "unreadable"})
            continue
        if now - since > dt.timedelta(minutes=REQUEST_MAX_MIN):
            log("CODE   %-10s request from %s expired unanswered"
                % (office, since.strftime("%H:%M")))
            _close(f, "expired")
            done.append({"office": office, "status": "expired"})
            continue
        service = service_of(f["summary"])
        address = addresses.get(service, {}).get(office)
        # Most owners get Sterling's codes at the same personal address as
        # SaraPlus's, so an office with no Sterling row is looked up there.
        if not address and service == STERLING:
            address = addresses.get(SARAPLUS, {}).get(office)
        if not address:
            log("CODE   %-10s asked for a %s code; no forward set up -> none"
                % (office, SERVICES[service]["name"]))
            try:
                _answer(office, since, "", STATUS_NONE)
            except Exception as e:  # noqa: BLE001
                log("code requests: could not answer %s: %s" % (office, type(e).__name__))
                continue
            _close(f, "no forward")
            done.append({"office": office, "status": STATUS_NONE})
            continue
        try:
            hit = (_newest_code(since, query_for(address, service), service)
                   if newest_code is _newest_code
                   else newest_code(since, query_for(address, service)))
        except Exception as e:  # noqa: BLE001 -- inbox down: try again next tick
            log("CODE   %-10s inbox not readable: %s" % (office, type(e).__name__))
            done.append({"office": office, "status": "inbox-error"})
            continue
        if not hit:
            log("CODE   %-10s waiting for the code mail (asked %s)"
                % (office, since.strftime("%H:%M:%S")))
            done.append({"office": office, "status": "waiting"})
            continue
        code, when = hit
        log("CODE   %-10s code mailed %s handed over" % (office, when.strftime("%H:%M:%S")))
        try:
            _answer(office, since, code, STATUS_READY)
        except Exception as e:  # noqa: BLE001
            log("code requests: could not write %s's code: %s" % (office, type(e).__name__))
            continue
        _close(f, "answered")
        done.append({"office": office, "status": STATUS_READY})
    return done


def _tell_us(text: str) -> None:
    """Megan + Eve, as Lucy: the one step left is ours."""
    from automations.icd_alerts import offices as O
    from automations.icd_alerts import post as P
    P._group_dm(list(O.APPROVERS), text)


def record_forwards(book=None, *, send: bool = False,
                    now: Optional[dt.datetime] = None, tell=None,
                    log=print) -> List[Dict]:
    """Put each address setup sent home onto MAIL_TAB. Never raises.

    ONE ROW PER OFFICE: a second setup run replaces the address rather than
    adding a row the matcher would have to choose between. Then Megan + Eve
    hear about it, because Gmail will not forward a thing until somebody
    clicks its confirmation mail in the reporting inbox.
    """
    from automations.icd_alerts import post as P

    tell = tell or _tell_us
    now = now or dt.datetime.now().astimezone()
    try:
        if book is None:
            from automations.recruiting_report.fill import open_by_key
            book = open_by_key(P.RELAY_SPREADSHEET_ID)
        faults = [f for f in P.open_faults(now.date(), book=book)
                  if f["stage"] == FORWARD_STAGE]
    except Exception as e:  # noqa: BLE001
        log("code forwards: could not read faults: %s" % type(e).__name__)
        return []
    if not faults:
        return []
    done = []
    try:
        faults_tab = book.worksheet(P.FAULTS_TAB) if send else None
    except Exception as e:  # noqa: BLE001
        log("code forwards: could not open the tabs: %s" % type(e).__name__)
        return []
    # One tab per service, opened only when a row for it turns up.
    opened: Dict[str, tuple] = {}

    def _mail_tab(svc):
        if svc not in opened:
            t = _tab(book, SERVICES[svc]["tab"], MAIL_HEADER)
            opened[svc] = (t, t.get_all_values())
        return opened[svc]
    stamp = now.isoformat(timespec="seconds")
    for f in faults:
        office, address = f["office"], address_of(f["summary"])
        svc = forward_service_of(f["summary"]) or SARAPLUS
        log("FWD    %-10s %s code forward from setup" % (office, SERVICES[svc]["name"]))
        if not send:
            done.append({"office": office, "status": "dry-run"})
            continue
        try:
            if address:
                mail, rows = _mail_tab(svc)
                at = next((i for i, r in enumerate(rows[1:], start=2)
                           if r and r[0].strip().lower() == office), None)
                row = [office, address, stamp, "from setup"]
                if at:
                    mail.update("A%d:D%d" % (at, at), [row])
                else:
                    mail.append_row(row, value_input_option="RAW")
                    rows.append(row)
            faults_tab.update_cell(f["rownum"], P.F_POSTED + 1,
                                   "%s %s" % (stamp, "recorded" if address else "no address"))
        except Exception as e:  # noqa: BLE001
            log("code forwards: could not record %s: %s" % (office, type(e).__name__))
            continue
        done.append({"office": office, "status": "recorded" if address else "no address"})
    return done


# --- accepting Gmail's confirmation -----------------------------------------
# BY SENDER ONLY: the subject is in the forwarding account's language ("Gmail
# Confirmación de reenvío" on a Spanish Gmail, Eve's test box 2026-11-17).
CONFIRM_QUERY = "from:forwarding-noreply@google.com newer_than:2d"
NOTE_CONFIRMED = "gmail confirmed"
NOTE_NO_MAIL = "no gmail mail yet"
NOTE_FAILED = "gmail confirm failed"
NOTE_MAC_TOLD = "mac told"
# In 'Code Answers', in place of a request time: "this office's forward is
# confirmed" (relay.forward_confirmed). Never handed out, the row has no code.
FORWARD_STATE = "forward-confirmed"
# An owner adds the address, then sends it home: the mail is normally there
# already. Past this they most likely stopped before Add a forwarding address.
CONFIRM_PATIENCE_MIN = 20
# After this a row is left alone, so a forward nobody finished costs nothing.
# It was 2 days, and an owner who came back on the third had nobody to confirm
# them (Eve 2026-11-03).
CONFIRM_WINDOW_DAYS = 30
# Past the first hour nobody is sitting there waiting: open the inbox only every
# 10 minutes instead of on each tick of the poster.
CONFIRM_FAST_MIN = 60
CONFIRM_SLOW_EVERY_MIN = 10

# THE FIRST LINK, BY ITS WORDING. The same mail's second link CANCELS.
# English and Spanish: the mail comes in the FORWARDING account's language, and
# a Spanish one was never matched, so never confirmed (2026-11-17).
_CONFIRM_LINK = re.compile(
    r"(?:confirm the request|confirmar la solicitud):\s*"
    r"(https://mail-settings\.google\.com/mail/\S+)", re.I)
_REQUESTER = re.compile(r"(?:Receive Mail from|Recibir correos de)\s+([\w.+-]+@[\w.-]+\w)", re.I)
# The page is in the forwarding account's language too (Spanish read off a real
# page 2026-11-17: "confirma el reenvío ...", button "Confirmar", "¡Confirmación
# exitosa!"). Its one submit is Confirm in every language.
_ASKS_CONFIRM = ("please confirm forwarding", "confirma el reenvío")
_SUCCEEDED = ("confirmation success", "confirmación exitosa")


def confirmation_link(body: str) -> str:
    m = _CONFIRM_LINK.search(body or "")
    return m.group(1) if m else ""


def requester_of(subject: str) -> str:
    m = _REQUESTER.search(subject or "")
    return m.group(1).lower() if m else ""


def _imap(results: bool = False):
    """The reporting inbox, or (results=True) the Sterling results inbox."""
    from automations.shared import email_ingest as I
    M = imaplib.IMAP4_SSL(I.IMAP_HOST)
    if results:
        M.login(RESULTS_INBOX, RESULTS_APP_PW.read_text(encoding="utf-8-sig").strip().replace(" ", ""))
    else:
        M.login(I.ACCOUNT, I._app_password())
    M.select('"[Gmail]/All Mail"', readonly=True)
    return M


def _search(M, query: str) -> List[bytes]:
    typ, data = M.search(None, "X-GM-RAW", '"%s"' % query)
    return (data[0] or b"").split() if typ == "OK" else []


def _confirmation_mails(results: bool = False) -> Dict[str, str]:
    """requester address -> confirm link, newest mail winning. Read-only."""
    M = _imap(results)
    try:
        out: Dict[str, str] = {}
        for uid in _search(M, CONFIRM_QUERY):      # oldest first: newest overwrites
            typ, data = M.fetch(uid, "(BODY.PEEK[])")
            if typ != "OK" or not data or not data[0]:
                continue
            msg = email.message_from_bytes(data[0][1])
            who = requester_of(str(make_header(decode_header(msg.get("Subject", "")))))
            for part in msg.walk():
                if part.get_content_type() == "text/plain":
                    body = (part.get_payload(decode=True) or b"").decode(
                        part.get_content_charset() or "utf-8", "replace")
                    link = confirmation_link(body)
                    if who and link:
                        out[who] = link
                    break
        return out
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass


@contextlib.contextmanager
def _chrome_page():
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            yield browser.new_page()
        finally:
            browser.close()


def accept_confirmation(link: str, requester: str, open_page=None) -> None:
    """Press Confirm on Gmail's page. Raises unless it clearly took.

    The link alone confirms nothing: it opens a page with one Confirm button
    (read off the real page 2026-11-02). That page names who is forwarding, so
    it is checked against the address we expected before anything is pressed.

    A REAL CHROME, NOT A POST. Luke's and Valeria's forwards both came back
    "still asking" from a plain post, even with the page's cookie and a browser's
    headers. On 2026-11-02 the same link, pressed in hidden Chrome, answered
    "Confirmation Success!" (tried on Valeria's forward, already confirmed by
    hand, so the press changed nothing).
    """
    if not link.startswith("https://mail-settings.google.com/"):
        raise ValueError("not Gmail's confirmation page")
    with (open_page or _chrome_page)() as page:
        page.goto(link, timeout=30000)
        before = page.inner_text("body").lower()
        if not any(w in before for w in _ASKS_CONFIRM) or requester.lower() not in before:
            raise ValueError("unexpected confirmation page: %s" % before[:120])
        with page.expect_navigation(timeout=20000):
            page.click('input[type="submit"]')
        after = page.inner_text("body").lower()
    if not any(w in after for w in _SUCCEEDED):
        raise ValueError("no success page after Confirm: %s" % after[:120])


def _added_at(text: str) -> Optional[dt.datetime]:
    try:
        when = dt.datetime.fromisoformat((text or "").strip())
    except ValueError:
        return None
    return when if when.tzinfo else when.astimezone()


def confirm_forwards(book=None, *, send: bool = False,
                     now: Optional[dt.datetime] = None, mails=None, accept=None,
                     tell=None, log=print, service: str = SARAPLUS) -> List[Dict]:
    """Accept Gmail's forwarding mail for offices on MAIL_TAB. Never raises.

    ONLY FOR AN ADDRESS ON THE TAB: any other request to forward into this
    inbox stays exactly as it was. One read of the tab per tick; the inbox is
    only opened while a row is waiting.
    """
    from automations.icd_alerts import post as P

    mails = mails or _confirmation_mails
    accept = accept or accept_confirmation
    tell = tell or _tell_us
    now = now or dt.datetime.now().astimezone()
    try:
        if book is None:
            from automations.recruiting_report.fill import open_by_key
            book = open_by_key(P.RELAY_SPREADSHEET_ID)
        sheet = book.worksheet(SERVICES[service]["tab"])
        svc_name = SERVICES[service]["name"]
        rows = sheet.get_all_values()
    except Exception as e:  # noqa: BLE001 -- includes no tab yet
        log("code forwards: could not read the mail tab: %s" % type(e).__name__)
        return []
    from automations.icd_alerts import sms_code as T
    waiting = []
    # ONE GMAIL ADDRESS, ONE CONFIRMATION, even on two rows (a Mac with two
    # office keys, carlos + carlos-b2batt): Gmail never mails it a second time,
    # and pressing an old link again would read as a failure.
    confirmed = {r[1].strip().lower() for r in rows[1:]
                 if len(r) >= 4 and NOTE_CONFIRMED in r[3]}
    for at, r in enumerate(rows[1:], start=2):
        r = list(r) + [""] * (len(MAIL_HEADER) - len(r))
        added = _added_at(r[2])
        if not (r[0].strip() and "@" in r[1] and added):
            continue
        if NOTE_CONFIRMED in r[3]:
            continue
        if r[1].strip().lower() in confirmed:
            if send:
                sheet.update_cell(at, 4, ("%s; %s (same address)"
                                          % (r[3], NOTE_CONFIRMED)).strip("; "))
            continue
        if now - added > dt.timedelta(days=CONFIRM_WINDOW_DAYS) or NOTE_FAILED in r[3]:
            continue
        if T.wants_text(r[0].strip().lower()):      # codes by text: no mail coming
            continue
        waiting.append((at, r[0].strip(), r[1].strip().lower(), added, r[3]))
    fresh = any(now - w[3] <= dt.timedelta(minutes=CONFIRM_FAST_MIN) for w in waiting)
    if not waiting or not (fresh or now.minute % CONFIRM_SLOW_EVERY_MIN == 0):
        return []
    try:
        found = mails()
    except Exception as e:  # noqa: BLE001 -- inbox down: next tick
        log("code forwards: inbox not readable: %s" % type(e).__name__)
        return []
    done = []

    def _note(at, old, word):
        if send:
            sheet.update_cell(at, 4, ("%s; %s" % (old, word)).strip("; "))

    def _say(text):
        if send:
            try:
                tell(text)
            except Exception as e:  # noqa: BLE001 -- the note is what matters
                log("code forwards: could not tell Megan + Eve: %s" % type(e).__name__)

    for at, office, address, added, note in waiting:
        link = found.get(address)
        # Confirmed by hand (the Gmail mail clicked by a person): no link left
        # for us, but Sterling mail already coming through proves it works.
        if not link and service == STERLING_RESULTS:
            try:
                if _forwarding_seen(address):
                    log("FWD    %-10s Sterling mail already arriving -- confirmed" % office)
                    _note(at, note, NOTE_CONFIRMED)
                    done.append({"office": office, "status": "confirmed"})
                    continue
            except Exception:  # noqa: BLE001 -- fall through to the usual wait
                pass
        try:
            if not link:
                late = now - added > dt.timedelta(minutes=CONFIRM_PATIENCE_MIN)
                if late and NOTE_NO_MAIL not in note:
                    log("FWD    %-10s no Gmail confirmation mail" % office)
                    _note(at, note, NOTE_NO_MAIL)
                    _say("*%s* started the %s forward, but Gmail's "
                         "confirmation never reached %s. They "
                         "may have stopped before adding the address."
                         % (office, svc_name, SERVICES[service].get("inbox", "the reporting inbox")))
                done.append({"office": office, "status": "no mail"})
                continue
            if not send:
                log("FWD    %-10s would confirm Gmail's forward" % office)
                done.append({"office": office, "status": "dry-run"})
                continue
            try:
                accept(link, address)
            except Exception as e:  # noqa: BLE001 -- a person can still click it
                log("FWD    %-10s could not confirm: %s" % (office, e))
                _note(at, note, NOTE_FAILED)
                _say("*%s*: Lucy could not confirm Gmail's %s forward "
                     "(%s: %s). Please click the confirmation email in %s."
                     % (office, svc_name, type(e).__name__, str(e)[:120],
                        SERVICES[service].get("inbox", "the reporting inbox")))
                done.append({"office": office, "status": "failed"})
                continue
            log("FWD    %-10s Gmail forward confirmed" % office)
            _note(at, note, NOTE_CONFIRMED)
            _say("*%s*: Gmail's %s forward is confirmed. It starts "
                 "working once they save the filter." % (office, svc_name))
            done.append({"office": office, "status": "confirmed"})
        except Exception as e:  # noqa: BLE001 -- one row never costs the rest
            log("code forwards: row %d: %s" % (at, type(e).__name__))
    return done


def publish_confirmed(book=None, *, send: bool = False,
                      now: Optional[dt.datetime] = None, log=print,
                      service: str = SARAPLUS) -> List[str]:
    """Let each Mac see that its forward is confirmed. Never raises.

    The note on MAIL_TAB is the truth, however it got there (Lucy pressed
    Confirm, or one of us clicked the mail and wrote it down). relay.
    forward_confirmed reads the row this leaves on 'Code Answers'. The note is
    stamped so that a quiet tick costs one read of this tab and nothing else.
    """
    from automations.icd_alerts import post as P

    now = now or dt.datetime.now().astimezone()
    done = []
    try:
        if book is None:
            from automations.recruiting_report.fill import open_by_key
            book = open_by_key(P.RELAY_SPREADSHEET_ID)
        sheet = book.worksheet(SERVICES[service]["tab"] if service == STERLING_RESULTS else MAIL_TAB)
        state = RESULTS_FORWARD_STATE if service == STERLING_RESULTS else FORWARD_STATE
        rows = sheet.get_all_values()
        codes = None
        for at, r in enumerate(rows[1:], start=2):
            r = list(r) + [""] * (len(MAIL_HEADER) - len(r))
            office = r[0].strip().lower()
            if not office or NOTE_CONFIRMED not in r[3] or NOTE_MAC_TOLD in r[3]:
                continue
            done.append(office)
            if not send:
                continue
            codes = codes or _tab(book, CODES_TAB, CODES_HEADER)
            codes.append_row([office, state, "",
                              now.isoformat(timespec="seconds"), "", ""],
                             value_input_option="RAW")
            sheet.update_cell(at, 4, "%s; %s" % (r[3], NOTE_MAC_TOLD))
            log("FWD    %-10s Mac can now see the confirmation" % office)
    except Exception as e:  # noqa: BLE001 -- never cost the poster its tick
        log("code forwards: could not publish: %s" % type(e).__name__)
    return done


# --- codes already reaching us ----------------------------------------------
# THE ONE PROOF THE FORWARD WORKS (Eve 2026-11-03). We cannot see a filter in an
# owner's Gmail, but a SaraPlus mail with their address in X-Forwarded-For can
# only have got here through it. Whoever already has that is not sent back to
# save a filter they have. HEADERS ONLY: nobody's code is opened to find this
# out. No such mail proves nothing: maybe no code has been sent since, so those
# offices simply get the step.
NOTE_CODES_ARRIVE = "codes arriving"
FORWARD_WORKING_STATE = "forward-working"
WORKING_STAMP_NAME = "code-forward-working.txt"
WORKING_QUERY = "from:security.info@saraplus.com newer_than:60d"
# All Mail does not cover these, and the codes do land in Trash (Carlos, 11/2).
WORKING_FOLDERS = ("[Gmail]/All Mail", "[Gmail]/Trash", "[Gmail]/Spam")
_AN_ADDRESS = re.compile(r"[\w.+-]+@[\w.-]+\w")


def _addresses_forwarding_codes() -> set:
    M = _imap()
    found = set()
    try:
        for folder in WORKING_FOLDERS:
            if M.select('"%s"' % folder, readonly=True)[0] != "OK":
                continue
            ids = _search(M, WORKING_QUERY)
            if not ids:
                continue
            _, got = M.fetch(b",".join(ids),
                             "(BODY.PEEK[HEADER.FIELDS (X-FORWARDED-FOR)])")
            for part in got or []:
                if isinstance(part, tuple):
                    found.update(a.lower() for a in _AN_ADDRESS.findall(
                        part[1].decode("utf-8", "replace")))
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass
    return found


def publish_working(book=None, *, send: bool = False,
                    now: Optional[dt.datetime] = None, addresses=None,
                    stamp_path=None, log=print) -> List[str]:
    """Let each Mac see that SaraPlus's codes already reach us. Never raises.

    relay.forward_working reads the row this leaves on 'Code Answers'. Once an
    hour, and the inbox is not opened at all once every row is stamped.
    """
    from automations.icd_alerts import config as C
    from automations.icd_alerts import post as P

    now = now or dt.datetime.now().astimezone()
    stamp_path = stamp_path or (C.APP_DIR / WORKING_STAMP_NAME)
    done = []
    try:
        if not _scope_due(stamp_path, now):
            return []
        if book is None:
            from automations.recruiting_report.fill import open_by_key
            book = open_by_key(P.RELAY_SPREADSHEET_ID)
        sheet = book.worksheet(MAIL_TAB)
        open_rows = []
        for at, r in enumerate(sheet.get_all_values()[1:], start=2):
            r = list(r) + [""] * (len(MAIL_HEADER) - len(r))
            if r[0].strip() and "@" in r[1] and NOTE_CODES_ARRIVE not in r[3]:
                open_rows.append((at, r[0].strip().lower(), r[1].strip().lower(), r[3]))
        if not open_rows:
            return []
        got = (addresses or _addresses_forwarding_codes)()
        codes = None
        for at, office, address, note in open_rows:
            if address not in got:
                continue
            done.append(office)
            if not send:
                continue
            codes = codes or _tab(book, CODES_TAB, CODES_HEADER)
            codes.append_row([office, FORWARD_WORKING_STATE, "",
                              now.isoformat(timespec="seconds"), "", ""],
                             value_input_option="RAW")
            sheet.update_cell(at, 4, ("%s; %s" % (note, NOTE_CODES_ARRIVE)).strip("; "))
            log("FWD    %-10s SaraPlus's codes already reach us" % office)
        if send:
            stamp_path.parent.mkdir(parents=True, exist_ok=True)
            stamp_path.write_text(now.isoformat(timespec="seconds"))
    except Exception as e:  # noqa: BLE001 -- never cost the poster its tick
        log("code forwards: could not check for codes: %s" % type(e).__name__)
    return done


# --- nothing but SaraPlus's codes -------------------------------------------
SCOPE_STAMP_NAME = "code-forward-scope.txt"
SCOPE_EVERY_MIN = 60
# Offices whose WHOLE inbox forwards here on purpose (several forwards set up
# for their own reports), so "forwards more than its codes" is expected, not a
# fault. Matched on the OFFICE the key belongs to (config.base_office_key:
# carlos-b2batt -> carlos, jamis10 -> jamis), so a second campaign cannot
# make an expected forward read as a fault. Still logged; just never told
# (Megan, 2026-11-08).
SCOPE_WIDE_OK = frozenset({"raf", "rafael", "carlos",
                           # Luke forwards his whole Gmail; Eve set up her own
                           # stopgap and asked for the alert to stop
                           # (Eve, 2026-11-24).
                           "luke"})


def scope_query(address: str) -> str:
    # Sterling's code mails are allowed too (same owner address may forward
    # both); Sterling's RESULT mails are not -- they share the sender, so the
    # exclusion is sender AND subject.
    return ("deliveredto:%s -from:security.info@saraplus.com "
            "-(from:noreply@us.fadv.co subject:authentication) newer_than:1d" % address)


def _foreign_counts(addresses: Iterable[str]) -> Dict[str, int]:
    """address -> mails it forwarded us that are not SaraPlus's. COUNTS ONLY:
    nobody's mail is opened to find this out."""
    M = _imap()
    try:
        return {a: len(_search(M, scope_query(a))) for a in addresses}
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass


def _scope_due(stamp_path, now: dt.datetime) -> bool:
    try:
        last = dt.datetime.fromisoformat(stamp_path.read_text().strip())
    except (OSError, ValueError):
        return True
    return now - last >= dt.timedelta(minutes=SCOPE_EVERY_MIN)


def check_forward_scope(book=None, *, send: bool = False,
                        now: Optional[dt.datetime] = None, counts=None,
                        stamp_path=None, tell=None, log=print,
                        service: str = SARAPLUS) -> List[Tuple[str, int]]:
    """Tell Megan + Eve if an office forwards more than SaraPlus's code mails.

    Once an hour, once per office per day. Never raises.
    """
    from automations.icd_alerts import config as C
    from automations.icd_alerts import post as P

    now = now or dt.datetime.now().astimezone()
    stamp_path = stamp_path or (C.APP_DIR / (SCOPE_STAMP_NAME if service == SARAPLUS
                                             else "%s-%s" % (service, SCOPE_STAMP_NAME)))
    if not _scope_due(stamp_path, now):
        return []
    counts = counts or _foreign_counts
    tell = tell or _tell_us
    wide = []
    try:
        if book is None:
            from automations.recruiting_report.fill import open_by_key
            book = open_by_key(P.RELAY_SPREADSHEET_ID)
        sheet = book.worksheet(SERVICES[service]["tab"])
        rows = sheet.get_all_values()
        where = {}
        for at, r in enumerate(rows[1:], start=2):
            r = list(r) + [""] * (len(MAIL_HEADER) - len(r))
            if r[0].strip() and "@" in r[1]:
                where[r[1].strip().lower()] = (at, r[0].strip(), r[3])
        got = counts(list(where)) if where else {}
        word = "wide forward %s" % now.date().isoformat()
        for address, n in got.items():
            if not n:
                continue
            at, office, note = where[address]
            wide.append((office, n))
            log("FWD    %-10s forwarded %d mails that are not login codes" % (office, n))
            if C.base_office_key(office) in SCOPE_WIDE_OK:
                continue
            if send and word not in note:
                sheet.update_cell(at, 4, ("%s; %s" % (note, word)).strip("; "))
                tell("*%s* is forwarding more than its login codes to the "
                     "reporting inbox (%d other mails in the last day). They "
                     "should pick \"Disable forwarding\" in Gmail and keep only "
                     "the filter." % (office, n))
        if send:
            stamp_path.parent.mkdir(parents=True, exist_ok=True)
            stamp_path.write_text(now.isoformat(timespec="seconds"))
    except Exception as e:  # noqa: BLE001 -- never cost the poster its tick
        log("code forwards: scope check: %s" % type(e).__name__)
    return wide


def register_forward(book, office: str, address: str, note: str = "by hand",
                     now: Optional[dt.datetime] = None,
                     service: str = SARAPLUS) -> str:
    """Put ONE office's code address on MAIL_TAB without a setup run.

    WHY (Carlos 2026-11-02). His office Mac hit the wall at 10:01, asked for
    the code, and was answered "none": the alphaletegp -> alphaletereporting
    forward had existed for weeks, but nothing had ever told this tab. The
    setup path (code_forward) only runs on the office Mac, in front of the
    owner; this is the same row, written from the queue:

        lucy rerun icd_code_mail_register -- --register carlos-b2batt <address>

    One row per office, same as record_forwards: an existing row is replaced.
    Returns "added" or "replaced".

    service picks the tab (SERVICES[service]["tab"]). sterling_results is the
    one a new owner/admin laptop needs (laptop_setup, 2026-11-11): that laptop
    is not enrolled, so it cannot send its own address home, and Lucy 1 only
    confirms a Gmail forward into lucysterlingreports@ for an address on
    "Sterling Results Mail".
    """
    if service not in SERVICES:
        raise ValueError("unknown service %r" % service)
    office = (office or "").strip().lower()
    address = (address or "").strip()
    if not office or "@" not in address:
        raise ValueError("need an office key and an email address")
    now = now or dt.datetime.now().astimezone()
    mail = _tab(book, SERVICES[service]["tab"], MAIL_HEADER)
    rows = mail.get_all_values()
    row = [office, address, now.isoformat(timespec="seconds"), note]
    at = next((i for i, r in enumerate(rows[1:], start=2)
               if r and r[0].strip().lower() == office), None)
    if at:
        mail.update("A%d:D%d" % (at, at), [row])
        return "replaced"
    mail.append_row(row, value_input_option="RAW")
    return "added"


def _main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--register", nargs=2, metavar=("OFFICE", "ADDRESS"),
                    help="put this office's SaraPlus code address on the "
                         "'%s' tab (replaces an existing row)" % MAIL_TAB)
    ap.add_argument("--service", default=SARAPLUS, choices=sorted(SERVICES),
                    help="which tab: saraplus (default), sterling (codes) or "
                         "sterling_results (BG results -> %s)" % RESULTS_INBOX)
    ap.add_argument("--note", default="by hand (queue)")
    ap.add_argument("--list", action="store_true",
                    help="print the offices registered (addresses masked)")
    a = ap.parse_args(argv)
    from automations.icd_alerts import post as P
    from automations.recruiting_report.fill import open_by_key
    book = open_by_key(P.RELAY_SPREADSHEET_ID)
    if a.register:
        office, address = a.register
        what = register_forward(book, office, address, note=a.note,
                                service=a.service)
        print("%s: %s row on '%s' -> forwards from %s***" % (
            office.strip().lower(), what, SERVICES[a.service]["tab"],
            address.split("@")[0][:3]))
    if a.list or not a.register:
        for office, address in sorted(forwarding_addresses(book, a.service).items()):
            print("%-14s %s***@%s" % (office, address.split("@")[0][:3],
                                      address.split("@")[-1]))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
