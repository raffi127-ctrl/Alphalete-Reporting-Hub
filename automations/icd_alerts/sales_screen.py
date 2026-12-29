"""Sales Today over the whole screen of Raf's Mac.

Megan 2026-12-29: "can we put a matching BG on Raf's eco machine too since his
is with the fleet?", then "then build out Raf's". Raf's Mac sits beside the six
Lucys, so it shows the same kind of page they do. ONLY the offices in OFFICES:
everywhere else Lucy still shows nothing at all (visible_windows.py).

This computer cannot read the org's sales, so the numbers are sent to it:
Lucy 3 (lucy_screens/raf_screen.py) -> the relay's Office Jobs list -> here.
receive() keeps them; tick() redraws the page and keeps the window up.

The window is the Lucys' own (lucy_screens/viewer.js): it takes no focus, lets
clicks through, does not slow a browser under it, and steps aside the moment
somebody touches the Mac, back after 5 minutes of nobody touching it.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, Optional

from automations.icd_alerts import config as C

OFFICES = ("raf",)
FOLDER = C.APP_DIR / "sales-screen"
DATA = FOLDER / "sales.json"
PAGE = FOLDER / "sales.html"
APP = FOLDER / "Lucy Screen.app"
STAMP = FOLDER / "viewer.sha"
VIEWER = Path(__file__).resolve().parents[1] / "lucy_screens" / "viewer.js"

# Numbers arrive when they change, and hourly when they don't (raf_screen.py).
LATE = 2 * 3600
# This Mac redraws once per agent run, not every minute as a Lucy does, and one
# run can take 20 minutes. Past this the page itself says it stopped.
STOPPED = 90 * 60


def _load() -> Optional[Dict]:
    try:
        return json.loads(DATA.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def receive(payload: Dict, office_key: str, log=print) -> Dict:
    """{"day", "at", "got": {owner: sales}} or {"off": true} -> job result."""
    if office_key not in OFFICES:
        return {"status": "error", "error": "this office has no sales screen"}
    if payload.get("off"):
        _close()
        shutil.rmtree(FOLDER, ignore_errors=True)
        return {"status": "ok", "showing": False}
    new = {"day": str(payload["day"]), "at": float(payload["at"]),
           "got": {str(k): int(v) for k, v in (payload.get("got") or {}).items()}}
    if new["at"] >= (_load() or {"at": 0})["at"]:   # a late, older job never wins
        FOLDER.mkdir(parents=True, exist_ok=True)
        DATA.write_text(json.dumps(new), encoding="utf-8")
    tick(log)
    return {"status": "ok", "showing": _running()}


def page(data: Dict, now: float) -> str:
    from automations.lucy_screens import new_year
    if data["day"] != dt.date.fromtimestamp(now).isoformat():
        data = {"at": data["at"], "got": {}}
        return new_year.sales_page(data, now, stop_after=STOPPED,
                                   empty="Waiting for today&rsquo;s sales")
    return new_year.sales_page(data, now, late=LATE, stop_after=STOPPED)


def tick(log=print) -> bool:
    """Every agent run. Nothing at all on a Mac that was never sent numbers."""
    data = _load()
    if data is None or sys.platform != "darwin":
        return False
    PAGE.write_text(page(data, time.time()), encoding="utf-8")
    if _build(log) and not _running():
        # -g: never takes focus from what Lucy or a person has in front
        subprocess.run(["open", "-g", str(APP)], check=False)
        time.sleep(2)
        pid = _pid()
        if pid:     # the display stays on for exactly as long as the page is up
            subprocess.Popen(["/usr/bin/caffeinate", "-d", "-w", pid],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    return True


def _pid() -> str:
    out = subprocess.run(["pgrep", "-f", "%s/Contents/MacOS/" % APP],
                         stdout=subprocess.PIPE, universal_newlines=True).stdout
    return out.split()[0] if out.split() else ""


def _running() -> bool:
    return bool(_pid())


def _close() -> None:
    subprocess.run(["pkill", "-f", "%s/Contents/MacOS/" % APP], check=False)


def _build(log=print) -> bool:
    """The window app, built on this Mac once per version of viewer.js."""
    src = VIEWER.read_text(encoding="utf-8").replace("__PAGE__", json.dumps(str(PAGE)))
    sha = hashlib.sha1(src.encode("utf-8")).hexdigest()[:10]
    if (STAMP.exists() and STAMP.read_text(encoding="utf-8") == sha
            and (APP / "Contents" / "MacOS").is_dir()):
        return True
    _close()
    shutil.rmtree(APP, ignore_errors=True)
    script = FOLDER / "viewer.js"
    script.write_text(src, encoding="utf-8")
    done = subprocess.run(["osacompile", "-l", "JavaScript", "-s", "-o", str(APP), str(script)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          universal_newlines=True)
    if done.returncode:
        log("sales screen: could not build (%s)" % done.stderr.strip()[:160])
        return False
    STAMP.write_text(sha, encoding="utf-8")
    return True
