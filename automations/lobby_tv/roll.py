"""Puts a new after-hours roll on the lobby TV from anywhere (Megan 2026-12-31: clips get
approved when nobody is on the office Wi-Fi).

The Mac that made the clips puts them in a private Drive folder with their order. Lucy 6
copies them down, checks each one and leaves the new roll in output/lobby_tv/evening_next.
The player (run.py) changes over by itself once the roll isn't on the screen, so nothing is
pulled out from under the TV and nothing that just played comes round again.

    python -m automations.lobby_tv.roll --send order.json   the Mac with the clips
    python -m automations.lobby_tv.roll                     Lucy 6 (`lucy rerun lobby_tv_roll`)

The daytime videos go the same way, with --day on both ends (`lucy rerun lobby_tv_day`).
There each title is the file's whole name, since the day plays in name order, and a "link" is
a video Lucy 6 already has, so renaming or reordering them sends nothing.

order.json is a list, in playing order. Each one has a "title" and either "file" (a clip on
that Mac) or "link" (a daytime video by name, so the map and promotions stay this week's).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path
from typing import Dict, List, Optional

from automations.lobby_tv.run import HOME

TAG = {"key": "lobby_tv", "value": "roll"}      # finds the folder without its id in the code
FOLDER = "application/vnd.google-apps.folder"
ORDER, DAY = "order.json", "day.json"
API = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"


def _session():
    from automations.recruiting_report import fill
    return fill._client().http_client.session


def _ok(r):
    r.raise_for_status()
    return r


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for piece in iter(lambda: f.read(1 << 20), b""):
            h.update(piece)
    return h.hexdigest()


class Drive:
    """The one folder. The Hub's Google sign-in only sees files it made itself, which is all
    this needs."""

    def __init__(self, session=None):
        self.s = session or _session()

    def _list(self, q: str) -> List[dict]:
        return _ok(self.s.get(API, params={"q": q + " and trashed = false", "pageSize": 1000,
                                           "fields": "files(id,name)"}, timeout=60)).json()["files"]

    def folder(self, make: bool = False) -> Optional[str]:
        hits = self._list(f"mimeType = '{FOLDER}' and appProperties has "
                          f"{{ key='{TAG['key']}' and value='{TAG['value']}' }}")
        if hits or not make:
            return hits[0]["id"] if hits else None
        return _ok(self.s.post(API, params={"fields": "id"}, timeout=60, json={
            "name": "Lobby TV after-hours roll", "mimeType": FOLDER,
            "appProperties": {TAG["key"]: TAG["value"]}})).json()["id"]

    def files(self, folder: str) -> Dict[str, str]:
        return {f["name"]: f["id"] for f in self._list(f"'{folder}' in parents")}

    def put(self, folder: str, name: str, data: bytes, have: Optional[str] = None) -> None:
        if not have:
            have = _ok(self.s.post(API, params={"fields": "id"}, timeout=60,
                                   json={"name": name, "parents": [folder]})).json()["id"]
        _ok(self.s.patch(f"{UPLOAD}/{have}", params={"uploadType": "media"}, data=data, timeout=300))

    def get(self, file_id: str) -> bytes:
        return _ok(self.s.get(f"{API}/{file_id}", params={"alt": "media"}, timeout=300)).content


def send(order: Path, drive: Optional[Drive] = None, as_: str = ORDER) -> int:
    drive = drive or Drive()
    items, clips = json.loads(order.read_text(encoding="utf-8")), {}
    for it in items:
        if not it.get("link"):
            path = Path(it.pop("file"))
            it["md5"] = _md5(path)
            clips[it["md5"] + ".mp4"] = path
    titles = [it["title"] for it in items]
    if not items or len(set(titles)) != len(titles):
        raise SystemExit("the order is empty or has the same title twice; nothing sent")
    folder = drive.folder(make=True)
    there = drive.files(folder)
    for name, path in clips.items():
        if name not in there:
            drive.put(folder, name, path.read_bytes())
    drive.put(folder, as_, json.dumps(items).encode("utf-8"), there.get(as_))    # last: only now is it complete
    print(f"{len(items)} in the roll, {len([c for c in clips if c not in there])} new clips sent")
    return 0


def _clip(it: dict, drive: Drive, there: Dict[str, str], clips: Path) -> bool:
    """Has the clip in `clips`, whole. True if it had to come down."""
    src = clips / f"{it['md5']}.mp4"
    if src.is_file():
        return False
    if src.name not in there:
        raise SystemExit(f"{it['title']} isn't on Drive; nothing changed")
    clips.mkdir(parents=True, exist_ok=True)
    part = src.with_suffix(".part")
    part.write_bytes(drive.get(there[src.name]))
    if _md5(part) != it["md5"]:
        part.unlink()
        raise SystemExit(f"{it['title']} came down damaged; nothing changed")
    part.replace(src)
    return True


def fetch_day(drive: Optional[Drive] = None, home: Path = HOME) -> int:
    """The daytime folder, as day.json has it. The after-hours links follow a renamed video."""
    drive = drive or Drive()
    folder = drive.folder()
    there = drive.files(folder) if folder else {}
    if DAY not in there:
        print("no daytime videos waiting on Drive; nothing changed")
        return 1
    items = json.loads(drive.get(there[DAY]))
    videos, new, before = home / "videos", home / "videos_making", home / "videos_before"
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir()
    moved, came = {}, 0
    for it in items:
        name = f"{it['title']}.mp4"
        if it.get("link"):
            # Sent twice by accident: it already has its new name.
            old = next((n for n in (it["link"], name) if (videos / n).is_file()), None)
            if old is None:
                raise SystemExit(f"no daytime video called {it['link']}; nothing changed")
            os.link(videos / old, new / name)
            moved[old] = name
        else:
            came += _clip(it, drive, there, home / "clips")
            os.link(home / "clips" / f"{it['md5']}.mp4", new / name)
            moved[name] = name
    links = {p: Path(os.readlink(p)).name for p in (home / "evening").glob("*.mp4") if p.is_symlink()}
    gone = sorted({n for n in links.values() if (videos / n).is_file() and n not in moved})
    if gone:
        raise SystemExit(f"after hours still plays {', '.join(gone)}; nothing changed")
    shutil.rmtree(before, ignore_errors=True)
    videos.rename(before)
    new.rename(videos)
    for p, n in links.items():
        if moved.get(n, n) != n:
            p.unlink()
            p.symlink_to(Path("..") / "videos" / moved[n])
    print(f"{len(items)} daytime videos, {came} new: {', '.join(Path(n).stem for n in sorted(p.name for p in videos.iterdir()))}")
    return 0


def fetch(drive: Optional[Drive] = None, home: Path = HOME) -> int:
    drive = drive or Drive()
    folder = drive.folder()
    there = drive.files(folder) if folder else {}
    if ORDER not in there:
        print("no roll waiting on Drive; nothing changed")
        return 1
    items = json.loads(drive.get(there[ORDER]))
    clips, new = home / "clips", home / "evening_making"
    shutil.rmtree(new, ignore_errors=True)
    new.mkdir()
    came = 0
    for i, it in enumerate(items, 1):
        put = new / f"{i:02d} {it['title']}.mp4"
        if it.get("link"):
            if not (home / "videos" / it["link"]).is_file():
                raise SystemExit(f"no daytime video called {it['link']}; nothing changed")
            put.symlink_to(Path("..") / "videos" / it["link"])
            continue
        came += _clip(it, drive, there, clips)
        os.link(clips / f"{it['md5']}.mp4", put)
    waiting = home / "evening_next"
    shutil.rmtree(waiting, ignore_errors=True)
    new.rename(waiting)
    print(f"{len(items)} in the new roll, {came} new clips. The TV changes over once the "
          "roll isn't on the screen (before 4:00pm or after 11:00pm).")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--send", metavar="order.json", type=Path)
    ap.add_argument("--day", action="store_true", help="the daytime videos instead of after hours")
    a = ap.parse_args(argv)
    if a.send:
        return send(a.send, as_=DAY if a.day else ORDER)
    return fetch_day() if a.day else fetch()


if __name__ == "__main__":
    sys.exit(main())
