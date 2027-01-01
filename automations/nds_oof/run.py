"""NDS (RES AT&T OOF) -- knocks board, 15-min gaps, call-outs, for Carlos's crew.

    python -m automations.nds_oof.run                 # dry run: pull, render, print
    python -m automations.nds_oof.run --send          # post + queue the texts
    python -m automations.nds_oof.run --send --force  # ignore the clock (hand run)
    python -m automations.nds_oof.run --board         # force the board this tick

ONE TICK, EVERY 15 MINUTES (the LaunchAgent). Each tick opens ONE Ownerville
session as Carlos (this machine's login), pins the RES AT&T OOF campaign,
reads the Time Tracker feed for the gaps, and -- once an hour -- the
Disposition by Rep grid for the board. Then:

  * NDS 15 min gaps (typed, longest-dark first) -> the day's "NDS 15 Min
    Gaps" thread in #alphalete-gp-sales + a text to NEW A Players and
    ATT B2B Leaders. Never an empty list [[feedback_never_post_blank]].
  * NDS Knocks Board (picture, the same renderer every knocks board uses)
    -> the day's "NDS Knocks Board" thread + the same two texts. Hourly.
  * NDS call-out -> loose in #alphalete-gp-sales, once an hour: reps over
    the line whose SaraPlus credit-check count has not moved (the relay's
    records for carlos-b2batt), through icd_alerts.gap_callouts' own lines.

TEXTS ARE HANDED TO THE POLLER (text_dispositions manifests), exactly as the
Box gaps are: this job's identity has no Messages consent, the poller's does.

Replaces the Fiber reports off Raf's login (Carlos 2026-10-19). Raf's own
rooms are not touched by anything here.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.nds_oof import config as C
from automations.shared.day_override import weekday as _wd

OUTPUT_DIR = Path(__file__).resolve().parents[2] / "output" / "nds_oof"


def _log(msg: str = "") -> None:
    print("[nds] " + msg, flush=True)


# --- clock -------------------------------------------------------------------
def text_only(day: dt.date) -> bool:
    """A config.TEXT_ONLY_DAYS date: board + gaps go by text, nothing else."""
    return day.isoformat() in getattr(C, "TEXT_ONLY_DAYS", {})


def text_day_alerts(day: dt.date) -> bool:
    """A config.TEXT_DAY_ALERTS date: no-dispo + GPS texts go out too."""
    return day.isoformat() in getattr(C, "TEXT_DAY_ALERTS", ())


def _window(now: dt.datetime):
    if now.date().isoformat() in getattr(C, "OFF_DAYS", ()):
        return None                  # config.OFF_DAYS: nothing goes out today
    extra = getattr(C, "TEXT_ONLY_DAYS", {}).get(now.date().isoformat())
    if extra:                        # its own hours, Sunday included
        return extra
    wd = _wd(now)
    if wd == 6:
        return None
    start, stop = (C.SATURDAY_START, C.SATURDAY_STOP) if wd == 5 else (C.WEEKDAY_START, C.WEEKDAY_STOP)
    start = getattr(C, "START_OVERRIDES", {}).get(now.date().isoformat(), start)
    stop = getattr(C, "STOP_OVERRIDES", {}).get(now.date().isoformat(), stop)
    return start, stop


def in_window(now: dt.datetime) -> bool:
    win = _window(now)
    if not win:
        return False
    (sh, sm), (eh, em) = win
    return (sh, sm) <= (now.hour, now.minute) <= (eh, em)


def _clock(now: dt.datetime) -> str:
    hour = now.hour % 12 or 12
    return "%d:%02d %s" % (hour, now.minute, "AM" if now.hour < 12 else "PM")


def _state() -> Dict:
    try:
        return json.loads(C.STATE_PATH.read_text())
    except Exception:  # noqa: BLE001
        return {}


def _save(state: Dict) -> None:
    C.STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = C.STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1, sort_keys=True))
    tmp.replace(C.STATE_PATH)


def _due(state: Dict, key: str, every_min: int, now: dt.datetime) -> bool:
    last = state.get(key)
    if not last:
        return True
    try:
        last_at = dt.datetime.fromisoformat(last)
    except ValueError:
        return True
    # A minute of slack so a 15-minute tick that fires at :14:30 still counts.
    return (now - last_at) >= dt.timedelta(minutes=every_min - 1)


def _board_due(state: Dict, now: dt.datetime) -> bool:
    """ONE BOARD PER CLOCK HOUR, not one per 60 elapsed minutes. The first
    board on 2026-10-21 went at 2:02, every later one at :02, and the 9:00
    pass saw '58 minutes since the last board' and skipped -- 9:15 was past
    the window, so the day's last board was 8:02 (Carlos: 'this is the last
    one i got texted'). Keyed on the hour, the 9:00 pass always draws."""
    last = state.get("board_at")
    if not last:
        return True
    try:
        last_at = dt.datetime.fromisoformat(last)
    except ValueError:
        return True
    return _board_slot(last_at) != _board_slot(now)


def _board_slot(t: dt.datetime):
    """The board slot `t` falls in: every BOARD_EVERY_MIN of the clock (:00
    and :30), or the named slots of an hour that has them (Saturday 10:15 /
    10:30 / 10:45). One board per slot, however late the tick runs."""
    extras = [m for (h, m) in (C.SAT_EXTRA_BOARD_SLOTS if _wd(t) == 5
                               else C.EXTRA_BOARD_SLOTS) if h == t.hour]
    if extras:                       # an hour with its own named slots
        sub = sum(1 for m in extras if t.minute >= m)
    else:                            # otherwise one board per BOARD_EVERY_MIN
        sub = t.minute // C.BOARD_EVERY_MIN
    return (t.date(), t.hour, sub)


# --- text --------------------------------------------------------------------
def gaps_text(over: List[Dict], now: dt.datetime) -> str:
    """'NDS 15 min gaps — 3:15 PM' + 'Name - N min', longest first."""
    from automations.b2b_dispositions import capture as cap
    lines = []
    for r in sorted(over, key=lambda r: (-cap._int(r.get("minutesSinceLastKnock")),
                                         (r.get("name") or "").strip().lower())):
        name = (r.get("name") or "").strip()
        if name:
            lines.append("%s - %d min" % (name, cap._int(r.get("minutesSinceLastKnock"))))
    if not lines:
        return ""
    return "%s 15 min gaps — %s\n\n%s" % (C.TEAM, _clock(now).replace(":00", ""), "\n".join(lines))


# --- "Choose a Client" (ownerville, first seen 2026-11-16) ---------------------
# From 1:30pm on 2026-11-16 Disposition by Rep stopped opening on the pinned
# campaign for Carlos's login: the page came up as the menu plus
# "Disposition by Rep / Choose a Client / BASE Energy / RES AT&T OOF / VZN" and
# no grid, so every board tick died on "grid never rendered a header row"
# (Carlos: "wheres the knocks board?"). The p=88 pin still steers the Time
# Tracker; this page wants the client picked on the page itself.
_CLIENT_JS = """(label) => {
    const want = label.trim().toLowerCase();
    const text = el => ((el.tagName === 'INPUT' ? el.value : el.innerText) || '')
        .trim().toLowerCase();
    // The chooser's own card first. 2026-11-16 6:30pm: the first cut took the
    // first element with the name on it, which was the HIDDEN header dropdown
    // toggle (same words, display:none) -- clicked it, nothing happened.
    for (const el of document.querySelectorAll('a.client-option'))
        if (text(el) === want) return el;
    let best = null;
    for (const el of document.querySelectorAll(
            'a, button, option, li, label, h5, span, div, td, input')) {
        if (text(el) !== want || el.offsetParent === null) continue;   // visible only
        if (!best || best.contains(el)) best = el;      // the deepest match
    }
    return best;
}"""
_GRID_HEAD = "#table-dispositions thead th"
_OWN_KEYS = {"p", "rqst", "startdate", "enddate"}


def extra_query(url: str) -> str:
    """'&k=v...' for whatever the client pick added to the address, so the
    scrape's own navigation can carry it. '' when it added nothing."""
    from urllib.parse import parse_qsl, urlsplit, urlencode
    keep = [(k, v) for k, v in parse_qsl(urlsplit(str(url or "")).query,
                                         keep_blank_values=True)
            if k.lower() not in _OWN_KEYS]
    return ("&" + urlencode(keep)) if keep else ""


def open_client_grid(page, rqst: str, mdy: str) -> str:
    """Open the day's Disposition by Rep; if ownerville asks which client,
    pick C.CAMPAIGN_LABEL. Returns the extra query the scrape must carry
    ('' = nothing extra). Never raises: the scrape reports a dead grid."""
    try:
        page.goto("https://v2.ownerville.com/index.cfm?p=89&rqst=%s"
                  "&startDate=%s&endDate=%s" % (rqst, mdy, mdy),
                  wait_until="networkidle", timeout=25000)
    except Exception:  # noqa: BLE001
        return ""
    try:
        page.wait_for_selector(_GRID_HEAD, timeout=8000)
        return ""                       # the grid opened by itself
    except Exception:  # noqa: BLE001
        pass
    try:
        handle = page.evaluate_handle(_CLIENT_JS, C.CAMPAIGN_LABEL)
        el = handle.as_element() if handle else None
        if el is None:
            _log("client pick: no grid and no %r on the page" % C.CAMPAIGN_LABEL)
            return ""
        info = el.evaluate(
            """el => ({tag: el.tagName + '.' + (el.className || '').split(' ')[0],
                       href: el.getAttribute('data-href') || el.getAttribute('href') || '',
                       onclick: el.getAttribute('onclick') || '',
                       parent: (el.parentElement ? el.parentElement.outerHTML : '')
                           .replace(/\\s+/g, ' ').slice(0, 300)})""")
        _log("client pick: %s href=%r onclick=%r"
             % (info.get("tag"), re.sub(r"rqst=[^&]+", "rqst=…", info.get("href", ""))[:90],
                info.get("onclick", "")[:70]))
        parent = str(info.get("parent") or "")
        parent = re.sub(r"rqst=[^&\"']+", "rqst=…", parent)
        for i in range(0, len(parent), 150):
            _log("client pick html %d -- %s" % (i // 150 + 1, parent[i:i + 150]))
        if info.get("tag") == "OPTION":
            el.evaluate("""el => { const s = el.parentElement; s.value = el.value;
                s.dispatchEvent(new Event('change', {bubbles: true})); }""")
        else:
            el.click()
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception:  # noqa: BLE001
            pass
        try:
            page.wait_for_selector(_GRID_HEAD, timeout=20000)
            built = True
        except Exception:  # noqa: BLE001
            built = False
        extra = extra_query(page.url)
        _log("client pick: chose %r -> grid %s, page %s, carries %r"
             % (C.CAMPAIGN_LABEL, "BUILT" if built else "still missing",
                re.sub(r"rqst=[^&]+", "rqst=…", str(page.url))[-110:], extra))
        return extra
    except Exception as e:  # noqa: BLE001
        _log("client pick failed: %s: %s" % (type(e).__name__, str(e)[:120]))
        return ""


# --- what ownerville sent, onto a sheet tab (a failed grid only) ---------------
DIAG_SHEET = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"     # the control workbook
DIAG_TAB = "NDS Grid Diag"
_DIAG_JS = """async (urls) => {
    const out = {};
    for (const [k, u] of Object.entries(urls)) {
        try {
            const t = await (await fetch(u, {credentials: 'include'})).text();
            const i = t.indexOf('D2DClientDropdown');
            out[k] = {len: t.length,
                      table: t.includes('id="table-dispositions"'),
                      tr: (t.match(/<tr/g) || []).length,
                      user: (t.match(/var _telemapper = \\{[\\s\\S]{0,500}/) || [''])[0],
                      js: k !== 'today' ? '' : Array.from(
                          t.matchAll(/client-option|primaryD2DClientChoice/g)).slice(0, 12)
                          .map(m => t.slice(Math.max(0, m.index - 500), m.index + 900)).join(' ~~~ '),
                      body: k === 'today' && i >= 0 ? t.slice(Math.max(0, i - 4000), i + 120000) : ''};
        } catch (e) { out[k] = {err: String(e)}; }
    }
    return out;
}"""


def grid_diag(page, rqst: str, today: dt.date) -> None:
    """The raw page ownerville answers with, on a sheet tab the laptop can
    read (the log shows 200 chars a line, four minutes a line). Session
    tokens are blanked. Never raises."""
    try:
        base = "https://v2.ownerville.com/index.cfm?p=89&rqst=%s" % rqst
        day = lambda d: "&startDate=%s&endDate=%s" % ((d.strftime("%m/%d/%Y"),) * 2)
        got = page.evaluate(_DIAG_JS, {
            "today": base + day(today),
            "saturday": base + day(today - dt.timedelta(days=(today.weekday() + 2) % 7 or 7)),
            "no_dates": base,
            "client_in_url": base + "&invD2DClientId=%s" % C.CAMPAIGN_ID + day(today),
        })
        blank = lambda t: re.sub(r"[A-F0-9]{8}_[A-F0-9]{4}_[A-F0-9]{4}_[A-F0-9]{16}", "…", str(t))
        rows = [["at", dt.datetime.now().isoformat(timespec="seconds"), ""]]
        for k, v in got.items():
            rows.append([k, "len %s · table %s · <tr %s%s" % (
                v.get("len"), v.get("table"), v.get("tr"),
                (" · " + v["err"]) if v.get("err") else ""),
                blank(re.sub(r"\s+", " ", v.get("user") or ""))[:600]])
        body = (got.get("today") or {}).get("body") or ""
        body = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", body)
        body = blank(re.sub(r"\s+", " ", body))
        for i in range(0, min(len(body), 180000), 45000):
            rows.append(["body %d" % (i // 45000 + 1), body[i:i + 45000], ""])
        js = blank(re.sub(r"\s+", " ", (got.get("today") or {}).get("js") or ""))
        for i in range(0, min(len(js), 90000), 45000):
            rows.append(["js %d" % (i // 45000 + 1), js[i:i + 45000], ""])
        from automations.recruiting_report import fill as _fill
        sh = _fill._client().open_by_key(DIAG_SHEET)
        try:
            ws = sh.worksheet(DIAG_TAB)
        except Exception:  # noqa: BLE001
            ws = sh.add_worksheet(DIAG_TAB, rows=60, cols=3)
        ws.clear()
        ws.update(range_name="A1", values=rows, value_input_option="RAW")
        _log("grid diag: %d row(s) on the %r tab" % (len(rows), DIAG_TAB))
    except Exception as e:  # noqa: BLE001
        _log("grid diag failed: %s: %s" % (type(e).__name__, str(e)[:140]))


# --- pull --------------------------------------------------------------------
def pull(today: dt.date, *, want_board: bool, headless: bool = True):
    """ONE session: campaign pinned, gaps feed, and (hourly) the board rows."""
    from automations.shared.tableau_patchright import ownerville_session
    from automations.total_knocks import pull as knocks
    from automations.rashad_metrics import knocks_pull as KP
    from automations.b2b_dispositions import capture as cap
    mdy = today.strftime("%m/%d/%Y")
    rows: List[Dict] = []
    with ownerville_session(headless=headless, profile_dir=str(C.PROFILE_DIR)) as page:
        rqst = knocks._capture_rqst(page)
        if not rqst:
            raise RuntimeError("couldn't capture the ownerville rqst token")
        KP._pin_campaign(page, rqst, C.CAMPAIGN_ID, verbose=True)
        raw = cap.fetch_time_tracking(page, rqst, mdy)
        over = [r for r in raw
                if cap._int(r.get("minutesSinceLastKnock")) > C.GAP_THRESHOLD_MIN]
        if want_board:
            try:
                carry = open_client_grid(page, rqst, mdy)
                rows = KP._scrape_day_on_page(page, rqst + carry, today, verbose=True)
            except Exception as e:  # noqa: BLE001
                # THE GAPS DO NOT WAIT ON THE GRID (2026-11-16). Ownerville's
                # Disposition by Rep grid never built from 1:30pm on, the
                # raise left this function, and thirteen ticks in a row sent
                # NOTHING -- no board, and no 15 min gaps either, though the
                # gaps come off the Time Tracker feed that had just been read
                # fine (Carlos: "wheres the knocks board?" ... "and the 15 min
                # gaps?"). `None` (not []) tells the tick the grid FAILED, so
                # it skips the board and the no-dispositions check instead of
                # reading an empty grid as "nobody knocked".
                _log("GRID FAILED -- %s: %s" % (type(e).__name__, str(e)[:200]))
                rows = None
                grid_diag(page, rqst, today)
                try:    # what ownerville is actually showing, for the log
                    seen = page.evaluate(
                        """() => ({
                            table: !!document.querySelector('#table-dispositions'),
                            heads: document.querySelectorAll('#table-dispositions thead th').length,
                            processing: (document.querySelector('.dataTables_processing') || {}).innerText || '',
                            tables: Array.from(document.querySelectorAll('table')).map(t => t.id || t.className || '?').slice(0, 12).join(', '),
                            html: document.documentElement.outerHTML.length,
                            tail: document.documentElement.outerHTML.replace(/\\s+/g, ' ').slice(-300),
                            text: (document.body.innerText || '').replace(/\\s+/g, ' ').slice(380, 1900)})""")
                    # Short lines: `lucy logtail` cuts a line at 200 chars.
                    _log("GRID PAGE -- table %s, heads %s, processing %r, p=%s"
                         % (seen.get("table"), seen.get("heads"),
                            seen.get("processing"),
                            "".join(re.findall(r"[?&]p=(\d+)", str(page.url))[:1])))
                    _log("GRID PAGE -- tables [%s], html %s chars"
                         % (seen.get("tables"), seen.get("html")))
                    tail = str(seen.get("tail") or "")
                    for i in range(0, len(tail), 150):
                        _log("GRID TAIL %d -- %s" % (i // 150 + 1, tail[i:i + 150]))
                    text = str(seen.get("text") or "")
                    for i in range(0, len(text), 150):
                        _log("GRID TEXT %d -- %s" % (i // 150 + 1, text[i:i + 150]))
                except Exception as e2:  # noqa: BLE001
                    _log("GRID FAILED -- page unreadable (%s)" % type(e2).__name__)
    _log("gaps feed: %d rep(s), %d over %d min%s"
         % (len(raw), len(over), C.GAP_THRESHOLD_MIN,
            "" if not want_board else
            "; board rows: GRID FAILED" if rows is None else
            "; board rows: %d" % len(rows)))
    return over, rows


def _parse_at(text: str) -> Optional[dt.datetime]:
    """'2026-11-03T14:31:00' (Lucy Knocks) or '11/6/2026 10:14:45' (ICD)."""
    text = (text or "").strip()
    for fmt in ("%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M"):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            pass
    try:
        return dt.datetime.fromisoformat(text)
    except ValueError:
        return None


def _borrow_sources(today: dt.date) -> Dict[str, Tuple[List[Dict], Optional[dt.datetime], str]]:
    """{borrow key: (renderer rows, when shared, where from)} for today.

    Two places, newest wins: the 'Lucy Knocks' row a Lucy's gap_alerts
    shares (how Raf's rows arrived until 2026-11-03) and the 'ICD Knocks'
    relay his own office Mac writes now (C.BORROWED_ICD_OFFICES), read the
    way the owners' hourly board reads every office. Never raises."""
    want = dict(getattr(C, "BORROWED_ROWS", None) or {})
    for k in (getattr(C, "BORROWED_TAGGED", None) or {}):
        want.setdefault(k, [])
    out: Dict[str, Tuple[List[Dict], Optional[dt.datetime], str]] = {}
    if not want:
        return out
    from automations.owner_knocks_hourly import share as S
    try:
        book = S._book()
    except Exception as e:  # noqa: BLE001
        _log("borrowed: relay workbook unavailable (%s) -- board without them" % type(e).__name__)
        return out
    try:
        ws = S._tab(book)
        lines = ws.get_all_values()[1:] if ws is not None else []
    except Exception as e:  # noqa: BLE001
        _log("borrowed: 'Lucy Knocks' tab unavailable (%s)" % type(e).__name__)
        lines = []
    for r in lines:
        r = list(r) + [""] * (len(S.HEADER) - len(r))
        key = r[S.K_KEY].strip().lower()
        if key not in want or r[S.K_DAY].strip() != today.isoformat():
            continue
        try:
            src = json.loads(r[S.K_ROWS] or "[]")
        except ValueError:
            src = []
        out[key] = (src, _parse_at(r[S.K_AT]), "Lucy Knocks")

    icd = getattr(C, "BORROWED_ICD_OFFICES", None) or {}
    by_office = {str(o).strip().lower(): k for k, o in icd.items() if k in want}
    if not by_office:
        return out
    try:
        from automations.icd_alerts import knocks_map as KM, knocks_post as KP
        from automations.icd_alerts import post as P
        klines = book.worksheet(KP.KNOCKS_TAB).get_all_values()[1:]
    except Exception as e:  # noqa: BLE001
        _log("borrowed: 'ICD Knocks' tab unavailable (%s)" % type(e).__name__)
        return out
    try:
        from automations.icd_alerts import offices as O
        offices = O.all_offices()
    except Exception:  # noqa: BLE001
        offices = {}
    for row in klines:
        row = list(row) + [""] * (KP.KN_POSTED + 1 - len(row))
        okey = (row[KP.KN_OFFICE] or "").strip().lower()
        key = by_office.get(okey)
        if not key:
            continue
        try:
            day_key = P._day_key(row[KP.KN_DAY])
        except Exception:  # noqa: BLE001
            day_key = (row[KP.KN_DAY] or "").strip()
        if day_key != today.isoformat():
            continue
        try:
            raw = json.loads(row[KP.KN_ROWS] or "[]")
            tracker = json.loads(row[KP.KN_TRACKER] or "[]")
        except ValueError:
            _log("borrowed: ICD Knocks row for %s unreadable" % okey)
            continue
        try:
            raw, tracker = KP.shift_ov_clock(offices.get(okey), raw, tracker)
        except Exception:  # noqa: BLE001
            pass
        try:
            rows = KM.to_rows(raw, tracker)
        except Exception as e:  # noqa: BLE001
            _log("borrowed: ICD Knocks rows for %s did not map (%s)" % (okey, type(e).__name__))
            continue
        at = _parse_at(row[KP.KN_RECEIVED])
        prev = out.get(key)
        newer = prev is None or (at is not None and (prev[1] is None or at > prev[1]))
        # An empty relay row still counts: his Mac has reported and nobody
        # has knocked yet, which is "0 rows on raf's relay", not "no relay".
        if newer:
            out[key] = (rows, at, "ICD Knocks office %s" % okey)
    return out


def _shared_at(today: dt.date) -> Dict[str, dt.datetime]:
    """{key: when it was shared} for today's borrowed rows, whichever tab."""
    return {k: at for k, (_rows, at, _src) in _borrow_sources(today).items() if at}


def wait_for_fresh_share(now: dt.datetime, *, shared_at, sleep=None,
                         max_wait_min: Optional[int] = None) -> bool:
    """Hold the board until every borrowed key has been shared since this
    slot began (the :00/:30 boundary), or max_wait_min is up. `shared_at()`
    returns {key: datetime}; `sleep(seconds)` is injectable for tests.
    True = fresh, False = gave up (the board still draws)."""
    import time as _time
    want = getattr(C, "BORROWED_ROWS", None) or {}
    if not want:
        return True
    max_wait = C.BORROWED_FRESH_WAIT_MIN if max_wait_min is None else max_wait_min
    sleep = sleep or _time.sleep
    slot_start = now.replace(minute=(now.minute // C.BOARD_EVERY_MIN) * C.BOARD_EVERY_MIN,
                             second=0, microsecond=0)
    # Off the real clock, like the check below: `now` is the slot's
    # reference time, not necessarily this instant (the tests pass a fixed
    # one, and a deadline built from it had already passed).
    deadline = dt.datetime.now() + dt.timedelta(minutes=max_wait)
    waited = False
    while True:
        at = shared_at()
        stale = [k for k in want if not at.get(k) or at[k] < slot_start]
        if not stale:
            if waited:
                _log("borrowed: fresh share arrived (%s)" % ", ".join(
                    "%s %s" % (k, at[k].strftime("%H:%M:%S")) for k in want))
            return True
        if dt.datetime.now() >= deadline:
            _log("borrowed: no share since %s for %s after %d min -- drawing with what is there"
                 % (slot_start.strftime("%H:%M"), ", ".join(stale), max_wait))
            return False
        if not waited:
            _log("borrowed: waiting for %s's share (last %s, slot %s)"
                 % (", ".join(stale),
                    ", ".join((at[k].strftime("%H:%M:%S") if at.get(k) else "none") for k in stale),
                    slot_start.strftime("%H:%M")))
        waited = True
        sleep(30)


def ride_members(values: List[List[str]], leaders: List[str]) -> List[str]:
    """Everyone in the car-ride rows led by `leaders` (leader first), from the
    Stations grid as sheets hands it back (first column = Territory Leader)."""
    from automations.total_knocks import guests as G
    want = {G._norm(x) for x in leaders}
    out: List[str] = []
    for row in values or []:
        if not row:
            continue
        lead = " ".join(str(row[0] or "").split())
        if G._norm(lead) not in want:
            continue
        for cell in row:
            name = " ".join(str(cell or "").split())
            if name and name not in out:
                out.append(name)
    return out


def _dedupe_people(names: List[str]) -> List[str]:
    """One entry per person: a later name sharing the surname AND first
    initial with an earlier one is the same rep spelled differently
    ('Anette Climaco' / 'Annett Michell Climaco')."""
    from automations.total_knocks import guests as G
    out, seen = [], set()
    for n in names:
        toks = G._plain(n).split()
        key = (toks[0][:1], toks[-1]) if toks else ("", n)
        if key in seen:
            continue
        seen.add(key)
        out.append(n)
    return out


def borrowed_wanted() -> Dict[str, List[str]]:
    """BORROWED_ROWS plus the car-ride members of BORROWED_RIDE_LEADERS, read
    off the Stations grid. The grid being unreadable costs only the ride
    members, never the static names."""
    want = {k: list(v) for k, v in C.BORROWED_ROWS.items()}
    leaders = getattr(C, "BORROWED_RIDE_LEADERS", {}) or {}
    if leaders:
        try:
            grid = _car_ride_grid()
        except Exception as e:  # noqa: BLE001
            _log("borrowed: car-ride grid unavailable (%s) -- static names only" % type(e).__name__)
            grid = []
        for key, leads in leaders.items():
            extra = ride_members(grid, leads)
            if extra:
                _log("borrowed: %s's car(s) today -> %s" % (", ".join(leads), ", ".join(extra)))
            want[key] = _dedupe_people(want.get(key, []) + extra)
    for key in (getattr(C, "BORROWED_TAGGED", None) or {}):
        want.setdefault(key, [])        # tag-only owner: no names, still read
    return want


def _untagged(name: str, host: str, guest: str) -> str:
    """'Anette Climaco GP' -> 'anette climaco' (plain, the longest tag off)."""
    from automations.total_knocks import guests as G
    n = G._plain(name)
    for t in sorted(G.tags(host, guest), key=len, reverse=True):
        if n.endswith(" " + t):
            return n[: -len(t) - 1].strip()
    return n


# What the last borrowed_rows() call put on the board: {rep name as the row
# reads: when that owner's numbers were shared}. The board labels those reps
# "(as of 2:04)" (config.BORROWED_AS_OF) now that it no longer waits.
LAST_BORROW: Dict[str, Optional[dt.datetime]] = {}


def as_of_label(rep: str, at: Optional[dt.datetime]) -> str:
    """'Cinthya Reyes GP (as of 2:04)'; the bare name when the time is unknown."""
    if not at:
        return rep
    return "%s (as of %s)" % (rep, at.strftime("%I:%M").lstrip("0"))


def with_as_of(rows: List[Dict], borrowed: Optional[Dict] = None):
    """(rows for the PICTURE, {plain name: labelled name}). Only the borrowed
    reps are relabelled, and only on a copy: the saved knock totals, the
    no-dispositions check and the owners' share keep the plain names."""
    from automations.total_knocks import pull as knocks
    borrowed = LAST_BORROW if borrowed is None else borrowed
    if not (getattr(C, "BORROWED_AS_OF", False) and borrowed):
        return rows, {}
    shown, relabel = [], {}
    for r in rows:
        rep = str(r.get(knocks.COL_REP, "") or "").strip()
        if rep in borrowed and borrowed[rep]:
            relabel[rep] = as_of_label(rep, borrowed[rep])
            r = dict(r, **{knocks.COL_REP: relabel[rep]})
        shown.append(r)
    return shown, relabel


def borrowed_gaps(rows: List[Dict], borrowed: Dict[str, Optional[dt.datetime]],
                   own_names, now: dt.datetime) -> List[Dict]:
    """Our reps on Raf's Ownerville in the 15 min gaps (Carlos 2026-12-29: "Yes
    add them"). Raf's relay has no Time Tracker, so the gap is his snapshot
    time minus their Last Knock -- as of the snapshot, so it can read a few
    minutes SHORT, never long. A snapshot older than BORROWED_GAP_STALE_MIN is
    skipped: they may have knocked since. Same {'name', 'minutesSinceLastKnock'}
    shape as the Time Tracker feed; names already on our own feed are left off."""
    from automations.total_knocks import pull as knocks
    from automations.total_knocks import guests as G
    stale = getattr(C, "BORROWED_GAP_STALE_MIN", 20)
    mine = {G._norm(n) for n in own_names}
    out = []
    for r in rows:
        rep = str(r.get(knocks.COL_REP, "") or "").strip()
        at = borrowed.get(rep)
        last = str(r.get(knocks.COL_LAST_KNOCK, "") or "").strip()
        if not rep or at is None or not last or G._norm(rep) in mine:
            continue
        if (now - at).total_seconds() > stale * 60:
            continue
        try:
            t = dt.datetime.strptime(last.upper().replace(" ", ""), "%I:%M%p").time()
        except ValueError:
            continue
        mins = int((at - dt.datetime.combine(at.date(), t)).total_seconds() // 60)
        if mins > C.GAP_THRESHOLD_MIN:
            out.append({"name": rep, "minutesSinceLastKnock": mins})
    return out


def borrowed_rows(today: dt.date, own: List[Dict]) -> List[Dict]:
    """Rows for C.BORROWED_ROWS off today's shared/relayed rows (_borrow_sources),
    matched like total_knocks.guests. A name already on `own` is left off, a
    name with no row today is logged. Never raises: the board matters more
    than the borrowed names."""
    LAST_BORROW.clear()
    want = borrowed_wanted()
    if not want:
        return []
    from automations.total_knocks import guests as G
    have = {G._norm(G._rep(r)) for r in own}
    keep = set(own[0].keys()) if own else None
    out: List[Dict] = []
    sources = _borrow_sources(today)
    seen = set()
    for key, (src, at, where) in sources.items():
        seen.add(key)
        at_text = at.isoformat(timespec="seconds") if at else "?"
        names = want.get(key, [])
        # A wanted rep who is knocking on OUR Ownerville today is ours already:
        # don't go looking for her on the other owner's rows at all (12/7:
        # Cinthya knocked on ours, the surname fallback below then claimed
        # 'Diego Robbins-Reyes' off Raf's rows as her).
        if own and names:
            on_own, _ = G.match_rows(own, names)
            for name in on_own.values():
                _log("borrowed: %s is on our own rows today -- not looked for on %s's" % (name, key))
            names = [n for n in names if n not in set(on_own.values())]
        claimed, missing = G.match_rows(src, names)
        for i, name in sorted(claimed.items()):
            row = src[i]
            if G._norm(G._rep(row)) in have:
                _log("borrowed: %s is already on our own rows -- not doubled" % name)
                continue
            if keep:
                row = {k: v for k, v in row.items() if k in keep}
            out.append(row)
            LAST_BORROW[str(G._rep(src[i]) or "").strip()] = at
            _log("borrowed: %s off %s (shared %s, %s)" % (G._rep(src[i]), key, at_text, where))
        for name in missing:
            # Close spellings, so a roster typo is fixable from the log alone
            # (Carlos: "i may have slight mispelling"): any row sharing a
            # token (a last name, usually) with the wanted name.
            toks = set(G._plain(name).split())
            close = [i for i, x in enumerate(src)
                     if i not in claimed and toks & set(G._plain(G._rep(x)).split())]
            # SURNAME FALLBACK (Carlos 2026-11-13: "Anettes name might be
            # spelled slightly different on RAFs ownerville"): the matcher
            # anchors on the first name, so 'Anette' never reaches 'Annett'.
            # When exactly ONE unclaimed row shares the wanted SURNAME, that is
            # her -- claim it and say so. Two rows sharing it tell us nothing.
            # ... or sharing TWO name tokens (Brianna 2026-11-14: Raf's row
            # reads 'Brianna Belen GP', no Contreras at all).
            # The surname alone must come with the same FIRST INITIAL
            # ('Anette' / 'Annett'), or a stranger who shares the last name is
            # claimed ('Cinthya Reyes' -> 'Diego Robbins-Reyes', 12/7).
            surname = (G._plain(name).split() or [""])[-1]
            initial = (G._plain(name).split() or [""])[0][:1]
            same_surname = [i for i in close
                            if surname and surname in set(G._plain(G._rep(src[i])).split())]
            by_surname = [i for i in close
                          if (len(same_surname) == 1 and i in same_surname
                              and G._plain(G._rep(src[i]))[:1] == initial)
                          or len(toks & set(G._plain(G._rep(src[i])).split())) >= 2]
            if len(by_surname) == 1:
                i = by_surname[0]
                row = src[i]
                if G._norm(G._rep(row)) in have:
                    _log("borrowed: %s is already on our own rows -- not doubled" % name)
                    continue
                claimed[i] = name
                if keep:
                    row = {k: v for k, v in row.items() if k in keep}
                out.append(row)
                LAST_BORROW[str(G._rep(src[i]) or "").strip()] = at
                _log("borrowed: %s off %s via close name (row reads %r; shared %s, %s)"
                     % (name, key, G._rep(src[i]), at_text, where))
                continue
            close_names = [G._rep(src[i]) for i in close]
            _log("borrowed: %s not on %s's rows today%s"
                 % (name, key, (" (close: %s)" % ", ".join(close_names)) if close_names else
                    " (%d rows: %s)" % (len(src), ", ".join(G._rep(x) for x in src)[:400])))
        # NAME TAGS (config.BORROWED_TAGGED, Carlos 2026-11-22): anyone left on
        # that owner's rows whose name ends in '... GP' (or another of Carlos's
        # tags) is ours too. A tagged rep who also has a row on our own
        # Ownerville today is not doubled.
        tag = (getattr(C, "BORROWED_TAGGED", None) or {}).get(key)
        if tag:
            host, guest = tag
            for i, row in enumerate(src):
                rep = str(G._rep(row) or "").strip()
                if i in claimed or not rep or not G.tagged(host, guest, rep):
                    continue
                if G._norm(rep) in have or (own and G.match_rows(own, [_untagged(rep, host, guest)])[0]):
                    _log("borrowed: %s is already on our own rows -- not doubled" % rep)
                    continue
                claimed[i] = rep
                if keep:
                    row = {k: v for k, v in row.items() if k in keep}
                out.append(row)
                LAST_BORROW[rep] = at
                _log("borrowed: %s off %s by name tag (shared %s, %s)" % (rep, key, at_text, where))
    for key in want:
        if key not in seen:
            _log("borrowed: no 'Lucy Knocks' row and no 'ICD Knocks' relay for %s today" % key)
    return out


def board_kpis() -> Dict:
    """Raf's KPI scales with THIS crew's First Knock (2:00 start, see config)."""
    from automations.shared import knock_kpis
    (gh, gm), (rh, rm) = C.FIRST_KNOCK_GREEN_AT, C.FIRST_KNOCK_RED_AT
    return {**knock_kpis.load(logfn=_log),
            "first_knock": knock_kpis.Scale(gh * 60 + gm, rh * 60 + rm)}


def project_end(now: dt.datetime):
    """(hour, minute) the crew stops today, for the Knocks by column."""
    once = getattr(C, "PROJECT_END_OVERRIDES", {}).get(now.date().isoformat())
    if once:
        return once
    return C.PROJECT_END_SAT if _wd(now) == 5 else C.PROJECT_END_WEEKDAY


def projected_column(rows: List[Dict], now: dt.datetime) -> Dict[str, Dict[str, int]]:
    """{'Knocks by 8:30': {rep: knocks so far + Avg Knocks / Hr x hours left}}.
    The rate is the board's own (knocks / first-to-last knock span); a rep
    with no rate yet (one knock) keeps their count. Past the end time the
    column is just the knocks."""
    from automations.total_knocks import pull as knocks
    from automations.total_knocks import render as KR
    eh, em = project_end(now)
    end = now.replace(hour=eh, minute=em, second=0, microsecond=0)
    left_h = max(0.0, (end - now).total_seconds() / 3600.0)
    out: Dict[str, int] = {}
    for r in rows:
        rep = str(r.get(knocks.COL_REP, "") or "").strip()
        if not rep:
            continue
        n = _knocks(r)
        first = KR._knock_time_key(str(r.get(knocks.COL_FIRST_KNOCK, "") or ""))
        last = KR._knock_time_key(str(r.get(knocks.COL_LAST_KNOCK, "") or ""))
        rate = (n / ((last - first) / 60.0)
                if (n and first < last < 24 * 60) else 0.0)
        out[rep] = int(round(n + rate * left_h))
    label = "Knocks by %d:%02d" % (eh % 12 or 12, em)
    return {label: out}


def render_board(rows: List[Dict], today: dt.date, now: dt.datetime, out_dir: Path,
                 extra_columns: Optional[Dict] = None, teams=None) -> List[Path]:
    from automations.total_knocks import render as knocks_render
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        doors_columns = projected_column(rows, now)
    except Exception as e:  # noqa: BLE001 -- the board goes out without it
        _log("board: knocks-by column skipped (%s: %s)" % (type(e).__name__, e))
        doors_columns = None
    pngs, shape = knocks_render.render_knocks_boards(
        today, rows=rows, out_dir=out_dir,
        title_suffix="%s — Carlos" % C.TEAM,
        date_text="%s — %s" % (today.strftime("%a %m/%d"), _clock(now)),
        rate_columns=True, sort_by="knocks", kpis=board_kpis(),
        extra_columns=extra_columns, doors_columns=doors_columns, teams=teams,
        average_row=True)   # Carlos 12/31: averages at the bottom
    _log("board: %s (%s)" % (", ".join(p.name for p in pngs), shape))
    return list(pngs)


def by_team_board(day: dt.date, *, headless: bool = True) -> int:
    """`day`'s whole knocks board with the reps under their team (by_team.py,
    Carlos 2026-12-17). Reads Ownerville and draws; posts and texts nothing."""
    from automations.nds_oof import by_team as BT
    from automations.total_knocks import render as knocks_render
    _over, rows = pull(day, want_board=True, headless=headless)
    if not rows:
        _log("by-team: no rows on the grid for %s -- not drawn" % day)
        return 1
    rows = rows + borrowed_rows(day, rows)
    book = BT.crew(day, log=_log)
    for team, n, knocks, talks, sales, reps in BT.summary(rows, book):
        _log("by-team: %s | %d rep(s) | %d knocks | %d talk to | %d sale" % (team, n, knocks, talks, sales))
        for rep, k, why in reps:
            _log("by-team:    %s %d (%s)" % (rep, k, why or "no team"))
    shown, _relabel = with_as_of(rows, BT.part_day(LAST_BORROW, day))
    out_dir = OUTPUT_DIR / day.isoformat() / "by_team"
    out_dir.mkdir(parents=True, exist_ok=True)
    pngs, _shape = knocks_render.render_knocks_boards(
        day, rows=shown, out_dir=out_dir, title_suffix="%s — Carlos — by team" % C.TEAM,
        date_text=day.strftime("%a %m/%d"), rate_columns=True, sort_by="knocks",
        kpis=board_kpis(), teams=book)
    for p in pngs:
        _log("by-team: %s" % p)
    return 0


def _rep_key(name: str) -> str:
    return " ".join(str(name or "").split()).lower()


def _total_knocks(row: Dict) -> int:
    from automations.total_knocks import pull as knocks
    v = str(row.get(knocks.COL_TOTAL_KNOCKS, "") or "").replace(",", "").strip()
    return int(v) if v.isdigit() else 0


def knocks_since_last(rows: List[Dict], state: Dict, today: dt.date) -> Dict[str, int]:
    """{rep: knocks since the previous board went out}. The previous
    board's totals live in state['last_board_knocks'] (saved only when a
    board was really sent); a new day, or a rep with no earlier total,
    counts from zero. Never negative (Ownerville corrects itself)."""
    from automations.total_knocks import pull as knocks
    prev = (state.get("last_board_knocks") or {}) \
        if state.get("last_board_knocks_day") == today.isoformat() else {}
    out: Dict[str, int] = {}
    for r in rows:
        rep = str(r.get(knocks.COL_REP, "") or "").strip()
        if not rep:
            continue
        out[rep] = max(_total_knocks(r) - int(prev.get(_rep_key(rep), 0) or 0), 0)
    return out


def remember_board_knocks(rows: List[Dict], state: Dict, today: dt.date) -> None:
    from automations.total_knocks import pull as knocks
    state["last_board_knocks"] = {
        _rep_key(r.get(knocks.COL_REP, "")): _total_knocks(r)
        for r in rows if str(r.get(knocks.COL_REP, "") or "").strip()}
    state["last_board_knocks_day"] = today.isoformat()


# --- post --------------------------------------------------------------------
def _thread_ts(title: str, today: dt.date) -> Optional[str]:
    """The day's NDS METRICS thread first (Carlos 2026-10-22: 'remove the
    NDS knocks board and NDS 15 min gaps thread and just post that stuff
    into the NDS metrics thread' — the Box pattern). nds_metrics runs on
    THIS machine, so its state file is the authority; the old named thread
    is the fallback when the metrics thread hasn't opened yet (pre-7:30)."""
    import json
    from pathlib import Path
    state = (Path(__file__).resolve().parents[2] / "output" / "nds_metrics"
             / f"thread_{today.isoformat()}.json")
    try:
        ts = json.loads(state.read_text()).get("ts")
        if ts:
            return ts
    except Exception:  # noqa: BLE001 — no metrics thread yet
        pass
    from automations.shared import slack_metrics_post as smp
    return smp.ensure_named_thread(title, today, channel_id=C.SLACK_CHANNEL).get("thread_ts")


def _post_board(pngs: List[Path], today: dt.date, now: dt.datetime) -> None:
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    ts = _thread_ts(C.THREAD_BOARD, today)
    for i, p in enumerate(pngs):
        client.files_upload_v2(channel=C.SLACK_CHANNEL, file=str(p), filename=p.name,
                               initial_comment=("*%s Knocks Board — %s*" % (C.TEAM, _clock(now))) if i == 0 else None,
                               thread_ts=ts)
    _log("slack: board -> %s thread" % C.THREAD_BOARD)


def _post_gaps(body: str, today: dt.date) -> None:
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    ts = _thread_ts(C.THREAD_GAPS, today)
    client.chat_postMessage(channel=C.SLACK_CHANNEL, text=body, thread_ts=ts)
    _log("slack: gaps -> %s thread" % C.THREAD_GAPS)


def _queue_text(kind: str, title: str, today: dt.date, now: dt.datetime, *,
                paths: List[Path] = (), text: str = "") -> None:
    """Hand the text to the poller through the b2b_dispositions manifest path
    (the identity with Messages consent) via the local text outbox. TEXT_ROUTES
    in b2b config route (CAMPAIGN_LABEL, kind) to Carlos's two groups."""
    from automations.b2b_dispositions import text_post as tp
    from automations.b2b_dispositions import run as bd_run
    from automations.day_orchestrator import text_outbox as tob
    spec = {"kind": kind, "title": title, "text": text,
            "by_campaign": {C.CAMPAIGN_LABEL: [str(p) for p in paths]}}
    if not tp.spec_has_routes(spec):
        _log("text: no route for %s -- not queued" % kind)
        return
    out_dir = bd_run.OUTPUT_DIR / today.strftime("%Y-%m-%d")
    mp = tp.write_manifest(spec, out_dir, "%s-%s" % (kind, _clock(now)))
    # Local outbox, NOT the Mini Control sheet: on 2026-10-26 the sheet stopped
    # answering and each enqueue hung ~9 min, so the boards posted 20-40 min
    # late and the texts never left. The poller drains the outbox every loop.
    tob.drop(mp, by="nds_oof", day=today.isoformat())
    _log("text: outbox %s" % mp.name)


def _sale_clock(state: Dict, today: dt.date, now: dt.datetime, *, send: bool) -> Dict[str, int]:
    """Minutes since each rep's last sale: a sale restarts the gap clock
    (Megan 2026-12-30, shared.gap_clock). The sale times the poster keeps are
    on Lucy 1, so this tick works out its own from the relay's running totals.
    {} on any failure -- the gaps then count from the last knock, as before."""
    try:
        from automations.icd_alerts import gap_callouts as GC, offices as O
        from automations.icd_alerts import post as P, rep_names as RN
        from automations.shared import gap_clock
        totals = None
        for _rownum, row in P._rows_for(today, P._relay_tab()):
            if (row[P.COL_OFFICE] or "").strip().lower() == C.RELAY_OFFICE_KEY:
                sales = (P._loads(row[P.COL_SALES]) if len(row) > P.COL_SALES else None) or {}
                office = O.get(C.RELAY_OFFICE_KEY)
                totals = GC.activity({}, sales, getattr(office, "campaign", None))
                totals = RN.as_real_sellers(totals, C.RELAY_OFFICE_KEY, today)
        if totals is not None and send:
            seen = state.get("sale_totals") or {}
            before = seen.get("reps") if seen.get("day") == today.isoformat() else None
            rose = gap_clock.note_totals("nds:carlos", totals, before, now)
            # ONLY UP: a short read must not make the next good one look new.
            best = {k: max(int(v or 0), int((before or {}).get(k, 0) or 0))
                    for k, v in dict(before or {}, **totals).items()}
            state["sale_totals"] = {"day": today.isoformat(), "reps": best}
            if rose:
                _log("gaps: clock restarted at a sale -> %s" % ", ".join(rose))
        return gap_clock.sale_minutes(["nds:carlos"], now)
    except Exception as e:  # noqa: BLE001
        _log("gaps: sale times unavailable (%s) -- counting from the last knock" % type(e).__name__)
        return {}


def _callout(over: List[Dict], today: dt.date, now: dt.datetime, *, send: bool) -> str:
    """Once an hour: reps over the line with no new credit check. Credit
    checks = the relay's records for carlos-b2batt (his own SaraPlus)."""
    from automations.icd_alerts import gap_callouts as GC
    from automations.icd_alerts import post as P
    key = "nds:carlos"
    st = GC._state().get(key) or {}
    if not GC.due(st, now, C.CALLOUT_EVERY_MIN):
        return ""
    records: Dict[str, int] = {}
    try:
        tab = P._relay_tab()
        for _rownum, row in P._rows_for(today, tab):
            if (row[P.COL_OFFICE] or "").strip().lower() == C.RELAY_OFFICE_KEY:
                records = P._loads(row[P.COL_RECORDS]) or {}
        # A login someone else is using today (rep_names.SOLD_UNDER): their
        # credit checks are the real seller's, or that rep gets called out.
        from automations.icd_alerts import rep_names as RN
        records = RN.as_real_sellers(records, C.RELAY_OFFICE_KEY, today)
    except Exception as e:  # noqa: BLE001
        _log("call-out: relay records unavailable (%s) -- gaps only" % type(e).__name__)
    prev = (st.get("records") or {}) if st.get("day") == today.isoformat() else dict(records)
    text = GC.line(key, GC.pick_from_gaps(over, records, prev), now)
    if text:
        text = "%s — %s" % (C.TEAM, text)
    if send:
        GC._remember(key, {"day": today.isoformat(),
                           "last_at": now.isoformat(timespec="seconds"),
                           "records": dict(records)})
    return text


# --- the Saturday Mon–Sat board ---------------------------------------------
def _week_due(state: Dict, now: dt.datetime) -> bool:
    if _wd(now) != 5 or (now.hour, now.minute) < C.WEEK_AFTER:
        return False
    return state.get("week_at") != now.date().isoformat()


def _week_monday_due(state: Dict, now: dt.datetime) -> bool:
    """Monday at/after WEEK_MONDAY_AFTER, once: last week's board into today's
    NDS Metrics thread. Real Monday only (never a day_override Saturday)."""
    if now.weekday() != 0 or (now.hour, now.minute) < C.WEEK_MONDAY_AFTER:
        return False
    return state.get("week_monday_at") != now.date().isoformat()


def weekly_board(saturday: dt.date, *, send: bool,
                 thread_prefix: str = "") -> int:
    """Run weekly_knock_dispositions for the NDS row (it posts the picture
    into Saturday's "NDS Knocks Board" thread), then text the same picture to
    the two chats. Dry by default: renders, posts nothing.

    `thread_prefix` (a hand run, Carlos 2026-10-26: "have last weeks totals
    post on the nds metrics tab. just today"): render only, then put the
    picture as a reply under TODAY's thread whose text starts with that
    prefix (e.g. "NDS Metrics —"). No texts."""
    from automations.weekly_knock_dispositions import run as W
    argv = ["--office", C.WEEK_ROW_KEY, saturday.isoformat()]
    argv += ["--live"] if (send and not thread_prefix) else ["--dry-run"]
    _log("weekly board: weekly_knock_dispositions %s" % " ".join(argv))
    rc = W.main(argv)
    if rc:
        _log("weekly board: module returned %s" % rc)
        return rc
    png = (Path(W.OUT_DIR) / W._slug(C.WEEK_ROW_KEY)
           / ("weekly_knock_dispositions_%s.png" % saturday.isoformat()))
    if not png.exists():
        _log("weekly board: no picture at %s" % png)
        return 1
    monday = saturday - dt.timedelta(days=5)
    title = "%s Knocks Board — Mon–Sat %s–%s" % (
        C.TEAM, monday.strftime("%-m/%-d"), saturday.strftime("%-m/%-d"))
    if thread_prefix:
        from automations.shared import slack_metrics_post as smp
        client = smp._client()
        today = dt.date.today()
        oldest = dt.datetime.combine(today, dt.time.min).timestamp()
        hist = client.conversations_history(channel=C.SLACK_CHANNEL, oldest=str(oldest), limit=300)
        ts = next((m.get("thread_ts") or m.get("ts") for m in hist.get("messages", [])
                   if (m.get("text") or "").replace("*", "").startswith(thread_prefix)), None)
        if not ts:
            _log("no thread today starting with %r" % thread_prefix)
            return 1
        # Already there (a hand run and the Monday tick on the same day, or a
        # rerun): one copy per thread, never two.
        try:
            reps = client.conversations_replies(channel=C.SLACK_CHANNEL, ts=ts, limit=200)
            if any((m.get("text") or "").replace("*", "").startswith(title)
                   for m in reps.get("messages", [])[1:]):
                _log("%s is already in today's %r thread -- not posting again" % (title, thread_prefix))
                return 0
        except Exception as e:  # noqa: BLE001
            _log("reply check failed (%s) -- posting anyway" % type(e).__name__)
        if not send:
            _log("DRY RUN -- would post %s into thread %s (%r)" % (png, ts, thread_prefix))
            return 0
        client.files_upload_v2(channel=C.SLACK_CHANNEL, file=str(png), filename=png.name,
                               initial_comment="*%s*" % title, thread_ts=ts)
        _log("posted %s into today's %r thread" % (title, thread_prefix))
        return 0
    if send:
        _queue_text(C.KIND_WEEK, title, saturday, dt.datetime.now(), paths=[png])
    else:
        _log("DRY RUN -- would text %s: %s" % (title, png))
    return 0


# --- tick --------------------------------------------------------------------
# ---------------------------------------------------------------- no dispos --

def no_dispo_slot(now: dt.datetime) -> Optional[str]:
    """'HH:MM' of the NO_DISPO_SLOTS slot `now` sits in (within the grace), on
    a NO_DISPO_WEEKDAYS day; None otherwise."""
    extra = text_day_alerts(now.date())
    if now.weekday() not in C.NO_DISPO_WEEKDAYS and not extra:
        return None
    slots = C.NO_DISPO_SAT_SLOTS if (now.weekday() == 5 or extra) else C.NO_DISPO_SLOTS
    for h, m in slots:
        slot = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if 0 <= (now - slot).total_seconds() < C.NO_DISPO_SLOT_GRACE_MIN * 60:
            return slot.strftime("%H:%M")
    return None


def station_names(values: List[List[str]]) -> List[str]:
    """The names in the car-ride grid, left to right then down, blanks out,
    first appearance wins."""
    out: List[str] = []
    seen = set()
    for row in values or []:
        for cell in row or []:
            name = " ".join(str(cell or "").split())
            if not name or name.lower() in seen:
                continue
            seen.add(name.lower())
            out.append(name)
    return out


def _car_ride_grid() -> List[List[str]]:
    """Leader + Rep #1-#3 per car ride, the AT&T box found by its labels."""
    from automations.recruiting_report import fill as _fill
    from automations.shared import vantura_stations as VS
    ws = _fill.open_by_key(C.NO_DISPO_SHEET_ID).worksheet(C.NO_DISPO_TAB)
    return VS.ride_grid(ws.get(VS.READ_RANGE))


def _read_station_names() -> List[str]:
    return station_names(_car_ride_grid())


def _knocks(row: Dict) -> int:
    for k in ("Total Knocks", "Knocks", "Total"):
        v = row.get(k)
        if v not in (None, ""):
            try:
                return int(str(v).replace(",", "").strip() or 0)
            except ValueError:
                return 0
    return 0


def no_dispo_names(names: List[str], rows: List[Dict]) -> List[str]:
    """Roster names with no dispositions on `rows`: no row at all, or a row
    with zero knocks. Matched like total_knocks.guests (exact -> plain ->
    first+last -> tokens), so a middle name on one side does not count as
    absent."""
    from automations.total_knocks import guests as G
    rows = list(rows or [])
    claimed, missing = G.match_rows(rows, names)
    has = {name for i, name in claimed.items() if _knocks(rows[i]) > 0}
    # A roster nickname against Ownerville's legal name ("Nick Smedra" vs
    # "Nicholas Paul Smedra", 2026-11-07): when exactly ONE unclaimed row
    # shares the surname, that row is the rep. Two or none: still missing.
    def _short(r):
        from automations.nds_oof import config as _C
        n = G._plain(G._rep(r))
        for host, guest in (getattr(_C, "BORROWED_TAGGED", None) or {}).values():
            for t in sorted(G.tags(host, guest), key=len, reverse=True):
                if n.endswith(" " + t):
                    n = n[: -len(t) - 1].strip()
                    break
        return n.split()

    taken = set(claimed)
    # Surname read with Carlos's tag taken off, so Raf's 'Anette Climaco GP'
    # is Climaco, not GP (2026-12-28: roster 'Annett Michell Climaco' was
    # texted as no dispos with 22 knocks on Raf's Ownerville).
    for name in missing:
        last = (G._plain(name).split() or [""])[-1]
        if not last:
            continue
        cands = [i for i, r in enumerate(rows)
                 if i not in taken and (_short(r) or [""])[-1] == last]
        if len(cands) == 1:
            taken.add(cands[0])
            _log("no-dispo: %s taken as %s (same surname, only one)"
                 % (name, G._rep(rows[cands[0]])))
            if _knocks(rows[cands[0]]) > 0:
                has.add(name)
    # SHORT NAMES ON RAF'S OWNERVILLE (Carlos 2026-12-27: "A lot of people are
    # on RAFs today. Are you check in his when you say no dispos"): his rows
    # read 'Isadora GP', 'Jacob O GP', 'John E GP', 'andrew GP' -- first name,
    # maybe a last initial, then the tag -- so 'Jacob Ortega' never matched and
    # was texted as no dispos while knocking. With the tag off, a row whose
    # first name is the rep's and whose other words are the rep's words or
    # their initials is that rep -- only when it is the ONE such row for the
    # ONE such rep.
    def _fits(row_toks, name):
        nt = G._plain(name).split()
        if not row_toks or not nt or row_toks[0] != nt[0]:
            return False
        rest = nt[1:]
        return all(t in rest or (len(t) == 1 and any(x[:1] == t for x in rest))
                   for t in row_toks[1:])

    still = [n for n in missing if n not in has]
    short = {i: _short(r) for i, r in enumerate(rows) if i not in taken}
    for name in still:
        cands = [i for i, toks in short.items() if _fits(toks, name)]
        if len(cands) != 1:
            continue
        i = cands[0]
        if sum(1 for n in still if _fits(short[i], n)) != 1:
            continue
        del short[i]
        _log("no-dispo: %s taken as %s (short name)" % (name, G._rep(rows[i])))
        if _knocks(rows[i]) > 0:
            has.add(name)
    return [n for n in names if n not in has]


def _slot_clock(slot: str) -> str:
    hh, mm = slot.split(":")
    h = int(hh)
    return "%d:%s %s" % (h % 12 or 12, mm, "PM" if h >= 12 else "AM")


def no_dispo_text(missing: List[str], slot: str) -> str:
    """Carlos's wording: 'No dispositions from,' then the names, laid out
    like the 15-min gaps text (Carlos 2026-11-07: one name per line under a
    dated header) -- or, when nobody is missing (2026-11-06), that everyone
    has dispositioned."""
    if not missing:
        return "Everyone on the lineup has dispositioned! — %s" % _slot_clock(slot)
    return "No dispositions from — %s\n\n%s" % (_slot_clock(slot), "\n".join(missing))


def _no_dispo_message(today: dt.date, now: dt.datetime, rows: List[Dict],
                      state: Dict, *, send: bool) -> str:
    """The message for this slot, or ''. Never raises: a sheet hiccup costs
    this slot's message, not the tick."""
    slot = no_dispo_slot(now)
    if not slot:
        return ""
    key = "%s %s" % (today.isoformat(), slot)
    if state.get("no_dispo_slot") == key:
        return ""
    try:
        names = _read_station_names()
    except Exception as e:  # noqa: BLE001
        _log("no-dispo: Stations car rides unreadable (%s) -- skipped this slot"
             % type(e).__name__)
        return ""
    if not names:
        _log("no-dispo: no names in the Stations car rides -- nothing to check")
        return ""
    everyone = rows + borrowed_rows(today, rows)
    if not everyone:
        # No grid at all is a pull problem, not twenty reps with nothing --
        # never text the whole lineup off an empty read.
        _log("no-dispo %s: the disposition grid came back EMPTY -- not texting" % slot)
        return ""
    missing = no_dispo_names(names, everyone)
    _log("no-dispo %s: %d on the car-ride grid, %d without dispositions%s"
         % (slot, len(names), len(missing), (": " + ", ".join(missing)) if missing else ""))
    if send:
        state["no_dispo_slot"] = key
    return no_dispo_text(missing, slot)


def tick(*, send: bool, force: bool, board: bool, headless: bool = True,
         no_gaps: bool = False, now: Optional[dt.datetime] = None) -> int:
    now = now or dt.datetime.now()
    today = now.date()
    state = _state()
    # config.TEXT_ONLY_DAYS (Carlos 2026-11-22): the board + gaps TEXTS only --
    # no Slack, call-out, no-dispo, GPS alerts or weekly boards that day.
    txt_only = text_only(today)
    if txt_only:
        _log("text-only day (config.TEXT_ONLY_DAYS): board + gaps by text, no Slack")
    if not txt_only and _week_due(state, now):
        # After the 5:30 board on a Saturday: the Mon–Sat combined board. Done
        # here, before the window check, so a missed 5:30 tick still gets it
        # on the next one. Marked only on a real send.
        rc = weekly_board(today, send=send)
        if send and rc == 0:
            state["week_at"] = today.isoformat()
            _save(state)
    if not txt_only and _week_monday_due(state, now):
        # Monday morning, into today's NDS Metrics thread (Slack only): the
        # week BEFORE last's Mon–Sat board, then last week's Mon–Sat board
        # (Carlos 2026-11-02; 2026-11-09: "last Monday through Saturday knocks,
        # and the weeks prior to last weeks ... so we can compare week over
        # week"). Each post dedupes by title inside the thread. Marked done on
        # a real post of last week's board; a failed week-before board is
        # logged, never retried that day. The rep-by-rep week-over-week board
        # stays a hand run (--compare).
        last_sat = today - dt.timedelta(days=2)
        prev_sat = last_sat - dt.timedelta(days=7)
        rc_prev = weekly_board(prev_sat, send=send, thread_prefix=C.WEEK_MONDAY_THREAD)
        if rc_prev:
            _log("monday: the week-before board (%s) did not post (rc %s)" % (prev_sat, rc_prev))
        rc = weekly_board(last_sat, send=send, thread_prefix=C.WEEK_MONDAY_THREAD)
        if send and rc == 0:
            state["week_monday_at"] = today.isoformat()
            _save(state)
    if C.CAMPAIGN_ID == "__FILL__":
        _log("CAMPAIGN_ID not set -- run `rerun b2b_dispositions --probe-campaigns` and fill config.py")
        return 1
    if not force and not in_window(now):
        _log("outside the window (%s) -- nothing to do" % now.strftime("%a %H:%M"))
        return 0
    want_board = board or force or _board_due(state, now)
    want_gaps = (not no_gaps) and (force or _due(state, "gaps_at", C.GAPS_EVERY_MIN, now))
    # A "No dispositions from" slot is a reason to pull on its own: the 3:15
    # tick on 2026-11-06 found neither board nor gaps due (the 3:00 tick had
    # run late, after its wait for Raf's share) and skipped the check.
    alerts_ok = (not txt_only) or text_day_alerts(today)
    nd_slot = no_dispo_slot(now) if alerts_ok else None
    want_nodispo = bool(nd_slot) and state.get("no_dispo_slot") != "%s %s" % (today.isoformat(), nd_slot)
    if not want_board and not want_gaps and not want_nodispo:
        _log("nothing due at %s" % _clock(now))
        return 0
    out_dir = OUTPUT_DIR / today.isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    import time as _time
    t0 = _time.time()
    if want_board and not force and getattr(C, "BORROWED_WAIT", True):
        # Raf's numbers for the borrowed reps land ~4 min into the slot; our
        # own pull happens AFTER so both halves of the board are fresh.
        # OFF since 2026-11-19 (config.BORROWED_WAIT): the board goes on time
        # and the borrowed names say "(as of H:MM)" instead.
        wait_for_fresh_share(now, shared_at=lambda: _shared_at(today))
    # The grid rows are needed for the board AND for the no-dispo check: at
    # 2:45 on 2026-11-09 (no board due) the pull skipped the grid, `rows`
    # was empty, and 17 reps who HAD knocked were texted as "no dispositions".
    over, rows = pull(today, want_board=(want_board or want_nodispo), headless=headless)
    _log("timing: pull done %.0fs into the tick" % (_time.time() - t0))
    # `None` = the disposition grid failed (see pull). The gaps and the
    # call-out still go out; the board and the no-dispositions check do not,
    # and the tick still ends non-zero so the failure shows on Hub Activity.
    grid_failed = rows is None
    rows = rows or []
    # Cinthya + Nathaly, knocking on Raf's Ownerville (config.BORROWED_ROWS):
    # on OUR board picture only. `rows` (our own) is what goes to the owners'
    # board share below -- Raf's row there already carries them.
    borrowed = borrowed_rows(today, rows) if (want_board or want_gaps) else []
    board_rows = (rows + borrowed) if want_board else rows
    if grid_failed:
        board_rows = []     # never a board of the borrowed reps alone
    if send and want_board and rows:
        # Carlos's NDS crew on the owners' hourly knocks board (Eve
        # 2026-10-29) -- that board runs on Lucy 1 and cannot see this disk.
        from automations.owner_knocks_hourly import config as OK, share
        share.share(OK.CARLOS_NDS_KEY, OK.CARLOS_NAME, today, rows, log=_log)

    gap_rows = list(over)
    if want_gaps and borrowed:
        try:
            extra = borrowed_gaps(borrowed, dict(LAST_BORROW), [r.get("name") or "" for r in over], now)
            _log("gaps: %d on Raf's Ownerville over %d min%s" % (
                len(extra), C.GAP_THRESHOLD_MIN,
                (": " + ", ".join("%s %d" % (g["name"], g["minutesSinceLastKnock"]) for g in extra)) if extra else ""))
            gap_rows += extra
        except Exception as e:  # noqa: BLE001 -- our own gaps still go out
            _log("gaps: Raf's side skipped (%s)" % type(e).__name__)
    if want_gaps or not no_gaps:
        sales = _sale_clock(state, today, now, send=send)
        from automations.shared import gap_clock
        gap_rows = gap_clock.restart_gaps(gap_rows, sales, C.GAP_THRESHOLD_MIN)
        over = gap_clock.restart_gaps(over, sales, C.GAP_THRESHOLD_MIN)
    body = gaps_text(gap_rows, now) if want_gaps else ""
    # The picture's rows: the borrowed reps carry "(as of H:MM)".
    shown_rows, relabel = with_as_of(board_rows) if want_board else (board_rows, {})
    since_cols = None
    if want_board and board_rows:
        since = knocks_since_last(board_rows, state, today)
        _log("board-30: since last board -> %s"
             % ", ".join("%s %d" % (k, v) for k, v in sorted(since.items(), key=lambda kv: -kv[1])[:12]))
        since_cols = {C.BOARD_30_COL: {relabel.get(k, k): v for k, v in since.items()}}
    # The plain board carries knocks-since-last-board too (Carlos 2026-12-27:
    # "add in a column of how many knocks since last screenshot").
    pngs = (render_board(shown_rows, today, now, out_dir, extra_columns=since_cols)
            if (want_board and board_rows) else [])
    pngs30: List[Path] = []
    if want_board and board_rows and C.BOARD_30_TEST:
        # A Players' board BY TEAM (Carlos 2026-12-30: "on the A players the
        # knocks board you send can you send it by teams instead of the
        # regular knocks board"). Same columns, reps under their team. If
        # the teams can't be read, the regular board goes instead.
        book = None
        if getattr(C, "BOARD_30_BY_TEAM", False):
            try:
                from automations.nds_oof import by_team as BT
                book = BT.crew(today, log=_log)
            except Exception as e:  # noqa: BLE001
                _log("board-30: teams not read (%s: %s) -- regular board"
                     % (type(e).__name__, str(e)[:120]))
        pngs30 = render_board(shown_rows, today, now, out_dir / "last30",
                              extra_columns=since_cols, teams=book)
        # Its OWN file name: the plain board is total_knocks_<day>.png too,
        # and the text sender stages pictures by basename -- same name,
        # one picture wins, and the test board could go out as the plain one.
        renamed = []
        for p in pngs30:
            q = p.with_name(p.stem + "_last30" + p.suffix)
            p.replace(q)
            renamed.append(q)
        pngs30 = renamed
    if grid_failed:
        _log("board: the grid failed -- not drawn; no-dispo skipped; gaps go on")
    elif want_board and not board_rows:
        _log("board: no rows on the grid -- not drawn (never post blank)")
    callout = "" if (no_gaps or txt_only) else _callout(over, today, now, send=send)
    no_dispo = "" if (grid_failed or not alerts_ok) else _no_dispo_message(
        today, now, rows, state, send=send and C.NO_DISPO_SEND)

    _log("timing: board drawn %.0fs into the tick" % (_time.time() - t0))

    def _gps():
        # Every board tick (:00/:30), like Raf's: 3 failed-GPS knocks in a
        # row. AFTER the board and the gaps are out (2026-11-19): the 3:30
        # tick had its board drawn 83s in and then sat behind this check until
        # 296s -- three and a half minutes of a finished board not posted.
        if want_board and C.GPS_ALERTS and alerts_ok:
            try:
                gps_check(today, now, state, send=send, headless=headless)
            except Exception as e:  # noqa: BLE001 -- the board is already out
                _log("gps check failed: %s: %s" % (type(e).__name__, str(e)[:160]))
            _log("timing: gps check done %.0fs into the tick" % (_time.time() - t0))

    if not send:
        _log("DRY RUN -- would post:")
        _log("  board: %s" % (", ".join(p.name for p in pngs) or "(none)"))
        _log("  board-30 (NEW A Players): %s" % (", ".join(p.name for p in pngs30) or "(none)"))
        _log("  gaps:\n%s" % (body or "(nobody over 15 min)"))
        _log("  call-out: %s" % (callout or "(none)"))
        _log("  no-dispo: %s" % (no_dispo or "(none)"))
        _gps()
        return 1 if grid_failed else 0

    from automations.icd_alerts import post as P
    if pngs:
        if txt_only:
            _log("slack: board NOT posted (text-only day)")
        else:
            _post_board(pngs, today, now)
        _queue_text(C.KIND_BOARD, "%s Knocks Board — %s" % (C.TEAM, _clock(now)), today, now, paths=pngs)
        if pngs30:
            _queue_text(C.KIND_BOARD_30, "%s Knocks Board — %s" % (C.TEAM, _clock(now)),
                        today, now, paths=pngs30)
        remember_board_knocks(board_rows, state, today)
        state["board_at"] = now.isoformat(timespec="seconds")
    if body:
        if txt_only:
            _log("slack: gaps NOT posted (text-only day)")
        else:
            _post_gaps(body, today)
        _queue_text(C.KIND_GAPS, body.splitlines()[0], today, now, text=body)
    else:
        _log("gaps: nobody over 15 min -- nothing posted")
    if want_gaps:
        state["gaps_at"] = now.isoformat(timespec="seconds")
    if callout:
        P._slack(C.SLACK_CHANNEL, callout)
        _log("slack: call-out posted")
    if no_dispo:
        if C.NO_DISPO_SEND:
            # Text only (Carlos 2026-11-06: "just on the att b2b leaders
            # text chain"); the route in b2b_dispositions TEXT_ROUTES says which chain.
            _queue_text(C.KIND_NO_DISPO, no_dispo.splitlines()[0], today, now, text=no_dispo)
            _log("text: no-dispo queued")
        else:
            _log("no-dispo (NO_DISPO_SEND off, not sent): %s" % no_dispo)
    _log("timing: board + gaps out %.0fs into the tick" % (_time.time() - t0))
    _save(state)        # the sends are on record before the slow check runs
    _gps()
    _save(state)
    return 1 if grid_failed else 0


# --- GPS alerts (3 failed knocks in a row) -------------------------------------

def gps_alert_texts(rep: Dict, day: dt.date, at_least: int) -> List[Dict]:
    """[{key, body}] -- one per `at_least`+ failed-GPS streak in this rep's
    knocks today. Raf's wording (rep_knock_breakdown.run.streak_texts)."""
    from automations.rep_knock_breakdown import streaks as S
    seq = S.chronological(rep.get("rows") or [])
    out = []
    for s_, e_ in S.fail_streaks(rep.get("rows") or [], at_least):
        run = seq[s_:e_ + 1]
        dists = [d for d in (S.distance_text(x.get("gps", "")) for x in run) if d]
        body = ("GPS alert: %s has %d knocks in a row that failed GPS "
                "(%s to %s) — %s%s."
                % (rep["name"], len(run), run[0].get("time", ""),
                   run[-1].get("time", ""), S.reason_text(run),
                   " (" + " / ".join(dists[:5]) + " from the door)" if dists else ""))
        out.append({"key": S.streak_key(day, rep.get("pid", rep["name"]), run[0]),
                    "body": body})
    return out


def new_gps_alerts(reps: List[Dict], day: dt.date, state: Dict) -> List[Dict]:
    """The streak texts not yet sent today (state['gps_texted'] = {key: ts})."""
    texted = (state.get("gps_texted") or {}) if state.get("gps_texted_day") == day.isoformat() else {}
    out = []
    for rep in reps:
        for a in gps_alert_texts(rep, day, C.GPS_FAIL_STREAK):
            if a["key"] not in texted:
                out.append(a)
    return out


def _pull_knock_table(day: dt.date, *, headless: bool = True) -> List[Dict]:
    """Every rep's knocks today off Carlos's Ownerville Today's Activity."""
    from automations.rep_knock_breakdown import pull as P
    from automations.shared.tableau_patchright import ownerville_session
    from automations.total_knocks import pull as knocks
    with ownerville_session(headless=headless, profile_dir=str(C.PROFILE_DIR)) as page:
        rqst = knocks._capture_rqst(page)
        if not rqst:
            raise RuntimeError("couldn't capture the ownerville rqst token")
        page.goto("https://v2.ownerville.com/index.cfm?p=%d&rqst=%s&invD2DClientId=%s"
                  % (P.C.PAGE_TODAYS_ACTIVITY, rqst, C.CAMPAIGN_ID),
                  wait_until="networkidle", timeout=45000)
        page.wait_for_timeout(800)
        return P.pull_day(page, rqst, day)


def gps_check(today: dt.date, now: dt.datetime, state: Dict, *, send: bool,
              headless: bool = True) -> int:
    """Read the knock table, text each NEW 3-in-a-row GPS streak to the
    nds_gps route (ATT B2B Leaders). Never raises: the board matters more."""
    try:
        reps = _pull_knock_table(today, headless=headless)
    except Exception as e:  # noqa: BLE001
        _log("gps: knock table not read (%s: %s) -- skipped this tick"
             % (type(e).__name__, str(e)[:140]))
        return 0
    alerts = new_gps_alerts(reps, today, state)
    _log("gps: %d rep(s) read, %d new streak alert(s)" % (len(reps), len(alerts)))
    if not alerts:
        return 0
    if not send:
        for a in alerts:
            _log("  DRY RUN would text: %s" % a["body"])
        return 0
    if state.get("gps_texted_day") != today.isoformat():
        state["gps_texted"], state["gps_texted_day"] = {}, today.isoformat()
    n = 0
    for a in alerts:
        _queue_text(C.KIND_GPS, a["body"][:60], today, now, text=a["body"])
        state.setdefault("gps_texted", {})[a["key"]] = now.isoformat(timespec="seconds")
        _log("  text: %s" % a["body"])
        n += 1
    return n


def gps_week(saturday: Optional[dt.date] = None, *, headless: bool = True) -> int:
    """Carlos 2026-11-07 ("read mine for this week and show how many we've
    had so far"): every knock's GPS verdict off HIS Ownerville's Today's
    Activity (p=88, the table rep_knock_breakdown reads for Raf), Sun..Sat of
    the week, counted per rep and per day. Prints + writes the 'TNC Probe'
    tab. Read-only. Cinthya/Nathaly knock on Raf's Ownerville, so they are
    not here."""
    from automations.rep_knock_breakdown import pull as P
    from automations.rep_knock_breakdown import streaks as S
    from automations.shared.tableau_patchright import ownerville_session
    from automations.total_knocks import pull as knocks
    from automations.nds_tnc_check.run import _probe_dump
    today = dt.date.today()
    sat = saturday or (today + dt.timedelta(days=(5 - today.weekday()) % 7))
    sunday = sat - dt.timedelta(days=6)
    days = [sunday + dt.timedelta(days=i) for i in range(7) if sunday + dt.timedelta(days=i) <= today]
    per_rep: Dict[str, Dict] = {}
    per_day: Dict[str, Dict] = {}
    with ownerville_session(headless=headless, profile_dir=str(C.PROFILE_DIR)) as page:
        rqst = knocks._capture_rqst(page)
        if not rqst:
            raise RuntimeError("couldn't capture the ownerville rqst token")
        page.goto("https://v2.ownerville.com/index.cfm?p=%d&rqst=%s&invD2DClientId=%s"
                  % (P.C.PAGE_TODAYS_ACTIVITY, rqst, C.CAMPAIGN_ID),
                  wait_until="networkidle", timeout=45000)
        page.wait_for_timeout(800)
        for day in days:
            try:
                reps = P.pull_day(page, rqst, day)
            except Exception as e:  # noqa: BLE001 -- a day with nobody out
                _log("gps-week %s: %s" % (day, str(e)[:120]))
                continue
            d = per_day.setdefault(day.isoformat(), {"knocks": 0, "failed": 0, "reps": 0})
            for rep in reps:
                rows = rep.get("rows") or []
                failed = [x for x in rows if S.gps_failed(x)]
                if rows:
                    d["reps"] += 1
                d["knocks"] += len(rows)
                d["failed"] += len(failed)
                pr = per_rep.setdefault(rep["name"], {"knocks": 0, "failed": 0, "reasons": {},
                                                      "streak3": 0, "days": {}})
                pr["knocks"] += len(rows)
                pr["failed"] += len(failed)
                pr["days"][day.strftime("%a")] = "%d/%d" % (len(failed), len(rows))
                for x in failed:
                    why = S.reason(x.get("gps", ""))
                    pr["reasons"][why] = pr["reasons"].get(why, 0) + 1
                pr["streak3"] += len(S.fail_streaks(S.chronological(rows), 3))
            _log("gps-week %s: %d rep(s), %d knocks, %d failed GPS"
                 % (day, d["reps"], d["knocks"], d["failed"]))
    lines = ["week %s..%s (through %s)" % (sunday, sat, days[-1] if days else "-")]
    tot_k = sum(v["knocks"] for v in per_day.values())
    tot_f = sum(v["failed"] for v in per_day.values())
    lines.append("TOTAL: %d knocks, %d failed GPS (%.1f%%)" % (tot_k, tot_f, (100.0 * tot_f / tot_k) if tot_k else 0))
    for day, v in sorted(per_day.items()):
        lines.append("%s: %d reps, %d knocks, %d failed" % (day, v["reps"], v["knocks"], v["failed"]))
    for name, v in sorted(per_rep.items(), key=lambda kv: (-kv[1]["failed"], kv[0])):
        lines.append("%s: %d failed / %d knocks; %s; 3-in-a-row streaks: %d; by day %s"
                     % (name, v["failed"], v["knocks"],
                        ", ".join("%d %s" % (n, w) for w, n in sorted(v["reasons"].items(), key=lambda kv: -kv[1])) or "-",
                        v["streak3"], " ".join("%s %s" % (d, c) for d, c in v["days"].items())))
    for l in lines:
        _log("gps-week: " + l)
    _probe_dump("GPS week %s" % sat, lines, log=_log)
    return 0


def _share_dump() -> int:
    """Diagnostic: what is on the relay workbook's 'Lucy Knocks' tab right
    now, as Lucy 2 sees it (the mini cannot read that workbook)."""
    import json as _json
    from automations.owner_knocks_hourly import share as S
    from automations.total_knocks import guests as G
    want = [n for ns in (getattr(C, "BORROWED_ROWS", {}) or {}).values() for n in ns]
    try:
        ws = S._tab(S._book())
        lines = ws.get_all_values() if ws is not None else []
    except Exception as e:  # noqa: BLE001
        _log("share-dump: tab unavailable: %s: %s" % (type(e).__name__, str(e)[:160]))
        return 1
    _log("share-dump: %d row(s) incl. header; header=%s" % (len(lines), lines[:1]))
    for r in lines[1:]:
        r = list(r) + [""] * (len(S.HEADER) - len(r))
        try:
            rows = _json.loads(r[S.K_ROWS] or "[]")
        except ValueError:
            rows = None
        hits = []
        if rows:
            try:
                hit_map, _missing = G.match_rows(rows, want)
                hits = [G._rep(rows[i]) for i in hit_map]
            except Exception as e:  # noqa: BLE001
                hits = ["(match failed: %s)" % type(e).__name__]
        _log("share-dump: key=%r owner=%r day=%r at=%r rows=%s hits=%s"
             % (r[S.K_KEY], r[S.K_OWNER], r[S.K_DAY], r[S.K_AT],
                "bad-json" if rows is None else len(rows), hits))
    # The office Macs' own relay ('ICD Knocks') -- where Raf's rows live
    # since his board left Lucy 1 (2026-11-03).
    try:
        from automations.icd_alerts import knocks_map as KM, knocks_post as KP
        kws = S._book().worksheet(KP.KNOCKS_TAB)
        klines = kws.get_all_values()
    except Exception as e:  # noqa: BLE001
        _log("share-dump: '%s' unavailable: %s: %s"
             % ("ICD Knocks", type(e).__name__, str(e)[:160]))
        return 0
    _log("share-dump: ICD Knocks %d row(s); header=%s" % (len(klines), klines[:1]))
    for row in klines[1:]:
        row = list(row) + [""] * (KP.KN_POSTED + 1 - len(row))
        try:
            raw = _json.loads(row[KP.KN_ROWS] or "[]")
            tracker = _json.loads(row[KP.KN_TRACKER] or "[]")
            rows = KM.to_rows(raw, tracker)
        except Exception as e:  # noqa: BLE001
            rows = None
            err = type(e).__name__
        hits = []
        if rows:
            try:
                hit_map, _m = G.match_rows(rows, want)
                hits = [G._rep(rows[i]) for i in hit_map]
            except Exception as e:  # noqa: BLE001
                hits = ["(match failed: %s)" % type(e).__name__]
        _log("share-dump: ICD office=%r day=%r received=%r rows=%s keys=%s hits=%s"
             % (row[KP.KN_OFFICE], row[KP.KN_DAY], row[KP.KN_RECEIVED],
                ("bad: " + err) if rows is None else len(rows),
                sorted(rows[0].keys())[:8] if rows else [], hits))
        okey = (row[KP.KN_OFFICE] or "").strip().lower()
        if okey in {str(o).lower() for o in (getattr(C, "BORROWED_ICD_OFFICES", {}) or {}).values()}:
            # Every name, raw grid and mapped, to the control sheet (logtail
            # truncates): is a borrowed rep missing from the relay itself,
            # or dropped by the map?
            try:
                raw = _json.loads(row[KP.KN_ROWS] or "[]")
                tracker = _json.loads(row[KP.KN_TRACKER] or "[]")
            except ValueError:
                raw, tracker = [], []
            lines = ["raw grid rows: %d; tracker rows: %d; mapped rows: %s"
                     % (len(raw), len(tracker), len(rows) if rows else 0)]
            if raw:
                lines.append("raw keys: " + ", ".join(sorted(raw[0].keys())))
            lines += ["raw: " + " | ".join(str(v) for v in x.values())[:300] for x in raw]
            lines += ["tracker: " + " | ".join(str(v) for v in x.values())[:200] for x in tracker]
            lines += ["mapped: " + G._rep(x) for x in (rows or [])]
            from automations.nds_tnc_check.run import _probe_dump
            _probe_dump("ICD Knocks office %s %s" % (okey, row[KP.KN_DAY]), lines, log=_log)
    # The SALES relay row for Carlos's office (what Lucy 1's standings text
    # reads): Sales JSON vs Last Posted, and when the office Mac last wrote.
    try:
        from automations.icd_sales_board import relay_read as RR
        rws = S._book().worksheet(RR.RELAY_TAB)
        grid = rws.get_all_values()
        header = [str(h).strip() for h in grid[0]] if grid else []
        # 'raf' too (2026-11-22): his machine's applied release and last
        # check-in, read off the machine blob -- is a pushed release on it yet?
        want_off = {"carlos-b2batt", "carlos-nds", "carlos", "raf"}
        from automations.icd_alerts import post as _P
        for raw_row in grid[1:]:
            rec = dict(zip(header, raw_row))
            if (rec.get(RR.COL_OFFICE) or "").strip().lower() not in want_off:
                continue
            _log("share-dump: machines office=%r day=%r %s"
                 % (rec.get(RR.COL_OFFICE), rec.get(RR.COL_DAY),
                    json.dumps(_P.machines_for(raw_row, _P.COL_MACHINES))[:600]))
            _log("share-dump: ICD Relay office=%r day=%r local=%r agent=%r sales=%s last_posted=%s"
                 % (rec.get(RR.COL_OFFICE), rec.get(RR.COL_DAY), rec.get(RR.COL_LOCAL),
                    (rec.get(RR.COL_AGENT) or "")[:20],
                    (rec.get(RR.COL_SALES) or "")[:300],
                    (rec.get("Last Posted Sales JSON") or "")[:300]))
            lines = ["%s: %s" % (k, (v or "")[:3000]) for k, v in rec.items()
                     if k and k != RR.COL_RECORDS]
            _probe_dump("ICD Relay office %s %s" % (rec.get(RR.COL_OFFICE), rec.get(RR.COL_DAY)),
                        lines, log=_log)
    except Exception as e:  # noqa: BLE001
        _log("share-dump: 'ICD Relay' unavailable: %s: %s" % (type(e).__name__, str(e)[:160]))
    return 0


# --- the week recap (one thread, all the pictures) ---------------------------
def recap_days(saturday: dt.date) -> List[dt.date]:
    """Mon..Sat of the week that ends on `saturday`."""
    monday = saturday - dt.timedelta(days=5)
    return [monday + dt.timedelta(days=i) for i in range(6)]


def _last_board_from_slack(day: dt.date, client):
    """A day with no board on disk: pull the LAST '*NDS Knocks Board — H:MM*'
    reply (with its picture) back out of that day's NDS Metrics thread in
    #alphalete-gp-sales. -> (downloaded paths, clock text)."""
    import requests
    state = (Path(__file__).resolve().parents[2] / "output" / "nds_metrics"
             / f"thread_{day.isoformat()}.json")
    try:
        ts = json.loads(state.read_text()).get("ts")
    except Exception:  # noqa: BLE001
        ts = None
    if not ts:
        _log("%s: no NDS Metrics thread state on this box" % day)
        return [], ""
    reps = client.conversations_replies(channel=C.SLACK_CHANNEL, ts=ts, limit=500)
    prefix = "%s Knocks Board — " % C.TEAM
    hits = [m for m in reps.get("messages", [])[1:]
            if (m.get("text") or "").replace("*", "").startswith(prefix)
            and "Mon–Sat" not in (m.get("text") or "") and m.get("files")]
    if not hits:
        _log("%s: no board reply in the NDS Metrics thread" % day)
        return [], ""
    last = max(hits, key=lambda m: float(m.get("ts") or 0))
    clock = (last.get("text") or "").replace("*", "").split("— ", 1)[-1].strip()
    out_dir = OUTPUT_DIR / day.isoformat()
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for f in last.get("files", []):
        url = f.get("url_private_download") or f.get("url_private")
        if not url:
            continue
        r = requests.get(url, headers={"Authorization": "Bearer %s" % client.token},
                         timeout=60)
        if r.status_code != 200 or len(r.content) < 1000:
            _log("%s: download of %s failed (%s)" % (day, f.get("name"), r.status_code))
            continue
        dest = out_dir / ("slack_%s" % (f.get("name") or "board.png"))
        dest.write_bytes(r.content)
        paths.append(dest)
    return paths, clock


def recap_week(saturday: dt.date, *, channel: str, send: bool) -> int:
    """Carlos 2026-11-06: "send me the weekly knocks board for last week and
    each individual end of day knocks for last week. Create a thread on the a
    players slack and post them all on there." ONE new thread in `channel`
    (config.RECAP_CHANNEL = #a-players-b2b): the Mon–Sat combined board
    first, then each day's LAST board of the day. output/nds_oof/<date>/
    holds one board per day that every tick overwrites, so the file on disk
    IS the end-of-day picture; a day with nothing on disk is fetched back
    from that day's NDS Metrics thread. Dry by default: lists the plan."""
    from automations.weekly_knock_dispositions import run as W
    days = recap_days(saturday)
    monday = days[0]
    png = (Path(W.OUT_DIR) / W._slug(C.WEEK_ROW_KEY)
           / ("weekly_knock_dispositions_%s.png" % saturday.isoformat()))
    if not png.exists():
        _log("weekly board: not on disk -- rendering it (dry) with weekly_knock_dispositions")
        W.main(["--office", C.WEEK_ROW_KEY, saturday.isoformat(), "--dry-run"])
    if not png.exists():
        _log("weekly board: still no picture at %s" % png)
        return 1
    span = "%s–%s" % (monday.strftime("%-m/%-d"), saturday.strftime("%-m/%-d"))
    items = [(png, "*%s Knocks Board — Mon–Sat %s*" % (C.TEAM, span))]
    _log("weekly: %s" % png)
    from automations.shared import slack_metrics_post as smp
    client = smp._client()
    for d in days:
        ddir = OUTPUT_DIR / d.isoformat()
        pngs = (sorted((p for p in ddir.glob("*.png") if not p.name.startswith("slack_")),
                       key=lambda p: p.stat().st_mtime) if ddir.exists() else [])
        src = "disk"
        if pngs:
            newest = pngs[-1].stat().st_mtime
            pngs = [p for p in pngs if newest - p.stat().st_mtime < 120]   # the last tick's set
            when = dt.datetime.fromtimestamp(newest).strftime("%-I:%M %p")
        else:
            src = "slack"
            pngs, when = _last_board_from_slack(d, client)
        if not pngs:
            _log("%s: no end-of-day board anywhere -- skipped" % d)
            continue
        label = "*%s Knocks Board — %s %s, end of day (%s)*" % (
            C.TEAM, d.strftime("%a"), d.strftime("%-m/%-d"), when)
        for i, p in enumerate(pngs):
            items.append((p, label if i == 0 else None))
        _log("%s: %s (%s, %s)" % (d, ", ".join(p.name for p in pngs), src, when))
    head = ("*%s Knocks — week of Mon %s – Sat %s*\nThe Mon–Sat board, then each "
            "day's end-of-day board, in this thread." % (
                C.TEAM, monday.strftime("%-m/%-d"), saturday.strftime("%-m/%-d")))
    # Never twice (2026-11-06: the queue re-ran a --send row and the room
    # got the thread two times): a parent with this exact text today = done.
    oldest = dt.datetime.combine(dt.date.today(), dt.time.min).timestamp()
    try:
        hist = client.conversations_history(channel=channel, oldest=str(oldest), limit=200)
        dup = next((m for m in hist.get("messages", [])
                    if (m.get("text") or "").strip() == head.strip()), None)
    except Exception as e:  # noqa: BLE001
        _log("history check failed (%s) -- going ahead" % type(e).__name__)
        dup = None
    if dup:
        _log("already in %s today (parent %s) -- not posting again" % (channel, dup.get("ts")))
        return 0
    if not send:
        _log("DRY RUN -- would open a thread in %s:\n%s\nand post %d picture(s)"
             % (channel, head, len(items)))
        return 0
    parent = client.chat_postMessage(channel=channel, text=head)
    ts = parent["ts"]
    for p, comment in items:
        client.files_upload_v2(channel=channel, file=str(p), filename=p.name,
                               initial_comment=comment, thread_ts=ts)
    _log("posted %d picture(s) in a new thread (%s) in %s" % (len(items), ts, channel))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--send", action="store_true", help="post to Slack and queue the texts")
    ap.add_argument("--force", action="store_true", help="ignore the window and the cadences")
    ap.add_argument("--board", action="store_true", help="draw the board this tick")
    ap.add_argument("--week", metavar="SATURDAY",
                    help="run the Mon–Sat combined board for that Saturday "
                         "(YYYY-MM-DD) and exit; --send posts and texts it")
    ap.add_argument("--week-thread", metavar="PREFIX", default="",
                    help="with --week: post the picture into TODAY's thread whose "
                         "text starts with PREFIX, Slack only (no texts)")
    ap.add_argument("--compare", metavar="SATURDAY",
                    help="week-over-week board (that week vs the one before), "
                         "every rep and stat, into today's --week-thread thread; "
                         "--send posts it (Slack only)")
    ap.add_argument("--no-gaps", action="store_true",
                    help="board only: no gap list, no call-out (a hand run after hours)")
    ap.add_argument("--recap-week", metavar="SATURDAY",
                    help="one new thread with that week's Mon–Sat board + every "
                         "day's end-of-day board (YYYY-MM-DD); --send posts it")
    ap.add_argument("--recap-channel", default=C.RECAP_CHANNEL,
                    help="where --recap-week opens its thread (default #a-players-b2b)")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--gps-week", nargs="?", const="", metavar="SATURDAY",
                    help="count failed-GPS knocks per rep, Sun..Sat of that week "
                         "(default this week), read-only")
    ap.add_argument("--gps-now", action="store_true",
                    help="read today's knock table and text new 3-in-a-row GPS "
                         "streaks (--send to really text)")
    ap.add_argument("--by-team", nargs="?", const="", metavar="DAY",
                    help="draw that day's board (default yesterday) with the reps "
                         "under their team; posts nothing")
    ap.add_argument("--share-dump", action="store_true",
                    help="print every 'Lucy Knocks' row (key/owner/day/at/"
                         "rows + the borrowed names found) and exit")
    args = ap.parse_args(argv)
    if args.gps_now:
        st = _state()
        n = gps_check(dt.date.today(), dt.datetime.now(), st, send=args.send,
                      headless=not args.headed)
        if args.send:
            _save(st)
        _log("gps-now: %d alert(s) %s" % (n, "texted" if args.send else "(dry run)"))
        return 0
    if args.gps_week is not None:
        return gps_week(dt.date.fromisoformat(args.gps_week) if args.gps_week else None,
                        headless=not args.headed)
    if args.share_dump:
        return _share_dump()
    if args.by_team is not None:
        return by_team_board(dt.date.fromisoformat(args.by_team) if args.by_team
                             else dt.date.today() - dt.timedelta(days=1),
                             headless=not args.headed)
    if args.recap_week:
        return recap_week(dt.date.fromisoformat(args.recap_week),
                          channel=args.recap_channel, send=args.send)
    if args.compare:
        from automations.nds_oof import week_compare as WC
        return WC.post(dt.date.fromisoformat(args.compare),
                       thread_prefix=args.week_thread or C.WEEK_MONDAY_THREAD,
                       send=args.send)
    if args.week:
        return weekly_board(dt.date.fromisoformat(args.week), send=args.send,
                            thread_prefix=args.week_thread)
    return tick(send=args.send, force=args.force, board=args.board,
                headless=not args.headed, no_gaps=args.no_gaps)


if __name__ == "__main__":
    sys.exit(main())
