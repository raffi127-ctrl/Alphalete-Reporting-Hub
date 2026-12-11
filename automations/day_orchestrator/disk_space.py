"""Where a Lucy's disk went -- read-only.

WHY (2026-12-11): Lucy 4 froze from 02:27 to 09:42 and skipped its whole 4am
batch because its disk was FULL -- mini_control.err.log filled with
"OSError: [Errno 28] No space left on device", and the orchestrator could not
even open today's log. The day before, `machine_info` had read "1 GB free of
228 GB" and nothing noticed. Every Lucy was losing 1.5-4 GB a day (11/12 ->
12/11), and no remote command could say WHERE it went: `machine_info` and
`diag` only give the free total.

`lucy disk_report` answers that. It scans this box's home, its temp folders and
its swap with `du`, writes every folder of 1 GB or more to the control
workbook's 'disk (<Lucy>)' tab, and puts the few biggest spots in the Result
cell. It deletes nothing.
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


def roots() -> List[Path]:
    """Every place a Lucy's own files can pile up. `du -x` keeps each scan on
    its own volume, so the system volume is never walked."""
    out = [Path.home(), Path("/private/tmp"), Path("/private/var/vm")]
    tmp = os.environ.get("TMPDIR") or ""
    if tmp:
        # /var/folders/xx/<id>/T -- its parent also holds C (caches) and X.
        out.append(Path(tmp).resolve().parent)
    return out


def parse_du(text: str) -> Dict[str, int]:
    """`du -k` output -> {path: bytes}. Lines du could not read are skipped."""
    sizes: Dict[str, int] = {}
    for line in text.splitlines():
        kb, _, path = line.partition("\t")
        kb = kb.strip()
        if kb.isdigit() and path:
            sizes[path.rstrip("/") or "/"] = int(kb) * 1024
    return sizes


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


def scan(root: Path, timeout_s: int = 900) -> Dict[str, int]:
    """Every folder under `root` with its size. Unreadable corners (other
    users' temp folders, privacy-protected app data) are skipped, not fatal."""
    if not root.exists():
        return {}
    try:
        proc = subprocess.run(["du", "-k", "-x", str(root)],
                              capture_output=True, text=True,
                              timeout=timeout_s, errors="replace")
    except subprocess.TimeoutExpired as e:
        partial = e.stdout or ""
        if isinstance(partial, bytes):
            partial = partial.decode("utf-8", "replace")
        return parse_du(partial)
    return parse_du(proc.stdout)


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
    for r in roots():
        sizes.update(scan(r))
    spots = hot_spots(sizes)
    held = [(c, n) for c, n in deleted_but_open() if n >= MIN_LIST_BYTES]

    rows = [["Folder", "GB", "Hot spot?"]]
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
    return rows, summary
