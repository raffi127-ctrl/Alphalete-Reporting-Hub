"""Put a list of people on Nicolas's ApplicantStream calendar: second round
showed, then brought on board with their start date (Carlos 2026-12-06).

Carlos, after the dummy walk (calendar_walk.py) went the whole way with
nothing sent: "using the daily update and cross-referencing with Applicant
Stream, go ahead and manually put in all of the people that are scheduled to
start for Verizon tomorrow, put them into the calendar. If you can't backdate
the second round, that's fine. Just put the second round as today, and just
make sure the start date is correct."

The people come from the control sheet's "AS Calendar Adds" tab, which the
mini fills from the Daily Update (never from the repo: it is public). One row
a person: Key, First, Last, Phone, Email, Job Board, Start Date (YYYY-MM-DD),
Start Time ("8:00 AM"), then Status / Step / Detail / Updated, written here.

    lucy rerun second_round_report --calendar-add --add-limit 1     # one person, then look
    lucy rerun second_round_report --calendar-add                   # everyone still open

For each open row, in office 23536 only (the walk's ALLOWED_OFFICES):
  1 enter   Enter Apps Manually, "Send To Calendar?" = a FIRST interview today
  2 show1   first-interview row: Show Up = Yes
  3 sched2  "Schedule 2nd" for today (the site takes today or later only)
  4 show2   second-interview row: Show Up = Yes
  5 bob     "Bring on Board": 3rd Interview + On Board ticked, the start date
            and time, "No Campaigns"
A row that already shows a later stage is picked up from there, so a run that
died half way can simply be run again.

NOTHING MAY REACH THE APPLICANT. Before anyone is touched the run reads the
office's SMS and email template pages and stops unless every type is empty
(12/6: 37 SMS types "None Created", 36 email types "Found : 0", no SMS line at
all). During a person it stops, leaving that person where they are, if:
  * the entry form's Send Email / Send SMS box is ticked,
  * a box asks whether to send a message,
  * a schedule or bring-on-board box offers an email to send,
  * any Road Map campaign is ticked (ticking one "sends a welcome email"),
  * a save does not come back the way the dummy's did.
The first person that stops ends the run: the rest stay open, untouched.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Dict, List, Optional, Tuple

from automations.second_round_report import calendar_walk as W
from automations.second_round_report.calendar_probe import Sink

TAB = "AS Calendar Adds"
LOG_TAB = "AS Calendar Add Log"
#: run_doneby's own log: on the add log's tab it wiped the add run's rows (12/11, 12/12)
DONEBY_LOG_TAB = "AS Done By Log"
HEADER = ["Key", "First", "Last", "Phone", "Email", "Job Board", "Start Date", "Start Time",
          "Status", "Step", "Detail", "Updated"]
#: the tab's columns past the status block: M / N are the Done By pair, O the day the
#: person's rows sit on Nicolas's calendar (blank = 2026-12-06, the first batch)
EXTRA = ["Done By", "Done By Status", "Calendar Day"]
DAY_HEADER = "Calendar Day"
LEGACY_DAY = "2026-12-06"
OFFICE = "23536"
STEPS = ["enter", "show1", "sched2", "show2", "bob"]
#: what the second-interview row's hire link reads. 12/6, three-section calendar: "Bring on Board".
#: Since the office got Carlos's five sections (12/6 evening) it reads "First Day of Sales", opens
#: the same box retitled "First Day of Training", and the hire lands on the First Day of Training
#: list (the dummy, 12/11).
BOB_LINKS = ("Bring on Board", "First Day of Sales")
#: what the row's action cell reads once the person is hired, in either layout
DONE_MARKS = ("Brought on Board (", "In Training (")
#: a save that would send something; calendar_starts and this module abort such a POST in the browser
SEND_FLAG = re.compile(r"send_?(?:sms|email|text|txt)\w*=(?:true|1|yes|on)\b", re.I)


def sends(post: str) -> bool:
    return bool(SEND_FLAG.search(post or ""))


def quiet(post: str) -> Optional[str]:
    """The one save that may go out with its send flag turned OFF instead of being blocked:
    the five-section calendar's Schedule 2nd (`schedule2ndAJAX`) always posts sendSMS=1, even
    with no text picked (smsId=0) and no email (emailId=0). Blocking it is why the 12/11 and
    12/12 passes never got anyone to a second round (12/14 add log: "BLOCKED ... sendSMS=1").
    Returns the post with sendSMS=0, or None when it is any other save (those stay blocked)."""
    post = post or ""
    if "method=schedule2ndAJAX" not in post:
        return None
    if not re.search(r"(?:^|&)smsId=0(?:&|$)", post) or not re.search(r"(?:^|&)emailId=0(?:&|$)", post):
        return None
    out = re.sub(r"(?:^|(?<=&))sendSMS=1(?=&|$)", "sendSMS=0", post)
    return None if sends(out) else out


def sched2_day(post: str) -> Optional[str]:
    """The day a Schedule 2nd save books (its interviewDate, as mm-dd-yyyy), else None."""
    from urllib.parse import unquote_plus
    if "method=schedule2ndAJAX" not in (post or ""):
        return None
    m = re.search(r"(?:^|&)interviewDate=([^&]*)", post)
    return unquote_plus(m.group(1)).replace("/", "-") if m else ""


def hired(action: str) -> bool:
    return any(m in (action or "") for m in DONE_MARKS)
#: half-hour slots the entry form offers for a first interview; person n takes slot n,
#: and the second interview the slot after it
SLOTS = ["%d:%02d %s" % ((h - 1) % 12 + 1, m, "AM" if h < 12 else "PM")
         for h in range(7, 20) for m in (0, 30)]
BASE = "https://applicantstream.com/index.cfm"


def slot_minutes(s: str) -> int:
    """'2:30 PM' -> minutes after midnight (870)."""
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*([AP])M\s*$", s or "", re.I)
    if not m:
        raise ValueError("not a time slot: %r" % s)
    return (int(m.group(1)) % 12 + (12 if m.group(3).upper() == "P" else 0)) * 60 + int(m.group(2))


def pick_slot(offered: List[str], want: str, now_min: int, rownum: int) -> str:
    """The second-interview time to click. The row's own slot while it is still at least
    15 minutes ahead of the clock; else one of the offered slots still ahead (spread by row,
    so a batch does not pile onto one time); else the row's own slot as before.
    12/11 and 12/12 the 8 PM pass clicked a slot hours in the past and the person never
    reached the second-interview calendar."""
    ok = []
    for o in offered:
        try:
            ok.append((slot_minutes(o), o))
        except ValueError:
            continue
    ahead = [o for m, o in ok if m >= now_min + 15]
    if want in ahead or not ahead:
        return want
    return ahead[rownum % len(ahead)]

#: the stage a person is at, read off today's calendar. Rows are matched on first name,
#: last name AND the last ten digits of the phone, inside one calendar only.
_STAGE_JS = r"""(p) => {
  const norm = s => (s || '').replace(/\s+/g, ' ').trim().toLowerCase();
  const digits = s => (s || '').replace(/\D/g, '').slice(-10);
  document.querySelectorAll('[data-add-row]').forEach(e => e.removeAttribute('data-add-row'));
  const find = (rootSel, mark) => {
    const root = document.querySelector(rootSel);
    if (!root) return {n: 0};
    const rows = [...root.querySelectorAll('tr')].filter(tr => {
      const c = [...tr.children].map(td => td.innerText || '');
      return c.length > 4 && norm(c[1]) === norm(p.first) && norm(c[2]) === norm(p.last) &&
             digits(c[3]) === p.phone && !tr.querySelector('tr');
    });
    if (rows.length !== 1) return {n: rows.length};
    const tr = rows[0];
    tr.setAttribute('data-add-row', mark);
    const radio = tr.querySelector('input.saveShowUp');
    const yes = tr.querySelector("input.saveShowUp[value='1']");
    return {n: 1, ivId: radio ? (radio.getAttribute('name') || '').replace(/\D/g, '') : '',
            showed: !!(yes && yes.checked), hasRadio: !!radio,
            links: [...tr.querySelectorAll('a')].filter(a => a.offsetWidth || a.offsetHeight)   // a row carries hidden links for every stage
                     .map(a => (a.innerText || '').replace(/\s+/g, ' ').trim()).filter(Boolean).join(' | ').slice(0, 300),
            action: (tr.lastElementChild ? tr.lastElementChild.innerText : '').replace(/\s+/g, ' ').trim().slice(0, 200)};
  };
  return {first: find('#calendar_1', '1'), second: find('#calendar_2', '2')};
}"""

#: campaign boxes ticked in the open box: every Road Map checkbox but "No Campaigns" (value 0)
_CAMPAIGNS_JS = r"""() => [...document.querySelectorAll(
    ".ui-dialog input[type=checkbox][id^='cbrm']:checked, .ui-dialog .roadmap_items:checked, .ui-dialog .roadmap_programs:checked")]
  .filter(e => (e.offsetWidth || e.offsetHeight) && String(e.value) !== '0').length"""

_DIALOG_JS = r"""() => [...document.querySelectorAll('.ui-dialog')].filter(d => d.offsetWidth || d.offsetHeight)
  .map(d => (d.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 1500))"""


class AddStop(Exception):
    """This person cannot go further as asked; the run ends here."""


class NoLeader(AddStop):
    """The Done By list has no such name: nothing was touched, the next row may go on."""


class AlreadyThere(AddStop):
    """The entry form refused: the office already has someone with this email or phone (12/14:
    the start-morning copy into 23536 got there first). Nothing was created; the next row may go on.
    `page_map` holds what the refusal page offers (links, buttons), to find the next step."""
    def __init__(self, msg: str, page_map: str = ""):
        super().__init__(msg)
        self.page_map = page_map


_DUPE_JS = r"""() => {
  const t = s => (s || '').replace(/\s+/g, ' ').trim();
  const out = [];
  document.querySelectorAll('a, button, input[type=button], input[type=submit], input[type=radio], input[type=checkbox]').forEach(e => {
    if (!(e.offsetWidth || e.offsetHeight)) return;
    const box = e.closest('table, form, div');
    if (!box || !/same email address or phone number/i.test(box.innerText || '') ) return;
    out.push([e.tagName, e.type || '', t(e.innerText || e.value || e.title).slice(0, 60),
              (e.getAttribute('href') || '').replace(/rqst=[^&]+/, 'rqst=T').slice(0, 160),
              t(e.getAttribute('onclick')).slice(0, 200), e.id || e.name || e.className || ''].join(' ~ '));
  });
  return out.slice(0, 40).join(' || ');
}"""


def clean_people(rows: List[List[str]]) -> List[Dict[str, str]]:
    """Tab rows -> people, each with the row number it sits on. A row missing
    what the form needs is marked rather than guessed at."""
    out = []
    for n, r in enumerate(rows, start=2):
        full = [str(x).strip() for x in (list(r) + [""] * (len(HEADER) + len(EXTRA)))[:len(HEADER) + len(EXTRA)]]
        r = full[:len(HEADER)]
        p = dict(zip([h.lower().replace(" ", "_") for h in HEADER], r))
        p["leader"], p["leader_status"], p["calendar_day"] = full[len(HEADER):]
        p["rownum"] = n
        p["phone"] = re.sub(r"\D", "", p["phone"])[-10:]
        if not any(r[:8]):
            continue
        out.append(p)
    return out


def problem(p: Dict[str, str], today: dt.date) -> Optional[str]:
    """Why this row cannot be entered, or None."""
    if not p["first"] or not p["last"]:
        return "no first or last name"
    if len(p["phone"]) != 10:
        return "phone is not ten digits"
    if not p["start_date"] and not p["start_time"]:
        return None if p["job_board"] else "no job board"      # second round only: no start date yet
    try:
        d = dt.date.fromisoformat(p["start_date"])
    except ValueError:
        return "start date is not YYYY-MM-DD"
    if d < today:
        return "start date %s is before today (the site takes today or later)" % d
    if (d - today).days > 21:
        return "start date %s is more than three weeks out" % d
    if not re.match(r"^\d{1,2}:\d{2} [AP]M$", p["start_time"]):
        return "start time is not like 8:00 AM"
    if not p["job_board"]:
        return "no job board"
    return None


def templates_empty(sms_text: str, email_text: str) -> Tuple[bool, str]:
    """The office must have NO text or email template of any type.
    SMS page: every type reads "None Created" + "Nothing is sent for this type".
    Email page: every type reads "Found : 0"."""
    types = sms_text.count("SENDS BY DEFAULT")
    none = sms_text.count("None Created")
    quiet = sms_text.count("Nothing is sent for this type")
    found = re.findall(r"Found\s*:\s*(\d+)", email_text)
    if types < 20 or len(found) < 20:
        return False, "could not read the template pages (sms types %d, email types %d)" % (types, len(found))
    if none != types or quiet != types:
        return False, "an SMS template exists (%d types, %d empty, %d silent)" % (types, none, quiet)
    if any(f != "0" for f in found):
        return False, "an email template exists (%s)" % ", ".join(f for f in found if f != "0")
    return True, "%d sms types and %d email types, all empty" % (types, len(found))


def next_step(stage: Dict) -> str:
    """Where a person stands on today's calendar -> the step to do next
    ('done' when brought on board)."""
    f, s = stage.get("first") or {}, stage.get("second") or {}
    if s.get("n") == 1:
        act = s.get("action") or ""
        if hired(act):
            return "done"
        return "bob" if s.get("showed") and any(w in (s.get("links") or "") for w in BOB_LINKS) else "show2"
    if f.get("n") == 1:
        return "sched2" if f.get("showed") else "show1"
    return "enter"


def _office(page) -> str:
    return W._office_on_page(page)


def _wait(page, fn, what: str, timeout_ms: int = 15000):
    """Poll `fn` until it returns something true; AddStop when it never does."""
    end = dt.datetime.now() + dt.timedelta(milliseconds=timeout_ms)
    last = None
    while dt.datetime.now() < end:
        try:
            last = fn()
        except Exception:  # noqa: BLE001 -- the page is mid-reload
            last = None
        if last:
            return last
        page.wait_for_timeout(500)
    raise AddStop("timed out waiting for %s" % what)


def _stage(page, p) -> Dict:
    return page.evaluate(_STAGE_JS, {"first": p["first"], "last": p["last"], "phone": p["phone"]})


def _open_calendar(page, token: str, day: Optional[dt.date] = None) -> None:
    """Today's calendar, or `day`'s (the calendar's own cd=MM-DD-YYYY)."""
    page.goto("%s?rqst=%s&p=102%s" % (BASE, token, "&cd=%s" % day.strftime("%m-%d-%Y") if day else ""),
              wait_until="domcontentloaded")
    # LOADED = each calendar holds its table or its "No ... found" box. Text alone is not enough:
    # 12/6, person 12 of 14 was read while the first calendar still showed its placeholder, looked
    # absent, and only the never-enter-twice guard kept them from being entered again.
    _wait(page, lambda: page.evaluate("() => ['#calendar_1', '#calendar_2'].every(s => { const e = document.querySelector(s); "
                                      "return e && !!e.querySelector('table, .errorBox'); })"),
          "today's calendar", 30000)
    page.wait_for_timeout(1500)


def _dialogs(page) -> List[str]:
    return page.evaluate(_DIALOG_JS) or []


def _no_send_prompt(page) -> None:
    for d in _dialogs(page):
        if re.search(r"Messaging Confirmation|Do you want to send", d, re.I):
            raise AddStop("the site asked whether to send a message: %s" % d[:200])


def _one_visible(page, css: str, what: str):
    return W._one(page, css, what)


def do_enter(page, token: str, p: Dict, slot: str, today_mdY: str) -> str:
    page.goto("%s?rqst=%s&p=601" % (BASE, token), wait_until="domcontentloaded")
    page.wait_for_timeout(1500)
    if _office(page) != OFFICE:
        raise AddStop("the entry page is not office %s" % OFFICE)
    box = page.locator("#directCalendar")
    if not box.is_checked():
        box.check()                       # reloads the form with the date and time fields
        W._settle(page, 1500)
    _wait(page, lambda: page.locator("select[name=interveiewTime]").is_visible(), "the interview time list")
    page.locator("#jb").select_option(label=p["job_board"])
    page.wait_for_timeout(400)
    page.locator("[name=fname]").fill(p["first"])
    page.locator("[name=lname]").fill(p["last"])
    page.locator("#txtPhone").fill(p["phone"])
    if p["email"]:
        page.locator("#email").fill(p["email"])
    else:
        page.locator("#noEmail").check()
    for css in ("#cbSendEmail", "#cbSendSMS"):
        loc = page.locator(css)
        if loc.count() and loc.is_checked():
            raise AddStop("%s is ticked on the entry form" % css)
    day = page.locator("#dateInterview").input_value()
    if day != today_mdY:
        raise AddStop("the interview date on the form is %s, not today %s" % (day, today_mdY))
    page.locator("select[name=interveiewTime]").select_option(label=slot)
    page.locator("#submit_ToCalendar").click(no_wait_after=True)
    W._settle(page, 2500)
    body = page.evaluate("() => document.body ? document.body.innerText : ''") or ""
    if "{SUCCESS}" not in body and re.search(r"same email address or phone number", body, re.I):
        raise AlreadyThere("already in office %s (same email or phone): nothing entered" % OFFICE,
                           page.evaluate(_DUPE_JS) or "")
    if "{SUCCESS}" not in body:
        at = body.find("Office ID:")
        raise AddStop("the entry did not come back with SUCCESS: %s" % re.sub(r"\s+", " ", body[at:at + 600] if at >= 0 else body[:600])[:420])
    return "entered, first interview today %s" % slot


def do_show(page, p: Dict, which: str) -> str:
    """Show Up = Yes on the person's row in the first ('1') or second ('2') calendar."""
    st = _stage(page, p)
    row = st["first"] if which == "1" else st["second"]
    if row.get("n") != 1:
        raise AddStop("%s row(s) for this person in calendar %s" % (row.get("n"), which))
    radio = _one_visible(page, "[data-add-row='%s'] input.saveShowUp[value='1']" % which, "show up")
    radio.click(no_wait_after=True)
    page.wait_for_timeout(1500)
    _no_send_prompt(page)
    want = ("Schedule 2nd",) if which == "1" else BOB_LINKS

    def ready():
        _no_send_prompt(page)
        s = _stage(page, p)
        r = s["first"] if which == "1" else s["second"]
        return r.get("n") == 1 and r.get("showed") and any(w in (r.get("links") or "") for w in want)
    _wait(page, ready, "the row to offer '%s'" % " / ".join(want))
    return "showed up (calendar %s)" % which


_SLOTS_JS = r"""() => [...document.querySelectorAll('.ui-dialog')].filter(d => d.offsetWidth || d.offsetHeight)
  .flatMap(d => [...d.querySelectorAll('.timeslot-button[data-ts]')])
  .filter(b => (b.offsetWidth || b.offsetHeight) && !b.disabled && !/disabled|unavail|full|past/i.test(b.className || ''))
  .map(b => b.getAttribute('data-ts'))"""


def do_sched2(page, p: Dict, slot: str, token: Optional[str] = None, from_day: Optional[dt.date] = None,
              today: Optional[dt.date] = None) -> str:
    st = _stage(page, p)
    if st["first"].get("n") != 1:
        raise AddStop("%s first-interview row(s) for this person" % st["first"].get("n"))
    _one_visible(page, "[data-add-row='1'] a.showReschedWin", "Schedule 2nd link").click(no_wait_after=True)
    dlg = _wait(page, lambda: [d for d in _dialogs(page) if d.startswith("Schedule Second Interview") and "7:00 AM" in d],
                "the Schedule Second Interview box")[0]
    name = "%s %s" % (p["first"], p["last"])
    if name.lower() not in dlg.lower():
        raise AddStop("the Schedule 2nd box is not for %s" % name)
    if "No Emails Found" not in dlg:
        raise AddStop("the Schedule 2nd box offers an email to send: %s" % dlg[-260:])
    if page.locator(".ui-dialog:visible #schSmsToSend").count():
        raise AddStop("the Schedule 2nd box offers a text to send")
    if from_day is not None:
        # opened off an older day, the box shows that day ("Time: Not Allowed"): step it to today
        if today is None or (today - from_day).days < 1 or (today - from_day).days > 14:
            raise AddStop("cannot step the Schedule 2nd box from %s to today %s" % (from_day, today))
        for _ in range((today - from_day).days):
            _one_visible(page, ".ui-dialog:visible .nav-button[data-nav-id='1']", "next day arrow").click()
            page.wait_for_timeout(1300)
        shown = page.locator(".ui-dialog:visible input.timeslot-datepicker").input_value()
        m = re.match(r"^\s*(\d{1,2})[/-](\d{1,2})[/-](\d{4})\s*$", shown or "")
        if not m or dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2))) != today:
            raise AddStop("the Schedule 2nd box reads %r, wanted today %s" % (shown, today))
        _wait(page, lambda: len(page.evaluate(_SLOTS_JS) or []) > 5, "today's second-interview times")
    offered = page.evaluate(_SLOTS_JS) or []
    now = dt.datetime.now()
    slot = pick_slot(offered, slot, now.hour * 60 + now.minute, p.get("rownum") or 0)
    _one_visible(page, ".ui-dialog:visible .timeslot-button[data-ts='%s']" % slot, "second interview time").click()
    page.wait_for_timeout(600)
    _one_visible(page, ".ui-dialog:visible button:has-text('Schedule 2nd')", "Schedule 2nd button").click(no_wait_after=True)
    page.wait_for_timeout(2500)
    _no_send_prompt(page)
    after = _dialogs(page)
    try:
        if from_day is not None:          # the open page is the older day: the second round is on today's
            raise AddStop("read today's calendar")
        _wait(page, lambda: _stage(page, p)["second"].get("n") == 1, "the person on the second-interview calendar", 10000)
        return "second interview today %s" % slot
    except AddStop:
        if not token:
            raise
    # the five-section calendar may not redraw its second-interview list: read today's afresh
    _open_calendar(page, token)
    if _stage(page, p)["second"].get("n") == 1:
        return "second interview today %s (found after a reload)" % slot
    raise AddStop("not on today's second-interview calendar after 'Schedule 2nd' at %s (%d slot(s) offered; open boxes after the click: %s)"
                  % (slot, len(offered), " || ".join(a[-300:] for a in after)[:600] or "none"))


def picker_day(text: str) -> Optional[dt.date]:
    """The day a time-slot box's date field reads ("12/18/2026" or "12-18-2026")."""
    m = re.match(r"^\s*(\d{1,2})[/-](\d{1,2})[/-](\d{4})\s*$", text or "")
    return dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2))) if m else None


def bob_steps(start: dt.date, shown: Optional[dt.date], today: dt.date) -> int:
    """Next-day clicks from the day the Bring on Board box opened on to the start
    day. The box opens on the calendar day it was opened from: a second round
    from an older day hired now (12/25: Friday 12/18, "Time: Not Allowed", no
    start times) has to be stepped from THAT day, not from today."""
    frm = shown or today
    n = (start - frm).days
    if start < today or n < 0 or n > 60:
        raise AddStop("cannot step the start date from %s to %s (today %s)" % (frm, start, today))
    return n


def do_bob(page, p: Dict, today: dt.date) -> str:
    st = _stage(page, p)
    if st["second"].get("n") != 1:
        raise AddStop("%s second-interview row(s) for this person" % st["second"].get("n"))
    notes = []
    # Offer Position = Yes first, as Carlos's office records a hire ("Offered Job From Second Round");
    # the five-section calendar shows the box on the second-interview row (12/11: one post,
    # update_offerPosition ... offerTypeId=1, nothing sent)
    offer = page.locator("[data-add-row='2'] select.offerPosition")
    if offer.count() == 1 and offer.input_value() != "1":
        offer.select_option(value="1")
        _wait(page, lambda: page.locator("[data-add-row='2'] select.offerPosition").input_value() == "1", "Offer Position to read Yes")
        page.wait_for_timeout(1500)
        _no_send_prompt(page)
        notes.append("offer position yes")
    link = page.locator("[data-add-row='2'] a.showBOBWin")
    if link.count():
        _one_visible(page, "[data-add-row='2'] a.showBOBWin", "the hire link").click(no_wait_after=True)
    else:
        _one_visible(page, "[data-add-row='2'] a:has-text('Bring on Board')", "Bring on Board link").click(no_wait_after=True)
    dlg = _wait(page, lambda: [d for d in _dialogs(page) if "Bring on Board" in d and "On Board?" in d],
                "the Bring on Board box")[0]
    name = "%s %s" % (p["first"], p["last"])
    if name.lower() not in dlg.lower():
        raise AddStop("the Bring on Board box is not for %s" % name)
    if "No Email to Send" not in dlg:
        raise AddStop("the Bring on Board box offers an email to send: %s" % dlg[-260:])
    page.locator("#interview3rdCompleted").check()
    page.locator("#broughtOnBoard").check()
    pick = ".ui-dialog:visible #s4_timeslot input.timeslot-datepicker"
    _wait(page, lambda: page.locator(pick).count() == 1, "the start date and time picker")
    # no campaign, ever: ticking one enrolls the person and "sends a welcome email"
    if page.evaluate(_CAMPAIGNS_JS):
        raise AddStop("a Road Map campaign is ticked in the Bring on Board box")
    start = dt.date.fromisoformat(p["start_date"])
    for _ in range(bob_steps(start, picker_day(page.locator(pick).input_value()), today)):
        _one_visible(page, ".ui-dialog:visible #s4_timeslot .nav-button[data-nav-id='1']", "next day arrow").click()
        page.wait_for_timeout(1300)
    _wait(page, lambda: page.locator(".ui-dialog:visible #s4_timeslot .timeslot-button").count() > 5,
          "the start times on %s" % start)
    shown = page.locator(pick).input_value()
    if picker_day(shown) != start:
        raise AddStop("the start date in the box reads %r, wanted %s" % (shown, start))
    _one_visible(page, ".ui-dialog:visible #s4_timeslot .timeslot-button[data-ts='%s']" % p["start_time"], "start time").click()
    page.wait_for_timeout(600)
    if page.evaluate(_CAMPAIGNS_JS):
        raise AddStop("a Road Map campaign got ticked")
    _one_visible(page, ".ui-dialog:visible button:has-text('Bring on Board'), .ui-dialog:visible button:has-text('First Day of Training')",
                 "Bring on Board button").click(no_wait_after=True)
    page.wait_for_timeout(1500)
    for d in _dialogs(page):
        if "Error:" in d:
            raise AddStop("the Bring on Board box refused: %s" % d[d.find("Error:"):][:200])
    _wait(page, lambda: hired(_stage(page, p)["second"].get("action")), "the row to read Brought on Board / In Training")
    return "; ".join(notes + ["brought on board, start %s %s: %s" % (start, p["start_time"], _stage(page, p)["second"].get("action"))])


_DONEBY_JS = r"""(which) => {
  const tr = document.querySelector("[data-add-row='" + which + "']");
  if (!tr) return null;
  const sel = tr.querySelector('select.done-by');
  if (!sel) return {has: false};
  return {has: true, id: sel.id, value: sel.value,
          current: (sel.options[sel.selectedIndex] ? sel.options[sel.selectedIndex].text : '').replace(/\s+/g, ' ').trim(),
          options: [...sel.options].map(o => ({v: o.value, t: (o.text || '').replace(/\s+/g, ' ').trim()}))};
}"""


def pick_leader(options: List[Dict[str, str]], want: str) -> Optional[str]:
    """The option value for `want` in a Done By list: the ONE option whose text
    is that name (case and spacing aside). None or two = no pick, never a guess."""
    norm = lambda x: " ".join(str(x or "").lower().split())
    hits = [o["v"] for o in options if norm(o.get("t")) == norm(want) and str(o.get("v")) not in ("", "0")]
    return hits[0] if len(hits) == 1 else None


def do_doneby(page, p: Dict, leader: str, which: str = "2") -> str:
    """Set Done By on the person's row in the second ('2') or first ('1') calendar."""
    st = _stage(page, p)
    row = st["second"] if which == "2" else st["first"]
    if row.get("n") != 1:
        raise AddStop("%s row(s) for this person in calendar %s" % (row.get("n"), which))
    d = page.evaluate(_DONEBY_JS, which)
    if not d or not d.get("has"):
        raise AddStop("the row has no Done By list (is Leader In Calendar on?)")
    val = pick_leader(d.get("options") or [], leader)
    if val is None:
        raise NoLeader("the Done By list does not offer exactly one %r (it offers %d name(s))"
                      % (leader, max(0, len(d.get("options") or []) - 1)))
    if str(d.get("value")) == str(val):
        return "Done By already %s" % d.get("current")
    page.locator("[data-add-row='%s'] select.done-by" % which).select_option(value=str(val))
    page.wait_for_timeout(1500)
    _no_send_prompt(page)

    def saved():
        _stage(page, p)                       # re-mark the row: the calendar may have redrawn it
        now = page.evaluate(_DONEBY_JS, which)
        return bool(now and now.get("has") and str(now.get("value")) == str(val))
    _wait(page, saved, "Done By to read %s" % leader)
    return "Done By set to %s" % leader


def run_doneby(day: str, limit: Optional[int] = None, log=print) -> None:
    """Fill Done By on the second-interview rows of `day` (YYYY-MM-DD) from the
    tab's "Done By" column (M); the outcome goes in "Done By Status" (N)."""
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.second_round_report.appstream_people import CONTROL_SHEET, _session
    from automations.second_round_report import calendar_probe as CP
    d = dt.date.fromisoformat(day)
    ws = open_by_key(CONTROL_SHEET).worksheet(TAB)
    vals = _retry(lambda: ws.get("A1:O400"))
    if not vals or [h.strip() for h in vals[0][:8]] != HEADER[:8]:
        raise RuntimeError("the '%s' tab does not start with %s" % (TAB, HEADER[:8]))
    people = clean_people(vals[1:])
    todo = [p for p in people if p["leader"] and p["leader_status"].lower() in ("", "retry")
            and (p["calendar_day"] or LEGACY_DAY) == d.isoformat() and p["status"].lower() in ("done", "2nd only")]
    log("[doneby] %d row(s) on the tab, %d to fill for %s" % (len(people), len(todo), d))
    sink = Sink(log)
    cur = {"step": "start"}

    def mark(p, text):
        _retry(lambda: ws.update("N%d" % p["rownum"], [[text[:300]]], value_input_option="RAW"))
        log("[doneby] row %s (%s): %s" % (p["rownum"], p["key"], text[:160]))

    def on_request(req):
        try:
            if req.method == "POST" and not W._STATIC.search(req.url):
                sink.add(cur["step"], "REQ", req.method, req.url[:300], (req.post_data or "")[:900], phones="c")
        except Exception:  # noqa: BLE001
            pass

    def on_response(resp):
        try:
            if resp.request.resource_type in ("xhr", "fetch") and resp.request.method == "POST" and not W._STATIC.search(resp.url):
                sink.add(cur["step"], "ANSWER", str(resp.status), resp.url[:200], (resp.text() or "")[:300], phones="c")
        except Exception:  # noqa: BLE001
            pass

    done = 0
    try:
        with _session(log) as app:
            page = app.page
            try:
                page.set_default_timeout(W.STEP_TIMEOUT_MS)
            except Exception:  # noqa: BLE001
                pass
            app.open_retention_details()
            app.select_office(OFFICE)
            if _office(page) != OFFICE:
                raise AddStop("the page shows office %r, not %s" % (_office(page), OFFICE))
            page.on("request", on_request)
            page.on("response", on_response)
            page.on("dialog", lambda dlg: dlg.dismiss())
            for p in todo:
                if limit is not None and done >= limit:
                    break
                cur["step"] = "row %s %s" % (p["rownum"], p["key"])
                try:
                    page.goto("%s?rqst=%s&p=102&cd=%s" % (BASE, app.token, d.strftime("%m-%d-%Y")), wait_until="domcontentloaded")
                    _wait(page, lambda: page.evaluate("() => ['#calendar_1', '#calendar_2'].every(s => { const e = document.querySelector(s); "
                                                      "return e && !!e.querySelector('table, .errorBox'); })"), "the calendar for %s" % d, 30000)
                    page.wait_for_timeout(1500)
                    if _office(page) != OFFICE:
                        raise AddStop("the calendar is not office %s" % OFFICE)
                    mark(p, do_doneby(page, p, p["leader"], "2"))
                    done += 1
                except NoLeader as e:   # nothing was touched: say so on the row and go on
                    mark(p, "no pick: %s" % str(e)[:220])
                except Exception as e:  # noqa: BLE001 -- the first row that stops ends the run
                    mark(p, "stopped: %s: %s" % (type(e).__name__, str(e)[:220]))
                    sink.add(cur["step"], "STOP", "%s: %s" % (type(e).__name__, str(e)[:600]))
                    break
            page.wait_for_timeout(1200)
    finally:
        try:
            CP.write_tab(sink.rows, log=log, tab=DONEBY_LOG_TAB)
        except Exception as e:  # noqa: BLE001
            log("[doneby] could not write the log tab: %s" % str(e)[:200])
    log("[doneby] done: %d row(s) filled this run" % done)


LOCK_FILE = "output/second_round_report/calendar_add.lock"


def _lock(log, wait_s: int = 1200):
    """One add run at a time: a queued run and a Monday / nightly pass both work the tab, and
    two at once could enter one person twice. Waits up to `wait_s`, else None (not started)."""
    import fcntl
    import os
    import time
    os.makedirs(os.path.dirname(LOCK_FILE), exist_ok=True)
    fh = open(LOCK_FILE, "w")
    end = time.time() + wait_s
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh                     # held until the process ends
        except BlockingIOError:
            if time.time() > end:
                log("[add] another add run still holds %s after %ds; not starting" % (LOCK_FILE, wait_s))
                fh.close()
                return None
            time.sleep(10)


def run(limit: Optional[int] = None, log=print) -> None:
    from automations.recruiting_report.fill import open_by_key, _retry
    from automations.second_round_report.appstream_people import CONTROL_SHEET, _session
    if OFFICE not in W.ALLOWED_OFFICES:
        raise RuntimeError("office %s is not one the walk may act in" % OFFICE)
    ws = open_by_key(CONTROL_SHEET).worksheet(TAB)
    vals = _retry(lambda: ws.get("A1:O400"))
    if not vals or [h.strip() for h in vals[0][:8]] != HEADER[:8]:
        raise RuntimeError("the '%s' tab does not start with %s" % (TAB, HEADER[:8]))
    people = clean_people(vals[1:])
    todo = [p for p in people if p["status"].lower() in ("", "retry")]
    log("[add] %d row(s) on the tab, %d open" % (len(people), len(todo)))
    sink = Sink(log)
    cur = {"step": "start"}

    def mark(p, status, step, detail):
        stamp = dt.datetime.now().isoformat(timespec="seconds")
        p["status"] = status
        _retry(lambda: ws.update("I%d:L%d" % (p["rownum"], p["rownum"]), [[status, step, detail[:480], stamp]],
                                 value_input_option="RAW"))
        log("[add] row %s (%s): %s | %s | %s" % (p["rownum"], p["key"], status, step, detail[:160]))

    def on_request(req):
        try:
            if req.method != "POST" and not re.search(r"messaging\.cfc|emails\.cfc|smsService", req.url):
                return
            if W._STATIC.search(req.url):
                return
            try:
                post = req.post_data or ""
            except Exception:  # noqa: BLE001
                post = "(binary)"
            sink.add(cur["step"], "REQ", req.method, req.url[:300], post[:900], phones="c")
        except Exception:  # noqa: BLE001
            pass

    def on_response(resp):
        try:
            rq = resp.request
            if rq.resource_type not in ("xhr", "fetch") or not re.search(r"ccProc\.cfc|messaging\.cfc", resp.url):
                return
            try:
                body = (resp.text() or "")[:300]
            except Exception:  # noqa: BLE001
                body = "(no body)"
            sink.add(cur["step"], "ANSWER", str(resp.status), resp.url[:200], body, phones="c")
        except Exception:  # noqa: BLE001
            pass

    def on_dialog(d):
        try:
            sink.add(cur["step"], "DIALOG", d.type, (d.message or "")[:900], "dismissed")
            d.dismiss()
        except Exception:  # noqa: BLE001
            pass

    done = 0
    lock = _lock(log)
    if lock is None:
        return
    try:
        with _session(log) as app:
            page = app.page
            try:
                page.set_default_timeout(W.STEP_TIMEOUT_MS)
            except Exception:  # noqa: BLE001
                pass
            app.open_retention_details()
            owner = app.select_office(OFFICE)
            if _office(page) != OFFICE:
                raise AddStop("the page shows office %r, not %s" % (_office(page), OFFICE))
            log("[add] office %s = %s" % (OFFICE, owner))
            texts = []
            for pg in ("332", "325"):
                page.goto("%s?rqst=%s&p=%s" % (BASE, app.token, pg), wait_until="domcontentloaded")
                page.wait_for_timeout(1800)
                if _office(page) != OFFICE:
                    raise AddStop("the template page is not office %s" % OFFICE)
                texts.append(page.evaluate("() => document.body ? document.body.innerText : ''") or "")
            ok, why = templates_empty(texts[0], texts[1])
            sink.add("start", "TEMPLATES", "empty" if ok else "NOT EMPTY", why)
            log("[add] templates: %s" % why)
            if not ok:
                raise AddStop("templates are not all empty: %s" % why)
            blocked = {"why": ""}

            def guard(route):
                try:
                    post = (route.request.post_data or "") if route.request.method == "POST" else ""
                except Exception:  # noqa: BLE001
                    post = ""
                booked = sched2_day(post)
                if booked is not None and booked != today_mdY:
                    # a second round is only ever booked for today (also when the box opens off an older day)
                    blocked["why"] = "Schedule 2nd would book %r, not today %s: BLOCKED" % (booked, today_mdY)
                    sink.add(cur["step"], "BLOCKED", blocked["why"])
                    route.abort()
                    return
                if sends(post):
                    q = quiet(post)
                    if q is not None:      # Schedule 2nd: the same save with sendSMS=0
                        sink.add(cur["step"], "SEND FLAG OFF", "sendSMS=1 -> sendSMS=0 (no text or email picked)")
                        route.continue_(post_data=q)
                        return
                    blocked["why"] = "a save carried a send flag and was BLOCKED before it left: %s" % SEND_FLAG.search(post).group(0)
                    sink.add(cur["step"], "BLOCKED", blocked["why"])
                    route.abort()
                else:
                    route.continue_()
            page.route("**/*", guard)
            page.on("request", on_request)
            page.on("response", on_response)
            page.on("dialog", on_dialog)
            today = dt.date.today()
            _open_calendar(page, app.token)
            today_mdY = page.locator("#calDate").input_value()          # the office's own "today", mm-dd-yyyy
            m = re.match(r"^(\d{2})-(\d{2})-(\d{4})$", today_mdY or "")
            if not m:
                raise AddStop("could not read today's date off the calendar (%r)" % today_mdY)
            today = dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
            for n, p in enumerate(todo):
                if limit is not None and done >= limit:
                    break
                cur["step"] = "row %s %s" % (p["rownum"], p["key"])
                bad = problem(p, today)
                # the day this person's rows sit on: today for someone new, the day they were entered
                # for someone a later run comes back to (a start date set after the second round)
                entered = bool(p.get("step"))
                try:
                    cal_day = dt.date.fromisoformat(p["calendar_day"]) if p["calendar_day"] else (
                        dt.date.fromisoformat(LEGACY_DAY) if entered else today)
                except ValueError:
                    bad = bad or "calendar day is not YYYY-MM-DD"
                    cal_day = today
                if not bad and not entered and cal_day != today:
                    # a start date, or a row a person set to "retry" by hand (Carlos 12/14 "yes add
                    # them": the 12/11-12/12 second rounds, dated today)
                    if p["start_date"] or p["status"].strip().lower() == "retry":
                        # a night that failed: enter them today. Carlos 12/6: "If you can't backdate the
                        # second round, that's fine. Just put the second round as today, and just make
                        # sure the start date is correct." Second-round-only rows stay skipped (their
                        # second round would count on the wrong day).
                        log("[add] row %s (%s): missed %s, entered today with the second round dated today"
                            % (p["rownum"], p["key"], cal_day))
                        cal_day = today
                        p["calendar_day"] = today.isoformat()
                        _retry(lambda: ws.update("O%d" % p["rownum"], [[today.isoformat()]], value_input_option="RAW"))
                    else:
                        bad = "meant for %s and never entered; the site enters people today only" % cal_day
                if bad:
                    mark(p, "skipped", "", bad)
                    continue
                on_day = None if cal_day == today else cal_day
                slot1 = SLOTS[(p["rownum"] - 2) % (len(SLOTS) - 1)]
                slot2 = SLOTS[(p["rownum"] - 2) % (len(SLOTS) - 1) + 1]
                notes = []
                # ONE entry a person, ever: if they were entered (this run, or an earlier one that got
                # as far as writing a step) and the calendar does not show them, stop -- never enter twice
                second_only = False
                try:
                    for _ in range(len(STEPS) + 1):
                        _open_calendar(page, app.token, on_day)
                        if _office(page) != OFFICE:
                            raise AddStop("the calendar is not office %s" % OFFICE)
                        st = _stage(page, p)
                        if (st["first"].get("n") or 0) > 1 or (st["second"].get("n") or 0) > 1:
                            raise AddStop("more than one calendar row matches this person (%s first, %s second)"
                                          % (st["first"].get("n"), st["second"].get("n")))
                        step = next_step(st)
                        if step == "done":
                            break
                        if step == "bob" and not p["start_date"]:
                            second_only = True         # no start date yet: the second round showed, and that is all
                            break
                        cur["step"] = "row %s %s: %s" % (p["rownum"], p["key"], step)
                        if step == "enter":
                            if entered:
                                raise AddStop("was entered already but today's calendar does not show them; not entering twice")
                            notes.append(do_enter(page, app.token, p, slot1, today_mdY))
                            entered = True
                        elif step == "show1":
                            notes.append(do_show(page, p, "1"))
                        elif step == "sched2":
                            # first round on an older day (a night that stopped here): the box books
                            # today (the guard refuses any other day), and from then on the person is
                            # read off today's calendar
                            notes.append(do_sched2(page, p, slot2, app.token, from_day=on_day, today=today))
                            if on_day is not None:
                                on_day, cal_day = None, today
                                p["calendar_day"] = today.isoformat()
                                _retry(lambda: ws.update("O%d" % p["rownum"], [[today.isoformat()]], value_input_option="RAW"))
                        elif step == "show2":
                            notes.append(do_show(page, p, "2"))
                        elif step == "bob":
                            notes.append(do_bob(page, p, today))
                        if blocked["why"]:
                            raise AddStop(blocked["why"])
                        mark(p, "in progress", step, "; ".join(notes))
                    else:
                        raise AddStop("still not brought on board after every step")
                    if second_only:
                        mark(p, "2nd only", "show2", "; ".join(notes) or "second round showed already")
                        done += 1
                        continue
                    _open_calendar(page, app.token, on_day)
                    act = _stage(page, p)["second"].get("action") or ""
                    if not hired(act):
                        raise AddStop("the calendar does not read Brought on Board for this person (%r)" % act)
                    mark(p, "done", "bob", "; ".join(notes) or ("already there: %s" % act))
                    done += 1
                except AlreadyThere as e:   # nothing was created: say so on the row and go on
                    mark(p, "already in office", "enter", str(e))
                    sink.add(cur["step"], "ALREADY THERE", e.page_map[:1800])
                    continue
                except Exception as e:  # noqa: BLE001 -- the first person that stops ends the run
                    mark(p, "stopped", cur["step"].split(": ")[-1], "%s: %s || so far: %s"
                         % (type(e).__name__, str(e)[:300], "; ".join(notes)))
                    sink.add(cur["step"], "STOP", "%s: %s" % (type(e).__name__, str(e)[:600]))
                    try:
                        for d in _dialogs(page):
                            sink.add(cur["step"], "OPEN DIALOG", d)
                    except Exception:  # noqa: BLE001
                        pass
                    break
            page.wait_for_timeout(1500)
    except AddStop as e:
        sink.add("start", "STOP", str(e)[:800])
        log("[add] STOPPED before anyone was touched: %s" % str(e)[:300])
    finally:
        from automations.second_round_report import calendar_probe as CP
        try:
            CP.write_tab(sink.rows, log=log, tab=LOG_TAB)
        except Exception as e:  # noqa: BLE001 -- the status column already tells the story
            log("[add] could not write the log tab: %s" % str(e)[:200])
    log("[add] done: %d person(s) finished this run" % done)
