"""What is filling this office computer's disk? Sizes only, deletes nothing.

Eveliz's iMac ran out of space on 2026-12-31 and every read after it died with
"No space left on device"; nothing on our side could say what filled it.

    python -m automations.icd_alerts.disk_look          # on the computer
    python -m automations.icd_onboarding.arm eveliz --disk    # from here

ONLY PLACES THAT NEVER MAKE THE MAC ASK. Looking inside Desktop, Documents,
Downloads, Photos, Messages, iCloud or another app's container can put a
"would like to access" box on the owner's screen (Lucy ECO opens nothing they
can see). So those are never touched: whatever is used and not listed here is
reported as one number, "everything else", which is mostly the owner's own
files. Folder sizes only, never a file name.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.icd_alerts import config as C

GB = 1024.0 ** 3
BUDGET_S = 90             # the whole look; what is left over says so
EACH_S = 25
CLONES = "Chrome copies left by restarts"
# These share their disk space with Chrome itself, so adding up their files
# says 60 GB for what is under one. Lucy 2's 1,616 came to 6.3 GB when removed.
CLONE_BYTES = 4 * 1024 ** 2
NEVER = ("Desktop", "Documents", "Downloads", "Pictures", "Movies", "Music",
         "Containers", "Messages", "Mail", "Mobile Documents", "Photos")


def places(home: Optional[Path] = None, tmp: Optional[Path] = None
           ) -> List[Tuple[str, List[Path]]]:
    """[(plain name, folders)]. Lucy's own first, then the Mac's."""
    home = home or Path.home()
    tmp = Path(tmp or tempfile.gettempdir()).resolve()
    out = [("Lucy: %s" % p.name, [p]) for p in _dirs(C.APP_DIR)]
    out += [
        ("Lucy: program files", [home / ".lucy-reports"]),
        ("Lucy: old update copies", _glob(tmp, "lucy-*")),
        ("Lucy: browser leftovers", _glob(tmp, "playwright*")
         + _glob(tmp, "patchright*")),
        (CLONES, [c for d in _glob(tmp.parent / "X", "*code_sign_clone*")
                  for c in _dirs(d)]),
        ("Chrome (the owner's)",
         [home / "Library" / "Application Support" / "Google" / "Chrome"]),
        ("Chrome cache", [home / "Library" / "Caches" / "Google"]),
        ("Browser downloads for Lucy",
         [home / "Library" / "Caches" / "ms-playwright",
          home / "Library" / "Caches" / "ms-patchright"]),
        ("Apps", [Path("/Applications")]),
        ("Shared folder", [Path("/Users/Shared")]),
        ("macOS updates waiting", [Path("/Library/Updates")]),
        ("macOS memory files", [Path("/private/var/vm")]),
    ]
    return [(n, [p for p in ps if p.exists()]) for n, ps in out]


def _dirs(p: Path) -> List[Path]:
    try:
        return sorted(x for x in p.iterdir() if x.is_dir() and not x.is_symlink())
    except OSError:
        return []


def _glob(p: Path, pattern: str) -> List[Path]:
    try:
        return sorted(p.glob(pattern))
    except OSError:
        return []


def size_bytes(folders: List[Path], timeout: float = EACH_S) -> Optional[int]:
    """Disk really used, or None when it could not be added up in time."""
    if not folders:
        return 0
    total, end = 0, time.time() + timeout
    stack = [str(p) for p in folders]
    while stack:
        if time.time() > end:
            return None
        try:
            with os.scandir(stack.pop()) as it:
                for e in it:
                    try:
                        st = e.stat(follow_symlinks=False)
                        total += getattr(st, "st_blocks", 0) * 512 or st.st_size
                        if e.is_dir(follow_symlinks=False):
                            stack.append(e.path)
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def _snapshots() -> Optional[int]:
    if sys.platform != "darwin":
        return None
    try:
        out = subprocess.run(["/usr/bin/tmutil", "listlocalsnapshots", "/"],
                             capture_output=True, text=True, timeout=15).stdout
        return sum("com.apple" in ln for ln in out.splitlines())
    except Exception:  # noqa: BLE001
        return None


def look(log=print) -> Dict:
    import shutil
    disk = shutil.disk_usage(str(Path.home()))
    res = {"total_gb": round(disk.total / GB, 1), "free_gb": round(disk.free / GB, 2),
           "used_gb": round((disk.total - disk.free) / GB, 1),
           "snapshots": _snapshots(), "sizes": [], "not_finished": []}
    end, known = time.time() + BUDGET_S, 0
    for name, folders in places():
        left = end - time.time()
        if name == CLONES:
            n = len(folders) * CLONE_BYTES
        else:
            n = size_bytes(folders, min(EACH_S, left)) if left > 0 else None
        if n is None:
            res["not_finished"].append(name)
            continue
        known += n
        if n >= 50 * 1024 ** 2:
            res["sizes"].append([name, round(n / GB, 2), len(folders)])
    res["sizes"].sort(key=lambda r: -r[1])
    res["everything_else_gb"] = round(max(0, disk.total - disk.free - known) / GB, 1)
    return res


def lines(res: Dict) -> List[str]:
    out = ["%.1f GB free of %.0f GB" % (res["free_gb"], res["total_gb"])]
    out += ["%8.2f GB  %s%s" % (gb, name, " (%d of them)" % n if n > 1 else "")
            for name, gb, n in res["sizes"]]
    out.append("%8.1f GB  everything else: macOS and the owner's own files "
               "(not looked at)" % res["everything_else_gb"])
    if res.get("snapshots"):
        out.append("%d Time Machine snapshot(s) on this disk" % res["snapshots"])
    if res["not_finished"]:
        out.append("ran out of time on: %s" % ", ".join(res["not_finished"]))
    return out


if __name__ == "__main__":
    print("\n".join(lines(look())))
