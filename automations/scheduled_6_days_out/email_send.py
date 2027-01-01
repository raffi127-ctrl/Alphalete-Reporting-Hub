"""Email the full-captainship Scheduled 6 days out PNG to each team.

Sends from alphaletereporting@gmail.com over Gmail SMTP (SSL, port 465) using a
Gmail **App Password** — NOT the account's normal password. The app password is
read from a gitignored file (or env var), never hardcoded:

  ~/.config/recruiting-report/gmail-app-password   (one line, the 16-char pwd)
  or env var  ALPHALETE_REPORTING_GMAIL_APP_PASSWORD

The app password needs 2-Step Verification enabled on alphaletereporting@ and is
generated at myaccount.google.com → Security → App passwords. That file lives
OUTSIDE the repo and is never committed.

Recipient lists live here in code (Eve manages them directly). The signature is
appended in the body (Gmail's web-UI signature does NOT apply to programmatic
sends, so we build it ourselves).
"""
from __future__ import annotations

import io
import os
import smtplib
import ssl
import tempfile
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path
from typing import List, Optional

from PIL import Image, ImageDraw

FROM_ADDR = "alphaletereporting@gmail.com"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465

_APP_PW_FILE = Path.home() / ".config" / "recruiting-report" / "gmail-app-password"
_APP_PW_ENV = "ALPHALETE_REPORTING_GMAIL_APP_PASSWORD"

# Recipient lists per captainship. Eve edits these directly when a group member
# changes — no Gmail contact-group resolution (programmatic sends can't expand a
# Gmail group name; they need explicit addresses).
# Team -> the contact group in alphaletereporting's Contacts that IS the real
# list (Eve, 2026-07-30). Both are shared with other reports: 'Raf's Captain
# Team' also feeds the Org Sales Board email and Rafael's captainship report,
# 'Starr's Captainship' also feeds Starr's. Editing either moves all of them.
# RECIPIENTS below is only the fallback if the group can't be read.
GROUPS: dict[str, str] = {
    "raf": "Raf's Captain Team",
    "starr": "Starr's Captainship",
}


def recipients_for(team: str, *, logfn=print) -> List[str]:
    """The team's live list: its contact group, else the RECIPIENTS fallback
    with a loud warning. Never raises — a Contacts outage must not stop the
    morning send."""
    group = GROUPS.get(team)
    if group:
        try:
            from automations.shared.contacts_auth import expand_groups
            emails, missing = expand_groups([group])
            if emails and not missing:
                return emails
            logfn(f"  ⚠ {team}: contact group {group!r} "
                  f"{'not found' if missing else 'is empty'} — using the "
                  f"RECIPIENTS fallback in email_send.py")
        except Exception as e:                    # noqa: BLE001
            logfn(f"  ⚠ {team}: couldn't read Contacts ({type(e).__name__}: "
                  f"{e}) — using the RECIPIENTS fallback in email_send.py")
    return list(RECIPIENTS.get(team, []))


RECIPIENTS: dict[str, List[str]] = {
    "raf": [
        # OUT 2026-08-19, two-week zero rule (same removal as
        # captainship_drafts.config.RECIPIENTS and the live Contacts
        # group): Benjamin Burden, Edgar Muniz II.
        "andrew.sanborn07@gmail.com", "Ayakhafaji02@gmail.com",
        # Benjamin Burden: bgsu.edu was his university address; his contact
        # card carries the gmail. Synced 2026-07-30 with the captainship list.
        "codycannon1993@gmail.com",
        "cywadeambient@gmail.com", "dylanjtwaddle@gmail.com",
        "m.hammad.malikk@gmail.com",
        "haythamnagi1@gmail.com", "doverjacob94@gmail.com",
        "Loganjoseph81@yahoo.com", "Palace.kash@gmail.com",
        # Kiarri McBroom + Preppie Olison dropped 2026-07-30: they are not in
        # "Raf's Captain Team", and that group is now the list.
        "maudmiller4@gmail.com",
        "Zenithzenith2099@gmail.com", "niitagoe4@gmail.com",
        "raffi127@gmail.com",
        "rashadreed715@gmail.com", "salikmallick6@gmail.com",
        # IN 2026-10-27 (Eve): Omar Mohamad (Kalkan, 24153, promoted out of
        # Salik/Hammad) joins Raf's captainship. Live group updated same day.
        "oomohamad98@gmail.com",
        # IN 2026-11-24 (Raf mail "add him to my captainship report", Eve OK):
        # Hasan Salame (Ascend Elite, ATT Fiber, promoted out of Haytham).
        "hsalame1124@gmail.com",
        # OUT 2026-08-20 (Eve): Steve McElwee — not in Rafael's captainship.
        # Same removal as captainship_drafts.config.RECIPIENTS and the live
        # "Raf's Captain Team" group.
        "trang.lecanavan@gmail.com",
        "kesslerzadrian@gmail.com",
        # OUT 2026-10-05 (Eve): Nuri Burgos moved to Chan's captainship —
        # same removal as captainship_drafts.config.RECIPIENTS and the live
        # "Raf's Captain Team" group.
        # IN 2026-09-24: Shealey Miller + Angel Padilla — same add as
        # captainship_drafts.config.RECIPIENTS and the live group.
        "miller10xbusiness@gmail.com", "padilla10x2001@gmail.com",
    ],
    "starr": [
        # OUT 2026-08-19, two-week zero rule: Jason Strid.
        # Added 2026-07-30 to match "Starr's Captainship".
        "adreyb15@gmail.com", "nataliagwarda@gmail.com",
        "iraffi127@icloud.com",
        "dylanjtwaddle@gmail.com", "maudmiller4@gmail.com",
        # OUT 2026-12-18 (Eve): JC Pascual, office 22976 closed.
        "milly.vinceremarketing@gmail.com", "omniamanagementinc@gmail.com",
        # OUT 2026-08-25, two-week zero rule: William Sassenberg.
        "raffi127@gmail.com", "starr.novamanagement@gmail.com",
        # IN 2026-11-05 (Starr): Miguel Zaragoza, same add as
        # captainship_drafts.config.RECIPIENTS and the live group. Juan Botero
        # Berrio came off Starr's the same day (he was never on this list).
        "nobilismarketinggroup@gmail.com",
    ],
}

# Eve's signature is BUILT here: her photo (circular) on the left + text on the
# right. We build it instead of using Gmail's stored signature because that only
# applies when composing in the web UI, not over SMTP. The photo lives in the
# package so the report doesn't depend on a file in Downloads.
PHOTO_IMG = Path(__file__).resolve().parent / "assets" / "eve_photo.png"
PHOTO_DISPLAY_PX = 84    # rendered size in the email
PHOTO_EMBED_PX = 200     # embedded resolution (crisp on retina, small file)

_SIG_NAME = "Evelyn Sobrino"
_SIG_TITLE = "Virtual Assistant, Alphalete Marketing"
# Two addresses since 2026-08-21 (Eve): the one people should REPLY to is
# eve@alphaletemarketing.com; alphaletereporting@ is the account these
# automated emails are actually SENT FROM, kept visible so a reply to either
# one reaches her. The emojis are plain unicode (escaped so this file stays
# ASCII) — no extra CID to embed, and they render wherever the rest does.
_SIG_EMAIL = "eve@alphaletemarketing.com"
_SIG_EMAIL_ALT = "alphaletereporting@gmail.com"
_SIG_NAME_EMOJI = "\U0001F338"    # cherry blossom, before her name
_SIG_TITLE_EMOJI = "\U0001F43A"   # wolf, after the title
_SIG_MAIL_EMOJI = "\u2709\ufe0f"      # envelope, before the work address
_SIG_ALT_EMOJI = "\U0001F310"     # globe, before the reporting address

# Plain-text fallback only (clients that don't render HTML/images).
# The name/title/emails on their own, so a report that signs off with other
# wording ("Kind regards" on the captainship drafts) reuses the same details.
_SIGNATURE_TEXT_BODY = (
    f"{_SIG_NAME}\n{_SIG_TITLE}\n{_SIG_EMAIL}\n{_SIG_EMAIL_ALT}"
)
_SIGNATURE_TEXT = "Best,\n\n" + _SIGNATURE_TEXT_BODY


def _circular_photo_png(path: Path, px: int) -> bytes:
    """Resize `path` to px×px and crop to a circle (transparent corners), so the
    photo renders round in every client — not just ones that honor CSS
    border-radius. Returns PNG bytes."""
    im = Image.open(path).convert("RGBA").resize((px, px), Image.LANCZOS)
    mask = Image.new("L", (px, px), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, px, px), fill=255)
    im.putalpha(mask)
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _signature_html(cid_photo: str) -> str:
    """Photo (left) + name/title/email (right), as an email-safe table."""
    d = PHOTO_DISPLAY_PX
    return (
        '<table cellpadding="0" cellspacing="0" border="0"><tr>'
        f'<td valign="middle"><img src="cid:{cid_photo[1:-1]}" width="{d}" '
        f'height="{d}" style="display:block;border-radius:50%"/></td>'
        '<td valign="middle" style="padding-left:14px;'
        'font-family:Arial,Helvetica,sans-serif">'
        f'<div style="font-size:16px;font-weight:bold;color:#000">'
        f'{_SIG_NAME_EMOJI} {_SIG_NAME}</div>'
        f'<div style="font-size:13px;color:#555">'
        f'{_SIG_TITLE} {_SIG_TITLE_EMOJI}</div>'
        f'<div style="font-size:13px">{_SIG_MAIL_EMOJI} '
        f'<a href="mailto:{_SIG_EMAIL}" '
        f'style="color:#1a73e8;text-decoration:none">{_SIG_EMAIL}</a></div>'
        f'<div style="font-size:13px">{_SIG_ALT_EMOJI} '
        f'<a href="mailto:{_SIG_EMAIL_ALT}" '
        f'style="color:#1a73e8;text-decoration:none">{_SIG_EMAIL_ALT}</a></div>'
        '</td></tr></table>'
    )


class EmailSendError(RuntimeError):
    pass


def app_password() -> str:
    """Read the Gmail app password from env or the gitignored file. Spaces (the
    way Google displays the 16-char password, in 4 groups) are stripped."""
    raw = os.environ.get(_APP_PW_ENV, "")
    if not raw and _APP_PW_FILE.exists():
        raw = _APP_PW_FILE.read_text(encoding="utf-8-sig")
    pw = "".join(raw.split())  # drop all whitespace, incl the display spaces
    if not pw:
        raise EmailSendError(
            f"No Gmail app password found. Save it to {_APP_PW_FILE} (one line) "
            f"or set {_APP_PW_ENV}. It must be an App Password for {FROM_ADDR} "
            "(needs 2-Step Verification on that account). Never commit it."
        )
    return pw


def build_message(subject: str, png_path: Path,
                  to_addrs: List[str]) -> EmailMessage:
    """Build an HTML email with the captainship PNG inline in the body, then
    'Best,' and Eve's signature (circular photo + text). Both images are
    embedded inline (CID). A plain-text alternative is included for clients
    that can't render HTML."""
    if not PHOTO_IMG.exists():
        raise EmailSendError(
            f"Signature photo not found at {PHOTO_IMG}. Put Eve's photo there "
            "(see assets/eve_photo.png).")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = FROM_ADDR
    msg["To"] = ", ".join(to_addrs)

    msg.set_content(
        "This report is best viewed in an HTML email client.\n\n"
        + _SIGNATURE_TEXT
    )

    cid_report = make_msgid()   # includes angle brackets
    cid_photo = make_msgid()
    html = (
        "<div style=\"font-family:Arial,Helvetica,sans-serif;font-size:14px;"
        "color:#000\">"
        f'<img src="cid:{cid_report[1:-1]}" '
        'style="max-width:100%;border:1px solid #ddd"/><br><br>'
        "Best,<br><br>"
        f"{_signature_html(cid_photo)}"
        "</div>"
    )
    msg.add_alternative(html, subtype="html")

    html_part = msg.get_payload()[1]
    html_part.add_related(png_path.read_bytes(),
                          maintype="image", subtype="png", cid=cid_report)
    html_part.add_related(_circular_photo_png(PHOTO_IMG, PHOTO_EMBED_PX),
                          maintype="image", subtype="png", cid=cid_photo)
    return msg


def send(team: str, png_path: Path, subject: str,
         dry_run: bool = False, test_to: Optional[str] = None) -> dict:
    """Send the team's email.

    dry_run: build the message, write it to a .eml for inspection, and DON'T
             send (returns the recipient list + subject).
    test_to: send for real but ONLY to this single address (safe live test
             before blasting the whole group).
    """
    team = team.lower()
    if team not in RECIPIENTS:
        raise EmailSendError(f"Unknown team {team!r} (expected raf/starr).")
    to_addrs = [test_to] if test_to else recipients_for(team)

    msg = build_message(subject, png_path, to_addrs)

    if dry_run:
        eml = Path(tempfile.gettempdir()) / f"scheduled_6days_{team}.eml"
        eml.write_bytes(bytes(msg))
        return {"dry_run": True, "team": team, "subject": subject,
                "to_count": len(to_addrs), "to": to_addrs, "eml": str(eml)}

    pw = app_password()
    ctx = ssl.create_default_context()
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ctx,
                              timeout=300) as s:
            s.login(FROM_ADDR, pw)
            s.send_message(msg)
            try:  # delivery ledger: lets a clean send close its own ticket (2026-10-20)
                from automations.shared import delivery_ledger as _dl
                _dl.record("email", str(msg.get("To", "")), detail=str(msg.get("Subject", "")))
            except Exception:  # noqa: BLE001 — never break a send
                pass
    except smtplib.SMTPAuthenticationError as e:
        raise EmailSendError(
            "Gmail rejected the login. Check that the app password is correct "
            f"and 2-Step Verification is on for {FROM_ADDR}. ({e})") from e
    return {"sent": True, "team": team, "subject": subject,
            "to_count": len(to_addrs), "to_sample": to_addrs[:3]}
