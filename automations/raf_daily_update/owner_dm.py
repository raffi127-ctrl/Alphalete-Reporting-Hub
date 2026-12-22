"""Raf's DM: the Daily Update of the offices he follows, twice a day.

Raf, #lucy-projects 2026-12-22: "Can I get a daily update slack DM'd to [me]
for Vincent and Rashad's recruiting? Every day at 5:30pm and 4:00am please?"

Same report as every other office's Daily Update (run.py: the day's 2nd rounds
off ApplicantStream, same picture), but in a DM, one picture per office, and
WITHOUT the congrats text and leader tags -- those are for the office's team.

  pm slot  5:30 PM CT Mon-Sat  today so far
  am slot  4:00 AM CT Tue-Sun  YESTERDAY, final: BOB calls marked after 5:30 PM
                               are in it (at 4 AM "today" has no interviews)

No 2nd rounds are held on Sundays, so there is no Sunday 5:30 PM / Monday 4 AM.

READ-ONLY on ApplicantStream and writes no sheet. It does not touch Vincent's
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

from automations.raf_daily_update import layout as L
from automations.raf_daily_update import offices as OFF
from automations.raf_daily_update import run as DU

# Raf + Eve: every DM from Lucy to an owner includes Eve, so a reply is seen.
DM_USERS = "U045Z8N0ZQC,U088E2KJEV8"

# (key, owner, ApplicantStream office id). Rashad is NOT in offices.OFFICES:
# that table is the offices with their own 5 PM post, and the Hub card counts
# its entries.
FOLLOWED: Tuple[Tuple[str, str, str], ...] = (
    ("vincent", "Vincent Dodson", OFF.OFFICES["vincent"].office_id),
    ("rashad", "Rashad Reed", "23411"),
)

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
    sent = {} if args.force else _load()
    todo = [f for f in FOLLOWED if "%s|%s" % (base, f[0]) not in sent]
    if args.post and not todo:
        log("  already sent \u2014 not again")
        return 0

    failed: List[str] = []
    ready = []
    for key, owner, oid in (todo if args.post else FOLLOWED):
        try:
            rows = L.build_rows(DU._harvest_with_retry(day, oid))
        except Exception as e:  # noqa: BLE001
            log("  !! %s failed (%s: %s)" % (owner, type(e).__name__, e))
            failed.append(owner)
            continue
        image = None
        if any(r["status"] != L.NO_SHOW for r in rows):
            from automations.raf_daily_update.render import render
            image = render(rows, DU.OUT_DIR / ("owner_dm_%s_%s_%s.png"
                                               % (key, day.isoformat(), args.slot)),
                           "%s \u2014 Daily Update %d/%d" % (owner, day.month, day.day))
        log("  %s | image: %s" % (caption(owner, rows), image))
        ready.append((key, owner, rows, image))

    if args.post and ready:
        _send(ready, day, args.slot, args.channel, base,
              with_header=args.force or "%s|header" % base not in sent)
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
    for key, owner, rows, image in ready:
        text = caption(owner, rows)
        if image is None:
            client.chat_postMessage(channel=ch, text=text)
        else:
            res = smp.post_reply_with_image(
                image, comment=text, today=day, channel_id=ch, top_level=True,
                mirror=False, file_name=image.name)
            if not res.get("ok"):
                raise RuntimeError("%s: Slack did not take the picture" % owner)
            time.sleep(4)      # uploads show up late; keeps the offices in order
        _mark("%s|%s" % (base, key))
        log("  sent %s" % owner)


if __name__ == "__main__":
    raise SystemExit(main())
