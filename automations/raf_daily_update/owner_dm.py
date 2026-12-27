"""Raf's DM: the Daily Update + Daily Recruiting Report + Interviewers Report of
the offices he follows, twice a day.

Raf, #lucy-projects 2026-12-22: "Can I get a daily update slack DM'd to [me]
for Vincent and Rashad's recruiting? Every day at 5:30pm and 4:00am please?"

Same report as every other office's Daily Update (run.py: the day's 2nd rounds
off ApplicantStream, same picture), but in a DM, one picture per office, and
WITHOUT the congrats text and leader tags -- those are for the office's team.

  pm slot  5:30 PM CT Mon-Sat  today so far
  am slot  4:00 AM CT Tue-Sun  YESTERDAY, final: BOB calls marked after 5:30 PM
                               are in it (at 4 AM "today" has no interviews)

Raf, same thread, 7:15 AM: "I'll take daily update and daily recruiting report
actually". The second one is the office's section of the Daily Focus workbook
(tab 'Rafael Hidalgo', Current Week beside Last Week), the same picture the
7 PM post uses. That tab is only refilled at 4 AM and 6:30 PM, so each send
refills these offices' sections first; a section that can't be refilled is not
sent (an old picture would read as today's).

Raf, 2026-12-27: "When Lucy sends me the daily focus report can we also have
her send me the interviewers report please? Same communication cadence". The
third one is the interviewers' weekly boxes off Camila's web (interviewers.py).

No 2nd rounds are held on Sundays, so there is no Sunday 5:30 PM / Monday 4 AM.

READ-ONLY on ApplicantStream; the only sheet cells written are the followed
offices' own sections of the Daily Focus tab (never in a dry run). It does not touch Vincent's
own 5 PM post in his channel. An office that fails does not hold the other
one: the good one is sent, the run exits 1 (the wrapper alerts), and a rerun
sends only what is missing.

    python -m automations.raf_daily_update.owner_dm --slot pm            # dry
    python -m automations.raf_daily_update.owner_dm --slot am --post \\
        --channel D087ZGE2B0F                                            # test
    python -m automations.raf_daily_update.owner_dm --slot pm --post     # live
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from typing import Dict, List, Optional, Tuple

from automations.raf_daily_update import interviewers as INT
from automations.raf_daily_update import layout as L
from automations.raf_daily_update import offices as OFF
from automations.raf_daily_update import run as DU

# Raf only (Eve, 2026-12-22).
DM_USERS = "U045Z8N0ZQC"

# (key, owner, ApplicantStream office id). Rashad is NOT in offices.OFFICES:
# that table is the offices with their own 5 PM post, and the Hub card counts
# its entries.
FOLLOWED: Tuple[Tuple[str, str, str], ...] = (
    ("vincent", "Vincent Dodson", OFF.OFFICES["vincent"].office_id),
    ("rashad", "Rashad Reed", "23411"),
)

FOCUS_TAB = "Rafael Hidalgo"
FOCUS_CAPTAINSHIP = "Raf"

STATE = DU.OUT_DIR / "owner_dm.json"
log = DU.log


def report_day(slot: str, now: dt.datetime) -> dt.date:
    """pm = today, am = yesterday (Central)."""
    return now.date() - dt.timedelta(days=1 if slot == "am" else 0)


def header(day: dt.date, slot: str) -> str:
    when = "final" if slot == "am" else "as of 5:30 PM"
    return "*Daily Update \u2014 %s %d/%d* (%s)" % (
        day.strftime("%A"), day.month, day.day, when)


def caption(owner: str, rows: List[dict]) -> str:
    if not rows:
        return "*%s* \u2014 no 2nd rounds" % owner
    return "*%s* \u2014 %s" % (owner, L.summary_line(rows))


def focus_picture(owner: str, day: dt.date, out, refill: bool):
    """Refill one owner's Daily Focus section and draw it. Raises when the
    pull did not come through."""
    import logging
    from automations.recruiting_report import daily_focus, fill, focus_shot
    if refill:
        week = day - dt.timedelta(days=(day.weekday() + 1) % 7)   # its Sunday
        rc, res = daily_focus.run_captainship(
            FOCUS_CAPTAINSHIP,
            argparse.Namespace(only=owner, retry_inaccessible=False,
                               dry_run=False, alt_appstream=False),
            week, logging.getLogger("owner_dm.focus"))
        bad = (list(res.get("inaccessible", [])) + list(res.get("unmapped", []))
               if isinstance(res, dict) else ["no tab"])
        if rc or bad:
            raise RuntimeError("Daily Focus refill did not come through "
                               "(rc=%s, %s)" % (rc, bad))
    sh = fill.open_by_key(daily_focus.DAILY_FOCUS_SPREADSHEET_ID)
    return focus_shot.render_section(sh, FOCUS_TAB, owner, out)


def _load() -> Dict[str, str]:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _mark(k: str) -> None:
    s = _load()
    s[k] = dt.datetime.now().isoformat(timespec="seconds")
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s, indent=1), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slot", choices=("pm", "am"), required=True)
    ap.add_argument("--date", default=None, help="YYYY-MM-DD (default: the slot's day)")
    ap.add_argument("--post", action="store_true", help="send it (default: dry run)")
    ap.add_argument("--channel", default=None,
                    help="send here instead of the DM (tests)")
    ap.add_argument("--force", action="store_true", help="send again")
    args = ap.parse_args(argv)

    day = (dt.date.fromisoformat(args.date) if args.date
           else report_day(args.slot, dt.datetime.now(DU.CENTRAL)))
    log("=== daily update DM | %s | %s | %s ===" % (
        args.slot, day, "POST" if args.post else "DRY-RUN"))
    if day.weekday() == 6 and not args.date:
        log("  Sunday \u2014 no 2nd rounds, nothing to send")
        return 0

    dest = args.channel or DM_USERS
    base = "%s|%s|%s" % (day.isoformat(), args.slot, dest)
    sent = {} if args.force or not args.post else _load()
    failed: List[str] = []
    ready = []                                  # (state key, caption, picture)
    for key, owner, oid in FOLLOWED:
        stem = "owner_dm_%s_%s_%s" % (key, day.isoformat(), args.slot)
        if "%s|%s" % (base, key) not in sent:
            try:
                rows = L.build_rows(DU._harvest_with_retry(day, oid))
                image = None
                if any(r["status"] != L.NO_SHOW for r in rows):
                    from automations.raf_daily_update.render import render
                    image = render(rows, DU.OUT_DIR / (stem + ".png"),
                                   "%s \u2014 Daily Update %d/%d"
                                   % (owner, day.month, day.day))
                ready.append((key, caption(owner, rows), image))
            except Exception as e:  # noqa: BLE001 -- never holds the others
                log("  !! %s Daily Update failed (%s: %s)"
                    % (owner, type(e).__name__, e))
                failed.append("%s Daily Update" % owner)
        if "%s|%s-focus" % (base, key) not in sent:
            try:
                image = focus_picture(owner, day, DU.OUT_DIR / (stem + "_focus.png"),
                                      refill=args.post)
                ready.append((key + "-focus",
                              "*%s* \u2014 Daily Recruiting Report" % owner, image))
            except Exception as e:  # noqa: BLE001
                log("  !! %s Daily Recruiting Report failed (%s: %s)"
                    % (owner, type(e).__name__, e))
                failed.append("%s Daily Recruiting Report" % owner)
        if "%s|%s-interviewers" % (base, key) not in sent:
            try:
                text, image = INT.report(owner, day,
                                         DU.OUT_DIR / (stem + "_interviewers.png"))
                ready.append((key + "-interviewers", text, image))
            except Exception as e:  # noqa: BLE001
                log("  !! %s Interviewers Report failed (%s: %s)"
                    % (owner, type(e).__name__, e))
                failed.append("%s Interviewers Report" % owner)
    for _k, text, image in ready:
        log("  %s | image: %s" % (text, image))

    if args.post and ready:
        _send(ready, day, args.slot, args.channel, base,
              with_header="%s|header" % base not in sent)
    elif args.post and not failed:
        log("  already sent \u2014 not again")
    if failed:
        log("  FAILED: %s" % ", ".join(failed))
        return 1
    return 0


def _send(ready, day: dt.date, slot: str, channel: Optional[str], base: str,
          with_header: bool) -> None:
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    ch = channel or client.conversations_open(users=DM_USERS)["channel"]["id"]
    if with_header:
        client.chat_postMessage(channel=ch, text=header(day, slot))
        _mark("%s|header" % base)
    for key, text, image in ready:
        if image is None:
            client.chat_postMessage(channel=ch, text=text)
        else:
            res = smp.post_reply_with_image(
                image, comment=text, today=day, channel_id=ch, top_level=True,
                mirror=False, file_name=image.name)
            if not res.get("ok"):
                raise RuntimeError("%s: Slack did not take the picture" % text)
            time.sleep(4)      # uploads show up late; keeps the pictures in order
        _mark("%s|%s" % (base, key))
        log("  sent %s" % key)


if __name__ == "__main__":
    raise SystemExit(main())
