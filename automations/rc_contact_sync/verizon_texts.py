"""Verizon customer texts from Taylor's RingCentral line -- ONE GROUP text per
customer: the customer + their sales rep + Nico.

Carlos 2026-12-06: "tomorrow text all verizon customers with an approval date
of 11/17 and forward saying 'Hey X, this is Taylor with Verizon! just checking
in has everything been good with your service?' include the reps in the group
text. include nico in every text message. also if anyone has an activation
date but not approval within the last 35 days and they havent been canceled
text them saying 'Hey X, this is taylor with verizon. Your phones should have
shipped/ delivered. Do you need any help activating them?' include the sales
rep and nico."

WHO (off the "Verizon Order Log" tab on the Vantura Master, columns by header;
one customer = one Order #, since Credico names are "First I." and repeat):
  checkin  -- a line on the order has an Approval Date on/after
              --approved-since (default 2026-11-17) and at least one line on
              the order is still Active (a cancelled / disconnected-only order
              gets nothing).
  activate -- NO line on the order has an Approval Date, and a line has an
              Activation Date in the last ACTIVATE_DAYS days with no Cancel
              Date and a Line Status that is not Cancelled.
  Either kind skips an order whose Notes say DO NOT TEXT / HOLD TEXTS or whose
  Being worked on is "Not saveable", and an order already texted that kind.

THE NUMBER: the order's first live line that has a Phone # (the tab fills it
from Credico's weekly fee file, so the newest orders may have none yet ->
SKIPPED, logged). Two orders on one number get one text.

THE GROUP: customer + rep + Nico. Rep and Nico phones come from the same
places the wrap-up uses (Taylor's book, alphaletegp contacts, the Vantura
Daily Update). No rep number -> SKIPPED (never a text without the rep).

SAFETY RAILS: DRY RUN by default (every recipient printed); --live sends.
State per kind (rc_verizon_<kind>_sent.json) saved after each send, so a
re-run never texts anyone twice. --only-on DATE makes a scheduled entry a
no-op on any other day.

    python -m automations.rc_contact_sync.verizon_texts                  # dry run, both kinds
    python -m automations.rc_contact_sync.verizon_texts --kind checkin --live
    lucy rerun rc_verizon_texts --dry-run

Python 3.9-safe.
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

from automations.rc_contact_sync import config as C
from automations.rc_contact_sync import ringcentral as RC

REPORT_ID = "rc_verizon_texts"
SHEET_ID = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"   # Vantura Master
TAB = "Verizon Order Log"
NICO = "Nico Murrugarra"
APPROVED_SINCE = dt.date(2026, 11, 17)
ACTIVATE_DAYS = 35
KINDS = {
    "checkin": "Hey {first}, this is Taylor with Verizon! Just checking in, "
               "has everything been good with your service?",
    "activate": "Hey {first}, this is Taylor with Verizon. Your phones should "
                "have shipped/delivered. Do you need any help activating them?",
}
HOLD_WORDS = ("do not text", "hold texts")
NOT_SAVEABLE = "not saveable"


def _date(s: str) -> Optional[dt.date]:
    s = (s or "").strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%m/%d/%y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    return None


def first_name(customer: str) -> str:
    w = (customer or "").strip().split()
    return w[0][:1].upper() + w[0][1:].lower() if w else ""


def _live(line: Dict[str, str]) -> bool:
    st = (line.get("Line Status") or "").lower()
    return not (line.get("Cancel Date") or "").strip() and "cancel" not in st and "disconnect" not in st


def pick_targets(rows: Sequence[Dict[str, str]], today: dt.date,
                 approved_since: dt.date = APPROVED_SINCE) -> Dict[str, List[Dict]]:
    """{kind: [{order, customer, first, rep, phone, why}]} -- phone may be ''."""
    orders: Dict[str, List[Dict[str, str]]] = {}
    for r in rows:
        o = (r.get("Order #") or "").strip()
        if o:
            orders.setdefault(o, []).append(r)
    out: Dict[str, List[Dict]] = {k: [] for k in KINDS}
    for o, lines in orders.items():
        notes = " ".join((ln.get("Notes") or "") for ln in lines).lower()
        if any(w in notes for w in HOLD_WORDS):
            continue
        if any(NOT_SAVEABLE in (ln.get("Being worked on") or "").lower() for ln in lines):
            continue
        approvals = [d for d in (_date(ln.get("Approval Date", "")) for ln in lines) if d]
        kind, why = "", ""
        if any(d >= approved_since for d in approvals):
            if any(_live(ln) and (ln.get("Line Status") or "").strip().lower() == "active" for ln in lines):
                kind, why = "checkin", "approved %s" % max(approvals).strftime("%m/%d")
        elif not approvals:
            acts = [_date(ln.get("Activation Date", "")) for ln in lines if _live(ln)]
            acts = [d for d in acts if d and today - dt.timedelta(days=ACTIVATE_DAYS) <= d <= today]
            if acts:
                kind, why = "activate", "activation %s, no approval" % max(acts).strftime("%m/%d")
        if not kind:
            continue
        live_first = sorted(lines, key=lambda ln: (not _live(ln),))
        phone = next((RC.norm_phone(ln.get("Phone #", "")) for ln in live_first
                      if RC.norm_phone(ln.get("Phone #", ""))), "")
        out[kind].append({"order": o, "customer": lines[0].get("Customer", "").strip(),
                          "first": first_name(lines[0].get("Customer", "")),
                          "rep": lines[0].get("Rep", "").strip(), "phone": phone,
                          "why": why})
    return out


def read_tab() -> List[Dict[str, str]]:
    from automations.recruiting_report.fill import _retry, open_by_key
    v = _retry(open_by_key(SHEET_ID).worksheet(TAB).get_all_values)
    if not v:
        return []
    hdr = [h.strip() for h in v[0]]
    return [dict(zip(hdr, r)) for r in v[1:]]


def _state_path(kind: str):
    return C.CONFIG_DIR / ("rc_verizon_%s_sent.json" % kind)


def _load_sent(kind: str) -> Dict[str, dict]:
    try:
        return json.loads(_state_path(kind).read_text())
    except (OSError, ValueError):
        return {}


def _save_sent(kind: str, state: Dict[str, dict]) -> None:
    p = _state_path(kind)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(p)


def resolve_phones(names: List[str], log=print) -> Dict[str, str]:
    """{name: phone} -- the wrap-up's three sources, in its order."""
    from automations.rc_contact_sync import wrapup as W
    creds = C.rc_creds()
    token = RC.token_info(creds)["access_token"]
    book = RC.address_book(token, str(creds["contacts_extension_id"]))
    found = W.resolve_reps(book, names, log=log)
    for resolver in (W.resolve_reps_google, W.resolve_reps_daily_update):
        left = [n for n in names if not found.get(n)]
        if not left:
            break
        try:
            found.update({k: v for k, v in resolver(left, log=log).items() if v})
        except Exception as e:  # noqa: BLE001
            log("  (%s failed: %s: %s)" % (resolver.__name__, type(e).__name__, str(e)[:120]))
    return found


def run(*, live: bool = False, kinds: Sequence[str] = tuple(KINDS),
        approved_since: dt.date = APPROVED_SINCE, limit: Optional[int] = None,
        today: Optional[dt.date] = None, log=print) -> int:
    today = today or dt.date.today()
    log("Verizon texts (%s) -- %s%s" % (", ".join(kinds), today, "" if live else "  (DRY RUN)"))
    targets = pick_targets(read_tab(), today, approved_since)
    reps = sorted({t["rep"] for k in kinds for t in targets[k]} | {NICO})
    phones = resolve_phones(reps, log=log)
    nico = phones.get(NICO, "")
    if not nico:
        log("✗ no phone for %s -- nothing sent (every text must include him)" % NICO)
        return 1
    creds = C.rc_creds()
    info = RC.token_info(creds)
    token = info["access_token"]
    RC.assert_identity(RC.identity(info), creds.get("expected_owner_id") or C.RC_OWNER_ID)
    from_number = RC.sender_number(token)
    failed = 0
    used_numbers = set()
    for kind in kinds:
        state = _load_sent(kind)
        sent = skipped = 0
        log("\n=== %s: %d customer(s) ===" % (kind, len(targets[kind])))
        for t in targets[kind]:
            who = "%s (order %s, rep %s, %s)" % (t["customer"], t["order"], t["rep"], t["why"])
            if t["order"] in state:
                log("  – %s: already texted %s" % (who, state[t["order"]].get("at", "")))
                continue
            if not t["phone"]:
                log("  – SKIPPED %s: no Phone # on the tab yet" % who)
                skipped += 1
                continue
            if t["phone"] in used_numbers:
                log("  – %s: number already texted this run" % who)
                continue
            rep_phone = phones.get(t["rep"], "")
            if not rep_phone:
                log("  – SKIPPED %s: no phone for the rep" % who)
                skipped += 1
                continue
            if RC.norm_phone(t["phone"]) in {RC.norm_phone(rep_phone), RC.norm_phone(nico)}:
                log("  – SKIPPED %s: the customer number is the rep's / Nico's own" % who)
                skipped += 1
                continue
            if limit is not None and sent >= limit:
                break
            text = KINDS[kind].format(first=t["first"] or "there")
            to = [t["phone"]] + [n for n in (rep_phone, nico) if RC.norm_phone(n) != RC.norm_phone(t["phone"])]
            to = list(dict.fromkeys(RC.norm_phone(n) for n in to))
            if not live:
                log("  [dry-run] %s -> %s | %s" % (who, " + ".join(RC.e164(n) for n in to), text))
                sent += 1
                used_numbers.add(t["phone"])
                continue
            try:
                res = RC.send_group_mms(token, from_number, to, text)
                state[t["order"]] = {"at": dt.datetime.now().isoformat(timespec="seconds"),
                                     "to": [RC.e164(n) for n in to], "msg_id": res.get("id")}
                _save_sent(kind, state)
                used_numbers.add(t["phone"])
                sent += 1
                log("  + %s" % who)
                time.sleep(6)
            except RC.RCError as e:
                failed += 1
                log("  ✗ %s: %s" % (who, str(e)[:200]))
        log("%s: %d %s, %d skipped" % (kind, sent, "sent" if live else "would send", skipped))
    print("=== done ===", flush=True)
    return 1 if failed else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="rc_verizon_texts", description=__doc__.split("\n")[0])
    ap.add_argument("--kind", choices=sorted(KINDS), action="append",
                    help="one kind only (repeatable); default both")
    ap.add_argument("--approved-since", default=APPROVED_SINCE.isoformat(), metavar="YYYY-MM-DD")
    ap.add_argument("--live", action="store_true", help="send (default: dry run)")
    ap.add_argument("--dry-run", action="store_true", help="outranks --live")
    ap.add_argument("--limit", type=int, help="at most N sends per kind")
    ap.add_argument("--only-on", default="", metavar="YYYY-MM-DD",
                    help="do nothing unless today is this date (one-off schedule)")
    a = ap.parse_args(argv)
    # a --dry-run is a preview: it runs any day (the queue appends base_args)
    if a.only_on and not a.dry_run and dt.date.today().isoformat() != a.only_on:
        print("only runs on %s -- today is %s, nothing to do" % (a.only_on, dt.date.today()))
        return 0
    return run(live=a.live and not a.dry_run, kinds=a.kind or tuple(KINDS),
               approved_since=dt.date.fromisoformat(a.approved_since), limit=a.limit)


if __name__ == "__main__":
    from automations.rc_contact_sync.unread_guard import guarded
    raise SystemExit(guarded(main))
