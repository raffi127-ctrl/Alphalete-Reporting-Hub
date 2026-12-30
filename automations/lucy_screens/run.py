"""What each Lucy's monitor shows, kept on it. One tick, every minute.

Megan 2026-11-01: "I want the lucy screens to show different things and be on all
the time." Lucy 1 = Lucy's photo; Lucy 2 = what runs next + ICDs with ECO problems; Lucy 3 = every Lucy's reports today (each Lucy writes its
line to a shared tab each tick); Lucy 4 = every alert still needing a fix;
Lucy 5 = sales today; Lucy 6 = a large clock. New Year's looks: new_year.py.

Safari, not Chrome: chrome_guard closes a person's Chrome at 4am, and an open one
adopts the reports' launches (reference_browser_profile_collisions).
"""
import argparse
import base64
import datetime as dt
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import List, Optional

from automations.lucy_screens import feeds, new_year

REPO = Path(__file__).resolve().parents[2]
ALERTS_PAGE = REPO / "output" / "lucy_screens" / "alerts.html"
ALERTS = "alerts"
RUNS = "runs"
RUNS_PAGE = REPO / "output" / "lucy_screens" / "runs.html"
STATUS_TAB = "Screen Status"
STALE_AFTER = 300
PHOTO = "photo"
PHOTO_PAGE = REPO / "output" / "lucy_screens" / "photo.html"
CLOCK = "clock"
CLOCK_PAGE = REPO / "output" / "lucy_screens" / "clock.html"
SALES = "sales"
SALES_PAGE = REPO / "output" / "lucy_screens" / "sales.html"
NEXT = "next"
NEXT_PAGE = REPO / "output" / "lucy_screens" / "next.html"
PAGES = {ALERTS: ALERTS_PAGE, RUNS: RUNS_PAGE, PHOTO: PHOTO_PAGE, CLOCK: CLOCK_PAGE,
         SALES: SALES_PAGE, NEXT: NEXT_PAGE}
OPENED = REPO / "output" / "lucy_screens" / "opened.txt"
SCREENS = {
    # Measured 2026-11-03 20:10-20:16 CT with Lucy 1 OFF this page: the app
    # stalled exactly as often. One open tab here costs it nothing.
    "Lucy 1": PHOTO,     # Megan 2026-12-29: "swap the lucy 1 and lucy 2 screens"
    "Lucy 2": NEXT,
    "Lucy 3": RUNS,
    "Lucy 4": ALERTS,
    "Lucy 5": SALES,
    "Lucy 6": CLOCK,     # Megan 2026-12-30: "I want to keep the clock on 6 each month"
}
HISTORY_DAYS = 7   # Megan 2026-12-12: "everything not in green ... for the last 7 days"
IDLE_BEFORE_FRONT = 300
# "_incident · <key> · open 2026-11-01_" is incident_thread.marker(). The newest
# post for a key decides, whatever its state, so a closed one hides older opens.
_MARK = re.compile(r"_incident\s*·\s*([^\s·]+)\s*·\s*(\w+)")
_LINK = re.compile(r"<[^|>]+\|([^>]+)>")


def _title(text: str) -> str:
    line = next((x for x in text.splitlines() if x.strip()), "")
    line = re.sub(r"<[@!][^>]*>\s*", "", line)          # @Megan @Eve pings
    line = _LINK.sub(r"\1", line).replace("*", "").strip()
    line = re.sub(r":[a-z0-9_+-]+:\s*", "", line).strip()
    return html.unescape(line)   # Slack sends "->" as "-&gt;"; _rows escapes once


# GREEN (Megan 2026-12-12): "Lucy 4 should tell me everything not in green in the
# alerts channel for the last 7 days." Green is a ✅ on the post, a post that says
# RESOLVED, or one Lucy opens with a green circle or check ("Nothing to do",
# "is back"). Every other top-level post is listed, incident or not: the 2am
# ":key: SaraPlus wants a new password" post carries no incident marker and is
# exactly the kind that sits unanswered.
_GREEN_OPENERS = (":large_green_circle:", ":white_check_mark:", ":heavy_check_mark:", "\u2705")
_NOT_POSTS = {"channel_join", "channel_leave", "channel_topic", "channel_purpose",
              "channel_name", "pinned_item", "thread_broadcast"}
WAITING_MARK = "large_purple_circle"   # incident_thread.WAITING_REACTION


def is_green(m: dict) -> bool:
    text = (m.get("text") or "").strip()
    marks = [r.get("name") for r in m.get("reactions") or []]
    return ("white_check_mark" in marks or "RESOLVED" in text
            or text.startswith(_GREEN_OPENERS))


def open_alerts(messages: List[dict]) -> List[dict]:
    """Every top-level post that is not green, one row per incident key (the
    newest post for a key decides, so a closed one hides older opens). Newest first."""
    seen, out = set(), []
    for m in sorted(messages, key=lambda x: float(x["ts"]), reverse=True):
        if m.get("subtype") in _NOT_POSTS:
            continue
        if m.get("thread_ts") and m.get("thread_ts") != m.get("ts"):
            continue
        text = m.get("text") or ""
        hit = _MARK.search(text)
        key = hit.group(1) if hit else "post-" + str(m["ts"])
        if key in seen:
            continue
        seen.add(key)
        if hit and hit.group(2) != "open":
            continue
        if is_green(m):
            continue
        marks = [r.get("name") for r in m.get("reactions") or []]
        who = []
        for r in m.get("reactions") or []:
            if r.get("name") == "pending":
                who = [PEOPLE[u] for u in r.get("users") or [] if u in PEOPLE]
        out.append({"title": _title(text) or "(a post with no words)",
                    "ts": float(m["ts"]), "working": "pending" in marks,
                    "waiting": WAITING_MARK in marks, "who": ", ".join(who),
                    "replies": str(m.get("latest_reply") or "")})
    return out


# Who may show up as "working on it": the two people who triage this channel.
# Lucy's own id is left out on purpose -- her mark means a Claude session
# placed it, and the person's name is in the thread note instead.
PEOPLE = {"U04G5HJBGFN": "Megan", "U088E2KJEV8": "Eve"}
_NOTE = re.compile(r"Working on it\s*[\u2014-]+\s*([A-Za-z][\w.'-]*)")

# RAN CLEAN SINCE (Megan 2026-12-12). Cancel Feedback ran clean every day from
# 11/30 and still sat under "Being worked on -- Megan" for 12 days: a report
# that cannot prove it DELIVERED never closes its own alert, by design
# (delivery_check -- exit 0 is not green). What it does do is say so in the
# thread, with this sentence (incident_thread._UNVERIFIED_SENTENCE). When that
# is the newest thing a RUN said in the thread, the alert is not being worked
# on any more: it is waiting for somebody to check it went out and put a ✅.
CLEAN_NOTE = "nothing can confirm it delivered"
# Lines that say what a PERSON or triage thinks, not what a run did.
_NOT_RUN_LINES = ("*needs one of you", "*lucy has this", "*nothing to do",
                  "*waiting on", "working on it")
_RUN_FAILED = (":x:", ":rotating_light:", ":no_entry_sign:", "failed again today",
               "also failed today", "didn't run", "did not run", "crashed",
               "did not post")
THREADS = REPO / "output" / "lucy_screens" / "threads.json"
REREAD_AFTER = 600   # a reply edited in place ("Failed again today -- 6 more
                     # runs") does not move latest_reply, so re-read anyway


def who_in(replies: List[dict]) -> str:
    """Who holds the ⏳: the newest "Working on it -- X" reply, or "Lucy" when
    the newest is triage's "*Lucy has this.*" (her own retries put that ⏳ on,
    and it used to show an older person's name, or "someone"). Else ''.

    Every "Working on it" name is written by the machine that took the alert --
    the laptop's account, "Lucy" on a Lucy box (incident_thread.operator_name)
    -- so the screen never has to guess one (Megan 2026-12-13)."""
    for m in sorted(replies, key=lambda x: float(x["ts"]), reverse=True):
        text = (m.get("text") or "").strip()
        if text.lower().startswith("*lucy has this"):
            return "Lucy"
        hit = _NOTE.search(text) if text.startswith("Working on it") else None
        if hit:
            return hit.group(1)
    return ""


def ran_clean_at(replies: List[dict], parent_ts: float) -> Optional[float]:
    """When the run said "ran clean" -- if nothing failed after that, else None."""
    last_fail, last_clean = float(parent_ts), 0.0
    for m in replies:
        if abs(float(m.get("ts") or 0) - float(parent_ts)) < 1e-6:
            continue                                  # the post itself
        text = (m.get("text") or "").strip().lower()
        if text.startswith(_NOT_RUN_LINES):
            continue
        when = max(float(m.get("ts") or 0),
                   float((m.get("edited") or {}).get("ts") or 0))
        if CLEAN_NOTE in text:
            last_clean = max(last_clean, when)
        elif any(w in text for w in _RUN_FAILED):
            last_fail = max(last_fail, when)
    return last_clean if last_clean > last_fail else None


def fill_threads(alerts: List[dict], now: Optional[float] = None) -> None:
    """Who is on it, and whether it has run clean since. One thread read per
    alert, only when the thread moved or every 10 minutes; a failed read keeps
    what the last one knew."""
    from automations.shared import incident_thread as I, slack_retry
    now = now or time.time()
    try:
        cache = json.loads(THREADS.read_text())
    except Exception:  # noqa: BLE001
        cache = {}
    client, keep = None, {}
    for a in alerts:
        need_who = a["working"] and not a.get("who")
        if not (a.get("replies") or need_who):
            continue
        k = "%.6f" % a["ts"]
        c = cache.get(k) or {}
        if c.get("seen") != a.get("replies") or now - c.get("read_at", 0) >= REREAD_AFTER:
            try:
                client = client or I._client()
                r = slack_retry.read(client.conversations_replies,
                                     channel=I.CHANNEL, ts=k, limit=200)
                msgs = r.get("messages") or []
                c = {"seen": a.get("replies"), "read_at": now,
                     "who": who_in(msgs), "clean_at": ran_clean_at(msgs, a["ts"])}
            except Exception:  # noqa: BLE001
                pass
        keep[k] = c
        if need_who:
            a["who"] = c.get("who") or "someone"
        a["clean_at"] = c.get("clean_at")
    try:
        THREADS.parent.mkdir(parents=True, exist_ok=True)
        tmp = THREADS.with_suffix(".tmp")
        tmp.write_text(json.dumps(keep))
        tmp.replace(THREADS)
    except Exception:  # noqa: BLE001
        pass


def read_channel() -> List[dict]:
    """Newest pages back to the cutoff. No `oldest`: Slack twice answered that
    with an empty list and no error (2026-11-01), so stop on the ts ourselves."""
    from automations.shared import incident_thread as I, slack_retry
    client, msgs, cursor = I._client(), [], None
    cutoff = time.time() - HISTORY_DAYS * 86400
    while True:
        kw = dict(channel=I.CHANNEL, limit=200)
        if cursor:
            kw["cursor"] = cursor
        r = slack_retry.read(client.conversations_history, **kw)
        page_msgs = r.get("messages") or []
        msgs.extend(page_msgs)
        cursor = (r.get("response_metadata") or {}).get("next_cursor")
        if not cursor or not page_msgs or float(page_msgs[-1]["ts"]) < cutoff:
            return [m for m in msgs if float(m["ts"]) >= cutoff]


# Pink, every screen. Megan 2026-11-25: "can we make the others have more
# pink/girly screens". Problems stay true red and done stays green, so the
# pink never hides what a screen is saying.
PINK_BG = ("radial-gradient(ellipse at 50% 30%,#fff6f9 0%,#fde4ec 55%,#f8cddd 100%)"
           " fixed")
_BULBS = ("#ff7eb3", "#e8b64c", "#ffffff", "#f06598", "#9fd8c0", "#ffc2d9")


_GARLAND_CSS = "\n".join(x for x in new_year.CSS.splitlines() if x.startswith((".gar", ".sp", ".bk", ".ht")))


def lights(now: float, left: bool = True) -> str:
    """Twinkle lights along the top while Lucy 1 shows Christmas Lucy (Nov 25 -
    Jan 1), so the four screens match. Empty the rest of the year."""
    if new_year.holiday(now):
        return f"<style>{_GARLAND_CSS} .gar{{z-index:0}} body>h1,.sub,.cols,iframe{{position:relative;z-index:1}}</style>{new_year.greenery(left, now)}"
    if not is_christmas(dt.date.fromtimestamp(now)):
        return ""
    bulbs = "".join(
        f'<i style="background:{_BULBS[k % 6]};box-shadow:0 0 8px {_BULBS[k % 6]};'
        f'animation-delay:{(k % 5) * 0.45:.2f}s"></i>' for k in range(32))
    return ('<style>.lights{position:fixed;top:0;left:0;right:0;height:22px;display:flex;'
            'justify-content:space-around;border-top:2px solid #3d6b4f;pointer-events:none;z-index:5}'
            '.lights i{width:10px;height:15px;border-radius:50%;margin-top:2px;'
            'animation:tw 2.4s ease-in-out infinite}@keyframes tw{50%{opacity:.35}}</style>'
            f'<div class="lights">{bulbs}</div>')


def write_clock(now: Optional[float] = None) -> None:
    _write(CLOCK_PAGE, new_year.clock_page(now or time.time()))


def _age(ts: float, now: float) -> str:
    mins = int((now - ts) // 60)
    if mins < 60:
        return f"{mins}m"
    return f"{mins // 60}h" if mins < 1440 else f"{mins // 1440}d"


def _rows(items: List[dict], now: float) -> str:
    if not items:
        return '<div class="none">none</div>'
    out = []
    for a in items:
        pill = ("ran clean " + _age(a["clean_at"], now) + " ago") if a.get("clean_at") else a.get("who")
        out.append(f'<div class="row"><span class="t">{html.escape(a["title"])}</span>'
                   + (f'<span class="who">{html.escape(pill)}</span>' if pill else "")
                   + f'<span class="age">{_age(a["ts"], now)}</span></div>')
    return "".join(out)


def _section(cls: str, label: str, items: List[dict], now: float) -> str:
    if not items:
        return ""
    return f'<h2 class="{cls}">{label} ({len(items)})</h2>{_rows(items, now)}'


def by_day(messages: List[dict], alerts: List[dict], now: float) -> List[tuple]:
    """[(day, fixed, all)] for the last HISTORY_DAYS days, today last: Lucy 4's
    champagne glasses. Same rule as open_alerts (the newest post for a key
    decides), so a glass and the list never disagree. An "all is well" post was
    never an alert, and a superseded one is counted under its newer post."""
    still, seen, tally = {a["ts"] for a in alerts}, set(), {}
    for m in sorted(messages, key=lambda x: float(x["ts"]), reverse=True):
        text = (m.get("text") or "").strip()
        if (m.get("subtype") in _NOT_POSTS
                or (m.get("thread_ts") and m.get("thread_ts") != m.get("ts"))):
            continue
        hit = _MARK.search(text)
        key = hit.group(1) if hit else "post-" + str(m["ts"])
        if key in seen:
            continue
        seen.add(key)
        is_open = float(m["ts"]) in still
        if not is_open and ((hit and hit.group(2) == "superseded")
                            or (not hit and text.startswith(_GREEN_OPENERS))):
            continue
        fixed, total = tally.get(dt.date.fromtimestamp(float(m["ts"])), (0, 0))
        tally[dt.date.fromtimestamp(float(m["ts"]))] = (fixed + (not is_open), total + 1)
    today = dt.date.fromtimestamp(now)
    days = [today - dt.timedelta(days=k) for k in range(HISTORY_DAYS - 1, -1, -1)]
    return [("Today" if d == today else d.strftime("%a"), *tally.get(d, (0, 0))) for d in days]


def page(alerts: Optional[List[dict]], now: float, days: Optional[List[tuple]] = None) -> str:
    """alerts=None means Slack could not be read: never drawn as all clear.

    The headline is every post that is not green (Megan 2026-12-12). Below it,
    the ones nobody is on yet first, then what is already moving: ran clean and
    only needs a ✅, somebody on it (the :pending: mark), waiting on a source or
    an approval (the purple mark)."""
    stamp = dt.datetime.fromtimestamp(now).strftime("%I:%M %p").lstrip("0")
    sections = ""
    party = new_year.holiday(now)
    if alerts is None and party:
        return new_year.alerts_page(None, now, HISTORY_DAYS)
    if alerts is None:
        big, cls = "Can't read Slack right now", "bad"
    else:
        clean = [a for a in alerts if a.get("clean_at")]
        working = [a for a in alerts if a["working"] and not a.get("clean_at")]
        waiting = [a for a in alerts if a.get("waiting") and not a["working"]
                   and not a.get("clean_at")]
        todo = [a for a in alerts if not (a.get("clean_at") or a["working"]
                                          or a.get("waiting"))]
        if party:
            def cards(items):
                return [{"title": a["title"], "age": _age(a["ts"], now),
                         "who": f"ran clean {_age(a['clean_at'], now)} ago" if a.get("clean_at")
                         else a.get("who") or ""} for a in items]
            return new_year.alerts_page(
                [("Nobody on it yet", "red", cards(todo)),
                 ("Being worked on", "pink", cards(working)),
                 ("Waiting on a source or an approval", "purple", cards(waiting)),
                 ("Ran clean: check it, then \u2705", "green", cards(clean))], now, HISTORY_DAYS, days)
        if not alerts:
            big, cls = "All green", "good"
        else:
            big, cls = f"{len(alerts)} not green", ("bad" if todo else "work")
            sections = (
                f'<h2 class="bad">Nobody on it yet ({len(todo)})</h2>{_rows(todo, now)}'
                + _section("work", "Ran clean since &mdash; check it went out, then &#9989;", clean, now)
                + _section("work", "Being worked on", working, now)
                + _section("wait", "Waiting on a source or an approval", waiting, now))
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="refresh" content="60"><title>Alerts</title><style>
html{{min-height:100%}}
body{{margin:0;background:{PINK_BG};color:#4a1f33;font:bold 24px Georgia,serif;padding:40px 36px 28px}}
h1{{margin:0 0 4px;font-size:46px}} .good{{color:#2f7a3d}} .bad{{color:#b3122e}} .work{{color:#a3164f}} .wait{{color:#7b3fa0}}
h2{{font-size:28px;margin:26px 0 10px;padding-bottom:6px;border-bottom:2px solid #f3bfd3}}
.sub{{color:#b0477a;font-size:20px;margin-bottom:20px}} .stale{{display:none;color:#b3122e}}
.row{{display:flex;align-items:center;gap:18px;background:#fff;border:1px solid #f3bfd3;
border-radius:14px;padding:12px 18px;margin-bottom:8px;box-shadow:0 2px 8px rgba(224,90,141,.10)}}
.t{{flex:1}} .age{{color:#b0477a;min-width:60px;text-align:right}}
.none{{color:#b0477a;font-weight:normal;padding:4px 18px}}
.who{{font-size:18px;padding:5px 14px;border-radius:99px;background:#fbd3e2;color:#a3164f;white-space:nowrap}}
</style></head><body>{lights(now)}<h1 class="{cls}">{html.escape(big)}</h1>
<div class="sub">&#127872; #claudecorrections-and-requests &middot; last {HISTORY_DAYS} days &middot; updated {stamp}
<span class="stale" id="s"> &middot; THIS SCREEN STOPPED UPDATING</span></div>{sections}
<script>if(Date.now()-{int(now * 1000)}>600000)document.getElementById("s").style.display="inline"</script>
</body></html>"""


def write_alerts() -> None:
    now = time.time()
    try:
        msgs = read_channel()
        if not msgs:  # this channel is never silent for 14 days: an empty read
            raise RuntimeError("Slack returned no messages")  # is not all clear
        alerts = open_alerts(msgs)
        fill_threads(alerts, now)
    except Exception as e:  # noqa: BLE001
        print(f"slack read failed: {type(e).__name__}: {str(e)[:120]}")
        if ALERTS_PAGE.exists():
            return  # keep the last good list; its own stale warning takes over
        alerts = None
    ALERTS_PAGE.parent.mkdir(parents=True, exist_ok=True)
    tmp = ALERTS_PAGE.with_suffix(".tmp")
    tmp.write_text(page(alerts, now, by_day(msgs, alerts, now) if alerts is not None else None),
                   encoding="utf-8")
    tmp.replace(ALERTS_PAGE)


# --- Lucy 3: every Lucy's reports today ------------------------------------
_GOOD = {"DONE"}
_WAIT = {"PENDING", "STILL_TRYING"}
# The batch itself (shown as its reports) and this screen are not reports.
_NOT_REPORTS = {"automations.lucy_screens.run", "automations.day_orchestrator.run"}
# `runner` too: office_metrics and b2b_metrics are named that, so a Lucy busy
# with office metrics read "Nothing running right now" (Lucy 5, 2026-12-30).
_RUN_MOD = re.compile(r"-m\s+(automations\.[\w.]+\.run(?:ner)?)\b(.*)")


def _seconds(etime: str) -> int:
    days, _, rest = etime.strip().rpartition("-")
    parts = [int(x) for x in rest.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return int(days or 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


def _names() -> dict:
    """module -> display name, from the schedule. Several entries can share one
    module (office metrics), so the args pick between them where they can."""
    cfg = json.loads((REPO / "automations" / "day_orchestrator"
                      / "schedule_config.json").read_text(encoding="utf-8"))
    out = {}
    for rid, e in (cfg.get("reports") or cfg).items():
        cmd = e.get("command") if isinstance(e, dict) else None
        if cmd:
            out.setdefault(cmd[0], []).append(
                (e.get("base_args") or [], e.get("display_name") or rid))
    return out


def running_now(ps_out: str, names: dict) -> List[dict]:
    """Reports running this second, parents only (a wrapper and its child are one)."""
    out, seen = [], set()
    for line in ps_out.splitlines():
        parts = line.strip().split(None, 1)
        hit = _RUN_MOD.search(parts[1]) if len(parts) == 2 else None
        if not hit or hit.group(1) in _NOT_REPORTS:
            continue
        mod, args = hit.group(1), hit.group(2).split()
        options = names.get(mod) or []
        best = next((n for b, n in options if b and all(x in args for x in b)), None)
        name = best or (options[0][1] if len(options) == 1 else
                        mod.split(".")[1].replace("_", " ").title())
        if name not in seen:
            seen.add(name)
            out.append({"name": name, "secs": _seconds(parts[0])})
    return sorted(out, key=lambda x: -x["secs"])


def snapshot(day: Optional[str] = None) -> dict:
    day = day or dt.date.today().isoformat()
    path = REPO / "output" / "day_state" / f"{day}.json"
    reports = []
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        for rid, r in (data.get("reports") or {}).items():
            if r.get("status") != "SKIPPED":
                reports.append({"name": r.get("display_name") or rid,
                                "status": r.get("status")})
    ps = subprocess.run(["ps", "-axo", "etime=,command="], stdout=subprocess.PIPE,
                        text=True).stdout
    return {"day": day, "at": time.time(), "reports": reports,
            "running": running_now(ps, _names()), "next": new_year.upcoming()}


def _status_ws():
    from automations.day_orchestrator.control_books import HEARTBEAT_BOOK
    from automations.recruiting_report.fill import open_by_key
    import gspread
    book = open_by_key(HEARTBEAT_BOOK)
    try:
        return book.worksheet(STATUS_TAB)
    except gspread.WorksheetNotFound:
        return book.add_worksheet(STATUS_TAB, rows=20, cols=3)


def publish(machine: str) -> None:
    """This Lucy's line on the shared tab, found by machine name in column A."""
    ws = _status_ws()
    names = ws.col_values(1)
    row = names.index(machine) + 1 if machine in names else len(names) + 1
    ws.update([[machine, json.dumps(snapshot())]], f"A{row}:B{row}",
              value_input_option="RAW")


def read_fleet() -> dict:
    return {r[0]: json.loads(r[1]) for r in _status_ws().get_all_values()
            if len(r) > 1 and r[0] and r[1]}


def _clock(secs: int) -> str:
    return f"{secs // 3600}h {secs % 3600 // 60}m" if secs >= 3600 else f"{secs // 60}m"


def _column(machine: str, snap: Optional[dict], now: float) -> str:
    title = f"<h2>{html.escape(machine)}</h2>"
    if not snap or now - snap.get("at", 0) > STALE_AFTER:
        return f'<div class="col">{title}<div class="off">No update from this Lucy</div></div>'
    reports = snap.get("reports") or []
    finished = [r for r in reports if r["status"] not in _WAIT]
    pct = round(100 * len(finished) / len(reports)) if reports else 0
    bar = (f'<div class="bar"><i style="width:{pct}%"></i></div>'
           f'<div class="n">{len(finished)} of {len(reports)} reports finished</div>')
    live = "".join(
        f'<div class="live"><div class="r"><span>{html.escape(r["name"])}</span>'
        f'<b>{_clock(r["secs"])}</b></div><div class="move"></div></div>'
        for r in snap.get("running") or []) or '<div class="idle">Nothing running right now</div>'
    bad = [r["name"] for r in reports if r["status"] not in _GOOD | _WAIT]
    wait = [r["name"] for r in reports if r["status"] in _WAIT]
    done = [r["name"] for r in reports if r["status"] in _GOOD]
    # Big: what is running, broken or left (Megan 2026-12-30: "it's hard for me to
    # see what is running / what is left to run"). _FIT sizes it to the column.
    big = _lines("bad", bad)
    if wait:
        big += f'<div class="cap">Left to run ({len(wait)})</div>' + _lines("wait", wait)
    small = f'<div class="list"><div class="cap">Done ({len(done)})</div>{_lines("ok", done)}</div>' if done else ""
    return f'<div class="col">{title}{bar}<div class="big">{live}{big}</div>{small}</div>'


def _lines(cls: str, names: List[str]) -> str:
    """One line per name; the same name many times is one line with its count."""
    return "".join(f'<div class="l {cls}">{f"<b>{k}&times;</b> " if k > 1 else ""}{html.escape(n)}</div>'
                   for n, k in Counter(names).items())


# Largest text that still shows every report left, with room under it for some of
# the done ones. A long list drops to one line per report before it gets small.
_FIT = """<script>document.querySelectorAll(".col").forEach(function(c){var b=c.querySelector(".big"),d=c.querySelector(".list");
if(!b)return;var room=c.getBoundingClientRect().bottom-12-(d?Math.min(d.scrollHeight,130):0);
[24,23,22,21,20,19,18,17,16,-17,-16,-15,-14,-13].some(function(s){b.style.fontSize=Math.abs(s)+"px";b.className=s<0?"big one":"big";
return b.getBoundingClientRect().bottom<=room})})</script>"""


def runs_page(fleet: dict, now: float) -> str:
    # ONLINE_RUNNERS: a Lucy still being set up has no column yet, and the
    # grid is as wide as the boxes that are actually running (it was a fixed
    # 4 until Lucy 5 & 6, 2026-12-16).
    from automations.shared.fleet import ONLINE_RUNNERS
    title, brand = "Reports Today &#127872;", ""
    if new_year.holiday(now):   # colors only, same page
        title = f'Reports Today <span style="font:600 16px Avenir Next,Avenir,sans-serif;letter-spacing:.3em;text-transform:uppercase;color:#ffe0a0;margin-left:16px">{new_year.holiday(now)}</span>'
        brand = f"<style>{new_year.runs_css(now)}</style>"
    stamp = dt.datetime.fromtimestamp(now).strftime("%I:%M %p").lstrip("0")
    cols = "".join(_column(m, fleet.get(m), now) for m in ONLINE_RUNNERS)
    n_cols = max(1, len(ONLINE_RUNNERS))
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="refresh" content="60"><title>Reports Today</title><style>
html,body{{height:100%}}
body{{margin:0;background:{PINK_BG};color:#4a1f33;font:bold 15px Georgia,serif;padding:28px 22px 18px;box-sizing:border-box;overflow:hidden}}
h1{{margin:0;font:700 40px "Snell Roundhand","Brush Script MT",cursive;line-height:1;color:#c2185b}} .sub{{color:#b0477a;margin:2px 0 10px}}
.stale{{display:none;color:#b3122e}} .cols{{display:grid;grid-template-columns:repeat({n_cols},1fr);gap:12px;height:calc(100% - 80px)}}
.col{{background:#fff;border:1px solid #f3bfd3;border-radius:14px;padding:10px 12px;overflow:hidden;box-shadow:0 2px 10px rgba(224,90,141,.12)}}
h2{{margin:0 0 6px;font-size:24px;color:#d6337f}} .n{{margin:4px 0 8px}}
.bar{{height:14px;background:#f8d7e4;border-radius:99px;overflow:hidden}} .bar i{{display:block;height:100%;background:linear-gradient(90deg,#f39bbd,#e05a8d)}}
.live{{background:#fdeaf1;border-radius:10px;padding:6px 8px;margin-bottom:6px}} .r{{display:flex;justify-content:space-between;gap:8px}}
.move{{height:6px;margin-top:5px;border-radius:9px;background:repeating-linear-gradient(90deg,#e05a8d 0 18px,#f8d7e4 18px 36px);background-size:72px 6px;animation:m 2s linear infinite}}
@keyframes m{{to{{background-position:72px 0}}}}
.idle{{color:#b0477a;margin-bottom:6px}} .off{{color:#b3122e;font-size:20px}}
.list{{border-top:1px solid #f3bfd3;padding-top:6px;margin-top:8px;font-size:13px;line-height:15px}} .list .l,.one .l{{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.big{{font-size:20px;line-height:1.18}} .big .l{{margin-bottom:.28em;padding-left:1em;text-indent:-1em}} .big .cap{{margin:.5em 0 .3em}} .big .l b{{white-space:nowrap}}
.one .l{{margin-bottom:.12em!important}} .big .idle{{font-size:.82em;white-space:nowrap}} .big .r span{{overflow-wrap:anywhere}} .big .r b{{white-space:nowrap}}
.l:before{{content:"● "}} .ok:before{{color:#2f7a3d}} .wait:before{{color:#a99aa1}} .bad{{color:#b3122e}}
</style>{brand}</head><body>{lights(now, left=False)}<h1>{title}</h1>
<div class="sub">Red = problem &middot; grey = still to run &middot; green = done &middot; updated {stamp}
<span class="stale" id="s"> &middot; THIS SCREEN STOPPED UPDATING</span></div>
<div class="cols">{cols}</div>
{_FIT}
<script>if(Date.now()-{int(now * 1000)}>600000)document.getElementById("s").style.display="inline"</script>
</body></html>"""


def write_runs() -> None:
    try:
        fleet = read_fleet()
    except Exception as e:  # noqa: BLE001
        print(f"status read failed: {type(e).__name__}: {str(e)[:120]}")
        return  # keep the last good page; its stale warning takes over
    RUNS_PAGE.parent.mkdir(parents=True, exist_ok=True)
    tmp = RUNS_PAGE.with_suffix(".tmp")
    tmp.write_text(runs_page(fleet, time.time()), encoding="utf-8")
    tmp.replace(RUNS_PAGE)


def _report_running() -> bool:
    out = subprocess.run(["pgrep", "-f", r"automations\..*\.run"],
                         stdout=subprocess.PIPE, text=True).stdout.split()
    return any(int(p) != os.getpid() for p in out)


def _idle_seconds() -> float:
    """Since a person last touched this machine. Unreadable = 0, so we hold back."""
    out = subprocess.run(["ioreg", "-c", "IOHIDSystem"], stdout=subprocess.PIPE,
                         text=True).stdout
    hit = re.search(r'"HIDIdleTime" = (\d+)', out)
    return int(hit.group(1)) / 1e9 if hit else 0


def _marker(boot: str, target: str, version: str = "") -> str:
    return f"{boot} {target} {version}".rstrip()


def _needs_open(target: str, boot: str, opened: str, version: str = "") -> bool:
    """Once per restart, per page, and per look of the photo. "Safari is running"
    can't stand in for this: Safari was already open on Lucy 3, so her page never
    appeared (2026-11-01)."""
    return opened != _marker(boot, target, version)


def _photo_version(target: str) -> str:
    """A new look for Lucy 1's photo (Christmas, Jan 2's swap back) opens it once
    more. The plain page had no refresh of its own, so Safari kept showing the old
    one until a restart (2026-11-25). The other pages refresh themselves: ""."""
    if target != PHOTO or not PHOTO_PAGE.exists():
        return ""
    return hashlib.sha1(PHOTO_PAGE.read_bytes()).hexdigest()[:10]


CHRISTMAS_PAGE = Path(__file__).with_name("christmas.html")


def is_christmas(today: dt.date) -> bool:
    """Nov 25 through Jan 1. Megan 2026-11-25: a girly Christmas Lucy, pink Santa
    hat, on Lucy 1's screen. Jan 2 she goes back to the everyday photo by herself."""
    return (today.month, today.day) >= (11, 25) or (today.month, today.day) <= (1, 1)


def write_photo(today: Optional[dt.date] = None) -> None:
    # Inside the page: Safari won't load a local image from another folder, so a
    # file:// src drew nothing on Lucy 2 (2026-11-01).
    PHOTO_PAGE.parent.mkdir(parents=True, exist_ok=True)
    today = today or dt.date.today()
    if new_year.is_new_year(today):
        PHOTO_PAGE.write_text(new_year.countdown_page(today), encoding="utf-8")
        return
    if new_year.is_valentine(today):
        PHOTO_PAGE.write_text(new_year.valentine_page(today), encoding="utf-8")
        return
    if new_year.is_patrick(today):
        PHOTO_PAGE.write_text(new_year.patrick_page(today), encoding="utf-8")
        return
    if new_year.is_spring(today):
        PHOTO_PAGE.write_text(new_year.spring_page(today), encoding="utf-8")
        return
    if is_christmas(today):
        raw = (REPO / "resources" / "lucy-photo-hires.png").read_bytes()
        img = "data:image/png;base64," + base64.b64encode(raw).decode()
        page = CHRISTMAS_PAGE.read_text(encoding="utf-8").replace("__PHOTO__", img)
        PHOTO_PAGE.write_text(page, encoding="utf-8")
        return
    raw = (REPO / "resources" / "lucy-avatar.png").read_bytes()
    img = "data:image/png;base64," + base64.b64encode(raw).decode()
    # The refresh lets a new version of this page (and Jan 2's swap back) show up
    # without waiting for a restart: keep_open only re-opens Safari after one.
    PHOTO_PAGE.write_text(
        '<!doctype html><html><head><meta charset="utf-8">'
        '<meta http-equiv="refresh" content="600"><title>Lucy</title><style>'
        "html,body{height:100%;margin:0;background:#fde4ec}"
        "body{display:flex;align-items:center;justify-content:center}"
        f'img{{height:80vh;border-radius:50%}}</style></head><body><img src="{img}">'
        "</body></html>", encoding="utf-8")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def write_sales(now: Optional[float] = None) -> None:
    now = now or time.time()
    today = dt.date.fromtimestamp(now)
    if new_year.is_balloons(today):
        _write(SALES_PAGE, new_year.balloons_page(str(new_year.coming_year(today))))
    elif new_year.is_valentine(today):
        _write(SALES_PAGE, new_year.love_note_page(now))
    elif new_year.is_patrick(today):
        _write(SALES_PAGE, new_year.pot_page(feeds.sales(now), feeds.last_week(now), now))
    elif new_year.is_spring(today):
        _write(SALES_PAGE, new_year.garden_page(feeds.sales(now), now))
    else:
        _write(SALES_PAGE, new_year.sales_page(feeds.sales(now), now))


def write_next(now: Optional[float] = None) -> None:
    now = now or time.time()
    try:
        fleet = read_fleet()
    except Exception as e:  # noqa: BLE001
        print(f"status read failed: {type(e).__name__}: {str(e)[:120]}")
        return  # keep the last good page; its stale warning takes over
    # A Lucy that went quiet still has the times she last sent; those stay true.
    _write(NEXT_PAGE, new_year.next_page(new_year.merge_next(fleet, now),
                                         feeds.eco_problems(now), now))


def keep_display_on() -> None:
    """Megan 2026-11-23: Lucy 1's monitor went black while the Mac was up, on AC,
    SleepDisabled=1, and this job ticking clean. `pmset disablesleep 1` stops the
    SYSTEM sleeping, not the display's own sleep timer, and nothing here held the
    display. Each tick asks for 90s of no display sleep; ticks are 60s apart, so
    the overlap keeps it on for good.

    -d only, never -u: -u declares a person at the machine, which can reset the
    idle clock keep_open waits on before bringing the page back. Its own session,
    so launchd doesn't kill it with this tick's process group."""
    if sys.platform != "darwin":
        return
    try:
        subprocess.Popen(["/usr/bin/caffeinate", "-d", "-t", "90"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


VIEWER_SRC = Path(__file__).with_name("viewer.js")
VIEWER_APP = REPO / "output" / "lucy_screens" / "Lucy Screen.app"
VIEWER_STAMP = REPO / "output" / "lucy_screens" / "viewer.sha"


def _viewer_running() -> bool:
    return subprocess.run(["pgrep", "-f", f"{VIEWER_APP}/Contents/MacOS/"],
                          stdout=subprocess.DEVNULL).returncode == 0


def viewer(page_file: Path) -> Optional[Path]:
    """The full-screen window this Lucy's page shows in (viewer.js), built on this
    Mac once per version and page. Megan 2026-11-25: in Safari Lucy 2 "is showing
    as a webpage and not just a fully screen desktop like image", then "the others"
    the same. None = Safari, as before."""
    if sys.platform != "darwin":
        return None
    src = VIEWER_SRC.read_text(encoding="utf-8").replace(
        "__PAGE__", json.dumps(str(page_file)))
    sha = hashlib.sha1(src.encode("utf-8")).hexdigest()[:10]
    built = VIEWER_STAMP.read_text(encoding="utf-8") if VIEWER_STAMP.exists() else ""
    if built == sha and (VIEWER_APP / "Contents" / "MacOS").is_dir():
        return VIEWER_APP
    if _viewer_running():  # an older build: the new one takes its place
        subprocess.run(["pkill", "-f", f"{VIEWER_APP}/Contents/MacOS/"], check=False)
    script = VIEWER_STAMP.with_name("viewer.js")
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(src, encoding="utf-8")
    shutil.rmtree(VIEWER_APP, ignore_errors=True)
    done = subprocess.run(["osacompile", "-l", "JavaScript", "-s", "-o",
                           str(VIEWER_APP), str(script)],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if done.returncode != 0:
        print(f"viewer build failed: {done.stderr.strip()[:160]}")
        return None
    VIEWER_STAMP.write_text(sha, encoding="utf-8")
    return VIEWER_APP


def keep_open(target: str) -> None:
    """Open it after a restart; otherwise bring it back in front once it has been
    covered. Megan 2026-11-01: Lucy 1 kept leaving the page as automations ran.
    Holds back while a report runs (a covered Chrome can stall its capture) and
    while a person is using the machine. Plain `open -a` so no new tab each tick.
    Each page shows full screen in its own window (viewer), not a Safari tab.

    The viewer keeps ITSELF in front (Megan 2026-11-25: "we need these screens to
    run up front all the time - the working screens are mostly all I see"), so
    here it is only started when it isn't running. Never `open` a running one:
    that re-shows it over a person using the machine. It floats over the reports
    without holding them back -- measured 2026-11-25: a real Chrome under it
    stayed 'visible' and kept drawing ~60 frames/s, never throttled."""
    app = viewer(PAGES[target]) if target in PAGES else None
    if app is not None:
        if not _viewer_running():
            subprocess.run(["open", str(app)], check=False)
        return
    boot = subprocess.run(["sysctl", "-n", "kern.boottime"], stdout=subprocess.PIPE,
                          text=True).stdout.strip()
    opened = OPENED.read_text(encoding="utf-8") if OPENED.exists() else ""
    running = subprocess.run(["pgrep", "-x", "Safari"],
                             stdout=subprocess.DEVNULL).returncode == 0
    version = _photo_version(target)
    if not running or _needs_open(target, boot, opened, version):
        url = PAGES[target].as_uri() if target in PAGES else target
        subprocess.run(["open", "-a", "Safari", url], check=False)
        OPENED.parent.mkdir(parents=True, exist_ok=True)
        OPENED.write_text(_marker(boot, target, version), encoding="utf-8")
    elif not _report_running() and _idle_seconds() > IDLE_BEFORE_FRONT:
        subprocess.run(["open", "-a", "Safari"], check=False)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", action="store_true",
                    help="write the alerts page only, open nothing")
    a = ap.parse_args()
    if a.preview:
        write_alerts()
        print(ALERTS_PAGE)
        return 0
    from automations.shared.hub_identity import machine_name
    machine = machine_name()
    try:
        publish(machine)
    except Exception as e:  # noqa: BLE001 — never stops this Lucy's own screen
        print(f"status publish failed: {type(e).__name__}: {str(e)[:120]}")
    target = SCREENS.get(machine)
    if target is None:
        return 0  # no page chosen yet; it still reports its runs to Lucy 3
    if target == ALERTS:
        write_alerts()
    elif target == RUNS:
        write_runs()
    elif target == PHOTO:
        write_photo()
    elif target == CLOCK:
        write_clock()
    elif target == SALES:
        write_sales()
    elif target == NEXT:
        write_next()
    keep_display_on()
    keep_open(target)
    if machine == "Lucy 3":   # last: a slow relay never holds up her own screen
        try:
            from automations.lucy_screens import raf_screen
            raf_screen.send()
        except Exception as e:  # noqa: BLE001
            print(f"raf screen send failed: {type(e).__name__}: {str(e)[:120]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
