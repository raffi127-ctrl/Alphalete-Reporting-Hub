"""The Daily Update post Val used to make, now made by Lucy (Carlos 2026-12-31).

Carlos: "Look at how Val use to send daily update screenshots on slack ... Send
it in a slack message on the recruiting chat ... and on the aplayers text chain
at 4:45pm and include it in the morning daily file. Sometimes some applicants
won't be called by 4:45 so the bob status just leave those blank. Before you
resend in the morning just make sure check because it's probably been updated
by then."

What Val posted in #carlos-hidalgo-office-recruiting-11580, 4-5 PM most days
from 9/1 to 12/15/2026 (read off her posts 12/31):
  1. "Today Wednesday new hires @Carlos Hidalgo" + a screenshot of the Daily
     Update filtered to that day's 2nd round Interview Date:
     Status | Campaign | Name || Phone # | 2nd round Interview Date | 2nd round |
     2nd show/no show | Offered | BOB Status | Orientation Date
     -- the showed first (BOB, Declined, Didn't offer them, Letting us know,
     LM), then the no-shows grouped by admin.
  2. "Next week 1/4 new starts @Carlos Hidalgo" / "NDS: 11" / "VZ: 20" + a
     screenshot of the Orientation Scheduled rows starting next week (show and
     Offered columns hidden).

WHEN (deploy/new_hires_post.sh, launchd com.alphalete.new-hires-post, Lucy 2):
  16:45  a quick Daily Update pass for today (vantura --lookback 0 --write),
         then today's post -> the recruiting channel (as Lucy) and NEW A
         Players (text). A second round not called yet has a blank BOB Status
         (vantura.interviews).
  05:45  a full pass (today + 7 days back) so last night's calls are in, then
         the latest day's post -> the Morning Reports PDF (text_bundles part
         'new_hires', A Players only -- GROUP_ONLY).
  A day with no second rounds on the tab (Sunday, a holiday) sends nothing.

FRIDAY: CLASSROOM CONFIRMATIONS (Carlos 2026-12-31: "look at her Friday
confirmation of new start screenshot ... replicate that ... include it in the
Slack recruiting channel ... and then you would send a screenshot of it on the
A players text chain Friday evening"). Val's Friday post, 9/11-12/11:
  "12/14 Classroom Confirmations @Carlos Hidalgo" / "NDS: 8 out of 10
  confirmed" / "VZ: 8 out of 8 confirmed" + the Daily Update filtered to
  Monday's Orientation Scheduled rows, with Secondary Status showing:
  Confirmed Classroom / NA Classroom / Hired Today (a hire booked that Friday
  counts as confirmed).
  Lucy reads Monday's FIRST DAY OF TRAINING list in ApplicantStream 11580
  (calendar_starts.read_first_day, read only): a follow-up with "confirm" in it
  = Confirmed Classroom, anything else = NA Classroom; not on the list = "Not on
  calendar". The Secondary Status cells are written on the Daily Update too
  (blank or one of those words only; logged to 'DU Fill Log (Vantura)').
  Runs in the 16:45 tick on Fridays -- on Thursday instead when Friday is on
  the Vantura 'Holidays' tab.

    python -m automations.daily_update_fill.new_hires_post --day 2026-12-30 --out /tmp/x   # pictures only
    lucy rerun new_hires_post -- --day yesterday --slack --text aplayers                 # by hand
Each send goes once per day and place (--force sends again).
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.daily_update_fill import vantura as V

CHANNEL = "C09L1S3MQ1E"                 # #carlos-hidalgo-office-recruiting-11580
CARLOS_SLACK = "U046G04P5LG"
BUNDLE, PART = "morning", "new_hires"
TEXT_CAMPAIGN, TEXT_KIND = "NEW HIRES", "new_hires_ap"     # b2b_dispositions.config.TEXT_ROUTES
ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "output" / "new_hires_post"
STATE = Path.home() / ".config" / "recruiting-report" / "new_hires_post_state.json"
WEEKDAY = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
CAMP_WORD = {"NDS": "NDS", "VERIZON": "VZ"}


def log(msg: str) -> None:
    print("[%s] %s" % (dt.datetime.now(V.CENTRAL).strftime("%H:%M:%S"), msg), flush=True)


# ------------------------------------------------------------------ rows ---

def read_rows(sh=None) -> List[Dict]:
    """Every Daily Update row with a name, the cells the post shows, as typed."""
    from automations.recruiting_report.du_layout import resolve
    from automations.recruiting_report.fill import open_by_key, _retry
    sh = sh or _retry(lambda: open_by_key(V.VANTURA))
    vals = _retry(lambda: sh.worksheet(V.TAB).get_values("A1:AB8000"))
    return rows_from_values(vals, resolve(vals[0]))


def rows_from_values(vals: List[List[str]], lay: Dict[str, int]) -> List[Dict]:
    out = []
    for i, r in enumerate(vals[1:], start=2):
        r = list(r) + [""] * 30
        g = lambda k: V._n(r[lay[k]])
        if not g("name"):
            continue
        d2 = V.parse_day(g("date2"), dt.date(2026, 6, 1)) if g("date2") else None
        rec = {"row": i, "status": g("status"), "campaign": g("campaign"), "name": g("name"),
               "phone": re.sub(r"\D", "", g("phone")), "date2_s": g("date2"), "date2": d2,
               "second": g("second"), "show": g("show"), "offered": g("offered"), "bob": g("bob"),
               "orient_s": g("orient"), "secondary": g("secondary") if "secondary" in lay else "",
               "email": g("email")}
        rec["orient"] = V.parse_day(rec["orient_s"], d2) if rec["orient_s"] else None
        out.append(rec)
    return out


_BOB_ORDER = {"bob": 0, "declined": 1, "didn't offer them": 2, "letting us know": 3, "lm": 4, "": 5}


def day_rows(rows: List[Dict], day: dt.date) -> List[Dict]:
    """That day's second rounds in Val's order: the showed by BOB Status (NDS
    before VERIZON inside each), then the no-shows grouped by admin."""
    def key(r):
        if r["show"] == V.SHOWED:
            return (0, _BOB_ORDER.get(r["bob"].strip().lower(), 5), 0 if r["campaign"] == V.NDS else 1,
                    r["second"].lower(), r["name"].lower())
        return (1, 0, 0, r["second"].lower(), r["name"].lower())
    return sorted([r for r in rows if r["date2"] == day], key=key)


def next_monday(today: dt.date) -> dt.date:
    return today + dt.timedelta(days=7 - today.weekday())


def starts_next_week(rows: List[Dict], today: dt.date) -> Tuple[dt.date, List[Dict]]:
    """(next Monday, Orientation Scheduled rows starting that week), NDS first."""
    mon = next_monday(today)
    got = [r for r in rows if r["status"] == V.ORIENT and r["orient"] and mon <= r["orient"] <= mon + dt.timedelta(days=6)]
    got.sort(key=lambda r: (r["orient"], 0 if r["campaign"] == V.NDS else 1, r["date2"] or dt.date.min,
                            r["second"].lower()))
    return mon, got


def counts(starts: List[Dict]) -> List[Tuple[dt.date, Dict[str, int]]]:
    by: Dict[dt.date, Dict[str, int]] = {}
    for r in starts:
        c = by.setdefault(r["orient"], {})
        k = CAMP_WORD.get(r["campaign"].upper(), r["campaign"].upper() or "?")
        c[k] = c.get(k, 0) + 1
    return sorted(by.items())


def pick_day(rows: List[Dict], arg: str, today: dt.date) -> Optional[dt.date]:
    """today / yesterday / last (the latest day before today with second rounds,
    up to 4 days back: Monday morning -> Saturday) / YYYY-MM-DD."""
    if arg == "today":
        return today
    if arg == "yesterday":
        return today - dt.timedelta(days=1)
    if arg == "last":
        have = {r["date2"] for r in rows if r["date2"]}
        for k in range(1, 5):
            if today - dt.timedelta(days=k) in have:
                return today - dt.timedelta(days=k)
        return None
    return dt.date.fromisoformat(arg)


def day_words(day: dt.date, today: dt.date) -> str:
    """Val's words for the day: "Today Wednesday" / "Yesterday Wednesday" /
    "Saturday" (Monday morning) / "Wednesday 12/30"."""
    w = WEEKDAY[day.weekday()]
    if day == today:
        return "Today " + w
    if day == today - dt.timedelta(days=1):
        return "Yesterday " + w
    if 0 < (today - day).days < 7:
        return w
    return "%s %d/%d" % (w, day.month, day.day)


def md(d: dt.date) -> str:
    return "%d/%d" % (d.month, d.day)


def starts_lines(mon: dt.date, starts: List[Dict]) -> Tuple[str, List[str]]:
    """("Next week 1/4 new starts", ["NDS: 11", "VZ: 20"]); with more than one
    start day, a day line over each (Val 11/3: "FRIDAY 11/6" / "MONDAY 11/9")."""
    cs = counts(starts)
    if len(cs) <= 1:
        d = cs[0][0] if cs else mon
        c = cs[0][1] if cs else {}
        return "Next week %s new starts" % md(d), ["%s: %d" % (k, c.get(k, 0)) for k in ("NDS", "VZ")] + \
            ["%s: %d" % (k, v) for k, v in c.items() if k not in ("NDS", "VZ")]
    lines = []
    for d, c in cs:
        lines.append("%s %s" % (WEEKDAY[d.weekday()].upper(), md(d)))
        lines += ["%s: %d" % (k, v) for k, v in sorted(c.items(), key=lambda kv: (kv[0] != "NDS", kv[0]))]
    return "Next week new starts", lines


# --------------------------------------------------------------- picture ---

CSS = """
*{box-sizing:border-box} body{margin:0;background:#fff}
.wrap{display:inline-block;padding:6px;background:#fff}
table.sh{border-collapse:collapse;font-family:Arial,Helvetica,sans-serif;font-size:15px;background:#fff;color:#000}
.sh th{background:#000;color:#fff;font-weight:700;padding:3px 26px 3px 8px;position:relative;text-align:center;line-height:1.1;height:46px;border-right:1px solid #444;white-space:nowrap}
.sh th .fi{position:absolute;right:7px;top:50%;transform:translateY(-50%);font-size:13px;color:#ddd;font-weight:400}
.sh th .fi.on{background:#ddd;color:#000;border-radius:2px;font-size:9px;padding:2px;line-height:1}
.sh td{border:1px solid #d9d9d9;height:24px;padding:0 6px;text-align:center;white-space:nowrap;position:relative}
.sh .split{border-left:5px solid #c7c7c7}
.sh td .ar{position:absolute;right:6px;top:50%;transform:translateY(-50%);font-size:11px}
.sh td .tx{padding-right:14px}
.ab{color:#3c78d8}.arr{color:#cc0000}.aw{color:#fff}.ag{color:#999}
.st-os{background:#cfe2f3;min-width:190px}.st-cr{background:#d9ead3;min-width:190px}.st-na{background:#f4cccc;min-width:190px}
.c-vz{background:#e06666;color:#fff;min-width:100px}.c-nds{background:#f4cccc;color:#cc0000;min-width:100px}.c-bl{min-width:100px}
.nm{min-width:200px}.ph{min-width:115px}.dt{min-width:110px}.r2{min-width:150px}.off{min-width:70px}
.chipcell{padding:2px 6px}
.chip{vertical-align:middle;display:inline-flex;align-items:center;justify-content:space-between;border-radius:11px;height:19px;min-width:150px;padding:0 8px 0 10px;font-size:15px}
.chip .tx{flex:1;text-align:center;padding-right:4px}.chip .ca{font-size:10px}
.ch-sh{background:#11734b;color:#fff}.ch-ns{background:#ffcfc9;color:#b10202}
.ch-bob{background:#d4edbc;color:#11734b}.ch-dec{background:#b10202;color:#fff}
.ch-dno{background:#e6cff2;color:#5a3286}.ch-lul{background:#bfe1f6;color:#0a53a8}
.ch-lm{background:#ffe5a0;color:#473822}.ch-emp{background:#e8eaed;color:#444}
"""
_ARROW = '<span class="ar %s">&#9662;</span>'
_CHIP = {"showed": "ch-sh", "no show": "ch-ns", "bob": "ch-bob", "declined": "ch-dec",
         "didn't offer them": "ch-dno", "letting us know": "ch-lul", "lm": "ch-lm"}


def _status(v: str) -> str:
    cls, ar = (("st-os", "ab") if v == V.ORIENT else ("st-cr", "ag") if v == V.CR_STATUS else ("st-na", "arr"))
    return '<td class="%s"><span class="tx">%s</span>%s</td>' % (cls, html.escape(v), _ARROW % ar)


def _camp(v: str) -> str:
    u = v.upper()
    if u == V.VERIZON:
        return '<td class="c-vz"><span class="tx">VERIZON</span>%s</td>' % (_ARROW % "aw")
    if u:
        return '<td class="c-nds"><span class="tx">%s</span>%s</td>' % (html.escape(v), _ARROW % "arr")
    return '<td class="c-bl"><span class="tx"></span>%s</td>' % (_ARROW % "ag")


def _chip(v: str) -> str:
    c = _CHIP.get(v.strip().lower(), "ch-emp")
    return ('<td class="chipcell"><span class="chip %s"><span class="tx">%s</span><span class="ca">&#9662;</span>'
            '</span></td>' % (c, html.escape(v.strip())))


def _td(v: str, cls: str) -> str:
    return '<td class="%s">%s</td>' % (cls, html.escape(v))


def _th(label: str, on: bool = False, split: bool = False) -> str:
    return '<th%s>%s<span class="fi%s">%s</span></th>' % (
        ' class="split"' if split else "", html.escape(label).replace("\n", "<br>"),
        " on" if on else "", "&#9660;" if on else "&#8801;")


def table_new_hires(rows: List[Dict]) -> str:
    h = ("<tr>" + _th("Status") + _th("Campaign") + _th("Name") + _th("Phone #", split=True)
         + _th("2nd round\nInterview Date", on=True) + _th("2nd round") + _th("2nd show/no show") + _th("Offered")
         + _th("BOB Status") + _th("Orientation\nDate") + "</tr>")
    b = "".join("<tr>" + _status(r["status"]) + _camp(r["campaign"]) + _td(r["name"], "nm")
                + _td(r["phone"], "ph split") + _td(r["date2_s"], "dt") + _td(r["second"], "r2") + _chip(r["show"])
                + '<td class="off"><span class="tx">%s</span>%s</td>' % (html.escape(r["offered"]), _ARROW % "ag")
                + _chip(r["bob"]) + _td(r["orient_s"], "dt") + "</tr>" for r in rows)
    return '<table class="sh">%s%s</table>' % (h, b)


def table_starts(rows: List[Dict]) -> str:
    h = ("<tr>" + _th("Status", on=True) + _th("Campaign") + _th("Name") + _th("Phone #", split=True)
         + _th("2nd round\nInterview Date") + _th("2nd round") + _th("BOB Status") + _th("Orientation\nDate", on=True)
         + "</tr>")
    b = "".join("<tr>" + _status(r["status"]) + _camp(r["campaign"]) + _td(r["name"], "nm")
                + _td(r["phone"], "ph split") + _td(r["date2_s"], "dt") + _td(r["second"], "r2") + _chip(r["bob"])
                + _td(r["orient_s"], "dt") + "</tr>" for r in rows)
    return '<table class="sh">%s%s</table>' % (h, b)


def doc(table: str) -> str:
    return ('<!doctype html><html><head><meta charset="utf-8"><style>%s</style></head><body>'
            '<div class="wrap">%s</div></body></html>' % (CSS, table))


def to_png(html_text: str, out: Path) -> Path:
    from playwright.sync_api import sync_playwright
    out.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel="chrome", headless=True)
        except Exception:  # noqa: BLE001 -- no Chrome: the bundled Chromium
            b = p.chromium.launch(headless=True)
        try:
            pg = b.new_page(viewport={"width": 1700, "height": 900}, device_scale_factor=2)
            pg.set_content(html_text, wait_until="load")
            pg.locator(".wrap").screenshot(path=str(out))
        finally:
            b.close()
    return out


# ----------------------------------------------------------------- sends ---

def _state() -> Dict[str, str]:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _mark(key: str) -> None:
    s = _state()
    s[key] = dt.datetime.now().isoformat(timespec="seconds")
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s, indent=1), encoding="utf-8")


def _done(key: str, force: bool) -> bool:
    at = _state().get(key)
    if at and not force:
        log("%s already went at %s -- not again (--force)" % (key, at))
        return True
    return False


def slack_post(posts: List[Tuple[str, Optional[Path]]]) -> None:
    """Each (text, picture) as one message in the recruiting channel, from Lucy
    (her own token, like the 1st-round scorecards in the same channel)."""
    import time
    from slack_sdk.http_retry.builtin_handlers import RateLimitErrorRetryHandler
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    client.retry_handlers.append(RateLimitErrorRetryHandler(max_retry_count=6))
    for text, png in posts:
        if png:
            client.files_upload_v2(channel=CHANNEL, file=str(png), filename=png.name, initial_comment=text)
        else:
            client.chat_postMessage(channel=CHANNEL, text=text, unfurl_links=False, unfurl_media=False)
        time.sleep(2)


def text_aplayers(title: str, pngs: List[Path], day: dt.date) -> bool:
    from automations.b2b_dispositions import text_post as tp
    from automations.b2b_dispositions import run as bd_run
    from automations.day_orchestrator import text_outbox as tob
    spec = {"kind": TEXT_KIND, "title": title, "by_campaign": {TEXT_CAMPAIGN: [str(p) for p in pngs]}}
    if not tp.spec_has_routes(spec):
        log("no route for %s/%s in TEXT_ROUTES -- not texted" % (TEXT_CAMPAIGN, TEXT_KIND))
        return False
    now = dt.datetime.now()
    mp = tp.write_manifest(spec, bd_run.OUTPUT_DIR / now.date().isoformat(), "%s-%s" % (TEXT_KIND, now.strftime("%H%M")))
    tob.drop(mp, by="new_hires_post", day=now.date().isoformat())
    log("text queued for NEW A Players (outbox %s)" % mp.name)
    return True


def drop_morning(text: str, pngs: List[Path]) -> Dict:
    from automations.text_bundles import config as C
    from automations.text_bundles import store as ST
    return ST.drop(C.token(BUNDLE, PART), text, pngs)


# ---------------------------------------------------- Friday confirmations ---

CONFIRMED, NA_CLASS, HIRED_TODAY, NOT_ON_CAL = "Confirmed Classroom", "NA Classroom", "Hired Today", "Not on calendar"
SECONDARY_WORDS = (CONFIRMED, NA_CLASS, HIRED_TODAY)      # what this may write on the tab


def holidays(sh=None) -> set:
    from automations.recruiting_report.fill import open_by_key, _retry
    sh = sh or _retry(lambda: open_by_key(V.VANTURA))
    out = set()
    for r in _retry(lambda: sh.worksheet("Holidays").get_values("A2:A200")):
        d = V.parse_day(re.sub(r"^[A-Za-z]+\s+", "", (r[0] if r else "").strip()))
        if d:
            out.add(d)
    return out


def confirm_day_due(today: dt.date, hol: set) -> bool:
    """Friday; Thursday when that Friday is an office holiday (1/1/2027)."""
    if today in hol:
        return False
    return today.weekday() == 4 or (today.weekday() == 3 and today + dt.timedelta(days=1) in hol)


def classroom_rows(rows: List[Dict], today: dt.date) -> Tuple[Optional[dt.date], List[Dict]]:
    """(start day, its Orientation Scheduled rows): next Monday, else the first
    start day of next week. NDS first, then by 2nd round day."""
    mon, nxt = starts_next_week(rows, today)
    days = sorted({r["orient"] for r in nxt})
    day = mon if mon in days else (days[0] if days else None)
    got = [r for r in nxt if r["orient"] == day]
    got.sort(key=lambda r: (0 if r["campaign"] == V.NDS else 1, r["date2"] or dt.date.min, r["second"].lower()))
    return day, got


def follow_word(u: Dict) -> str:
    """The follow-up picked on a first-day row (its select named / classed
    follow-up; else any select that says confirm)."""
    sels = [s.split("=", 1) for s in u.get("selects") or [] if "=" in s]
    fol = [t.strip() for k, t in sels if "follow" in k.lower()]
    if fol and fol[0] and not fol[0].lower().startswith("-select"):
        return fol[0]
    hit = [t.strip() for _k, t in sels if re.search(r"confirm", t, re.I)]
    return hit[0] if hit else ""


def confirm_status(r: Dict, unit: Optional[Dict], today: dt.date) -> Tuple[str, str]:
    """(Secondary Status, what the calendar said)."""
    if r["date2"] == today and r["bob"].strip().lower() == "bob":
        return HIRED_TODAY, "booked today"
    if unit is None:
        return NOT_ON_CAL, ""
    w = follow_word(unit)
    return (CONFIRMED if re.search(r"confirm", w, re.I) else NA_CLASS), w


def mark_confirmations(rows: List[Dict], units: List[Dict], today: dt.date) -> List[Dict]:
    from automations.second_round_report import calendar_starts as CS
    for r in rows:
        parts = r["name"].split()
        p = {"first": parts[0] if parts else "", "last": " ".join(parts[1:]), "phone": r["phone"], "email": r["email"]}
        r["conf"], r["conf_word"] = confirm_status(r, CS.find(p, units), today)
    return rows


def confirm_counts(rows: List[Dict]) -> List[Tuple[str, int, int]]:
    out = []
    for camp, word in ((V.NDS, "NDS"), (V.VERIZON, "VZ")):
        mine = [r for r in rows if r["campaign"].upper() == camp]
        if mine:
            out.append((word, sum(1 for r in mine if r["conf"] in (CONFIRMED, HIRED_TODAY)), len(mine)))
    return out


_SEC = {CONFIRMED: "sec-ok", NA_CLASS: "sec-na", HIRED_TODAY: "sec-ht", NOT_ON_CAL: "sec-nc"}
CONF_CSS = """
.sec-ok{background:#d9ead3;color:#38761d;min-width:200px}.sec-na{background:#fce8b2;color:#b45f06;min-width:200px}
.sec-ht{background:#efefef;color:#666;min-width:200px}.sec-nc{background:#fff;color:#999;font-style:italic;min-width:200px}
"""


def table_confirmations(rows: List[Dict]) -> str:
    h = ("<tr>" + _th("Status", on=True) + _th("Secondary Status") + _th("Campaign") + _th("Name")
         + _th("Phone #", split=True) + _th("2nd round\nInterview Date") + _th("2nd round") + _th("Offered")
         + _th("BOB Status") + _th("Orientation\nDate", on=True) + "</tr>")
    b = "".join("<tr>" + _status(r["status"])
                + '<td class="%s"><span class="tx">%s</span>%s</td>' % (_SEC.get(r["conf"], "sec-nc"), html.escape(r["conf"]),
                                                                       _ARROW % "ag")
                + _camp(r["campaign"]) + _td(r["name"], "nm") + _td(r["phone"], "ph split") + _td(r["date2_s"], "dt")
                + _td(r["second"], "r2")
                + '<td class="off"><span class="tx">%s</span>%s</td>' % (html.escape(r["offered"]), _ARROW % "ag")
                + _chip(r["bob"]) + _td(r["orient_s"], "dt") + "</tr>" for r in rows)
    return '<table class="sh">%s%s</table>' % (h, b)


def write_secondary(rows: List[Dict], write: bool) -> int:
    """Secondary Status on the Daily Update for these rows: only a blank cell or
    one of SECONDARY_WORDS changes, and only to one of them."""
    from automations.recruiting_report.du_layout import col_letter, resolve
    from automations.recruiting_report.fill import open_by_key, _retry
    todo = [r for r in rows if r["conf"] in SECONDARY_WORDS and r["secondary"] != r["conf"]
            and (not r["secondary"] or r["secondary"] in SECONDARY_WORDS)]
    if not todo or not write:
        return len(todo)
    sh = _retry(lambda: open_by_key(V.VANTURA))
    ws = sh.worksheet(V.TAB)
    lay = resolve(_retry(lambda: ws.row_values(1)))
    if "secondary" not in lay:
        log("!! the Daily Update has no Secondary Status column -- not written")
        return 0
    c = col_letter(lay["secondary"])
    data = [{"range": "'%s'!%s%d" % (V.TAB, c, r["row"]), "values": [[r["conf"]]]} for r in todo]
    _retry(lambda: sh.values_batch_update(body={"valueInputOption": "USER_ENTERED", "data": data}))
    try:
        book = _retry(lambda: open_by_key(V.CONTROL))
        lw = V._tab(book, V.LOG_TAB, V.LOG_HEADER)
        stamp = dt.datetime.now(V.CENTRAL).strftime("%Y-%m-%d %H:%M")
        _retry(lambda: lw.append_rows([[stamp, "%s confirmations" % stamp[11:], r["row"], r["name"], r["date2_s"],
                                         "secondary", r["secondary"], r["conf"],
                                         "first day of training follow-up: %s" % (r["conf_word"] or "none")]
                                        for r in todo], value_input_option="RAW"))
    except Exception as e:  # noqa: BLE001 -- the tab is written; the log is for reading later
        log("!! could not log the Secondary Status changes (%s: %s)" % (type(e).__name__, e))
    return len(todo)


def confirmations(a, today: dt.date, rows: List[Dict], out_dir: Path) -> int:
    day, mine = classroom_rows(rows, today)
    if not mine:
        log("confirmations: nobody is Orientation Scheduled for next week -- nothing to post")
        return 0
    from automations.second_round_report import calendar_starts as CS
    units = CS.read_first_day([day], office=V.OFFICE, log=log).get(day.isoformat()) or []
    log("first-day list dropdowns: %s" % (CS._shape(units).get("selects") or "none"))
    mark_confirmations(mine, units, today)
    words = {}
    for r in mine:
        words[r["conf_word"] or "-"] = words.get(r["conf_word"] or "-", 0) + 1
    cc = confirm_counts(mine)
    log("confirmations %s: %d on the tab, %d on the first-day list | follow-ups %s | %s"
        % (day, len(mine), len(units), words, ", ".join("%s %d/%d" % c for c in cc)))
    n = write_secondary(mine, write=not a.no_write)
    log("Secondary Status cells %s: %d" % ("to write (--no-write)" if a.no_write else "written", n))
    png = to_png(doc(table_confirmations(mine)).replace("</style>", CONF_CSS + "</style>"),
                 out_dir / ("classroom_confirmations_%s.png" % day.isoformat()))
    log("picture: %s" % png)
    head = "%s Classroom Confirmations" % md(day)
    lines = ["%s: %d out of %d confirmed" % c for c in cc]
    rc = 0
    if a.slack and not _done("conf-slack|%s" % day, a.force):
        try:
            slack_post([("*%s* <@%s>\n%s" % (head, CARLOS_SLACK, "\n".join(lines)), png)])
            _mark("conf-slack|%s" % day)
            log("confirmations posted in the recruiting channel")
        except Exception as e:  # noqa: BLE001
            log("!! Slack post failed (%s: %s)" % (type(e).__name__, e))
            rc = 1
    if a.text and not _done("conf-text|%s|%s" % (a.text, day), a.force):
        if text_aplayers("%s — %s" % (head, ", ".join(lines)), [png], today):
            _mark("conf-text|%s|%s" % (a.text, day))
        else:
            rc = 1
    return rc


# ------------------------------------------------------------------ main ---

def build(rows: List[Dict], day: dt.date, today: dt.date, out_dir: Path) -> Optional[Dict]:
    mine = day_rows(rows, day)
    if not mine:
        return None
    mon, starts = starts_next_week(rows, today)
    head, lines = starts_lines(mon, starts)
    words = day_words(day, today)
    stamp = day.isoformat()
    p1 = to_png(doc(table_new_hires(mine)), out_dir / ("new_hires_%s.png" % stamp))
    p2 = to_png(doc(table_starts(starts)), out_dir / ("next_week_starts_%s_for_%s.png" % (stamp, mon.isoformat()))) \
        if starts else None
    showed = [r for r in mine if r["show"] == V.SHOWED]
    log("%s: %d second round(s), %d showed, %d BOB, %d blank BOB Status | %s: %s"
        % (day, len(mine), len(showed), sum(1 for r in showed if r["bob"].strip().lower() == "bob"),
           sum(1 for r in showed if not r["bob"].strip()), head, ", ".join(lines) or "none"))
    return {"day": day, "words": words, "head": head, "lines": lines, "new_hires": p1, "starts": p2,
            "n_starts": len(starts)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--day", default="today", help="today (default) / yesterday / last / YYYY-MM-DD")
    ap.add_argument("--fill-lookback", type=int, default=-1,
                    help="run the Daily Update pass first (vantura --write) with this lookback; -1 = don't")
    ap.add_argument("--slack", action="store_true", help="post in #carlos-hidalgo-office-recruiting-11580")
    ap.add_argument("--text", choices=["aplayers"], help="text NEW A Players")
    ap.add_argument("--drop", action="store_true", help="put it in today's Morning Reports PDF (A Players)")
    ap.add_argument("--out", help="folder for the pictures")
    ap.add_argument("--force", action="store_true", help="send again")
    ap.add_argument("--confirmations", action="store_true",
                    help="Monday's classroom confirmations instead of the new-hires post")
    ap.add_argument("--friday-confirmations", action="store_true",
                    help="after the new-hires post: the confirmations too, on Fridays (Thursday before a Friday holiday)")
    ap.add_argument("--no-write", action="store_true", help="confirmations: leave the Secondary Status cells alone")
    a = ap.parse_args(argv)
    today = dt.datetime.now(V.CENTRAL).date()

    if a.fill_lookback >= 0:
        try:
            rc = V.main(["--write", "--lookback", str(a.fill_lookback)])
            log("Daily Update pass first: exit %s" % rc)
        except Exception as e:  # noqa: BLE001 -- the post still goes, off the tab as it is
            log("!! Daily Update pass failed (%s: %s) -- posting the tab as it stands" % (type(e).__name__, e))

    rows = read_rows()
    out_dir = Path(a.out) if a.out else OUT_DIR / today.isoformat()
    if a.confirmations:
        return confirmations(a, today, rows, out_dir)
    rc = new_hires(a, today, rows, out_dir)
    if a.friday_confirmations:
        try:
            due = confirm_day_due(today, holidays())
        except Exception as e:  # noqa: BLE001
            log("!! could not read the Holidays tab (%s: %s) -- Friday rule only" % (type(e).__name__, e))
            due = today.weekday() == 4
        if due:
            rc = max(rc, confirmations(a, today, read_rows(), out_dir))
        else:
            log("confirmations: not today (Fridays; Thursday before a Friday holiday)")
    return rc


def new_hires(a, today: dt.date, rows: List[Dict], out_dir: Path) -> int:
    day = pick_day(rows, a.day, today)
    if day is None:
        log("no second rounds in the last 4 days -- nothing to post")
        return 0
    b = build(rows, day, today, out_dir)
    if b is None:
        log("no second rounds on the Daily Update for %s -- nothing to post" % day)
        return 0
    pngs = [p for p in (b["new_hires"], b["starts"]) if p]
    log("pictures: %s" % ", ".join(str(p) for p in pngs))
    rc = 0
    if a.slack and not _done("slack|%s" % day, a.force):
        try:
            slack_post([("%s new hires <@%s>" % (b["words"], CARLOS_SLACK), b["new_hires"]),
                        ("*%s* <@%s>\n%s" % (b["head"], CARLOS_SLACK, "\n".join(b["lines"])), b["starts"])])
            _mark("slack|%s" % day)
            log("posted in the recruiting channel")
        except Exception as e:  # noqa: BLE001
            log("!! Slack post failed (%s: %s)" % (type(e).__name__, e))
            rc = 1
    if a.text and not _done("text|%s|%s" % (a.text, day), a.force):
        title = "%s new hires · %s — %s" % (b["words"], b["head"], ", ".join(b["lines"]).replace(":", ""))
        if text_aplayers(title, pngs, day):
            _mark("text|%s|%s" % (a.text, day))
        else:
            rc = 1
    if a.drop and not _done("drop|%s|%s" % (today, day), a.force):
        first = "%s %s new hires" % (b["words"], md(day)) if not b["words"].endswith(md(day)) else "%s new hires" % b["words"]
        text = first + ("\n%s — %s" % (b["head"], ", ".join(b["lines"]).replace(":", "")) if b["starts"] else "")
        got = drop_morning(text, pngs)
        log("morning file: %s" % got)
        _mark("drop|%s|%s" % (today, day))
    return rc


if __name__ == "__main__":
    sys.exit(main())
