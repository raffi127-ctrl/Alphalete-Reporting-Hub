"""The morning "Daily Knocks + Weekly Knocks" thread for every Lucy ECO office
that doesn't already get one from its daily metrics.

Raf 2026-12-13 asked for the thread "to all of the Lucy Ecos, or all of the
metrics postings that we have"; Eve the same day: he means the offices on Lucy
ECO. office_metrics and daily_metrics cover the ones whose metrics carry knocks
(rashad_metrics.knocks_run + knocks_running_week). The rest -- NDS offices
enrolled without knocks, the B2B AT&T and Box offices, Verizon -- come from here:

  * yesterday's board, the same one the room gets during the day, finished
  * the week so far (Sunday and Monday: the finished Mon-Sat week)

ONLY WHAT THE OFFICE'S OWN COMPUTER RELAYED. Our logins have no Office Access
to most of these, so there is no ownerville fallback. A day the computer didn't
finish is left out and NAMED in the caption -- never drawn as a zero day.

NOTHING TO SHOW = NOTHING POSTED. Several NDS offices have one rep knocking a
week; a daily "No data available" in their room is the all-blank thread Megan
ruled out (2026-08-04).

Lucy 1, from the poster's tick (post.main), 8am to noon Central, a few offices
at a time so a sales alert never waits behind it. Posts each piece once a day.

  python -m automations.icd_alerts.knocks_morning                    # dry run
  python -m automations.icd_alerts.knocks_morning --day 2026-12-09 --office zaid
  python -m automations.icd_alerts.knocks_morning --send
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Dict, List, Optional

from automations.icd_alerts import offices as O

START_HOUR, END_HOUR = 8, 12          # Central: the poster's machine clock
# An office computer re-reads the finished day in the morning. Until this hour
# a missing yesterday is waited for; after it, the thread goes without it.
WAIT_HOUR = 10
EVERY_MIN = 5
PER_PASS = 4
MAX_TRIES = 3
# A week with fewer knocks than this is an office that doesn't use TeleMapper
# (Drew: 4 knocks between 3 people), not a board anybody can read.
MIN_KNOCKS = 20
OUT_DIR = Path("output") / "knocks_running_week" / "eco"
STATE = (Path.home() / ".config" / "recruiting-report"
         / "icd_knocks_morning.json")


def due(now: Optional[dt.datetime] = None) -> bool:
    now = now or dt.datetime.now()
    return START_HOUR <= now.hour < END_HOUR and now.minute % EVERY_MIN == 0


# --- which offices -----------------------------------------------------------
def _person(name: str) -> tuple:
    words = [w.strip(".,") for w in (name or "").lower().split()]
    words = [w for w in words if w and w not in ("jr", "sr", "ii", "iii", "iv")]
    return (words[0], words[-1]) if words else ("", "")


def in_metrics(key: str, owner: str) -> bool:
    """Does this office already get the thread from its daily metrics?

    By full name, or by key + surname ('trang' is Trang Canavan here and Trang
    Le Nguyen Canavan there). Never by key alone ('joseph' is two people) or
    surname alone (two Wrights, two Delgados)."""
    from automations.office_metrics import offices as OM, runner
    from automations.rashad_metrics.knocks_relay import same_owner
    if _person(owner) == ("rafael", "hidalgo"):
        return True                                  # daily_metrics
    for o in OM.OFFICES.values():
        if not (_person(o.owner) == _person(owner)
                or (o.key == key and same_owner(owner, o.owner))):
            continue
        if any(m["slug"] == "knocks_gaps" for m in runner.default_metrics(o)):
            return True
    return False


def covers(key: str) -> bool:
    """Is this office's morning thread this module's job?"""
    from automations.icd_alerts.knocks_post import BOARDS_OFF
    office = O.get(key)
    return bool(office and office.active and key not in BOARDS_OFF
                and not in_metrics(key, office.owner))


def office_keys() -> List[str]:
    return [k for k in O.all_offices() if covers(k)]


# --- the days ----------------------------------------------------------------
def days_relayed(office, values: list, days: List[dt.date], log=print) -> Dict:
    """{day: rows} for the days this office's computer FINISHED reading. [] is
    a day it read to the end and nobody knocked; a missing key is a day we
    don't have."""
    from automations.icd_alerts import campaign_guard, knocks_map as M
    from automations.icd_alerts import knocks_post as KP, post as P
    from automations.rashad_metrics import knocks_relay as R
    want = {d.isoformat(): d for d in days}
    out: Dict = {}
    for r in values[1:]:
        r = list(r) + [""] * (KP.KN_POSTED + 1 - len(r))
        if (r[KP.KN_OFFICE] or "").strip().lower() != office.key:
            continue
        day = want.get(P._day_key(r[KP.KN_DAY]))
        if day is None:
            continue
        ok, why = R.day_is_complete(office, day, R._received_at(r[KP.KN_RECEIVED]))
        if not ok:
            log("  %s %s left out: %s" % (office.key, day, why))
            continue
        try:
            raw = json.loads(r[KP.KN_ROWS] or "[]")
            tracker = json.loads(r[KP.KN_TRACKER] or "[]")
        except ValueError:
            log("  %s %s left out: unreadable rows" % (office.key, day))
            continue
        bad = (campaign_guard.check(getattr(office, "campaign", "") or "", raw)
               if raw else "")
        if bad:
            log("  %s %s left out: %s" % (office.key, day, bad))
            continue
        raw, tracker = KP.shift_ov_clock(
            office, raw, tracker, dt.datetime.combine(day, dt.time(18, 0)))
        out[day] = M.to_rows(raw, tracker)
    return out


def _label(d: dt.date) -> str:
    return "%s %d" % (d.strftime("%b"), d.day)


def build(office, values: list, today: dt.date, log=print) -> Optional[Dict]:
    """{day, week, week_text, waiting} to post, or None when the office has
    nothing this week. `day`/`week` are lists of pictures."""
    from automations.icd_alerts.knocks_post import _board_title
    from automations.knocks_running_week import run as KW, week as W
    from automations.total_knocks import render as TR
    from automations.weekly_knock_dispositions import (
        board as B, pull as P, teams as TEAMS)
    monday, n = W.window(today)
    yesterday = today - dt.timedelta(days=1)
    field = [monday + dt.timedelta(days=i) for i in range(n)]
    if not getattr(office, "saturday", True):
        field = [d for d in field if d.weekday() != 5]
    got = days_relayed(office, values, field, log=log)
    waiting = yesterday in field and yesterday not in got
    if not any(got.values()):
        return {"waiting": waiting, "day": [], "week": []} if waiting else None
    title = _board_title(office)
    out_dir = OUT_DIR / office.key
    out_dir.mkdir(parents=True, exist_ok=True)
    day_pngs: list = []
    if got.get(yesterday):
        day_pngs, _shape = TR.render_knocks_boards(
            yesterday, rows=got[yesterday], out_dir=out_dir, title_suffix=title)
    # B2B boards count business + consumer doors together (Jamis 2026-11-18);
    # the daily render folds them in by itself, the week has to be told.
    rows = W.build_rows({d: TR.combine_consumer(r)[0] for d, r in got.items()},
                        monday)
    if sum(int(r.get(P.K_TOTAL_KNOCKS) or 0) for r in rows) < MIN_KNOCKS:
        return {"waiting": True, "day": [], "week": []} if waiting else None
    saturday = monday + dt.timedelta(days=5)
    try:
        book = TEAMS.load(office.owner, saturday)
    except Exception:  # noqa: BLE001 -- a team split never costs the board
        book = None
    # AVERAGES OVER THE DAYS WE HAVE: a day the computer didn't finish must not
    # count as a day of zero doors.
    over = len(got)
    board = (B.compute_rows_by_team(rows, None, [], book, [], days=over) if book
             else B.compute_rows(rows, None, [], days=over))
    gaps_only = B.is_gaps_only(rows)
    week = B.render(title, monday, saturday, board, out_dir,
                    gaps_only=gaps_only, no_apps=not gaps_only, days=n,
                    no_gaps=not any(P.K_GAP_MIN in r for r in rows))
    missing = [d for d in field if d not in got]
    text = "%s — %s%s" % (KW.LABEL, KW.span_text(monday, n),
                          " (week so far)" if n < W.DAYS else "")
    if missing:
        text += ("\n_Not included: %s (no full reading from the office's "
                 "computer)_" % ", ".join(_label(d) for d in missing))
    return {"waiting": waiting, "day": [Path(p) for p in day_pngs],
            "day_text": "🚪 Total Knocks — %s" % _label(yesterday),
            "week": [Path(week)], "week_text": text}


# --- posting -----------------------------------------------------------------
def _state() -> Dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save(today: dt.date, mine: Dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({today.isoformat(): mine}), encoding="utf-8")


def thread_title(channel_id: str, owner: str, approved: Dict) -> str:
    """Owners sharing a room (Carlos and Nicolas) each get their own thread."""
    from automations.shared import slack_metrics_post as smp
    people = {_person(O.get(k).owner) for k, chans in approved.items()
              if O.get(k) and any(c.id == channel_id for c in chans)}
    return (smp.KNOCKS_THREAD_TITLE if len(people) < 2
            else "%s (%s)" % (smp.KNOCKS_THREAD_TITLE, owner))


def _post(office, channel_id: str, title: str, built: Dict, today: dt.date,
          done: Dict, save) -> None:
    """Each piece once per room per day; `done` is written after every upload,
    so a failure half way never repeats the half that went out."""
    from automations.shared import slack_metrics_post as smp
    ts = smp.ensure_named_thread(title, today, lines=smp.KNOCKS_THREAD_LINES,
                                 channel_id=channel_id)["thread_ts"]
    client = smp._client()
    for piece in ("day", "week"):
        mark = "%s|%s|%s" % (office.key, channel_id, piece)
        if not built[piece] or done.get(mark):
            continue
        client.files_upload_v2(
            channel=channel_id, thread_ts=ts,
            initial_comment=built[piece + "_text"],
            file_uploads=[{"file": str(p), "filename": p.name}
                          for p in built[piece]])
        done[mark] = True
        save()


def run(today: Optional[dt.date] = None, *, send: bool = False,
        only: Optional[str] = None, now: Optional[dt.datetime] = None,
        log=print) -> int:
    """One pass. Returns how many offices it finished."""
    from automations.icd_alerts import office_slack, post as P
    from automations.rashad_metrics import knocks_relay as R
    now = now or dt.datetime.now()
    today = today or now.date()
    mine = _state().get(today.isoformat()) or {} if send else {}
    settled = mine.setdefault("settled", {})
    tries = mine.setdefault("tries", {})
    done = mine.setdefault("posted", {})
    save = (lambda: _save(today, mine)) if send else (lambda: None)
    todo = [k for k in ([only] if only else office_keys()) if k not in settled]
    if not todo:
        return 0
    approved = P.approved_channels()
    values = R._knocks_values()
    if values is None or not approved:
        log("knocks morning: could not read the relay workbook -- next pass")
        return 0
    finished = 0
    for key in todo:
        if send and finished >= PER_PASS:
            break
        office = O.get(key)
        rooms = [c.id for c in approved.get(key) or []]
        if not rooms or office_slack.is_cross_workspace(key):
            log("  %s: no approved Slack room here -- skipped" % key)
            settled[key] = "no room"
            continue
        try:
            built = build(office, values, today, log=log)
            if built and built["waiting"] and send and now.hour < WAIT_HOUR:
                log("  %s: waiting for yesterday's full reading" % key)
                continue
            if not built or not built["week"]:
                log("  %s: nobody knocked this week -- nothing to post" % key)
                settled[key] = "nothing"
                continue
            for room in rooms:
                title = thread_title(room, office.owner, approved)
                if send:
                    _post(office, room, title, built, today, done, save)
                log("  %s: %s '%s' in %s: %s" % (
                    key, "posted" if send else "would post", title, room,
                    " + ".join(p.name for p in built["day"] + built["week"])))
            settled[key] = "posted"
            finished += 1
        except Exception as e:  # noqa: BLE001 -- one office never costs the rest
            tries[key] = int(tries.get(key) or 0) + 1
            log("  %s: FAILED (try %d) %s: %s"
                % (key, tries[key], type(e).__name__, str(e)[:200]))
            if send and tries[key] >= MAX_TRIES:
                settled[key] = "failed"
                _say_failed(office, e, log)
        finally:
            save()
    save()
    return finished


def _say_failed(office, err, log) -> None:
    from automations.icd_alerts import post as P
    for uid in O.APPROVERS:
        try:
            P._dm(uid, "⚠️ Today's *Daily Knocks + Weekly Knocks* thread did "
                       "not go out for *%s* (%s: %s). It tried %d times."
                  % (office.owner, type(err).__name__, str(err)[:150], MAX_TRIES))
        except Exception as e:  # noqa: BLE001
            log("  could not DM %s: %s" % (uid, type(e).__name__))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="knocks_morning")
    ap.add_argument("--day", help="run as of this day, YYYY-MM-DD")
    ap.add_argument("--office", help="one ECO office key")
    ap.add_argument("--send", action="store_true", help="post (default: dry run)")
    a = ap.parse_args(argv)
    if a.send:
        from automations.icd_alerts.post import assert_posting_as_lucy
        assert_posting_as_lucy()
    run(dt.date.fromisoformat(a.day) if a.day else None, send=a.send,
        only=a.office)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
