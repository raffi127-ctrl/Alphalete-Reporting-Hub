"""DM Megan when an office's apps stop going out (Megan 2026-11-25: "I need
alerted when apps aren't getting pushed" ... "I wasn't notified at all that the
human check needed cleared out").

WHY A SECOND ALERT. The Indeed DM (icd_alerts/post.py SYSTEMS["indeed"]) is
once a day, reaches Slack when the fault poster next runs (11/25: block at
5:38, DM at 8:02), says "good to go" on a one-run clear, and only knows about
Indeed. On 11/25 Raf's 24065 then pushed nothing for hours -- re-blocked, then
two runs that could not open One App at a time -- and nobody heard.

This one does not care WHY. Every hour, with the push report (Lucy 2), for each
office computer that pushes:
  * no finished run in STALE_MIN while that computer says it is in its push
    hours and wants to run (or a run has held the lock for half an hour), or
  * WAITING_FLOOR+ applicants left that COULD be sent (not the ones with no
    phone number anywhere) and nothing sent since the last check.
One message when an office stalls, one when it moves again, in the
office's own group DM -- owner, helpers, Megan, Eve, the same chat the Indeed
alert uses (Megan: "it should DM in the group for Raf right"). Never in the
weekend pause or outside 6am-10pm.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

STALE_MIN = 60
STUCK_LOCK_MIN = 30
WAITING_FLOOR = 5
STATS_STAGE = "probe-push-stats"
HEALTH_STAGE = "probe-push-health"


def _when(s) -> Optional[dt.datetime]:
    """The time in a cell: as shown, or the sheet's own number for it."""
    if isinstance(s, (int, float)):
        t = dt.datetime(1899, 12, 30) + dt.timedelta(days=s)
        return (t + dt.timedelta(microseconds=500000)).replace(microsecond=0)
    try:
        return dt.datetime.strptime((s or "").strip(), "%m/%d/%Y %H:%M:%S")
    except ValueError:
        return None


def read_rows(ws) -> List[list]:
    """The tab, with Last At as the sheet's real value and not as displayed.

    12/30 1:11 pm the tab was compacted and its time cells came back showing
    the date alone. Read as displayed, every office had "no push run has
    finished today": Khalil's (51 sent) and Raf's groups were told so at 2:00.
    Never raises on the second read -- the displayed text is the fallback."""
    rows = ws.get_all_values()
    try:
        real = ws.get("H1:H%d" % len(rows),
                      value_render_option="UNFORMATTED_VALUE")
        for r, v in zip(rows, real):
            if len(r) > 7 and v and isinstance(v[0], (int, float)):
                r[7] = v[0]
    except Exception:  # noqa: BLE001
        pass
    return rows


def collect(rows: List[list], today: str) -> Tuple[dict, dict]:
    """(stats, health) from the relay's ICD Faults rows for `today`.
    stats[(key, office)] = {last, sent, end, walled}; health[key] = {...}."""
    stats, health = {}, {}
    for r in rows[1:]:
        if len(r) < 8 or str(r[1]).strip() != today:
            continue
        key = (r[0] or "").strip().lower()
        try:
            d = json.loads(r[4] or "{}")
        except ValueError:
            continue
        if r[2] == STATS_STAGE:
            office = str(d.get("office") or "")
            stats[(key, office)] = {
                "last": _when(r[7]), "sent": int(d.get("sent_today") or 0),
                "end": d.get("end"), "walled": bool(d.get("walled")),
                "why": d.get("why_left") if isinstance(d.get("why_left"), dict) else {}}
        elif r[2] == HEALTH_STAGE:
            health[key] = {"at": _when(r[7]), "due": bool(d.get("due")),
                           "in_window": bool(d.get("in_window")),
                           "lock_min": d.get("lock_min"),
                           "last_result": d.get("last_result"),
                           "past_stop": [str(x) for x in (d.get("past_stop") or [])],
                           "_raw_keys": tuple(d.keys())}
    return stats, health


# NO ALARM BEFORE AN OFFICE HAS HAD TIME TO RUN (Megan 2026-11-29: "carlos
# was alerted that his push stopped"). At 1:00:41 pm Sunday -- the minute the
# weekend pause ended -- every office got "no push run has finished today",
# and Carlos does not start until 3pm on Sundays. Each office gets GRACE_MIN
# after its own start before "nothing finished" can be said.
GRACE_MIN = 60
# Sunday's first walk carries the whole weekend: Atef's finished between 2 and
# 3 pm on five Sundays running (11/29-12/27), and each one was called a stall
# at 2:00 and "pushing again" an hour or so later.
SUNDAY_GRACE_MIN = 120
DAY_START = dt.time(5, 30)
SUNDAY_START = dt.time(13, 0)


def push_start(now: dt.datetime, office: str) -> dt.datetime:
    """When this office's pushing starts today (machine-local)."""
    start = DAY_START
    if now.weekday() == 6:
        start = SUNDAY_START
        try:
            from automations.icd_alerts.resume_push import \
                SUNDAY_START_HOUR_BY_OFFICE as SUN
            h = SUN.get(str(office))
            if h:
                start = dt.time(int(h), 0)
        except Exception:  # noqa: BLE001
            pass
    return dt.datetime.combine(now.date(), start)


def grace_end(now: dt.datetime, office: str) -> dt.datetime:
    """Before this, "nothing has finished / nothing was sent" says nothing."""
    mins = SUNDAY_GRACE_MIN if now.weekday() == 6 else GRACE_MIN
    return push_start(now, office) + dt.timedelta(minutes=mins)


# PEOPLE LUCY CANNOT TEXT ARE NOT "WAITING" (Megan 2027-01-01: "atef is still
# alerting frequently"). His queue holds ~32 applicants with no phone number on
# any resume. They sit there for days, so every quiet hour read as "32 waiting,
# nothing sent" -- with nobody left that could be sent.
NO_NUMBER_KEEP_DAYS = 3


def can_be_pushed(s: dict, st: dict, now: dt.datetime) -> Optional[int]:
    """How many in the queue could actually go out, or None if unknown.

    A walk that got through the queue says how many have no number. One that
    Indeed's check or the clock cut short files those same people under
    "indeed"/"time" instead (1/1 9:00: 30 on Indeed's check, 33 with no number
    an hour later), so then the last full walk's count is used. Anyone NEW
    still counts, so a real block is called as soon as WAITING_FLOOR of them
    pile up. Updates st["no_number"]."""
    end = s.get("end")
    if not isinstance(end, int):
        return None
    why = s.get("why") or {}

    def n(k):
        try:
            return int(why.get(k) or 0)
        except (TypeError, ValueError):
            return 0
    none = n("no_number")
    if n("indeed") or n("time") or n("unread") or s.get("walled") or not why:
        try:
            age = (now.date() - dt.date.fromisoformat(st.get("no_number_day") or "")).days
        except ValueError:
            age = NO_NUMBER_KEEP_DAYS + 1
        if 0 <= age <= NO_NUMBER_KEEP_DAYS:
            none = max(none, int(st.get("no_number") or 0))
    else:
        st["no_number"], st["no_number_day"] = none, now.date().isoformat()
    return max(0, end - none)


def office_day_off(now: dt.datetime, office: str) -> bool:
    """One office's own day off (resume_push.HOLIDAYS_BY_OFFICE, e.g. Carlos's
    12/24-12/25): it sends nobody all day on purpose, so no stall alarm."""
    try:
        from automations.icd_alerts.resume_push import HOLIDAYS_BY_OFFICE as OFF
        return now.date().isoformat() in OFF.get(str(office), ())
    except Exception:  # noqa: BLE001
        return False


def in_hours(now: dt.datetime) -> bool:
    try:
        from automations.applicant_push.window import quiet_window
        if quiet_window(now):
            return False
    except Exception:  # noqa: BLE001 -- no window module = no weekend rule
        pass
    return 6 <= now.hour < 22


def check(now: dt.datetime, offices: List[Tuple[str, str, str]],
          stats: dict, health: dict, state: dict) -> List[Tuple[str, str]]:
    """(relay key, message) to send now. `offices` = [(key, office id, label)].
    Updates `state` in place (per-office last sent count + alerted flag)."""
    out = []
    if not in_hours(now):
        return out
    for key, office, label in offices:
        h = health.get(key)
        st = state.setdefault(office, {})
        if not h or not h.get("in_window"):
            continue
        if office_day_off(now, office):
            continue
        s = stats.get((key, office))
        if s and not s.get("last"):
            # It DID report today; only the time cannot be read. That is our
            # problem, never an alarm to the owner.
            continue
        why = ""
        left = can_be_pushed(s, st, now) if s else None
        done_all = (not h.get("due")) and not (h.get("lock_min") or 0)
        if office in (h.get("past_stop") or []) or (
                done_all and "past_stop" not in (h.get("_raw_keys") or ())):
            # Done for the day by its own schedule -- not stuck (Megan's
            # screenshot, 11/30: "33 waiting, nothing sent" after 23965 stopped).
            if s:
                st["sent"], st["day"] = s["sent"], now.date().isoformat()
            continue
        if now < grace_end(now, office):
            if s:
                st["sent"], st["day"] = s["sent"], now.date().isoformat()
            continue
        last = s and s.get("last")
        lock = h.get("lock_min") or 0
        stale = not last or (now - last) > dt.timedelta(minutes=STALE_MIN)
        if stale and (h.get("due") or lock >= STUCK_LOCK_MIN):
            why = ("no push run has finished today" if not last else
                   "no push run has finished in %d min"
                   % ((now - last).total_seconds() // 60))
            if h.get("last_result") and h["last_result"] != "ok":
                why += " (last result: %s)" % h["last_result"]
        elif left is not None and left >= WAITING_FLOOR:
            prev = st.get("sent")
            if prev is not None and s["sent"] <= prev and st.get("day") == now.date().isoformat():
                why = "%d waiting, nothing sent in the last hour%s" % (
                    left, " -- Indeed's check is up" if s.get("walled") else "")
        if s:
            st["sent"], st["day"] = s["sent"], now.date().isoformat()
        if why and not st.get("alerted"):
            out.append((key, ":rotating_light: *%s* -- apps aren't going out: %s."
                        % (label, why)))
            st["alerted"] = True
        elif not why and st.get("alerted") and stale:
            # A RUN IN PROGRESS IS NOT A RECOVERY (Raf 12/9 10:00): mid-run the
            # push is not "due" and its lock is young, so nothing above calls
            # it stuck -- but no walk has finished either. The all-clear waits
            # for a walk that actually finished inside the hour.
            pass
        elif (not why and st.get("alerted") and not (s and s["sent"])
              and (left is None or left >= WAITING_FLOOR)):
            # "pushing again (0 sent today)" is not a recovery (Atef 12/21,
            # 12/24, 12/27 -- the last one stalled again an hour later).
            pass
        elif not why and st.get("alerted"):
            out.append((key, ":white_check_mark: *%s* -- pushing again (%d sent today)."
                        % (label, s["sent"] if s else 0)))
            st["alerted"] = False
    return out


def state_path() -> Path:
    root = Path(__file__).resolve().parents[2] / "output"
    root.mkdir(parents=True, exist_ok=True)
    return root / "push-stall-state.json"


def run(client, megan: str, offices, book, now: Optional[dt.datetime] = None,
        log=print) -> int:
    """Read the relay, DM Megan what changed. Returns messages sent. Never
    raises -- the push report must still post if this cannot."""
    now = now or dt.datetime.now()
    try:
        from automations.push_report import run as PR
        rows = read_rows(book.worksheet(PR.RELAY_FAULTS_TAB))
        stats, health = collect(rows, now.date().isoformat())
        try:
            state = json.loads(state_path().read_text())
        except Exception:  # noqa: BLE001
            state = {}
        msgs = check(now, offices, stats, health, state)
        state_path().write_text(json.dumps(state, indent=2))
        if not msgs:
            return 0
        by_key: Dict[str, List[str]] = {}
        for key, m in msgs:
            by_key.setdefault(key, []).append(m)
        from automations.icd_alerts import post as P
        for key, lines in by_key.items():
            text = "\n".join(lines)
            try:
                P.dm_office_people(key, text, log=log)   # owner+helpers+Megan+Eve
            except Exception as e:  # noqa: BLE001 -- never lose the alert
                log("[stall] group DM for %s failed (%s) -- DMing Megan"
                    % (key, type(e).__name__))
                ch = client.conversations_open(users=megan)["channel"]["id"]
                client.chat_postMessage(channel=ch, text=text)
            log("[stall] %s: %s" % (key, text))
        return len(msgs)
    except Exception as e:  # noqa: BLE001
        log("[stall] check skipped: %s: %s" % (type(e).__name__, str(e)[:120]))
        return 0
