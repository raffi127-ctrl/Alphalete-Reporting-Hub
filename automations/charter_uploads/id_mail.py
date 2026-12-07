"""Find the day's ID email in reception's inbox and pull its CamScanner link.

Alisson emails alphaletereception@ after orientation: subject like
"IDS 12-7-26 .pdf", body carrying a link.camscanner.com link (12/7, 14:15).
It is "the ID email" when it arrived TODAY, carries a CamScanner link, and its
subject says ID/IDS. A second batch the same day (late adds) is a second email;
each one is returned, oldest first, so both get worked.

Reads with reception's own Gmail token (slack_skool_email.gmail_reception),
read-only use of it.
"""
from __future__ import annotations

import base64
import datetime as dt
import re
from dataclasses import dataclass
from typing import List

LINK = re.compile(r"https?://[^\s\"<>']*camscanner[^\s\"<>']*", re.I)
ID_SUBJECT = re.compile(r"\bIDS?\b", re.I)
SUBJECT_DATE = re.compile(r"\b(\d{1,2})[-./](\d{1,2})[-./](\d{2,4})\b")


@dataclass
class IdMail:
    msg_id: str
    subject: str
    received: dt.datetime
    link: str
    batch: bool = True     # the day's batch (vs one late ID for an old cohort)

    @property
    def key(self) -> str:
        """A folder name for this email's pages: the link's own code."""
        return re.sub(r"[^A-Za-z0-9]", "", self.link.rstrip("/").split("/")[-1])


def is_batch(subject: str, day: dt.date) -> bool:
    """Is this the DAY'S batch? A subject carrying another date is not
    ("GAGE ID 12-2-26 12.22.pdf" came in 12/7 at 10:17 -- one person from the
    12/2 cohort). It still gets read (its person may be owed an ID); it just
    does not count as "today's email is in" for the 2pm text."""
    m = SUBJECT_DATE.search(subject or "")
    if not m:
        return True
    mo, d, y = (int(x) for x in m.groups())
    y = y + 2000 if y < 100 else y
    try:
        return dt.date(y, mo, d) == day
    except ValueError:
        return True


def _texts(payload) -> str:
    out = []

    def walk(p):
        d = (p.get("body") or {}).get("data")
        if d and (p.get("mimeType") or "").startswith("text/"):
            out.append(base64.urlsafe_b64decode(d).decode("utf-8", "replace"))
        for c in p.get("parts") or []:
            walk(c)
    walk(payload)
    return " ".join(out)


def is_id_mail(subject: str, received: dt.datetime, day: dt.date,
               body: str) -> str:
    """The CamScanner link when this is `day`'s ID email, else ''."""
    if received.date() != day or not ID_SUBJECT.search(subject or ""):
        return ""
    links = LINK.findall(body or "")
    return links[0] if links else ""


def todays(day: dt.date | None = None) -> List[IdMail]:
    from automations.slack_skool_email import gmail_reception as G
    day = day or dt.date.today()
    svc = G._service()
    res = svc.users().messages().list(
        userId="me", q="camscanner newer_than:2d", maxResults=20).execute()
    found = []
    for m in res.get("messages", []):
        msg = svc.users().messages().get(userId="me", id=m["id"],
                                         format="full").execute()
        heads = {h["name"].lower(): h["value"]
                 for h in msg["payload"].get("headers", [])}
        received = dt.datetime.fromtimestamp(int(msg["internalDate"]) / 1000)
        link = is_id_mail(heads.get("subject", ""), received, day,
                          _texts(msg["payload"]))
        if link:
            subj = heads.get("subject", "")
            found.append(IdMail(m["id"], subj, received, link,
                                batch=is_batch(subj, day)))
    return sorted(found, key=lambda x: x.received)
