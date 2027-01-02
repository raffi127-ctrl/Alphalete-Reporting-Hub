"""Joins the lobby TV's videos into long ones, with a red and gold sweep from each into the
next (Megan 2027-01-02: "I want the transition between all the videos / clips / postings
that we're playing on the TV to be smoother").

Between two files the TV stops, loads and shows its own bar for 2-5 seconds. Inside one file
it can't. So the day's folder becomes one video and the after-hours folder two, kept in
output/lobby_tv/joined. The player uses them only while they match the folder exactly; the
moment something is added or swapped (the promotions, every Tuesday) it plays the separate
files again until the new joined one is ready.

Each video is saved with its sweep into the next as its own piece, so a new promotions video
redoes two pieces, not all of them. Runs at the lowest priority: reports come first.

    python -m automations.lobby_tv.joined videos      the day   (the player starts these itself)
    python -m automations.lobby_tv.joined evening     after hours
"""
from __future__ import annotations

import array
import collections
import functools
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import List, Optional, Tuple

W, H, FPS, RATE = 1920, 1080, 30, 48000
FRAME, SOUND = W * H * 3 // 2, RATE // FPS * 4      # bytes in a frame, and in its sound
SWEEP = 24                  # frames the sweep takes
OUT, IN = 45, 30            # frames looked through for a fade to black, and for a slow start
PART = 25 * 60              # seconds; a folder longer than this becomes more than one video
VERSION = "1"               # a new look for the sweep = a new number, so every piece is redone
SIZE = (f"scale={W}:{H}:force_original_aspect_ratio=decrease:out_color_matrix=bt709:out_range=tv,"
        f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={FPS},format=yuv420p")
# Same limits as draw.py: about 2 Mbit/s is what the TV's Wi-Fi plays through.
SAVE = ["-c:v", "libx265", "-preset", "fast", "-crf", "22", "-maxrate", "2000k", "-bufsize", "3000k",
        "-x265-params", "log-level=error:keyint=60:open-gop=0:pools=4", "-tag:v", "hvc1", "-color_range", "tv",
        "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]
RED, GOLD, DARK = (210, 58, 72), (240, 201, 113), (14, 13, 11)


def _ffmpeg() -> str:
    from automations.lobby_tv.draw import _ffmpeg as tool
    return tool()


def made_from(files: List[Path]) -> list:
    """What's in a folder right now. Links are followed, so this week's promotions count."""
    return [[f.name, f.stat().st_size, int(f.stat().st_mtime)] for f in files]


@functools.lru_cache(maxsize=8)
def _list(path: str, mtime: float) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _saved(home: Path, reel: str) -> dict:
    f = home / "joined" / f"{reel}.json"
    try:
        return _list(str(f), f.stat().st_mtime)
    except (OSError, ValueError):
        return {}


def ready(home: Path, reel: str, files: List[Path]) -> List[Path]:
    """The joined videos for this folder, or nothing if they don't match it any more."""
    saved = _saved(home, reel)
    if not files or not saved:
        return []
    try:
        if saved.get("from") != made_from(files):
            return []
    except OSError:
        return []           # a file left while we looked
    out = [home / "joined" / p["file"] for p in saved["parts"]]
    return out if all(p.is_file() for p in out) else []


def is_joined(path: Path) -> bool:
    return path.parent.name == "joined"


def showing(path: Path, at: str) -> str:
    """Which video is on the screen, for the log: `at` is how far into the joined one it is."""
    if not is_joined(path):
        return path.stem
    try:
        h, m, s = (float(x) for x in at.split(":"))
        for reel in ("videos", "evening"):
            for p in _saved(path.parents[1], reel).get("parts", []):
                if p["file"] == path.name:
                    return [name for start, name in p["starts"] if start <= h * 3600 + m * 60 + s + .5][-1]
    except (ValueError, IndexError):
        pass
    return path.stem


# ---- the sweep: drawn on the video's own colors, so nothing shifts in tone ----

def _yuv(rgb: Tuple[int, int, int]) -> Tuple[int, int, int]:
    r, g, b = (v / 255 for v in rgb)
    y = .2126 * r + .7152 * g + .0722 * b
    return round(16 + 219 * y), round(128 + 224 * (b - y) / 1.8556), round(128 + 224 * (r - y) / 1.5748)


def sweep(a: bytes, b: bytes, p: float) -> bytes:
    """Slanted red and gold bars cross from the left and leave `b` behind them. p = 0 to 1."""
    from PIL import Image, ImageDraw
    q = 4 * p ** 3 if p < .5 else 1 - (2 - 2 * p) ** 3 / 2
    edge, out, spot = -420 + (W + 590) * q, [], 0
    for plane, k in enumerate((1, 2, 2)):
        w, h = W // k, H // k
        old, new = (Image.frombytes("L", (w, h), f[spot:spot + w * h]) for f in (a, b))
        spot += w * h
        shape = lambda lo, hi: [((edge + 150 + lo) / k, 0), ((edge + 150 + hi) / k, 0),
                                ((edge - 150 + hi) / k, h), ((edge - 150 + lo) / k, h)]
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).polygon(shape(-9999, 0), 255)
        im = Image.composite(new, old, mask)
        d = ImageDraw.Draw(im)
        for lo, hi, color in ((-4, 116, RED), (112, 138, GOLD), (138, 238, DARK), (236, 246, GOLD)):
            d.polygon(shape(lo, hi), _yuv(color)[plane])
        out.append(im.tobytes())
    return b"".join(out)


def _light(frame: bytes) -> float:
    """0 = black."""
    from PIL import Image, ImageStat
    return max(0.0, ImageStat.Stat(Image.frombytes("L", (W, H), frame[:W * H]).reduce(8)).mean[0] - 16)


def _slow_start(frames: list) -> int:
    """Frames until the picture is really there. The sweep brings in that one: otherwise it
    would cross into an empty screen."""
    light = [_light(f) for f in frames]
    if not light or light[0] >= .7 * max(light):
        return 0
    return next(i for i, v in enumerate(light) if v >= .9 * max(light))


def _no_fade(frames: list) -> list:
    """A fade to black at the end becomes a hold on the last full picture, same length."""
    light = [_light(f) for f in reversed(frames)]
    if not light or light[0] > 1.5 or max(light) < 2:
        return frames
    k = next(i for i, v in enumerate(light) if v >= .9 * max(light))
    return frames[:len(frames) - k] + [frames[-k - 1]] * k


def _frames(src: Path, count: Optional[int] = None):
    cmd = [_ffmpeg(), "-nostdin", "-v", "error", "-i", str(src), "-map", "0:v:0", "-vf", SIZE]
    p = subprocess.Popen(cmd + (["-frames:v", str(count)] if count else []) + ["-f", "rawvideo", "-"],
                         stdout=subprocess.PIPE)
    try:
        while True:
            f = p.stdout.read(FRAME)
            if len(f) < FRAME:
                break
            yield f
        if p.wait():
            raise RuntimeError(f"{src.name} couldn't be read to the end")
    finally:
        p.kill()
        p.wait()


def _opening(src: Path) -> Tuple[int, bytes]:
    """(frames of slow start to leave out, the picture it then begins on)."""
    first = list(_frames(src, IN))
    skip = _slow_start(first)
    return skip, first[skip]


def _sound(src: Path, start: int, frames: int, ending: float = 0) -> bytes:
    """Exactly `frames` frames' worth of its sound, so it can't drift from the picture."""
    secs = frames / FPS
    fade = f",afade=t=out:st={max(0, secs - ending):.4f}:d={ending}" if ending else ""
    got = subprocess.run([_ffmpeg(), "-nostdin", "-v", "error", "-ss", f"{start / FPS:.4f}", "-i", str(src), "-map", "0:a:0?",
                          "-af", f"aresample={RATE},apad,atrim=0:{secs:.4f}{fade}", "-ac", "2", "-f", "s16le", "-"],
                         stdout=subprocess.PIPE, check=False).stdout
    return got[:frames * SOUND].ljust(frames * SOUND, b"\0")


def _over(sound: bytes, top: bytes) -> bytes:
    """`top` laid over the end of `sound`."""
    a, b = array.array("h", sound), array.array("h", top)
    spot = len(a) - len(b)
    for i, v in enumerate(b):
        a[spot + i] = max(-32768, min(32767, a[spot + i] + v))
    return a.tobytes()


def _piece(src: Path, skip: int, nxt: Optional[Path], out: Path) -> None:
    """One video ending in the sweep into `nxt`; the last one keeps its own ending. What
    `nxt` says or plays during its slow start comes in under the sweep, so nobody's first
    word is lost."""
    tmp = out.with_suffix(".making.mp4")
    lead, picture = _opening(nxt) if nxt else (0, b"")
    save = subprocess.Popen([_ffmpeg(), "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", *SAVE, str(tmp)], stdin=subprocess.PIPE)
    held, n = collections.deque(), 0
    try:
        for i, f in enumerate(_frames(src)):
            if i < skip:
                continue
            held.append(f)
            if len(held) > SWEEP + OUT:
                save.stdin.write(held.popleft())
                n += 1
        last = list(held)
        if nxt:
            last = last[:-OUT] + _no_fade(last[-OUT:])
            m = min(SWEEP, len(last))
            last[-m:] = [sweep(f, picture, (k + 1) / (m + 1)) for k, f in enumerate(last[-m:])]
        for f in last:
            save.stdin.write(f)
        n += len(last)
        save.stdin.close()
        if save.wait():
            raise RuntimeError(f"{src.name} couldn't be saved")
    finally:
        if save.poll() is None:
            save.kill()
    lead = min(lead, n)
    sound = _sound(src, skip, n, ending=max(.25, lead / FPS) if nxt else 0)
    out.with_suffix(".sound").write_bytes(_over(sound, _sound(nxt, 0, lead)) if lead else sound)
    tmp.replace(out)        # last: a piece that has its picture is whole


def _length(path: Path) -> Tuple[int, str]:
    """(frames that play, anything the video tool complained about)."""
    r = subprocess.run([_ffmpeg(), "-nostdin", "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "null",
                        "-progress", "-", "-"], capture_output=True, text=True)
    hits = [int(x.split("=")[1]) for x in r.stdout.split() if x.startswith("frame=")]
    return (hits[-1] if hits else 0), r.stderr.strip()


def parts(lengths: List[float], most: float = PART) -> List[List[int]]:
    """Which videos go together: as few joined ones as fit, about the same length."""
    total = sum(lengths)
    n = max(1, int(-(-total // most)))
    out, so_far = [[] for _ in range(n)], 0.0
    for i, s in enumerate(lengths):
        out[min(n - 1, int((so_far + s / 2) * n / total))].append(i)
        so_far += s
    return [p for p in out if p]


def _seconds(src: Path) -> float:
    err = subprocess.run([_ffmpeg(), "-hide_banner", "-i", str(src)], capture_output=True, text=True).stderr
    h, m, s = err.split("Duration: ")[1].split(",")[0].split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def build(home: Path, reel: str, files: List[Path]) -> List[Path]:
    """Joins the folder. Nothing the player uses changes until every joined video is whole."""
    here, pieces = home / "joined", home / "joined" / "pieces"
    pieces.mkdir(parents=True, exist_ok=True)
    source = made_from(files)
    stamp = hashlib.md5(json.dumps([VERSION, SAVE, source]).encode()).hexdigest()[:8]
    groups, used, made = parts([_seconds(f) for f in files]), set(), []
    for g, group in enumerate(groups, 1):
        starts, clips, at = [], [], 0
        for k, i in enumerate(group):
            after = group[k + 1] if k + 1 < len(group) else None
            key = hashlib.md5(json.dumps([VERSION, SAVE, k == 0, source[i][1:], after and source[after][1:]]).encode()).hexdigest()
            clip = pieces / f"{key}.mp4"
            used.add(key)
            if not clip.is_file():
                _piece(files[i], 0 if k == 0 else _opening(files[i])[0],
                       None if after is None else files[after], clip)
            clips.append(clip)
            starts.append([round(at / FPS, 2), files[i].stem])
            at += clip.with_suffix(".sound").stat().st_size // SOUND
        out = here / f"{reel} {stamp} {g}.mp4"
        tmp = Path(tempfile.mkdtemp(prefix=".joining-", dir=here))
        try:
            (tmp / "list.txt").write_text("".join(f"file '{c}'\n" for c in clips), encoding="utf-8")
            with (tmp / "sound").open("wb") as f:
                for c in clips:
                    f.write(c.with_suffix(".sound").read_bytes())
            subprocess.run([_ffmpeg(), "-nostdin", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(tmp / "list.txt"),
                            "-f", "s16le", "-ar", str(RATE), "-ac", "2", "-i", str(tmp / "sound"), "-map", "0:v", "-map", "1:a",
                            "-c:v", "copy", "-tag:v", "hvc1", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
                            str(tmp / "out.mp4")], check=True)
            frames, trouble = _length(tmp / "out.mp4")
            if frames != at or trouble:
                raise RuntimeError(f"joined {reel} {g} plays {frames} of {at} frames {trouble[:200]}")
            (tmp / "out.mp4").replace(out)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        made.append({"file": out.name, "starts": starts, "seconds": round(at / FPS, 1)})
    if made_from(files) != source:
        raise RuntimeError("the folder changed while it was being joined")
    before = {p["file"] for p in _saved(home, reel).get("parts", [])}
    tmp = here / f"{reel}.json.tmp"
    tmp.write_text(json.dumps({"from": source, "parts": made, "pieces": sorted(used)}), encoding="utf-8")
    tmp.replace(here / f"{reel}.json")
    _tidy(here, reel, before | {m["file"] for m in made})
    return [here / m["file"] for m in made]


def _tidy(here: Path, reel: str, keep: set) -> None:
    """The one before stays: the TV may still be playing it."""
    for f in here.glob(f"{reel} *.mp4"):
        if f.name not in keep:
            f.unlink()
    wanted = set()
    for f in here.glob("*.json"):
        wanted |= set(json.loads(f.read_text(encoding="utf-8")).get("pieces", []))
    for f in (here / "pieces").iterdir():
        if f.name.split(".")[0] not in wanted and time.time() - f.stat().st_mtime > 2 * 86400:
            f.unlink()


def main(argv: Optional[List[str]] = None) -> int:
    from automations.lobby_tv import run
    reel = (argv or sys.argv[1:] or ["videos"])[0]
    if hasattr(os, "nice"):
        os.nice(15)
    files = run.loose(reel)
    if not files:
        print(f"nothing in {reel}")
        return 1
    for f in build(run.HOME, reel, files):
        print(f"joined {len(files)} from {reel}: {f.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
