"""Delivered-phone text — from Taylor's line, one GROUP thread per customer
(Taylor + the SALES REP + the customer), for every crew customer whose
phones the NDS Order Log says are DELIVERED and not yet active.

Carlos 2026-10-29, in order:
  * "every morning, after you sync the contacts and you check to see who
    didn't send the wrap-up text message ... check for people that have had
    their phones delivered. If they have their phones delivered, I want you
    to send this message" — TEXT below, his words verbatim.
  * "You'll send this through Taylor's RingCentral account ... include the
    rep in the group message (the sales rep)."
  * "on the order log, in column S, where it says 'delivered message sent,'
    after you've sent it, go ahead and mark 'yes' ... only for the lines
    that have had it sent."
  * "do that now for any customers that have had their phones delivered and
    are not activated yet."

WHAT COUNTS AS DELIVERED, either of:
  * the tab's *Line Status* reads "Delivered" (the feed's own word), or
  * the *Delivered* DATE is filled in and plausible (on/after the Order
    Date, not in the future) while the status is still on the way --
    Shipped, Pending, Port Approved, blank. Port lines often jump from
    Shipped straight to Active/Disconnected and never show the word
    (Subba Rao Maddela, Georgeatte Mcdonald, 11/9: no text ever went
    out); Carlos 2026-11-09: "Yes, fix it".
A line that has activated says "Active" and is left alone (the message
would be nonsense); so are Disconnected, Cancelled and BYOD. A date alone
is never trusted: on Port lines the parser still has two columns swapped
and that cell carries junk like 3/17/2025 (README 10/29), which fails the
on/after-Order-Date check. Lines are grouped by order, so a customer with
three delivered phones gets ONE text ("your device(s)"), and column S is
marked Yes on exactly those lines.

NOT IN THE BOX: the log writes the order's tracking number on every line, also
the ones still Backordered or Pending, so a delivered package does not count
for those when another line with the same number did ship (att_order_status.not_in_box; Carlos
2026-12-19: "Yes, fix it too" -- four customers had written that a phone was
missing while the log said Delivered and the line was marked texted, so the
real delivery would never have been texted).

LANGUAGE: Carlos 2026-11-09, "if a customer has a spanish name we need to
start sending the texts in spanish" -- spanish.language(customer) picks
TEXT or TEXT_ES.

SOURCES: statuses + column S come from the "NDS Order Log" tab on the
Vantura Master (order_log_tab writes it every morning right before this
runs -- it is the merged, carried truth and the thing Carlos reads). The
customer's CONTACT phone is not on the tab; it comes from the same wireless
feed through guest.guest_customers, joined by Wireless Order # (DSI # as
the fallback). Rep numbers resolve the way the wrap-up sender does: Taylor's
address book, then the alphaletegp Google contacts, then the Daily Update.

SAFETY RAILS, because this one texts CUSTOMERS:
  * DRY RUN by default -- prints every message and recipient pair, uploads
    the whole plan to the control sheet ('Delivered Preview' tab). --live
    sends. The scheduled wrapper passes --live.
  * sent ONCE per line, ever: rc-delivered-sent.json (state) AND column S
    (visible). Either one says Yes -> skipped. Re-runs, crashes and
    double-schedules are absorbed.
  * state is saved and column S is marked per customer, right after each
    send, so a crash halfway never re-texts what already went out.
  * a customer whose phone or rep can't be resolved is SKIPPED and logged,
    never texted alone or to a guessed number.

    python -m automations.rc_contact_sync.delivered            # dry run
    python -m automations.rc_contact_sync.delivered --live --limit 1
    lucy rerun rc_delivered_text -- --dry-run     # preview on Lucy 2 (rerun carries --live)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from typing import Dict, List, Optional, Sequence

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.icd_alerts.rep_names import one_day_seller
from automations.shared.name_case import titlecase_name
from automations.rc_contact_sync import config as C
from automations.rc_contact_sync import ported
from automations.rc_contact_sync import ringcentral as RC

REPORT_ID = "rc_delivered_text"
SENT_PATH = C.CONFIG_DIR / "rc-delivered-sent.json"
COL_SENT = "Delivered Message Sent"      # column X on the tab since 11/11 pm (W/U/T/S before; header-resolved, never by index)
DELIVERED = "delivered"                  # the Line Status word that triggers
# statuses where a Delivered DATE must NOT trigger: the phone is in use, gone,
# or never shipped. Anything else with a plausible date is "delivered, not yet
# active" and gets the text.
DONE_STATES = ("active", "disconnected", "cancelled", "canceled", "byod")
# 11/27, Carlos: "lets send it once the tracking number shows delivered or once
# tableau shows delivered. Of course if its already listed as active, cancel,
# or disconencted then they don't need the text" -- the Shipping Status column
# (the carrier's word, nds_metrics.att_order_status, runs right before this)
# saying Delivered triggers too, ahead of the Line Status catching up.
COL_TRACKING = "Shipping Status"
# how far back a Delivered line still gets the text (a line delivered weeks ago
# and never activated is a different conversation, not this one)
MAX_ORDER_AGE_DAYS = 31

# Carlos's words, 2026-10-29, reworded by him 2026-11-09 ("on you when it activates").
# Carlos 2026-11-27: "on the texts we should always say this 'this is Taylor
# with AT&T'".
TEXT = ("Hello! This is Taylor with AT&T. I see that your device(s) have been delivered! It will "
        "auto-activate within 24hrs. Wouldn't want it to happen that you "
        "don't have the new phone on you when it activates, so if you need "
        "help activating, please let me know!")
# the same, in Spanish, for customers with a Spanish name (Carlos 2026-11-09)
TEXT_ES = ("¡Hola! Soy Taylor de AT&T. Veo que ya le entregaron su(s) equipo(s). Se activará "
           "automáticamente dentro de 24 horas. No queremos que no tenga el "
           "teléfono nuevo con usted cuando se active, así que si necesita "
           "ayuda para activarlo, ¡avíseme por favor!")


def text_for(customer: str) -> str:
    """TEXT_ES when the customer's name is Spanish, else TEXT."""
    from automations.rc_contact_sync import spanish
    return TEXT_ES if spanish.language(customer) == "es" else TEXT


# --- pure pieces (tested) -----------------------------------------------------

def _hdr(header: Sequence[str]) -> Dict[str, int]:
    """Column index by header text, spacing/case-tolerant (the tab is written
    by order_log_tab, but Carlos added column S by hand first)."""
    return {" ".join(str(h).split()).lower(): i for i, h in enumerate(header)}


def _cell(row: Sequence[str], cols: Dict[str, int], name: str) -> str:
    i = cols.get(name.lower())
    return str(row[i]).strip() if i is not None and i < len(row) else ""


def _order_key(row: Sequence[str], cols: Dict[str, int]) -> str:
    return (_cell(row, cols, "Wireless Order #")
            or _cell(row, cols, "DSI #")
            or "%s|%s" % (_cell(row, cols, "Customer"), _cell(row, cols, "Order Date")))


def line_key(order_key: str, line_no: str) -> str:
    return "%s:%s" % (order_key, line_no)


def _parse_date(v: str) -> Optional[dt.date]:
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(str(v or "").strip(), fmt).date()
        except ValueError:
            pass
    return None


def delivered_by_date(row: Sequence[str], cols: Dict[str, int], *, today: dt.date) -> bool:
    """A Delivered DATE on a line that is still on the way: the date parses
    and is not after today, and the status is none of DONE_STATES. The date
    is taken at face value even when it is nonsense (Jose Deleon's BYOD lines
    read Delivered 3/17/2025 against a 10/26/2026 ship date) -- Carlos 11/11:
    "assume it's the date that you see come up, and do whatever you would
    normally do. If we haven't texted these people, we need to text them."
    Only a date still in the future waits."""
    status = _cell(row, cols, "Line Status").lower()
    if status in DONE_STATES:
        return False
    dd = _parse_date(_cell(row, cols, "Delivered"))
    return dd is not None and dd <= today


def delivered_by_tracking(row: Sequence[str], cols: Dict[str, int]) -> bool:
    """The tracking number says Delivered ('Delivered Nov 25 (as of 11/27)')
    on a line that is not active / gone / BYOD."""
    if _cell(row, cols, "Line Status").lower() in DONE_STATES:
        return False
    return _cell(row, cols, COL_TRACKING).lower().startswith("delivered")


def pick_targets(header: Sequence[str], rows: Sequence[Sequence[str]],
                 sent_state: Dict[str, dict], *, today: dt.date) -> List[Dict]:
    """One target per ORDER with at least one line that is delivered (Line
    Status word, or a plausible Delivered date while still on the way --
    delivered_by_date) and that has not been texted (column S != Yes and not
    in state). Active / Disconnected / Cancelled / anything undelivered is
    left alone. Returns, per target: customer, rep, wireless_order, dsi,
    order_date, and the lines (sheet row number, line no, device) that will
    be marked."""
    from automations.nds_metrics.att_order_status import boxes_that_left, not_in_box
    cols = _hdr(header)
    for need in ("Line Status", "Line", "Customer", "Rep"):
        if need.lower() not in cols:
            raise RuntimeError("NDS Order Log tab has no %r column -- header: %r"
                               % (need, list(header)))
    if COL_SENT.lower() not in cols:
        raise RuntimeError("NDS Order Log tab has no %r column -- nothing to mark, refusing"
                           % COL_SENT)
    oldest = today - dt.timedelta(days=MAX_ORDER_AGE_DAYS)
    boxes = boxes_that_left(rows, cols)
    targets: "Dict[str, Dict]" = {}
    for i, row in enumerate(rows):
        status = _cell(row, cols, "Line Status").lower()
        by_tracking = delivered_by_tracking(row, cols) and not not_in_box(row, cols, boxes)
        if status != DELIVERED and not delivered_by_date(row, cols, today=today) and not by_tracking:
            continue
        if _cell(row, cols, COL_SENT).lower() == "yes":
            continue
        od = _parse_date(_cell(row, cols, "Order Date"))
        if od and od < oldest:
            continue
        ok = _order_key(row, cols)
        ln = _cell(row, cols, "Line")
        if line_key(ok, ln) in sent_state:
            continue
        t = targets.setdefault(ok, {
            "order_key": ok,
            "customer": _cell(row, cols, "Customer"),
            # the tab keeps the login's name; the thread gets who sold it
            "rep": (one_day_seller("carlos-b2batt", od, _cell(row, cols, "Rep"))
                    if od else _cell(row, cols, "Rep")),
            "wireless_order": _cell(row, cols, "Wireless Order #"),
            "dsi": _cell(row, cols, "DSI #"),
            "order_date": _cell(row, cols, "Order Date"),
            "lines": [],
        })
        t["lines"].append({"sheet_row": i + 2,          # +1 header, +1 one-based
                           "line": ln,
                           "device": _cell(row, cols, "Device"),
                           "phone": _cell(row, cols, "Phone #"),
                           "why": ("status" if status == DELIVERED
                                   else "date" if delivered_by_date(row, cols, today=today) else "tracking")})
    return list(targets.values())


def holds(header: Sequence[str], rows: Sequence[Sequence[str]]) -> Dict[str, str]:
    """{customer (lower-cased): why} for every customer the tab says not to
    text -- the same markers the check-in texts obey (checkin.DO_NOT_TEXT in
    Taylor's Notes / Notes: "DO NOT TEXT", "HOLD TEXTS", ...,
    or any line "Being worked on" = Not saveable). Carlos 2026-11-27: "for
    those customers, we don't want to text again"."""
    from automations.rc_contact_sync.checkin import DO_NOT_TEXT, NOTE_COLS, NOT_SAVEABLE
    cols = _hdr(header)
    out: Dict[str, str] = {}
    for row in rows:
        who = " ".join(_cell(row, cols, "Customer").split()).lower()
        if not who or who in out:
            continue
        if "being worked on" in cols and _cell(row, cols, "Being worked on").lower() == NOT_SAVEABLE:
            out[who] = "Not saveable"
            continue
        for nc in NOTE_COLS:
            if nc == "Being worked on" or nc.lower() not in cols:
                continue
            v = _cell(row, cols, nc)
            if any(w in v.lower() for w in DO_NOT_TEXT):
                out[who] = "note: %s" % v[:100]
                break
    return out


def pick_done_unmarked(header: Sequence[str], rows: Sequence[Sequence[str]],
                       sent_state: Dict[str, dict]) -> List[Dict]:
    """Lines that will never get the text (status in DONE_STATES) and whose
    column S is still blank: they get "No", so the column reads complete --
    Yes = texted, No = never texted (the line was already active / gone by
    the morning run), blank = still on the way. Carlos 2026-11-09: "you're
    also not filling out the delivered message column". A line in the state
    file (texted, mark failed) is left for the Yes path."""
    cols = _hdr(header)
    out = []
    for i, row in enumerate(rows):
        if _cell(row, cols, "Line Status").lower() not in DONE_STATES:
            continue
        if _cell(row, cols, COL_SENT):
            continue
        if line_key(_order_key(row, cols), _cell(row, cols, "Line")) in sent_state:
            continue
        out.append({"sheet_row": i + 2, "line": _cell(row, cols, "Line"),
                    "customer": _cell(row, cols, "Customer")})
    return out


def customer_phone(target: Dict, customers: Sequence[Dict[str, str]]) -> str:
    """The contact phone off the feed's order header, matched by Wireless
    Order # then DSI #. '' when the feed window doesn't carry the order."""
    wo, dsi = target.get("wireless_order", ""), target.get("dsi", "")
    for c in customers:
        if wo and c.get("wireless_order") == wo:
            return c.get("phone", "")
    for c in customers:
        if dsi and c.get("order_id") == dsi:
            return c.get("phone", "")
    return ""


def feed_orders(today: dt.date, log=print) -> List[Dict[str, str]]:
    """Every order header in today's cached wireless feed, shaped for
    customer_phone(): wireless_order, order_id (DSI), phone. [] when there
    is no cache today (the caller then falls back to the guest pull)."""
    from automations.nds_metrics import wireless_pull as WP
    f = WP.cached(today)
    if f is None:
        log("no wireless feed cached for %s -- falling back to the guest pull" % today)
        return []
    orders, _lines = WP.parse(f.read_bytes(), log=lambda *a, **k: None)
    return [{"wireless_order": str(o.get("wireless_order") or "").strip(),
             "order_id": str(o.get("dsi") or "").strip(),
             "phone": str(o.get("phone") or "").strip()} for o in orders]


# --- state + sheet ---------------------------------------------------------------

def _load_sent() -> Dict[str, dict]:
    try:
        return json.loads(SENT_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_sent(state: Dict[str, dict]) -> None:
    SENT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SENT_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def wrong_marks(header: Sequence[str], rows: Sequence[Sequence[str]],
                sent_state: Dict[str, dict], *, today: dt.date) -> List[Dict]:
    """Lines marked texted (the column or the state file) that AT&T's page says
    have not shipped (Shipping Status "Not shipped yet"), so the real delivery
    would never be texted. Only orders young enough to still get the text."""
    from automations.nds_metrics.att_order_status import NOT_SHIPPED_YET
    cols = _hdr(header)
    oldest = today - dt.timedelta(days=MAX_ORDER_AGE_DAYS)
    out = []
    for i, row in enumerate(rows):
        od = _parse_date(_cell(row, cols, "Order Date"))
        if od is None or od < oldest or _cell(row, cols, COL_TRACKING) != NOT_SHIPPED_YET \
                or _cell(row, cols, "Line Status").lower() in DONE_STATES + (DELIVERED,) or _parse_date(_cell(row, cols, "Delivered")):
            continue
        key = line_key(_order_key(row, cols), _cell(row, cols, "Line"))
        mark = _cell(row, cols, COL_SENT)
        if mark.lower() != "yes" and key not in sent_state:
            continue
        out.append({"sheet_row": i + 2, "key": key, "mark": mark, "line": _cell(row, cols, "Line"),
                    "customer": _cell(row, cols, "Customer"), "status": _cell(row, cols, "Line Status"),
                    "state": sent_state.get(key)})
    return out


def clear_wrong_marks(*, live: bool, today: Optional[dt.date] = None, log=print) -> int:
    """--clear-wrong-marks: blank the column and forget the state entry on
    wrong_marks() lines. Both are copied to a backup file first."""
    from automations.nds_metrics.order_log_tab import TAB, VANTURA_SHEET_ID
    from automations.recruiting_report.fill import _retry, open_by_key
    ws = open_by_key(VANTURA_SHEET_ID).worksheet(TAB)
    values = _retry(lambda: ws.get_all_values())
    state = json.loads(SENT_PATH.read_text(encoding="utf-8"))     # unreadable = stop, not {}
    wrong = wrong_marks(values[0], values[1:], state, today=today or dt.date.today())
    for w in wrong:
        log("  row %d  %s line %s (%s): mark %r, %s" % (
            w["sheet_row"], w["customer"], w["line"], w["status"], w["mark"],
            "in the state file" if w["state"] else "not in the state file"))
    log("wrong marks: %d line(s), %d customer(s)%s" % (
        len(wrong), len({w["customer"] for w in wrong}), "" if live else " -- DRY RUN, nothing changed"))
    if not live or not wrong:
        return 0
    backup = SENT_PATH.with_name("rc-delivered-sent.before-clear-%s.json" % dt.datetime.now().strftime("%Y%m%d-%H%M%S"))
    backup.write_text(json.dumps({"state": state, "cleared": wrong}, indent=2), encoding="utf-8")
    log("backup: %s" % backup)
    for w in wrong:
        state.pop(w["key"], None)
    _save_sent(state)
    marked = [w for w in wrong if w["mark"]]
    if marked:
        mark_sent(ws, values[0], marked, log=log, value="")
    return 0


def mark_sent(ws, header: Sequence[str], lines: Sequence[Dict], log=print,
              value: str = "Yes") -> None:
    """Write Yes (or No) into column S for exactly these sheet rows (one
    batched values update; header-resolved column)."""
    from gspread.utils import rowcol_to_a1
    from automations.recruiting_report.fill import _retry
    col = _hdr(header)[COL_SENT.lower()] + 1
    data = [{"range": rowcol_to_a1(l["sheet_row"], col), "values": [[value]]}
            for l in lines]
    _retry(lambda: ws.batch_update(data, value_input_option="RAW"))
    log("    column S marked %s on row(s) %s"
        % (value, ", ".join(str(l["sheet_row"]) for l in lines)))


def fill_no(ws, header: Sequence[str], rows: Sequence[Sequence[str]],
            sent_state: Dict[str, dict], *, live: bool, log=print) -> int:
    """"No" on every done, never-texted, blank line (pick_done_unmarked)."""
    done = pick_done_unmarked(header, rows, sent_state)
    if not done:
        log("column S: every done line is already marked")
        return 0
    custs = len({d["customer"] for d in done})
    if not live:
        log("column S: would mark No on %d done line(s) never texted (%d customer(s))"
            % (len(done), custs))
        return len(done)
    mark_sent(ws, header, done, log=lambda *a, **k: None, value="No")
    log("column S: marked No on %d done line(s) never texted (%d customer(s))"
        % (len(done), custs))
    return len(done)


def rep_numbers(book: List[dict], targets: Sequence[Dict], log=print) -> Dict[str, str]:
    """{rep: phone} for the targets' reps, the way the wrap-up finds them:
    Taylor's book, then the alphaletegp Google contacts, then the Daily
    Update. A rep nobody can place is simply absent."""
    from automations.rc_contact_sync import wrapup
    rep_names = sorted({t["rep"] for t in targets if t["rep"]})
    reps = wrapup.resolve_reps(book, rep_names, log=log)
    for source, resolver in (("alphaletegp contacts", wrapup.resolve_reps_google),
                             ("Vantura Daily Update", wrapup.resolve_reps_daily_update)):
        unresolved = [r for r in rep_names if r not in reps]
        if not unresolved:
            break
        try:
            for rep, phone in resolver(unresolved, log=log).items():
                reps.setdefault(rep, phone)
                log("  rep %r resolved via %s" % (rep, source))
        except Exception as e:  # noqa: BLE001
            log("  (%s lookup failed: %s: %s)" % (source, type(e).__name__, str(e)[:160]))
    return reps


def taylor_number(token: str, log=print) -> str:
    from automations.rc_contact_sync import wrapup
    try:
        return RC.sender_number(token)
    except RC.RCError as e:
        log("phone-number endpoint unavailable (%s) — using the canvas's %s"
            % (str(e)[:80], wrapup.TAYLOR_SMS_NUMBER))
        return wrapup.TAYLOR_SMS_NUMBER


# --- the run -----------------------------------------------------------------------

def run(*, live: bool = False, limit: Optional[int] = None,
        today: Optional[dt.date] = None, mark_only: bool = False, log=print) -> int:
    from automations.nds_metrics.order_log_tab import TAB, VANTURA_SHEET_ID
    from automations.rc_contact_sync import guest
    from automations.recruiting_report.fill import _retry, open_by_key

    today = today or dt.date.today()
    log("Delivered-phone text — %s%s%s" % (today, "" if live else "  (DRY RUN)",
                                          "  (MARK ONLY, no texts)" if mark_only else ""))

    # 1. the tab: who is Delivered and not yet texted
    sh = open_by_key(VANTURA_SHEET_ID)
    ws = sh.worksheet(TAB)
    values = _retry(lambda: ws.get_all_values())
    if not values:
        log("the %r tab is empty -- nothing to do" % TAB)
        _manifest([], dry_run=not live, note="tab empty")
        return 0
    header, rows = values[0], values[1:]
    sent_state = _load_sent()
    # column S "No" on lines that are already done and never got the text
    n_no = fill_no(ws, header, rows, sent_state, live=live, log=log)
    if mark_only:
        _manifest([], dry_run=not live, note="mark only: %d line(s) marked No" % n_no)
        print("[%s] ✅ Finished" % REPORT_ID, flush=True)
        print("=== done ===", flush=True)
        return 0
    targets = pick_targets(header, rows, sent_state, today=today)
    held = holds(header, rows)
    from automations.rc_contact_sync.checkin import lang_from_notes
    hcols = _hdr(header)
    notes_of: Dict[str, List[str]] = {}
    for row in rows:
        k = " ".join(_cell(row, hcols, "Customer").split()).lower()
        for nc in ("Taylor's Notes", "Notes"):
            v = _cell(row, hcols, nc) if nc.lower() in hcols else ""
            if v:
                notes_of.setdefault(k, []).append(v)
    for t in [t for t in targets if " ".join(t["customer"].split()).lower() in held]:
        log("  - %s: held -- %s" % (t["customer"], held[" ".join(t["customer"].split()).lower()]))
    targets = [t for t in targets if " ".join(t["customer"].split()).lower() not in held]
    n_delivered_lines = sum(len(t["lines"]) for t in targets)
    log("tab: %d line(s); %d customer(s) with %d Delivered line(s) not yet texted"
        % (len(rows), len(targets), n_delivered_lines))
    if not targets:
        _manifest([], dry_run=not live, note="no delivered lines to text; %d line(s) marked No" % n_no)
        print("[%s] ✅ Finished" % REPORT_ID, flush=True)
        print("=== done ===", flush=True)
        return 0

    # 2. contact phones off the feed (the tab has none). EVERY order header in
    #    today's cached feed, NOT the crew-filtered guest list: the tab already
    #    says who is in scope, and on 2026-11-02 the roster match dropped
    #    Cinthya Reyes's and Yahir Uriel Lopez's customers (Bryan Hernandez,
    #    Sri Krishna Vinay Majety) as "no contact phone" three mornings running.
    customers = feed_orders(today, log=log)
    if not customers:
        customers = guest.guest_customers(today - dt.timedelta(days=MAX_ORDER_AGE_DAYS),
                                          today, log=lambda *a, **k: None)
    log("feed: %d order(s) with a contact phone"
        % sum(1 for c in customers if c.get("phone")))

    # 3. RingCentral: who am I, and the reps' numbers
    creds = C.rc_creds()
    info = RC.token_info(creds)
    token = info["access_token"]
    me = RC.identity(info)
    RC.assert_identity(me, creds.get("expected_owner_id") or C.RC_OWNER_ID)
    book = RC.address_book(token, str(creds["contacts_extension_id"]))
    reps = rep_numbers(book, targets, log=log)
    from_number = taylor_number(token, log=log)
    log("sending from %s (Taylor's line)" % from_number)
    # Carlos 2026-11-29: "read messages with the customer to see if a convo is
    # going on ... it would be weird to get that now" -- the check-ins' rule
    # (checkin.in_conversation): texted us in the last 7 days, or 5+ texts in
    # the last 60, on any of their numbers -> no canned delivered text.
    from automations.rc_contact_sync import checkin, inbox
    watch_token = RC.token(creds, jwt=creds["watch_jwt"]) if creds.get("watch_jwt") else token
    chat = inbox._messages_since(watch_token, str(creds["watch_extension_id"]),
                                 today - dt.timedelta(days=checkin.CHAT_LOOKBACK_DAYS))

    by_order = ported.tab_lines(header, rows)
    # 4. one group text per customer
    if limit:
        targets = targets[:limit]
    sent = skipped = failed = 0
    preview: List[str] = []
    for t in targets:
        who = titlecase_name(t["customer"]) or t["order_key"]
        lines_txt = ", ".join("line %s" % l["line"] for l in t["lines"])
        phone = customer_phone(t, customers)
        if not phone:
            log("  – %s (%s): no contact phone in the feed window — SKIPPED" % (who, lines_txt))
            skipped += 1
            continue
        # 12/21: account phone none of the ported numbers -> they get it too
        extra = ported.for_order(phone, t["wireless_order"], t["dsi"], by_order)
        talking = checkin.in_conversation(
            [RC.norm_phone(phone)] + [RC.norm_phone(l.get("phone", "")) for l in t["lines"]] + extra,
            chat, today)
        if talking:
            log("  – %s (%s): %s — SKIPPED" % (who, lines_txt, talking))
            skipped += 1
            continue
        rep_phone = reps.get(t["rep"])
        if not rep_phone:
            log("  – %s (%s): rep %r unresolved — SKIPPED"
                % (who, lines_txt, titlecase_name(t["rep"])))
            skipped += 1
            continue
        to = ported.recipients(phone, extra, rep_phone)
        also = "".join(" + %s (ported)" % RC.e164(n) for n in extra)
        asked = lang_from_notes(notes_of.get(" ".join(t["customer"].split()).lower(), []))
        text = {"en": TEXT, "es": TEXT_ES}.get(asked) or text_for(t["customer"])
        lang = "es" if text is TEXT_ES else "en"
        why = ("status" if any(l["why"] == "status" for l in t["lines"])
               else "by date" if any(l["why"] == "date" for l in t["lines"]) else "by tracking")
        if not live:
            log("  [dry-run] %s — %s (%s, %s) — group: %s (customer)%s + %s (%s)"
                % (who, lines_txt, why, lang, RC.e164(phone), also, RC.e164(rep_phone),
                   titlecase_name(t["rep"])))
            preview.append("%s | %s | %s | %s | ordered %s | %s\n  customer %s%s + rep %s (%s)\n  mark Yes on sheet row(s) %s"
                           % (who, lines_txt, why, lang, t["order_date"], t["wireless_order"] or t["dsi"],
                              RC.e164(phone), also, RC.e164(rep_phone), titlecase_name(t["rep"]),
                              ", ".join(str(l["sheet_row"]) for l in t["lines"])))
            sent += 1
            continue
        try:
            res = RC.send_group_mms(token, from_number, to, text)
        except RC.RCError as e:
            failed += 1
            log("  ✗ %s: %s" % (who, str(e)[:200]))
            continue
        at = dt.datetime.now().isoformat(timespec="seconds")
        for l in t["lines"]:
            sent_state[line_key(t["order_key"], l["line"])] = {
                "at": at, "customer": who, "to": [RC.e164(n) for n in to],
                "msg_id": res.get("id"), "lang": lang, "why": l["why"]}
        _save_sent(sent_state)
        try:
            mark_sent(ws, header, t["lines"], log=log)
        except Exception as e:  # noqa: BLE001 -- the text went out; the state file has it
            log("    (column S mark failed for %s: %s: %s — state file has it, tomorrow's "
                "run will not re-text)" % (who, type(e).__name__, str(e)[:120]))
        sent += 1
        log("  + %s — %s (%s, %s) — group with %s" % (who, lines_txt, why, lang, titlecase_name(t["rep"])))
        time.sleep(6)   # polite pacing; RC business SMS is ~40-60/min
    log("delivered texts: %d %s, %d skipped, %d failed"
        % (sent, "sent" if live else "previewed", skipped, failed))
    if not live and preview:
        try:
            from automations.rc_contact_sync.status_probe import _upload_bytes
            head = "from: %s\n\nEN: %s\n\nES: %s\n\n" % (from_number, TEXT, TEXT_ES)
            _upload_bytes((head + "\n\n".join(preview)).encode(), "Delivered Preview", log=log)
        except Exception as e:  # noqa: BLE001
            log("  (preview upload failed: %s: %s)" % (type(e).__name__, str(e)[:120]))
    fails = (["%d send(s) failed" % failed] if failed else [])
    _manifest(fails, dry_run=not live,
              note="%d customer(s) %s, %d skipped" % (sent, "texted" if live else "previewed", skipped))
    print("[%s] %s Finished%s" % (REPORT_ID, "⚠" if fails else "✅",
                                  (" — " + ", ".join(fails)) if fails else ""), flush=True)
    print("=== done ===", flush=True)
    return 1 if failed else 0


def _manifest(failed: List[str], *, dry_run: bool, note: str = "") -> None:
    _rm_manifest(REPORT_ID, failed, dry_run=dry_run, note=note)


def _rm_manifest(report_id: str, failed: List[str], *, dry_run: bool, note: str = "") -> None:
    try:
        from automations.shared import run_manifest as _rm
        _rm.write_manifest(report_id, failed=failed, kind="part", note=note, dry_run=dry_run)
    except Exception as e:  # noqa: BLE001
        print("  (manifest not written: %s: %s)" % (type(e).__name__, str(e)[:120]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="rc_delivered_text",
        description="Group-text 'your device(s) have been delivered' from Taylor's line "
                    "to every crew customer whose NDS Order Log lines say Delivered, "
                    "and mark column S.")
    ap.add_argument("--live", action="store_true",
                    help="actually send + mark (default: print every message)")
    ap.add_argument("--dry-run", action="store_true",
                    help="preview even when --live is also given -- `lucy rerun "
                         "rc_delivered_text -- --dry-run` is the safe rerun, since "
                         "the registry's base_args carry --live")
    ap.add_argument("--mark-only", action="store_true",
                    help="only fill column S with No on done lines; send nothing "
                         "(`lucy rerun rc_delivered_text -- --mark-only` is safe any time)")
    ap.add_argument("--clear-wrong-marks", action="store_true",
                    help="only undo the texted mark on lines whose phone was not in the delivered "
                         "box (backs up first; sends nothing; --dry-run lists them)")
    ap.add_argument("--limit", type=int, default=None,
                    help="only the first N customers (for a careful first --live)")
    ap.add_argument("--date", default=None, metavar="YYYY-MM-DD",
                    help="'today' for the age window (default: today)")
    args = ap.parse_args(argv)
    today = dt.date.fromisoformat(args.date) if args.date else None
    live = bool(args.live and not args.dry_run)   # --dry-run always wins
    if args.clear_wrong_marks:
        rc = clear_wrong_marks(live=live, today=today)
        print("=== done ===", flush=True)
        return rc
    return run(live=live, limit=args.limit, today=today, mark_only=args.mark_only)


if __name__ == "__main__":
    from automations.rc_contact_sync.unread_guard import guarded
    raise SystemExit(guarded(main))
