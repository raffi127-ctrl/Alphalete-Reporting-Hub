"""RingCentral side: create the contacts, then check the texts.

ONE IDENTITY DOES BOTH JOBS. We sign in as Taylor
(taylormkmiller7@gmail.com, ext 134 -- Megan 2026-09-02), so the contacts go
into the address book of the line that texts these customers AND his message
store is the one we read. Both calls address extension '~' -- whoever the
token is -- rather than an extension number, which is a thing that gets
reassigned.

CHECK WHO THE TOKEN IS BEFORE WRITING ANYTHING. A JWT from the other
RingCentral account in this business, or from a different user in this one,
authenticates perfectly well and would quietly file every B2B customer in the
wrong address book and read the wrong inbox -- a run that looks completely
successful. assert_identity() is what stops that, and it is not optional.
[[reference_ov_session_identity]]

`watch_jwt` in the creds file stays as an escape hatch for the day the texts
move to a line the contacts don't live on; normally it is absent and the one
token does everything.

Contacts are never created blind: the address book is indexed by phone first,
so a re-run, a same customer buying twice, or a hand-added contact all end in
'already there', not a duplicate.
"""
from __future__ import annotations

import datetime as dt
import re
import time
from typing import Dict, List, Optional, Tuple

import requests

from automations.shared.name_case import titlecase_name
from automations.rc_contact_sync import config as C


class RCError(RuntimeError):
    pass


def norm_phone(v: str) -> str:
    """Last 10 digits -- the only part two systems agree on. '(214) 845-6450',
    '+12148456450' and '214.845.6450' all normalise to '2148456450'."""
    digits = re.sub(r"\D", "", v or "")
    return digits[-10:] if len(digits) >= 10 else digits


def e164(v: str) -> str:
    d = re.sub(r"\D", "", v or "")
    if len(d) == 10:
        return "+1" + d
    if len(d) == 11 and d.startswith("1"):
        return "+" + d
    return ("+" + d) if d else ""


def split_name(full: str) -> Tuple[str, str]:
    """'MARIA DE LA CRUZ' -> ('Maria', 'De La Cruz'). SaraPlus writes names in
    caps; RingCentral shows them exactly as given, so they are title-cased
    here. [[feedback_report_formatting_standard]]"""
    parts = [p for p in re.split(r"\s+", titlecase_name(full).strip()) if p]
    if not parts:
        return "", ""
    return parts[0], " ".join(parts[1:])


# --- auth ---------------------------------------------------------------------

def token_info(creds: Dict[str, str], jwt: Optional[str] = None) -> Dict:
    """The WHOLE token response. It carries `owner_id` -- the extension this
    token belongs to -- which is how identity is checked here: reading the
    name/email instead means GET /extension/~, which needs a ReadAccounts
    scope this app deliberately does not hold."""
    r = requests.post(
        "%s/restapi/oauth/token" % C.RC_BASE_URL,
        auth=(creds["client_id"], creds["client_secret"]),
        data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
              "assertion": jwt or creds["jwt"]},
        timeout=20)
    if not r.ok:
        raise RCError("RingCentral auth failed (%s): %s"
                      % (r.status_code, r.text[:300]))
    info = r.json()
    _MINTED[info.get("access_token", "")] = (creds, jwt)
    return info


def token(creds: Dict[str, str], jwt: Optional[str] = None) -> str:
    return token_info(creds, jwt)["access_token"]


# --- a dropped token signs in again -------------------------------------------
# 2026-12-21 7:39 AM, Lucy 2: rc_contact_sync's token was dropped halfway
# through ("Token not found", OAU-213) while rc watch, the shipped-phone text
# and the unread guards were all signed in as Taylor at once. Every call after
# it failed -- 23 contacts, then the inbox read -- and the run died.
#
# A 401 on the token itself means RingCentral did nothing with the request, so
# signing in again with the SAME JWT (same person, so assert_identity still
# holds) and sending it once more is safe, posts included. Only tokens minted
# here can be renewed; anything else fails exactly as before.
_MINTED: Dict[str, tuple] = {}   # access token -> (creds, jwt) it came from
_NEWER: Dict[str, str] = {}      # dropped token -> the one that replaced it


def _token_dropped(r) -> bool:
    if getattr(r, "status_code", None) != 401:
        return False
    t = getattr(r, "text", "") or ""
    return "TokenInvalid" in t or "OAU-213" in t


def _live(tok: str) -> str:
    """The newest token in `tok`'s line -- callers keep the string they were
    handed, so a renewal has to be found again on every call."""
    seen = set()
    while tok in _NEWER and tok not in seen:
        seen.add(tok)
        tok = _NEWER[tok]
    return tok


def _sign_in_again(tok: str) -> Optional[str]:
    src = _MINTED.get(tok)
    if src is None:
        return None
    new = token_info(*src)["access_token"]
    _NEWER[tok] = new
    return new


def _authed(send, url: str, token: str, headers: Optional[dict] = None, **kw):
    """send(url, headers=..., **kw) with the bearer token, signing in again
    ONCE if RingCentral dropped it."""
    tok = _live(token)
    hdr = dict(headers or {})
    hdr["Authorization"] = "Bearer %s" % tok
    r = send(url, headers=hdr, **kw)
    if _token_dropped(r):
        new = _sign_in_again(tok)
        if new:
            hdr["Authorization"] = "Bearer %s" % new
            r = send(url, headers=hdr, **kw)
    return r


def _get(token: str, path: str, params: Optional[dict] = None) -> dict:
    """GET with the 429 back-off every RingCentral loop needs."""
    url = "%s%s" % (C.RC_BASE_URL, path)
    for _ in range(8):
        r = _authed(requests.get, url, token, params=params or {}, timeout=25)
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", 15)))
            continue
        if not r.ok:
            raise RCError("GET %s -> %s: %s" % (path, r.status_code, r.text[:300]))
        return r.json()
    raise RCError("GET %s: rate limited after retries" % path)


def identity(info: Dict) -> Dict[str, str]:
    """Who this token is, straight out of the token response."""
    return {"owner_id": str(info.get("owner_id", "")),
            "scope": info.get("scope", ""),
            "endpoint_id": str(info.get("endpoint_id", ""))}


def assert_identity(me: Dict[str, str], expected_owner_id: str) -> None:
    """Stop unless the token belongs to the extension we meant.

    The whole report is 'write into THIS address book, read THIS inbox'. A
    token for the wrong user does both successfully against the wrong data
    and nothing downstream would notice -- so this is a hard stop, not a
    warning. Set expected_owner_id to "" to deliberately turn it off."""
    want = (expected_owner_id or "").strip()
    if not want:
        return
    if me.get("owner_id") != want:
        raise RCError(
            "this RingCentral token belongs to extension id %s, not %s (%s). "
            "Contacts would be written into the wrong address book and the "
            "wrong inbox read for the follow-up check -- both of which would "
            "look like a successful run. Mint the JWT on %s's own login, or "
            "correct RC_OWNER_ID in %s if that extension really did change."
            % (me.get("owner_id") or "unknown", want, C.WATCH_OWNER_NAME,
               C.RC_LOGIN_EMAIL, C.RC_CREDS_PATH))


def extensions(token: str) -> List[dict]:
    return _get(token, "/restapi/v1.0/account/~/extension",
                {"perPage": 200}).get("records", [])


# --- contacts -----------------------------------------------------------------

def address_book(token: str, ext_id: str) -> List[dict]:
    """Every personal contact in that extension's address book."""
    out, page = [], 1
    while True:
        data = _get(token,
                    "/restapi/v1.0/account/~/extension/%s/address-book/contact" % ext_id,
                    {"perPage": 250, "page": page})
        out += data.get("records", [])
        if not data.get("navigation", {}).get("nextPage"):
            break
        page += 1
        time.sleep(0.3)
    return out


def index_by_phone(contacts: List[dict]) -> Dict[str, dict]:
    """{normalised phone -> the contact holding it}. Every phone field is
    indexed, not just mobilePhone: a contact somebody added by hand years ago
    may carry the number as a business or home line, and creating a second
    card for it is exactly the duplicate we are avoiding."""
    idx: Dict[str, dict] = {}
    fields = ("mobilePhone", "homePhone", "homePhone2", "businessPhone",
              "businessPhone2", "otherPhone", "businessPhone3", "callbackPhone")
    for c in contacts:
        for f in fields:
            n = norm_phone(c.get(f, "") or "")
            if n:
                idx.setdefault(n, c)
    return idx


def create_contact(token: str, ext_id: str, *, first: str, last: str,
                   company: str, phone: str, notes: str) -> dict:
    """One personal contact, laid out the way Carlos fills the form by hand:
    business name in Company, the number as Mobile, 'Rep Name: X' in Notes."""
    body = {"firstName": first or company or "Customer",
            "lastName": last,
            "company": company,
            "mobilePhone": e164(phone),
            "notes": notes}
    hdr = {"Content-Type": "application/json"}
    url = ("%s/restapi/v1.0/account/~/extension/%s/address-book/contact"
           % (C.RC_BASE_URL, ext_id))
    last_err = None
    for attempt in range(5):
        try:
            r = _authed(requests.post, url, token, headers=hdr, json=body,
                        timeout=40)
        except requests.exceptions.RequestException as e:
            # a slow/dropped connection (ReadTimeout killed a 159-contact
            # backfill on 2026-11-02) -- wait and try again, like a 429; the
            # caller's loop handles an RCError per contact, never a traceback
            last_err = e
            time.sleep(10 * (attempt + 1))
            continue
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", 15)))
            continue
        if not r.ok:
            raise RCError("creating contact %r failed (%s): %s"
                          % (company or first, r.status_code, r.text[:300]))
        return r.json()
    raise RCError("creating contact %r: gave up after retries (%s)"
                  % (company or first, ("%s: %s" % (type(last_err).__name__, str(last_err)[:120]))
                     if last_err else "rate limited"))


# --- messages -----------------------------------------------------------------

def sms_since(token: str, ext_id: str, day: dt.date) -> List[dict]:
    """Every SMS in that extension's store from `day` up to NOW.

    OPEN-ENDED ON PURPOSE. The question is "was this customer ever messaged
    on RingCentral" (Megan 2026-09-03), not "was one sent inside the sale's
    own calendar day" -- a customer sold at 5:55pm and messaged the next
    morning HAS been contacted, and a day-shaped window would name them in
    the thread anyway. Starting at the sale day rather than at all time is
    the only bound, and it is there so the pull stays small.

    The start is the local midnight expressed as a UTC instant: 6pm Central
    is already 'tomorrow' in UTC, so a naive date string moves the boundary
    by six hours."""
    start = dt.datetime.combine(day, dt.time.min).astimezone()
    params = {"messageType": "SMS", "perPage": 250,
              "dateFrom": start.astimezone(dt.timezone.utc)
                               .strftime("%Y-%m-%dT%H:%M:%SZ")}
    out, page = [], 1
    while True:
        params["page"] = page
        try:
            data = _get(token,
                        "/restapi/v1.0/account/~/extension/%s/message-store" % ext_id,
                        params)
        except RCError as e:
            if "403" in str(e) or "401" in str(e):
                raise RCError(
                    "this RingCentral token cannot read extension %s's "
                    "messages (%s). The token signs in as %s and normally "
                    "reads its OWN store ('~'), so this means the app is "
                    "missing the Read Messages scope, or watch_extension_id "
                    "was pointed at somebody else's line -- a JWT "
                    "authenticates one user, and reading another line needs a "
                    "`watch_jwt` minted on that user. Raised rather than "
                    "returning nothing: no messages reads as 'nobody texted "
                    "any of them', which would chase every rep."
                    % (ext_id, str(e)[:120], C.RC_LOGIN_EMAIL))
            raise
        out += data.get("records", [])
        if not data.get("navigation", {}).get("nextPage"):
            break
        page += 1
        time.sleep(0.3)
    return out


def set_read_status(token: str, ext_id: str, msg_id: str, status: str = "Unread") -> None:
    """Flip one message-store record Read/Unread (so the RingCentral app shows
    it as waiting). Needs the EditMessages permission on the app; a 403 is
    raised as RCError with RingCentral's own words."""
    url = "%s/restapi/v1.0/account/~/extension/%s/message-store/%s" % (
        C.RC_BASE_URL, ext_id, msg_id)
    for _ in range(6):
        resp = _authed(requests.put, url, token, json={"readStatus": status},
                       timeout=25)
        if resp.status_code == 429:
            time.sleep(int(resp.headers.get("Retry-After", 15)))
            continue
        if not resp.ok:
            raise RCError("PUT message %s -> %s: %s" % (msg_id, resp.status_code, resp.text[:300]))
        return
    raise RCError("PUT message %s: rate limited after retries" % msg_id)


def _msg_numbers(m: dict) -> List[str]:
    nums = [norm_phone(m.get("from", {}).get("phoneNumber", ""))]
    for t in (m.get("to") or []):
        nums.append(norm_phone(t.get("phoneNumber", "")))
    return [n for n in nums if n]


def texted(messages: List[dict], phone: str, names: List[str]) -> bool:
    """Was this customer texted on that line?

    Carlos's rule, in his words: 'see if there was a text message received
    with that customer's phone number, name, or business name.' Phone is the
    real test; the name/business text search is the backstop for a customer
    who was messaged from a second number or whose number was typed in
    differently. A name needs 4+ characters to count, so an initial or a
    two-letter business never matches half the day's traffic."""
    want = norm_phone(phone)
    if want:
        for m in messages:
            if want in _msg_numbers(m):
                return True
    needles = [n.lower() for n in names if n and len(n.strip()) >= 4]
    if needles:
        for m in messages:
            body = (m.get("subject", "") or "").lower()
            if body and any(n in body for n in needles):
                return True
    return False


# --- sending (the wrap-up group texts, Carlos 2026-10-08) ---------------------

def sender_number(token: str) -> str:
    """Taylor's SMS-capable direct number — asked of the API rather than
    hardcoded, so a number swap on the account never sends from a dead line.
    The flyer's 945-337-2199 is the expected answer."""
    data = _get(token, "/restapi/v1.0/account/~/extension/~/phone-number")
    for rec in data.get("records", []):
        if "SmsSender" in (rec.get("features") or []):
            return str(rec.get("phoneNumber") or "")
    raise RCError("no SMS-capable number on this extension — cannot send")


def send_group_mms(token: str, from_number: str, to_numbers: List[str],
                   text: str, attachment: Optional[Tuple[str, bytes, str]] = None
                   ) -> dict:
    """ONE group thread: from Taylor's line to [customer, rep] (multiple
    `to` numbers = a group conversation, exactly the manual flow — the rep
    starts a group text with the customer and Taylor). With `attachment`
    (name, bytes, mime) it goes as MMS so the flyer rides along."""
    body = {"from": {"phoneNumber": e164(from_number)},
            "to": [{"phoneNumber": e164(n)} for n in to_numbers],
            "text": text}
    hdr: dict = {}
    if attachment:
        url = "%s/restapi/v1.0/account/~/extension/~/mms" % C.RC_BASE_URL
        import json as _json
        files = [("json", ("request.json", _json.dumps(body),
                           "application/json")),
                 ("attachment", attachment)]
        req = dict(files=files)
    else:
        url = "%s/restapi/v1.0/account/~/extension/~/sms" % C.RC_BASE_URL
        hdr["Content-Type"] = "application/json"
        req = dict(json=body)
    last_err = None
    for attempt in range(5):
        try:
            r = _authed(requests.post, url, token, headers=hdr, timeout=40, **req)
        except requests.exceptions.RequestException as e:
            # NOTE: a timeout AFTER RingCentral accepted the send would resend
            # on retry; RC's SMS endpoint answers fast, so the risk is small,
            # and the alternative (a traceback that stops every customer after
            # this one) is worse.
            last_err = e
            time.sleep(10 * (attempt + 1))
            continue
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", 20)))
            continue
        if not r.ok:
            raise RCError("send to %s failed (%s): %s"
                          % (to_numbers, r.status_code, r.text[:300]))
        return r.json()
    raise RCError("send to %s: gave up after retries (%s)"
                  % (to_numbers, ("%s: %s" % (type(last_err).__name__, str(last_err)[:120]))
                     if last_err else "rate limited"))


def texted_any(messages: List[dict], phones: List[str], names: List[str],
               digit_needles: List[str] = ()) -> bool:
    """texted(), widened (Carlos 2026-10-08: "check all the phone numbers on
    the account because they don't always use the primary number"): any of
    the customer's KNOWN numbers counts, and so does an outbound body that
    quotes one of the order's own long digit strings (order #, BAN) — a
    wrap-up that cites the order reached the customer no matter which number
    it rode to. Digit needles under 9 digits are ignored: short runs match
    half the traffic."""
    for p in phones:
        if texted(messages, p, []):
            return True
    if texted(messages, "", names):
        return True
    needles = [re.sub(r"\D", "", str(n or "")) for n in digit_needles]
    needles = [n for n in needles if len(n) >= 9]
    if needles:
        for m in messages:
            body = re.sub(r"\D", "", m.get("subject", "") or "")
            if body and any(n in body for n in needles):
                return True
    return False
