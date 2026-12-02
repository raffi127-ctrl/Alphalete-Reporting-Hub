"""Keep the Lucy Optix folder Chrome reads on the release this computer runs.

THE GAP (Megan 2026-12-02). Lucy told Nico "your computer picks up the release
by itself, then click reload and it shows 1.0.3". It could not have: Chrome
loads the extension from ~/Documents/Lucy Optix, which dist/setup.py copied
ONCE at install, and self-update replaces files under the agent's own folder
only. So every extension change since install day reached the office's disk
beside the agent and never reached the folder Chrome actually reads -- the
reload would have shown the install-day version, forever.

SO EVERY SWEEP: if that folder holds Lucy Optix and its version differs from
the copy this release shipped, the shipped files are copied over it.

  * config.json is NEVER touched. It holds this office's code and Lucy key,
    written at install; the shipped folder has none, and nothing is deleted.
  * Only a folder whose manifest says Lucy Optix. A Documents folder of that
    name holding anything else is left alone.
  * MANIFEST LAST. Every other file goes in first, so a copy cut off half way
    still reads as the old version and the next sweep finishes it.
  * The usual sweep costs two small file reads and changes nothing.
  * It NEVER raises: a sweep must not be lost to this.

Chrome keeps running the code it loaded until the extension is reloaded --
an unpacked extension does not reload itself. This puts the right files under
that one click; it does not replace it.

Opens nothing on the office's screen (CLAUDE.md, Lucy ECO in the background).
Python 3.9 on some offices' machines -- no runtime `X | Y`.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

SRC = Path(__file__).resolve().parent / "optix_extension"
NAME = "Lucy Optix"
KEEP = "config.json"


def dest_dir() -> Path:
    """Where dist/setup.py.install_optix_extension puts it. Same expression,
    so the two cannot disagree about which folder Chrome was pointed at."""
    return Path.home() / "Documents" / NAME


def _manifest(folder: Path) -> Optional[Dict]:
    try:
        got = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def _shipped(src: Path) -> List[Tuple[Path, bytes]]:
    """Every shipped file as (path inside the folder, bytes), manifest LAST.
    All read before anything is written, so a source that cannot be read
    leaves the office's folder exactly as it was."""
    files = sorted(p for p in src.rglob("*")
                   if p.is_file() and p.name != KEEP
                   and "__pycache__" not in p.parts)
    got = [(p.relative_to(src), p.read_bytes()) for p in files]
    got.sort(key=lambda t: str(t[0]) == "manifest.json")
    return got


def ensure(log=print, src: Optional[Path] = None,
           dest: Optional[Path] = None) -> str:
    """Bring the folder up to the shipped version. Returns what happened:
    'updated', 'current', 'absent' (no Lucy Optix folder here -- not a
    Verizon office), 'not-ours', 'no-source' or 'failed'. Never raises."""
    try:
        src = src or SRC
        dest = dest or dest_dir()
        have = _manifest(dest)
        if have is None:
            return "absent"
        if str(have.get("name") or "").strip() != NAME:
            return "not-ours"
        ship = _manifest(src)
        if ship is None:
            return "no-source"
        old = str(have.get("version") or "")
        new = str(ship.get("version") or "")
        if old == new:
            return "current"
        for rel, data in _shipped(src):
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(data)
        log("Lucy Optix folder: %s -> %s (reload the extension in Chrome to "
            "run it)" % (old or "?", new))
        return "updated"
    except Exception as e:  # noqa: BLE001 — never lose a sweep to this
        log("Lucy Optix folder refresh skipped: %s" % type(e).__name__)
        return "failed"


if __name__ == "__main__":
    print(ensure())
