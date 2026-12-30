"""The same-day Apex add, run BY THE OFFICE'S OWN COMPUTER.

Megan, 2026-12-30: "This is only supposed to be running on Raf's eco machine."

WHAT MOVED AND WHY. The same-day add used to be an hourly LaunchAgent on
Lucy 3 that read the board and handed the names to the office box over the
relay (`same_day.run`). The typing was always the box's; Lucy 3 was only the
alarm clock. That still made one machine wait on another, which is the thing
the fleet is not supposed to do, and it meant a Lucy being busy or behind
delayed somebody's payroll record.

This runs the whole pass on the box itself: its own clock, its own board
read, its own typing. Nothing else has to be awake.

THE BOARD READ WORKS HERE. `fillers.rows_anywhere` is a gspread read on a
Lucy and a RELAY read on an office computer, which has no Google access at
all -- so the box can read its own board without credentials it must never
hold.

THE OFFICE'S ANSWERS CANNOT BE READ HERE, SO THEY ARE REMEMBERED. State
Working In, State to be taxed in and rate of pay live on the enrolment tab,
which needs Google. Every `apex_week` job the box is sent already carries
them, so `remember()` keeps the last set on disk and this pass reuses it.

IT HOLDS RATHER THAN GUESSES. With no remembered answers the pass does
nothing and says so. A blank state lands on a tax record, where the wrong
value is both wrong and invisible -- and inventing "Texas" because this
office has always said Texas is exactly the guess that must not be made.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
from pathlib import Path
from typing import Dict, List, Optional

#: Same window the Lucy timer used: 09:10-19:10 machine-local. Outside it the
#: pass does nothing, which is also what keeps it clear of the 4am batch.
WINDOW = (9, 19)

#: One pass an hour. The board is ticked through the day, so a pass that
#: finds nobody new is the normal case and must stay cheap.
EVERY_MINUTES = 60
# How many people one call to run_week handles. Small enough that a failure
# costs minutes rather than the whole 110-minute window.
BATCH = 5

#: A pass that claims to be running for longer than this is treated as gone
#: (the machine slept, the agent was replaced) so one crash cannot wedge the
#: add forever.
STALE_AFTER_S = 150 * 60


def _dir() -> Path:
    base = os.environ.get("LUCY_APP_DIR") or os.path.join(
        os.path.expanduser("~"), ".config", "recruiting-report")
    return Path(base)


def state_path() -> Path:
    return _dir() / "apex-same-day-local.json"


def _load(path: Optional[Path] = None) -> Dict:
    try:
        return json.loads((path or state_path()).read_text(encoding="utf-8"))
    except Exception:          # noqa: BLE001 -- no state is an empty state
        return {}


def _save(st: Dict, path: Optional[Path] = None) -> None:
    p = path or state_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(st, indent=1, sort_keys=True), encoding="utf-8")


def remember(settings: Dict, *, path: Optional[Path] = None) -> Dict:
    """Keep the office's own Apex answers, as delivered with a job.

    Only non-empty values are kept, and an empty delivery never erases what
    is already known: a job sent without them is not the office withdrawing
    them.
    """
    clean = {str(k): str(v).strip()
             for k, v in dict(settings or {}).items()
             if str(v or "").strip()}
    if not clean:
        return {}
    st = _load(path)
    keep = dict(st.get("settings") or {})
    keep.update(clean)
    st["settings"] = keep
    st["settings_seen_at"] = dt.datetime.now().isoformat(timespec="seconds")
    _save(st, path)
    return keep


def known_settings(*, path: Optional[Path] = None) -> Dict:
    return dict(_load(path).get("settings") or {})


def _in_window(now: dt.datetime) -> bool:
    return WINDOW[0] <= now.hour < WINDOW[1]


def due(now: Optional[dt.datetime] = None, state: Optional[Dict] = None,
        every: float = EVERY_MINUTES) -> bool:
    now = now or dt.datetime.now()
    if not _in_window(now):
        return False
    st = state if state is not None else _load()
    last = float(st.get("last_pass") or 0)
    return (time.time() - last) >= every * 60


def _alive(st: Dict, now: Optional[float] = None) -> str:
    """'' when no pass of ours is still going, else why we are standing down."""
    run = st.get("running") or {}
    pid, at = run.get("pid"), float(run.get("at") or 0)
    if not pid or not at:
        return ""
    if (now or time.time()) - at > STALE_AFTER_S:
        return ""
    try:
        os.kill(int(pid), 0)
    except Exception:          # noqa: BLE001 -- gone, so not running
        return ""
    return "a same-day pass started %s is still going" % (
        dt.datetime.fromtimestamp(at).isoformat(timespec="seconds"))


def _office_key() -> str:
    """This computer's own office. Empty when it is not an enrolled box."""
    try:
        from automations.icd_alerts import config as C
        for rec in C.active_enrollments():
            key = str(rec.get("office_key") or "").strip()
            if key:
                return key
    except Exception:          # noqa: BLE001 -- not enrolled / no config
        return ""
    return ""


def tick(log=print, now: Optional[dt.datetime] = None,
         today: Optional[dt.date] = None, *, live: bool = True,
         path: Optional[Path] = None, board_rows=None, run_week=None,
         office: Optional[str] = None, showed_up=None) -> Dict:
    """One pass, called from the agent's own tick. Cheap when nothing is due.

    Never raises for correctness: the agent tick must survive a bad board or
    a busy Apex, and the next pass tries again.
    """
    now = now or dt.datetime.now()
    st = _load(path)
    if not due(now, st):
        return {"status": "not_due"}
    busy = _alive(st)
    if busy:
        log("  apex same-day: standing down -- %s" % busy)
        return {"status": "busy", "why": busy}

    office = office or _office_key()
    if not office:
        return {"status": "not_an_office_box"}

    today = today or now.date()
    monday = today - dt.timedelta(days=today.weekday())

    # CLAIM THE PASS BEFORE THE SLOW PART, so two ticks cannot both run it.
    st["last_pass"] = time.time()
    st["running"] = {"pid": os.getpid(), "at": time.time()}
    _save(st, path)

    try:
        from automations.apex_new_starts import same_day as SD
        reader = board_rows
        if reader is None:
            from automations.apex_new_starts import eco_run as E
            reader = E._board_rows
        # A BOARD THAT CANNOT BE READ IS NOT A DAY WITH NOBODY ON IT.
        try:
            rows = reader(office, monday, log=log)
        except Exception as e:  # noqa: BLE001
            log("  apex same-day: could not read the board (%s) -- trying "
                "again next pass" % type(e).__name__)
            return {"status": "error",
                    "error": "board: %s: %s" % (type(e).__name__,
                                                str(e)[:160])}
        names = (showed_up or SD.showed_up_today)(rows, today, log=log)
        if not names:
            return {"status": "none", "day": today.isoformat()}

        day_key = "%s/%s" % (office, today.isoformat())
        done = set((st.get("added") or {}).get(day_key) or [])
        fresh = [n for n in names if n not in done]
        if not fresh:
            return {"status": "none", "day": today.isoformat(),
                    "already": sorted(done)}

        settings = known_settings(path=path)
        # NO REMEMBERED ANSWERS -> HOLD AND SAY SO. Typing a state this
        # office never answered puts a wrong value on a tax record, where it
        # is invisible. The next apex_week job teaches the box its answers.
        if not settings:
            log("  apex same-day: %d turned up today (%s) but this box has "
                "not been told the office's Apex answers yet (state working "
                "in / taxed in / rate) -- holding them, not guessing"
                % (len(fresh), ", ".join(fresh)))
            return {"status": "held", "day": today.isoformat(),
                    "waiting_for": "office_settings", "names": fresh}

        if not live:
            log("  apex same-day (dry): would add %d: %s"
                % (len(fresh), ", ".join(fresh)))
            return {"status": "dry_run", "day": today.isoformat(),
                    "would": fresh}

        runner = run_week
        if runner is None:
            from automations.apex_new_starts import eco_run as E
            runner = E.run_week
        log("  apex same-day: adding %d who turned up today: %s"
            % (len(fresh), ", ".join(fresh)))
        # live=True EXPLICITLY. `run_week`'s own default is live=False, so
        # leaving it off makes a pass that reports success and types nothing
        # -- the quietest possible way to miss a payroll week.
        appstream = ""
        try:
            from automations.icd_alerts import office_jobs as OJ
            appstream = OJ._appstream_id(office) or ""
        except Exception:      # noqa: BLE001 -- not read by run_week anyway
            appstream = ""
        # FIVE AT A TIME, RECORDED AFTER EACH. Megan, 2026-12-30: "I don't
        # want to wait 110 min to see it fail for the 100th time -- why can't
        # we just do a batch of 5 at a time?" One run of forty-odd people
        # answers once, at the end, so a fault in the first person costs the
        # whole window and nobody learns anything until it is over. In batches
        # the board and this file move after every five, a failure costs one
        # batch, and whoever is watching Apex sees names appear as they go in.
        added = []
        held = []
        for i in range(0, len(fresh), BATCH):
            batch = fresh[i:i + BATCH]
            log("  apex same-day: batch %d of %d -- %s"
                % (i // BATCH + 1, (len(fresh) + BATCH - 1) // BATCH,
                   ", ".join(batch)))
            try:
                res = runner(monday, office_appstream=appstream,
                             office_key=office, live=True, only=batch,
                             showed_up_on=today, office_settings=settings,
                             log=log)
            except Exception as e:      # noqa: BLE001
                # THE REST OF THE DAY STILL GOES IN. One bad batch is not a
                # reason to leave the other thirty-five people unpaid.
                log("  apex same-day: batch %d raised (%s: %s) -- carrying on"
                    % (i // BATCH + 1, type(e).__name__, str(e)[:120]))
                held.extend({"name": n, "why": "batch raised: %s"
                             % type(e).__name__} for n in batch)
                continue
            got = [str(a.get("name") or a)
                   for a in (res or {}).get("added") or []]
            added.extend(got)
            held.extend((res or {}).get("needs_hand") or [])
            # WRITTEN DOWN NOW, not at the end: if the box is shut or the
            # window closes mid-way, what already went in is not handed over
            # a second time.
            st = _load(path)
            st.setdefault("added", {}).setdefault(day_key, [])
            st["added"][day_key] = sorted(set(st["added"][day_key]) | set(got))
            _save(st, path)
        res = {"added": [{"name": n} for n in added], "needs_hand": held}
        st = _load(path)
        st.setdefault("added", {}).setdefault(day_key, [])
        keep = {"%s/%s" % (office, (today - dt.timedelta(days=d)).isoformat())
                for d in (0, 1)}
        st["added"] = {k: v for k, v in st["added"].items() if k in keep}
        st["last_result"] = {"day": today.isoformat(),
                             "added": added,
                             "held": len((res or {}).get("needs_hand") or []),
                             "at": dt.datetime.now().isoformat(
                                 timespec="seconds")}
        _save(st, path)
        return {"status": "ran", "day": today.isoformat(), "added": added,
                "held": (res or {}).get("needs_hand") or []}
    finally:
        st2 = _load(path)
        st2.pop("running", None)
        _save(st2, path)
