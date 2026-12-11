"""Give a Lucy its disk back: Chrome's left-behind self-copies.

WHY (2026-12-11): Lucy 4's disk filled overnight and it skipped its whole 4am
batch. `lucy disk_report` found the main leak on every Lucy in macOS's
code-signing temp folder:

    /private/var/folders/<..>/X/com.google.Chrome.code_sign_clone/
        code_sign_clone.XXXXXX/            <- one per Chrome launch

Chrome copies its own app there each time it starts and removes the copy when
it closes normally. Our reports launch Chrome dozens of times a day and often
end it with a kill (a timeout, kill_report, a crash), so the copy stays. The
copies share disk with Chrome itself until Chrome updates; after that each
stale one pins a full old Chrome (~1.5 GB). Lucy 2 held copies totalling
2,330 GB on paper. A reboot clears that folder -- which is why Lucy 4 came back
from its 09:42 restart with 38 GB free.

This removes every copy no running Chrome could be using: a copy is kept when
it is under KEEP_YOUNG_MIN old, or was made within MATCH_WINDOW_S of a running
Chrome's start (that Chrome's own copy). Everything else is a leftover.

Run by `lucy disk_cleanup [--dry]`, and on its own once a day (and again
whenever free space is low) by stall_watch.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

#: A copy this young may belong to a Chrome that is still starting.
KEEP_YOUNG_MIN = 60
#: A running Chrome's own copy is made within seconds of it starting.
MATCH_WINDOW_S = 300

_MAIN_CHROME = re.compile(r"/Contents/MacOS/(Google Chrome|Chromium|"
                          r"Google Chrome for Testing)(\s|$)")


def user_temp_dir() -> str:
    """This user's macOS temp folder (/var/folders/xx/<id>/T). Asked of macOS
    itself: a LaunchAgent -- every Lucy queue lane -- gets no TMPDIR, and the
    first version, reading TMPDIR, found nothing on any Lucy (2026-12-11)."""
    try:
        out = subprocess.run(["getconf", "DARWIN_USER_TEMP_DIR"],
                             capture_output=True, text=True,
                             timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001 -- not a Mac, or no getconf
        out = ""
    return out or os.environ.get("TMPDIR") or ""


def clone_roots() -> List[Path]:
    """This user's code-signing temp folders for every Chrome flavour."""
    tmp = user_temp_dir()
    if not tmp:
        return []
    x = Path(tmp).resolve().parent / "X"
    try:
        return sorted(p for p in x.iterdir()
                      if p.is_dir() and p.name.endswith("code_sign_clone"))
    except OSError:
        return []


def _etime_s(s: str) -> Optional[int]:
    """ps etime '[[dd-]hh:]mm:ss' -> seconds."""
    m = re.fullmatch(r"(?:(\d+)-)?(?:(\d+):)?(\d+):(\d+)", s.strip())
    if not m:
        return None
    d, h, mi, se = (int(x) if x else 0 for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + se


def chrome_starts(ps_text: str, now: float) -> List[float]:
    """Start times (epoch) of every running MAIN Chrome process, from
    `ps -axo etime=,command=` output. Helpers are not counted."""
    starts = []
    for line in ps_text.splitlines():
        line = line.strip()
        if not line:
            continue
        etime, _, cmd = line.partition(" ")
        if "Helper" in cmd or not _MAIN_CHROME.search(cmd):
            continue
        secs = _etime_s(etime)
        if secs is not None:
            starts.append(now - secs)
    return starts


def _born(p: Path) -> float:
    st = p.stat()
    return getattr(st, "st_birthtime", st.st_mtime)


def leftovers(copies: Iterable[Tuple[Path, float]], starts: List[float],
              now: float) -> List[Path]:
    """The copies no running Chrome can be using."""
    out = []
    for path, born in copies:
        if now - born < KEEP_YOUNG_MIN * 60:
            continue
        if any(abs(born - s) <= MATCH_WINDOW_S for s in starts):
            continue
        out.append(path)
    return out


def _ps() -> str:
    try:
        return subprocess.run(["ps", "-axo", "etime=,command="],
                              capture_output=True, text=True,
                              timeout=30).stdout
    except Exception:  # noqa: BLE001
        return ""


def free_bytes() -> int:
    return shutil.disk_usage(str(Path.home())).free


def sweep_chrome_copies(dry_run: bool = False) -> Tuple[int, int, int]:
    """Remove leftover Chrome copies. (removed, kept, bytes freed). The bytes
    are the real gain on disk (free space after minus before): the copies'
    own sizes overstate it, since they share blocks with Chrome."""
    now = time.time()
    ps_text = _ps()
    if not ps_text:
        return 0, 0, 0          # can't tell what's running: touch nothing
    starts = chrome_starts(ps_text, now)
    copies = []
    for root in clone_roots():
        try:
            for p in root.iterdir():
                if p.is_dir() and p.name.startswith("code_sign_clone"):
                    copies.append((p, _born(p)))
        except OSError:
            continue
    gone = leftovers(copies, starts, now)
    before = free_bytes()
    removed = 0
    for p in gone:
        if dry_run:
            removed += 1
            continue
        shutil.rmtree(p, ignore_errors=True)
        if not p.exists():
            removed += 1
    freed = 0 if dry_run else max(free_bytes() - before, 0)
    return removed, len(copies) - len(gone), freed


def run(dry_run: bool = False) -> str:
    """One line for a queue Result cell or a log."""
    free0 = free_bytes()
    removed, kept, freed = sweep_chrome_copies(dry_run=dry_run)
    verb = "would remove" if dry_run else "removed"
    msg = (f"{verb} {removed} leftover Chrome cop{'y' if removed == 1 else 'ies'}"
           f" (kept {kept} in use or just made)")
    if not dry_run:
        msg += f" · freed {freed / 2**30:.1f} GB"
    msg += f" · disk now {(free0 + freed) / 2**30:.0f} GB free"
    return msg
