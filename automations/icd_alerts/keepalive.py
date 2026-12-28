"""Keep the sweep's LaunchAgent alive, from outside the sweep.

Megan, 2026-12-21: "we need to be able to fix it from here. nothing has
changed." Raf's MacBook stopped checking in at 10:59 and stayed dark for
hours. It was powered on and logged in; the relay is pull-only, so with
nothing on the box polling there was no route to it from anywhere, and a
person had to walk to the machine.

WHY THE WATCHDOG WE ALREADY HAD CANNOT DO THIS. `watchdog.py` guards a
sweep that is RUNNING -- it abandons a tick that overruns so the next one
starts clean. It lives inside the job, so the one failure it cannot see is
the job not running at all.

AND THAT FAILURE IS WRITTEN DOWN IN OUR OWN CODE. sweep_cadence._ensure_mac
carries it: `launchctl unload` terminates the job's processes, which is the
very process doing the unloading, so the reload on the next line never runs
and the agent is left UNLOADED with no error anywhere -- no traceback, no
fault, nothing. "A desktop that simply stopped." Kash's iMac went silent at
21:31 and was still silent at noon two days later.

SO THIS RUNS AS ITS OWN LaunchAgent, every five minutes, and does one job:
if the sweep's agent is not loaded, load it; if launchd has not fired it in
STALE_MINUTES, kick it. It is deliberately tiny -- no browser, no network,
no Sheets -- because a helper that can hang is a helper that dies with the
thing it was meant to rescue.

THE TICK STAMP IS THE SIGNAL. run.py touches it at the START of every
sweep, before any work. A fresh stamp therefore proves launchd is firing
the job, which is the thing in question; it says nothing about the sweep
succeeding, and it is not meant to. A sweep that runs and fails is a
different problem with its own reporting.

Darwin only. Windows gets False everywhere rather than an exception: no ICD
machine is a PC today, and a safeguard must never be the thing that breaks
an install.
"""
from __future__ import annotations

import datetime as dt
import os
import platform
import subprocess
from pathlib import Path
from typing import List, Optional

LABEL = "com.alphalete.lucy-reports.keepalive"
# The agent it looks after. sweep_cadence owns this name; it must not move.
SWEEP_LABEL = "com.alphalete.lucy-reports"

HOME = os.path.expanduser("~")
STATE = Path(HOME) / ".lucy-reports"
TICK = STATE / "last-tick"
# OUR OWN stamp, so a box that is reachable can still be told apart from a
# box that is off: a fresh keepalive stamp with a stale tick is an agent
# that died, which is exactly the case this heals.
OWN_TICK = STATE / "keepalive-tick"

# The sweep fires every two minutes. Fifteen is seven missed ticks: long
# enough that a slow sweep holding its slot is not mistaken for a dead one
# (watchdog abandons at twenty), short enough that nobody's morning is gone.
STALE_MINUTES = 15
EVERY_SECONDS = 300


def _run(cmd: List[str], timeout: int = 20) -> "subprocess.CompletedProcess":
    return subprocess.run(cmd, capture_output=True, timeout=timeout,
                          check=False)


def plist_path(label: str = LABEL) -> Path:
    return Path(HOME) / "Library" / "LaunchAgents" / ("%s.plist" % label)


def touch_tick(now: Optional[dt.datetime] = None) -> bool:
    """Record that launchd fired the sweep. Called at the top of run.py."""
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        TICK.write_text((now or dt.datetime.now()).isoformat())
        return True
    except Exception:      # noqa: BLE001 — a stamp must never fail a sweep
        return False


def _age_minutes(path: Path, now: Optional[dt.datetime] = None) -> Optional[float]:
    """Minutes since `path` was written, or None if it has never been."""
    try:
        raw = path.read_text().strip()
    except Exception:      # noqa: BLE001 — missing or unreadable
        return None
    try:
        then = dt.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return ((now or dt.datetime.now()) - then).total_seconds() / 60.0


def _uid() -> str:
    return str(os.getuid()) if hasattr(os, "getuid") else "0"


def agent_is_loaded(label: str = SWEEP_LABEL) -> bool:
    """Is launchd holding this agent at all?

    `launchctl print` rather than `list`: list's exit code is 0 for a label
    it does not know on some builds, which would read as healthy.
    """
    try:
        out = _run(["launchctl", "print",
                    "gui/%s/%s" % (_uid(), label)])
    except Exception:      # noqa: BLE001
        return False
    return out.returncode == 0


def boot_job_is_loaded() -> bool:
    """Is the sweep running as the BOOT job instead of the login one?

    boot_schedule moves an office off SWEEP_LABEL: it installs a LaunchDaemon
    under its own label and DELETES the login plist. Asking only about the
    login one, eight offices (Samuel, Cyrus, Carlos, Jose, Haytham, Hasan,
    Tre, Khalil) reported "sweep agent not loaded; could not load" every five
    minutes from 2026-12-22 while their numbers kept arriving.
    """
    try:
        from automations.icd_alerts import boot_schedule
        return boot_schedule.loaded()
    except Exception:      # noqa: BLE001 — an older copy, an odd machine
        return False


def _load(log) -> bool:
    """Put the sweep's agent back. The plist on disk is already right."""
    path = plist_path(SWEEP_LABEL)
    if not path.is_file():
        log("keepalive: no sweep LaunchAgent on this computer; nothing to do")
        return False
    out = _run(["launchctl", "load", str(path)])
    ok = out.returncode == 0
    log("keepalive: the sweep's agent was NOT LOADED -- %s"
        % ("loaded it back" if ok else "could not load it back"))
    return ok


def _kick(log) -> bool:
    """Loaded but not firing. Restart the job in place."""
    out = _run(["launchctl", "kickstart", "-k",
                "gui/%s/%s" % (_uid(), SWEEP_LABEL)])
    ok = out.returncode == 0
    log("keepalive: the sweep has not run in %d minutes -- %s"
        % (STALE_MINUTES, "restarted it" if ok else "could not restart it"))
    return ok


def check(log=print, now: Optional[dt.datetime] = None) -> dict:
    """Look at the sweep's agent and heal it if it is down.

    Returns what it found, so a test can read it and a log can say it.
    """
    state = {"loaded": None, "tick_age": None, "did": "nothing"}
    if platform.system() != "Darwin":
        return state
    # Read BEFORE it is overwritten: a recent one means this Mac was awake.
    own_age = _age_minutes(OWN_TICK, now=now)
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        OWN_TICK.write_text((now or dt.datetime.now()).isoformat())
    except Exception:      # noqa: BLE001
        pass
    # THE BOOT JOB FIRST. Where it is loaded, the login agent is gone on
    # purpose; loading that back would sweep the office twice.
    if boot_job_is_loaded():
        state["loaded"] = True
        age = _age_minutes(TICK, now=now)
        state["tick_age"] = age
        # Restarting a system job takes the administrator password, so a
        # stopped one is only SAID. And only when we also ran a moment ago:
        # after a night asleep every stamp is old and nothing is wrong.
        awake = own_age is not None and own_age * 60 <= EVERY_SECONDS * 2
        if age is not None and age >= STALE_MINUTES and awake:
            state["did"] = "could not restart the boot job"
            log("keepalive: the boot job has not run in %d minutes"
                % int(age))
            _tell_us(state)
        return state
    loaded = agent_is_loaded()
    state["loaded"] = loaded
    if not loaded:
        # Read here too: without it every report said "no tick stamp yet",
        # stamp or no stamp.
        state["tick_age"] = _age_minutes(TICK, now=now)
        state["did"] = "loaded" if _load(log) else "could not load"
        _tell_us(state)
        return state
    age = _age_minutes(TICK, now=now)
    state["tick_age"] = age
    # NEVER KICK ON A MISSING STAMP. A box whose code predates the stamp has
    # no file and is perfectly healthy; restarting it every five minutes
    # because of that would be this helper causing the outage it exists to
    # prevent. The first sweep after the update writes one.
    if age is None:
        return state
    if age >= STALE_MINUTES:
        state["did"] = "kicked" if _kick(log) else "could not kick"
        # SAID EVERY TIME, not once. A box that needs kicking twice is a
        # sweep that dies on startup -- kickstarting a crash just crashes
        # again -- and the only way anyone learns that is a fault each
        # time it happens.
        _tell_us(state)
    return state


def ensure(log=print) -> bool:
    """Install (or correct) the keepalive's own LaunchAgent. True if changed.

    Called from selfupdate, so every box that is still updating picks it up
    without anyone visiting it. A box already dark cannot be reached by this
    or by anything else -- that one needs a person once, and then never
    again.
    """
    if platform.system() != "Darwin":
        return False
    # Only a box that actually runs the sweep has a sweep to heal. Without
    # this, importing selfupdate on a laptop -- or just running the repo's
    # tests -- installs a LaunchAgent nobody asked for, which then kickstarts
    # reports on a machine that should never run them.
    if not plist_path(SWEEP_LABEL).is_file():
        return False
    path = plist_path()
    python = _python_for_agent()
    if not python:
        log("keepalive: no interpreter to run it with; left alone")
        return False
    want = _plist_text(python)
    try:
        if path.is_file() and path.read_text() == want:
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(want)
    except Exception as e:      # noqa: BLE001
        log("keepalive: could not write its agent (%s)" % type(e).__name__)
        return False
    # DETACHED, AND AFTER THIS PROCESS IS GONE -- the lesson sweep_cadence
    # paid for. This runs inside the sweep, and an unload here would kill
    # the sweep before the load ran. Both calls are one shell command so no
    # process has to survive between them.
    try:
        subprocess.Popen(
            ["/bin/sh", "-c",
             "sleep 20; launchctl unload %s; launchctl load %s"
             % (str(path), str(path))],
            start_new_session=True,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:      # noqa: BLE001 — the plist is right on disk either
        pass               # way, so the next login loads it
    log("keepalive: installed, so a stopped sweep restarts itself")
    return True


def _python_for_agent() -> str:
    """The interpreter the agent should use: the one running this."""
    import sys
    return sys.executable or ""


def _app_root() -> str:
    """Where `automations` lives, so the agent can import it."""
    return str(Path(__file__).resolve().parents[2])


def _plist_text(python: str) -> str:
    return """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
 "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>%s</string>
  <key>ProgramArguments</key>
  <array>
    <string>%s</string>
    <string>-m</string>
    <string>automations.icd_alerts.keepalive</string>
    <string>--check</string>
  </array>
  <key>WorkingDirectory</key><string>%s</string>
  <key>EnvironmentVariables</key>
  <dict><key>PYTHONPATH</key><string>%s</string></dict>
  <key>StartInterval</key><integer>%d</integer>
  <key>RunAtLoad</key><true/>
</dict>
</plist>
""" % (LABEL, python, _app_root(), _app_root(), EVERY_SECONDS)



def _facts(state: dict) -> str:
    """One line we can read in a channel. No secrets, no paths of anyone's."""
    bits = []
    bits.append("sweep agent %s"
                % ("not loaded" if state.get("loaded") is False else "loaded"))
    age = state.get("tick_age")
    if age is None:
        bits.append("no tick stamp yet")
    else:
        bits.append("last fired %d min ago" % int(age))
    try:
        bits.append("release %s"
                    % (Path(HOME, ".lucy-reports", "applied-release")
                       .read_text().strip() or "unknown"))
    except Exception:      # noqa: BLE001
        pass
    try:
        st = os.statvfs(HOME)
        free = st.f_bavail * st.f_frsize / (1024.0 ** 3)
        bits.append("%.1f GB free" % free)
    except Exception:      # noqa: BLE001
        pass
    bits.append("keepalive %s" % state.get("did", "nothing"))
    return "; ".join(bits)


def _tell_us(state: dict) -> bool:
    """Hand the facts to a DETACHED CHILD to send, and return at once.

    THIS IS THE HALF THAT WAS MISSING. A box whose sweep is dead cannot
    tell us anything, because the thing that reports is the thing that
    died -- so a dark machine looked identical to one that was switched
    off, and the only way to find out was to walk to it. Raf's was dark
    for most of 2026-12-21 and nobody here could say why.

    IT GOES TO A CHILD, NOT DOWN THIS PROCESS. launchd will not start a
    second copy of this agent while one is still running, so a wedged
    socket here would stop the healing for as long as it hung -- the
    helper becoming the outage, which is the thing it exists to prevent.
    The child can hang and be killed on its own without costing a tick.

    report_fault already exists and needs no change at the relay: the
    fault lands in ICD Faults, where it can be read from anywhere.
    """
    if platform.system() != "Darwin":
        return False
    try:
        subprocess.Popen(
            [_python_for_agent(), "-m", "automations.icd_alerts.keepalive",
             "--report", _facts(state)],
            cwd=_app_root(), start_new_session=True,
            env=dict(os.environ, PYTHONPATH=_app_root()),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:      # noqa: BLE001 — never cost a heal
        return False


def _send_report(summary: str) -> None:
    """The child's whole job. Best effort, never raises.

    Imported HERE and not at the top of the module: the healing path must
    stay free of the network, and a test reads these imports to prove it.
    """
    try:
        from automations.icd_alerts import relay as R
        R.report_fault("keepalive", summary)
    except Exception:      # noqa: BLE001
        pass

def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true",
                    help="heal the sweep's agent if it is down")
    ap.add_argument("--install", action="store_true",
                    help="write this keepalive's own LaunchAgent")
    ap.add_argument("--report", default="",
                    help="the child's job: hand one line to report_fault")
    args = ap.parse_args(argv)
    if args.report:
        _send_report(args.report)
        return 0
    if args.install:
        ensure()
        return 0
    check()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
