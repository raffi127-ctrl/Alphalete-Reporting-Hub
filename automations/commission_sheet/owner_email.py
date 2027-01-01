"""Weekly "your commission sheet is ready" email to each owner (Maud 2026-12-07).

Sent Wednesday 1 AM (Lucy 4, right after Tuesday night's build), from
alphaletereporting@gmail.com over Gmail SMTP — same app password as the other
owner mails (scheduled_6_days_out.email_send). One email per owner per week
(SENT_STATE), so the Wednesday syncs can send a late one when Tableau was late
without ever sending twice.

  To  OWNERS[owner]["to"]        (Hammad: Hammad + Salik)
  CC  OWNERS[owner]["cc"] + Maud (owner_pct.ALWAYS_CC; Raf dropped 12/16)

Body (Maud 12/7): link to the week's sheet, the how-it-works Loom, submit
Payroll by Wednesday noon, issues / changes -> Maudy.

The sheet is shared (writer, no Google notice) with the "to" addresses that
can't already open it — e.g. Vincent, whose folder sits in Rashad's.

    python -m automations.commission_sheet.owner_email --owner "Cyrus Wade" \\
        --sheet <id> --sample      # only Maud, subject tagged [APPROVAL]
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import smtplib
import ssl
import sys
from email.message import EmailMessage
from email.utils import make_msgid
from pathlib import Path

from automations.commission_sheet import owner_pct as O

LOOM = "https://www.loom.com/share/015e422aca7e4c49ab79af2f781eb629"
#: org owners (Downline) get their own Loom and no PNL line (Maud 12/7)
LOOM_ORG = "https://www.loom.com/share/66d9c2c78156439ea058b6550b755d11"
SENT_STATE = Path.home() / ".config" / "recruiting-report" / "owner_comm_emails.json"
SAMPLE_TO = O.ALWAYS_CC                     # Maud: the approval copy


def sheet_url(sheet_id):
    return f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit"


def first_names(owner):
    return O.OWNERS.get(owner, {}).get("hello") or owner.split()[0]


def build(owner, sheet_id, sheet_title, sunday, sample=False, totals=None):
    """EmailMessage (no From/To yet) + (to, cc)."""
    c = O.OWNERS[owner]
    we = f"{sunday.month}/{sunday.day}"
    subject = f"Commission Sheet ready — WE {we} — {owner}"
    if sample:
        subject = "[APPROVAL] " + subject
    link = sheet_url(sheet_id)
    e = html.escape
    org = bool(c.get("org"))
    loom = LOOM_ORG if org else LOOM
    pct_line = ("Everyone starts at 35% — update each rep's % and add any Training or Regular "
                "Bonus on the sheet." + ("" if org else " Your PNL updates from it."))
    rev, pay = totals or ("", "")
    money = lambda v: f"${v:,.2f}" if isinstance(v, (int, float)) else (str(v) or "—")
    body = f"""
<p>Hi {e(first_names(owner))},</p>
<p>Your commission sheet for the week ending <b>{we}</b> is ready:<br>
<a href="{link}"><b>{e(sheet_title)}</b></a></p>
<table style="border-collapse:collapse;font-size:14px;margin:6px 0 10px">
  <tr><td style="padding:4px 14px 4px 0">Total Revenue Brought In</td>
      <td style="padding:4px 0;text-align:right"><b>{money(rev)}</b></td></tr>
  <tr><td style="padding:4px 14px 4px 0">Total Estimated Payroll</td>
      <td style="padding:4px 0;text-align:right"><b>{money(pay)}</b></td></tr>
</table>
<ul>
  <li><b>How it works (Loom):</b> <a href="{loom}">{loom}</a></li>
  <li>{e(pct_line)}</li>
  <li><b>Please submit Payroll by Wednesday at 12 PM (noon).</b></li>
  <li>If you have an issue or need something changed, reach out to <b>Maudy</b>.</li>
</ul>
<p>Thank you!<br>Alphalete Reporting</p>"""
    text = (f"Hi {first_names(owner)},\n\nYour commission sheet for the week ending {we} "
            f"is ready: {link}\n\nTotal Revenue Brought In: {money(rev)}\n"
            f"Total Estimated Payroll: {money(pay)}\n\n- How it works (Loom): {loom}\n"
            f"- {pct_line}\n"
            "- Please submit Payroll by Wednesday at 12 PM (noon).\n"
            "- If you have an issue or need something changed, reach out to Maudy.\n\n"
            "Thank you!\nAlphalete Reporting\n")
    msg = EmailMessage()
    msg["Subject"] = subject
    msg.set_content(text)
    msg.add_alternative('<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px">'
                        + body + "</div>", subtype="html")
    if sample:
        return msg, list(SAMPLE_TO), []
    to = list(c["to"])
    cc = []
    for a in list(c.get("cc", [])) + list(O.ALWAYS_CC):
        if a.lower() not in {x.lower() for x in to + cc}:
            cc.append(a)
    return msg, to, cc


def sheet_totals(sh):
    """(Total Revenue Brought In, Total Estimated Payroll = Final Pay total) from
    the payout tab's TOTAL row, read when the email goes out (so owner edits count)."""
    pv = sh.worksheet(O.P.TAB_PAYOUT).get_values(value_render_option="UNFORMATTED_VALUE")
    h = [str(x).strip() for x in pv[0]]
    for r in pv[1:]:
        if r and str(r[0]).strip().upper() == "TOTAL":
            r = list(r) + [""] * len(h)
            return r[h.index("Revenue Brought In")], r[h.index("Final Pay")]
    return "", ""


def share_with_owner(sheet_id, emails, log=print):
    """Give the owner edit access to this sheet when they can't open it yet."""
    from automations.commission_sheet.drive_auth import service
    svc = service()
    have = {p.get("emailAddress", "").lower() for p in svc.permissions().list(
        fileId=sheet_id, fields="permissions(emailAddress)",
        supportsAllDrives=True).execute()["permissions"]}
    for a in emails:
        if a.lower() not in have:
            body = {"type": "user", "role": "writer", "emailAddress": a}
            try:
                svc.permissions().create(fileId=sheet_id, sendNotificationEmail=False,
                                         supportsAllDrives=True, body=body).execute()
            except Exception as e:                 # noqa: BLE001
                # no Google account on that address (e.g. Yahoo): Google only
                # allows sharing with an invite email
                if "Notify people" not in str(e):
                    raise
                svc.permissions().create(fileId=sheet_id, sendNotificationEmail=True,
                                         supportsAllDrives=True, body=body).execute()
            log(f"   shared the sheet with {a} (couldn't open it)")


def _send(msg, to, cc, log=print):
    from automations.scheduled_6_days_out.email_send import (FROM_ADDR, SMTP_HOST,
                                                             SMTP_PORT, app_password)
    msg["From"] = f"Alphalete Reporting <{FROM_ADDR}>"
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Message-ID"] = make_msgid(domain="alphalete.report")
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:                              # noqa: BLE001
        ctx = ssl.create_default_context()
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ctx,
                          timeout=300) as conn:
        conn.login(FROM_ADDR, app_password())
        conn.send_message(msg, from_addr=FROM_ADDR, to_addrs=to + cc)
    log(f"   emailed {msg['Subject']!r} to {', '.join(to)}" + (f"  cc {', '.join(cc)}" if cc else ""))


def _sent():
    return json.loads(SENT_STATE.read_text()) if SENT_STATE.exists() else {}


def send_week(owner, sheet_id, sunday, log=print, sample=False):
    """Email the owner once for this week. Returns True if sent (or already sent)."""
    key = f"{owner}|{sunday.isoformat()}"
    state = _sent()
    if not sample and key in state:
        log(f"   email already sent {state[key]}")
        return True
    if not O.OWNERS.get(owner, {}).get("to"):
        log(f"   no email address for {owner} — not emailed")
        return False
    from automations.commission_sheet.owner_pct import open_by_key
    sh = open_by_key(sheet_id)
    title = sh.title
    totals = sheet_totals(sh)
    if not sample:
        share_with_owner(sheet_id, O.OWNERS[owner]["to"], log)
    msg, to, cc = build(owner, sheet_id, title, sunday, sample=sample, totals=totals)
    _send(msg, to, cc, log)
    if not sample:
        state[key] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        SENT_STATE.parent.mkdir(parents=True, exist_ok=True)
        SENT_STATE.write_text(json.dumps(state, indent=1))
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--owner", required=True)
    ap.add_argument("--sheet", required=True, help="commission sheet id")
    ap.add_argument("--sample", action="store_true", help="only Maud, [APPROVAL]")
    a = ap.parse_args(argv)
    from automations.commission_sheet.owner_pct import open_by_key
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2})\b", open_by_key(a.sheet).title)
    sunday = dt.date(2000 + int(m.group(3)), int(m.group(1)), int(m.group(2)))
    send_week(a.owner, a.sheet, sunday, sample=a.sample)
    return 0


if __name__ == "__main__":
    sys.exit(main())
