"""Shipped-phone text -- from Taylor's line, one GROUP thread per customer
(Taylor + the sales rep + the customer) the first morning the NDS Order Log
shows a package on its way, with the tracking number in it.

Carlos 2026-12-17: "when we see the phones have shipped can we send a text
message to the customer on the primary line with the rep on the group text
saying: Hey "cx name", your phones shipped already! please check this
tracking number and make sure someone is home or they won't drop off the
phone! if you need help let us know / Tracking Number: ######"
("This is Taylor with AT&T" is in every text: Carlos 2026-11-27.)

WHAT COUNTS AS SHIPPED: the line has a Tracking Number and the carrier's word
(Shipping Status, nds_metrics.att_order_status, which runs right before this)
says the package is moving -- or the carrier could not be read but the feed's
Line Status is Shipped. A label the carrier does not have yet waits. Never:
delivered, returning, failed attempt, held, cancelled, active, or an old
reading ("Out for delivery (as of 12/14)") -- "shipped already!" would be
wrong. SIM-only packages (every line in it BYOD) are left out: no phone in it.

NOT IN THE BOX: the log writes the order's tracking number on every line, also
the ones still Backordered or Pending. Those are left out when another line
with the same number did ship (Carlos 2026-12-19: "Yes, leave them out"; four
customers had written that a phone was missing). When no line with that number
reads Shipped the feed is just behind the carrier, and they count.

ONCE PER PACKAGE, EVER: rc-shipped-sent.json, keyed order + tracking number,
saved right after each send. A second package on the order gets its own text;
two packages moving the same morning share one. A number somebody already
texted the customer by hand counts as sent. Customers marked DO NOT TEXT /
HOLD TEXTS / Not saveable are never texted. No phone or no rep number: skipped
and logged, never a guess.

ALREADY TEXTING WITH TAYLOR: a customer who texted the line in the last two
days, from any of their numbers, is skipped (Carlos 2026-12-19: "Yes, skip
them"). On 12/17 one who had just told Taylor they sent the phones back got
"your phones shipped already!". A skip is not recorded as sent: if they go
quiet and the package is still on its way, a later morning texts it.

DRY RUN by default; the scheduled wrapper passes --live.

    lucy rerun rc_shipped_text --dry-run      # preview, 'Shipped Preview' tab
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import time
from typing import Dict, List, Optional, Sequence

from automations.icd_alerts.rep_names import one_day_seller
from automations.rc_contact_sync import config as C
from automations.rc_contact_sync import ringcentral as RC
from automations.rc_contact_sync.delivered import (
    _cell, _hdr, _order_key, _parse_date, customer_phone, feed_orders, holds,
    rep_numbers, taylor_number)
from automations.shared.name_case import titlecase_name

REPORT_ID = "rc_shipped_text"
SENT_PATH = C.CONFIG_DIR / "rc-shipped-sent.json"
PREVIEW_TAB = "Shipped Preview"
MAX_ORDER_AGE_DAYS = 14          # older than this, "shipped already!" is not the news
TALKING_DAYS = 2                 # texted us this recently: Taylor is already on it

MOVING = ("shipped", "in transit", "out for delivery", "on the way", "currently in",
          "preparing for delivery", "loaded on delivery vehicle", "delayed")
UNREAD = ("", "not checked", "no record yet")     # the carrier said nothing today
GONE = ("active", "delivered", "disconnected", "cancelled", "canceled", "returned")
NOT_SHIPPED = ("backordered", "pending")          # Line Status: this phone has not left yet
DID_SHIP = ("shipped", "delivered", "active")     # ...and this line's box has
AS_OF_RE = re.compile(r"\(as of (\d\d)/(\d\d)\)")

TEXT = ("Hey {first}, this is Taylor with AT&T. Your {phones} shipped already! Please check "
        "{this} and make sure someone is home or they won't drop off the {phones}! "
        "If you need help let us know.\n\n{label}: {numbers}")
TEXT_ES = ("Hola {first}, soy Taylor de AT&T. ¡{phones}! Por favor revise {this} y asegúrese "
           "de que haya alguien en casa, o no le dejarán {drop}. Si necesita ayuda, "
           "avísenos.\n\n{label}: {numbers}")


def build_text(first: str, numbers: Sequence[str], n_phones: int, lang: str) -> str:
    many, boxes = n_phones > 1, len(numbers) > 1
    nums = ", ".join(numbers)
    if lang == "es":
        return TEXT_ES.format(
            first=first, numbers=nums,
            phones="Sus teléfonos ya fueron enviados" if many else "Su teléfono ya fue enviado",
            drop="los teléfonos" if many else "el teléfono",
            this="estos números de rastreo" if boxes else "este número de rastreo",
            label="Números de rastreo" if boxes else "Número de rastreo")
    return TEXT.format(first=first, numbers=nums, phones="phones" if many else "phone",
                       this="these tracking numbers" if boxes else "this tracking number",
                       label="Tracking Numbers" if boxes else "Tracking Number")


def is_byod(row: Sequence[str], cols: Dict[str, int]) -> bool:
    return (_cell(row, cols, "Device").lower().startswith("byod")
            or _cell(row, cols, "Line Status").lower() == "byod")


def on_its_way(row: Sequence[str], cols: Dict[str, int], *, today: dt.date) -> bool:
    """The package on this line is with the carrier and not there yet."""
    line = _cell(row, cols, "Line Status").lower()
    if line in GONE:
        return False
    dd = _parse_date(_cell(row, cols, "Delivered"))
    if dd is not None and dd <= today:
        return False
    word = _cell(row, cols, "Shipping Status").lower()
    if word in UNREAD:
        return line == "shipped"
    if not word.startswith(MOVING):
        return False
    m = AS_OF_RE.search(word)
    if not m:
        return True
    if word.startswith("out for delivery"):     # yesterday's: it is there by now, or it failed
        return False
    try:
        seen = dt.date(today.year, int(m.group(1)), int(m.group(2)))
    except ValueError:
        return False
    if seen > today:                            # read in December, run in January
        seen = seen.replace(year=today.year - 1)
    return (today - seen).days <= 2


def pick_targets(header: Sequence[str], rows: Sequence[Sequence[str]],
                 sent: Dict[str, dict], *, today: dt.date) -> List[Dict]:
    """One target per order with a phone on its way whose tracking number has
    not been texted: customer, rep, numbers, phones (how many), lines."""
    from automations.nds_metrics.att_order_status import split_numbers
    cols = _hdr(header)
    for need in ("Line Status", "Line", "Customer", "Rep", "Device", "Order Date",
                 "Shipping Status", "Tracking Number"):
        if need.lower() not in cols:
            raise RuntimeError("NDS Order Log tab has no %r column -- header: %r" % (need, list(header)))
    oldest = today - dt.timedelta(days=MAX_ORDER_AGE_DAYS)
    boxes = {sent_key(_order_key(r, cols), n) for r in rows
             if _cell(r, cols, "Line Status").lower() in DID_SHIP
             for n in split_numbers(_cell(r, cols, "Tracking Number"))}
    out: Dict[str, Dict] = {}
    for row in rows:
        od = _parse_date(_cell(row, cols, "Order Date"))
        if od is None or od < oldest or is_byod(row, cols) or not on_its_way(row, cols, today=today):
            continue
        ok = _order_key(row, cols)
        new = [n for n in split_numbers(_cell(row, cols, "Tracking Number")) if sent_key(ok, n) not in sent]
        if _cell(row, cols, "Line Status").lower().startswith(NOT_SHIPPED):
            new = [n for n in new if sent_key(ok, n) not in boxes]
        if not new:
            continue
        t = out.setdefault(ok, {
            "order_key": ok, "customer": _cell(row, cols, "Customer"),
            "rep": one_day_seller("carlos-b2batt", od, _cell(row, cols, "Rep")),
            "wireless_order": _cell(row, cols, "Wireless Order #"), "dsi": _cell(row, cols, "DSI #"),
            "order_date": _cell(row, cols, "Order Date"), "numbers": [], "phones": 0, "lines": [],
            "status": _cell(row, cols, "Shipping Status") or _cell(row, cols, "Line Status")})
        t["phones"] += 1
        t["lines"].append(_cell(row, cols, "Line"))
        t["numbers"] += [n for n in new if n not in t["numbers"]]
    return list(out.values())


def sent_key(order_key: str, number: str) -> str:
    return "%s:%s" % (order_key, number)


def already_told(numbers: Sequence[str], msgs: Sequence[dict]) -> List[str]:
    """The tracking numbers that already went out in a text on Taylor's line."""
    bodies = [str(m.get("subject") or "") for m in msgs]
    return [n for n in numbers if any(n in b for b in bodies)]


def own_numbers(customer: str, phone: str, names: Dict[str, str]) -> List[str]:
    """The order's contact phone plus every number Taylor's book has under the
    customer's name ("Pat Example", "Pat Example - Line 2")."""
    def key(name: str) -> str:
        return " ".join(re.sub(r"\s*-\s*line\s*\d+\s*$", "", name, flags=re.I).lower().split())
    me = key(customer)
    nums = [RC.norm_phone(phone)] + [n for n, name in names.items() if me and key(name) == me]
    return [n for n in dict.fromkeys(nums) if n]


def texted_us(numbers: Sequence[str], msgs: Sequence[dict], today: dt.date) -> str:
    """The newest day one of these numbers texted Taylor's line if that is
    within TALKING_DAYS (local days), else ''."""
    days = []
    for m in msgs:
        if m.get("direction") != "Inbound":
            continue
        if RC.norm_phone((m.get("from") or {}).get("phoneNumber", "")) not in numbers:
            continue
        try:
            at = dt.datetime.fromisoformat(str(m.get("creationTime") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        days.append(at.astimezone().date())
    last = max(days, default=None)
    if last is None or (today - last).days > TALKING_DAYS:
        return ""
    return last.strftime("%m/%d")


def language_for(customer: str, notes: Sequence[str]) -> str:
    from automations.rc_contact_sync import spanish
    from automations.rc_contact_sync.checkin import lang_from_notes
    asked = lang_from_notes(list(notes))
    return asked if asked in ("en", "es") else spanish.language(customer)


def _load() -> Dict[str, dict]:
    """{} only when nothing was ever sent. An unreadable file stops the run:
    reading it as empty would text every customer again."""
    if not SENT_PATH.exists():
        return {}
    return json.loads(SENT_PATH.read_text(encoding="utf-8"))


def _save(state: Dict[str, dict]) -> None:
    SENT_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = SENT_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(SENT_PATH)


def _finish(failed: int, note: str, *, live: bool) -> int:
    from automations.rc_contact_sync.delivered import _rm_manifest
    fails = ["%d send(s) failed" % failed] if failed else []
    _rm_manifest(REPORT_ID, fails, dry_run=not live, note=note)
    print("[%s] %s Finished" % (REPORT_ID, "⚠" if fails else "✅"), flush=True)
    print("=== done ===", flush=True)
    return 1 if failed else 0


def run(*, live: bool = False, limit: Optional[int] = None,
        today: Optional[dt.date] = None, log=print) -> int:
    from automations.nds_metrics.order_log_tab import TAB, VANTURA_SHEET_ID
    from automations.rc_contact_sync import checkin, guest, inbox
    from automations.recruiting_report.fill import _retry, open_by_key

    today = today or dt.date.today()
    log("Shipped-phone text -- %s%s" % (today, "" if live else "  (DRY RUN)"))
    ws = open_by_key(VANTURA_SHEET_ID).worksheet(TAB)
    values = _retry(lambda: ws.get_all_values())
    if not values:
        return _finish(0, "tab empty", live=live)
    header, rows = values[0], values[1:]
    cols = _hdr(header)
    sent = _load()
    targets = pick_targets(header, rows, sent, today=today)
    held = holds(header, rows)
    notes_of: Dict[str, List[str]] = {}
    for row in rows:
        k = " ".join(_cell(row, cols, "Customer").split()).lower()
        notes_of.setdefault(k, []).extend(
            v for v in (_cell(row, cols, c) for c in ("Taylor's Notes", "Notes")) if v)
    keep = []
    for t in targets:
        t["key"] = " ".join(t["customer"].split()).lower()
        if t["key"] in held:
            log("  - %s: held -- %s" % (t["customer"], held[t["key"]]))
        else:
            keep.append(t)
    targets = keep
    log("tab: %d line(s); %d customer order(s) with a phone on its way, not texted" % (len(rows), len(targets)))
    if not targets:
        return _finish(0, "nothing newly shipped", live=live)

    customers = feed_orders(today, log=log) or guest.guest_customers(
        today - dt.timedelta(days=31), today, log=lambda *a, **k: None)
    creds = C.rc_creds()
    info = RC.token_info(creds)
    token = info["access_token"]
    RC.assert_identity(RC.identity(info), creds.get("expected_owner_id") or C.RC_OWNER_ID)
    book = RC.address_book(token, str(creds["contacts_extension_id"]))
    reps = rep_numbers(book, targets, log=log)
    from_number = taylor_number(token, log=log)
    watch_token = RC.token(creds, jwt=creds["watch_jwt"]) if creds.get("watch_jwt") else token
    msgs = inbox._messages_since(watch_token, str(creds["watch_extension_id"]),
                                 today - dt.timedelta(days=MAX_ORDER_AGE_DAYS))
    names = inbox.name_map(book)
    done = skipped = failed = 0
    preview: List[str] = []
    for t in targets[:limit] if limit else targets:
        who = titlecase_name(t["customer"]) or t["order_key"]
        told = already_told(t["numbers"], msgs)
        if told:
            log("  - %s: %s already texted to them" % (who, ", ".join(told)))
            t["numbers"] = [n for n in t["numbers"] if n not in told]
            if not t["numbers"]:
                skipped += 1
                continue
        phone, rep_phone = customer_phone(t, customers), reps.get(t["rep"])
        if not phone or not rep_phone:
            why = "no contact phone in the feed" if not phone else "no number for rep %s" % titlecase_name(t["rep"])
            log("  - %s: %s -- SKIPPED" % (who, why))
            preview.append("SKIPPED %s: %s" % (who, why))
            skipped += 1
            continue
        talked = texted_us(own_numbers(t["customer"], phone, names), msgs, today)
        if talked:
            why = "texted us %s, Taylor is already talking to them" % talked
            log("  - %s: %s -- SKIPPED" % (who, why))
            preview.append("SKIPPED %s (%s): %s" % (who, t["status"], why))
            skipped += 1
            continue
        lang = language_for(t["customer"], notes_of.get(t["key"], []))
        text = build_text(checkin.first_name(t["customer"]), t["numbers"], t["phones"], lang)
        to = [phone, rep_phone]
        line = "%s (lines %s, %s, %s) -- %s + rep %s" % (
            who, ", ".join(t["lines"]), t["status"], lang, RC.e164(phone), titlecase_name(t["rep"]))
        if not live:
            log("  [dry-run] " + line)
            preview.append("%s\n%s" % (line, text))
            done += 1
            continue
        try:
            res = RC.send_group_mms(token, from_number, to, text)
        except RC.RCError as e:
            failed += 1
            log("  x %s: %s" % (who, str(e)[:200]))
            continue
        at = dt.datetime.now().isoformat(timespec="seconds")
        for n in t["numbers"]:
            sent[sent_key(t["order_key"], n)] = {"at": at, "customer": who, "lang": lang,
                                                 "to": [RC.e164(x) for x in to], "msg_id": res.get("id")}
        _save(sent)
        done += 1
        log("  + " + line)
        time.sleep(6)            # the delivered text's pacing
    note = "%d %s, %d skipped, %d failed" % (done, "texted" if live else "previewed", skipped, failed)
    log("shipped texts: " + note)
    if not live and preview:
        from automations.rc_contact_sync.status_probe import _upload_bytes
        _upload_bytes("\n\n".join(preview).encode(), PREVIEW_TAB, log=log)
    return _finish(failed, note, live=live)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="rc_shipped_text",
                                 description="Group-text the tracking number the morning a phone ships.")
    ap.add_argument("--live", action="store_true", help="send (default: preview)")
    ap.add_argument("--dry-run", action="store_true", help="preview even with --live")
    ap.add_argument("--limit", type=int, default=None, help="only the first N customers")
    ap.add_argument("--date", default=None, metavar="YYYY-MM-DD", help="'today' (default: today)")
    ap.add_argument("--start", default=None, metavar="YYYY-MM-DD",
                    help="--live sends nothing before this day (so arming the job can't fire it the same day)")
    a = ap.parse_args(argv)
    live = a.live and not a.dry_run
    if live and a.start and dt.date.today() < dt.date.fromisoformat(a.start):
        print("not sending before %s" % a.start)
        return _finish(0, "starts %s" % a.start, live=live)
    return run(live=live, limit=a.limit,
               today=dt.date.fromisoformat(a.date) if a.date else None)


if __name__ == "__main__":
    from automations.rc_contact_sync.unread_guard import guarded
    raise SystemExit(guarded(main))
