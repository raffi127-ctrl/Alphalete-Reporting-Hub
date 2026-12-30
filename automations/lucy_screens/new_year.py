"""The New Year's, Valentine's and St. Patrick's looks, plus Lucy 2's and Lucy 5's everyday screens.

Megan 2026-12-29: "redesign the screens of the lucy's to be new years themed and
we need a screen set for lucy 5 & 6". She picked: Lucy 1 = the countdown; Lucy 5
= 2027 balloons through Jan 1 (12/30: the whole year on one screen, not half on each). Then Lucy 5 = sales today.
Lucy 6 = a large clock, always ("I want to keep the clock on 6 each month"), dressed
for whatever holiday it is.
Jan 16 to Feb 14 is Valentine's ("we should go to valentines day next on jan
16th"): the same pages in red and pink, see VALENTINE below. Feb 15 to Mar 17 is
St. Patrick's ("Feb15 it should change to another theme"), see ST. PATRICK'S.
Mar 18 to Apr 30 is Easter, then spring once Easter has passed, see SPRING.

Every page here is drawn on a 1920x1080 stage and scaled to the monitor (Lucy 2
is a MacBook, the rest are 1080p), so nothing falls off the edge of any of them.
"""
import base64
import datetime as dt
import html
import json
import math
import plistlib
import random
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

REPO = Path(__file__).resolve().parents[2]
PHOTO_FILE = REPO / "resources" / "lucy-photo-hires.png"
ECO_LATE = 3600
SALES_LATE = 1200        # older than this and the screen says so
AGENTS_DIR = Path.home() / "Library" / "LaunchAgents"


def is_new_year(today: dt.date) -> bool:
    """Dec 29 through Jan 15. After that Lucy 1-4 go back to their everyday look."""
    return (today.month, today.day) >= (12, 29) or (today.month, today.day) <= (1, 15)


def is_balloons(today: dt.date) -> bool:
    """Through Jan 1 (Megan 2026-12-29); Jan 2 Lucy 5 becomes sales today."""
    return (today.month, today.day) >= (12, 29) or (today.month, today.day) == (1, 1)


def is_valentine(today: dt.date) -> bool:
    """Jan 16 through Feb 14, straight after New Year's (Megan 2026-12-29)."""
    return (1, 16) <= (today.month, today.day) <= (2, 14)


def is_patrick(today: dt.date) -> bool:
    """Feb 15 through Mar 17 (Megan 2026-12-30: "Feb15 it should change")."""
    return (2, 15) <= (today.month, today.day) <= (3, 17)


def is_spring(today: dt.date) -> bool:
    """Mar 18 through Apr 30, straight after St. Patrick's (Megan 2026-12-30)."""
    return (3, 18) <= (today.month, today.day) <= (4, 30)


def easter(year: int) -> dt.date:
    """Western Easter Sunday; it moves every year (2027: March 28)."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    return dt.date(year, (h + k - 7 * m + 114) // 31, (h + k - 7 * m + 114) % 31 + 1)


def is_easter(today: dt.date) -> bool:
    """The part of spring up to and including Easter Sunday."""
    return is_spring(today) and today <= easter(today.year)


def holiday(now: float) -> str:
    """The holiday every screen is dressed for right now; "" = everyday look."""
    today = dt.date.fromtimestamp(now)
    return ("Happy New Year" if is_new_year(today)
            else "Happy Valentine&rsquo;s Day" if is_valentine(today)
            else "Happy St. Patrick&rsquo;s Day" if is_patrick(today)
            else "Happy Easter" if is_easter(today) else "Happy Spring" if is_spring(today) else "")


def coming_year(today: dt.date) -> int:
    return today.year + 1 if today.month == 12 else today.year


# --- shared drawing --------------------------------------------------------

BG = "radial-gradient(ellipse at 50% 35%,#e59a9b,#cd6f79 55%,#a94a5a)"

CSS = """
*{box-sizing:border-box} html,body{height:100%;margin:0;overflow:hidden}
/* ONE look for every Lucy (Megan 2026-12-29: "there's still a lot of purple - I
   want them to match", then "that pink isn't new years enough"): rose champagne,
   gold foil and sparkle, with their office's sage. No purple. */
body{font:600 26px "Avenir Next",Avenir,Helvetica,sans-serif;color:var(--ink);font-variant-numeric:lining-nums;
--ink:#4a372d;--soft:#8a6f60;--sage:#5f7659;--rose:#bf7f84;--card:#fffaf3;--pale:#fff0dc;background:%BG%}
.sp{position:fixed;animation:tw 3s ease-in-out infinite} @keyframes tw{50%{opacity:.15;transform:scale(.55)}}
.bk{position:fixed;border-radius:50%;background:radial-gradient(circle,#ffe6b388,#ffd98f44 60%,#ffd98f00 72%)}
#stage{z-index:1;position:absolute;left:50%;top:50%;width:1920px;height:1080px;transform-origin:0 0}
h1{font:400 88px/1.1 Didot,"Bodoni 72",Georgia,serif;text-align:center;margin:0;padding-bottom:.16em}   /* room for g and p: the gold is cut at the box */
.hny{display:block;font:600 24px/1.4 "Avenir Next",Avenir,Helvetica,sans-serif;letter-spacing:.34em;text-transform:uppercase}
h1,.foil{background:linear-gradient(100deg,#ffeec4 5%,#fffdf6 30%,#ffe3a3 50%,#fffaf0 72%,#ffe6ad 95%);-webkit-background-clip:text;background-clip:text;color:transparent;filter:drop-shadow(0 3px 4px #5a1524b0)}
#stage>h1{position:absolute;left:0;right:0;top:44px}
.lucy{position:absolute}
.gar{position:fixed;top:0;width:23vw;height:auto;pointer-events:none;z-index:0}
.cf{position:fixed;top:-4vh;border-radius:3px;animation:fall linear infinite}
@keyframes fall{to{transform:translateY(110vh) rotate(720deg)}}
.fw{position:absolute;animation:pop 3.6s ease-out infinite backwards}
@keyframes pop{0%{transform:scale(.15);opacity:0}35%{opacity:1}70%{transform:scale(1);opacity:.9}100%{transform:scale(1.08);opacity:0}}
.ht{position:fixed;animation:drift 7s ease-in-out infinite} @keyframes drift{50%{transform:translateY(-26px) rotate(5deg)}}
.note{position:absolute;left:0;right:0;bottom:44px;text-align:center;font-size:28px;color:var(--pale)}
.stale{display:none;color:#b3122e;background:#fff;padding:0 12px;border-radius:12px}
""".replace("%BG%", BG)
FIT = ('<script>function fit(){var s=document.getElementById("stage");if(!s)return;'
       'var k=Math.min(innerWidth/1920,innerHeight/1080);'
       's.style.transform="scale("+k+") translate(-50%,-50%)"}fit();'
       'addEventListener("resize",fit)</script>')


def hny(now: float) -> str:
    """The line over a title; the pages that stay up all year drop it after."""
    return f'<span class="hny">{holiday(now)}</span>' if holiday(now) else ""


# --- VALENTINE: the same pages in red and pink ------------------------------

VAL_BG = "radial-gradient(ellipse at 50% 32%,#ee5f7c,#cf2849 52%,#8c1230)"
VAL_CSS = """body{background:%BG%;--pale:#ffe3e6;--rose:#cf2849}
h1,.foil{background-image:linear-gradient(100deg,#ffe6e9 5%,#fff 30%,#ffdde2 52%,#fff 74%,#ffe3e7 95%);filter:drop-shadow(0 3px 4px #4d0718b0)}
.sb i{background:linear-gradient(90deg,#ff9fb0,#fff)} .nx.hot{background:linear-gradient(90deg,#ffb3c0,#ffe9ec)}
.clk>circle:first-of-type{stroke:#ffb9c4} .eco{background:#fdebee}""".replace("%BG%", VAL_BG)
# Reaches x -50..50, y -42..50.
HEART = "M0 50C-22 28-50 8-50-16-50-32-38-42-25-42-13-42-4-35 0-25 4-35 13-42 25-42 38-42 50-32 50-16 50 8 22 28 0 50Z"


def background(now: float) -> str:
    today = dt.date.fromtimestamp(now)
    return VAL_BG if is_valentine(today) else PAT_BG if is_patrick(today) else SPR_BG if is_spring(today) else BG


def _drift(shape: str, colors: tuple, star: str) -> str:
    """Soft shapes drifting behind everything, with a few sparkles."""
    r = random.Random(14)
    soft = "".join(
        f'<svg class="ht" style="left:{r.uniform(-3, 97):.1f}%;top:{r.uniform(0, 93):.1f}%;width:{r.randint(34, 150)}px;'
        f'opacity:{r.uniform(.16, .42):.2f};animation-delay:-{r.uniform(0, 7):.1f}s" viewBox="-52 -44 104 98">'
        f'<g fill="{r.choice(colors)}" transform="rotate({r.randint(-22, 22)})">{shape}</g></svg>' for _ in range(40))
    stars = "".join(
        f'<svg class="sp" style="left:{r.uniform(1, 97):.1f}%;top:{r.uniform(1, 96):.1f}%;width:{r.randint(12, 28)}px;'
        f'animation-delay:-{r.uniform(0, 3):.1f}s" viewBox="-10 -10 20 20"><path fill="{star}" '
        'd="M0-10Q1-1 10 0 1 1 0 10-1 1-10 0-1-1 0-10Z"/></svg>' for _ in range(22))
    return soft + stars


def hearts() -> str:
    return _drift(f'<path d="{HEART}"/>', ("#ffb3c1", "#ffe0e4", "#ff7d95", "#a3142f"), "#fff")


def _rose(x: int, y: int, size: float, petals: tuple) -> str:
    """One open rose from above: rings of petals, each ring smaller and turned."""
    out = []
    for ring, (n, away, wide) in enumerate(((7, 26, 21), (6, 17, 17), (5, 9, 13), (3, 4, 9))):
        for k in range(n):
            out.append(f'<ellipse cx="{away}" rx="{wide * .86:.1f}" ry="{wide}" fill="{petals[(ring + k % 2) % len(petals)]}" '
                       f'stroke="#7d0f2a" stroke-opacity=".28" transform="rotate({360 / n * k + ring * 29:.0f})"/>')
    return f'<g transform="translate({x} {y}) scale({size})">{"".join(out)}</g>'


_RED = ("#d11f3f", "#e23c58", "#b81635", "#c92a48")
_BLUSH = ("#ffc4cc", "#ffd9dd", "#f7a9b6", "#ffced5")
ROSES = (_rose(172, 34, .62, _BLUSH) + _rose(40, 128, .7, _BLUSH) + _rose(104, 62, .95, _RED) + _rose(34, 34, 1.15, _RED))


# --- ST. PATRICK'S: the same pages in emerald and gold ----------------------

PAT_BG = "radial-gradient(ellipse at 50% 32%,#5fae80,#2b7d52 54%,#0f4a2c)"
PAT_CSS = """body{background:%BG%;--pale:#f6efd2;--rose:#2b7d52;--sage:#2b7d52}
h1,.foil{filter:drop-shadow(0 3px 4px #06311bb0)} .eco{background:#edf5ea}
.tot b,.big,#r b{text-shadow:0 4px 14px #06311b99!important} .col{background:#f6faf0e0}""".replace("%BG%", PAT_BG)
# Three hearts by their points and a stem; same reach as HEART.
SHAMROCK = ("".join(f'<path transform="rotate({a}) translate(0 -25) scale(.48)" d="{HEART}"/>' for a in (0, -108, 108))
            + '<path d="M-3 0C-2 18-8 32-16 44L-8 49C2 34 5 18 3 0Z"/>')
_SHAM_CORNER = "".join(f'<g fill="{c}" transform="translate({x} {y}) rotate({a}) scale({k})">{SHAMROCK}</g>'
                       for x, y, a, k, c in ((226, 58, 28, .5, "#d9f2d2"), (84, 176, -20, .52, "#d9f2d2"),
                                             (112, 82, 34, .95, "#46a56c")))


def shamrocks() -> str:
    return _drift(SHAMROCK, ("#a9e0b8", "#dff3d9", "#7fce98", "#0d4a2a", "#f0d48a"), "#fff3d6")


# --- SPRING: the same pages in robin's-egg blue and blossom pink -------------

SPR_BG = "radial-gradient(ellipse at 50% 32%,#8ed0d5,#55a8b2 56%,#2f7d8b)"
SPR_CSS = """body{background:%BG%;--pale:#fff3e2;--rose:#2f7f8d;--sage:#2f7f8d}
h1,.foil{background-image:linear-gradient(100deg,#ffe3e8 5%,#fff 30%,#ffeccb 52%,#fff 74%,#ffe3e8 95%);filter:drop-shadow(0 3px 4px #0d3f4bb0)} .eco{background:#eaf5f5}
.tot b,.big,#r b{text-shadow:0 4px 14px #0d3f4b99!important} .col{background:#f7fbfae0}
.sb i{background:linear-gradient(90deg,#f7a9bb,#fff0f2)} .nx.hot{background:linear-gradient(90deg,#ffc3cf,#ffeef0)} .sub{top:186px!important}""".replace("%BG%", SPR_BG)
EGG = '<path d="M0-46C22-46 37-10 37 12 37 34 20 48 0 48-20 48-37 34-37 12-37-10-22-46 0-46Z"/>'
TULIP = '<path d="M-30-34Q-13-27 0-45Q13-27 30-34C42 2 32 35 0 35C-32 35-42 2-30-34Z"/>'
_TULIPS = (("#ef7f9a", "#ffb3c2"), ("#f6c65b", "#ffe19a"), ("#fff1ee", "#ffffff"), ("#f29a76", "#ffc4a5"))


def _tulip(kind: int) -> str:
    dark, light = _TULIPS[kind % len(_TULIPS)]
    return (f'<g fill="{dark}" stroke="#7a3a3a" stroke-opacity=".2">{TULIP}</g>'
            f'<path fill="{light}" d="M0-45C22-16 21 20 0 35C-21 20-22-16 0-45Z"/>')


def _egg(shell_color: str, trim: str) -> str:
    return (f'<g fill="{shell_color}">{EGG}</g><path d="M-33-4L-22-15-11-4 0-15 11-4 22-15 33-4" fill="none" stroke="{trim}" stroke-width="6"/>'
            f'<g fill="{trim}">' + "".join(f'<circle cx="{x}" cy="{y}" r="4.5"/>' for x, y in ((-24, 14), (-8, 14), (8, 14), (24, 14), (-14, 30), (0, 30), (14, 30)))
            + "</g>")


_EGGS = (("#ffb7c5", "#fff"), ("#ffe08f", "#ef7f9a"), ("#d5efe0", "#f0a24f"), ("#fff4e6", "#5fb0ba"))


def _blossom(x: float, y: float, size: float) -> str:
    return _bloom(x, y, size, 5, 46, 21, ("#ffd3dc", "#ffe6ea"), '<circle r="10" fill="#e87f98"/><circle r="4" fill="#ffe19a"/>')


def blossoms() -> str:
    petals = "".join(f'<ellipse cy="-26" rx="17" ry="23" transform="rotate({k * 72})"/>' for k in range(5))
    return _drift(petals, ("#ffd3dc", "#fff", "#ffb7c5", "#bfe6e8", "#1f5f6d"), "#fff")


_HAT = """<g transform="rotate(-10 236 90)"><path d="M150 100 L246 -128 L330 100 Z" fill="url(#hat)"/>
<g stroke="#b9525f" stroke-width="13" fill="none"><path d="M172 48 L262 100"/><path d="M196 -10 L308 54"/><path d="M220 -66 L284 -26"/></g>
<rect x="138" y="86" width="204" height="26" rx="13" fill="#b9525f"/>
<g fill="#fff6e6"><circle cx="246" cy="-132" r="24"/><circle cx="228" cy="-150" r="13"/><circle cx="264" cy="-150" r="13"/><circle cx="224" cy="-122" r="13"/><circle cx="268" cy="-120" r="13"/></g></g>"""


def lucy(css: str, hat: str = _HAT, trim: str = "#f0cd87") -> str:
    """Lucy in her party hat, or whatever `hat` is. The photo travels inside the page: a file:// image
    from another folder draws nothing on a Lucy (2026-11-01)."""
    img = "data:image/png;base64," + base64.b64encode(PHOTO_FILE.read_bytes()).decode()
    return (f'<svg class="lucy" style="{css}" viewBox="-24 -190 512 700"><defs>'
            '<linearGradient id="hat" x2="1" y2="1"><stop stop-color="#fff1d6"/>'
            '<stop offset="1" stop-color="#e2b35c"/></linearGradient>'
            '<clipPath id="rd"><circle cx="232" cy="232" r="232"/></clipPath></defs>'
            '<circle cx="232" cy="232" r="246" fill="none" stroke="' + trim + '" stroke-width="12"/>'
            f'<image href="{img}" width="464" height="464" clip-path="url(#rd)"/>{hat}'
            '<g transform="translate(232 474)"><path fill="' + trim + '" d="M0 0C-34-46-92-30-80 4-70 32-26 '
            '20 0 0ZM0 0C34-46 92-30 80 4 70 32 26 20 0 0Z"/><circle r="16" fill="#b9525f"/></g></svg>')


# Each theme has its own flowers AND leaves (Megan 2026-12-30: "we should do
# different florals each theme"): (leaf colors, stem, leaf shape, how many).
EUCALYPTUS = (("#a9ba9f", "#8ea384", "#dfc07d"), "#e9cc90", "round", 1)
ROSE_LEAF = (("#5d8a5a", "#7da574", "#3f6b45"), "#48703f", "pointed", .8)
FERN = (("#8fd19c", "#5fb279", "#b9e3b4"), "#a5d6a0", "fern", 1.9)


def _leaf(shape: str, size: float) -> str:
    if shape == "round":
        return f'<ellipse cx="{size * 1.05:.1f}" rx="{size:.1f}" ry="{size * .68:.1f}"'
    long, wide = (size * 2.3, size * .95) if shape == "pointed" else (size * 2.5, size * .42)
    return f'<path d="M0 0Q{long * .45:.1f} {-wide:.1f} {long:.1f} 0Q{long * .45:.1f} {wide:.1f} 0 0Z"'


def _sprig(side: str, flowers: str = "", leaves: tuple = EUCALYPTUS) -> str:
    """Two branches reaching in from a top corner, flowers where they meet."""
    (greens, stem, shape, many), out = leaves, []
    for (x0, y0), (x1, y1), (x2, y2), n in (((-10, 10), (190, 20), (400, 96), 12), ((-10, -10), (60, 130), (150, 250), 8)):
        n = round(n * many)
        out.append(f'<path d="M{x0} {y0}Q{x1} {y1} {x2} {y2}" fill="none" stroke="{stem}" stroke-width="3"/>')
        for k in range(1, n + 1):
            u = k / n
            x = (1 - u) ** 2 * x0 + 2 * u * (1 - u) * x1 + u * u * x2
            y = (1 - u) ** 2 * y0 + 2 * u * (1 - u) * y1 + u * u * y2
            a = math.degrees(math.atan2((1 - u) * (y1 - y0) + u * (y2 - y1), (1 - u) * (x1 - x0) + u * (x2 - x1)))
            for s in (-1, 1):
                out.append(f'{_leaf(shape, 25 - 12 * u)} fill="{greens[(k + s) % 3]}" fill-opacity=".92" '
                           f'transform="translate({x:.1f} {y:.1f}) rotate({a + 58 * s:.1f})"/>')
    flip = "left:0" if side == "left" else "right:0;transform:scaleX(-1)"
    return f'<svg class="gar" style="{flip}" viewBox="0 0 440 280">{"".join(out)}{flowers}</svg>'


def _bloom(x: int, y: int, size: float, petals: int, long: float, wide: float, colors: tuple, middle: str) -> str:
    """A flat open flower: petals round a middle."""
    ring = "".join(f'<ellipse cx="{long * .62:.1f}" rx="{long * .5:.1f}" ry="{wide}" fill="{colors[k % len(colors)]}" stroke="#7a5a3a" '
                   f'stroke-opacity=".18" transform="rotate({360 / petals * k:.0f})"/>' for k in range(petals))
    return f'<g transform="translate({x} {y}) scale({size})">{ring}{middle}</g>'


# New Year's: white anemones with dark eyes, and sprays of gold berries.
_EYE = ('<circle r="11" fill="#3d2b2b"/>' + "".join(
    f'<circle cx="{17 * math.cos(k * math.pi / 6):.1f}" cy="{17 * math.sin(k * math.pi / 6):.1f}" r="2.6" fill="#3d2b2b"/>' for k in range(12)))
ANEMONES = "".join(f'<g stroke="#d9a648" stroke-width="2.5" fill="#f0c766"><path d="M{x} {y}l{dx} {dy}"/><circle cx="{x + dx}" cy="{y + dy}" r="8" stroke="none"/></g>'
                   for x, y, dx, dy in ((190, 40, 40, 34), (190, 40, 58, 14), (200, 30, 66, -10), (60, 150, 42, 26), (60, 150, 30, 48), (60, 150, 6, 58))
                   ) + "".join(_bloom(x, y, k, 8, 46, 19, ("#fffdf8", "#fbeee2"), _EYE)
                               for x, y, k in ((176, 38, .62), (42, 136, .7), (108, 68, .92), (36, 34, 1.1)))
# St. Patrick's: white daisies tucked in with the shamrocks, over fern.
DAISIES = "".join(_bloom(x, y, k, 15, 46, 7.5, ("#ffffff", "#f4f7ea"), '<circle r="14" fill="#f0c44c"/><circle r="8" fill="#dda52f"/>')
                  for x, y, k in ((178, 40, .7), (44, 142, .76), (40, 38, 1.15)))


# Spring: a cherry branch in blossom with tulips at the corner.
CHERRY = (("#9cc88a", "#7fb374", "#c3dda6"), "#7d5340", "pointed", .5)
SPRING_FLOWERS = "".join(_blossom(x, y, k) for x, y, k in (
    (246, 46, .44), (300, 62, .38), (352, 76, .32), (394, 94, .26), (84, 176, .4), (116, 214, .32), (148, 248, .26))
    ) + "".join(f'<g transform="translate({x} {y}) rotate({a}) scale({k})"><path d="M0 30V120" stroke="#6fa765" stroke-width="7"/>{_tulip(c)}</g>'
                for x, y, a, k, c in ((184, 54, 112, .95, 1), (56, 138, 160, .95, 3), (122, 104, 134, 1.2, 0), (56, 52, 134, 1.05, 2)))


def _corners(flowers: str, leaves: tuple, left: bool) -> str:
    return (_sprig("left", flowers, leaves) if left else "") + _sprig("right", flowers, leaves)


def greenery(left: bool = True, now: Optional[float] = None) -> str:
    """The same flowers on every screen, theirs for the season; every day it is
    the plain eucalyptus, like the plants in their office."""
    if now is not None and is_valentine(dt.date.fromtimestamp(now)):
        return hearts() + _corners(ROSES, ROSE_LEAF, left)
    if now is not None and is_patrick(dt.date.fromtimestamp(now)):
        return shamrocks() + _corners(_SHAM_CORNER + DAISIES, FERN, left)
    if now is not None and is_spring(dt.date.fromtimestamp(now)):
        return blossoms() + _corners(SPRING_FLOWERS, CHERRY, left)
    new = now is None or is_new_year(dt.date.fromtimestamp(now))
    return sparkle() + _corners(ANEMONES if new else "", EUCALYPTUS, left)


def sparkle() -> str:
    """Gold lights out of focus and twinkling stars, behind everything."""
    r = random.Random(27)
    lights = "".join(
        f'<i class="bk" style="left:{r.uniform(-3, 98):.1f}%;top:{r.uniform(-5, 95):.1f}%;'
        f'width:{(w := r.randint(40, 190))}px;height:{w}px;opacity:{r.uniform(.35, .9):.2f}"></i>' for _ in range(34))
    stars = "".join(
        f'<svg class="sp" style="left:{r.uniform(1, 97):.1f}%;top:{r.uniform(1, 96):.1f}%;width:{r.randint(14, 40)}px;'
        f'animation-delay:-{r.uniform(0, 3):.1f}s" viewBox="-10 -10 20 20"><path fill="#fff3d6" '
        'd="M0-10Q1-1 10 0 1 1 0 10-1 1-10 0-1-1 0-10Z"/></svg>' for _ in range(46))
    return lights + stars


def confetti(n: int) -> str:
    r = random.Random(2027)     # same scatter every rewrite, so no jump
    colors = ("#f3d490", "#fff3d6", "#f7c9c4", "#e2b35c", "#b9c9ae")
    return "".join(
        f'<i class="cf" style="left:{r.random() * 100:.1f}%;background:{r.choice(colors)};'
        f'width:{r.randint(8, 15)}px;height:{r.randint(12, 24)}px;'
        f'animation-duration:{r.uniform(9, 18):.1f}s;animation-delay:-{r.uniform(0, 18):.1f}s"></i>'
        for _ in range(n))


def burst(x: int, y: int, size: int, color: str, delay: float) -> str:
    rays = "".join(
        f'<g transform="rotate({k * 22.5})"><path d="M0 -26V{-100 if k % 2 else -74}"/>'
        f'<circle cy="{-114 if k % 2 else -86}" r="5" fill="{color}" stroke="none"/></g>'
        for k in range(16))
    return (f'<svg class="fw" style="left:{x}px;top:{y}px;width:{size}px;height:{size}px;'
            f'animation-delay:{delay}s" viewBox="-125 -125 250 250"><g stroke="{color}" '
            f'stroke-width="4" stroke-linecap="round">{rays}</g></svg>')


def shell(title: str, body: str, css: str = "", refresh: int = 60, behind: str = "",
          now: Optional[float] = None) -> str:
    # Every page reloads each minute: at 10 a changed Lucy 5 kept its old balloons up
    # long after the new page was written (Megan 2026-12-30: "just 20 and not 2027").
    if now is not None and is_valentine(dt.date.fromtimestamp(now)):
        css += VAL_CSS
    if now is not None and is_patrick(dt.date.fromtimestamp(now)):
        css += PAT_CSS
    if now is not None and is_spring(dt.date.fromtimestamp(now)):
        css += SPR_CSS
    return (f'<!doctype html><html><head><meta charset="utf-8">'
            f'<meta http-equiv="refresh" content="{refresh}"><title>{title}</title>'
            f'<style>{CSS}{css}</style></head><body>{behind}'
            f'<div id="stage">{body}</div>{FIT}</body></html>')


def stopped(now: float, after: int = 600) -> str:
    """The "this screen stopped updating" line every live screen carries."""
    return ('<span class="stale" id="s"> &middot; THIS SCREEN STOPPED UPDATING</span>'
            f'<script>if(Date.now()-{int(now * 1000)}>{after * 1000})'
            'document.getElementById("s").style.display="inline"</script>')


def clock_text(ts: float) -> str:
    t = dt.datetime.fromtimestamp(ts)
    return f"{t.hour % 12 or 12}:{t.minute:02d}"


# --- Lucy 1: the countdown --------------------------------------------------

def countdown_page(today: dt.date) -> str:
    """Counts to midnight Central and flips by itself, no tick needed. The
    fireworks keep off the numbers."""
    year = coming_year(today)
    body = (burst(1590, 760, 260, "#fff3e0", 1.7) + burst(900, 800, 220, "#ffe0a0", 2.4)
            + lucy("left:150px;top:90px;height:900px") + f"""
<div id="r"><h1 class="pre">New Year&rsquo;s in</h1><div class="count"><div><b id="h"></b>hours</div>
<div><b id="m"></b>minutes</div><div><b id="sec"></b>seconds</div></div>
<h1 class="post">Happy<br>New Year</h1><div class="yr">{year}</div></div>
<script>var T=Date.parse("{year}-01-01T00:00:00-06:00");function p(n){{return String(n).padStart(2,"0")}}
function g(i){{return document.getElementById(i)}}
function tick(){{var l=Math.max(0,Math.ceil((T-Date.now())/1000));g("r").className=l?"":"mid";
g("h").textContent=p(Math.floor(l/3600));g("m").textContent=p(Math.floor(l/60)%60);g("sec").textContent=p(l%60)}}
tick();setInterval(tick,250)</script>""")
    css = """#r{position:absolute;left:840px;top:270px;width:1000px;text-align:center}
.pre{font-size:120px;white-space:nowrap} .post{font-size:180px;line-height:1.05} .post,.yr{display:none}
.yr{font:400 230px/1.2 Didot,Georgia,serif;color:#fff;text-shadow:0 4px 12px #6b1f2e88} .count{display:flex;gap:34px;justify-content:center;margin-top:40px;font-size:34px;color:var(--pale)}
.count b{display:block;min-width:250px;font-size:180px;line-height:1.25;color:#fff;text-shadow:0 4px 12px #6b1f2e88;font-family:Didot,Georgia,serif;font-weight:400;font-variant-numeric:lining-nums tabular-nums}
.mid .post,.mid .yr{display:block} .mid .pre,.mid .count{display:none} #r.mid{top:170px}"""
    return shell("Happy New Year", body, css, behind=greenery() + confetti(46))


# --- Lucy 1, Jan 16 to Feb 14: days to Valentine's ---------------------------

_BOPPERS = f"""<g fill="none" stroke="#fff" stroke-width="9" stroke-linecap="round"><path d="M92 58A220 220 0 0 1 372 58"/><path d="M150 24Q132-50 104-84"/><path d="M314 24Q332-50 360-84"/></g>
<g fill="#ff4d6d" stroke="#fff" stroke-width="4"><path transform="translate(98 -112) rotate(-14)" d="{HEART}"/><path transform="translate(366 -112) rotate(14)" d="{HEART}"/></g>"""


def falling_hearts(n: int) -> str:
    r = random.Random(214)      # same scatter every rewrite, so no jump
    colors = ("#ffc4cc", "#fff", "#ff8ba0", "#ffd9dd")
    return "".join(
        f'<svg class="cf" style="left:{r.random() * 100:.1f}%;width:{r.randint(18, 40)}px;'
        f'animation-duration:{r.uniform(10, 19):.1f}s;animation-delay:-{r.uniform(0, 19):.1f}s" '
        f'viewBox="-52 -44 104 98"><path fill="{r.choice(colors)}" d="{HEART}"/></svg>' for _ in range(n))


DAYS_CSS = """#r{position:absolute;left:840px;top:200px;width:1000px;text-align:center} .pre{font-size:104px;white-space:nowrap} .day{font-size:190px;line-height:1.08;margin-top:-10px}
#r b{display:block;font:400 420px/1.05 Didot,Georgia,serif;color:#fff;text-shadow:0 6px 18px #4d071899} #r p{margin:0;font-size:52px;color:var(--pale)}"""

_TOP_HAT = """<g transform="rotate(-9 236 60)"><path d="M118 62L104-128Q232-160 360-128L346 62Z" fill="#2f8f5b"/><path d="M104-128Q232-160 360-128Q232-100 104-128Z" fill="#237347"/>
<path d="M114 8Q232 34 350 8L346 62Q232 88 118 62Z" fill="#17402b"/><rect x="192" y="8" width="80" height="70" rx="10" fill="none" stroke="#f0cd87" stroke-width="13"/>
<path d="M30 62Q232 128 434 62Q420 112 232 122Q44 112 30 62Z" fill="#2f8f5b"/></g>"""
_COIN = ('<circle r="42" fill="#e2b35c"/><circle r="32" fill="#f6d88f"/>'
         f'<g fill="#c98f35" transform="scale(.5)">{SHAMROCK}</g>')


def falling_luck(n: int) -> str:
    """Gold coins and shamrocks."""
    r = random.Random(317)      # same scatter every rewrite, so no jump
    return "".join(
        f'<svg class="cf" style="left:{r.random() * 100:.1f}%;width:{r.randint(22, 46)}px;'
        f'animation-duration:{r.uniform(10, 19):.1f}s;animation-delay:-{r.uniform(0, 19):.1f}s" viewBox="-52 -52 104 104">'
        + (_COIN if k % 2 else f'<g fill="{r.choice(("#a9e0b8", "#dff3d9"))}">{SHAMROCK}</g>') + "</svg>" for k in range(n))


def patrick_page(today: dt.date) -> str:
    left = (dt.date(today.year, 3, 17) - today).days
    words = (f'<h1 class="pre">St. Patrick&rsquo;s Day in</h1><b>{left}</b><p>{"day" if left == 1 else "days"}</p>' if left
             else '<h1 class="day">Happy<br>St. Patrick&rsquo;s<br>Day</h1>')
    now = dt.datetime.combine(today, dt.time(12)).timestamp()
    return shell("Happy St. Patrick's Day", lucy("left:150px;top:90px;height:900px", _TOP_HAT).replace('r="16" fill="#b9525f"', 'r="16" fill="#2b7d52"') + f'<div id="r">{words}</div>',
                 DAYS_CSS, behind=greenery(now=now) + falling_luck(26), now=now)


_EARS = "".join(f'<g transform="translate({x} -58) rotate({a})"><ellipse rx="46" ry="122" fill="#fffaf5"/><ellipse cy="12" rx="23" ry="88" fill="#ffb7c5"/></g>'
                for x, a in ((160, -12), (304, 12))) + '<path d="M92 62A220 220 0 0 1 372 62" fill="none" stroke="#fffaf5" stroke-width="16" stroke-linecap="round"/>'
_CROWN = ('<path d="M52 96Q232-52 412 96" fill="none" stroke="#6fa765" stroke-width="12"/>'
          + "".join(f'<g transform="translate({x} {y}) rotate({a})" fill="#8fbf7a">{_leaf("pointed", 20)}/></g>'
                    for x, y, a in ((60, 88, 150), (118, 46, -120), (196, 22, -110), (268, 22, -70), (346, 46, -60), (404, 88, 30)))
          + "".join(f'<g transform="translate({x} {y}) rotate({a}) scale(1.05)">{_tulip(c)}</g>' for x, y, a, c in ((156, 12, -20, 1), (308, 12, 20, 3)))
          + "".join(_blossom(x, y, k) for x, y, k in ((72, 76, .85), (110, 44, .7), (232, 14, 1.15), (354, 44, .7), (392, 76, .85))))


def falling_spring(n: int, eggs: bool) -> str:
    r = random.Random(328)      # same scatter every rewrite, so no jump
    return "".join(
        f'<svg class="cf" style="left:{r.random() * 100:.1f}%;width:{r.randint(22, 46)}px;'
        f'animation-duration:{r.uniform(10, 19):.1f}s;animation-delay:-{r.uniform(0, 19):.1f}s" viewBox="-52 -52 104 104">'
        + (_egg(*_EGGS[k // 2 % 4]) if eggs and k % 2 else _blossom(0, 0, 1)) + "</svg>" for k in range(n))


def spring_page(today: dt.date) -> str:
    """Lucy 1: days to Easter in bunny ears, then a flower crown."""
    left, eggs = (easter(today.year) - today).days, is_easter(today)
    words = ('<h1 class="day" style="margin-top:100px">Happy<br>Spring</h1>' if not eggs
             else f'<h1 class="pre">Easter in</h1><b>{left}</b><p>{"day" if left == 1 else "days"}</p>' if left
             else '<h1 class="day" style="margin-top:100px">Happy<br>Easter</h1>')
    now = dt.datetime.combine(today, dt.time(12)).timestamp()
    pic = lucy("left:150px;top:90px;height:900px", _EARS if eggs else _CROWN, "#ffd3dc").replace('r="16" fill="#b9525f"', 'r="16" fill="#e87f98"')
    return shell("Happy Easter" if eggs else "Happy Spring", pic + f'<div id="r">{words}</div>', DAYS_CSS,
                 behind=greenery(now=now) + falling_spring(26, eggs), now=now)


def valentine_page(today: dt.date) -> str:
    left = (dt.date(today.year, 2, 14) - today).days
    words = (f'<h1 class="pre">Valentine&rsquo;s Day in</h1><b>{left}</b><p>{"day" if left == 1 else "days"}</p>' if left
             else '<h1 class="day">Happy<br>Valentine&rsquo;s<br>Day</h1>')
    body = lucy("left:150px;top:90px;height:900px", _BOPPERS, "#ffc4cc") + f'<div id="r">{words}</div>'
    now = dt.datetime.combine(today, dt.time(12)).timestamp()
    return shell("Happy Valentine's Day", body, DAYS_CSS, behind=greenery(now=now) + falling_hearts(26), now=now)


# --- Lucy 5, Jan 16 to Feb 14 (Megan picked it, 2026-12-29) -----------------

# <br> only where the line should turn; every one has to fit the letter.
NOTES = (
    "You make every<br>door look easy.", "I&rsquo;d knock every door<br>with you.",
    "You had me at<br>&ldquo;Sale!&rdquo;", "Every no gets you<br>closer to a yes.",
    "I&rsquo;m your<br>biggest fan.", "You&rsquo;re my<br>favorite notification.",
    "One more door?<br>For me?", "This team has<br>my whole heart.",
    "You light up<br>my sales board.", "Drink some water.<br>I worry about you.",
    "I saw that sale.<br>I&rsquo;m still smiling.", "Roses are red.<br>Go get that yes.",
    "Good things happen<br>when you show up.", "I&rsquo;d fetch<br>anything for you.",
    "You make hard days<br>look good.", "I believe in you.<br>Paws down.",
    "Somebody out there<br>is waiting to say yes.", "You&rsquo;re the reason<br>my tail wags.",
    "Be proud of<br>today.", "My heart skips<br>when you hit your goal.",
    "Teamwork looks<br>so good on you.", "You&rsquo;re my<br>best sale ever.",
    "Keep going.<br>I&rsquo;m right here.")


def note_for(now: float) -> str:
    """A new one every hour, in order, so none repeats within a day."""
    t = dt.datetime.fromtimestamp(now)
    return NOTES[(t.toordinal() * 24 + t.hour) % len(NOTES)]


def love_note_page(now: float) -> str:
    body = f"""<h1>{hny(now)}Love Notes from Lucy</h1><svg class="env" viewBox="0 -90 1400 830">
<path d="M0 250L672 -70Q700 -84 728 -70L1400 250V740H0Z" fill="#e2788c"/><rect x="110" y="0" width="1180" height="600" rx="14" fill="#fffaf3"/>
<path d="M0 250L640 590H760L1400 250V712Q1400 740 1372 740H28Q0 740 0 712Z" fill="#ffc4cc"/>
<path d="M8 732L664 486Q700 472 736 486L1392 732Q1386 740 1372 740H28Q14 740 8 732Z" fill="#ffb3c0"/>
<g transform="translate(700 560) scale(1.35)"><path d="{HEART}" fill="#cf2849"/></g></svg>
<div class="ltr"><p>{note_for(now)}</p>Love, Lucy</div><div class="note">{stopped(now)}</div>"""
    css = """.env{position:absolute;left:280px;top:200px;width:1360px;filter:drop-shadow(0 20px 26px #4d071899)}
.ltr{position:absolute;left:400px;top:316px;width:1120px;text-align:center;font-size:36px;color:var(--soft)}
.ltr p{margin:0 0 16px;font:400 88px/1.14 Didot,"Bodoni 72",Georgia,serif;color:#8c1230;white-space:nowrap} .note{bottom:22px}"""
    return shell("Love Notes", body, css, behind=greenery(now=now), now=now)


# --- Lucy 5, Feb 15 to Mar 17: the pot of gold ------------------------------

def pot_page(data: Optional[dict], goal: Optional[int], now: float) -> str:
    """Fills with today's org sales; full = the same weekday last week. No goal
    read = a full pot that makes no claim about last week."""
    head = f"<h1>{hny(now)}Pot of Gold</h1>"
    if data is None:
        return shell("Pot of Gold", f'{head}<div class="msg">Can&rsquo;t read sales right now</div>'
                     f'<div class="note">checked {clock_text(now)}{stopped(now)}</div>',
                     SALES_CSS, behind=greenery(now=now), now=now)
    total, day = sum(data["got"].values()), dt.date.fromtimestamp(now).strftime("%A")
    pct = min(1, total / goal) if goal else 1
    if not goal:
        words = "sales across the org today"
    elif total >= goal:
        words = f"sales today. We passed last {day}&rsquo;s {goal:,}!"
    else:
        words = f"sales today. The pot is full at {goal:,}, what we did last {day}"
    late = " &middot; can&rsquo;t read newer numbers right now" if now - data["at"] > SALES_LATE else ""
    y, r = 92 - pct * 124, random.Random(5)
    gold = f'<rect x="-120" y="{y + 6:.1f}" width="240" height="200" fill="#e2b35c"/>' + "".join(
        f'<g transform="translate({x + r.uniform(-4, 4):.1f} {y + 8 + row * 15 + r.uniform(-4, 4):.1f}) rotate({r.randint(-30, 30)}) scale(.3)">{_COIN}</g>'
        for row in range(9) for x in range(-104 + row % 2 * 9, 112, 18)) if total else ""
    pot = "M-88-40C-124 30-92 92 0 92C92 92 124 30 88-40Z"
    bow = "".join(f'<path d="M-{a} 96A{a} {a} 0 0 1 {a} 96" stroke="{c}"/>' for a, c in
                  ((228, "#ee9aa0"), (212, "#f3bf8e"), (196, "#f3dc96"), (180, "#a9d9ae"), (164, "#9cc7d8")))
    body = f"""{head}<svg class="pot" viewBox="-240 -140 480 262"><defs><clipPath id="k"><path d="{pot}"/></clipPath></defs>
<g fill="none" stroke-width="16.5" opacity=".8">{bow}</g><path d="M-62 84L-74 112H-52L-40 90ZM62 84L74 112H52L40 90Z" fill="#17302a"/>
<path d="{pot}" fill="#17302a"/><g clip-path="url(#k)">{gold}</g><path d="{pot}" fill="none" stroke="#17302a" stroke-width="9"/>
<rect x="-104" y="-56" width="208" height="24" rx="12" fill="#214139"/><text y="50" text-anchor="middle">{total:,}</text></svg>
<div class="cap">{words}</div><div class="note">as of {clock_text(data["at"])}{late}{stopped(now)}</div>"""
    css = """.pot{position:absolute;left:260px;top:185px;width:1400px;filter:drop-shadow(0 14px 20px #06311b88)}
.pot text{font:400 74px Didot,"Bodoni 72",Georgia,serif;fill:#fff;paint-order:stroke;stroke:#17302a;stroke-width:7px;stroke-linejoin:round}
.cap{position:absolute;left:0;right:0;top:958px;text-align:center;font-size:40px;color:#fff} .note{bottom:16px}"""
    return shell("Pot of Gold", body, css, now=now,
                 behind=greenery(now=now) + (falling_luck(44) if goal and total >= goal else ""))


# --- Lucy 5, Mar 18 to Apr 30: the sales garden ------------------------------

def garden_page(data: Optional[dict], now: float) -> str:
    """A tulip for each of today's top 8 owners; the taller, the more sales."""
    owners = [(n, v) for n, v in ((data or {}).get("got") or {}).items() if v > 0]
    top = sorted(owners, key=lambda kv: (-kv[1], kv[0]))[:8]
    sub = f'<div class="sub"><b>{sum(v for _, v in owners):,}</b> sales across the org today</div>' if top else ""
    out, each = [], 220
    for k, (name, v) in enumerate(top):
        x, tall = 960 + (k - (len(top) - 1) / 2) * each, 170 + 310 * v / top[0][1]
        y = 850 - tall
        out.append(f'<g class="sway" style="animation-delay:-{k * .7:.1f}s"><path d="M{x:.0f} 900V{y + 60:.0f}" stroke="#4f8f52" stroke-width="13"/>'
                   f'<path d="M{x:.0f} 890Q{x - 70:.0f} 840 {x - 62:.0f} 745Q{x - 8:.0f} 800 {x:.0f} 890ZM{x:.0f} 890Q{x + 70:.0f} 850 {x + 66:.0f} 775Q{x + 8:.0f} 815 {x:.0f} 890Z" fill="#6fae66"/>'
                   f'<g transform="translate({x:.0f} {y + 24:.0f}) scale(2.15)">{_tulip(k)}</g>'
                   f'<text x="{x:.0f}" y="{y + 50:.0f}">{v}</text></g>')
    names = "".join(f'<div style="left:{960 + (k - (len(top) - 1) / 2) * each - 104:.0f}px">{html.escape(n)}</div>' for k, (n, _) in enumerate(top))
    if top:
        note = f"as of {clock_text(data['at'])}"
        if now - data["at"] > SALES_LATE:
            note += " &middot; can&rsquo;t read newer numbers right now"
        msg = ""
    else:
        words = "Can&rsquo;t read sales right now" if data is None else "No sales in yet today"
        msg, note = f'<div class="msg">{words}</div>', f"checked {clock_text(now)}"
    body = f"""<h1>{hny(now)}Sales Garden</h1>{sub}{msg}<svg class="gdn" viewBox="0 0 1920 1080"><path d="M-900 905Q960 790 2820 905V1500H-900Z" fill="#7dba6f"/>
{"".join(out)}<path d="M-900 925Q960 835 2820 925V1500H-900Z" fill="#4f8f52"/></svg><div class="nms">{names}</div>
<div class="note">{note}{stopped(now)}</div>"""
    css = SALES_CSS + """.sub{position:absolute;left:0;right:0;top:180px;text-align:center;font-size:40px;color:var(--pale)} .sub b{color:#fff;font-size:56px}
.gdn{position:absolute;inset:0;width:1920px;height:1080px;overflow:visible} .gdn text{font:400 62px Didot,"Bodoni 72",Georgia,serif;fill:#4a2a2f;text-anchor:middle}
.sway{animation:sway 6s ease-in-out infinite alternate;transform-box:fill-box;transform-origin:50% 100%} @keyframes sway{from{transform:rotate(-1.3deg)}to{transform:rotate(1.3deg)}}
.nms div{position:absolute;top:908px;width:208px;text-align:center;font-size:29px;line-height:1.15;color:#fff} .note{bottom:26px;color:#fff}"""
    return shell("Sales Garden", body, css, behind=greenery(now=now), now=now)


# --- Lucy 5 through Jan 1: the balloons -------------------------------------

def balloons_page(digits: str) -> str:
    """The whole year in gold foil and champagne balloons, on Lucy 5."""
    body = (burst(430, 10, 240, "#ffe0a0", .2) + burst(1250, 10, 240, "#fff3e0", 1.1)
            + burst(1610, 800, 250, "#fff3e0", 2) + burst(60, 800, 250, "#ffe0a0", 2.7)
            + '<div class="bal">' + "".join(
                f'<b class="{"pearl" if k % 2 else "gold"}" style="animation-delay:-{k * 1.3}s">{c}</b>' for k, c in enumerate(digits))
            + "</div>")
    css = """.bal{position:absolute;inset:0;display:flex;justify-content:center;align-items:center;gap:6px}
.bal b{font:900 740px/1 "Arial Rounded MT Bold",Arial,sans-serif;
-webkit-background-clip:text;background-clip:text;color:transparent;filter:drop-shadow(0 18px 24px #6b1f2e88);animation:bob 5s ease-in-out infinite}
.gold{background-image:linear-gradient(135deg,#fff6da 6%,#f3cf7f 30%,#c98f35 58%,#ffe9b0 78%,#dca94e 96%)}
.pearl{background-image:linear-gradient(135deg,#ffffff 6%,#fde9dc 34%,#eeb9ae 60%,#fff8ee 80%,#f3cdbf 96%)}
@keyframes bob{50%{transform:translateY(-36px) rotate(2deg)}}"""
    return shell("Happy New Year", body, css, behind=greenery() + confetti(40))


# --- Lucy 6: the clock ------------------------------------------------------

def clock_page(now: float) -> str:
    """Lucy 6, all year: the time, big enough to read across the office. Only the
    colors and the line over it change with the holiday."""
    today = dt.date.fromtimestamp(now)
    light, deep, edge, sec, mark = (
        ("#fff", "#ff8fa3", "#ffe3e7", "#cf2849", "#cf2849") if is_valentine(today)
        else ("#fff1d0", "#d9a648", "#ffe9b0", "#2b7d52", "#2b7d52") if is_patrick(today)
        else ("#fff", "#f7a9bb", "#ffe6ea", "#e0708c", "#2f7f8d") if is_spring(today)
        else ("#fff1d0", "#d9a648", "#ffe9b0", "#cd6f79", "#c98f35"))
    marks = "".join(f'<rect x="-{w / 2}" y="-226" width="{w}" height="{h}" rx="{w / 2}" fill="{c}" transform="rotate({k * 6})"/>'
                    for k in range(60) for w, h, c in [(7, 22, mark) if k % 5 == 0 else (2.4, 10, "#cdb7a6")])
    nums = "".join(f'<text x="{172 * math.sin(math.radians(30 * n)):.1f}" y="{-172 * math.cos(math.radians(30 * n)) + 18:.1f}">{n}</text>'
                   for n in range(1, 13))
    body = f"""<svg class="clk" viewBox="-262 -262 524 524"><defs><linearGradient id="gd" x2="1" y2="1"><stop stop-color="{light}"/><stop offset=".5" stop-color="{deep}"/><stop offset="1" stop-color="{edge}"/></linearGradient></defs>
<circle r="248" fill="#fffdfa" stroke="url(#gd)" stroke-width="20"/>{marks}<g class="num">{nums}</g>
<g id="hh"><rect x="-7" y="-118" width="14" height="140" rx="7" fill="#4a372d"/></g><g id="mh"><rect x="-4.5" y="-196" width="9" height="222" rx="4.5" fill="#4a372d"/></g>
<g id="sh"><rect x="-1.5" y="-206" width="3" height="246" rx="1.5" fill="{sec}"/></g><circle r="13" fill="{mark}"/></svg>
<div class="dig"><div class="foil">{hny(now)}</div><div class="t foil"><b id="t"></b><small id="ap"></small></div><p id="d"></p></div>
<script>function tick(){{var d=new Date(),h=d.getHours(),m=d.getMinutes(),s=d.getSeconds();function g(i){{return document.getElementById(i)}}
function rot(i,a){{g(i).setAttribute("transform","rotate("+a+")")}}
g("t").textContent=(h%12||12)+":"+String(m).padStart(2,"0");g("ap").textContent=h<12?"AM":"PM";
g("d").innerHTML=d.toLocaleDateString("en-US",{{weekday:"long"}})+"<br>"+d.toLocaleDateString("en-US",{{month:"long",day:"numeric"}});
rot("hh",h%12*30+m/2);rot("mh",m*6+s/10);rot("sh",s*6)}}tick();setInterval(tick,250)</script>"""
    css = """.clk{position:absolute;left:110px;top:90px;width:900px;filter:drop-shadow(0 18px 26px #6b1f2e88)}
.num text{font:400 50px Didot,"Bodoni 72",Georgia,serif;fill:#4a372d;text-anchor:middle}
.dig{position:absolute;left:1050px;top:285px;width:820px;text-align:center} .dig .hny{font-size:34px}
.t{white-space:nowrap;font:400 270px/1.15 Didot,"Bodoni 72",Georgia,serif} .t b{font-weight:400} .t small{font-size:80px;margin-left:16px}
.dig p{margin:10px 0 0;font-size:60px;line-height:1.3;color:#fff}"""
    return shell("Clock", body, css, behind=greenery(now=now), now=now)


# --- Lucy 5: sales today ----------------------------------------------------

SALES_CSS = """.tot{position:absolute;left:70px;top:330px;width:640px;text-align:center;font-size:36px;color:var(--pale)}
.tot b{display:block;font:400 320px/1.15 Didot,Georgia,serif;color:#fff;text-shadow:0 4px 12px #6b1f2e88}
.sbs{position:absolute;left:760px;top:280px;width:1090px} .sb{display:flex;align-items:center;gap:24px;font-size:38px;height:92px;color:#fff}
.sb span{width:430px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .sb div{flex:1;height:34px;background:#ffffff40;border-radius:40px}
.sb i{display:block;height:100%;border-radius:40px;background:linear-gradient(90deg,#e2b35c,#fff0c8)} .sb b{width:80px;text-align:right}
.msg{position:absolute;left:0;right:0;top:440px;text-align:center;font-size:64px;color:#fff}"""


def _bars(owners: Dict[str, int], most_rows: int) -> str:
    top = sorted(owners.items(), key=lambda kv: (-kv[1], kv[0]))[:most_rows]
    most = max(1, top[0][1])
    return "".join(f'<div class="sb"><span>{html.escape(n)}</span><div><i style="width:'
                   f'{100 * v / most:.0f}%"></i></div><b>{v}</b></div>' for n, v in top if v)


def sales_page(data: Optional[dict], now: float, late: int = SALES_LATE, stop_after: int = 600,
               empty: str = "No sales in yet today") -> str:
    """Lucy 5, and Raf's Mac (icd_alerts/sales_screen.py)."""
    owners = (data or {}).get("got") or {}
    css = SALES_CSS
    if not owners:
        words = "Can&rsquo;t read sales right now" if data is None else empty
        body, note = f'<div class="msg">{words}</div>', f"checked {clock_text(now)}"
    else:
        body = (f'<div class="tot"><b>{sum(owners.values())}</b>sales across the org</div>'
                f'<div class="sbs">{_bars(owners, 7)}</div>')
        note = f"as of {clock_text(data['at'])}"
        if now - data["at"] > late:
            note += " &middot; can&rsquo;t read newer numbers right now"
    return shell("Sales Today", f'<h1>{hny(now)}Sales Today</h1>{body}<div class="note">{note}{stopped(now, stop_after)}</div>', css, behind=greenery(now=now), now=now)


# --- Lucy 2: coming up next, and who has an ECO problem -------------------------------------------------

# Jobs that keep a Lucy healthy, not work anyone waits for.
_CHORES = re.compile(r"watch|heartbeat|guard|selfheal|awake|holder|probe|autorenew|"
                     r"appstream-morning|auto-commit|archive|proof|catchup|backstop|triage|audit$")
_TOO_OFTEN = 40     # starts in a day; past this it is always running, not "next"
_NICE = {"day-orchestrator": "Morning reports", "owner-sales-hourly": "Owner sales texts",
         "owner-knocks-hourly": "Owner knocks texts", "rep-knock-breakdown": "Rep knock breakdown",
         "second-round-retention-hourly": "2nd round retention", "recruiting-day-texts": "Recruiting day texts",
         "bg-check-sync": "Background check sync", "obcl-ov-sweep": "Onboarding checklist sweep",
         "digi-docs-add": "Digi Docs", "apex-same-day": "New starts to Apex",
         "lineup-post": "Line up post", "stf-field-check-11pm": "STF field check",
         "daily-eod-appstream": "End of day AppStream", "org-board-slack": "Org Sales Board post",
         "recruiting-chain-1am": "Recruiting numbers", "recruiting-chain-1pm": "Recruiting numbers",
         "weather-6am": "Weather alert", "verizon-daily": "Verizon daily", "nico-roster": "Nico roster",
         "icd-onboarding": "ICD onboarding board", "call-list-to-2nd": "Call list to 2nd rounds",
         "interviewers-retention": "Interviewer retention", "blueink-completed-sweep": "Blue Ink completed docs",
         "blueink-docs-daily": "Blue Ink new start docs", "mind-map-daily": "Sales board mind map",
         "headshots-monday": "Headshots", "owner-comm-sheets": "Owner commission sheets"}
_CAPS = {"raf": "Raf", "nds": "NDS", "ov": "OV", "pnl": "P&L", "dd": "DD", "icd": "ICD",
         "b2b": "B2B", "ad": "Ad", "je": "JE", "rc": "RC", "eod": "End of day",
         "carlos": "Carlos", "sara": "SaraPlus", "slack": "Slack", "vantura": "Vantura", "dm": "DM"}


def job_name(label: str) -> str:
    key = label.replace("com.alphalete.", "")
    if key in _NICE:
        return _NICE[key]
    key = re.sub(r"-(mon|tue|wed|thu|fri|sat|sun|daily|hourly)$", "", key)
    words = [_CAPS.get(w, w) for w in key.split("-")]
    return words[0][:1].upper() + " ".join(words)[1:]


def starts(entries, now: dt.datetime, hours: int = 24) -> List[dt.datetime]:
    """When a launchd StartCalendarInterval goes off in the next `hours`. A field
    left out means "every", and Sunday is both 0 and 7, as launchd reads them."""
    entries = [entries] if isinstance(entries, dict) else entries or []
    end, out = now + dt.timedelta(hours=hours), set()
    for e in entries:
        if "Minute" not in e:
            continue
        for d in range((end.date() - now.date()).days + 1):
            day = now.date() + dt.timedelta(days=d)
            if (("Weekday" in e and e["Weekday"] % 7 != day.isoweekday() % 7)
                    or e.get("Day", day.day) != day.day or e.get("Month", day.month) != day.month):
                continue
            for h in ([e["Hour"]] if "Hour" in e else range(24)):
                t = dt.datetime.combine(day, dt.time(h, e["Minute"]))
                if now < t <= end:
                    out.add(t)
    return sorted(out)


def upcoming(now: Optional[dt.datetime] = None, folder: Optional[Path] = None,
             limit: int = 8) -> List[dict]:
    """This Lucy's next jobs, read off the timers actually installed on her."""
    now, out = now or dt.datetime.now(), []
    for f in sorted((folder or AGENTS_DIR).glob("com.alphalete.*.plist")):
        try:
            job = plistlib.loads(f.read_bytes())
            label = job.get("Label") or f.stem
            times = starts(job.get("StartCalendarInterval"), now)
        except Exception:  # noqa: BLE001 -- one odd file never blanks the list
            continue
        if times and len(times) <= _TOO_OFTEN and not job.get("Disabled") and not _CHORES.search(label):
            out.append({"at": times[0].timestamp(), "name": job_name(label)})
    return sorted(out, key=lambda x: (x["at"], x["name"]))[:limit]


def merge_next(fleet: Dict[str, dict], now: float, limit: int = 7) -> List[dict]:
    """Every Lucy's next jobs in one list; the same job at the same minute on
    several Lucys is one line."""
    rows = {}
    for machine, snap in fleet.items():
        for j in snap.get("next") or []:
            if j["at"] > now:
                rows.setdefault((j["at"], j["name"]), []).append(machine)
    out = []
    for (at, name), who in sorted(rows.items())[:limit]:
        who = sorted(set(who))
        out.append({"at": at, "name": name,
                    "who": who[0] if len(who) == 1 else f"{len(who)} Lucys"})
    return out


def _last_seen(stamp: str, now: float) -> str:
    """'2026-12-19 19:54' -> 'last sales reading Dec 19' (a time, if today)."""
    try:
        t = dt.datetime.strptime(stamp[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return "no sales reading yet"
    if t.date() == dt.date.fromtimestamp(now):
        return f"last sales reading {t.hour % 12 or 12}:{t.minute:02d}"
    return f"last sales reading {t.strftime('%b')} {t.day}"


def next_page(jobs: List[dict], eco: Optional[dict], now: float, count: Optional[dict] = None) -> str:
    """Lucy 2: how many offices are on Lucy ECO ("where the clock currently is", Megan
    2026-12-30; Lucy 6 is the clock), what runs next, and along the bottom the ICDs with an ECO
    problem (Megan 2026-12-29). eco=None = could not be read: says so."""
    rows = "".join(
        f'<div class="nx{" hot" if k == 0 else ""}"><b>{clock_text(j["at"])}</b>'
        f'<span>{html.escape(j["name"])}</span><small>{html.escape(j["who"])}</small></div>'
        for k, j in enumerate(jobs[:5])) or '<div class="nx"><span>Waiting to hear from the Lucys</span></div>'
    if eco is None:
        head, cards = "ICDs with ECO problems", '<div class="fine">Can&rsquo;t read the offices right now</div>'
    else:
        bad = eco["got"]
        head = f"ICDs with ECO problems ({len(bad)})" if bad else "ICDs with ECO problems"
        shown = bad if len(bad) <= 8 else bad[:7]
        cards = "".join(
            f'<div class="eco"><b>{html.escape(b["icd"])}</b><i>{html.escape(b["issue"])}</i>'
            f'<small>{_last_seen(b["last"], now)}</small></div>' for b in shown)
        if len(bad) > len(shown):
            cards += f'<div class="eco more">+ {len(bad) - len(shown)} more</div>'
        cards = f'<div class="ecos">{cards}</div>' if bad else '<div class="fine">Every office is good</div>'
        head += f' <small>checked {clock_text(eco["at"])}</small>'
        if now - eco["at"] > ECO_LATE:
            head += "<small>, can&rsquo;t read newer right now</small>"
    number = (f'<b>{count["got"]}</b><p>offices on<br>Lucy ECO</p>' if count
              else "<p>Can&rsquo;t read the<br>office count right now</p>")
    body = f"""<div class="cnt">{number}</div><h1>{hny(now)}Coming Up Next</h1><div class="next">{rows}</div>
<div class="btm"><h2>{head}</h2>{cards}</div><div class="note">{stopped(now)}</div>"""
    css = """.cnt{position:absolute;left:60px;top:60px;width:580px;height:574px;box-sizing:border-box;background:var(--card);border-radius:22px;display:flex;flex-direction:column;justify-content:center;text-align:center}
#stage>h1{left:700px;right:60px}
.cnt b{font:400 330px/.95 Didot,"Bodoni 72",Georgia,serif;font-variant-numeric:lining-nums;color:#a9566a} .cnt p{margin:14px 0 0;font-size:50px;line-height:1.15;font-weight:600}
.next{position:absolute;left:700px;top:206px;width:1160px}
.nx{display:flex;align-items:center;gap:26px;height:78px;padding:0 30px;border-radius:16px;margin-bottom:10px;background:var(--card);font-size:36px}
.nx b{width:130px;color:var(--sage)} .nx span{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .nx small{font-size:27px;color:var(--soft)}
.nx.hot{background:linear-gradient(90deg,#f0cd87,#fff0cc)} .nx.hot b,.nx.hot small{color:var(--ink)}
.btm{position:absolute;left:60px;right:60px;top:674px;bottom:34px;background:var(--card);border-radius:22px;padding:22px 30px}
.btm h2{margin:0 0 14px;font-size:36px} .btm h2 small{font-size:24px;color:var(--soft);font-weight:normal;margin-left:14px}
.ecos{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px} .eco{background:#f8e8e3;border-radius:14px;padding:10px 20px;height:118px;overflow:hidden}
.eco b,.eco i,.eco small{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .eco b{font-size:32px} .eco i{font-style:normal;font-size:21px;line-height:1.5;color:#b3122e} .eco small{font-size:21px;color:var(--soft);font-weight:normal}
.eco.more{display:grid;place-items:center;font-size:32px} .fine{font-size:44px;color:var(--sage);text-align:center;padding-top:60px} .note{bottom:4px}"""
    return shell("Coming Up Next", body, css, behind=greenery(left=False, now=now), now=now)   # the count sits in that corner


# --- Lucy 3: every Lucy's reports today ------------------------------------

# Six columns, every line in the color of what it is (Megan 2026-12-30, after trying
# panels: "I still like the 6 columns better. I just need to be able to see it or
# color code the lines better"). Blue = running, gold = left to run, green = done.
RUNS_CSS = """#stage>h1{left:40px;top:16px;text-align:left;font-size:58px;display:flex;align-items:baseline;gap:28px;flex-direction:row-reverse;justify-content:flex-end} .hny{font-size:22px}
.six{position:absolute;left:24px;right:24px;top:104px;bottom:42px;display:grid;gap:12px} .col{background:#fffdfa;border-radius:18px;color:#4a372d;padding:12px 12px 10px;overflow:hidden;min-width:0}
.col h2{margin:0 4px;font-size:32px;line-height:1.1} .cap{margin:9px 4px 4px;font-size:19px;font-weight:700;line-height:1.1;color:#6d5a4e}
.k{break-inside:avoid;border-radius:8px;padding:.2em .5em;margin-bottom:3px;line-height:1.16;overflow:hidden} .k b{font-weight:800} .one .k{white-space:nowrap;text-overflow:ellipsis}
.run .k{background:#2468ab;color:#fff;font-size:22px;border-radius:10px;padding:.35em .5em;display:flex;gap:8px;align-items:center} .run span{flex:1;min-width:0;overflow-wrap:anywhere} .run small{font-size:.8em;white-space:nowrap}
.run .k:before{content:"";flex:none;width:12px;height:12px;border-radius:50%;background:#fff;animation:pulse 1.2s ease-in-out infinite alternate} @keyframes pulse{to{opacity:.25}}
.left .k{background:#ffd978;color:#40290a;font-weight:700} .done .k{background:#d8eed8;color:#28553a;font-weight:600} .tight .k{padding:.06em .5em;margin-bottom:2px} .wide .left,.wide .done{column-count:2;column-gap:8px}
.quiet{margin:4px;font-size:19px;color:#8a6f60} .off{margin:14px 4px;font-size:24px;font-weight:700;color:#c4122f} .note{bottom:8px;font-size:20px}"""

# Left to run takes the largest text that still leaves every finished report showing.
_FIT_RUNS = """<script>document.querySelectorAll(".col").forEach(function(c){var l=c.querySelector(".left"),d=c.querySelector(".done"),L,D;
for(L=23;L>=12;L--)for(D=16;D>=12;D--){if(l){l.style.fontSize=L+"px";l.className=L<17?"left one":"left"}if(d){d.style.fontSize=D+"px";d.className=D<14?"done one tight":"done one"}
if(c.scrollHeight<=c.clientHeight)return}})</script>"""


def _tidy(name: str) -> str:
    """No long bracket at the end; the column is too narrow for it."""
    return re.sub(r"\s*\((?=[^)]{9,}\))[^)]*\)", "", name)


def _colored(names: List[str]) -> str:
    """The same name many times is one line with its count."""
    return "".join(f'<div class="k">{f"<b>{k}&times;</b> " if k > 1 else ""}{html.escape(_tidy(n))}</div>'
                   for n, k in Counter(names).items())


def runs_board(lucys: List[tuple], now: float) -> str:
    """Lucy 3: every Lucy's reports today. lucys = [(name, None or {running, left,
    done})]; None = no word from that Lucy, never "all done". No failed reports
    here: "I don't need the problems part as that's on lucy 4" (12/30)."""
    cols, widths = "", []
    for m, d in lucys:
        # Lucy 1 has twice the reports of anyone else: twice the width, so none are cut.
        wide = d is not None and len(set(d["left"])) + len(set(d["done"])) > 45
        widths.append("1.75fr" if wide else "1fr")
        cols += f'<div class="col{" wide" if wide else ""}"><h2>{html.escape(m)}</h2>'
        if d is None:
            cols += '<div class="off">No update from this Lucy</div></div>'
            continue
        cols += ('<div class="cap">Running now</div><div class="run">' + "".join(
            f'<div class="k"><span>{html.escape(_tidy(x["name"]))}</span><small>{x["time"]}</small></div>' for x in d["running"]) + "</div>"
            if d["running"] else '<div class="quiet">Nothing running</div>')
        for kind, title in (("left", "Left to run"), ("done", "Done")):
            if d[kind]:
                cols += (f'<div class="cap">{title} &middot; {len(d[kind])}</div>'
                         f'<div class="{kind}{" one" if kind == "done" else ""}">{_colored(d[kind])}</div>')
        cols += "</div>"
    body = (f'<h1>{hny(now)}Reports Today</h1><div class="six" style="grid-template-columns:{" ".join(f"minmax(0,{w})" for w in widths)}">{cols}</div>'
            f'<div class="note">updated {clock_text(now)}{stopped(now)}</div>' + _FIT_RUNS)
    return shell("Reports Today", body, RUNS_CSS, behind=greenery(left=False, now=now), now=now)


# --- Lucy 4: the alerts, as cards in columns --------------------------------

def day_glass(label: str, fixed: int, total: int) -> str:
    """One day's champagne glass: it fills as that day's alerts get fixed. A day
    with no alerts is a full glass."""
    pct = fixed / total if total else 1
    top, gid = 34 + (1 - pct) * 222, "g" + re.sub(r"\W", "", label)
    cup = "M38 30H122Q126 210 80 256Q34 210 38 30Z"
    wine = (f'<rect y="{top:.0f}" width="160" height="260" fill="#ecc987"/><rect y="{top:.0f}" width="160" '
            'height="12" fill="#fff3d1"/><g fill="#fff" opacity=".85"><circle class="bb" cx="70" cy="236" r="5"/>'
            '<circle class="bb" cx="88" cy="238" r="5" style="animation-delay:1.1s"/></g>') if pct else ""
    words = "none" if not total else "all fixed" if fixed == total else f"{fixed} of {total} fixed"
    return (f'<div class="dg"><svg viewBox="26 20 108 360"><defs><clipPath id="{gid}"><path d="{cup}"/></clipPath>'
            f'</defs><g clip-path="url(#{gid})"><rect width="160" height="260" fill="#ffffff55"/>{wine}</g>'
            f'<path d="{cup}M80 256V366M40 372H120" fill="none" stroke="#fff0dc" stroke-width="6" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg><div><b>{html.escape(label)}</b>{words}</div></div>')


def day_heart(label: str, fixed: int, total: int) -> str:
    """The champagne glass's Valentine's twin: a heart that fills the same way."""
    pct = fixed / total if total else 1
    top, gid = -42 + (1 - pct) * 92, "h" + re.sub(r"\W", "", label)
    words = "none" if not total else "all fixed" if fixed == total else f"{fixed} of {total} fixed"
    return (f'<div class="dg"><svg viewBox="-55 -47 110 102" style="height:104px"><defs><clipPath id="{gid}">'
            f'<rect x="-60" y="{top:.0f}" width="120" height="120"/></clipPath></defs>'
            f'<path d="{HEART}" fill="#ffffff38"/><path d="{HEART}" fill="#ffc4cc" clip-path="url(#{gid})"/>'
            f'<path d="{HEART}" fill="none" stroke="#fff" stroke-width="4" stroke-linejoin="round"/></svg>'
            f'<div><b>{html.escape(label)}</b>{words}</div></div>')


def day_shamrock(label: str, fixed: int, total: int) -> str:
    """St. Patrick's twin of the champagne glass: a shamrock that fills with green."""
    pct = fixed / total if total else 1
    top, gid = -50 + (1 - pct) * 100, "c" + re.sub(r"\W", "", label)
    words = "none" if not total else "all fixed" if fixed == total else f"{fixed} of {total} fixed"
    return (f'<div class="dg"><svg viewBox="-54 -52 108 106" style="height:124px"><defs><clipPath id="{gid}">'
            f'<rect x="-60" y="{top:.0f}" width="120" height="130"/></clipPath></defs>'
            f'<g stroke="#f0cd87" stroke-width="7" stroke-linejoin="round">{SHAMROCK}</g><g fill="#1d5c3a">{SHAMROCK}</g>'
            f'<g clip-path="url(#{gid})" fill="#9fe0b0">{SHAMROCK}</g></svg>'
            f'<div><b>{html.escape(label)}</b>{words}</div></div>')


def day_spring(eggs: bool):
    """Spring's champagne glass: an egg that fills with color, a tulip after Easter."""
    outline, art = (EGG, _egg(*_EGGS[0])) if eggs else (
        f'<g transform="translate(0 -14) scale(.8)">{TULIP}</g>', f'<g transform="translate(0 -14) scale(.8)">{_tulip(0)}</g>')
    stem = "" if eggs else '<path d="M0 14V52" stroke="#a9dc9a" stroke-width="6"/><path fill="#a9dc9a" d="M0 50Q-30 42-30 16Q-4 24 0 50ZM0 50Q30 42 30 16Q4 24 0 50Z"/>'
    high, low = (-46, 48) if eggs else (-50, 14)

    def draw(label: str, fixed: int, total: int) -> str:
        pct = fixed / total if total else 1
        top, gid = low - pct * (low - high), "c" + re.sub(r"\W", "", label)
        words = "none" if not total else "all fixed" if fixed == total else f"{fixed} of {total} fixed"
        return (f'<div class="dg"><svg viewBox="-42 -52 84 106" style="height:134px"><defs><clipPath id="{gid}">'
                f'<rect x="-60" y="{top:.0f}" width="120" height="130"/></clipPath></defs>{stem}'
                f'<g stroke="#fff3e2" stroke-width="7" stroke-linejoin="round" fill="#1f5f6d">{outline}</g>'
                f'<g clip-path="url(#{gid})">{art}</g></svg>'
                f'<div><b>{html.escape(label)}</b>{words}</div></div>')
    return draw


def alerts_page(groups: Optional[List[tuple]], now: float, days: int,
                by_day: Optional[List[tuple]] = None) -> str:
    """run.page's alerts in a new layout (Megan 2026-12-29: "I still want this
    content on 4 but I don't like the layout / design"). groups = [(label, color,
    [{title, age, who}])], split by run.page so the two looks can't disagree.
    None = Slack could not be read: never drawn as all clear. by_day = [(label,
    fixed, total)], a champagne glass each (she asked for the glasses here)."""
    total = None if groups is None else sum(len(g[2]) for g in groups)
    foot = (f'<div class="note">#claudecorrections-and-requests &middot; last {days} days '
            f'&middot; updated {clock_text(now)}{stopped(now)}</div>')
    today = dt.date.fromtimestamp(now)
    day, name, reward, falling = (
        (day_heart, "Alerts That Need Love", "rains hearts", falling_hearts(40)) if is_valentine(today)
        else (day_shamrock, "Alerts That Need Luck", "rains gold", falling_luck(40)) if is_patrick(today)
        else (day_spring(is_easter(today)), "Spring Cleaning", "rains blossoms", falling_spring(40, is_easter(today))) if is_spring(today)
        else (day_glass, "New Year&rsquo;s Resolutions", "turns to fireworks", confetti(46)))
    glasses = ('<div class="glasses">' + "".join(day(*d) for d in by_day) + "</div>") if by_day else ""
    css = """.sub{position:absolute;left:0;right:0;top:172px;text-align:center;font-size:30px;color:var(--pale)} .sub b{color:#fff}
.glasses{position:absolute;left:60px;right:60px;bottom:116px;height:184px;display:grid;grid-auto-flow:column;grid-auto-columns:1fr}
.dg{display:flex;align-items:center;justify-content:center;gap:14px;font-size:22px;color:var(--pale)} .dg svg{height:184px} .dg div{width:118px} .dg b{display:block;font-size:30px;color:#fff}
.bb{animation:up 2.6s linear infinite} @keyframes up{to{transform:translateY(-150px);opacity:0}}
.cols{position:absolute;left:60px;right:60px;top:232px;bottom:328px;display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:26px}
.col{background:#fff6ecd9;border-radius:22px;padding:16px 20px;overflow:hidden}
.hd{display:flex;align-items:center;gap:14px;min-height:64px;font-size:30px;line-height:1.15;margin-bottom:10px} .hd span{flex:1}
.hd b{min-width:60px;height:60px;padding:0 14px;border-radius:40px;display:grid;place-items:center;font-size:36px;color:#fff}
.card{background:#fff;border-radius:14px;border-left:8px solid;padding:11px 18px;margin-bottom:12px;font-size:28px;line-height:1.25;display:flex;gap:16px;align-items:center}
.card>div{flex:1;min-width:0} .age{font-size:25px;color:var(--soft)}
.t{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.who{font-size:22px;color:var(--soft)}
.mid .card{font-size:25px;line-height:1.2;padding:8px 18px;margin-bottom:9px} .mid .w .t{-webkit-line-clamp:1}
.many .card{font-size:23px;padding:6px 16px;margin-bottom:7px} .many .t{-webkit-line-clamp:1} .many .who{font-size:18px} .many .age{font-size:21px}
.none,.more{text-align:center;font-size:28px;color:var(--soft);padding:8px}
.big{position:absolute;left:0;right:0;top:380px;text-align:center;font:400 170px/1.2 Didot,Georgia,serif} .note{bottom:36px} .big{color:#fff;text-shadow:0 4px 12px #6b1f2e88}"""
    title = f"<h1>{hny(now)}{name}</h1>"
    if groups is None:
        body = f'{title}<div class="big" style="font-size:96px">Can&rsquo;t read Slack right now</div>'
        return shell("Alerts", body + foot, css, behind=greenery(now=now), now=now)
    if not total:
        body = ((burst(120, 330, 420, "#ffe0a0", 0) + burst(1360, 330, 420, "#fff3e0", .9) if is_new_year(today) else "")
                + f'{title}<div class="big">All green</div>{glasses}')
        return shell("Alerts", body + foot, css, behind=greenery(now=now) + falling, now=now)
    colors = {"red": "#d3143c", "pink": "#cf989b", "purple": "#a08672", "green": "#8ea384"}
    cols = ""
    for label, color, items in groups:
        if not items and color != "red":
            continue
        size = "" if len(items) < 4 else " mid" if len(items) < 6 else " many"
        fits = 6     # the count in the header is always the whole count
        shown = items if len(items) <= fits else items[:fits - 1]
        cards = "".join(
            f'<div class="card{" w" if a["who"] else ""}" style="border-color:{colors[color]}"><div><div class="t">{html.escape(a["title"])}</div>'
            + (f'<div class="who">{html.escape(a["who"])}</div>' if a["who"] else "")
            + f'</div><span class="age">{a["age"]}</span></div>'
            for a in shown) or '<div class="none">Nothing here</div>'
        if len(items) > len(shown):
            cards += f'<div class="more">+ {len(items) - len(shown)} more</div>'
        cols += (f'<div class="col{size}"><div class="hd"><b style="background:{colors[color]}">'
                 f'{len(items)}</b><span>{label}</span></div>{cards}</div>')
    body = (title + f'<div class="sub"><b>{total} not green.</b> Fix every one and this screen {reward}</div>'
            f'<div class="cols">{cols}</div>{glasses}')
    return shell("Alerts", body + foot, css, behind=greenery(now=now), now=now)
