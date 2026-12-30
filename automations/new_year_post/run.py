"""Lucy's Happy New Year message, at midnight in each office's own time zone.

Megan 2026-12-30: "Lucy should send out a new years message at midnight local
time to all the sales slack channels", then "I want to approve the message.
But it should say something about appreciation for the team and the growth we
had in 2026 and 2027 being the best year yet 10x PBNS".

HOW IT GETS THERE AT MIDNIGHT: it is handed to Slack ahead of time as a
SCHEDULED message, one per sales channel, each set for 12:00 AM January 1 in
that office's time zone. Slack holds it and delivers it. Nothing has to be
awake at midnight -- no timer on a Lucy, no machine that can be asleep, frozen
or mid-update at the one minute that matters.

WHERE: every switched-on office's approved sales channel -- the same rooms the
sale lines go to (icd_alerts.offices.destinations). An office still waiting on
a channel has no room of its own and is skipped, and said so.

    python -m automations.new_year_post.run              what would go where (sends nothing)
    python -m automations.new_year_post.run --preview    the message, now, to Megan's DM only
    python -m automations.new_year_post.run --schedule   hand them to Slack
    python -m automations.new_year_post.run --cancel     take them all back

--schedule is safe to run twice: a channel that already holds this exact
message for that minute is left alone, and one holding OLDER wording is
replaced, so an edit after scheduling is one more run, not a double post.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from typing import Callable, Dict, List, Optional

# THE MESSAGE. Megan approves every word before it is scheduled -- change it
# here, preview it, and get her yes again. {old} is the year ending, {new} the
# one starting. "10X PBNS" is hers, verbatim. She asked for it "more
# heartfelt" than the first draft, then "lots of love and can have jokes":
# the love leads, the jokes are her own running ones (finger poppers,
# watching the board). She cut "(Not snitching. Hyping)" and "go hug somebody".
MESSAGE = (
    "🎆 *Happy New Year, team!* 🎆\n"
    "\n"
    "Okay, real talk before {old} is gone: *I love y'all.* Yes, even my finger poppers 🤌❤️\n"
    "\n"
    "I see every one of you. The early mornings, the long days, the doors that "
    "didn't open and the ones you knocked anyway. I call you out because I believe "
    "in you. Every name that went on the board this year made me so proud.\n"
    "\n"
    "The growth we had in {old} didn't happen by accident. It happened because "
    "you showed up for each other, day after day. You built this together, and I "
    "had the best seat in the house 👀\n"
    "\n"
    "{new} is going to be our best year yet. *10X PBNS* 🚀 I'll be right here "
    "cheering the loudest. And yes, still watching the board.\n"
    "\n"
    "Thank you for all of it. I'm so grateful for every single one of you ❤️❤️❤️\n"
    "\n"
    "Now get some sleep. The doors will be there when you wake up 🚪😘\n"
    "\n"
    "All my love,\n"
    "Lucy"
)
MEGAN = "U04G5HJBGFN"          # previews go to her DM and nowhere else


def new_year_for(now: dt.datetime) -> int:
    """The January 1 this run is about: the next one, or today's while it is
    still January 1 (a late run on the day itself is about that day)."""
    return now.year if (now.month, now.day) == (1, 1) else now.year + 1


def message(new_year: int) -> str:
    text = MESSAGE.format(old=new_year - 1, new=new_year)
    if not text.strip():
        raise ValueError("the New Year's message is blank -- nothing is sent blank")
    return text


def midnight(tz: str, new_year: int) -> int:
    """12:00 AM January 1 in `tz`, as the epoch seconds Slack wants."""
    from zoneinfo import ZoneInfo
    return int(dt.datetime(new_year, 1, 1, 0, 0, tzinfo=ZoneInfo(tz)).timestamp())


def rooms(offices=None, approved=None) -> Dict[str, List[Dict]]:
    """{"send": [...], "held": [...]} -- one row per sales channel.

    A channel shared by several offices gets ONE message. If those offices are
    in different time zones it goes at the EARLIEST midnight among them: late
    is the one way a midnight message can be wrong.
    """
    from automations.icd_alerts import offices as O
    if offices is None:
        offices = O.all_offices()
    if approved is None:
        from automations.icd_alerts import post as P
        approved = P.approved_channels()
    send: Dict[str, Dict] = {}
    held: List[Dict] = []
    for key in sorted(offices):
        o = offices[key]
        if not o.active:
            continue
        dests, is_held = O.destinations(o, approved.get(key))
        if is_held:
            held.append({"office": key, "label": o.label})
            continue
        for c in dests:
            row = send.setdefault(c.id, {"channel": c.id, "name": c.name,
                                         "offices": [], "zones": []})
            row["offices"].append(key)
            if o.timezone not in row["zones"]:
                row["zones"].append(o.timezone)
    return {"send": list(send.values()), "held": held}


def plan(new_year: int, now: dt.datetime, found=None) -> Dict[str, List[Dict]]:
    found = found if found is not None else rooms()
    text = message(new_year)
    out = []
    for row in found["send"]:
        when = min(midnight(z, new_year) for z in row["zones"])
        zone = min(row["zones"], key=lambda z: midnight(z, new_year))
        out.append(dict(row, zone=zone, post_at=when, text=text,
                        passed=when <= int(now.timestamp()) + 60))
    out.sort(key=lambda r: (r["post_at"], r["name"]))
    return {"send": out, "held": found["held"]}


def _client_for(office_key: str):
    """The same client the sale lines use for this office's room -- an office
    in another Slack workspace posts with its own token."""
    from automations.icd_alerts import office_slack as OS
    return OS.client_for(office_key)


def _words(text: str) -> str:
    """The message with its emoji and spacing taken out. Slack hands a
    scheduled message back with every emoji rewritten as a :code: and some
    punctuation escaped, so the same message never compares equal as typed --
    on 2026-12-30 a second --schedule "replaced" all 43 instead of leaving
    them alone (harmless, one each either way, but not what it said it did)."""
    import html
    import re
    t = html.unescape(text or "")
    t = re.sub(r":[a-z0-9_+\-]+:", "", t)
    t = "".join(ch for ch in t if ch.isalnum() or ch.isspace() or ch in ".,!?'*():")
    return " ".join(t.split())


def _held_at(client, channel: str, when: int) -> List[Dict]:
    """What this app already has scheduled in `channel` for that minute."""
    resp = client.chat_scheduledMessages_list(channel=channel, oldest=str(when - 1),
                                              latest=str(when + 1))
    return [m for m in (resp.get("scheduled_messages") or [])
            if int(m.get("post_at") or 0) == when]


def schedule(rows: List[Dict], client_for: Callable = _client_for, log=print) -> Dict[str, int]:
    done = {"scheduled": 0, "already": 0, "replaced": 0, "passed": 0, "failed": 0}
    for r in rows:
        tag = "%s (%s)" % (r["name"], r["channel"])
        if r["passed"]:
            done["passed"] += 1
            log("PASSED   %s -- midnight there has already gone by; not sent late" % tag)
            continue
        try:
            client = client_for(r["offices"][0])
            there = _held_at(client, r["channel"], r["post_at"])
            if any(_words(m.get("text") or "") == _words(r["text"]) for m in there):
                done["already"] += 1
                log("ALREADY  %s" % tag)
                continue
            for m in there:                       # older wording: take it back first
                client.chat_deleteScheduledMessage(channel=r["channel"],
                                                   scheduled_message_id=m["id"])
            client.chat_scheduleMessage(channel=r["channel"], post_at=r["post_at"],
                                        text=r["text"])
            done["replaced" if there else "scheduled"] += 1
            log("%s %s" % ("REPLACED" if there else "SET     ", tag))
        except Exception as e:  # noqa: BLE001 -- one room never costs the rest
            done["failed"] += 1
            log("FAILED   %s -- %s: %s" % (tag, type(e).__name__, str(e)[:160]))
    return done


def check(rows: List[Dict], client_for: Callable = _client_for, log=print) -> Dict[str, int]:
    """Read only: what Slack is holding for each room right now. Has to run on
    a Lucy -- Slack shows a scheduled message only to the login that set it,
    so from anyone else's computer every room reads as empty."""
    done = {"one": 0, "none": 0, "extra": 0, "other_wording": 0, "failed": 0}
    for r in rows:
        tag = "%s (%s)" % (r["name"], r["channel"])
        try:
            there = _held_at(client_for(r["offices"][0]), r["channel"], r["post_at"])
        except Exception as e:  # noqa: BLE001
            done["failed"] += 1
            log("FAILED   %s -- %s: %s" % (tag, type(e).__name__, str(e)[:160]))
            continue
        if not there:
            done["none"] += 1
            log("NOT SET  %s" % tag)
        elif len(there) > 1:
            done["extra"] += 1
            log("%d HELD   %s -- more than one would post" % (len(there), tag))
        elif _words(there[0].get("text") or "") != _words(r["text"]):
            done["other_wording"] += 1
            log("OLD TEXT %s" % tag)
        else:
            done["one"] += 1
    return done


def cancel(rows: List[Dict], client_for: Callable = _client_for, log=print) -> Dict[str, int]:
    done = {"cancelled": 0, "nothing": 0, "failed": 0}
    for r in rows:
        tag = "%s (%s)" % (r["name"], r["channel"])
        try:
            client = client_for(r["offices"][0])
            there = _held_at(client, r["channel"], r["post_at"])
            for m in there:
                client.chat_deleteScheduledMessage(channel=r["channel"],
                                                   scheduled_message_id=m["id"])
            done["cancelled" if there else "nothing"] += 1
            log("%s %s" % ("CANCELLED" if there else "NOTHING  ", tag))
        except Exception as e:  # noqa: BLE001
            done["failed"] += 1
            log("FAILED   %s -- %s: %s" % (tag, type(e).__name__, str(e)[:160]))
    return done


def _local(when: int, zone: str) -> str:
    from zoneinfo import ZoneInfo
    t = dt.datetime.fromtimestamp(when, ZoneInfo(zone))
    return "%s %d, %d:%02d %s %s" % (t.strftime("%a %b"), t.day, t.hour % 12 or 12, t.minute,
                                     "AM" if t.hour < 12 else "PM", t.strftime("%Z"))


def show(p: Dict[str, List[Dict]], log=print) -> None:
    zones: Dict[str, int] = {}
    for r in p["send"]:
        zones[r["zone"]] = zones.get(r["zone"], 0) + 1
        log("%-34s %-20s there: %-26s %s" % (
            r["name"][:34], r["zone"], _local(r["post_at"], r["zone"]),
            "ALREADY PAST" if r["passed"] else ""))
    log("%d sales channels: %s" % (len(p["send"]), ", ".join(
        "%d %s" % (n, z.split("/")[-1].replace("_", " ")) for z, n in sorted(zones.items()))))
    if p["held"]:
        log("no channel of their own yet (skipped): %s"
            % ", ".join(h["office"] for h in p["held"]))


def preview(p: Dict[str, List[Dict]], new_year: int, log=print) -> None:
    """The exact message, now, to Megan's DM -- the rooms get nothing."""
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    channel = client.conversations_open(users=MEGAN)["channel"]["id"]
    client.chat_postMessage(
        channel=channel,
        text="_Preview only. This is the New Year's message, set for midnight in "
             "each office's own time zone, %d sales channels. Nothing has been "
             "sent to them._" % len(p["send"]))
    client.chat_postMessage(channel=channel, text=message(new_year))
    log("preview sent to Megan's DM; nothing sent to any sales channel")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--schedule", action="store_true", help="hand the messages to Slack")
    ap.add_argument("--cancel", action="store_true", help="take every scheduled one back")
    ap.add_argument("--check", action="store_true", help="read what Slack is holding (sends nothing)")
    ap.add_argument("--preview", action="store_true", help="DM the message to Megan only")
    ap.add_argument("--dry-run", action="store_true", help="list what would go where (the default)")
    ap.add_argument("--year", type=int, default=0, help="the year starting (default: the next January 1)")
    a = ap.parse_args(argv)
    if sum(map(bool, (a.schedule, a.cancel, a.preview, a.check))) > 1:
        ap.error("one of --schedule, --cancel, --preview, --check")
    now = dt.datetime.now().astimezone()
    new_year = a.year or new_year_for(now)
    p = plan(new_year, now)
    print("Happy New Year %d -- the message:\n%s\n" % (new_year, message(new_year)))
    show(p)
    if a.preview:
        preview(p, new_year)
        return 0
    if a.check:
        done = check(p["send"])
        print("holding one each: %(one)d of %(total)d rooms | not set %(none)d, more than one "
              "%(extra)d, older wording %(other_wording)d, could not read %(failed)d"
              % dict(done, total=len(p["send"])))
        return 0 if done["one"] == len(p["send"]) else 1
    if a.cancel:
        done = cancel(p["send"])
        print("cancelled %(cancelled)d, nothing to cancel in %(nothing)d, failed %(failed)d" % done)
        return 1 if done["failed"] else 0
    if a.schedule:
        if not p["send"]:
            print("no sales channels found -- nothing scheduled")
            return 1
        done = schedule(p["send"])
        print("set %(scheduled)d, already set %(already)d, replaced %(replaced)d, "
              "midnight already past %(passed)d, failed %(failed)d" % done)
        return 1 if (done["failed"] or done["passed"]) else 0
    print("\nDRY RUN: nothing sent, nothing scheduled. --preview DMs Megan; --schedule sets them.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
