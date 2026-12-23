"""Read First Advantage / Sterling background-check emails from raffi127@gmail.com
over IMAP (unattended, app-password auth) and return parsed BGEvents.

Mirrors automations/shared/email_ingest.py, but points at a DIFFERENT account
(raffi127, where all the fadv emails land) with its OWN app-password file, and
returns parsed status events instead of attachments. Read-only on All Mail.

App password lives at ~/.config/recruiting-report/gmail-app-password-raffi127
(override account/path via env BGSYNC_IMAP_ACCOUNT / BGSYNC_IMAP_APPPW_PATH so
the reception inbox can be swapped in without a code change).
"""
from __future__ import annotations

import datetime as dt
import email
import email.utils
import imaplib
import os
import re
from email.header import decode_header
from pathlib import Path
from typing import List, Optional

from automations.bg_check_sync import parse
from automations.bg_check_sync.parse import BGEvent

IMAP_HOST = "imap.gmail.com"
ACCOUNT = os.environ.get("BGSYNC_IMAP_ACCOUNT", "raffi127@gmail.com")
APP_PW_PATH = Path(os.environ.get(
    "BGSYNC_IMAP_APPPW_PATH",
    str(Path.home() / ".config" / "recruiting-report" / "gmail-app-password-raffi127")))
FADV_SENDER = "fadv.co"  # matches noreply@us.fadv.co and NoReply@us.fadv.co


def _app_password() -> str:
    if not APP_PW_PATH.exists():
        raise RuntimeError(
            f"Gmail app password not found at {APP_PW_PATH}. This is the app "
            f"password for {ACCOUNT} (Google Account -> Security -> App passwords). "
            f"Save the 16-char code there.")
    return APP_PW_PATH.read_text(encoding="utf-8-sig").strip().replace(" ", "")


def _decode(s: str) -> str:
    return "".join(
        t.decode(enc or "utf-8", "replace") if isinstance(t, bytes) else t
        for t, enc in decode_header(s or ""))


_TAG_RE = re.compile(r"<[^>]+>")


def _best_text(msg) -> str:
    """Return readable text for classification: prefer text/plain, else strip
    tags from text/html. fadv result emails are HTML-only, so we usually strip."""
    plain, html_body = "", ""
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if part.get_content_disposition() == "attachment":
                continue
            try:
                payload = part.get_payload(decode=True)
                if payload is None:
                    continue
                text = payload.decode(part.get_content_charset() or "utf-8", "replace")
            except Exception:
                continue
            if ctype == "text/plain":
                plain += text
            elif ctype == "text/html":
                html_body += text
    else:
        try:
            payload = msg.get_payload(decode=True)
            text = payload.decode(msg.get_content_charset() or "utf-8", "replace")
        except Exception:
            text = msg.get_payload() or ""
        if msg.get_content_type() == "text/html":
            html_body = text
        else:
            plain = text
    if plain.strip():
        return plain
    # strip tags but keep the "…of Last, First</a>" link text (regex stops at '<')
    return _TAG_RE.sub(" ", html_body)


# No timeout = a stalled Gmail socket blocks forever. 2026-11-24 13:30 Lucy 1's
# onboarding pass stopped mid-"sterling" and never returned, and launchd won't
# start a job whose last run is still alive, so BG Status + Contact Added sat
# still for 20h. A timeout raises OSError, which _fetch_one already retries.
IMAP_TIMEOUT_S = 60


def _connect(account: str = "", password: str = "") -> imaplib.IMAP4_SSL:
    M = imaplib.IMAP4_SSL(IMAP_HOST, timeout=IMAP_TIMEOUT_S)
    M.login(account or ACCOUNT, password or _app_password())
    M.select('"[Gmail]/All Mail"', readonly=True)
    return M


# Gmail drops the odd FETCH mid-scan (`imaplib.abort: command: FETCH => System
# Error`). It's transient and per-message, but imaplib kills the whole
# connection, so an un-retried loop loses the ENTIRE run over one bad response —
# that's what killed the 2026-08-17 4pm pass. Reconnect and retry the message.
# Safe to reconnect mid-scan: these are sequence numbers on a READONLY All Mail,
# and new arrivals only append, so the ids already in flight don't renumber.
FETCH_ATTEMPTS = 3


def _fetch_one(M, mid, attempts: int = FETCH_ATTEMPTS, uid_mode: bool = False,
               connect=None):
    """FETCH one message, reconnecting on a transient IMAP abort. Returns
    (connection, payload) — the connection may be a NEW one, so callers must
    keep the returned handle. payload is None if the message stays unreadable.
    `uid_mode`: `mid` is a UID, not a sequence number."""
    for attempt in range(1, attempts + 1):
        try:
            if uid_mode:
                typ, msg_data = M.uid("FETCH", mid, "(BODY.PEEK[])")
            else:
                typ, msg_data = M.fetch(mid, "(RFC822)")
            return M, (msg_data[0][1] if msg_data and msg_data[0] else None)
        except (imaplib.IMAP4.abort, imaplib.IMAP4.error, OSError) as e:
            if attempt == attempts:
                print(f"[email_source] msg {mid!r} unreadable after {attempts} "
                      f"tries ({type(e).__name__}: {str(e)[:80]}) — skipping")
                return M, None
            print(f"[email_source] {type(e).__name__} on msg {mid!r} "
                  f"(try {attempt}/{attempts}) — reconnecting")
            try:
                M.logout()
            except Exception:  # noqa: BLE001 — the socket is already gone
                pass
            M = (connect or _connect)()
    return M, None


# Gmail stamps a forward with the account it came THROUGH. Delivered-To is the
# mailbox it landed in (ours); X-Forwarded-For / X-Forwarded-To carry the
# original. We want the ICD's address, so the forwarded-for headers win and
# Delivered-To is only a fallback.
_FORWARD_HEADERS = ("X-Forwarded-For", "X-Forwarded-To", "X-Original-To",
                    "Delivered-To")


def _forwarded_from(msg) -> str:
    """The ICD mailbox a result was forwarded through, lower-cased.

    Gmail writes `X-Forwarded-For: <the mailbox that forwarded> <where it went>`
    — checked against real headers on 2026-11-09, where an ICD's results read
    `aeonreception9@gmail.com lucysterlingreports@gmail.com`. So the FIRST
    address is the office and the last is us; a chain of forwards stacks these
    headers with the nearest hop on top, and the first address that is not our
    own inbox is the one that sent it.
    """
    import re as _re
    mine = {a.strip().lower()
            for a in (_re.findall(r"[\w.+-]+@[\w.-]+", ACCOUNT or ""))}
    for header in _FORWARD_HEADERS:
        for raw in msg.get_all(header) or ():
            for found in _re.findall(r"[\w.+-]+@[\w.-]+", _decode(raw) or ""):
                addr = found.strip().lower()
                if addr and addr not in mine:
                    return addr
    return ""


# EVERY PASS USED TO DOWNLOAD THE WHOLE WINDOW, ONE MESSAGE AT A TIME. On
# 2026-11-30 that was 945 fadv emails in raffi127 (Raf forwards ALL Sterling
# mail since 11/05, ~30 a day): BG Check Sync's 8:00 pass took 2h15m (it reads
# the window twice — 30 days here, 45 more in invited_pending), and Lucy 1's
# hourly onboarding pass read the same flood out of lucysterlingreports until
# its 60-minute cap killed it, every hour, all day (exit 142).
#
# A message never changes once it lands, so what we need from it is read ONCE
# and kept on disk, keyed by its IMAP UID. Only UIDs not seen before are
# fetched, a batch per FETCH. UIDVALIDITY changing (Gmail rebuilt the folder)
# throws the whole cache away. The cache keeps the RAW INPUTS to classify, not
# its verdict, so a change to parse.py still applies to every old message.
CACHE_DIR = (Path(__file__).resolve().parents[2] / "output" / "cache"
             / "bg_email")
FETCH_BATCH = 50


def _cache_path(account: str = "") -> Path:
    safe = re.sub(r"[^\w.@-]", "_", (account or ACCOUNT or "unknown").lower())
    return CACHE_DIR / f"{safe}.json"


def _load_cache(uidvalidity: str, account: str = "") -> dict:
    import json
    try:
        data = json.loads(_cache_path(account).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 — missing or torn: start over
        return {}
    if str(data.get("uidvalidity")) != str(uidvalidity):
        return {}
    return data.get("msgs") or {}


def _save_cache(uidvalidity: str, msgs: dict, account: str = "") -> None:
    import json
    try:
        p = _cache_path(account)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"uidvalidity": str(uidvalidity),
                                   "msgs": msgs}), encoding="utf-8")
        os.replace(tmp, p)
    except Exception as e:  # noqa: BLE001 — a cache that won't save costs time, not data
        print(f"[email_source] cache not saved ({type(e).__name__}: {e})")


def _fields(raw: bytes) -> dict:
    """What classify needs from one message — the part that is kept."""
    msg = email.message_from_bytes(raw)
    return {"sender": _decode(msg.get("From", "")),
            "subject": _decode(msg.get("Subject", "")),
            "date": msg.get("Date", ""),
            "body": _best_text(msg),
            "to": str(msg.get("To", "") or ""),
            "xff": str(msg.get("X-Forwarded-For", "") or ""),
            "fwd": _forwarded_from(msg)}


_UID_RE = re.compile(rb"UID (\d+)")


def _fetch_batch(M, uids: List[bytes], connect=None):
    """UID FETCH several messages in ONE round trip. Returns (connection,
    {uid str: raw bytes}). On a transient abort it reconnects and falls back to
    one-at-a-time for this batch, so one bad message still costs only itself."""
    try:
        typ, data = M.uid("FETCH", b",".join(uids), "(UID BODY.PEEK[])")
        got = {}
        for item in data or ():
            if isinstance(item, tuple) and len(item) >= 2:
                m = _UID_RE.search(item[0])
                if m:
                    got[m.group(1).decode()] = item[1]
        return M, got
    except (imaplib.IMAP4.abort, imaplib.IMAP4.error, OSError) as e:
        print(f"[email_source] {type(e).__name__} on a batch of {len(uids)} "
              f"— reconnecting, one at a time")
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass
        M = (connect or _connect)()
        got = {}
        for uid in uids:
            M, raw = _fetch_one(M, uid, uid_mode=True, connect=connect)
            if raw is not None:
                got[uid.decode()] = raw
        return M, got


def read_fields(since_days: int, *, account: str = "", connect=None, need=()):
    """Every fadv email in the window, each downloaded ONCE and then answered
    from disk. Returns (uids oldest first, {uid str: fields}, how many were new).

    `need`: fields the caller cannot do without. A message saved before a field
    existed is downloaded again, once -- icd_onboarding.bg_status shares the
    results inbox's cache file, and its older entries have no "xff", so on
    2026-12-23 every one of Cody's results read as "from no known office".

    `account` + `connect` point it at another inbox (its own cache file). What
    has been read is saved after EVERY batch, so a run that is cut short leaves
    the next one less to do instead of starting over."""
    M = (connect or _connect)()
    try:
        since = (dt.date.today() - dt.timedelta(days=since_days)).strftime("%d-%b-%Y")
        try:
            uidvalidity = (M.response("UIDVALIDITY")[1] or [b""])[0]
            uidvalidity = (uidvalidity or b"").decode() if isinstance(
                uidvalidity, bytes) else str(uidvalidity or "")
        except Exception:  # noqa: BLE001
            uidvalidity = ""
        typ, data = M.uid("SEARCH", None, f'(FROM "{FADV_SENDER}" SINCE {since})')
        uids = sorted((data[0] or b"").split(), key=int)
        cache = _load_cache(uidvalidity, account) if uidvalidity else {}
        # Keep 120 days of what we have read, whatever window THIS caller
        # asked for: the 30- and 45-day readers share one file.
        keep_from = dt.date.today() - dt.timedelta(days=max(since_days, 120))

        def _recent(f):
            try:
                return email.utils.parsedate_to_datetime(
                    f.get("date", "")).date() >= keep_from
            except Exception:  # noqa: BLE001 — undated: keep it
                return True

        def _save():
            if uidvalidity:
                _save_cache(uidvalidity, {u: f for u, f in cache.items()
                                          if _recent(f)}, account)

        missing = [u for u in uids if u.decode() not in cache
                   or any(k not in cache[u.decode()] for k in need)]
        for i in range(0, len(missing), FETCH_BATCH):
            M, got = _fetch_batch(M, missing[i:i + FETCH_BATCH], connect)
            for uid, raw in got.items():
                try:
                    cache[uid] = _fields(raw)
                except Exception as e:  # noqa: BLE001
                    print(f"[email_source] uid {uid} unparseable ({type(e).__name__})")
            _save()
        return uids, cache, len(missing)
    finally:
        try:
            M.logout()
        except Exception:  # noqa: BLE001
            pass


def fetch_events(since_days: int = 30, verbose: bool = True) -> List[BGEvent]:
    """Fetch + parse every fadv background-check email in the window. Returns the
    BGEvents that classify to a real per-candidate status (bulk-invite / auth-code
    emails classify to None and are dropped)."""
    uids, cache, n_new = read_fields(since_days)
    events: List[BGEvent] = []
    skipped = 0
    for uid in uids:
        f = cache.get(uid.decode())
        if f is None:
            skipped += 1
            continue
        ev = parse.classify(f["sender"], f["subject"], f["body"],
                            date=_to_iso(f["date"]), source_id=uid.decode())
        if ev:
            ev.forwarded_to = f["fwd"]
            events.append(ev)
    if verbose:
        print(f"[email_source] {ACCOUNT}: {len(uids)} fadv emails in {since_days} days "
              f"({n_new} new, {len(uids) - n_new} from cache), "
              f"{len(events)} status events parsed"
              + (f", {skipped} unreadable" if skipped else ""))
    return events


def _to_iso(date_hdr: str) -> str:
    """RFC2822 email Date -> sortable ISO string; fall back to the raw header."""
    try:
        d = email.utils.parsedate_to_datetime(date_hdr)
        return d.astimezone(dt.timezone.utc).isoformat()
    except Exception:
        return date_hdr or ""
