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

THE ANSWER (Megan 2026-12-31: "will lucy check the responses and adjust
accordingly?" -- "build it")
  Every 15 minutes, from the ask until the holiday is over, Lucy reads each
  group DM she asked in. A clear answer ("12 to 8", "off", "no change") is
  written to the "Holiday Hours" tab of the relay workbook -- every Lucy reads
  that tab before she posts (icd_alerts/offices.one_off_hours) -- and she says
  what she set, in the DM. An answer she cannot read exactly is handed to
  Megan and Eve in the same thread; either of them can type the hours there
  and she sets them. She never guesses (answers.py).

  THE OFFICE'S COMPUTER HAS A HALF TOO. The boards draw what the office's own
  computer reads, and on any other day that is 10:00 on, Monday to Saturday.
  On a holiday date it reads knocks 7:00-22:00, Sunday included
  (icd_alerts/config.holiday_knocks_now), so early hours and a worked Sunday
  have something behind them.

  WHAT SHE STILL CANNOT FOLLOW BY HERSELF (can_follow): a start before 7:00
  AM, an end past the last read and Megan's own board stops, or an office
  whose computer has not taken that update. Those go to Megan and Eve.

  WHERE AN ANSWER COUNTS: any reply in the question's thread; and in the DM
  itself only while the question is still the last thing Lucy said there --
  after a sign-in alert, "it was off" is about a computer, not a holiday.

  python -m automations.holiday_hours_ask.run             # dry run: who, what, when
  python -m automations.holiday_hours_ask.run --preview   # the message, to Megan's DM only
  python -m automations.holiday_hours_ask.run --send      # the real thing (the timer, every 15 min)
  python -m automations.holiday_hours_ask.run --date 2027-05-28   # pretend it's that day
"""
import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.holiday_hours_ask import answers as A

# ON (Megan 2026-12-31, after the preview in her DM: "turn it on"). Set it to
# False to stop: a --send run then asks nobody and does not paint the Hub card.
LIVE = True
DAYS_AHEAD = 3
MEGAN = "U04G5HJBGFN"          # previews go to her DM and nowhere else
HUB_REPORT_ID = "holiday_hours_ask"
HUB_CARD = "Holiday Hours Check"
MARKER = Path.home() / ".config" / "recruiting-report" / "holiday_hours_ask.json"
GAP_SECONDS = 1.2              # between owners: Slack's posting rate
ASK_HOUR = 10                  # the question goes out on the first tick at or after 10:00
# Reading answers and setting hours from them. ON (Megan 2026-12-31, after
# trying it in her own DM: "seems to have worked", then "commit and push").
# Set False and Lucy still answers a --preview in Megan's DM, and changes
# nothing for anyone.
ANSWERS_LIVE = True
READ_GAP_SECONDS = 0.6         # between DMs read
PREVIEW_DAYS = 2               # how long a preview in Megan's DM keeps being answered
HOURS_HEADER = ["Office", "Day", "Start", "End", "Set At", "From"]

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


def _write(have: dict) -> None:
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    tmp = MARKER.with_suffix(".tmp")
    tmp.write_text(json.dumps(have, indent=1, sort_keys=True))
    tmp.replace(MARKER)


def _mark(hid: str, owner_id: str, entry: Optional[dict] = None) -> None:
    """Remember the question: who, where (channel + ts), and about which offices,
    so the answer can be found and set."""
    have = _sent()
    row = dict(entry or {})
    row.setdefault("at", dt.datetime.now().isoformat(timespec="seconds"))
    have.setdefault(hid, {})[owner_id] = row
    _write(have)


def _client():
    from automations.icd_alerts import post as P
    from automations.shared import slack_metrics_post as smp
    P._require_lucy()              # owner DMs go out as Lucy or not at all
    return smp._client()


def _post(people: List[str], text: str) -> Tuple[str, str]:
    """One group DM with these people (plus Lucy). Returns (channel, ts)."""
    c = _client()
    channel = c.conversations_open(users=",".join(people))["channel"]["id"]
    r = c.chat_postMessage(channel=channel, text=text, unfurl_links=False, unfurl_media=False)
    return channel, r["ts"]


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
    done = _sent().get(hid) or {}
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
            where = post(r["people"], text) or ("", "")
            _mark(hid, r["owner_id"], {
                "channel": where[0], "ts": where[1], "owner": r["owner"], "people": r["people"],
                "offices": [o.key for o in r["offices"]],
                "days": [[d.isoformat(), n] for d, n in h]})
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


# ---------------------------------------------------------------- the answer

def _stand_in():
    """Megan's preview has no office: the org's default hours stand in."""
    from types import SimpleNamespace
    return SimpleNamespace(key="preview", day_start="13:30", day_end="20:30",
                           sat_start="10:45", sat_end="17:00", saturday=True)


def _hours_words(start: str, end: str) -> str:
    if start == "off":
        return "off"
    if not start:
        return "your usual hours"
    return "%s to %s" % (_clock(start), _clock(end))


def confirm_text(who: str, rows: List[Tuple[str, str, str, str]]) -> Optional[str]:
    """WHAT LUCY SAYS BACK when she has set the hours. Megan approves every
    word. None when one owner's offices would end up on different hours for
    the same day -- that is not something to say in one line, so a person
    sets it."""
    per: Dict[str, set] = {}
    for _key, day, a, b in rows:
        per.setdefault(day, set()).add((a, b))
    if any(len(v) != 1 for v in per.values()):
        return None
    hi = "Got it, <@%s>!" % who
    if all(not a for v in per.values() for a, _b in v):
        return "%s No change, so I'll keep your usual hours. \u2705" % hi
    lines = ["\u2022 *%s:* %s" % (_day(dt.date.fromisoformat(day)), _hours_words(*next(iter(per[day]))))
             for day in sorted(per)]
    return ("%s \u2705\n%s\nMy boards and call-outs will follow that. Not right? "
            "Reply with the fix." % (hi, "\n".join(lines)))


def unclear_text(who: str, approvers: List[str]) -> str:
    """WHAT LUCY SAYS when she cannot read the answer exactly."""
    if who in approvers:
        return ("I couldn't work out the hours from that. Try it like \"12 to 8\", "
                "\"off\" or \"no change\".")
    return ("Thanks, <@%s>! I couldn't work out the hours from that. %s, can one of you "
            "reply here with the hours for me?" % (who, " ".join("<@%s>" % a for a in approvers)))


# The office release that first reads knocks 7:00-22:00 on holiday dates,
# Sunday included (icd_alerts/config.holiday_knocks_now). An office computer
# on an older release still reads from 10:00, Monday to Saturday only.
HOLIDAY_READ_SINCE = "2026.12.31.13"


def _rel(text) -> tuple:
    try:
        return tuple(int(x) for x in str(text or "").strip().split("."))
    except ValueError:
        return ()


def office_releases() -> Dict[str, str]:
    """{office key: the release its most recently heard-from computer runs}."""
    from automations.icd_alerts import fleet_release as F
    newest: Dict[str, dict] = {}
    for m in F.machine_releases():
        have = newest.get(m["office"])
        if not have or str(m.get("last") or "") > str(have.get("last") or ""):
            newest[m["office"]] = m
    return {k: str(m.get("release") or "") for k, m in newest.items()}


def can_follow(office, day: dt.date, start: str, end: str, release: str = "") -> bool:
    """Can Lucy deliver these hours by herself? Her boards draw what the
    office's OWN computer reads (icd_alerts/config.py, on their machine):

      any day      knocks are read Monday to Saturday from 10:00 to the
                   closing read, never on a Sunday;
      a holiday    on a computer at HOLIDAY_READ_SINCE or newer, from 7:00,
                   Sunday included (`release` = what that computer runs).

    Hours outside that would be a promise with a silent board behind it, so
    they go to a person. The END never moves past what is read and posted
    today: Megan's Saturday board stop and the call-out cutoffs stay hers.
    "off" and "usual" always can."""
    if start in ("", "off"):
        return True
    from automations.icd_alerts import config as C
    key = str(getattr(office, "key", "") or "").lower()
    wd = day.weekday()
    a, b = [tuple(int(x) for x in t.split(":")) for t in (start, end)]
    limit = tuple(C.SATURDAY_END_HHMM if wd == 5 else C.DAY_END_HHMM)
    later = (C.SELLING_END_OVERRIDES.get(key) or {}).get(wd)
    if later and tuple(later) > limit:
        limit = tuple(later)
    usual = usual_hours(office, day)
    if usual:
        h, m = [int(x) for x in usual[1].split(":")]
        limit = max(limit, (h, m))                 # the hours they already keep are followed today
    if b > limit:
        return False
    sunday_ok = wd != 6 or day.isoformat() in (C.EXTRA_SELLING_DATES.get(key) or ())
    if sunday_ok and a >= tuple(C.DAY_START_HHMM):
        return True
    # Early, or a Sunday: only the holiday read covers it.
    if day not in C.holiday_dates(day.year) or not _rel(release) or _rel(release) < _rel(HOLIDAY_READ_SINCE):
        return False
    if wd == 6:
        from automations.icd_alerts import knocks_post as K
        if key in K.SET_TIMES:                     # set-time boards have no Sunday times
            return False
    return a >= tuple(C.HOLIDAY_READ_START_HHMM)


def outside_text(who: str, approvers: List[str]) -> str:
    """WHAT LUCY SAYS when she read the hours fine but cannot follow them by
    herself (see can_follow: before 7:00 AM, past her last read, or an office
    computer that has not taken the holiday update)."""
    if who in approvers:
        return ("Those hours are outside the ones I can follow by myself. "
                "This one needs setting up by hand.")
    return ("Thanks, <@%s>! Those hours are outside the ones I can follow by myself. %s, "
            "this one needs setting up by hand." % (who, " ".join("<@%s>" % a for a in approvers)))


def _is_bot(m: dict, me: str) -> bool:
    return m.get("user") == me or bool(m.get("bot_id")) or not m.get("user")


def new_messages(c, me: str, entry: dict, approvers: List[str]) -> List[dict]:
    """People's messages since the question that may be its answer: every reply
    in its thread, and top-level ones only while the question is still the last
    thing Lucy said in that DM (her own answers to this question don't count)."""
    ch, q = entry["channel"], entry["ts"]
    ours = set(entry.get("said") or [])
    top = sorted(c.conversations_history(channel=ch, oldest=q, inclusive=True, limit=200)["messages"],
                 key=lambda m: float(m["ts"]))
    question = next((m for m in top if m["ts"] == q), None)
    cutoff = next((float(m["ts"]) for m in top
                   if float(m["ts"]) > float(q) and _is_bot(m, me) and m["ts"] not in ours), None)
    everyone = set(entry.get("people") or [])
    in_dm = everyone if entry.get("preview") else everyone - set(approvers)
    out = []
    for m in top:
        ts = float(m["ts"])
        if ts <= float(q) or _is_bot(m, me) or m.get("subtype"):
            continue
        if m.get("thread_ts") and m["thread_ts"] != m["ts"]:
            continue                              # a thread reply shown in the DM: read below
        if (cutoff and ts > cutoff) or m["user"] not in in_dm:
            continue
        out.append({"ts": m["ts"], "user": m["user"], "text": m.get("text") or "", "thread": False})
    if question and int(question.get("reply_count") or 0):
        for m in c.conversations_replies(channel=ch, ts=q, limit=200)["messages"][1:]:
            if _is_bot(m, me) or m.get("subtype") not in (None, "thread_broadcast"):
                continue
            if m["user"] in everyone:
                out.append({"ts": m["ts"], "user": m["user"], "text": m.get("text") or "", "thread": True})
    return sorted(out, key=lambda m: float(m["ts"]))


def _save_hours(rows: List[Tuple[str, str, str, str]], who: str) -> int:
    """Append to the Holiday Hours tab. A "back to usual" row is only written
    when there is something to undo. Returns how many rows went in."""
    import gspread
    from automations.icd_alerts import offices as O
    from automations.icd_alerts import post as P
    from automations.recruiting_report.fill import open_by_key
    book = open_by_key(P.RELAY_SPREADSHEET_ID)
    try:
        ws = book.worksheet(O.ONE_OFF_TAB)
        have = O.one_off_rows_to_map(ws.get_all_values()[1:])
    except gspread.WorksheetNotFound:
        ws = book.add_worksheet(O.ONE_OFF_TAB, rows=500, cols=len(HOURS_HEADER))
        ws.update("A1", [HOURS_HEADER], value_input_option="RAW")
        have = {}
    at = dt.datetime.now().isoformat(timespec="seconds")
    new = [[k, d, a, b, at, who] for k, d, a, b in rows if a or d in (have.get(k) or {})]
    if new:
        ws.append_rows(new, value_input_option="RAW")
        O._save_one_off(book)
    return len(new)


def _open_entries(state: dict, now: dt.datetime) -> List[Tuple[str, str, dict]]:
    """(holiday id, owner id, entry) for every question still worth reading."""
    out = []
    for hid, owners_ in state.items():
        if hid.startswith("_") or not isinstance(owners_, dict):
            continue
        for uid, e in owners_.items():
            if not isinstance(e, dict) or not e.get("channel") or not e.get("ts") or not e.get("days"):
                continue
            if e.get("preview"):
                if now.timestamp() - float(e["ts"]) <= PREVIEW_DAYS * 86400:
                    out.append((hid, uid, e))
            elif now.date().isoformat() <= e["days"][-1][0]:
                out.append((hid, uid, e))
    return out


def read_answers(now: dt.datetime, *, send: bool, log=print, client=None, save=_save_hours,
                 sleep=time.sleep, releases=None) -> int:
    """Read each open question's DM and act on what came back. Returns how many
    DMs could not be read or answered."""
    from automations.icd_alerts import offices as O
    state = _sent()
    todo = _open_entries(state, now)
    if not todo:
        return 0
    c = client or _client()
    me = c.auth_test()["user_id"]
    approvers = list(O.APPROVERS)
    bad = 0
    for hid, uid, e in todo:
        test = bool(e.get("preview"))
        real = send and (ANSWERS_LIVE or test)
        try:
            msgs = [m for m in new_messages(c, me, e, approvers)
                    if float(m["ts"]) > float(e.get("handled") or 0)]
            days = [(dt.date.fromisoformat(d), n) for d, n in e["days"]]
            offices = [o for o in (O.get(k) for k in e.get("offices") or []) if o] or [_stand_in()]
            for m in msgs:
                parsed = A.parse(m["text"], days)
                if parsed is None:
                    e["handled"] = m["ts"]
                    continue
                rows = None if "unclear" in parsed else A.settle(parsed, offices, usual_hours)
                text = confirm_text(m["user"], rows) if rows else None
                by_key = {o.key: o for o in offices}
                if text is not None and releases is None:
                    try:                                # once a pass, and only when there is an answer
                        releases = office_releases()
                    except Exception:  # noqa: BLE001 -- unknown = only the everyday hours can be promised
                        releases = {}
                if text is None:
                    text, rows = unclear_text(m["user"], approvers), None
                elif not all(can_follow(by_key[k], dt.date.fromisoformat(d), a, b,
                                        HOLIDAY_READ_SINCE if test else releases.get(k, ""))
                             for k, d, a, b in rows):
                    text, rows = outside_text(m["user"], approvers), None
                if rows is None and e.get("handed") and not test:
                    e["handled"] = m["ts"]              # already handed over: once is enough
                    continue
                log("  %s %s: %r -> %s" % ("preview" if test else hid, e.get("owner") or uid, m["text"][:80],
                                          "; ".join("%s %s %s-%s" % r for r in rows) if rows else "FOR A PERSON"))
                if not real:
                    continue                            # dry, or not switched on: look, don't touch
                if rows and not test:
                    save(rows, "%s, in Slack" % (e.get("owner") or uid))
                if test:
                    text = "_Test only. Nothing was changed._\n" + text
                r = c.chat_postMessage(channel=e["channel"], text=text, unfurl_links=False,
                                       unfurl_media=False, **({"thread_ts": e["ts"]} if m["thread"] else {}))
                e["said"] = (e.get("said") or []) + [r["ts"]]
                e["handed"] = rows is None
                e["handled"] = m["ts"]
        except Exception as ex:  # noqa: BLE001 -- one DM must not stop the rest
            bad += 1
            log("  COULD NOT READ %s %s: %s: %s" % (hid, e.get("owner") or uid, type(ex).__name__, str(ex)[:120]))
        if real:
            fresh = _sent()
            fresh.setdefault(hid, {})[uid] = e
            _write(fresh)
        sleep(READ_GAP_SECONDS)
    return bad


def tick(now: dt.datetime, *, send: bool, log=print) -> int:
    """One pass of the timer: the question (once a day, from ASK_HOUR), then
    the answers (every pass while a question is open)."""
    today = now.date()
    rc = 0
    if not send:
        rc = run(today, send=False, log=log)
    elif now.hour >= ASK_HOUR and _sent().get("_daily") != today.isoformat():
        rc = run(today, send=True, log=log)
        state = _sent()
        state["_daily"] = today.isoformat()
        _write(state)
    bad = read_answers(now, send=send, log=log)
    if bad and send and ANSWERS_LIVE:
        state = _sent()
        if state.get("_answers_problem") != today.isoformat():      # once a day, not every pass
            state["_answers_problem"] = today.isoformat()
            _write(state)
            _publish("problem", "could not read %d owner DM(s) for answers" % bad)
    return 1 if (rc or bad) else 0


def preview(today: dt.date, log=print) -> None:
    """The message for the next holiday, now, to Megan's DM -- owners get
    nothing. Sent from a Lucy, it is also a try-out: reply to it there and Lucy
    answers the way she would answer an owner, changing nothing."""
    from automations.shared import slack_metrics_post as smp
    h = due(today) or upcoming(today)[0]
    client = smp._client()
    channel = client.conversations_open(users=MEGAN)["channel"]["id"]
    client.chat_postMessage(
        channel=channel,
        text="_Preview only. This is what each owner gets in their group DM on "
             "%s. Nothing has been sent to them._\n_Try it: reply to the message below "
             "like an owner would (\"12 to 8\", \"off\", \"no change\") and I'll answer "
             "within 15 minutes. Nothing gets changed._" % _day(ask_day(h[0][0])))
    r = client.chat_postMessage(channel=channel, text=message(h, MEGAN))
    _mark("preview", MEGAN, {"channel": channel, "ts": r["ts"], "owner": "Megan (preview)",
                             "people": [MEGAN], "offices": [], "preview": True,
                             "days": [[d.isoformat(), n] for d, n in h]})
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


def show_hours(log=print) -> int:
    """What THIS computer's boards are following: its own copy of the Holiday
    Hours tab, and how old that copy is. Reads the file only -- it does not
    fetch, so it shows what the posters here really have."""
    from automations.icd_alerts import offices as O
    try:
        age = int((time.time() - O.ONE_OFF_CACHE.stat().st_mtime) // 60)
        have = json.loads(O.ONE_OFF_CACHE.read_text())
    except Exception:  # noqa: BLE001
        log("holiday hours here: no copy yet (this computer has not read the list)")
        return 0
    rows = sorted((d, k, v) for k, days in have.items() for d, v in days.items())
    log("holiday hours here: %d day(s), copy is %d min old" % (len(rows), age))
    for d, k, v in rows:
        log("  %s %s %s" % (d, k, "off" if v == ["off"] else "-".join(v)))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--send", action="store_true", help="really ask (the daily timer uses this)")
    ap.add_argument("--preview", action="store_true", help="DM the message to Megan only")
    ap.add_argument("--dry-run", action="store_true", help="list who would be asked (the default)")
    ap.add_argument("--date", help="pretend today is this YYYY-MM-DD")
    ap.add_argument("--calendar", action="store_true", help="list the next year of asks and stop")
    ap.add_argument("--hours", action="store_true",
                    help="show the holiday hours THIS computer is following, and stop")
    a = ap.parse_args(argv)
    today = dt.date.fromisoformat(a.date) if a.date else dt.date.today()
    if a.hours:
        return show_hours()
    if a.calendar:
        for h in upcoming(today)[:7]:
            print("%-22s  asked %s" % (" + ".join(n for _d, n in h)[:60], _day(ask_day(h[0][0]))))
        return 0
    if a.preview:
        preview(today)
        return 0
    now = dt.datetime.now()
    if a.date:
        now = dt.datetime.combine(today, dt.time(max(now.hour, ASK_HOUR), now.minute))
    return tick(now, send=a.send and not a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
