"""Lucy 3 sends today's org sales to the page on Raf's Mac.

Megan 2026-12-29: "then build out Raf's". That Mac has no Google login, so the
numbers go to it as an office job, which it asks for every 3 minutes from 7am
to 10pm. Lucy 3 because she already holds the relay's admin key.

RIDES ON chrome_state. The relay's own list of job kinds is pasted into Apps
Script by hand and refuses a new one, so `sales_screen` travels in the payload
of a read-only kind it already allows (as apex_week's `status_only` does).

    python -m automations.lucy_screens.raf_screen --now    # send right away
    python -m automations.lucy_screens.raf_screen --off    # take the page down
"""
import datetime as dt
import json
import sys
import time
from typing import Optional

from automations.lucy_screens import feeds

OFFICE = "raf"
KIND = "chrome_state"
SENT = feeds.REPO / "output" / "lucy_screens" / "raf_sent.json"
HOURS = (7, 22)          # office_jobs.HOURS: outside them his Mac never asks
CHANGED_EVERY = 600      # numbers moved: at most every 10 minutes
SAME_EVERY = 3600        # nothing moved: hourly, so "as of" stays honest
UNANSWERED = 7200        # his Mac is off: don't pile jobs up for it to wade through


def due(data: Optional[dict], sent: dict, now: float) -> bool:
    if data is None or not HOURS[0] <= dt.datetime.fromtimestamp(now).hour < HOURS[1]:
        return False
    same = sent.get("day") == data["day"] and sent.get("got") == data["got"]
    return now - sent.get("when", 0) >= (SAME_EVERY if same else CHANGED_EVERY)


def _queue(payload: dict) -> str:
    from automations.icd_onboarding.arm import _call
    out = _call({"office_job_enqueue": {"office": OFFICE, "kind": KIND, "mode": "live",
                                        "payload": {"sales_screen": payload}}})
    if not out.get("ok"):
        raise RuntimeError("relay refused the sales screen job: %s" % out.get("error"))
    return str(out["job_id"])


def _answered(job_id: str) -> bool:
    from automations.office_admin.relay_client import job_status
    return bool(job_status(OFFICE, job_id).get("answered"))


def send(now: Optional[float] = None, force: bool = False) -> bool:
    now = now or time.time()
    try:
        sent = json.loads(SENT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sent = {}
    if not force and now - sent.get("when", 0) < CHANGED_EVERY:
        return False        # before the sales read: most ticks stop here
    data = feeds.sales(now)
    if data is None or not (force or due(data, sent, now)):
        return False
    if not force and now - sent.get("when", 0) < UNANSWERED and not _answered(sent["job"]):
        return False
    job = _queue({"day": data["day"], "at": data["at"], "got": data["got"]})
    SENT.parent.mkdir(parents=True, exist_ok=True)
    SENT.write_text(json.dumps({"when": now, "job": job, "day": data["day"],
                                "got": data["got"]}), encoding="utf-8")
    return True


if __name__ == "__main__":
    if "--off" in sys.argv:
        print("queued:", _queue({"off": True}))
    elif "--now" in sys.argv:
        print("sent" if send(force=True) else "no sales could be read")
    else:
        print(__doc__)
