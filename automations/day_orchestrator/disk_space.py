"""Where a Lucy's disk went -- read-only.

WHY (2026-12-11): Lucy 4 froze from 02:27 to 09:42 and skipped its whole 4am
batch because its disk was FULL -- mini_control.err.log filled with
"OSError: [Errno 28] No space left on device", and the orchestrator could not
even open today's log. The day before, `machine_info` had read "1 GB free of
228 GB" and nothing noticed. Every Lucy was losing 1.5-4 GB a day (11/12 ->
12/11), and no remote command could say WHERE it went: `machine_info` and
`diag` only give the free total.

`lucy disk_report` answers that. It walks this box's whole data volume with
`du`, writes every folder of 1 GB or more to the control workbook's
'disk (<Lucy>)' tab, and puts the few biggest spots in the Result cell. It also
lists each macOS volume's share (system, VM, data), any Time Machine local
snapshots, and the folders it was not allowed to read -- so space it can't
see is named, not silently missing. It deletes nothing.

The first version walked only home + temp + swap: on Lucy 4 that found 29 GB
of a 189 GB disk (2026-12-11), which is why it now walks the whole volume.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Tuple

GB = 1024 ** 3

#: Folders smaller than this are left out of the tab.
MIN_LIST_BYTES = 1 * GB


#: macOS keeps everything writable (every user, /Applications, /Library,
#: /private/var, /opt) on this one volume; the system volume is sealed.
DATA_VOLUME = Path("/System/Volumes/Data")


def roots() -> List[Path]:
    """What to walk. The whole data volume where macOS has one; otherwise home,
    temp and swap. `du -x` keeps each walk on its own volume."""
    if DATA_VOLUME.is_dir():
        return [DATA_VOLUME]
    out = [Path.home(), Path("/private/tmp"), Path("/private/var/vm")]
    tmp = os.environ.get("TMPDIR") or ""
    if tmp:
        # /var/folders/xx/<id>/T -- its parent also holds C (caches) and X.
        out.append(Path(tmp).resolve().parent)
    return out


def _plain(path: str) -> str:
    """/System/Volumes/Data/Users/x -> /Users/x: the path everyone knows."""
    base = str(DATA_VOLUME)
    if path == base:
        return "/"
    return path[len(base):] if path.startswith(base + "/") else path


def parse_du(text: str) -> Dict[str, int]:
    """`du -k` output -> {path: bytes}. Lines du could not read are skipped."""
    sizes: Dict[str, int] = {}
    for line in text.splitlines():
        kb, _, path = line.partition("\t")
        kb = kb.strip()
        if kb.isdigit() and path:
            sizes[_plain(path.rstrip("/") or "/")] = int(kb) * 1024
    return sizes


def parse_unreadable(err: str) -> List[str]:
    """du's 'Permission denied' / 'Operation not permitted' lines -> the
    outermost folders it could not read (a denied folder's children are
    implied, so they are not listed again)."""
    bad = set()
    for line in err.splitlines():
        if line.startswith("du: ") and ("not permitted" in line
                                        or "Permission denied" in line):
            bad.add(_plain(line[4:].rsplit(": ", 1)[0].rstrip("/")))
    top = [p for p in bad
           if not any(p.startswith(q + "/") for q in bad if q != p)]
    return sorted(top)


def volumes() -> List[Tuple[str, int]]:
    """Each mounted macOS volume and what it uses, from `df -k`: '/' is the
    sealed system, /System/Volumes/Data everything else (snapshots included),
    VM the swap, Preboot/Recovery the OS's own."""
    try:
        out = subprocess.run(["df", "-k"], capture_output=True, text=True,
                             timeout=30).stdout
    except Exception:  # noqa: BLE001
        return []
    vols = []
    for line in out.splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 9 and cols[2].isdigit() and (
                cols[-1] == "/" or cols[-1].startswith("/System/Volumes/")
                or cols[-1] == "/Volumes/Recovery"):
            vols.append((cols[-1], int(cols[2]) * 1024))
    return [(m, n) for m, n in vols if n >= GB]


def local_snapshots() -> int:
    """How many Time Machine local snapshots hold old data on the data
    volume. They can keep deleted files' space for up to a day."""
    try:
        out = subprocess.run(["tmutil", "listlocalsnapshots", "/"],
                             capture_output=True, text=True, timeout=30).stdout
    except Exception:  # noqa: BLE001
        return 0
    return sum(1 for ln in out.splitlines() if "com.apple" in ln)


def hot_spots(sizes: Dict[str, int], min_bytes: int = 2 * GB,
              limit: int = 8) -> List[Tuple[str, int]]:
    """The folders where the space actually SITS, biggest first.

    A big folder is only a hot spot if its big sub-folders don't explain it:
    "~/Library 150 GB" is not useful when "~/Library/Caches/x 140 GB" is in the
    list. So a folder counts when its own sub-folders of `min_bytes` or more add
    up to less than 70% of it -- the bulk is its own files or many small ones.
    """
    kids: Dict[str, int] = {}
    for path, size in sizes.items():
        if size < min_bytes:
            continue
        parent = os.path.dirname(path)
        if parent != path and parent in sizes:
            kids[parent] = kids.get(parent, 0) + size
    spots = [(p, s) for p, s in sizes.items()
             if s >= min_bytes and kids.get(p, 0) < 0.7 * s]
    spots.sort(key=lambda ps: -ps[1])
    return spots[:limit]


def scan(root: Path, timeout_s: int = 1200) -> Tuple[Dict[str, int], List[str]]:
    """({folder: bytes} under `root`, [folders du was not allowed to read]).
    Unreadable corners (other users, privacy-protected app data) are listed,
    not fatal. A walk that runs out of time keeps what it had."""
    if not root.exists():
        return {}, []
    try:
        proc = subprocess.run(["du", "-k", "-x", str(root)],
                              capture_output=True, text=True,
                              timeout=timeout_s, errors="replace")
        out, err = proc.stdout, proc.stderr
    except subprocess.TimeoutExpired as e:
        def _txt(b):
            b = b or ""
            return b.decode("utf-8", "replace") if isinstance(b, bytes) else b
        out, err = _txt(e.stdout), _txt(e.stderr) + "\ndu: (timed out)"
    return parse_du(out), parse_unreadable(err)


def deleted_but_open() -> List[Tuple[str, int]]:
    """Files deleted while a process still holds them open: the disk only gets
    the space back when that process ends. {command: bytes}, biggest first."""
    try:
        out = subprocess.run(["lsof", "-nP", "+L1"], capture_output=True,
                             text=True, timeout=60, errors="replace").stdout
    except Exception:  # noqa: BLE001 -- no lsof / timed out: just say nothing
        return []
    held: Dict[str, int] = {}
    for line in out.splitlines()[1:]:
        cols = line.split()
        if len(cols) >= 7 and cols[6].isdigit():
            held[cols[0]] = held.get(cols[0], 0) + int(cols[6])
    return sorted(held.items(), key=lambda kv: -kv[1])


def short(path: str) -> str:
    home = str(Path.home())
    return "~" + path[len(home):] if path.startswith(home) else path


def gb(n: int) -> str:
    return f"{n / GB:.1f} GB" if n < 10 * GB else f"{n / GB:.0f} GB"


def report() -> Tuple[List[List[str]], str]:
    """(rows for the tab, one-paragraph summary for the Result cell)."""
    usage = shutil.disk_usage(str(Path.home()))
    sizes: Dict[str, int] = {}
    unreadable: List[str] = []
    for r in roots():
        found, denied = scan(r)
        sizes.update(found)
        unreadable += denied
    spots = hot_spots(sizes)
    vols = volumes()
    snaps = local_snapshots()
    held = [(c, n) for c, n in deleted_but_open() if n >= MIN_LIST_BYTES]

    rows = [["Volume / folder", "GB", "Hot spot?"]]
    for mount, n in vols:
        rows.append([f"(volume) {mount}", f"{n / GB:.1f}", ""])
    rows.append([f"(Time Machine local snapshots: {snaps})", "", ""])
    for path in unreadable[:40]:
        rows.append([f"(not allowed to read) {short(path)}", "?", ""])
    hot = {p for p, _ in spots}
    for path in sorted(p for p, s in sizes.items() if s >= MIN_LIST_BYTES):
        rows.append([short(path), f"{sizes[path] / GB:.1f}",
                     "YES" if path in hot else ""])
    for cmd, n in held:
        rows.append([f"(deleted, still held open by {cmd})", f"{n / GB:.1f}", "YES"])

    summary = (f"disk {gb(usage.free)} free of {gb(usage.total)} "
               f"({gb(usage.used)} used) · biggest: "
               + ", ".join(f"{short(p)} {gb(s)}" for p, s in spots[:6]))
    if held:
        summary += " · held open after delete: " + ", ".join(
            f"{c} {gb(n)}" for c, n in held[:3])
    data = dict(vols).get(str(DATA_VOLUME))
    seen = sizes.get("/")
    if data and seen is not None:
        summary += f" · data volume {gb(data)}, {gb(seen)} of it readable"
    if snaps:
        summary += f" · {snaps} local snapshot(s)"
    if unreadable:
        summary += f" · {len(unreadable)} folder(s) not readable (see tab)"
    return rows, summary
