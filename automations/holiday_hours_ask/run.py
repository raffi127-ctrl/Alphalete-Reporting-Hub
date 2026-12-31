"""Holiday hours check: Lucy asks each ECO owner, three days ahead, if their hours change.

WHY (Megan 2026-12-31): on Christmas Eve and New Year's Eve whole offices went
out about two hours early. Lucy only posts boards and call-outs inside each
office's field hours, so she sat silent while reps texted "Wake up Lucy" --
Aiden's office had 34 of 42 reps knocking before her 1:00 PM start, and Nico
asked for a noon start the same morning. "We should set up a message to go to
the ICD DM 3 days prior to major holidays to ask if their hours are changing
so we can adjust lucy."

WHAT IT DOES
  Once a day (10:00 AM on the Lucy that runs it). If a holiday in HOLIDAYS
  starts in DAYS_AHEAD days, every owner with a live ECO office gets ONE
  message from Lucy in their group DM (owner + helpers + Megan + Eve): are the
  hours changing, reply with the start and end time. One per OWNER, not per
  office -- an owner with two offices gets one question.

  A missed day catches up: any run after the ask day and before the holiday
  still sends, and the marker file keeps anyone from being asked twice.

WHAT IT DOES NOT DO
  It does not change anyone's hours. A person reads the answer and sets the
  one-off window in automations/icd_alerts/offices.py EXTRA_FIELD_DAYS.

  python -m automations.holiday_hours_ask.run             # dry run: who, what, when
  python -m automations.holiday_hours_ask.run --preview   # the message, to Megan's DM only
  python -m automations.holiday_hours_ask.run --send      # the real thing (the daily timer)
  python -m automations.holiday_hours_ask.run --date 2027-05-28   # pretend it's that day
"""
import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# ON (Megan 2026-12-31, after the preview in her DM: "turn it on"). Set it to
# False to stop: a --send run then asks nobody and does not paint the Hub card.
LIVE = True
DAYS_AHEAD = 3
MEGAN = "U04G5HJBGFN"          # previews go to her DM and nowhere else
HUB_REPORT_ID = "holiday_hours_ask"
HUB_CARD = "Holiday Hours Check"
MARKER = Path.home() / ".config" / "recruiting-report" / "holiday_hours_ask.json"
GAP_SECONDS = 1.2              # between owners: Slack's posting rate

_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December")


def _nth(year: int, month: int, weekday: int, n: int) -> dt.date:
    """The n-th `weekday` (Mon=0) of a month; n=-1 is the last one."""
    if n > 0:
        d = dt.date(year, month, 1)
        d += dt.timedelta(days=(weekday - d.weekday()) % 7)
        return d + dt.timedelta(weeks=n - 1)
    d = dt.date(year + (month == 12), month % 12 + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() - weekday) % 7)


def holidays(year: int) -> List[List[Tuple[dt.date, str]]]:
    """Every ask of one year, in date order. Each is a list of (day, name):
    days that sit together are ONE question, not two a day apart."""
    thanks = _nth(year, 11, 3, 4)
    return [
        [(_nth(year, 5, 0, -1), "Memorial Day")],
        [(dt.date(year, 7, 4), "the 4th of July")],
        [(_nth(year, 9, 0, 1), "Labor Day")],
        [(thanks, "Thanksgiving"), (thanks + dt.timedelta(days=1), "the day after Thanksgiving")],
        [(dt.date(year, 12, 24), "Christmas Eve"), (dt.date(year, 12, 25), "Christmas Day")],
        [(dt.date(year, 12, 31), "New Year's Eve"), (dt.date(year + 1, 1, 1), "New Year's Day")],
    ]


def ask_day(first: dt.date) -> dt.date:
    """DAYS_AHEAD before the first day. A Sunday ask moves to the Saturday:
    nobody is in the office to answer on a Sunday."""
    d = first - dt.timedelta(days=DAYS_AHEAD)
    return d - dt.timedelta(days=1) if d.weekday() == 6 else d


def upcoming(today: dt.date) -> List[List[Tuple[dt.date, str]]]:
    out = [h for y in (today.year - 1, today.year, today.year + 1) for h in holidays(y)]
    return [h for h in out if h[0][0] > today]


def due(today: dt.date) -> Optional[List[Tuple[dt.date, str]]]:
    """The holiday whose question should be out by today, if any."""
    for h in upcoming(today):
        if ask_day(h[0][0]) <= today:
            return h
    return None


def holiday_id(h: List[Tuple[dt.date, str]]) -> str:
    return h[0][0].isoformat()


def _day(d: dt.date) -> str:
    return "%s, %s %d" % (_WEEKDAYS[d.weekday()], _MONTHS[d.month - 1], d.day)


def _clock(hm: str) -> str:
    """'13:30' -> '1:30 PM'. No strftime %-I: it does not exist on Windows."""
    h, m = [int(x) for x in str(hm).split(":")[:2]]
    return "%d:%02d %s" % (h % 12 or 12, m, "PM" if h >= 12 else "AM")


def usual_hours(office, day: dt.date) -> Optional[Tuple[str, str]]:
    """What Lucy has for this office on an ordinary day like `day`."""
    wd = day.weekday()
    if wd == 6 or (wd == 5 and not getattr(office, "saturday", True)):
        return None
    if wd == 5:
        return (office.sat_start, office.sat_end)
    return (office.day_start, office.day_end)


def hours_line(offices: list, h: List[Tuple[dt.date, str]]) -> str:
    """"Right now I have you at ..." -- only when it can be said in one breath:
    every office of this owner on the same hours for each day asked about."""
    per_day = []
    for d, _name in h:
        got = {usual_hours(o, d) for o in offices}
        if len(got) != 1 or None in got:
            return ""
        per_day.append(got.pop())
    if len(set(per_day)) == 1:
        return "Right now I have you at %s to %s." % (_clock(per_day[0][0]), _clock(per_day[0][1]))
    return "Right now I have you at %s." % " and ".join(
        "%s to %s on %s" % (_clock(a), _clock(b), _WEEKDAYS[d.weekday()])
        for (a, b), (d, _n) in zip(per_day, h))


def message(h: List[Tuple[dt.date, str]], owner_id: str = "", offices: list = ()) -> str:
    """THE WORDS. Megan approves every one of them."""
    hi = "Hi <@%s>! " % owner_id if owner_id else ""
    if len(h) == 1:
        d, name = h[0]
        lead = "*%s%s is %s.*" % (name[0].upper(), name[1:], _day(d))
        ask = "Are your team's hours changing that day?"
        how = "your start and end time"
    else:
        lead = "*%s are coming up.*" % " and ".join(
            "%s%s (%s)" % (n[0].upper() if i == 0 else n[0], n[1:], _day(d))
            for i, (d, n) in enumerate(h))
        ask = "Are your team's hours changing either day?"
        how = "each day's start and end time"
    have = hours_line(list(offices), h)
    return ("\U0001F4C5 %s%s %s Reply here with %s, or \"off\" if you're closed, "
            "and I'll match my boards and call-outs to it.%s Nothing changing? "
            "No reply needed." % (hi, lead, ask, how, " " + have if have else ""))


def owners(offices: Optional[list] = None) -> Tuple[List[Dict], List[str]]:
    """One row per OWNER with a live office: who, their offices, who else is in
    the DM. Second value: owners with no Slack id on file -- they cannot be
    asked, and a question that reaches only Megan and Eve asks nobody."""
    from automations.icd_alerts import offices as O
    if offices is None:
        offices = O.active()
    by: Dict[str, Dict] = {}
    missing: List[str] = []
    for o in sorted(offices, key=lambda x: x.key):
        uid = (getattr(o, "slack_user_id", "") or "").strip()
        if not uid:
            if o.owner not in missing:
                missing.append(o.owner)
            continue
        row = by.setdefault(uid, {"owner_id": uid, "owner": o.owner, "offices": [], "people": [uid]})
        row["offices"].append(o)
        for p in list(O.helpers_for(o.key)):
            if p and p not in row["people"]:
                row["people"].append(p)
    for row in by.values():
        for p in O.APPROVERS:
            if p not in row["people"]:
                row["people"].append(p)
    return sorted(by.values(), key=lambda r: r["owner"]), missing


def _sent() -> Dict[str, Dict[str, str]]:
    try:
        return json.loads(MARKER.read_text())
    except (OSError, ValueError):
        return {}


def _mark(hid: str, owner_id: str) -> None:
    have = _sent()
    have.setdefault(hid, {})[owner_id] = dt.datetime.now().isoformat(timespec="seconds")
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    tmp = MARKER.with_suffix(".tmp")
    tmp.write_text(json.dumps(have, indent=1, sort_keys=True))
    tmp.replace(MARKER)


def _post(people: List[str], text: str) -> None:
    from automations.icd_alerts import post as P
    P._group_dm(people, text)


def run(today: dt.date, *, send: bool, log=print, post=_post, offices=None) -> int:
    h = due(today)
    nxt = upcoming(today)[0]
    if h is None:
        log("nothing to ask today. Next: %s, asked on %s." % (
            " + ".join(n for _d, n in nxt), _day(ask_day(nxt[0][0]))))
        if send and LIVE:
            _publish("success", "nothing due")
        return 0
    rows, missing = owners(offices)
    hid = holiday_id(h)
    done = _sent().get(hid, {})
    todo = [r for r in rows if r["owner_id"] not in done]
    log("%s -- %d owner(s), %d already asked, %d to ask" % (
        " + ".join(n for _d, n in h), len(rows), len(rows) - len(todo), len(todo)))
    for name in missing:
        log("  NO SLACK ID, cannot ask: %s" % name)
    real = send and LIVE
    if send and not LIVE:
        log("OFF: LIVE is False, so nobody is asked. This is the list it would use.")
    failed = 0
    for r in todo:
        text = message(h, r["owner_id"], r["offices"])
        if not real:
            log("  would ask %s (%d in the DM): %s" % (r["owner"], len(r["people"]), text))
            continue
        try:
            post(r["people"], text)
            _mark(hid, r["owner_id"])
            log("  asked %s" % r["owner"])
        except Exception as e:  # noqa: BLE001 -- one owner's DM must not stop the rest
            failed += 1
            log("  FAILED %s: %s: %s" % (r["owner"], type(e).__name__, str(e)[:120]))
        time.sleep(GAP_SECONDS)
    if real:
        note = "asked %d owner(s) about %s" % (len(todo) - failed, " + ".join(n for _d, n in h))
        if failed or missing:
            _publish("problem", "%s; %d failed, %d with no Slack id" % (note, failed, len(missing)))
        else:
            _publish("success", note)
    return 1 if failed else 0


def preview(today: dt.date, log=print) -> None:
    """The message for the next holiday, now, to Megan's DM -- owners get nothing."""
    from automations.shared import slack_metrics_post as smp
    h = due(today) or upcoming(today)[0]
    client = smp._client()
    channel = client.conversations_open(users=MEGAN)["channel"]["id"]
    client.chat_postMessage(
        channel=channel,
        text="_Preview only. This is what each owner gets in their group DM on "
             "%s. Nothing has been sent to them._" % _day(ask_day(h[0][0])))
    client.chat_postMessage(channel=channel, text=message(h, MEGAN))
    log("preview sent to Megan's DM; no owner was messaged")


def _publish(status: str, note: str) -> None:
    """Best-effort Hub publish -- a Hub write must never fail the send."""
    try:
        from automations.day_orchestrator import hub_publish
        if not hub_publish.publish_done(HUB_REPORT_ID, HUB_CARD, status=status):
            print("Hub publish found no card for %r" % HUB_REPORT_ID, file=sys.stderr)
    except Exception as e:  # noqa: BLE001
        print("Hub publish failed (%s: %s) -- the run itself was fine."
              % (type(e).__name__, str(e)[:120]), file=sys.stderr)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--send", action="store_true", help="really ask (the daily timer uses this)")
    ap.add_argument("--preview", action="store_true", help="DM the message to Megan only")
    ap.add_argument("--dry-run", action="store_true", help="list who would be asked (the default)")
    ap.add_argument("--date", help="pretend today is this YYYY-MM-DD")
    ap.add_argument("--calendar", action="store_true", help="list the next year of asks and stop")
    a = ap.parse_args(argv)
    today = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    if a.calendar:
        for h in upcoming(today)[:7]:
            print("%-22s  asked %s" % (" + ".join(n for _d, n in h)[:60], _day(ask_day(h[0][0]))))
        return 0
    if a.preview:
        preview(today)
        return 0
    return run(today, send=a.send and not a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
