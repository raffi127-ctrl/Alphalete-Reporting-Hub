"""First Day of Training on Nicolas's calendar: copy "showed up" Yes AND No
over from Carlos's own office, for the starters this folder put there (Carlos
2026-12-07; the No half 2026-12-11).

The Monday the first 14 Verizon starters were due, Carlos: "you scheduled all
the new starts for 8am today you should have scheduled them for the time
they're scheduled for. some have showed already. can you check carlos'
calendar and mark the ones as yes for the ones that are here. dont mark no for
any yet".

    lucy rerun second_round_report --starts-showed 2026-12-07                  # plan only
    lucy rerun second_round_report --starts-showed 2026-12-07 --starts-live    # mark them (Yes and No)
    ... --starts-showed 2026-12-11 --starts-live --starts-test-no "DUMMY 12/11"   # the dummy's own No, a test

The people are the "AS Calendar Adds" rows whose Start Date is that day and
whose Status is done. For each one:
  * Carlos's office (11580, READ ONLY -- nothing is ever clicked there): the
    day's FIRST DAY OF TRAINING list says Yes, No or nothing yet, and the time
    the start is really booked for;
  * Nicolas's office (23536): the same person's row on the same list.
Yes over there and nothing ticked here = tick Yes here; No over there and
nothing ticked here = tick No here. Carlos 2026-12-11: "those that didn't show
up for training need to be marked no. So everything needs to be updated daily
on Nico's end." Nicolas's calendar follows Carlos's: when Carlos changes a
mark (a No that walks in late and becomes a Yes), the other box is ticked here
too -- Mondays this runs every half hour through the day, so an early No is
common. A mark is never UN-ticked here (nothing on Carlos's side = leave it).

A No is the path that can offer the applicant a text, so every save here goes
through a browser-level block: a POST that carries a send flag set to
true/1/yes is ABORTED before it leaves the machine (and ends the run), on top
of the template check and the "do you want to send" check below. 23536 has
no SMS line at all ("Not Activated", 12/6), so nothing could be delivered
even then.

The plan, one row a person, goes to the control sheet's "AS Starts Showed" tab
(names stay in the sheet: this repo is public and the log holds counts only);
what the page looks like and every save go to "AS Starts Log".

Live guards, the adds' own: office 23536 only, re-read off the page before
every tick; every SMS and email template type there must be empty; a box that
asks whether to send a message stops the run; each tick is read back off a
fresh copy of the calendar, and the first one that does not read Yes ends the
run.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from typing import Dict, List, Optional

from automations.second_round_report import calendar_add as CA
from automations.second_round_report import calendar_walk as W
from automations.second_round_report.calendar_probe import Sink

TAB = "AS Starts Showed"
LOG_TAB = "AS Starts Log"
HEADER = ["Day", "Key", "First", "Last", "Carlos Time", "Carlos Showed", "Nico Time", "Nico Showed",
          "Plan", "Result", "Updated"]
SOURCE_OFFICE = "11580"          # Carlos's: read only
OFFICE = CA.OFFICE               # Nicolas's: the only one this ticks in
SECTION = "#calendar_4"          # FIRST DAY OF TRAINING (calendar4th)
_TIME = re.compile(r"\b(\d{1,2}:\d{2})\s*([AP]M)\b", re.I)

#: the day's first-day rows, each tagged data-start-row=<n> so a tick can find it again
_UNITS_JS = r"""(sel) => {
  const trim = (s, n) => (s || '').replace(/\s+/g, ' ').trim().slice(0, n);
  const vis = el => !!(el.offsetWidth || el.offsetHeight);
  const conts = [...document.querySelectorAll("[id^='calendar_']")].filter(e => /^calendar_\d+$/.test(e.id))
    .map(e => e.id + ':' + e.querySelectorAll('tr').length + 'tr/' + e.querySelectorAll('input[type=radio]').length + 'radio');
  const root = document.querySelector(sel);
  if (!root) return {found: false, conts};
  document.querySelectorAll('[data-start-row]').forEach(e => e.removeAttribute('data-start-row'));
  let head = '';
  for (let e = root, i = 0; e && i < 4 && !head; e = e.parentElement, i++) {
    let p = e.previousElementSibling;
    for (let j = 0; p && j < 3 && !head; p = p.previousElementSibling, j++) head = trim(p.innerText, 90);
  }
  const hrow = [...root.querySelectorAll('tr')].find(r => r.querySelector('th'));
  const isShow = r => /show/i.test((r.className || '') + ' ' + (r.getAttribute('name') || ''));
  // a person's row: it holds the show-up radio, or (a day still ahead may have none yet) it is a full row of cells
  let units = [...root.querySelectorAll('tr')].filter(tr => !tr.querySelector('tr') && !tr.querySelector('th') &&
      ([...tr.querySelectorAll('input[type=radio]')].some(isShow) || tr.querySelectorAll(':scope > td').length >= 8));
  let kind = 'tr';
  if (!units.length) { units = [...root.querySelectorAll('.infoBox')]; kind = 'infoBox'; }
  const label = r => {
    if (r.labels && r.labels[0]) return trim(r.labels[0].innerText, 14);
    let n = r.nextSibling;
    while (n && n.nodeType === 3 && !n.textContent.trim()) n = n.nextSibling;
    if (n && n.nodeType === 3) return trim(n.textContent, 14);
    if (n && n.nodeType === 1 && n.tagName !== 'INPUT') return trim(n.innerText, 14);
    return '';
  };
  return {found: true, conts, head, kind, loaded: !!root.querySelector('table, .errorBox'),
          cols: hrow ? [...hrow.children].map(c => trim(c.innerText, 24)) : [],
          units: units.map((u, i) => {
    u.setAttribute('data-start-row', String(i + 1));
    const cells = kind === 'tr' ? [...u.children].map(td => trim(td.innerText, 90))
                                : trim(u.innerText, 600).split(/ {2,}|\n/).map(s => trim(s, 90));
    const named = u.matches('[data-fname]') ? u : u.querySelector('[data-fname]');
    return {n: i + 1, cells,
            fname: named ? trim(named.getAttribute('data-fname'), 60) : '',
            lname: named ? trim(named.getAttribute('data-lname'), 60) : '',
            mail: [...u.querySelectorAll("a[href^='mailto:']")].map(a => trim(a.getAttribute('href').slice(7), 90)).join(' '),
            radios: [...u.querySelectorAll('input[type=radio]')].map((r, k) => ({k, show: isShow(r), cls: trim(r.className, 40),
                      name: trim(r.getAttribute('name'), 40).replace(/\d+/g, 'N'), value: trim(r.value, 8),
                      checked: !!r.checked, label: label(r), vis: vis(r), off: !!r.disabled})),
            links: [...u.querySelectorAll('a')].filter(vis).map(a => trim(a.innerText || a.title, 30)).filter(Boolean),
            selects: [...u.querySelectorAll('select')].map(s => trim(s.className || s.id.replace(/\d+/g, 'N'), 30) + '=' +
                      trim(s.options[s.selectedIndex] ? s.options[s.selectedIndex].text : '', 30))};
  })};
}"""

#: what a click on the show-up radio runs (the page's own handler source), for the log
_HANDLER_JS = r"""() => {
  const out = [];
  try {
    const $ = window.jQuery;
    const scan = (el, where) => {
      if (!el || !$ || !$._data) return;
      const ev = $._data(el, 'events') || {};
      for (const k of Object.keys(ev)) for (const h of ev[k]) {
        const src = String(h.handler);
        if (/showUpBob/i.test(h.selector || '') || /showUpBob/i.test(src.slice(0, 6000)))
          out.push(where + ' on ' + k + ' [' + (h.selector || '') + '] ' + src.slice(0, 3400));
      }
    };
    scan(document, 'document'); scan(document.body, 'body');
    scan(document.querySelector('#calendar_4'), '#calendar_4');
    scan(document.querySelector("input[class*='howUpBob']"), 'radio');
  } catch (e) { out.push('error ' + e); }
  try {
    const c = typeof cal !== 'undefined' ? cal : null;
    if (c) for (const k of Object.keys(c)) {
      if (typeof c[k] !== 'function') continue;
      const src = String(c[k]);
      if (/ShowUpBob/i.test(k) || /saveShowUpBob/.test(src)) out.unshift('cal.' + k + ' = ' + src.slice(0, 3400));
    }
  } catch (e) { out.push('error ' + e); }
  for (const s of document.scripts) {
    const t = s.textContent || '';
    const i = t.search(/showUpBob/i);
    if (i >= 0 && out.length < 6) out.push('inline script: ' + t.slice(Math.max(0, i - 300), i + 3000));
  }
  return out;
}"""


def _norm(s) -> str:
    return " ".join(str(s or "").lower().split())


def _digits(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def same(p: Dict[str, str], u: Dict) -> str:
    """Is calendar row `u` this person? 'sure' = the name and (the phone or the
    email); 'name' = the name alone; '' = no."""
    cells = [_norm(c) for c in u.get("cells") or []]
    first, last = _norm(p.get("first")), _norm(p.get("last"))
    if not first or not last:
        return ""
    name = ((first in cells and last in cells) or ("%s %s" % (first, last)) in cells
            or (_norm(u.get("fname")) == first and _norm(u.get("lname")) == last))
    phone = _digits(p.get("phone"))[-10:]
    email = _norm(p.get("email"))
    reach = ((len(phone) == 10 and any(phone in _digits(c) for c in u.get("cells") or []))
             or bool(email and (email in _norm(u.get("mail")) or any(email in c for c in cells))))
    if not name:
        # A last name fixed in Carlos's office after the person was copied to
        # Nicolas's (12/21: a placeholder last name was corrected there, so his
        # first-day row no longer carried the name we entered and her Yes was
        # never copied). The first name with the phone or the email is still her.
        first_only = (first in cells or _norm(u.get("fname")) == first
                      or any(c.startswith(first + " ") for c in cells))
        return "sure" if first_only and reach else ""
    return "sure" if reach else "name"


def find(p: Dict[str, str], units: List[Dict]) -> Optional[Dict]:
    """The ONE row that is this person: a sure match, else a lone name match.
    Two candidates = None (never a guess)."""
    hits = [(same(p, u), u) for u in units]
    sure = [u for h, u in hits if h == "sure"]
    if len(sure) == 1:
        return sure[0]
    if sure:
        return None
    name = [u for h, u in hits if h == "name"]
    return name[0] if len(name) == 1 else None


def _yes_no(r: Dict) -> str:
    """What one show-up radio means: its label, else the calendar's own values
    (1 = Yes, 2 = No on every show-up radio this site has shown)."""
    lab = _norm(r.get("label"))
    if lab in ("yes", "y"):
        return "yes"
    if lab in ("no", "n"):
        return "no"
    return {"1": "yes", "2": "no", "0": "no"}.get(str(r.get("value")), "")


def showed(u: Dict) -> str:
    """'yes', 'no' or '' (nothing ticked yet) for a first-day row."""
    for r in u.get("radios") or []:
        if r.get("show") and r.get("checked"):
            return _yes_no(r) or "?"
    return ""


def _radio_for(u: Dict, labels) -> Optional[Dict]:
    hits = [r for r in u.get("radios") or [] if r.get("show") and _norm(r.get("label")) in labels
            and r.get("vis") and not r.get("off")]
    return hits[0] if len(hits) == 1 else None


def yes_radio(u: Dict) -> Optional[Dict]:
    """The row's ONE Yes radio whose LABEL reads Yes; None when the row does
    not offer exactly one (a value alone is not enough to click on)."""
    return _radio_for(u, ("yes", "y"))


def no_radio(u: Dict) -> Optional[Dict]:
    """The row's ONE No radio whose LABEL reads No (same rule as yes_radio)."""
    return _radio_for(u, ("no", "n"))


SEND_FLAG, sends = CA.SEND_FLAG, CA.sends      # a save that would send something: aborted in the browser


def time_of(u: Dict) -> str:
    for c in u.get("cells") or []:
        m = _TIME.search(c)
        if m:
            return "%s %s" % (m.group(1).lstrip("0") or "0", m.group(2).upper())
    return ""


def plan_for(p: Dict[str, str], src: Optional[Dict], dst: Optional[Dict]) -> Dict[str, str]:
    """One person's line: what both calendars say and what to do about it.
    Carlos's Yes or No is copied here: onto an unmarked row ("mark"), or over
    the opposite mark when Carlos changed his ("change to")."""
    out = {"src_time": time_of(src) if src else "", "src_showed": showed(src) if src else "",
           "dst_time": time_of(dst) if dst else "", "dst_showed": showed(dst) if dst else ""}
    want = out["src_showed"]
    if not src:
        out["plan"] = "leave: not found on Carlos's first-day list"
    elif not dst:
        out["plan"] = "leave: not found on Nicolas's first-day list"
    elif want not in ("yes", "no"):
        out["plan"] = "leave: %s on Carlos's calendar" % ("not marked yet" if not want else "unreadable")
    elif out["dst_showed"] == want:
        out["plan"] = "already %s" % want
    elif out["dst_showed"] not in ("", "yes", "no"):
        out["plan"] = "leave: Nicolas's calendar reads %s" % out["dst_showed"]
    elif not (yes_radio(dst) if want == "yes" else no_radio(dst)):
        out["plan"] = "leave: the row offers no single %s box" % want.title()
    else:                                         # Carlos changed his mark: Nicolas's follows
        out["plan"] = ("change to %s" if out["dst_showed"] else "mark %s") % want
    return out


def counts(plans: List[Dict[str, str]]) -> str:
    c = Counter(p["plan"].split(":")[0] for p in plans)
    return ", ".join("%d %s" % (c[k], k) for k in ("mark yes", "mark no", "change to yes", "change to no", "already yes", "already no", "leave")
                     if c[k]) or "nobody"


def _shape(units: List[Dict]) -> Dict[str, str]:
    """What the rows are made of, with nothing of a person in it."""
    n = len(units)
    floor = max(3, n // 3)
    links = Counter(l for u in units for l in set(u.get("links") or []) if not re.search(r"[\d@]", l))
    radios = Counter("%s %s=%s '%s'" % (r.get("cls"), r.get("name"), r.get("value"), r.get("label"))
                     for u in units for r in u.get("radios") or [])
    sels = Counter(s.split("=")[0] for u in units for s in u.get("selects") or [])
    return {"rows": str(n),
            "showed": ", ".join("%s: %d" % (k or "not marked", v) for k, v in Counter(showed(u) for u in units).most_common()),
            "times": ", ".join("%s: %d" % (k or "no time", v) for k, v in Counter(time_of(u) for u in units).most_common()),
            "radios": " || ".join("%dx %s" % (v, k) for k, v in radios.most_common(8)),
            "links": " || ".join("%dx %s" % (v, k) for k, v in links.most_common(12) if v >= floor),
            "selects": " || ".join("%dx %s" % (v, k) for k, v in sels.most_common(6)),
            "cells": ", ".join("%d cells: %d" % (k, v) for k, v in Counter(len(u.get("cells") or []) for u in units).most_common(3))}


def _open_day(page, token: str, day: dt.date, office: str) -> Dict:
    """`day`'s calendar in the office already picked; the first-day list, read."""
    cd = "" if day == dt.date.today() else "&cd=%s" % day.strftime("%m-%d-%Y")
    page.goto("%s?rqst=%s&p=102%s" % (CA.BASE, token, cd), wait_until="domcontentloaded")
    CA._wait(page, lambda: page.evaluate(
        "(s) => { const e = document.querySelector(s); if (!e) return document.querySelectorAll(\"[id^='calendar_']\").length > 3;"
        " return !!e.querySelector('table, .errorBox'); }", SECTION), "the first-day list", 40000)
    page.wait_for_timeout(2000)
    here = CA._office(page)
    if here != office:
        raise CA.AddStop("the calendar shows office %r, not %s" % (here, office))
    got = page.evaluate(_UNITS_JS, SECTION) or {}
    if not got.get("found"):
        raise CA.AddStop("no %s on the calendar (it holds: %s)" % (SECTION, ", ".join(got.get("conts") or []) or "nothing"))
    return got


def read_first_day(days: List[dt.date], office: str = SOURCE_OFFICE, log=print) -> Dict[str, List[Dict]]:
    """The first-day rows of each of `days` in `office`, by ISO day. READ ONLY:
    it opens the calendar and reads it, nothing is clicked."""
    from automations.second_round_report.appstream_people import _session
    out: Dict[str, List[Dict]] = {}
    with _session(log) as app:
        page = app.page
        page.on("dialog", lambda d: d.dismiss())
        app.open_retention_details()
        app.select_office(office)
        for d in days:
            out[d.isoformat()] = _open_day(page, app.token, d, office).get("units") or []
            log("[starts] office %s, %s: %d first-day row(s), times %s"
                % (office, d, len(out[d.isoformat()]), _shape(out[d.isoformat()])["times"] or "-"))
    return out


def run(day: dt.date, live: bool = False, limit: Optional[int] = None, log=print, test_no: str = "") -> int:
    """`test_no`: the adds-tab Key of a DUMMY row (it must start with "DUMMY") to tick
    No for whatever Carlos's calendar says -- the one way to try the No path on
    someone who is not a real applicant."""
    if test_no and not test_no.upper().startswith("DUMMY"):
        raise RuntimeError("--starts-test-no takes a DUMMY row's key only, not %r" % test_no)
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.second_round_report.appstream_people import CONTROL_SHEET, _session
    from automations.second_round_report import calendar_probe as CP
    if OFFICE not in W.ALLOWED_OFFICES:
        raise RuntimeError("office %s is not one the walk may act in" % OFFICE)
    sh = open_by_key(CONTROL_SHEET)
    vals = _retry(lambda: sh.worksheet(CA.TAB).get("A1:O400"))
    if not vals or [h.strip() for h in vals[0][:8]] != CA.HEADER[:8]:
        raise RuntimeError("the '%s' tab does not start with %s" % (CA.TAB, CA.HEADER[:8]))
    people = [p for p in CA.clean_people(vals[1:]) if p["start_date"] == day.isoformat() and p["status"].lower() == "done"]
    log("[starts] %s: %d starter(s) on the adds tab for that day%s" % (day, len(people), "" if live else " (plan only)"))
    sink = Sink(log)
    cur = {"step": "start"}
    stamp = dt.datetime.now().isoformat(timespec="seconds")
    plans: List[Dict[str, str]] = []
    marked = 0
    sent = {"flag": ""}

    def guard(route):
        """Browser-level block: a POST carrying a send flag never leaves the machine."""
        try:
            req = route.request
            post = (req.post_data or "") if req.method == "POST" else ""
        except Exception:  # noqa: BLE001 -- unreadable body: let it through, on_request logs it
            post = ""
        if sends(post):
            sent["flag"] = "a save carried a send flag and was BLOCKED before it left: %s" % SEND_FLAG.search(post).group(0)
            route.abort()
        else:
            route.continue_()

    def on_request(req):
        try:
            if req.method == "POST" and not W._STATIC.search(req.url):
                post = req.post_data or ""
                if sends(post):
                    sent["flag"] = sent["flag"] or "a save posted a send flag"
                sink.add(cur["step"], "REQ", req.method, req.url[:300], post[:900], phones="c")
        except Exception:  # noqa: BLE001
            pass

    def on_response(resp):
        try:
            if resp.request.resource_type in ("xhr", "fetch") and resp.request.method == "POST" and not W._STATIC.search(resp.url):
                sink.add(cur["step"], "ANSWER", str(resp.status), resp.url[:200], (resp.text() or "")[:300], phones="c")
        except Exception:  # noqa: BLE001
            pass

    def on_dialog(d):
        try:
            sink.add(cur["step"], "DIALOG", d.type, (d.message or "")[:900], "dismissed")
            d.dismiss()
        except Exception:  # noqa: BLE001
            pass

    def note_shape(where: str, got: Dict) -> None:
        s = _shape(got.get("units") or [])
        sink.add(where, "SECTION", got.get("head"), "kind %s | columns: %s" % (got.get("kind"), " | ".join(got.get("cols") or [])),
                 "on the page: %s" % ", ".join(got.get("conts") or []), s["cells"], phones="")
        sink.add(where, "ROWS", "%s row(s) | showed %s" % (s["rows"], s["showed"]), "times %s" % s["times"], s["radios"],
                 "links %s | selects %s" % (s["links"], s["selects"]), phones="")
        log("[starts] %s: %s first-day row(s); showed %s; times %s" % (where, s["rows"], s["showed"] or "-", s["times"] or "-"))

    try:
        with _session(log) as app:
            page = app.page
            try:
                page.set_default_timeout(W.STEP_TIMEOUT_MS)
            except Exception:  # noqa: BLE001
                pass
            page.on("dialog", on_dialog)
            # 1. Carlos's office: read, and nothing else
            cur["step"] = "read %s" % SOURCE_OFFICE
            app.open_retention_details()
            app.select_office(SOURCE_OFFICE)
            src = _open_day(page, app.token, day, SOURCE_OFFICE)
            note_shape("office %s" % SOURCE_OFFICE, src)
            # 2. Nicolas's office
            cur["step"] = "read %s" % OFFICE
            app.open_retention_details()
            app.select_office(OFFICE)
            if CA._office(page) != OFFICE:
                raise CA.AddStop("the page shows office %r, not %s" % (CA._office(page), OFFICE))
            dst = _open_day(page, app.token, day, OFFICE)
            note_shape("office %s" % OFFICE, dst)
            for i, h in enumerate(page.evaluate(_HANDLER_JS) or []):
                sink.add("office %s" % OFFICE, "HANDLER", "show-up handler %d" % (i + 1), h[:1700], h[1700:3400], phones="")
            for p in people:
                d_row = find(p, dst.get("units") or [])
                pl = plan_for(p, find(p, src.get("units") or []), d_row)
                if test_no and p["key"].strip().lower() == test_no.strip().lower():
                    pl["plan"] = ("mark no" if d_row and not showed(d_row) and no_radio(d_row) else
                                  "leave: the dummy's row is %s" % ("missing" if not d_row else showed(d_row) or "without a single No box"))
                pl.update(key=p["key"], first=p["first"], last=p["last"], result="", person=p)
                plans.append(pl)
            log("[starts] plan: %s" % counts(plans))
            todo = [pl for pl in plans if pl["plan"] in ("mark yes", "mark no", "change to yes", "change to no")]
            if live and todo:
                texts = []
                for pg in ("332", "325"):
                    page.goto("%s?rqst=%s&p=%s" % (CA.BASE, app.token, pg), wait_until="domcontentloaded")
                    page.wait_for_timeout(1800)
                    if CA._office(page) != OFFICE:
                        raise CA.AddStop("the template page is not office %s" % OFFICE)
                    texts.append(page.evaluate("() => document.body ? document.body.innerText : ''") or "")
                ok, why = CA.templates_empty(texts[0], texts[1])
                sink.add("start", "TEMPLATES", "empty" if ok else "NOT EMPTY", why)
                log("[starts] templates: %s" % why)
                if not ok:
                    raise CA.AddStop("templates are not all empty: %s" % why)
                page.route("**/*", guard)
                page.on("request", on_request)
                page.on("response", on_response)
                for pl in todo:
                    if limit is not None and marked >= limit:
                        break
                    p = pl["person"]
                    want = pl["plan"].split()[-1]                  # yes / no
                    cur["step"] = "row %s %s: %s" % (p["rownum"], p["key"], want)
                    try:
                        now = _open_day(page, app.token, day, OFFICE)
                        u = find(p, now.get("units") or [])
                        if not u:
                            raise CA.AddStop("the row is not on the list any more")
                        if showed(u) == want:
                            pl["result"] = "already %s" % want
                            continue
                        change = pl["plan"].startswith("change")
                        if showed(u) and not change:
                            raise CA.AddStop("the row reads %s now" % showed(u))
                        r = yes_radio(u) if want == "yes" else no_radio(u)
                        if not r:
                            raise CA.AddStop("the row offers no single %s box" % want.title())
                        if CA._office(page) != OFFICE:
                            raise CA.AddStop("the page is not office %s" % OFFICE)
                        page.locator("%s [data-start-row='%d'] input[type=radio]" % (SECTION, u["n"])).nth(r["k"]).click(no_wait_after=True)
                        page.wait_for_timeout(2000)
                        CA._no_send_prompt(page)
                        if sent["flag"]:
                            raise CA.AddStop(sent["flag"])
                        for d in CA._dialogs(page):
                            sink.add(cur["step"], "OPEN DIALOG", d)
                        if CA._dialogs(page):
                            raise CA.AddStop("a box opened after the tick; left as it is")
                        back = find(p, _open_day(page, app.token, day, OFFICE).get("units") or [])
                        if not back or showed(back) != want:
                            raise CA.AddStop("after the tick the row reads %r, not %s" % (showed(back) if back else "gone", want))
                        if sent["flag"]:
                            raise CA.AddStop(sent["flag"])
                        pl["result"] = ("changed to %s" if change else "marked %s") % want
                        marked += 1
                        log("[starts] row %s (%s): %s" % (p["rownum"], p["key"], pl["result"]))
                    except Exception as e:  # noqa: BLE001 -- the first row that stops ends the run
                        pl["result"] = "stopped: %s: %s" % (type(e).__name__, str(e)[:220])
                        sink.add(cur["step"], "STOP", "%s: %s" % (type(e).__name__, str(e)[:600]))
                        log("[starts] row %s (%s): %s" % (p["rownum"], p["key"], pl["result"][:160]))
                        break
            page.wait_for_timeout(1200)
    except CA.AddStop as e:
        sink.add(cur["step"], "STOP", str(e)[:800])
        log("[starts] STOPPED: %s" % str(e)[:300])
    finally:
        try:
            CP.write_tab(sink.rows, log=log, tab=LOG_TAB)
        except Exception as e:  # noqa: BLE001
            log("[starts] could not write the log tab: %s" % str(e)[:200])
        if plans:
            rows = [[day.isoformat(), pl["key"], pl["first"], pl["last"], pl["src_time"], pl["src_showed"], pl["dst_time"],
                     pl["dst_showed"], pl["plan"], pl["result"], stamp] for pl in plans]
            try:
                try:
                    ws = sh.worksheet(TAB)
                except Exception:  # noqa: BLE001 -- first run: make the tab
                    ws = sh.add_worksheet(title=TAB, rows=200, cols=len(HEADER))
                old = [r for r in (_retry(lambda: ws.get("A2:K400")) or []) if r and r[0] != day.isoformat()][-300:]
                _retry(lambda: ws.clear())          # other days' lines stay: the evening pass runs several days
                _retry(lambda: ws.update("A1", [HEADER] + old + rows, value_input_option="RAW"))
            except Exception as e:  # noqa: BLE001
                log("[starts] could not write the '%s' tab: %s" % (TAB, str(e)[:200]))
    log("[starts] done: %d marked this run%s" % (marked, "" if live else " (plan only: nothing was ticked)"))
    return 0
