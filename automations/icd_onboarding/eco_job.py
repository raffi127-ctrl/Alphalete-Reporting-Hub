"""Run this office's onboarding board on the office's OWN computer, on a clock.

Megan, 2026-11-24: *"we need to build an installer now like we have for Lucy
Eco to run on the ICDs machine to fully launch all of these steps on an eco
machine."* This is the CLOCK half of that; `icd_alerts.onboarding_setup` is the
installer half.

WHY A TICK AND NOT A LAUNCHAGENT. On the Lucys the board is
`com.alphalete.icd-onboarding`, an hourly LaunchAgent (deploy/icd_onboarding.sh).
An office machine has no such thing and must not grow one: everything on an ECO
box hangs off the ONE agent it already has (`com.alphalete.lucy-reports`), which
ticks every couple of minutes and calls each feature's `maybe_run`. A second
LaunchAgent is a second thing to install, a second thing to notice has stopped,
and a second thing that needs the Mac's password to put there.

IT RUNS IN ITS OWN PROCESS AND THE TICK DOES NOT WAIT. A board pass walks
ApplicantStream and OwnerVille and takes minutes; the next tick's credit-check
read waits for nobody (`icd_alerts.run.knocks_in_background`, and Colten's
"Lucy is lagging" on 2026-11-06, which was exactly this). So a due pass is
started detached and `maybe_run` returns at once.

NOTHING IS VISIBLE. The pass is a scheduled read on somebody's office computer,
so it opens no window and brings nothing forward
([[feedback_eco_runs_in_background]]). It is not in
`icd_alerts.visible_windows` and must never be: the only windows on an ECO box
are the ones a PERSON has to act in, which here means the installer's sign-ins,
not this.

OFF UNTIL SOMEBODY SWITCHES IT ON. `switch_on()` writes the marker and nothing
runs without it ([[feedback_onboarding_nothing_live_till_built]]). An installed
machine with the marker absent is CORRECT, not broken: the whole onboarding
chain stays off until Megan says the build is done, and the installer says so
in its summary rather than quietly arming forty computers.

    python -m automations.icd_onboarding.eco_job --status
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, Optional, Set

# HOW OFTEN IS `cadence`, NOT A NUMBER HERE. Megan, 2026-11-24: 15 minutes from
# 8 to noon, 30 from noon to 3, hourly the rest of the day. One definition, so
# an office's own machine and the Lucys cannot end up on two clocks
# (icd_onboarding.cadence says why the day is banded).
#
# ALL DAY NOW, not 6:30am to 8:30pm. The old window existed because every pass
# cost the same; banded, an overnight pass is one hourly read, and the first
# fast pass of the morning is ready at 8 instead of waiting for the half hour.

# The no-shows walk keeps its own daily slot, for the reason its schedule entry
# gives: it is the SEVEN-page calendar walk, the answer only changes when a
# recruiter marks a radio, and 21:15 is after the office closes and before the
# next morning's Blue Ink send at 7:30. :15 and not :30, because :30 is the
# board run's own minute and the two drive the same ApplicantStream profile.
# AFTER THE RESUME PUSH HAS LET GO OF APPSTREAM, which 21:15 was not.
# Measured on Raf's box 2026-12-06: `resume_push` runs 05:30-22:00
# (DAY_START/DAY_END), ticks every 15 min (EVERY_MINUTES) and each walk lasts
# 25 (WALK_MINUTES_MULTI -- his machine works three office queues). A 25-minute
# job on a 15-minute clock never lets go, so it holds this office's
# ApplicantStream account for that whole window and the walk below could never
# get in: three asks in a row came back "17 min in", "23 min in", then a fresh
# one "3 min in".
#
# 22:45 and not 22:15: the last tick that can START is 21:59, and 25 minutes
# later is 22:24. It keeps every reason the old slot was picked -- after the
# office closes, before the next morning's Blue Ink send at 7:30, and not :30,
# which is the board pass's own minute on the same profile.
#
# THE BOARD PASS ITSELF NEEDED NOTHING: its bands already run hourly
# 22:00-05:30 (icd_onboarding.cadence), so `seed` gets about seven clear
# attempts a night. This slot was the one thing pinned inside the window.
NO_SHOWS_HOUR = 22
NO_SHOWS_MINUTE = 45

# A pass that has been going this long is a crash's leftover, not a run. The
# Lucys' wrapper bounds the same thing with `pgrep`; a lock with a time in it
# also survives a kill -9, which pgrep cannot tell from "never started".
STALE_LOCK_MINUTES = 90


def _app_dir() -> Path:
    from automations.icd_alerts import config as C
    return C.APP_DIR


def state_path() -> Path:
    return _app_dir() / "onboarding-board.json"


def on_path() -> Path:
    """The switch. Absent = this machine does not run the board yet."""
    return _app_dir() / "onboarding-board.on"


def dry_path() -> Path:
    """THIS BOX RUNS THE BOARD BUT WRITES NOTHING. Absent = it writes.

    A SHAKEDOWN NEEDS THE WHOLE BOARD, NOT ONE STEP (Megan, 2026-12-06: "run
    this fully for Raf starting tomorrow on his ECO machine ... more of a dry
    run ... I want to be sure we've worked out any glitches"). Arming the
    steps one at a time was the right shape while each one was going LIVE
    (2026-12-01, `armed_steps`), because six new writers on a bad morning is
    six things to tell apart. A dry pass writes no cell, so that risk is not
    there and seeing every step's glitches in one log is the point.

    PER BOX, AND NOT A KNOB IN THE SHARED SCRIPT. `deploy/icd_onboarding.sh`
    runs on Lucy 1, 2 and 3 as well, whose boards are live -- editing its
    MODE to "dry" would quietly stop those three writing. A marker on the one
    machine cannot reach them.

    IT FAILS TOWARDS WRITING, deliberately: an unreadable marker leaves the
    box doing what it did yesterday rather than silently going read-only,
    which is the failure nobody notices for a week.
    """
    return _app_dir() / "onboarding-board.dry"


def writes() -> bool:
    """Whether a pass on this machine may write. Both callers ask this."""
    try:
        return not dry_path().exists()
    except Exception:       # noqa: BLE001 -- unreadable marker = write, as before
        return True


def hold_dry(why: str = "") -> None:
    """Hold this machine's board to reads. Reversible with `let_write`."""
    p = dry_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("%s %s\n" % (dt.datetime.now().isoformat(timespec="seconds"),
                              why or "asked from the Hub"), encoding="utf-8")


def let_write() -> None:
    """Let this machine's board write again. Absent marker = writes."""
    try:
        dry_path().unlink()
    except FileNotFoundError:
        pass


def log_path() -> Path:
    return _app_dir() / "onboarding-board.log"


def lock_path() -> Path:
    return _app_dir() / "onboarding-board.lock"


def switched_on() -> bool:
    try:
        return on_path().exists()
    except Exception:       # noqa: BLE001 -- unreadable is not on
        return False


def switch_on(why: str = "", steps=None) -> None:
    """Arm the board on this machine. Deliberately a separate call from the
    installer's setup, so getting a machine READY and turning it ON are two
    decisions and not one.

    `steps` names which steps this machine takes; None means all of them.
    """
    p = on_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    body = "%s %s\n" % (dt.datetime.now().isoformat(timespec="seconds"), why)
    if steps is not None:
        body += "steps: %s\n" % " ".join(sorted(set(steps)))
    p.write_text(body, encoding="utf-8")


def armed_steps() -> Set[str]:
    """The steps this machine is switched on FOR -- not the ones it could do.

    ONE STEP AT A TIME (Megan, 2026-12-01: "start on step 2 and make sure it's
    running then we move over step 3 .. so that we can check to make sure each
    one goes through and not all at once where there are a 100 glitches and I
    get lost"). A board that moved all six steps the moment a box was armed
    would, on its first bad morning, give six things to tell apart at once.

    A MARKER WITH NO LIST IS EVERY STEP, because that is what a marker written
    before this meant, and a box armed yesterday must not quietly go dark.

    INTERSECTED WITH WHAT THIS COPY HAS. A step named here that this agent
    does not carry is NOT armed -- the Hub side keeps running it, which is the
    safe direction (`runs_itself`: a doubled pass repeats itself, a skipped
    one leaves a board with no runner at all).
    """
    try:
        txt = on_path().read_text(encoding="utf-8")
    except Exception:       # noqa: BLE001 -- absent or unreadable is not armed
        return set()
    want: Set[str] = set()
    for line in txt.splitlines():
        line = line.strip()
        if line.lower().startswith("steps:"):
            want |= {w for w in line[6:].replace(",", " ").split() if w}
    here = set(steps_here())
    if not want or "all" in want:
        return here
    return want & here


def switch_off() -> None:
    try:
        on_path().unlink()
    except OSError:
        pass


def _load() -> Dict:
    try:
        return json.loads(state_path().read_text(encoding="utf-8"))
    except Exception:       # noqa: BLE001
        return {}


def _save(s: Dict) -> None:
    try:
        p = state_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(s), encoding="utf-8")
    except Exception:       # noqa: BLE001 -- only costs an extra pass
        pass


def _lock_held(now: Optional[float] = None) -> bool:
    """Is a pass running?

    THE PID IS THE ANSWER WHERE THERE IS ONE. The pass is detached and nothing
    clears this lock when it finishes, so for a long time "held" only meant
    "written less than STALE_LOCK_MINUTES ago" -- ninety minutes. That was
    harmless while the only reader was `maybe_run`, which simply would not
    start a second scheduled pass; it stopped being harmless the moment the
    on-demand pass began asking too (2026-12-01), because every scheduled pass
    then blocked it for an hour and a half.

    So the lock carries the pass's pid, and a pid that is gone is not a lock.
    The age still applies on top -- a recycled pid on a box that has been up
    for weeks should not hold the board forever -- and a lock with no pid in
    it (written by an older release) falls back to the age alone.
    """
    now = time.time() if now is None else now
    try:
        raw = lock_path().read_text(encoding="utf-8").strip().split()
    except Exception:       # noqa: BLE001 -- no lock, or an unreadable one
        return False
    if not raw:
        return False
    try:
        started = float(raw[0])
    except ValueError:
        return False
    if (now - started) >= STALE_LOCK_MINUTES * 60:
        return False
    if len(raw) > 1:
        try:
            pid = int(raw[1])
        except ValueError:
            return True
        if pid > 0 and not _pid_alive(pid):
            return False
    return True


def _pid_alive(pid: int) -> bool:
    """Is that process still there? Unknowable counts as yes, because a lock
    wrongly dropped lets two passes drive one Chrome -- the failure this is
    here to prevent."""
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:     # somebody else's process, but alive
        return True
    except Exception:           # noqa: BLE001 -- Windows, odd platforms
        return True


def _take_lock(pid: Optional[int] = None, owner: str = "") -> None:
    """Mark a pass as running. `pid` is the process doing it -- the detached
    board pass for the scheduled one, this process for the on-demand one --
    so `_lock_held` can tell a finished pass from a running one.

    `owner` is WHO holds it, in words, and it stopped being optional on
    2026-12-02. This lock started out as the board pass's own, so every
    refusal could safely say "this box is running its scheduled board pass".
    Then the resume push took the same lock -- rightly, it drives the same
    Chrome -- and its Indeed walk is minutes long, so that sentence started
    naming the wrong job. Six on-demand passes in half an hour were refused
    with a reason that may not have been true of any of them, and there was
    no way to tell from here.
    """
    p = lock_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    body = "%.0f" % time.time()
    if pid is None:
        pid = _last_pid[-1] if _last_pid else os.getpid()
    line = "%s %d" % (body, int(pid))
    owner = " ".join(str(owner or "").split())
    if owner:
        line += " %s" % owner
    p.write_text(line + "\n", encoding="utf-8")


def lock_owner() -> str:
    """Who holds the Chrome lock, in words, and how long they have had it.

    "" when nobody does. A lock written before owners existed says so rather
    than guessing, because the whole point is to stop asserting which job it
    is ([[feedback_busy_is_not_frozen]]: prove it before saying it).
    """
    if not _lock_held():
        return ""
    try:
        parts = lock_path().read_text(encoding="utf-8").split()
    except Exception:       # noqa: BLE001
        return ""
    if not parts:
        return ""
    who = " ".join(parts[2:]) if len(parts) > 2 else "a job that did not say which"
    try:
        # CLAMPED AT ZERO. The timestamp is written with "%.0f", so a lock
        # taken a moment ago can read a hair in the future and print
        # "(-0 min in)", which looks like a bug in the thing you are reading
        # about.
        mins = max(0.0, (time.time() - float(parts[0])) / 60.0)
        return "%s (%.0f min in)" % (who, mins)
    except Exception:       # noqa: BLE001
        return who


def _drop_lock() -> None:
    try:
        lock_path().unlink()
    except OSError:
        pass


# PUBLIC, FOR ANYTHING ELSE THAT DRIVES THIS BOX'S CHROME. The on-demand pass
# (`icd_alerts.office_jobs`) runs in its own process, and two processes on the
# one ApplicantStream Chrome close each other's pages -- `_connect` keeps
# `pages[0]` and closes the rest, so the loser gets TargetClosedError on a
# browser that is perfectly healthy. Named rather than reaching for the
# underscores from outside.
def board_lock_held(now: Optional[float] = None) -> bool:
    return _lock_held(now)


def take_board_lock(owner: str = "the onboarding board",
                    pid: Optional[int] = None) -> None:
    """`pid` is the process doing the work when that is not this one -- a
    job the agent starts detached (new starts -> Apex) holds the lock under
    its OWN pid, so the lock frees when that process ends, not the agent."""
    _take_lock(os.getpid() if pid is None else int(pid), owner=owner)


def drop_board_lock() -> None:
    _drop_lock()


def offices() -> list:
    """The offices this machine works.

    ASKED OF `eco_steps`, which SHIPS, not of `icd_onboarding.run`, which
    cannot: that module is the Hub's runner and reaches OwnerVille and gspread
    through its siblings. Both answer off the same enrolment through
    `config.base_office_key`, so there is one answer to whose board this is.
    """
    try:
        from automations.icd_onboarding import eco_steps as ES
        return list(ES.offices())
    except Exception:       # noqa: BLE001 -- not an enrolled machine
        return []


def steps_here() -> list:
    """The step names this machine can do for itself, newest first in the list
    they are added to. Empty means there is nothing to run, which is the
    correct answer on a box whose copy is older than the step."""
    try:
        from automations.icd_onboarding import eco_steps as ES
        return [n for n, _ in ES.STEPS]
    except Exception:       # noqa: BLE001
        return []


def board_due(now: Optional[dt.datetime] = None,
              state: Optional[Dict] = None) -> bool:
    """Is a board pass due, on this hour's band (`cadence`)?"""
    from automations.icd_onboarding import cadence as CAD
    now = now or dt.datetime.now()
    last = float((state if state is not None else _load()).get("board", 0) or 0)
    when = dt.datetime.fromtimestamp(last) if last else None
    return CAD.due(when, now)


def no_shows_due(now: Optional[dt.datetime] = None,
                 state: Optional[Dict] = None) -> bool:
    """Once on a given day, at or after its slot.

    AT OR AFTER, not 'in that minute'. A tick is every couple of minutes, a
    machine can be asleep at 21:15, and a walk that only fires inside one
    minute is the shape that shipped at 19:30 and never ran once.
    """
    now = now or dt.datetime.now()
    if (now.hour, now.minute) < (NO_SHOWS_HOUR, NO_SHOWS_MINUTE):
        return False
    said = str((state if state is not None else _load()).get("no_shows_day", ""))
    return said != now.date().isoformat()


def _start(args: list, log) -> bool:
    """Run the board module detached, with nothing on screen."""
    root = Path(__file__).resolve().parents[2]
    kw: Dict = {"cwd": str(root), "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        # Out of sight AND out of the console: an office owner should not see a
        # window appear, and launchd/Task Scheduler must not kill what is left
        # in the tick's group when the tick exits.
        kw["creationflags"] = (getattr(subprocess, "DETACHED_PROCESS", 0x8)
                               | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP",
                                         0x200)
                               | getattr(subprocess, "CREATE_NO_WINDOW", 0x8000000))
    else:
        kw["start_new_session"] = True
    try:
        p = log_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        out = open(p, "a", encoding="utf-8")
        out.write("\n[%s] %s\n" % (dt.datetime.now().isoformat(timespec="seconds"),
                                   " ".join(args)))
        out.flush()
        # `eco_steps`, not `icd_onboarding.run`: the second is the Hub's
        # runner and its steps reach Google Sheets and the Hub's OwnerVille
        # session. This machine runs the steps that reach their source the
        # ECO way, with its own logins, and writes through the relay.
        proc = subprocess.Popen([sys.executable, "-u", "-m",
                                 "automations.icd_onboarding.eco_steps"] + args,
                                stdout=out, stderr=subprocess.STDOUT, **kw)
    except Exception as e:  # noqa: BLE001 -- never lose a tick to this
        log("onboarding board could not start: %s" % type(e).__name__)
        return False
    # THE PID, so the lock can say whether the pass is still ALIVE rather than
    # only how old it is. See `_lock_held`.
    _last_pid.append(proc.pid)
    return True


# Set by `_start`, read by `maybe_run` when it takes the lock. A list because
# the two are separate calls and this is the simplest thing that carries one
# integer between them without a module-level global being reassigned.
_last_pid: list = []


def maybe_run(log=print, now: Optional[dt.datetime] = None) -> bool:
    """Called from every agent tick. Cheap when nothing is due.

    Returns True when a pass was STARTED, not when one finished -- it is
    detached on purpose and its answer lands in the board, not here.

    `now` is for the tests, and it is a PARAMETER rather than a patched clock
    because the two slots here are the whole behaviour: which of them wins
    when both are due cannot be checked at all if the answer depends on what
    time it happens to be when the suite runs.
    """
    if os.environ.get("LUCY_NO_ONBOARDING_BOARD"):
        return False
    if not switched_on():
        return False
    if not offices():
        # Enrolled for nothing: not an error, and not worth a line every tick.
        return False
    now = now or dt.datetime.now()
    state = _load()
    if _lock_held():
        return False

    # THE NO-SHOWS WALK GOES FIRST when both are due, and only one of the two
    # starts per tick. They drive the SAME ApplicantStream profile, and the
    # walk is the one with a deadline on it: the Blue Ink send at 7:30 the next
    # morning is what must not mail documents to somebody who did not come.
    #
    # ONLY IF THIS MACHINE HAS THAT STEP. The walk is a seven-page
    # ApplicantStream read and its ECO reader is not built yet, so asking for
    # it here would start a pass with nothing to do every night and mark the
    # day done. A step this copy does not have is simply not run.
    # WHAT THIS MACHINE IS ARMED FOR, not everything it could do. Steps move
    # one at a time; the rest stay on the Hub side until they are named here.
    can = sorted(armed_steps())
    # DRY IS A PROPERTY OF THE BOX, asked once per tick so both branches below
    # agree. `--write` used to be hardcoded in both ([[dry_path]] says why a
    # box is held dry).
    wr = ["--write"] if writes() else []
    if "no_shows" in can and no_shows_due(now, state):
        if not _start(["--only", "no_shows"] + wr, log):
            return False
        state["no_shows_day"] = now.date().isoformat()
        _save(state)
        _take_lock(owner="the scheduled no-shows walk")
        log("onboarding: no-shows walk started in the background")
        return True

    board = [n for n in can if n != "no_shows"]
    if not board or not board_due(now, state):
        return False
    # NAMED, never "everything": a pass asks for exactly the armed steps, so
    # arming one more is the only thing that makes this machine do one more.
    only = []
    for n in board:
        only += ["--only", n]
    if not _start(only + wr, log):
        return False
    state["board"] = time.time()
    _save(state)
    _take_lock(owner="the scheduled board pass")
    log("onboarding board started in the background")
    return True


def status() -> str:
    state = _load()
    last = float(state.get("board", 0) or 0)
    return "\n".join([
        "switched on : %s" % ("yes" if switched_on() else "NO (nothing runs)"),
        "writes      : %s" % ("yes" if writes()
                              else "NO -- held dry (onboarding-board.dry)"),
        "steps armed : %s" % (", ".join(sorted(armed_steps())) or "none"),
        "steps here  : %s" % (", ".join(steps_here()) or "none"),
        "offices     : %s" % (", ".join(offices()) or "none on this machine"),
        "last pass   : %s" % (dt.datetime.fromtimestamp(last)
                              .isoformat(timespec="seconds") if last else "never"),
        "no-shows    : %s" % (state.get("no_shows_day") or "never"),
        "a pass now  : %s" % ("yes" if _lock_held() else "no"),
        "log         : %s" % log_path(),
    ])


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--status", action="store_true", help="say where this stands")
    ap.add_argument("--on", action="store_true",
                    help="arm the board on this machine")
    ap.add_argument("--off", action="store_true", help="disarm it")
    ap.add_argument("--steps", default=None,
                    help="which steps this machine takes, e.g. 'seed ownerville'; "
                         "left out means all of them")
    a = ap.parse_args(argv)
    if a.on:
        switch_on("by hand",
                  steps=(a.steps.replace(",", " ").split() if a.steps else None))
        print("the onboarding board is ON on this machine for: %s"
              % (", ".join(sorted(armed_steps())) or "nothing this copy has"))
    if a.off:
        switch_off()
        print("the onboarding board is OFF on this machine.")
    print(status())
    return 0


if __name__ == "__main__":
    sys.exit(main())
