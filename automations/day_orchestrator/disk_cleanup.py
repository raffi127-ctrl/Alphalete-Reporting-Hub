"""Give a Lucy its disk back: Chrome's left-behind self-copies, old daily
report files, and the browser profiles' web caches.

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

OLD REPORT FILES (Megan, 2026-12-12: "keep cleaning them up as much as we
can"). output/ kept every day's downloads forever: the order-log export alone
is ~120 MB a day, and Lucy 2 held 18 GB of output, Lucy 4 7 GB. A file goes
only when ALL of these hold, so nothing a report still reads is touched:
  * a date older than OUTPUT_KEEP_DAYS is in its path (a past day's export,
    board or log -- every reader here takes the NEWEST of those),
  * it has not been written for OUTPUT_KEEP_DAYS either (a live ledger is),
  * it is a data/picture/log file (DATA_EXT; never code),
  * it sits in a report's folder: not loose in output/ itself (one-off
    deliverables), not in output/state, not in git, not in a browser profile.

BROWSER CACHES. Each saved login (automations/uploaded/.browser_profile and
friends) is a Chrome profile, and ~80% of one is Chrome's web cache, not the
login: Lucy 2 and Lucy 4 held ~18 GB of profiles each. A profile whose caches
pass CACHE_LIMIT_MB has them emptied -- Cache, Code Cache, GPU/shader caches.
Cookies, saved sessions and site storage (the actual sign-in) are never
touched, and a profile a Chrome has open is left alone (its command line, its
SingletonLock, or its .launchlock says so).

Run by `lucy disk_cleanup [--dry]`, and on its own once a day (and again
whenever free space is low) by stall_watch.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import stat
import subprocess
import time
from pathlib import Path
from typing import Iterable, List, Optional, Set, Tuple

try:
    import fcntl as _fcntl
except ImportError:            # Windows: no .launchlock to honour
    _fcntl = None

REPO_ROOT = Path(__file__).resolve().parents[2]

#: A copy this young may belong to a Chrome that is still starting.
KEEP_YOUNG_MIN = 60
#: A running Chrome's own copy is made within seconds of it starting.
MATCH_WINDOW_S = 300
#: A dated report file is kept this many days (by its date AND its last write).
OUTPUT_KEEP_DAYS = 30
#: Only these kinds of file in output/ are ever removed -- never code.
DATA_EXT = frozenset((
    ".csv", ".tsv", ".xlsx", ".xls", ".json", ".txt", ".log", ".html", ".htm",
    ".xml", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".pdf", ".mp4",
    ".mov", ".m4a", ".mp3", ".wav", ".zip", ".part"))
#: output/<these> are never swept: what every report remembers between runs.
OUTPUT_NEVER = frozenset(("state",))
#: A profile's web caches are emptied once they pass this. Small enough that 20
#: profiles stay a few GB, big enough that pages still load warm most days.
CACHE_LIMIT_MB = 250
#: Under this much free space every cache past CACHE_LOW_MB goes, not just big ones.
LOW_GB = 20
CACHE_LOW_MB = 25
#: The web-cache folders of a Chrome profile. Nothing here holds a sign-in:
#: Cookies, Login Data, Local Storage, IndexedDB and Sessions stay.
PROFILE_CACHES = ("Cache", "Code Cache", "GPUCache", "DawnCache",
                  "DawnWebGPUCache", "DawnGraphiteCache",
                  os.path.join("Service Worker", "CacheStorage"),
                  os.path.join("Service Worker", "ScriptCache"))
ROOT_CACHES = ("GrShaderCache", "GraphiteDawnCache", "ShaderCache",
               "GPUPersistentCache", "component_crx_cache")
#: Folders never searched for profiles (big, and never hold one of ours).
_SKIP_WALK = frozenset((".git", ".venv", "venv", "node_modules", "__pycache__",
                        ".claude", "worktrees"))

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


# --- old report files ---------------------------------------------------------
_DATE = re.compile(r"(?<!\d)(20\d\d)[-_]?(0[1-9]|1[0-2])[-_]?(0[1-9]|[12]\d|3[01])(?!\d)")


def path_date(rel: str) -> Optional[dt.date]:
    """The LATEST real date written anywhere in `rel` (a range's end date)."""
    best = None
    for y, m, d in _DATE.findall(rel):
        try:
            day = dt.date(int(y), int(m), int(d))
        except ValueError:
            continue
        if best is None or day > best:
            best = day
    return best


def is_profile(p: Path) -> bool:
    """A Chrome user-data folder (what --user-data-dir points at)."""
    return (p / "Local State").is_file()


def _git_tracked(repo: Path, sub: str) -> Optional[Set[str]]:
    """Repo-relative paths git tracks under `sub`; None when git can't say."""
    try:
        r = subprocess.run(["git", "-C", str(repo), "ls-files", "-z", "--", sub],
                           capture_output=True, timeout=60)
    except Exception:  # noqa: BLE001
        return None
    if r.returncode != 0:
        return None
    return {x for x in r.stdout.decode("utf-8", "replace").split("\0") if x}


def old_outputs(repo: Path, today: dt.date, now: float,
                tracked: Set[str]) -> List[Tuple[Path, int]]:
    """(file, bytes) for every output/ file past its keep date. See the module
    doc for the four rules; each one is checked here."""
    root = repo / "output"
    cut_day = today - dt.timedelta(days=OUTPUT_KEEP_DAYS)
    cut_t = now - OUTPUT_KEEP_DAYS * 86400
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        d = Path(dirpath)
        dirnames[:] = [n for n in dirnames
                       if not n.startswith(".")
                       and not (d == root and n in OUTPUT_NEVER)
                       and "profile" not in n.lower()
                       and not is_profile(d / n)]
        if d == root:
            continue           # output/'s own top level: one-off deliverables
        for f in filenames:
            p = d / f
            if f.startswith(".") or p.suffix.lower() not in DATA_EXT:
                continue
            rel = p.relative_to(root).as_posix()
            day = path_date(rel)
            if day is None or day >= cut_day:
                continue
            if p.relative_to(repo).as_posix() in tracked:
                continue
            try:
                st = p.lstat()
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_mtime >= cut_t:
                continue
            out.append((p, st.st_size))
    return out


def sweep_old_outputs(dry_run: bool = False, repo: Path = REPO_ROOT,
                      today: Optional[dt.date] = None,
                      now: Optional[float] = None) -> Tuple[int, int]:
    """Remove old dated report files. (files removed, their bytes)."""
    tracked = _git_tracked(repo, "output")
    if tracked is None:
        return 0, 0          # can't tell what git keeps: touch nothing
    files = old_outputs(repo, today or dt.date.today(), now or time.time(),
                        tracked)
    n = size = 0
    emptied = set()
    for p, b in files:
        if not dry_run:
            try:
                p.unlink()
            except OSError:
                continue
            emptied.add(p.parent)
        n += 1
        size += b
    root = (repo / "output").resolve()
    for d in sorted(emptied, key=lambda x: len(x.parts), reverse=True):
        while d.resolve() != root and root in d.resolve().parents:
            try:
                d.rmdir()          # only succeeds when nothing is left in it
            except OSError:
                break
            d = d.parent
    return n, size


# --- browser profile caches -----------------------------------------------------
def find_profiles(repo: Path = REPO_ROOT, depth: int = 5) -> List[Path]:
    """Every Chrome user-data folder in the repo (saved logins live in
    automations/uploaded/.browser_profile*, blueink_docs, output/...)."""
    found = []

    def walk(d: Path, left: int) -> None:
        try:
            kids = [k for k in d.iterdir()
                    if k.is_dir() and not k.is_symlink()]
        except OSError:
            return
        for k in kids:
            if k.name in _SKIP_WALK:
                continue
            if is_profile(k):
                found.append(k)
            elif left > 0:
                walk(k, left - 1)

    walk(repo, depth)
    return sorted(found)


def cache_dirs(profile: Path) -> List[Path]:
    """The web-cache folders that exist in `profile` and its sub-profiles."""
    out = [profile / n for n in ROOT_CACHES]
    try:
        subs = [k for k in profile.iterdir()
                if k.is_dir() and (k / "Preferences").is_file()]
    except OSError:
        subs = []
    for sub in subs:
        out += [sub / n for n in PROFILE_CACHES]
    return [p for p in out if p.is_dir() and not p.is_symlink()]


def _tree_bytes(p: Path) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(p):
        for f in files:
            try:
                total += os.lstat(os.path.join(dirpath, f)).st_size
            except OSError:
                pass
    return total


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def profile_in_use(profile: Path, ps_text: str) -> bool:
    """True when a Chrome has `profile` open: a running command names it, or
    Chrome's own SingletonLock points at a live process."""
    for name in {str(profile), str(profile.resolve())}:
        if name in ps_text:
            return True
    try:
        target = os.readlink(str(profile / "SingletonLock"))
    except OSError:
        return False
    m = re.search(r"-(\d+)$", target)
    return bool(m) and _pid_alive(int(m.group(1)))


def _hold_launchlock(profile: Path):
    """Take the profile's .launchlock (tableau_patchright's) so no run launches
    on it mid-clean. Returns (got_it, fd_to_release)."""
    lock = profile.parent / (profile.name + ".launchlock")
    if _fcntl is None or not lock.exists():
        return True, None
    try:
        fd = os.open(str(lock), os.O_RDWR)
    except OSError:
        return False, None
    try:
        _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return False, None
    return True, fd


def _release(fd) -> None:
    if fd is None:
        return
    try:
        _fcntl.flock(fd, _fcntl.LOCK_UN)
    except Exception:  # noqa: BLE001
        pass
    try:
        os.close(fd)
    except OSError:
        pass


def sweep_profile_caches(dry_run: bool = False, low: bool = False,
                         repo: Path = REPO_ROOT) -> Tuple[int, int, int]:
    """Empty the web caches of every idle profile whose caches are big.
    (profiles emptied, profiles left alone because in use, bytes)."""
    ps_text = _ps()
    if not ps_text:
        return 0, 0, 0          # can't tell what's open: touch nothing
    limit = (CACHE_LOW_MB if low else CACHE_LIMIT_MB) * 2 ** 20
    done = busy = size = 0
    for prof in find_profiles(repo):
        dirs = cache_dirs(prof)
        b = sum(_tree_bytes(d) for d in dirs)
        if b < limit:
            continue
        if profile_in_use(prof, ps_text):
            busy += 1
            continue
        got, fd = _hold_launchlock(prof)
        if not got:
            busy += 1
            continue
        try:
            if profile_in_use(prof, _ps() or ps_text):   # launched meanwhile
                busy += 1
                continue
            if not dry_run:
                for d in dirs:
                    shutil.rmtree(d, ignore_errors=True)
            done += 1
            size += b
        finally:
            _release(fd)
    return done, busy, size


def run(dry_run: bool = False) -> str:
    """One line for a queue Result cell or a log."""
    free0 = free_bytes()
    low = free0 < LOW_GB * 2 ** 30
    verb = "would remove" if dry_run else "removed"
    parts = []
    removed, kept, _ = sweep_chrome_copies(dry_run=dry_run)
    parts.append(f"{verb} {removed} leftover Chrome cop"
                 f"{'y' if removed == 1 else 'ies'} (kept {kept} in use or just made)")
    for label, step in (("report files", lambda: sweep_old_outputs(dry_run)),
                        ("browser caches",
                         lambda: sweep_profile_caches(dry_run, low=low))):
        try:
            got = step()
        except Exception as e:  # noqa: BLE001 -- one step must not sink the rest
            parts.append(f"{label}: skipped ({type(e).__name__})")
            continue
        if label == "report files":
            n, b = got
            parts.append(f"{verb} {n} report file{'' if n == 1 else 's'} over "
                         f"{OUTPUT_KEEP_DAYS} days old ({b / 2**30:.1f} GB)")
        else:
            n, busy, b = got
            parts.append(f"{'would empty' if dry_run else 'emptied'} {n} browser "
                         f"cache{'' if n == 1 else 's'} ({b / 2**30:.1f} GB"
                         + (f"; {busy} open, left alone" if busy else "") + ")")
    free1 = free0 if dry_run else free_bytes()
    if not dry_run:
        parts.append(f"freed {max(free1 - free0, 0) / 2**30:.1f} GB")
    parts.append(f"disk now {free1 / 2**30:.0f} GB free")
    return " · ".join(parts)
