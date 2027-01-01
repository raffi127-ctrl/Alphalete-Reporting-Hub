"""Hand the built captainship reports to Gmail over SMTP.

WHY SMTP AND NOT THE GMAIL API (Eve, 2026-07-30). The whole flow moved onto the
mini so the captains stop depending on Eve's laptop happening to be awake. The
mini has alphaletereporting's app password — it mails the Org Sales Board with
it every day — and it does NOT have the gmail.compose OAuth token, which only
ever existed on Eve's box. Seeding that token onto a machine nobody sits at
would mean an interactive consent screen and a live credential transiting the
control Sheet; the app password is already there.

The message that arrives is the same either way: both paths submit the exact
MIME we built. That matters more here than anywhere else in the repo — the
inline images ARE the report, and the reviewed .eml is mailed byte-for-byte
(see run._send_reviewed). Nothing in this module builds or edits a message; it
only carries one.

    from automations.captainship_drafts.mailer import Mailer

    with Mailer() as m:            # one login for all 12
        m.send(msg)               # per-captain failures stay per-captain

A dead connection mid-run reconnects once rather than taking the remaining
captains down with it: twelve messages of a few MB each is exactly the shape of
run where a server-side idle disconnect lands in the middle.
"""
from __future__ import annotations

import hashlib
import imaplib
import smtplib
import ssl
from email.message import Message

from automations.scheduled_6_days_out.email_send import (
    FROM_ADDR, SMTP_HOST, SMTP_PORT, app_password,
)


# 2027-01-01: Lucy 3's Wi-Fi dropped while Starr's report was uploading. With no
# limit the send waited forever, and every later 15-minute check skipped because
# "the last check is still going". Long enough for a 10 MB report on a slow line.
TIMEOUT_S = 300
IMAP_HOST = "imap.gmail.com"


def _ssl_context():
    # certifi's CA bundle — the python.org macOS build ships without system CAs,
    # so a default context fails verification on the mini. Same as
    # org_sales_board.screenshot_email.send.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


def _stamp_id(msg: Message) -> str:
    """The message's own ID, added from its content when it has none, so a send
    whose answer got lost can be looked up afterwards."""
    got = str(msg.get("Message-ID") or "").strip()
    if not got:
        got = f"<{hashlib.sha256(msg.as_bytes()).hexdigest()[:40]}@alphalete>"
        msg["Message-ID"] = got
    return got


def _in_sent(message_id: str) -> bool:
    """Did Gmail already take this message? A connection can die AFTER Gmail
    accepted it, and sending again would mail the captain twice. Raises when it
    can't tell: then the send fails and is reported, never guessed."""
    box = imaplib.IMAP4_SSL(IMAP_HOST, ssl_context=_ssl_context())
    try:
        box.sock.settimeout(60)
        box.login(FROM_ADDR, app_password())
        ok, _ = box.select('"[Gmail]/Sent Mail"', readonly=True)
        if ok != "OK":
            raise RuntimeError("could not open the Sent folder")
        ok, hits = box.search(None, "HEADER", "Message-ID", f'"{message_id}"')
        if ok != "OK":
            raise RuntimeError("could not search the Sent folder")
        return bool(hits and hits[0] and hits[0].split())
    finally:
        try:
            box.logout()
        except Exception:       # noqa: BLE001
            pass


class Mailer:
    """An authenticated Gmail SMTP session, opened on first use."""

    def __init__(self, *, logfn=print):
        self._conn = None
        self._logfn = logfn

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self) -> "Mailer":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _connect(self):
        conn = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=_ssl_context(),
                                timeout=TIMEOUT_S)
        conn.login(FROM_ADDR, app_password())
        self._conn = conn
        return conn

    def close(self) -> None:
        if self._conn is None:
            return
        try:
            self._conn.quit()
        except Exception:       # noqa: BLE001 — a closed socket is not a failure
            pass
        self._conn = None

    # -- the one thing it does --------------------------------------------
    def send(self, msg: Message) -> None:
        """Submit `msg`. Recipients come from its own To/Cc headers.

        A From is filled in only when the message has none — Gmail rejects a
        submission whose sender isn't the account that logged in, and the
        reviewed .eml always carries FROM_ADDR already."""
        if not (msg["From"] or "").strip():
            msg["From"] = FROM_ADDR
        mid = _stamp_id(msg)
        conn = self._conn or self._connect()
        try:
            conn.send_message(msg)
            try:  # delivery ledger: lets a clean send close its own ticket (2026-10-20)
                from automations.shared import delivery_ledger as _dl
                _dl.record("email", str(msg.get("To", "")), detail=str(msg.get("Subject", "")))
            except Exception:  # noqa: BLE001 — never break a send
                pass
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError,
                OSError) as e:
            if (isinstance(e, smtplib.SMTPException) and not isinstance(
                    e, (smtplib.SMTPServerDisconnected,
                        smtplib.SMTPConnectError))):
                raise       # SMTPException IS an OSError: refusals stay refusals
            # Reconnect once. Anything else (a refused recipient, an auth
            # failure) is the caller's to report per captain — retrying it would
            # only produce the same answer more slowly.
            self._logfn("  … SMTP connection dropped — reconnecting")
            # Not close(): quit() on a dead line would wait out the limit again.
            try:
                conn.close()
            except Exception:   # noqa: BLE001
                pass
            self._conn = None
            if _in_sent(mid):
                self._logfn("  … Gmail already had it — not sending twice")
            else:
                self._connect().send_message(msg)
            try:  # delivery ledger: lets a clean send close its own ticket (2026-10-20)
                from automations.shared import delivery_ledger as _dl
                _dl.record("email", str(msg.get("To", "")), detail=str(msg.get("Subject", "")))
            except Exception:  # noqa: BLE001 — never break a send
                pass


def send_one(msg: Message, *, logfn=print) -> None:
    """Mail a single message. For one-off sends; the 12-report run uses Mailer
    so it logs in once."""
    with Mailer(logfn=logfn) as m:
        m.send(msg)
