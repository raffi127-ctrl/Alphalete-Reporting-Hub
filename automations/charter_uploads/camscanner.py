"""Save every page of a CamScanner share link as a JPEG -- headless.

Alisson sends the day's IDs as a link (link.camscanner.com/... redirects to
camscanner.com/share/show). The page's own Download button gives no file to a
hidden browser, and its PDF option timed out (12/7). What does work: each page
is an <img class="thumbnail-image"> whose src is a blob: URL of the full-size
scan (~1400x1800). The list is virtualised -- only ~26 of 42 pages exist at a
time -- so the scroll box is walked and each image is keyed by the page number
printed next to it, until every page 1..N is saved.

Hidden browser only (Lucy ECO runs in the background): nothing here needs a
person, so nothing opens on screen.
"""
from __future__ import annotations

import base64
from pathlib import Path
from typing import List

JS_COUNT = ("() => { const t = document.body.innerText"
            ".match(/\\b\\d+\\s*\\/\\s*(\\d+)\\b/); return t ? +t[1] : 0 }")
JS_THUMBS = """() => [...document.querySelectorAll('img.thumbnail-image')].map(i => {
  let n = null, e = i;
  for (let k = 0; k < 4 && e && n === null; k++) {
    e = e.parentElement;
    const m = (e?.innerText || '').trim().match(/^(\\d+)$/m);
    if (m) n = +m[1];
  }
  return {src: i.src, w: i.naturalWidth, n};
})"""
JS_SCROLL = """() => { const i = document.querySelector('img.thumbnail-image'); let e = i;
  while (e && !(e.scrollHeight > e.clientHeight + 20 &&
                getComputedStyle(e).overflowY.match(/auto|scroll/))) e = e.parentElement;
  if (!e) return -1; e.scrollTop += 450; return e.scrollTop; }"""
JS_GET = """async (src) => { const b = await (await fetch(src)).blob();
  return await new Promise(r => { const f = new FileReader();
    f.onload = () => r(f.result); f.readAsDataURL(b); }); }"""


class CamScannerError(RuntimeError):
    pass


def save_pages(url: str, out: Path, *, log=print) -> List[Path]:
    """Every page of `url` into `out` as page-NN.jpg. Raises when a page is
    missing: a short batch would silently leave someone's ID out."""
    from patchright.sync_api import sync_playwright
    out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        br = p.chromium.launch(headless=True)
        try:
            pg = br.new_context(viewport={"width": 1400, "height": 900}
                                ).new_page()
            pg.goto(url, timeout=60000)
            pg.wait_for_timeout(5000)
            total = pg.evaluate(JS_COUNT)
            got, stuck, last_top = set(), 0, None
            for _ in range(300):
                for t in pg.evaluate(JS_THUMBS):
                    n = t["n"]
                    if (n and n not in got and t["w"] > 0
                            and t["src"].startswith("blob:")):
                        data = pg.evaluate(JS_GET, t["src"])
                        (out / f"page-{n:02d}.jpg").write_bytes(
                            base64.b64decode(data.split(",", 1)[1]))
                        got.add(n)
                if total and len(got) >= total:
                    break
                top = pg.evaluate(JS_SCROLL)
                pg.wait_for_timeout(600)
                stuck = stuck + 1 if top == last_top else 0
                last_top = top
                if stuck > 6:
                    break
        finally:
            br.close()
    missing = [i for i in range(1, (total or 0) + 1) if i not in got]
    if not total or missing:
        raise CamScannerError(f"saved {len(got)} of {total or '?'} pages"
                              + (f"; missing {missing}" if missing else ""))
    log(f"  camscanner: {total} pages saved")
    return sorted(out.glob("page-*.jpg"))
