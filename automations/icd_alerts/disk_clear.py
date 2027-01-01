"""Clear LUCY'S OWN leftovers off an office computer. Nothing else, ever.

Eveliz's iMac, 2027-01-01: 0.3 GB free of 228. Lucy's part was thousands of old
update copies and a browser profile set aside after it got stuck. Both are
copies nothing reads again. Megan's yes was for these two things only.

    python -m automations.icd_onboarding.arm eveliz --disk-clear         # list
    python -m automations.icd_onboarding.arm eveliz --disk-clear --live  # clear

WHAT CAN GO, by exact name, in the two places Lucy writes them:
    <temp>/lucy-backup-XXXXXXXX, <temp>/lucy-update-XXXXXXXX   (selfupdate.py)
    <Lucy's folder>/chrome-profile.stuck       (saraplus.rotate_profile's keepsake)
Anything touched in the last day stays (an update may be running), and so does
a link, a plain file, or anything owned by somebody else.
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.icd_alerts import config as C
from automations.icd_alerts.disk_look import GB, size_bytes

UPDATE_COPY = re.compile(r"lucy-(?:backup|update)-[a-z0-9_]{8}")
STUCK_PROFILE = "chrome-profile.stuck"
DAY_S = 24 * 3600
BUDGET_S = 90


def _ours_and_old(p: Path, now: float) -> bool:
    try:
        st = p.lstat()
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode):         # a link is not a directory here
        return False
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        return False
    return now - max(st.st_mtime, st.st_ctime) > DAY_S


def leftovers(tmp: Optional[Path] = None, app: Optional[Path] = None,
              now: Optional[float] = None) -> List[Tuple[str, List[Path]]]:
    now = time.time() if now is None else now
    tmp, app = Path(tmp or tempfile.gettempdir()), Path(app or C.APP_DIR)
    try:
        names = sorted(n for n in os.listdir(str(tmp)) if UPDATE_COPY.fullmatch(n))
    except OSError:
        names = []
    return [("old update copies",
             [tmp / n for n in names if _ours_and_old(tmp / n, now)]),
            ("set-aside browser folder",
             [p for p in [app / STUCK_PROFILE] if _ours_and_old(p, now)])]


def run(live: bool = False, log=print, **where) -> Dict:
    home = str(Path.home())
    res = {"live": bool(live), "cleared": [], "left": 0,
           "free_before_gb": round(shutil.disk_usage(home).free / GB, 2)}
    end = time.time() + BUDGET_S
    for name, folders in leftovers(**where):
        size, gone = size_bytes(folders, 20), 0
        for p in folders if live else []:
            if time.time() > end:
                break
            shutil.rmtree(str(p), ignore_errors=True)
            gone += not p.exists()
        if live:
            res["left"] += len(folders) - gone
        res["cleared"].append([name, gone if live else len(folders),
                               None if size is None else round(size / GB, 2)])
    res["free_after_gb"] = round(shutil.disk_usage(home).free / GB, 2)
    log("disk clear: %s" % " | ".join(lines(res)))
    return res


def lines(res: Dict) -> List[str]:
    verb = "cleared" if res["live"] else "would clear"
    out = ["%s %d %s (%s)" % (verb, n, name, "size not read" if gb is None
                              else "%.2f GB" % gb)
           for name, n, gb in res["cleared"]]
    if res["left"]:
        out.append("%d would not go or ran out of time; ask again" % res["left"])
    out.append("%.2f GB free%s" % (
        res["free_after_gb"],
        ", was %.2f" % res["free_before_gb"] if res["live"] else ""))
    return out
