"""Carlos's Daily Update, kept by Lucy from ApplicantStream (Carlos 2026-12-30).

Carlos: "moving forward, you update the daily update. You just have to always
make sure you check the day priors in case there was an update made on an
applicant, like in case someone called back or texted back ... And then also
you have to check the notes. Like yesterday on second rounds, I did a second
round that's going to go towards Verizon. So on the daily update ... put that
in as the Verizon campaign if the individuals took the job ... on the calendar,
on the second round, in the notes, you'll be able to see going to Nico ...
Update it at 4 o'clock, check it at 5 o'clock, 6 p.m. and 7 p.m."

Why: the office stopped typing the tab after Sat 12/26, so the 6 AM BY LEADER
page (second_round_report) stopped at the last finished day.

ONE PASS (the 4 PM update and the 5 / 6 / 7 PM checks are the same pass):
  1. ApplicantStream office 11580, today and the LOOKBACK days before it:
     Retention Details -> each day's second interviews (First, Last, Email,
     Phone, Done By 1st, Done By 2nd, Ad), who showed, who was offered, the
     day's BOBs and the day's new starts (training roster / showed); then that
     day's calendar: every second-interview row's follow-up, offer answer,
     outcome ("Brought on Board (Jan 04)", "Declined (...)") and its notes.
  2. The 'Daily Update' tab of the Vantura workbook: one row per person per
     second-round day (the office's own rule; a no-show who comes back on
     another day gets a second row).
       - not on the tab yet -> a new row, in the office's own words (below)
       - on the tab -> only outcome cells move: show, Offered, BOB Status,
         Orientation Date, Status, Campaign, Classroom Retention. A cell moves
         only when ApplicantStream now says something newer and not blank, and
         only FORWARD (no offer -> waiting -> declined -> BOB); a BOB is never
         taken off by this pass. Name, email, phone, Job Ad, 1st Round and 2nd
         round are never changed on a row that has them -- except the 2nd round
         of a row this pass itself wrote as a no-show that has since showed.
  3. Every change goes to the control workbook tab 'DU Fill Log (Vantura)';
     the calendar rows read go to 'DU Fill Calendar (Vantura)'.

The office's words (read off the rows it typed through 12/26):
  Status       Orientation Scheduled (BOB, start day ahead) / Showed to
               Classroom (showed to training) / Not Active
  Campaign     showed only: VERIZON when the calendar note sends them to
               Verizon / Nico (Carlos 12/30) or the 2nd-round person is on the
               Verizon board; else NDS. A no-show has none.
  2nd round    ApplicantStream's Done By 2nd as written (a no-show: the admin)
  Offered      Y / N; blank for a no-show
  BOB Status   BOB / LM / Letting us know / Declined / "Didn't offer them "
  Orientation  the start day, m/d/yyyy
  Classroom    Showed To CR / CR No Show (no-show marked once the day is over)

Today's second rounds count only once their time is 30 minutes past, so the
4 PM pass never writes a no-show for someone still to come.

    lucy rerun daily_update_vantura                              # plan only
    lucy rerun daily_update_vantura -- --through yesterday --write
    lucy rerun daily_update_vantura -- --write                   # the 4/5/6/7 PM pass

Writes nothing without --write. Never touches the formula columns (Day Zero
Date, Week Ending): every cell is located by its header (du_layout).
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

CENTRAL = ZoneInfo("America/Chicago")
OFFICE = "11580"
VANTURA = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"
TAB = "Daily Update"
CONTROL = "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw"
LOG_TAB = "DU Fill Log (Vantura)"
LOG_HEADER = ["When", "Run", "Row", "Name", "2nd round day", "Field", "Was", "Now", "Why"]
CAL_TAB = "DU Fill Calendar (Vantura)"
CAL_HEADER = ["Day", "First", "Last", "Phone", "Follow-up", "Offer", "Outcome", "Note sends to",
              "Selects", "Row text", "Tips", "Read at", "Done By", "App id", "Notes"]
LOOKBACK = 7
GRACE_MIN = 30                      # today's interviews count 30 minutes after their time

BOB, LM, LETTING, DECLINED, NO_OFFER = "BOB", "LM", "Letting us know", "Declined", "Didn't offer them "
ORIENT, CR_STATUS, NOT_ACTIVE = "Orientation Scheduled", "Showed to Classroom", "Not Active"
CR_SHOW, CR_NOSHOW = "Showed To CR", "CR No Show"
SHOWED, NO_SHOW = "Showed", "No Show"
VERIZON, NDS = "VERIZON", "NDS"
# Forward only: no offer -> waiting -> declined -> BOB.
_RANK = {"": 0, "didn't offer them": 1, "lm": 2, "letting us know": 2, "declined": 3, "bob": 4}


def log(msg: str) -> None:
    print("[du-vantura %s] %s" % (dt.datetime.now().strftime("%H:%M:%S"), msg), flush=True)


def _n(s) -> str:
    return " ".join(str(s or "").split()).strip()


def _low(s) -> str:
    return _n(s).lower()


def ph10(s) -> str:
    d = re.sub(r"\D", "", str(s or ""))
    return d[-10:] if len(d) >= 10 else ""


def rank(v) -> int:
    v = _low(v)
    return _RANK.get(v, 2 if v else 0)


def mdy(d: dt.date) -> str:
    return "%d/%d/%d" % (d.month, d.day, d.year)


def parse_day(s, near: Optional[dt.date] = None) -> Optional[dt.date]:
    """'12/29/2026', '12/29', 'Jan 04', 'Jan 4, 2027' -> a date. A date with no
    year takes the year that puts it no more than 30 days before `near`."""
    s = _n(s)
    m = re.match(r"^(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", s)
    mo = da = y = None
    if m:
        mo, da = int(m.group(1)), int(m.group(2))
        y = int(m.group(3)) if m.group(3) else None
    else:
        m = re.match(r"^([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:,?\s+(\d{4}))?", s)
        if not m:
            return None
        months = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
        if m.group(1).lower() not in months:
            return None
        mo, da = months.index(m.group(1).lower()) + 1, int(m.group(2))
        y = int(m.group(3)) if m.group(3) else None
    if y is not None:
        y = y + 2000 if y < 100 else y
        try:
            return dt.date(y, mo, da)
        except ValueError:
            return None
    near = near or dt.datetime.now(CENTRAL).date()
    for yy in (near.year, near.year + 1, near.year - 1):
        try:
            d = dt.date(yy, mo, da)
        except ValueError:
            continue
        if d >= near - dt.timedelta(days=30):
            return d
    return None


def clock(s) -> Optional[dt.time]:
    m = re.search(r"(\d{1,2}):(\d{2})\s*([AP]M)", str(s or ""), re.I)
    if not m:
        return None
    h = int(m.group(1)) % 12 + (12 if m.group(3).upper() == "PM" else 0)
    return dt.time(h, int(m.group(2)))


# ---------------------------------------------------------------- people ---

def person(first, last, email, phone) -> Dict:
    return {"first": _n(first), "last": _n(last), "name": _n("%s %s" % (_n(first), _n(last))),
            "email": _low(email), "phone": ph10(phone)}


def same(a: Dict, b: Dict) -> bool:
    if a.get("email") and a["email"] == b.get("email"):
        return True
    if a.get("phone") and a["phone"] == b.get("phone"):
        return True
    return bool(a.get("name")) and _low(a["name"]) == _low(b.get("name"))


def find(p: Dict, rows: List[Dict]) -> Optional[Dict]:
    for r in rows:
        if same(p, r):
            return r
    return None


# -------------------------------------------------------------- calendar ---

# One record per second-interview row on the day's calendar. Keyed on the
# Follow-Up dropdown, like raf_daily_update.read_calendar (probed 12/30 on
# 11580: the five-section calendar, 'Show Notes Column' on). `text` is the
# row with every <select> removed, so the Done By list of leader names never
# reads as a note; `tips` are titles / tooltips, where a note may sit hidden.
CAL_JS = r"""async (leaders) => {
  // The calendar's own ids, copied out of the page's world (window.cal is
  // invisible to this isolated script) through a body attribute.
  const s = document.createElement('script');
  s.textContent = `try { document.body.setAttribute('data-du-cal', JSON.stringify(
      {rqst: cal.rqst, userId: cal.userId, accId: cal.accId})); } catch (e) {}`;
  document.head.appendChild(s);
  let ids = {};
  try { ids = JSON.parse(document.body.getAttribute('data-du-cal') || '{}'); } catch (e) {}
  // A row's notes: the same read-only GET the note icon makes (estreamui.js
  // noteview, datasource.get = cc.cfc getNoteLogAjax). Asked only for rows
  // the named leaders did -- Carlos 12/30: he is the one who sends 2nd rounds
  // to Verizon, and the note says so.
  const notesFor = async (aid) => {
    if (!aid || !ids.rqst) return '';
    const q = new URLSearchParams({method: 'getNoteLogAjax', rqst: ids.rqst, userId: ids.userId || '',
      appsFK: aid, location: 'calendarMaster/notes', accountId: ids.accId || '', timezoneOffset: '0', userLocale: 'en'});
    try {
      const r = await fetch('/components/cc.cfc?' + q.toString(), {credentials: 'same-origin'});
      const j = await r.json();
      return (j.data || []).map(n => (n.notes || '').replace(/<[^>]+>/g, ' ').trim()).filter(Boolean).join(' || ');
    } catch (e) { return '!' + e; }
  };
  const clean = el => { const c = el.cloneNode(true);
    c.querySelectorAll('select,option,script,style').forEach(x => x.remove());
    return (c.textContent || '').replace(/\s+/g, ' ').trim(); };
  const pick = s => s && s.options[s.selectedIndex] ? s.options[s.selectedIndex].text.trim() : '';
  const out = [];
  document.querySelectorAll('select[id^="followUp_"],select[name^="followUp_"]').forEach(sel => {
    const tr = sel.closest('tr'); if (!tr) return;
    const cells = [...tr.children].map(td => (td.innerText || '').trim());
    const tips = [];
    tr.querySelectorAll('[title],[data-tooltip],[data-original-title],[data-content]').forEach(e => {
      for (const a of ['title', 'data-original-title', 'data-content']) {
        const v = e.getAttribute(a); if (v) tips.push(v.trim()); }
      const id = e.getAttribute('data-tooltip');
      if (id) { const t = document.getElementById(id); if (t) tips.push((t.textContent || '').trim()); }
    });
    const offer = tr.querySelector('select[name="sOfferPosition"]');
    const lead = tr.querySelector('select[id^="bobLeader_"]');
    const nw = tr.querySelector('.showNotesWin,[data-apps-id]');
    const aid = nw ? (nw.getAttribute('data-apps-id') || ((nw.className || '').match(/appsId_(\d+)/) || [])[1] || '') : '';
    out.push({first: cells[1] || '', last: cells[2] || '', phone: cells[3] || '',
              leader: pick(lead), aid: aid,
              follow: pick(sel), offer: pick(offer),
              sels: [...tr.querySelectorAll('select')].map(s => (s.name || s.id || '?') + '=' + pick(s)).join('; '),
              outcome: cells[cells.length - 1] || '',
              text: clean(tr).slice(0, 1500), tips: tips.join(' | ').slice(0, 1500)});
  });
  const want = (leaders || []).map(x => x.toLowerCase().replace(/[^a-z]/g, ''));
  const anyone = want.includes('');      // '*': every row with a leader picked (Carlos 12/31)
  const led = n => { const k = (n || '').toLowerCase().replace(/[^a-z]/g, '');
    return k && k !== 'none' && !k.includes('select'); };
  for (const r of out) {
    const k = (r.leader || '').toLowerCase().replace(/[^a-z]/g, '');
    r.note = ((anyone && led(r.leader)) || (k && want.includes(k))) ? await notesFor(r.aid) : '';
  }
  return out;
}"""
# Whose rows get their notes read. Carlos 12/30: his own ("going to VZ NICO").
# Carlos 12/31: "Always check the note ... on the ones that are going to Nico /
# Verizon. Yesterday Nico did some that are going to me / att" -- so every row
# that has a leader picked ("*"), whoever did the second round.
NOTE_LEADERS = ["*"]
ROSTERS_FOR_NOTES: Dict[str, List[str]] = {}     # set by main() before the harvest


GOING = re.compile(r"\bgoing\s+(?:to|2)\b([^|]*)", re.I)


def _noted(leader) -> bool:
    """Does this calendar row get its notes read (NOTE_LEADERS; "*" = any leader picked)?"""
    k = re.sub(r"[^a-z]", "", str(leader or "").lower())
    if not k or k == "none" or "select" in k:
        return False
    return "*" in NOTE_LEADERS or k in [re.sub(r"[^a-z]", "", x.lower()) for x in NOTE_LEADERS]


def _toks(s) -> List[str]:
    return [t for t in re.split(r"[^a-z]+", str(s or "").lower()) if t]


def note_team(note: str, rosters) -> Optional[str]:
    """Where Carlos's note sends the hire: "going to VZ NICO" / "going to nico" /
    "going to VZ WILL Bautista" -> Verizon; "going to NDS NICK SMEDRA" /
    "going to sebastian NDS" / "going to diego borres" -> AT&T (read off his
    notes 12/7-12/29). Only the "going to ..." part counts: the same note log
    carries the ad the person applied from ("Verizon Sales Representative,
    Fort Worth, TX"), which says nothing about where they go."""
    nick = {"nicholas": "nico", "nicolas": "nico", "william": "will", "nick": "nick"}
    for m in GOING.finditer(note or ""):
        t = _toks(m.group(1))
        if any(x in ("vz", "vzw", "verizon") for x in t):
            return "Verizon"
        # Carlos runs AT&T: Nico's "going to carlos" (12/31) is an AT&T hire
        if (any(x in ("nds", "att", "b2b", "carlos", "hidalgo") for x in t)
                or re.search(r"\bat\s*&\s*t\b", m.group(1), re.I)):
            return "AT&T"
        by_last = {team for team, names in (rosters or {}).items() for n in names
                   if len(_toks(n)) > 1 and _toks(n)[-1] in t}
        if len(by_last) == 1:
            return by_last.pop()
        by_first = {team for team, names in (rosters or {}).items() for n in names
                    if _toks(n) and nick.get(_toks(n)[0], _toks(n)[0]) in [nick.get(x, x) for x in t]}
        if len(by_first) == 1:
            return by_first.pop()
    return None


def note_verizon(c: Dict, rosters=None) -> bool:
    return note_team(c.get("note", ""), rosters) == "Verizon"


def cal_team(c: Optional[Dict], rosters=None) -> Optional[str]:
    """Where a calendar row's note sends the hire: "Verizon", "AT&T" or None."""
    return note_team((c or {}).get("note", ""), rosters) if c else None


def read_calendar(app, day: dt.date) -> List[Dict]:
    from automations.raf_daily_update.run import _goto_day, _settled
    try:
        app.open_calendar()
        if day != dt.datetime.now(CENTRAL).date() and not _goto_day(app, day):
            log("  !! calendar did not move to %s: that day's follow-ups and notes are not read" % day)
            return []
        _settled(app)
        rows = app.page.evaluate(CAL_JS, NOTE_LEADERS) or []
    except Exception as e:  # noqa: BLE001
        log("  !! calendar read failed for %s (%s: %s)" % (day, type(e).__name__, e))
        return []
    for r in rows:
        r.update(person(r["first"], r["last"], "", r["phone"]))
        r["team_note"] = note_team(r.get("note", ""), ROSTERS_FOR_NOTES)
        r["vz"] = r["team_note"] == "Verizon"
    asked = [r for r in rows if r.get("aid") and _noted(r.get("leader"))]
    log("  calendar %s: %d row(s); notes read for %d (%d with a note, %d errors); %d with a Verizon note, "
        "%d with an AT&T note"
        % (day, len(rows), len(asked), sum(1 for r in asked if r.get("note") and not r["note"].startswith("!")),
           sum(1 for r in asked if str(r.get("note", "")).startswith("!")), sum(r["vz"] for r in rows),
           sum(1 for r in rows if r.get("team_note") == "AT&T")))
    return rows


def cal_result(c: Optional[Dict], near: dt.date) -> Dict:
    """A calendar row -> {'outcome': BOB|DECLINED|'no'|LETTING|LM|'showed'|'noshow'|'',
    'start': date|None}."""
    if not c:
        return {"outcome": "", "start": None}
    out, follow, offer = _n(c.get("outcome")), _low(c.get("follow")), _low(c.get("offer"))
    m = re.search(r"(?:Brought on Board|In Training)\s*\(([^)]+)\)", out, re.I)
    if m:
        return {"outcome": BOB, "start": parse_day(m.group(1), near)}
    if follow == "bob - booked":
        return {"outcome": BOB, "start": None}
    if re.match(r"declined", out, re.I) or follow.startswith("declined"):
        return {"outcome": DECLINED, "start": None}
    if (re.match(r"disqualif", out, re.I) or offer == "no" or follow.startswith("rejected")
            or follow.startswith("delay disqualif")):     # 12/30: the leader's "not offered" follow-up
        return {"outcome": "no", "start": None}
    if follow.startswith("bob - waiting"):
        return {"outcome": LETTING, "start": None}
    if follow.startswith("bob - called"):      # "Left Message" / "No Answer" also chase no-shows
        return {"outcome": LM, "start": None}
    if re.match(r"reschedule 2nd", out, re.I):
        return {"outcome": "noshow", "start": None}
    if re.match(r"first day of sales", out, re.I):
        return {"outcome": "showed", "start": None}
    return {"outcome": "", "start": None}


# --------------------------------------------------------------- harvest ---

def harvest(days: List[dt.date], office: str = OFFICE) -> Tuple[Dict[dt.date, Dict], List[dt.date]]:
    """{day: {roster, showed, offered, bob, train, tshow, cal}} off ApplicantStream,
    and the days that would not open. Reads only."""
    from automations.applicant_tracker.applicantstream import session
    from automations.applicant_tracker.run import (
        L_2ND_ROSTER, L_2ND_SHOWED, L_OFFERED, L_BOB, L_TRAINING, L_TRAINING_SHOWED,
        N_2R_COLS, date_header_for)
    from automations.daily_update_fill.run import ensure_week, pick_sunday
    # Row labels differ by office and by year; the first one the page carries wins.
    wanted = {"roster": [L_2ND_ROSTER], "showed": [L_2ND_SHOWED], "offered": [L_OFFERED],
              "bob": [L_BOB, "Brought on Board"],
              # 11580 keeps an empty 'Total Training' row; its starts are here (12/30)
              "train": ["Total New Starts Scheduled", L_TRAINING],
              "tshow": ["New Starts Showed Up", L_TRAINING_SHOWED]}
    keys = tuple(wanted)
    cols = {"roster": N_2R_COLS, "bob": 8}
    labels_js = ("() => [...document.querySelectorAll('tr')].map(tr => { const f = tr.querySelector('td,th');"
                 " return f ? (f.innerText || '').replace(/\\s+/g, ' ').trim() : ''; }).filter(Boolean)")
    out: Dict[dt.date, Dict] = {}
    missing: List[dt.date] = []
    with session() as app:
        log("office %s: %s" % (office, app.select_office(office)))
        hrefs = {}
        for sun in sorted({pick_sunday(d) for d in days}):
            ok = False
            for _ in range(2):
                app.open_retention_details()
                if ensure_week(app, sun):
                    ok = True
                    break
            if not ok:
                missing += [d for d in days if pick_sunday(d) == sun]
                continue
            on_page = [x.lower() for x in (app.page.evaluate(labels_js) or [])]
            use = {}
            for k, cands in wanted.items():
                use[k] = next((c for c in cands if any(x.startswith(c.lower()) for x in on_page)), None)
            log("  week of %s, rows used: %s" % (sun, {k: v for k, v in use.items()}))
            for d in days:
                if pick_sunday(d) == sun:
                    h = date_header_for(d)
                    hrefs[d] = {k: (app.detail_href(use[k], h) if use[k] else None) for k in keys}
        for d in sorted(hrefs):
            day = {}
            for k in keys:
                href = hrefs[d][k]
                day[k] = [[str(x) for x in r] for r in app.scrape_at(href, cols.get(k, 4))] if href else []
            out[d] = day
            log("  %s: second interviews %d, showed %d, offered %d, BOB %d, new starts %d (showed %d)"
                % (d, len(day["roster"]), len(day["showed"]), len(day["offered"]), len(day["bob"]),
                   len(day["train"]), len(day["tshow"])))
        for d in sorted(out):
            out[d]["cal"] = read_calendar(app, d) if out[d]["roster"] else []
    return out, missing


# ------------------------------------------------------------ the sheet ---

def read_tab(ws) -> Tuple[Dict[str, int], List[Dict], int]:
    """(layout, rows, first empty row). Each row: its number, person, and the
    current text of every cell this pass may write."""
    from automations.recruiting_report.du_layout import resolve
    vals = ws.get_values("A1:AB8000")
    lay = resolve(vals[0])
    rows, last = [], 1
    for i, r in enumerate(vals[1:], start=2):
        r = list(r) + [""] * 30
        name = _n(r[lay["name"]])
        if not name:
            continue
        last = i
        rec = person(name.split(" ")[0], " ".join(name.split(" ")[1:]), r[lay["email"]], r[lay["phone"]])
        rec["name"] = name
        rec["row"] = i
        rec["date2"] = parse_day(r[lay["date2"]], dt.date(2026, 6, 1)) if _n(r[lay["date2"]]) else None
        for k in ("status", "campaign", "ad", "first", "second", "show", "offered", "bob", "orient", "cr"):
            rec[k] = _n(r[lay[k]])
        rec["orient_d"] = parse_day(rec["orient"], rec["date2"]) if rec["orient"] else None
        rows.append(rec)
    return lay, rows, last + 1


# --------------------------------------------------------------- the plan ---

def want_status(cur: str, bob: str, orient: Optional[dt.date], cr: str, today: dt.date) -> str:
    if cur in ("Active", "Admin"):
        return cur
    if cr == CR_SHOW:
        return CR_STATUS if cur in ("", NOT_ACTIVE, ORIENT) else cur
    if cr == CR_NOSHOW:
        return NOT_ACTIVE if cur in ("", ORIENT) else cur
    if bob == BOB and orient and orient >= today:
        return ORIENT if cur in ("", NOT_ACTIVE) else cur
    return cur or NOT_ACTIVE


def _is_carlos(who) -> bool:
    return "carloshidalgo" in re.sub(r"[^a-z]", "", str(who or "").lower())


def campaign_for(second_round: str, note, rosters) -> str:
    """`note`: where the calendar note sends them -- "Verizon" / "AT&T" / None
    (True / False still mean Verizon / no note)."""
    if note is True or note == "Verizon":
        return VERIZON
    if note == "AT&T":
        return NDS
    from automations.second_round_report import run as R
    team, _ = R.team_of(second_round, rosters) if second_round else (None, None)
    return VERIZON if team == "Verizon" else NDS


def interviews(data: Dict[dt.date, Dict], now: dt.datetime, rosters) -> List[Dict]:
    """Everyone ApplicantStream lists for a second interview on the harvested
    days, with what the Daily Update should say about them."""
    today = now.date()
    out: List[Dict] = []
    booked_on: List[Tuple[dt.date, Dict]] = []     # (interview day the BOB belongs to, person)
    asked = [(d, person(*(list(r) + ["", "", "", ""])[:4])) for d in data for r in data[d]["roster"]]
    for b, day in data.items():
        for r in day["bob"]:
            bp = person(*(list(r) + ["", "", "", ""])[:4])
            mine = [d for d, q in asked if d <= b and same(bp, q)]
            if mine:
                booked_on.append((max(mine), bp))
    for d in sorted(data):
        day = data[d]
        showed = [person(*(r + ["", "", "", ""])[:4]) for r in day["showed"]]
        offered = [person(*(r + ["", "", "", ""])[:4]) for r in day["offered"]]
        seen: List[Dict] = []
        for r in day["roster"]:            # First Last Email Phone Rating 1st 2nd Board When Ad
            r = list(r) + [""] * 10
            p = person(r[0], r[1], r[2], r[3])
            if not p["name"] or find(p, seen):
                continue
            seen.append(p)
            cal = find(p, day["cal"])
            res = cal_result(cal, d)
            did_show = bool(find(p, showed)) or res["outcome"] in (BOB, DECLINED, LETTING, LM, "showed")
            booked = any(bd == d and same(p, bp) for bd, bp in booked_on)
            if d == today and not did_show and not booked:
                t = clock(r[8])
                due = (now.hour >= 18 if t is None else
                       now >= dt.datetime.combine(today, t, CENTRAL) + dt.timedelta(minutes=GRACE_MIN))
                if not due:
                    continue               # still to come, or just now: the next check reads them
            # The office's way: a no-show's 2nd round is the admin who booked it,
            # and the ad without Indeed's e-mail subject in front (12/30).
            ad = re.sub(r"^\[Action required\]\s*New application for\s*", "", _n(r[9]), flags=re.I)
            p.update(day=d, first_round=_n(r[5]), second_round=_n(r[6]) or (_n(r[5]) if not did_show else ""), ad=ad,
                     vz=cal_team(cal, rosters) == "Verizon", team_note=cal_team(cal, rosters), start=res["start"],
                     raw_email=_n(r[2]), raw_phone=_n(r[3]))
            if not did_show and not booked:
                p.update(show=NO_SHOW, offered="", bob="", campaign="")
                out.append(p)
                continue
            outcome = BOB if booked else res["outcome"]
            was_offered = (bool(find(p, offered)) or outcome in (BOB, DECLINED, LETTING, LM)
                           or _low((cal or {}).get("offer")) == "yes")     # Carlos 12/30: "on the calendar"
            if outcome == "no":
                was_offered = False
            # Carlos 12/31: "Sometimes some applicants won't be called by 4:45 so
            # the bob status just leave those blank." No hire call on the calendar
            # yet (no BOB / Declined / Called / Waiting follow-up, no "no") ->
            # BOB Status blank, and Offered blank unless ApplicantStream already
            # lists the offer. A later pass fills them in (blank only moves up).
            called = outcome in (BOB, DECLINED, LETTING, LM, "no")
            bob = (BOB if outcome == BOB else DECLINED if outcome == DECLINED else
                   LETTING if outcome == LETTING else LM if outcome == LM else
                   NO_OFFER if outcome == "no" else "")
            p.update(show=SHOWED, offered="Y" if was_offered else ("N" if called else ""), bob=bob,
                     campaign=campaign_for(p["second_round"], p["team_note"], rosters))
            out.append(p)
    return out


def starts(data: Dict[dt.date, Dict], today: dt.date) -> List[Dict]:
    """New starts on the harvested days: person + start day + showed or not
    (None = today, not marked yet)."""
    out = []
    for d, day in data.items():
        if d > today:
            continue
        shown = [person(*(r + ["", "", "", ""])[:4]) for r in day["tshow"]]
        for r in day["train"]:
            p = person(*(list(r) + ["", "", "", ""])[:4])
            if not p["name"]:
                continue
            hit = bool(find(p, shown))
            p.update(start=d, showed=True if hit else (False if d < today else None))
            out.append(p)
    return out


def plan(data: Dict[dt.date, Dict], rows: List[Dict], first_empty: int, now: dt.datetime,
         rosters) -> Tuple[List[Dict], List[Dict]]:
    """(new rows, cell changes). A change: {row, name, day, field, was, now, why}."""
    today = now.date()
    new: List[Dict] = []
    changes: List[Dict] = []
    nxt = first_empty

    def change(rec, field, val, why):
        if _n(val) == _n(rec.get(field)):
            return
        changes.append({"row": rec["row"], "name": rec["name"], "day": rec.get("date2"), "field": field,
                        "was": rec.get(field, ""), "now": val, "why": why})
        rec[field] = val

    for p in interviews(data, now, rosters):
        rec = find(p, [r for r in rows if r["date2"] == p["day"]])
        if rec is None:
            rec = {"row": nxt, "name": p["name"], "email": p["email"], "phone": p["phone"], "date2": p["day"],
                   "status": "", "campaign": p["campaign"], "ad": p["ad"], "first": p["first_round"],
                   "second": p["second_round"], "show": p["show"], "offered": p["offered"], "bob": p["bob"],
                   "orient": mdy(p["start"]) if p["start"] and p["bob"] == BOB else "", "cr": "", "new": True,
                   "raw_email": p["raw_email"], "raw_phone": p["raw_phone"]}
            rec["orient_d"] = p["start"] if rec["orient"] else None
            rec["status"] = want_status("", rec["bob"], rec["orient_d"], "", today)
            nxt += 1
            rows.append(rec)
            new.append(rec)
            continue
        from automations.second_round_report import run as R
        on_board = lambda who: bool(who) and R.team_of(who, rosters)[0] is not None
        if rec["show"] == NO_SHOW and p["show"] == SHOWED:
            if not on_board(p["second_round"]):
                # 12/30: a 12/9 no-show marked showed in ApplicantStream with only the
                # admin as Done By -- the office's No Show stands until a leader is on it.
                log("  note: %s (row %d) is a no-show on the tab; ApplicantStream says showed but Done By %r "
                    "is not a leader -- left as No Show" % (rec["name"], rec["row"], p["second_round"]))
                continue
            change(rec, "show", SHOWED, "ApplicantStream marks them showed")
            if _low(rec["second"]) in ("", _low(rec["first"])) and p["second_round"]:
                change(rec, "second", p["second_round"], "showed: the 2nd round is the leader's now")
        elif (rec["show"] == SHOWED and p["show"] == SHOWED and on_board(p["second_round"])
              and not on_board(rec["second"])):
            change(rec, "second", p["second_round"], "the leader was set in ApplicantStream after the row went in")
        if rec["show"] != SHOWED:
            continue
        if p["show"] == SHOWED:
            if p["offered"] == "Y" and rec["offered"].upper() != "Y":
                change(rec, "offered", "Y", "offered in ApplicantStream")
            if not rec["offered"] and p["offered"]:
                change(rec, "offered", p["offered"], "blank before")
            if rank(p["bob"]) > rank(rec["bob"]):
                change(rec, "bob", p["bob"], "ApplicantStream follow-up / outcome")
            elif rank(p["bob"]) < rank(rec["bob"]) and _low(rec["bob"]) == "bob":
                log("  note: %s (row %d) is BOB on the tab, ApplicantStream now says %r -- left as BOB"
                    % (rec["name"], rec["row"], p["bob"]))
            if not rec["campaign"]:
                change(rec, "campaign", p["campaign"], "blank before")
            elif p.get("team_note") and rec["campaign"].upper() != p["campaign"]:
                # Carlos 12/30 (his own, to Verizon) and 12/31 (Nico's, to AT&T):
                # the note's "going to ..." decides the campaign.
                change(rec, "campaign", p["campaign"], "calendar note: going to %s" % p["team_note"])
            if p["vz"] and _is_carlos(p["second_round"]) and not _is_carlos(rec["second"]):
                # The office used to retype these under the Verizon leader. Carlos
                # 12/30: his Verizon 2nd rounds go on his own "(Verizon)" line.
                change(rec, "second", p["second_round"], "Carlos did it, note sends it to Verizon")
        if _low(rec["bob"]) == "bob" and p.get("start"):
            if rec["orient_d"] != p["start"]:
                change(rec, "orient", mdy(p["start"]), "start day on the calendar")
                rec["orient_d"] = p["start"]

    for s in starts(data, today):
        cands = [r for r in rows if same(s, r) and r["date2"] and r["date2"] <= s["start"]]
        if not cands:
            continue
        rec = max(cands, key=lambda r: r["date2"])
        if not rec.get("orient_d"):
            change(rec, "orient", mdy(s["start"]), "on the new-start list that day")
            rec["orient_d"] = s["start"]
        if rec["orient_d"] != s["start"]:
            continue                       # moved: its own start day decides
        if _low(rec["bob"]) != "bob" and rec["show"] == SHOWED:
            change(rec, "bob", BOB, "on the new-start list")
            if rec["offered"].upper() != "Y":
                change(rec, "offered", "Y", "on the new-start list")
        if not rec["cr"] and s["showed"] is not None:
            change(rec, "cr", CR_SHOW if s["showed"] else CR_NOSHOW,
                   "training %s" % ("showed" if s["showed"] else "no-show"))

    for rec in rows:                       # Status follows the outcome cells
        if rec.get("new"):
            rec["status"] = want_status("", rec["bob"], rec.get("orient_d"), rec["cr"], today)
            continue
        if any(c["row"] == rec["row"] for c in changes):
            st = want_status(rec["status"], rec["bob"] if _low(rec["bob"]) != "bob" else BOB,
                             rec.get("orient_d"), rec["cr"], today)
            change(rec, "status", st, "follows the outcome")
    return new, changes


# ------------------------------------------------------------- writing ---

def cell_updates(lay: Dict[str, int], new: List[Dict], changes: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    """(RAW updates, USER_ENTERED updates) -- one cell each, located by header."""
    from automations.recruiting_report.du_layout import col_letter
    raw, ue = [], []

    def put(row, key, val):
        if key not in lay or lay[key] is None:
            return
        (ue if key in ("date2", "orient") else raw).append(
            {"range": "'%s'!%s%d" % (TAB, col_letter(lay[key]), row), "values": [[val]]})

    for r in new:
        for key, val in (("status", r["status"]), ("campaign", r["campaign"]), ("name", r["name"]),
                         ("email", r["raw_email"]), ("phone", r["raw_phone"]), ("ad", r["ad"]),
                         ("date2", mdy(r["date2"])), ("first", r["first"]), ("second", r["second"]),
                         ("show", r["show"]), ("offered", r["offered"]), ("bob", r["bob"]),
                         ("orient", r["orient"]), ("cr", r["cr"])):
            if val:
                put(r["row"], key, val)
    for c in changes:
        put(c["row"], c["field"], c["now"])
    return raw, ue


def _tab(book, title: str, header: List[str]):
    try:
        return book.worksheet(title)
    except Exception:  # noqa: BLE001
        ws = book.add_worksheet(title=title, rows=200, cols=len(header))
        ws.update(values=[header], range_name="A1", value_input_option="RAW")
        return ws


def write_logs(new: List[Dict], changes: List[Dict], cal_rows: List[List[str]], run: str) -> None:
    from automations.recruiting_report.fill import open_by_key, _retry
    book = _retry(lambda: open_by_key(CONTROL))
    stamp = dt.datetime.now(CENTRAL).strftime("%Y-%m-%d %H:%M")
    lines = [[stamp, run, r["row"], r["name"], mdy(r["date2"]), "NEW ROW", "",
              "%s / %s / %s / %s" % (r["show"], r["offered"] or "-", r["bob"] or "-", r["campaign"] or "-"),
              r["second"]] for r in new]
    lines += [[stamp, run, c["row"], c["name"], mdy(c["day"]) if c["day"] else "", c["field"], c["was"],
               c["now"], c["why"]] for c in changes]
    if not lines:
        lines = [[stamp, run, "", "", "", "nothing to change", "", "", ""]]
    ws = _tab(book, LOG_TAB, LOG_HEADER)
    _retry(lambda: ws.append_rows(lines, value_input_option="RAW"))
    ws2 = _tab(book, CAL_TAB, CAL_HEADER)
    _retry(lambda: ws2.clear())
    _retry(lambda: ws2.update(values=[CAL_HEADER] + cal_rows, range_name="A1", value_input_option="RAW"))


def cal_dump(data: Dict[dt.date, Dict]) -> List[List[str]]:
    stamp = dt.datetime.now(CENTRAL).strftime("%Y-%m-%d %H:%M")
    return [[d.isoformat(), c["first"], c["last"], c["phone"], c["follow"], c["offer"], c["outcome"],
             c.get("team_note") or "", c.get("sels", ""), c.get("text", ""), c.get("tips", ""), stamp,
             c.get("leader", ""), c.get("aid", ""), c.get("note", "")[:1500]]
            for d in sorted(data) for c in data[d]["cal"]]


# ------------------------------------------------------------- notes peek ---
# READ-ONLY look at how the calendar keeps its notes (12/30: the Lucy Reports
# login's calendar has 'Show Notes Column' off, so no note text is on the
# page). Finds the script code around the notes words and, for the rows a
# leader did, every clickable element and its handler. Clicks nothing.
PEEK_JS = r"""async (leader) => {
  const words = ['showNotes', 'LeaderNotes', 'leaderNotes', 'Notes(', 'notes', 'Notes'];
  const out = {checked: null, cb: '', snippets: [], rows: [], srcs: []};
  const cb = document.getElementById('showNotes');
  if (cb) { out.checked = cb.checked; out.cb = (cb.parentElement || cb).outerHTML.slice(0, 800); }
  const grab = (where, t) => {
    for (const w of words) {
      let i = t.indexOf(w), k = 0;
      while (i >= 0 && k < 6) { out.snippets.push([where, w, t.slice(Math.max(0, i - 250), i + 450)]); k++; i = t.indexOf(w, i + 1); }
    }
  };
  const scripts = [...document.scripts];
  scripts.forEach((s, n) => { if (!s.src) grab('inline#' + n, s.textContent || ''); });
  for (const s of scripts) {
    if (!s.src || !s.src.startsWith(location.origin)) continue;
    out.srcs.push(s.src);
    try { const r = await fetch(s.src); grab(s.src.replace(location.origin, ''), await r.text()); } catch (e) {}
  }
  document.querySelectorAll('select[id^="bobLeader_"]').forEach(sel => {
    const o = sel.options[sel.selectedIndex];
    if (!o || o.text.trim().toUpperCase() !== leader) return;
    const tr = sel.closest('tr'); if (!tr) return;
    const clicks = [...tr.querySelectorAll('[onclick],a[href^="javascript"]')].map(e =>
      ((e.innerText || e.title || e.className || '').trim().slice(0, 60)) + ' => ' +
      (e.getAttribute('onclick') || e.getAttribute('href') || '').slice(0, 300));
    out.rows.push({id: sel.id, clicks: clicks.slice(0, 40), html: tr.outerHTML.length});
  });
  out.snippets = out.snippets.slice(0, 120);
  return out;
}"""


def peek_notes(day: dt.date, leader: str = "CARLOS HIDALGO") -> None:
    from automations.applicant_tracker.applicantstream import session
    from automations.raf_daily_update.run import _goto_day, _settled
    from automations.recruiting_report.fill import open_by_key, _retry
    with session() as app:
        log("office %s: %s" % (OFFICE, app.select_office(OFFICE)))
        app.open_calendar()
        if day != dt.datetime.now(CENTRAL).date() and not _goto_day(app, day):
            log("!! calendar did not move to %s" % day)
        _settled(app)
        got = app.page.evaluate(PEEK_JS, leader) or {}
    lines = [["checkbox", str(got.get("checked")), got.get("cb", "")[:1500]]]
    lines += [["script src", s, ""] for s in got.get("srcs", [])]
    lines += [["snippet " + a, b, c[:1500]] for a, b, c in got.get("snippets", [])]
    for r in got.get("rows", []):
        lines += [["row " + r["id"], str(r["html"]), c[:1500]] for c in r["clicks"]]
    book = _retry(lambda: open_by_key(CONTROL))
    ws = _tab(book, "DU Notes Peek", ["Kind", "A", "B"])
    _retry(lambda: ws.clear())
    _retry(lambda: ws.update(values=[["Kind", "A", "B"]] + lines, range_name="A1", value_input_option="RAW"))
    log("notes peek %s: %d snippet(s), %d %s row(s) -> 'DU Notes Peek'"
        % (day, len(got.get("snippets", [])), len(got.get("rows", [])), leader))


def through_day(arg: Optional[str], today: dt.date) -> dt.date:
    if not arg or arg == "today":
        return today
    if arg == "yesterday":
        return today - dt.timedelta(days=1)
    return dt.date.fromisoformat(arg)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--through", default="today", help="last day read: today (default), yesterday or YYYY-MM-DD")
    ap.add_argument("--lookback", type=int, default=LOOKBACK, help="days before --through to re-check (default 7)")
    ap.add_argument("--write", action="store_true", help="write the Daily Update (default: plan only)")
    ap.add_argument("--peek-notes", metavar="YYYY-MM-DD", help="read-only: how that day's calendar keeps its notes")
    a = ap.parse_args(argv)
    if a.peek_notes:
        peek_notes(dt.date.fromisoformat(a.peek_notes))
        return 0

    now = dt.datetime.now(CENTRAL)
    through = through_day(a.through, now.date())
    days = [through - dt.timedelta(days=i) for i in range(a.lookback, -1, -1)]
    run = "%s %s..%s%s" % (now.strftime("%H:%M"), days[0], through, "" if a.write else " (plan)")
    log("=== Daily Update (Vantura) | %s .. %s | %s ===" % (days[0], through, "WRITE" if a.write else "PLAN ONLY"))

    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.second_round_report import run as R
    sh = _retry(lambda: open_by_key(VANTURA))
    rosters = R.read_rosters(sh)
    ROSTERS_FOR_NOTES.update(rosters)
    data, missing = harvest(days)
    if missing:
        log("!! INCOMPLETE: %s would not open in Retention Details; nothing about those days changes this run"
            % ", ".join(str(d) for d in missing))

    ws = sh.worksheet(TAB)
    lay, rows, first_empty = read_tab(ws)
    new, changes = plan(data, rows, first_empty, now, rosters)
    by_field: Dict[str, int] = {}
    for c in changes:
        by_field[c["field"]] = by_field.get(c["field"], 0) + 1
    log("new rows %d (%s) | changed cells %d %s"
        % (len(new), ", ".join("%s %d" % (d, sum(1 for r in new if r["date2"] == d))
                               for d in sorted({r["date2"] for r in new})) or "none",
           len(changes), by_field or ""))
    vz = [r for r in new if r["campaign"] == VERIZON and R.is_carlos(r["second"])]
    if vz:
        log("Carlos's second rounds going to Verizon (calendar note): %d" % len(vz))
    to_att = [c for c in changes if c["field"] == "campaign" and c["now"] == NDS and "note" in c["why"]]
    if to_att:
        log("rows moved to NDS by a calendar note (another leader's 2nd round going to AT&T): %s"
            % ", ".join("row %d" % c["row"] for c in to_att))
    raw, ue = cell_updates(lay, new, changes)
    if a.write and (raw or ue):
        if raw:
            _retry(lambda: sh.values_batch_update(body={"valueInputOption": "RAW", "data": raw}))
        if ue:
            _retry(lambda: sh.values_batch_update(body={"valueInputOption": "USER_ENTERED", "data": ue}))
        log("wrote %d cell(s) on '%s'" % (len(raw) + len(ue), TAB))
    try:
        write_logs(new, changes, cal_dump(data), run)
    except Exception as e:  # noqa: BLE001 -- the log tab is for reading later; the sheet is written
        log("!! could not write the log tabs (%s: %s)" % (type(e).__name__, e))
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
