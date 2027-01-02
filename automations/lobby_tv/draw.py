"""Draws the lobby TV's moving screens (screens/map.js, screens/promotions.js) and saves
them as a video light enough for that TV's weak Wi-Fi, with music that fades in and out.

    python -m automations.lobby_tv.draw map "output/lobby_tv/1a Locations map.mp4"

Everything on screen is drawn from the time alone, so three hidden browsers can each draw
a third of it at once.
"""
from __future__ import annotations

import base64
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ART = Path(__file__).resolve().parent / "screens"
ROOT = Path(__file__).resolve().parents[2]
FPS, PARTS = 30, 3
# Young music, not old-school (Megan, 2026-12-30). Each is cut to start where the drums come
# in, as loud as Smart circle; Momentum is its fast parts only. Both are CC BY 4.0, which
# covers playing them in a business as long as the artists are credited. Not on screen (Megan,
# 2027-01-02): the credit is in each video's own details and on a card to keep by the TV.
SONG = {"map": "\u201cCopa\u201d by 1000 Handz", "promotions": "\u201cMomentum\u201d by JMHBM"}
FONTS = ("https://fonts.googleapis.com/css2?family=DM+Serif+Display"
         "&family=Outfit:wght@400;500;600&display=block")


def offices() -> list:
    """[owner, city, state] for every office in the org. People's names, so the list stays off
    GitHub: it lives on the Lucy that runs the TV, in output/lobby_tv/offices.json."""
    f = ROOT / "output" / "lobby_tv" / "offices.json"
    if not f.is_file():
        raise RuntimeError(f"the list of offices is missing: {f}")
    return json.loads(f.read_text(encoding="utf-8"))["offices"]


def _data(name: str, promotions: list) -> dict:
    if name != "map":
        return {"promotions": promotions}
    from automations.lobby_tv.screens import geo
    o = offices()
    return {"offices": o, "dots": geo.dots(),
            "city": {c: [round(v, 2) for v in geo.XY(*geo.CITY[c])] for _, c, _ in o},
            "view": {"TX": geo.XY(-99.6, 31.15), "FL": geo.XY(-81.9, 27.6)}}


def _page(p, name: str, data: dict):
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_page(viewport={"width": 1920, "height": 1080})
    page.set_content(f'<link href="{FONTS}" rel="stylesheet"><style>*{{margin:0}}</style>'
                     "<canvas width=1920 height=1080></canvas>", wait_until="load", timeout=60000)
    art = ["data:image/png;base64," + base64.b64encode((ART / f).read_bytes()).decode()
           for f in ("shield.png", "word.png")]
    script = "\n".join([f"const G={json.dumps(data)};",
                        (ART / "common.js").read_text(encoding="utf-8"),
                        (ART / f"{name}.js").read_text(encoding="utf-8")])
    fonts = page.evaluate("""async([a,b,s])=>{const L=u=>new Promise((r,no)=>{const i=new Image;i.onload=()=>r(i);i.onerror=no;i.src=u});
      window.shield=await L(a);window.word=await L(b);
      await Promise.all(['400 90px "DM Serif Display"','400 30px Outfit','500 30px Outfit','600 30px Outfit'].map(f=>document.fonts.load(f,'Ag')));
      const w=new Function('shield','word',s+';return{D:DUR,shot:(t,q)=>{draw(t);return cv.toDataURL("image/jpeg",q).slice(23)}}')(shield,word);
      window.DUR_=w.D;window.shot=w.shot;
      return [...document.fonts].filter(f=>f.status==='loaded').length}""", art + [script])
    if fonts < 4:
        raise RuntimeError(f"only {fonts} of the 4 fonts loaded, so the text would look wrong")
    return browser, page


def _ffmpeg() -> str:
    """The video tool. An update doesn't add new packages, so the first run fetches it."""
    try:
        import imageio_ffmpeg
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "imageio-ffmpeg==0.6.0"],
                       check=True, timeout=300)
        importlib.invalidate_caches()
        import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _part(name: str, i: int, tmp: Path) -> None:
    from patchright.sync_api import sync_playwright
    data = json.loads((tmp / "data.json").read_text(encoding="utf-8"))
    with sync_playwright() as p:
        _, page = _page(p, name, data)
        total = round(page.evaluate("DUR_") * FPS)
        lo, hi = total * i // PARTS, total * (i + 1) // PARTS
        enc = subprocess.Popen([_ffmpeg(), "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS),
                                "-c:v", "mjpeg", "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "12",
                                "-pix_fmt", "yuv420p", str(tmp / f"{i}.mp4")], stdin=subprocess.PIPE)
        for k in range(lo, hi):
            enc.stdin.write(base64.b64decode(page.evaluate("t=>shot(t,.95)", k / FPS)))
        enc.stdin.close()
        if enc.wait():
            raise RuntimeError("the video tool stopped partway")
    print(hi - lo, flush=True)
    os._exit(0)          # a browser that hangs while closing must not hold up the video


def still(name: str, second: float, out: Path, promotions: list = ()) -> None:
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser, page = _page(p, name, _data(name, list(promotions)))
        out.write_bytes(base64.b64decode(page.evaluate("t=>shot(t,.9)", second)))
        browser.close()


def video(name: str, out: Path, promotions: list = ()) -> float:
    """Makes the video at `out`, only once it's whole. Returns how many seconds it runs."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".making-", dir=out.parent))
    try:
        _ffmpeg()        # fetched once here, not by three browsers at the same moment
        (tmp / "data.json").write_text(json.dumps(_data(name, list(promotions))), encoding="utf-8")
        ps = [subprocess.Popen([sys.executable, "-m", "automations.lobby_tv.draw", "part", name, str(i), str(tmp)],
                               cwd=ROOT, stdout=subprocess.PIPE, text=True) for i in range(PARTS)]
        try:
            done = [q.communicate(timeout=900)[0].split() for q in ps]
        finally:
            for q in ps:
                if q.poll() is None:
                    q.kill()
        if any(q.returncode for q in ps) or not all(done):
            raise RuntimeError("one of the three drawing browsers failed; its error is above")
        secs = sum(int(d[-1]) for d in done) / FPS
        (tmp / "list.txt").write_text("".join(f"file '{i}.mp4'\n" for i in range(PARTS)), encoding="utf-8")
        fade = (f"afade=t=in:d=2.6:curve=qsin,afade=t=out:st={secs - 3.2:.2f}:d=3.1:curve=qsin,"
                f"apad,atrim=0:{secs:.3f}")
        # The TV's Wi-Fi: 8 Mbit/s stopped halfway, 3 still froze, about 2 plays through.
        subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(tmp / "list.txt"),
                        "-stream_loop", "-1", "-i", str(ART / f"{name}.m4a"), "-map", "0:v", "-map", "1:a",
                        "-vf", "scale=in_range=pc:out_range=tv:in_color_matrix=bt601:out_color_matrix=bt709,format=yuv420p",
                        "-af", fade, "-c:v", "libx265", "-preset", "medium", "-crf", "23", "-maxrate", "2000k",
                        "-bufsize", "3000k", "-x265-params", "log-level=error:keyint=60:open-gop=0", "-tag:v", "hvc1",
                        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                        "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-ar", "48000", "-shortest", "-movflags", "+faststart",
                        "-metadata", f"comment=Music: {SONG[name]} (freemusicarchive.org), CC BY 4.0, shortened",
                        str(tmp / "whole.mp4")], check=True, timeout=900, stdin=subprocess.DEVNULL)
        (tmp / "whole.mp4").replace(out)
        return secs
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1] == "part":
        _part(sys.argv[2], int(sys.argv[3]), Path(sys.argv[4]))
    else:
        print(f"{video('map', Path(sys.argv[2])):.1f} seconds")
