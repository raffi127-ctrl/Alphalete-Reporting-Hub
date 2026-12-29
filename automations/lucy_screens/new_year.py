"""The New Year's looks, plus Lucy 1's and Lucy 5's everyday screens.

Megan 2026-12-29: "redesign the screens of the lucy's to be new years themed and
we need a screen set for lucy 5 & 6". She picked: Lucy 2 = the countdown; Lucy 5
and 6 = 2027 balloons through Jan 1. Then Lucy 5 = sales today and Lucy 6 = the
LucyEco page, because Lucy 1 now shows coming up next and the ECO problems.

Every page here is drawn on a 1920x1080 stage and scaled to the monitor (Lucy 2
is a MacBook, the rest are 1080p), so nothing falls off the edge of any of them.
"""
import base64
import datetime as dt
import html
import json
import plistlib
import random
import re
from pathlib import Path
from typing import Dict, List, Optional

REPO = Path(__file__).resolve().parents[2]
PHOTO_FILE = REPO / "resources" / "lucy-photo-hires.png"
SALES_CACHE = REPO / "output" / "lucy_screens" / "sales.json"
SALES_EVERY = 300        # seconds between reads: the Lucys share one Sheets login
ECO_CACHE = REPO / "output" / "lucy_screens" / "eco_problems.json"
ECO_EVERY = 900          # about 28 sheet reads each time
ECO_LATE = 3600
SALES_LATE = 1200        # older than this and the screen says so
AGENTS_DIR = Path.home() / "Library" / "LaunchAgents"


def is_new_year(today: dt.date) -> bool:
    """Dec 29 through Jan 15. After that Lucy 1-4 go back to their everyday look."""
    return (today.month, today.day) >= (12, 29) or (today.month, today.day) <= (1, 15)


def is_balloons(today: dt.date) -> bool:
    """Through Jan 1 (Megan 2026-12-29); Jan 2 Lucy 5 and 6 become useful."""
    return (today.month, today.day) >= (12, 29) or (today.month, today.day) == (1, 1)


def coming_year(today: dt.date) -> int:
    return today.year + 1 if today.month == 12 else today.year


# --- shared drawing --------------------------------------------------------

CSS = """
*{box-sizing:border-box} html,body{height:100%;margin:0;overflow:hidden}
body{font:bold 26px Georgia,serif;font-variant-numeric:lining-nums}
/* The office's own colors (Megan 2026-12-29: "pinks and purples and maybe sage
   greens - the office they are in is blush pink / plants / sage greens / browns") */
body.night{--title:#f5e0b5;--soft:#f8e3e3;--num:#fff;--accent:#f5e0b5;--panel:#ffffff1f;--bar:linear-gradient(90deg,#eebfc6,#f5e0b5);
background:radial-gradient(ellipse at 50% 100%,#a3769c,#765380 50%,#4b3754);color:#fff}
body.light{--title:#7b4f80;--soft:#7d5a49;--num:#7b4f80;--accent:#55704f;--panel:#ffffff99;--bar:linear-gradient(90deg,#d79aa6,#9a739f);
background:radial-gradient(ellipse at 50% 20%,#fdf4ef,#f6dfda 55%,#e9c3c0);color:#4b342b}
#stage{z-index:1;position:absolute;left:50%;top:50%;width:1920px;height:1080px;transform-origin:0 0}
h1{font:700 92px/1.1 "Snell Roundhand","Brush Script MT",cursive;color:var(--title);text-align:center;margin:0}
.lucy{position:absolute}
.gar{position:fixed;top:0;left:0;width:100%;height:auto;pointer-events:none;z-index:0}
.cf{position:fixed;top:-4vh;border-radius:3px;animation:fall linear infinite}
@keyframes fall{to{transform:translateY(110vh) rotate(720deg)}}
.fw{position:absolute;animation:pop 3.6s ease-out infinite backwards}
@keyframes pop{0%{transform:scale(.15);opacity:0}35%{opacity:1}70%{transform:scale(1);opacity:.9}100%{transform:scale(1.08);opacity:0}}
.note{position:absolute;left:0;right:0;bottom:44px;text-align:center;font-size:28px;color:var(--soft)}
.stale{display:none;color:#b3122e;background:#fff;padding:0 12px;border-radius:12px}
"""
FIT = ('<script>function fit(){var s=document.getElementById("stage");if(!s)return;'
       'var k=Math.min(innerWidth/1920,innerHeight/1080);'
       's.style.transform="scale("+k+") translate(-50%,-50%)"}fit();'
       'addEventListener("resize",fit)</script>')

_HAT = """<g transform="rotate(-10 236 90)"><path d="M150 100 L246 -128 L330 100 Z" fill="url(#hat)"/>
<g stroke="#f0dcb4" stroke-width="13" fill="none"><path d="M172 48 L262 100"/><path d="M196 -10 L308 54"/><path d="M220 -66 L284 -26"/></g>
<rect x="138" y="86" width="204" height="26" rx="13" fill="#f0dcb4"/>
<g fill="#fbf1dc"><circle cx="246" cy="-132" r="24"/><circle cx="228" cy="-150" r="13"/><circle cx="264" cy="-150" r="13"/><circle cx="224" cy="-122" r="13"/><circle cx="268" cy="-120" r="13"/></g></g>"""


def lucy(css: str) -> str:
    """Lucy in her party hat. The photo travels inside the page: a file:// image
    from another folder draws nothing on a Lucy (2026-11-01)."""
    img = "data:image/png;base64," + base64.b64encode(PHOTO_FILE.read_bytes()).decode()
    return (f'<svg class="lucy" style="{css}" viewBox="-24 -190 512 700"><defs>'
            '<linearGradient id="hat" x2="1" y2="1"><stop stop-color="#ebb4bb"/>'
            '<stop offset="1" stop-color="#b06f80"/></linearGradient>'
            '<clipPath id="rd"><circle cx="232" cy="232" r="232"/></clipPath></defs>'
            '<circle cx="232" cy="232" r="246" fill="none" stroke="#8fa58a" stroke-width="12"/>'
            f'<image href="{img}" width="464" height="464" clip-path="url(#rd)"/>{_HAT}'
            '<g transform="translate(232 474)"><path fill="#c98797" d="M0 0C-34-46-92-30-80 4-70 32-26 '
            '20 0 0ZM0 0C34-46 92-30 80 4 70 32 26 20 0 0Z"/><circle r="16" fill="#eed9ae"/></g></svg>')


def garland() -> str:
    """A eucalyptus branch along the top, like the plants in their office."""
    greens, out = ("#8fa58a", "#a9bba1", "#6f8a6c"), []
    for k in range(49):
        x, y = k * 40, 10 + 7 * (k % 3)
        for side in (-1, 1):
            out.append(f'<ellipse cx="{x + 10 * side}" cy="{y + 14}" rx="9" ry="19" fill="{greens[(k + side) % 3]}" '
                       f'transform="rotate({-38 * side} {x + 10 * side} {y + 14})"/>')
        if k % 4 == 2:
            out.append(f'<circle cx="{x + 20}" cy="{y + 22}" r="6" fill="{"#d79aa6" if k % 8 == 2 else "#c9a063"}"/>')
    return ('<svg class="gar" viewBox="0 0 1920 56"><path d="M0 8Q480 22 960 8T1920 8" fill="none" stroke="#7a5a45" '
            f'stroke-width="4"/>{"".join(out)}</svg>')


def confetti(n: int) -> str:
    r = random.Random(2027)     # same scatter every rewrite, so no jump
    colors = ("#eed9ae", "#d79aa6", "#a9bba1", "#fff", "#b48bb5")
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


def shell(title: str, body: str, css: str = "", refresh: int = 60, cls: str = "night",
          behind: str = "") -> str:
    return (f'<!doctype html><html><head><meta charset="utf-8">'
            f'<meta http-equiv="refresh" content="{refresh}"><title>{title}</title>'
            f'<style>{CSS}{css}</style></head><body class="{cls}">{behind}'
            f'<div id="stage">{body}</div>{FIT}</body></html>')


def stopped(now: float) -> str:
    """The "this screen stopped updating" line every live screen carries."""
    return ('<span class="stale" id="s"> &middot; THIS SCREEN STOPPED UPDATING</span>'
            f'<script>if(Date.now()-{int(now * 1000)}>600000)'
            'document.getElementById("s").style.display="inline"</script>')


def clock_text(ts: float) -> str:
    t = dt.datetime.fromtimestamp(ts)
    return f"{t.hour % 12 or 12}:{t.minute:02d}"


# --- Lucy 2: the countdown --------------------------------------------------

def countdown_page(today: dt.date) -> str:
    """Counts to midnight Central and flips by itself, no tick needed. The
    fireworks keep off the numbers."""
    year = coming_year(today)
    body = (burst(40, 40, 300, "#f5e0b5", 0) + burst(1560, 20, 320, "#eebfc6", .9)
            + burst(1590, 760, 260, "#c3d1bc", 1.7) + burst(900, 800, 220, "#eebfc6", 2.4)
            + lucy("left:150px;top:90px;height:900px") + f"""
<div id="r"><h1 class="pre">Happy New Year in</h1><div class="count"><div><b id="h"></b>hours</div>
<div><b id="m"></b>minutes</div><div><b id="sec"></b>seconds</div></div>
<h1 class="post">Happy<br>New Year</h1><div class="yr">{year}</div></div>
<script>var T=Date.parse("{year}-01-01T00:00:00-06:00");function p(n){{return String(n).padStart(2,"0")}}
function g(i){{return document.getElementById(i)}}
function tick(){{var l=Math.max(0,Math.ceil((T-Date.now())/1000));g("r").className=l?"":"mid";
g("h").textContent=p(Math.floor(l/3600));g("m").textContent=p(Math.floor(l/60)%60);g("sec").textContent=p(l%60)}}
tick();setInterval(tick,250)</script>""")
    css = """#r{position:absolute;left:840px;top:270px;width:1000px;text-align:center}
.pre{font-size:112px;white-space:nowrap} .post{font-size:180px;line-height:1.05} .post,.yr{display:none}
.yr{font-size:230px;line-height:1.2} .count{display:flex;gap:34px;justify-content:center;margin-top:40px;font-size:34px;color:var(--soft)}
.count b{display:block;min-width:250px;font-size:180px;line-height:1.25;color:#fff;font-variant-numeric:lining-nums tabular-nums}
.mid .post,.mid .yr{display:block} .mid .pre,.mid .count{display:none} #r.mid{top:170px}"""
    return shell("Happy New Year", body, css, refresh=600, behind=garland() + confetti(46))


# --- Lucy 5 and 6: the balloons ---------------------------------------------

def balloons_page(digits: str) -> str:
    """One office color per balloon, on blush pink; the pair of screens reads 2027."""
    paint = {"2": "rose", "0": "sage", "7": "plum"}
    body = (burst(50, 50, 330, "#9a739f", .2) + burst(1540, 50, 330, "#6f8a6c", 1.1)
            + burst(1570, 710, 270, "#b06f80", 2) + burst(70, 730, 260, "#a9825c", 2.7)
            + '<div class="bal">' + "".join(
                f'<b class="{paint.get(c, "rose")}" style="animation-delay:-{k * 1.3}s">{c}</b>' for k, c in enumerate(digits))
            + "</div>")
    css = """.bal{position:absolute;inset:0;display:flex;justify-content:center;align-items:center;gap:30px}
.bal b{font:900 900px/1 "Arial Rounded MT Bold",Arial,sans-serif;
-webkit-background-clip:text;background-clip:text;color:transparent;filter:drop-shadow(0 16px 22px #7a5a4566);animation:bob 5s ease-in-out infinite}
.rose{background-image:linear-gradient(135deg,#fbe3e2 6%,#e3a6ae 36%,#bd7485 66%,#f0c6c8 88%)}
.sage{background-image:linear-gradient(135deg,#e6eee0 6%,#a9bba1 36%,#6f8a6c 66%,#cddac6 88%)}
.plum{background-image:linear-gradient(135deg,#ecdcec 6%,#b48bb5 36%,#7b4f80 66%,#d5bad6 88%)}
@keyframes bob{50%{transform:translateY(-36px) rotate(2deg)}}"""
    return shell("Happy New Year", body, css, refresh=600, cls="light", behind=garland() + confetti(40))


# --- Lucy 5: sales today ----------------------------------------------------

def read_sales(day: dt.date) -> Dict[str, int]:
    """{owner: sales today}: the same list and TOTAL as the "Alphalete Owner Sales
    Today" text. 'Lucy Access App' -> 'ICD Relay' -> 'Sales JSON', kept to the
    owners on the Org Sales Board's top boxes, plus Raf's Spectrum."""
    from automations.icd_alerts import offices as O
    from automations.icd_sales_board import relay_read as R
    from automations.owner_sales_hourly import config as cfg
    from automations.owner_sales_hourly import run as H
    offices = O.all_offices()
    everyone = H.owner_totals(R.read_all(), offices, day)
    if not everyone:
        return {}
    everyone = H.add_spectrum(everyone, offices, H.spectrum_units(day, save=True))
    org = H.read_org_owners()
    if not org:
        raise RuntimeError("Org Sales Board top boxes read empty")
    kept, _ = H.only_org(everyone, org)
    return {cfg.DISPLAY_NAMES.get(n, n): v for n, v in kept.items()}


def _cached(path: Path, every: int, now: float, read) -> Optional[dict]:
    """{"day", "at", "got"} for today, or None when today was never read. A failed
    read keeps today's last good answer and its time, never an empty one."""
    today = dt.date.fromtimestamp(now)
    try:
        last = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    if last.get("day") != today.isoformat():
        last = {}
    if last and now - last["at"] < every:
        return last
    try:
        last = {"day": today.isoformat(), "at": now, "got": read(today)}
    except Exception as e:  # noqa: BLE001 -- keep the last good answer
        print(f"{path.stem} read failed: {type(e).__name__}: {str(e)[:120]}")
        return last or None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(last), encoding="utf-8")
    return last


def sales(now: float, read=read_sales) -> Optional[dict]:
    return _cached(SALES_CACHE, SALES_EVERY, now, read)


def sales_page(data: Optional[dict], now: float, purple: bool = False) -> str:
    """purple = the look Megan picked for Raf's Mac (2026-12-29); Lucy 5 is blush."""
    owners = (data or {}).get("got") or {}
    css = """h1{padding-top:72px} .tot{position:absolute;left:70px;top:300px;width:640px;text-align:center;font-size:40px;color:var(--soft)}
.tot b{display:block;font-size:320px;line-height:1.15;color:var(--num);letter-spacing:-6px}
.sbs{position:absolute;left:760px;top:250px;width:1090px} .sb{display:flex;align-items:center;gap:24px;font-size:38px;height:92px}
.sb span{width:430px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .sb div{flex:1;height:44px;background:var(--panel);border-radius:40px}
.sb i{display:block;height:100%;border-radius:40px;background:var(--bar)} .sb b{width:80px;text-align:right;color:var(--accent)}
.msg{position:absolute;left:0;right:0;top:440px;text-align:center;font-size:64px}"""
    if not owners:
        words = "Can&rsquo;t read sales right now" if data is None else "No sales in yet today"
        body, note = f'<div class="msg">{words}</div>', f"checked {clock_text(now)}"
    else:
        top = sorted(owners.items(), key=lambda kv: (-kv[1], kv[0]))[:7]
        most = max(1, top[0][1])
        body = (f'<div class="tot"><b>{sum(owners.values())}</b>sales across the org</div><div class="sbs">'
                + "".join(f'<div class="sb"><span>{html.escape(n)}</span><div><i style="width:'
                          f'{100 * v / most:.0f}%"></i></div><b>{v}</b></div>' for n, v in top if v)
                + "</div>")
        note = f"as of {clock_text(data['at'])}"
        if now - data["at"] > SALES_LATE:
            note += " &middot; can&rsquo;t read newer numbers right now"
    return shell("Sales Today", f'<h1>Sales Today</h1>{body}<div class="note">{note}{stopped(now)}</div>', css, cls="night" if purple else "light",
                 behind=garland())


# --- Lucy 1: coming up next, and who has an ECO problem -------------------------------------------------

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


def read_eco_problems(day: dt.date) -> List[dict]:
    """Offices on Lucy ECO with something wrong right now, in the LucyEco page's
    own words ("Sara login needed"). Read live, not from the page's saved copy,
    which can be half a day old."""
    from automations.icd_sales_board import enrollment as EN
    rows = EN.rows()
    if not rows:
        raise RuntimeError("no offices came back")
    out = []
    for r in rows:
        lines = str(r.get("Last reading") or "").split("\n")
        issue = next((x for x in lines if x in EN.ISSUES), "")
        if issue:
            out.append({"icd": r.get("ICD") or "", "issue": issue,
                        "last": "" if lines[0] in EN.ISSUES else lines[0]})
    return out


def eco_problems(now: float, read=read_eco_problems) -> Optional[dict]:
    return _cached(ECO_CACHE, ECO_EVERY, now, read)


def _last_seen(stamp: str, now: float) -> str:
    """'2026-12-19 19:54' -> 'last sales reading Dec 19' (a time, if today)."""
    try:
        t = dt.datetime.strptime(stamp[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        return "no sales reading yet"
    if t.date() == dt.date.fromtimestamp(now):
        return f"last sales reading {t.hour % 12 or 12}:{t.minute:02d}"
    return f"last sales reading {t.strftime('%b')} {t.day}"


def next_page(jobs: List[dict], eco: Optional[dict], now: float) -> str:
    """Lucy 1: a clock, what runs next, and along the bottom the ICDs with an ECO
    problem (Megan 2026-12-29). eco=None = could not be read: says so."""
    marks = "".join(f'<rect x="-5" y="-222" width="10" height="{40 if k % 3 == 0 else 22}" rx="5" '
                    f'fill="#7b4f80" transform="rotate({k * 30})"/>' for k in range(12))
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
    body = f"""<svg class="clk" viewBox="-260 -260 520 520"><circle r="246" fill="#fffaf6" stroke="#8fa58a" stroke-width="16"/>{marks}
<g id="hh"><rect x="-9" y="-130" width="18" height="150" rx="9" fill="#4b342b"/></g>
<g id="mh"><rect x="-6" y="-196" width="12" height="216" rx="6" fill="#c98797"/></g><circle r="16" fill="#c9a063"/></svg>
<div class="next"><h1>Coming Up Next</h1>{rows}</div>
<div class="btm"><h2>{head}</h2>{cards}</div><div class="note">{stopped(now)}</div>
<script>function tick(){{var d=new Date(),m=d.getMinutes();
document.getElementById("hh").setAttribute("transform","rotate("+(d.getHours()%12*30+m/2)+")");
document.getElementById("mh").setAttribute("transform","rotate("+m*6+")")}}tick();setInterval(tick,1000)</script>"""
    css = """.clk{position:absolute;left:90px;top:96px;width:540px} .next{position:absolute;left:720px;top:66px;width:1130px}
.next h1{text-align:left;font-size:84px;margin-bottom:14px} .nx{display:flex;align-items:center;gap:26px;height:82px;padding:0 30px;border-radius:20px;margin-bottom:10px;background:var(--panel);font-size:38px}
.nx b{width:130px;color:var(--accent)} .nx span{flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .nx small{font-size:28px;color:var(--soft)}
.nx.hot{background:#8fa58a;color:#fff;background:#5f7a5a} .nx.hot b,.nx.hot small{color:#fff}
.btm{position:absolute;left:60px;right:60px;top:674px;bottom:34px;background:#fffaf6;border-radius:30px;padding:20px 30px;border-top:10px solid #c98797}
.btm h2{margin:0 0 14px;font-size:36px;color:#7b4f80} .btm h2 small{font-size:24px;color:var(--soft);font-weight:normal;margin-left:14px}
.ecos{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px} .eco{background:#f8e4e1;border-radius:18px;padding:10px 20px;height:118px;overflow:hidden}
.eco b,.eco i,.eco small{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis} .eco b{font-size:32px} .eco i{font-style:normal;font-size:21px;line-height:1.5;color:#b3122e} .eco small{font-size:21px;color:var(--soft);font-weight:normal}
.eco.more{display:grid;place-items:center;font-size:32px} .fine{font-size:44px;color:#55704f;text-align:center;padding-top:60px} .note{bottom:4px}"""
    return shell("Coming Up Next", body, css, cls="light", behind=garland())


# --- Lucy 3: her usual page, New Year's colors ------------------------------

# Megan 2026-12-29: "I really like the current layout of lucy 3 so don't change
# the content just the branding". Colors only: nothing here moves or hides a thing.
RUNS_CSS = """body{background:radial-gradient(ellipse at 50% 20%,#fdf4ef,#f6dfda 55%,#e9c3c0) fixed;color:#4b342b}
h1,h2{color:#7b4f80} .sub,.idle{color:#7d5a49} .col{border:2px solid #a9bba1}
.bar{background:#e6eee0} .bar i{background:linear-gradient(90deg,#a9bba1,#6f8a6c)} .live{background:#f0e6f0} body{padding-top:50px} .list{border-top-color:#cddac6}
.move{background-image:repeating-linear-gradient(90deg,#9a739f 0 18px,#e3d3e4 18px 36px)}"""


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
            f'</defs><g clip-path="url(#{gid})"><rect width="160" height="260" fill="#fffaf6"/>{wine}</g>'
            f'<path d="{cup}M80 256V366M40 372H120" fill="none" stroke="#7b4f80" stroke-width="7" '
            f'stroke-linecap="round" stroke-linejoin="round"/></svg><div><b>{html.escape(label)}</b>{words}</div></div>')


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
    pup = lucy("right:70px;top:8px;height:196px")
    glasses = ('<div class="glasses">' + "".join(day_glass(*d) for d in by_day) + "</div>") if by_day else ""
    css = """h1{position:absolute;left:0;right:0;top:54px;font-size:92px}
.num{position:absolute;left:60px;top:58px;display:flex;align-items:center;gap:18px;font-size:36px;color:var(--soft)}
.num b{display:block;font:900 140px/1 "Arial Rounded MT Bold",Arial,sans-serif;color:var(--num)}
.sub{position:absolute;left:0;right:0;top:158px;text-align:center;font-size:28px;color:var(--soft)}
.glasses{position:absolute;left:60px;right:60px;bottom:78px;height:200px;display:grid;grid-auto-flow:column;grid-auto-columns:1fr}
.dg{display:flex;align-items:center;justify-content:center;gap:14px;font-size:22px;color:var(--soft)} .dg svg{height:196px} .dg div{width:118px} .dg b{display:block;font-size:32px;color:var(--num)}
.bb{animation:up 2.6s linear infinite} @keyframes up{to{transform:translateY(-150px);opacity:0}}
.cols{position:absolute;left:60px;right:60px;top:212px;bottom:290px;display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:26px}
.col{background:var(--panel);border-radius:28px;padding:20px;overflow:hidden}
.hd{display:flex;align-items:center;gap:14px;min-height:76px;font-size:30px;line-height:1.15;margin-bottom:14px} .hd span{flex:1}
.hd b{min-width:60px;height:60px;padding:0 14px;border-radius:40px;display:grid;place-items:center;font-size:36px;color:#fff}
.card{background:#fff;color:#4b342b;border-radius:18px;border-left:12px solid;padding:11px 18px;margin-bottom:12px;font-size:28px;line-height:1.25;display:flex;gap:16px;align-items:center}
.card>div{flex:1;min-width:0} .age{font-size:25px;color:#7d5a49}
.t{display:-webkit-box;-webkit-box-orient:vertical;-webkit-line-clamp:2;overflow:hidden}
.who{font-size:22px;color:#7d5a49}
.mid .card{font-size:25px;line-height:1.2;padding:8px 18px;margin-bottom:9px} .mid .w .t{-webkit-line-clamp:1}
.many .card{font-size:23px;padding:6px 16px;margin-bottom:7px} .many .t{-webkit-line-clamp:1} .many .who{font-size:18px} .many .age{font-size:21px}
.none,.more{text-align:center;font-size:28px;color:var(--soft);padding:8px}
.big{position:absolute;left:0;right:0;top:380px;text-align:center;font-size:150px} .good{color:#55704f}"""
    title = "<h1>New Year&rsquo;s Resolutions</h1>"
    if groups is None:
        body = f'{title}<div class="big" style="font-size:96px">Can&rsquo;t read Slack right now</div>'
        return shell("Alerts", body + pup + foot, css, cls="light", behind=garland())
    if not total:
        body = (burst(120, 330, 420, "#9a739f", 0) + burst(1360, 330, 420, "#6f8a6c", .9)
                + f'{title}<div class="big good">All green</div>{glasses}')
        return shell("Alerts", body + pup + foot, css, cls="light", behind=garland() + confetti(46))
    colors = {"red": "#d3143c", "pink": "#c0788a", "purple": "#7b4f80", "green": "#5f7a5a"}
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
    body = (f'<div class="num"><b>{total}</b>not green</div>{title}'
            '<div class="sub">Fix every one and this screen turns to fireworks</div>'
            f'{pup}<div class="cols">{cols}</div>{glasses}')
    return shell("Alerts", body + foot, css, cls="light", behind=garland())
