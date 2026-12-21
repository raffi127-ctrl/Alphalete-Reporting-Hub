"""Send the D2D wrap-up to the guest customers nobody texted — one GROUP
thread per customer: Taylor's line + the SALES REP + the customer.

Carlos 2026-10-08, in order:
  * "with the people who haven't been texted can you start a group text and
    send them what we're suppose to send them?"
  * "dont send one big thread. send an indivudal group with taylor (which is
    the number you're texting from) the sales rep, and the customer"
  * the content is the #alphalete-gp-sales "D2D Wrap Up" canvas (canvas id
    F095EC26XHQ), read off Slack 2026-10-08 — the bullet list below plus the
    'THANK YOU FOR CHOOSING AT&T' flyer image.
  * "reps numbers should be in the contact list" — Taylor's RingCentral
    address book, resolved by name at run time (the same unique-hit-only
    matcher the roster uses everywhere else; REP_PHONE_OVERRIDES wins).

FILLED PER CUSTOMER, from Raf's SaraPlus export (the raf_guest envelope):
  Order #  <- 'Wireless Order #'   (the 99-… number the canvas shows)
  BAN #    <- 'Wireless Acct #'
  PIN      <- NOT in SaraPlus. The line reads "your rep will confirm your
              4-digit PIN here" until Carlos names a source — the rep is in
              the thread, so the thread is where it lands either way.

FLYER: attached when resources/rc_contact_sync/wrapup_flyer.png exists in
the repo; otherwise the text goes alone and the preview says so.

SAFETY RAILS, because this one texts CUSTOMERS:
  * DRY RUN by default — prints every message, every recipient pair, and
    every rep it could not resolve. --live sends.
  * one state file (rc-wrapup-sent.json): a customer is texted ONCE, ever.
    Re-runs, crashes and double-schedules are all absorbed by it.
  * a customer whose rep can't be resolved is SKIPPED and listed — never
    sent half a group.

    python -m automations.rc_contact_sync.wrapup                              # preview yesterday
    python -m automations.rc_contact_sync.wrapup --since 2026-09-29 --find-reps
    python -m automations.rc_contact_sync.wrapup --live                       # the daily run (scheduled)
    python -m automations.rc_contact_sync.wrapup --since 2026-09-29 --live    # backfill a window
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from automations.shared.name_case import titlecase_name
from automations.rc_contact_sync import config as C
from automations.rc_contact_sync import ported
from automations.rc_contact_sync import ringcentral as RC

REPO_ROOT = Path(__file__).resolve().parents[2]
# Fetched once per machine by --fetch-flyer (the config area, not the repo,
# so a binary never has to ride through git); the repo path is the fallback
# in case someone commits it instead.
FLYER_PATH = C.CONFIG_DIR / "wrapup_flyer.png"
FLYER_REPO_PATH = REPO_ROOT / "resources" / "rc_contact_sync" / "wrapup_flyer.png"
# The flyer image inside the #alphalete-gp-sales "D2D Wrap Up" canvas
# (canvas F095EC26XHQ), read off Slack 2026-10-08.
FLYER_FILE_ID = "F0C7C8MAHHD"
SENT_PATH = C.CONFIG_DIR / "rc-wrapup-sent.json"
TODO_URL = ("https://drive.google.com/file/d/"
            "10_l7f3VaQ2pjPuHTFR98_3fDsLjo1qtc/view")

# SaraPlus rep spelling -> a phone, when the address book can't answer.
REP_PHONE_OVERRIDES: Dict[str, str] = {
    # 2026-11-09: in none of the three lists any more (Taylor's book, the
    # alphaletegp contacts, the Daily Update) though he still sells -- Vanessa
    # Medina's delivered text skipped. The number is his: from this line he
    # texted "This is Aaron from ATnT" in a customer thread on 11/7. Carlos:
    # "find aarons phone number". Drop this once Taylor re-adds his contact.
    "Aaron De La Torre": "401-255-1487",
}

# Carlos 2026-11-27: "on the texts we should always say this 'this is Taylor
# with AT&T'".
TEMPLATE = """Hi {first}, this is Taylor with AT&T, your VIP Support Manager. Thank you for choosing AT&T! Here's your order wrap-up — your sales rep {rep} and I are both in this thread for anything you need.

• Order # {order}
• BAN # {ban}
• 4 Digit PIN # — {pin}
• Track Order: att.com/orders/checkmyorder
• Activate Phones: att.com/activations/activatewireless
• Trade-In: nextqr.com/tradein-nds
• Taylor VIP Manager - 945-337-2199
• ATT To-Do List: {todo}"""

PIN_FALLBACK = "your rep will confirm your 4-digit PIN here"
ORDER_FALLBACK = "(coming — rep will confirm)"

# The same wrap-up in Spanish, for customers with a Spanish name
# (Carlos 2026-11-09: "if a customer has a spanish name we need to start
# sending the texts in spanish"). spanish.language() decides.
TEMPLATE_ES = """Hola {first}, soy Taylor de AT&T, su gerente de soporte VIP. ¡Gracias por elegir AT&T! Aquí está el resumen de su pedido — su representante de ventas {rep} y yo estamos en este chat para lo que necesite.

• Orden # {order}
• BAN # {ban}
• PIN de 4 dígitos — {pin}
• Rastrear su pedido: att.com/orders/checkmyorder
• Activar teléfonos: att.com/activations/activatewireless
• Trade-In (entrega de su equipo): nextqr.com/tradein-nds
• Taylor, Gerente VIP - 945-337-2199
• Lista de pasos de AT&T: {todo}"""

PIN_FALLBACK_ES = "su representante le confirmará su PIN de 4 dígitos aquí"
ORDER_FALLBACK_ES = "(en camino — su representante lo confirmará)"
# Taylor's VIP line as the canvas publishes it — the send-from when the API
# can't be asked (no ReadAccounts scope on this app).
TAYLOR_SMS_NUMBER = "945-337-2199"


# --- pieces -------------------------------------------------------------------

def _load_sent() -> Dict[str, dict]:
    try:
        return json.loads(SENT_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def _save_sent(state: Dict[str, dict]) -> None:
    SENT_PATH.parent.mkdir(parents=True, exist_ok=True)
    SENT_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _contact_name(c: dict) -> str:
    return " ".join(x for x in (c.get("firstName"), c.get("lastName")) if x)


def _contact_phone(c: dict) -> str:
    for k in ("mobilePhone", "businessPhone", "homePhone", "otherPhone"):
        if c.get(k):
            return str(c[k])
    return ""


def resolve_reps(book: List[dict], rep_names: List[str],
                 log=print) -> Dict[str, str]:
    """{SaraPlus rep spelling: phone} off Taylor's address book — the same
    three-pass unique-hit matcher the roster rides everywhere; an ambiguous
    or missing rep stays unresolved and their customers are SKIPPED."""
    from automations.total_knocks import guests
    from automations.total_knocks.pull import COL_REP

    rows = [{COL_REP: _contact_name(c)} for c in book]
    claimed, missing = guests.match_rows(rows, rep_names)
    out: Dict[str, str] = {}
    for i, rep in claimed.items():
        phone = _contact_phone(book[i])
        if phone:
            out[rep] = phone
        else:
            missing.append(rep)
    for rep, phone in REP_PHONE_OVERRIDES.items():
        out[rep] = phone
    for rep in sorted(set(missing) - set(out)):
        log("  ✗ no number for rep %r in the contact list — their "
            "customers will be skipped" % rep)
    return out


def resolve_reps_google(rep_names: List[str], log=print) -> Dict[str, str]:
    """{rep: phone} off alphaletegp@gmail.com's Google Contacts — Carlos
    2026-10-08: "you have access to the alphaletegp contact list. you add my
    new starts on there" (vantura_contacts_sync is the writer; this is the
    read-back). Display names carry "(CAMPAIGN)" suffixes, so parentheticals
    are stripped before the same unique-hit matcher runs. Rep numbers also
    live on OwnerVille if this list ever goes stale."""
    from automations.fiber_owners_distro import contacts_write as cw
    from automations.total_knocks import guests
    from automations.total_knocks.pull import COL_REP
    from automations.vantura_contacts_sync.run import _strip_parens

    svc = cw._service("alphaletegp")
    people: List[Dict[str, str]] = []
    page = None
    while True:
        resp = cw._retry(lambda t=page: svc.people().connections().list(
            resourceName="people/me", personFields="names,phoneNumbers",
            pageSize=1000, pageToken=t).execute())
        for p in resp.get("connections", []) or []:
            name = (p.get("names") or [{}])[0].get("displayName", "")
            phone = ""
            for ph in (p.get("phoneNumbers") or []):
                if ph.get("value"):
                    phone = ph["value"]
                    break
            if name and phone:
                people.append({"name": _strip_parens(name), "phone": phone})
        page = resp.get("nextPageToken")
        if not page:
            break
    log("alphaletegp contacts: %d with a number" % len(people))
    rows = [{COL_REP: p["name"]} for p in people]
    claimed, missing = guests.match_rows(rows, rep_names)
    out = {rep: people[i]["phone"] for i, rep in claimed.items()}
    for rep in missing:
        log("  ✗ %r not in the alphaletegp contact list either" % rep)
    return out


def resolve_reps_daily_update(rep_names: List[str], log=print) -> Dict[str, str]:
    """{rep: phone} off the Vantura Master's Daily Update — the sheet the
    alphaletegp contact sync itself reads, so it's the freshest copy of a
    rep's number (found Aaron De La Torre + Rodolfo Bazan here on 2026-10-08
    when both contact lists missed them)."""
    from automations.recruiting_report import fill as _fill
    from automations.total_knocks import guests
    from automations.total_knocks.pull import COL_REP
    from automations.vantura_contacts_sync.run import (
        DU_TAB, SHEET_ID, _strip_parens, du_resolve)

    du = _fill._client().open_by_key(SHEET_ID).worksheet(DU_TAB).get_all_values()
    lay = du_resolve(du[0] if du else [])
    people = []
    for r in du[2:]:
        if len(r) <= lay["phone"]:
            continue
        name = _strip_parens(r[lay["name"]]).strip()
        phone = str(r[lay["phone"]]).strip()
        if name and phone:
            people.append({"name": name, "phone": phone})
    rows = [{COL_REP: p["name"]} for p in people]
    claimed, missing = guests.match_rows(rows, rep_names)
    out = {rep: people[i]["phone"] for i, rep in claimed.items()}
    for rep in missing:
        log("  ✗ %r not on the Daily Update either" % rep)
    return out


def guest_fields(since: dt.date, until: dt.date, log=print) -> List[Dict]:
    """The guest customers — guest_customers() already carries the flyer's
    fill-ins (wireless_order, ban) and the card's alt_phones."""
    from automations.rc_contact_sync import guest

    return guest.guest_customers(since, until, log=lambda *a, **k: None)


def build_text(cust: Dict) -> str:
    """The wrap-up for this customer, in Spanish when the name is Spanish."""
    from automations.rc_contact_sync import spanish
    es = spanish.language(cust["customer_name"]) == "es"
    first = titlecase_name(RC.split_name(cust["customer_name"])[0]) or ("" if es else "there")
    tmpl = TEMPLATE_ES if es else TEMPLATE
    if es and not first:
        tmpl = tmpl.replace("Hola {first}, soy", "Hola, soy")
    fallback = ORDER_FALLBACK_ES if es else ORDER_FALLBACK
    return tmpl.format(
        first=first,
        rep=titlecase_name(cust["rep"]),
        order=cust.get("wireless_order") or fallback,
        ban=cust.get("ban") or fallback,
        pin=PIN_FALLBACK_ES if es else PIN_FALLBACK,
        todo=TODO_URL)


def fetch_flyer(file_id: str = FLYER_FILE_ID, log=print) -> int:
    """Download the canvas's flyer image from Slack to FLYER_PATH, with the
    metrics user token (it can read what the user can see; url_private needs
    the same bearer)."""
    import requests as _rq

    from automations.shared import slack_metrics_post as smp

    cli = smp._client()
    info = cli.files_info(file=file_id)
    f = info["file"]
    url = f.get("url_private_download") or f.get("url_private")
    r = _rq.get(url, headers={"Authorization": "Bearer %s" % cli.token},
                timeout=60)
    r.raise_for_status()
    data = r.content
    if not data[:4] in (b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1"):
        log("downloaded %d bytes but it does not look like an image "
            "(mimetype %r) — NOT saved" % (len(data), f.get("mimetype")))
        return 1
    FLYER_PATH.parent.mkdir(parents=True, exist_ok=True)
    FLYER_PATH.write_bytes(data)
    log("flyer %r (%s, %s bytes) -> %s"
        % (f.get("name"), f.get("mimetype"), "{:,}".format(len(data)),
           FLYER_PATH))
    if len(data) > 1_000_000:
        log("NOTE: over ~1MB — MMS carriers cap near 1.5MB total; if sends "
            "bounce, downscale this file")
    print("=== done ===", flush=True)
    return 0


def _manifest(failed: List[str], *, dry_run: bool, note: str = "") -> None:
    """The orchestrator's verify step reads this (verify.type = manifest)."""
    try:
        from automations.shared import run_manifest as _rm
        _rm.write_manifest("rc_wrapup", failed=failed, kind="part", note=note,
                           dry_run=dry_run)
    except Exception as e:  # noqa: BLE001
        print("  (manifest not written: %s: %s)" % (type(e).__name__, str(e)[:120]))


# --- the run ------------------------------------------------------------------

def run(since: dt.date, until: dt.date, *, live: bool = False,
        find_reps_only: bool = False, limit: Optional[int] = None,
        log=print) -> int:
    log("D2D wrap-up sender — %s..%s%s"
        % (since, until, "" if live else "  (DRY RUN)"))

    customers = guest_fields(since, until, log=log)
    creds = C.rc_creds()
    info = RC.token_info(creds)
    token = info["access_token"]
    me = RC.identity(info)
    RC.assert_identity(me, creds.get("expected_owner_id") or C.RC_OWNER_ID)
    contacts_ext = str(creds["contacts_extension_id"])
    watch_ext = str(creds["watch_extension_id"])
    watch_token = token
    if creds.get("watch_jwt"):
        watch_token = RC.token(creds, jwt=creds["watch_jwt"])

    msgs = RC.sms_since(watch_token, watch_ext, since)
    # All the numbers we know for the customer (card numbers ride in via
    # the envelope's alt_phones when the Lucy 1 pull has harvested them),
    # plus the order's own long digit strings — reps don't always text the
    # primary number (Carlos 2026-10-08).
    missing = [c for c in customers
               if not RC.texted_any(
                   msgs,
                   [c["phone"]] + list(c.get("alt_phones") or []),
                   [c.get("customer_name", ""), c.get("business", "")],
                   [c.get("wireless_order", ""), c.get("ban", "")])]
    log("%d customer(s) in window, %d never messaged"
        % (len(customers), len(missing)))

    book = RC.address_book(token, contacts_ext)
    rep_names = sorted({c["rep"] for c in missing})
    reps = resolve_reps(book, rep_names, log=log)
    # Taylor's RC book answered 0 of 10 on the first run (it holds the
    # CUSTOMERS this pipeline adds, not the crew) — the alphaletegp Google
    # contact list is where Carlos's new starts actually live.
    for source, resolver in (("alphaletegp contacts", resolve_reps_google),
                             ("Vantura Daily Update",
                              resolve_reps_daily_update)):
        unresolved = [r for r in rep_names if r not in reps]
        if not unresolved:
            break
        try:
            for rep, phone in resolver(unresolved, log=log).items():
                reps.setdefault(rep, phone)
                log("  rep %r resolved via %s" % (rep, source))
        except Exception as e:  # noqa: BLE001
            log("  (%s lookup failed: %s: %s)"
                % (source, type(e).__name__, str(e)[:160]))
    if find_reps_only:
        for rep, phone in sorted(reps.items()):
            log("  %-28s %s" % (titlecase_name(rep), phone))
        # For every rep the book could NOT answer, show what it holds that
        # shares a name token — the 0-of-21 run (2026-10-08) needs eyes on
        # whether the reps are in there under other spellings or not at all.
        unresolved = [r for r in rep_names if r not in reps]
        if unresolved:
            log("--- near matches for the unresolved (%d contact(s) in "
                "the book) ---" % len(book))
            toks = {w.lower() for r in unresolved for w in r.split()
                    if len(w) >= 4}
            hits = 0
            for c in book:
                name = _contact_name(c)
                if any(t in name.lower() for t in toks):
                    log("  book: %-30s %s" % (name, _contact_phone(c) or
                                              "(no phone)"))
                    hits += 1
                    if hits >= 25:
                        log("  … (capped at 25)")
                        break
            if not hits:
                log("  (nothing in the book shares a name token with them)")
        print("=== done ===", flush=True)
        return 0

    # Asking the API for the line needs the ReadAccounts scope this app
    # doesn't have (CMN-401 on the first live try, 2026-10-08) — so the
    # canvas's published number is the authority and the API is a bonus.
    try:
        from_number = RC.sender_number(token)
    except RC.RCError as e:
        from_number = TAYLOR_SMS_NUMBER
        log("phone-number endpoint unavailable (%s) — using the canvas's %s"
            % (str(e)[:80], from_number))
    log("sending from %s (Taylor's line)" % from_number)

    flyer = None
    for p in (FLYER_PATH, FLYER_REPO_PATH):
        if p.exists():
            flyer = ("wrapup_flyer.png", p.read_bytes(), "image/png")
            log("flyer attached: %s (%s bytes)"
                % (p, "{:,}".format(len(flyer[1]))))
            break
    if flyer is None:
        log("NO FLYER at %s — text goes alone (run --fetch-flyer first)"
            % FLYER_PATH)

    sent_state = _load_sent()
    sent = skipped = failed = 0
    failed_names: List[str] = []
    preview: List[str] = []   # dry run: the whole plan, uploaded for the mini
    if limit:
        missing = missing[:limit]
    for cust in missing:
        key = "%s:%s" % (cust["day"], cust["order_id"])
        who = titlecase_name(cust["customer_name"]) or cust["order_id"]
        if key in sent_state:
            log("  – %s: wrap-up already sent %s"
                % (who, sent_state[key].get("at", "")))
            continue
        rep_phone = reps.get(cust["rep"])
        if not rep_phone:
            log("  – %s: rep %r unresolved — SKIPPED"
                % (who, titlecase_name(cust["rep"])))
            skipped += 1
            continue
        text = build_text(cust)
        # 12/21: a port order whose account phone is none of the ported
        # numbers -> the ported numbers get it too (ported.py)
        extra = ported.extra_numbers(cust["phone"], cust.get("lines") or [])
        to = ported.recipients(cust["phone"], extra, rep_phone)
        also = "".join(" + %s (ported)" % RC.e164(n) for n in extra)
        if not live:
            log("  [dry-run] group: %s (customer)%s + %s (%s)\n%s\n"
                % (RC.e164(cust["phone"]), also, RC.e164(rep_phone),
                   titlecase_name(cust["rep"]),
                   "\n".join("      " + ln for ln in text.split("\n"))))
            preview.append("GROUP %s | %s (customer %s%s) + %s (rep %s)\n%s"
                           % (cust["day"], who, RC.e164(cust["phone"]), also,
                              RC.e164(rep_phone), titlecase_name(cust["rep"]),
                              text))
            sent += 1
            continue
        try:
            res = RC.send_group_mms(token, from_number, to, text,
                                    attachment=flyer)
            sent_state[key] = {"at": dt.datetime.now().isoformat(
                timespec="seconds"), "to": [RC.e164(n) for n in to],
                "msg_id": res.get("id")}
            _save_sent(sent_state)
            sent += 1
            log("  + %s — group with %s" % (who, titlecase_name(cust["rep"])))
            time.sleep(6)   # polite pacing; RC business SMS is ~40-60/min
        except RC.RCError as e:
            failed += 1
            failed_names.append(who)
            log("  ✗ %s: %s" % (who, str(e)[:200]))
    log("wrap-ups: %d %s, %d skipped (no rep number), %d failed"
        % (sent, "sent" if live else "previewed", skipped, failed))
    _manifest(failed_names, dry_run=not live,
              note="%d sent, %d skipped" % (sent, skipped))
    if not live:
        # the full plan, retrievable whole on the mini (the Result cell
        # truncates; this doesn't): sp_order_log's base64-tab relay.
        try:
            from automations.rc_contact_sync.status_probe import _upload_bytes
            head = ("flyer: %s\nfrom: %s\n\n"
                    % ("yes" if flyer else "NO — text only", from_number))
            _upload_bytes((head + "\n\n====\n\n".join(preview)).encode(),
                          "Wrapup Preview", log=log)
        except Exception as e:  # noqa: BLE001
            log("  (preview upload failed: %s: %s)"
                % (type(e).__name__, str(e)[:120]))
    print("=== done ===", flush=True)
    return 1 if failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="rc_wrapup",
        description="Group-text the D2D wrap-up (Taylor + rep + customer) to "
                    "the guest customers nobody texted.")
    ap.add_argument("--since", default=None, metavar="YYYY-MM-DD",
                    help="start of the sale-day window; default: yesterday "
                         "(the daily run -- Carlos 2026-11-04: post who "
                         "didn't send the wrap-up, then send it)")
    ap.add_argument("--until", default=None, metavar="YYYY-MM-DD",
                    help="default: yesterday")
    ap.add_argument("--live", action="store_true",
                    help="actually send (default: print every message)")
    ap.add_argument("--dry-run", action="store_true",
                    help="preview even when --live is present (the "
                         "scheduler's base_args carry --live; `lucy rerun "
                         "rc_wrapup --dry-run` previews)")
    ap.add_argument("--find-reps", action="store_true",
                    help="only resolve + print the reps' numbers")
    ap.add_argument("--limit", type=int, default=None,
                    help="only the first N (for a careful first --live)")
    ap.add_argument("--fetch-flyer", action="store_true",
                    help="only download the canvas flyer image to the "
                         "config area, then exit")
    args = ap.parse_args(argv)
    if args.fetch_flyer:
        return fetch_flyer()
    until = (dt.date.fromisoformat(args.until) if args.until
             else C.yesterday())
    since = dt.date.fromisoformat(args.since) if args.since else until
    live = args.live and not args.dry_run
    return run(since, until, live=live, find_reps_only=args.find_reps,
               limit=args.limit)


if __name__ == "__main__":
    from automations.rc_contact_sync.unread_guard import guarded
    raise SystemExit(guarded(main))
