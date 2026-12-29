"""Cancel/disconnect feedback outreach — daily run.

  python -m automations.cancel_feedback.run                 # DRY RUN, Rafael's office only
  python -m automations.cancel_feedback.run --scope full    # DRY RUN, whole captainship
  python -m automations.cancel_feedback.run --live          # SEND (Rafael's office)
  python -m automations.cancel_feedback.run --scope full --live
  python -m automations.cancel_feedback.run --scope full --from-date 2026-11-01   # DRY RUN, whole month
  python -m automations.cancel_feedback.run --scope full --from-date 2026-11-01 --live   # SEND the month
  python -m automations.cancel_feedback.run --collect-responses        # read + log replies
  python -m automations.cancel_feedback.run --cancel-csv c.csv --disconnect-csv d.csv  # offline

A date RANGE (--from-date [--to-date]) sweeps every status date in the window in
ONE pull; the once-per-customer ledger + opt-out list still apply, so a range
re-run never re-texts anyone already contacted. --to-date defaults to today.

DRY RUN is the default — it prints exactly who would be texted and the rendered
message, and sends nothing. Preview Rafael Hidalgo's office, then --scope full.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import time
from collections import Counter
from typing import Dict, List, Optional, Tuple

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:                                          # noqa: BLE001
    pass

from automations.cancel_feedback import config as C
from automations.cancel_feedback import source
from automations.cancel_feedback import log as flog

REPORT_ID = "cancel_feedback"


def _within_quiet_hours(now: Optional[dt.datetime] = None) -> bool:
    h = (now or dt.datetime.now()).hour
    start, end = C.QUIET_HOURS
    return start <= h < end


def select_recipients(customers: List[dict], texted: set, opted: set
                      ) -> Tuple[List[dict], List[Tuple[dict, str]]]:
    """Split the gathered customers into (to_text, skipped-with-reason),
    honoring the once-per-customer ledger and the opt-out list."""
    to_text: List[dict] = []
    skipped: List[Tuple[dict, str]] = []
    for c in customers:
        if c["phone"] in opted:
            skipped.append((c, "opted-out"))
        elif C.ONE_TEXT_PER_CUSTOMER and c["phone"] in texted:
            skipped.append((c, "already-texted"))
        else:
            to_text.append(c)
    return to_text, skipped


def run(scope: str = "test", day: Optional[dt.date] = None, *,
        window: Optional[Tuple[dt.date, dt.date]] = None, dry_run: bool = True,
        cancel_csv=None, disconnect_csv=None, log=print) -> int:
    day = day or C.yesterday()
    owners = C.owners_for_scope(scope)
    when = ("day=%s" % day) if not window else ("range=%s..%s" % window)
    log("Cancel feedback — scope=%s (%d office%s), %s%s"
        % (scope, len(owners), "" if len(owners) == 1 else "s", when,
           "  (DRY RUN)" if dry_run else ""))

    customers = source.gather(day, owners=owners, window=window, cancel_csv=cancel_csv,
                              disconnect_csv=disconnect_csv, log=log)
    if not customers:
        log("no cancels/disconnects for %s in scope — nothing to do" % day)
        return 0

    texted = flog.already_texted_phones(log=log)
    opted = flog.opted_out_phones(log=log)
    to_text, skipped = select_recipients(customers, texted, opted)
    for c, why in skipped:
        log("  skip %s (%s) — %s" % (c["customer_name"] or c["phone"], c["phone"], why))
    log("would text: %d  (skipped %d)" % (len(to_text), len(skipped)))
    if dry_run:
        by_office = Counter(c["owner"] for c in to_text)
        log("by office: " + "; ".join("%s %d" % kv for kv in by_office.most_common()))

    # Live sends only inside quiet hours.
    if not dry_run and not _within_quiet_hours():
        log("outside quiet hours %s — holding all sends this run" % (C.QUIET_HOURS,))
        return 0

    creds = C.rc_creds() if not dry_run else None
    token = None
    if not dry_run:
        from automations.cancel_feedback import ringcentral as rc
        token = rc.get_access_token(creds, log=log)   # ONE token for the whole run
    sent = 0
    failed = 0
    entries: List[Dict] = []
    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    try:
        for c in to_text:
            msg = C.render(c["first"])
            if dry_run:
                log("  [dry-run] -> %s  %s  [%s%s]\n      %s"
                    % (c["phone"], c["customer_name"], c["kind"],
                       (" · " + c["reason"]) if c["reason"] else "", msg))
                continue
            ok, mid, err = rc.send(token, creds["send_from"], c["phone"], msg, log=log)
            # A number RingCentral says doesn't exist is bad order data, not a
            # failed run: log it as "bad number" (not "failed", so it is never
            # retried) and keep the run green.
            bad = (not ok) and rc.is_bad_number(err)
            status = "sent" if ok else ("bad number" if bad else "failed")
            sent += 1 if ok else 0
            failed += 1 if status == "failed" else 0
            entries.append({"texted_at": now_iso, "customer": c["customer_name"],
                            "phone": c["phone"], "kind": c["kind"], "reason": c["reason"],
                            "rep": c["rep"], "owner": c["owner"],
                            "status": status, "message_id": mid or ""})
            log("  %s -> %s  %s" % ({"sent": "sent", "bad number": "BAD NUMBER (skipped for good)",
                                      "failed": "FAILED"}[status], c["phone"], c["customer_name"]))
            time.sleep(1.2)   # gentle spacing: stay under the SMS send rate limit
    finally:
        # Log whatever actually went out, even if the loop raised partway.
        if not dry_run and entries:
            flog.record_outreach(entries, log=log)
            log("sent %d, failed %d, logged %d row(s)" % (sent, failed, len(entries)))

    print("[%s] %s Finished%s" % (REPORT_ID, "⚠" if failed else "✅",
          (" — %d failed" % failed) if failed else ""), flush=True)
    print("=== done ===", flush=True)
    return 1 if failed else 0


def already_responded(replies: List[dict], outbound: List[dict]) -> set:
    """Phones where Dylan has already replied himself: the conversation's last
    message is OUTBOUND (his reply came at or after the customer's latest inbound
    text). Those are 'handled' and must be left alone. Pure, unit-tested."""
    last_in: Dict[str, str] = {}
    for r in replies:
        if r["time"] >= last_in.get(r["phone"], ""):
            last_in[r["phone"]] = r["time"]
    last_out: Dict[str, str] = {}
    for o in outbound:
        if o["time"] >= last_out.get(o["phone"], ""):
            last_out[o["phone"]] = o["time"]
    return {p for p, t_in in last_in.items()
            if p in last_out and last_out[p] >= t_in}


def select_explanations(replies: List[dict], meta: Dict[str, dict], *,
                        opted: set, explained: set, responded: set = frozenset()
                        ) -> List[dict]:
    """The inbound replies that warrant an auto-explanation: from a customer we
    texted, reading as confused about why we reached out, not opted out, not
    already explained to, and NOT one Dylan has already replied to himself
    (`responded`). A customer who has given a reason in ANY of their messages has
    already explained — they are skipped entirely, never asked again. One per
    phone — the LATEST qualifying reply (replies come in oldest-first, so the
    last write wins). Pure, so it is unit-tested offline."""
    from automations.cancel_feedback import classify
    from automations.cancel_feedback import ringcentral as rc
    # Phones that have given us a real reason in any message so far.
    reasoned = {r["phone"] for r in replies if classify.gives_reason(r["text"])}
    cand: Dict[str, dict] = {}
    for r in replies:
        p = r["phone"]
        if (p not in meta or p in opted or p in explained or p in responded
                or p in reasoned):
            continue
        if classify.is_resolved(r["text"]):
            cand.pop(p, None)      # asked earlier, but has since said it's sorted
            continue
        if rc.is_opt_out(r["text"]) or not classify.should_explain(r["text"]):
            continue
        cand[p] = r
    return list(cand.values())


def collect_responses(since: Optional[dt.date] = None, *, dry_run: bool = True,
                      explain: bool = True, log=print) -> int:
    """Read inbound replies, match them to customers we texted, and log the
    feedback (flagging STOP-style opt-outs). When `explain` is on, a reply that
    reads as confused ("what do you mean it didn't go as planned?") gets a single
    automatic reply saying their account showed up as cancelled / disconnected."""
    from automations.cancel_feedback import ringcentral as rc
    from automations.cancel_feedback import source as _src
    if not flog.configured():
        log("response collection needs the log sheet wired (LOG_SHEET_ID) — skipped")
        return 0
    since = since or (dt.date.today() - dt.timedelta(days=14))
    creds = C.rc_creds()
    token = rc.get_access_token(creds, log=log)            # ONE token for the run
    meta = flog.outreach_meta_map(log=log)                 # phone -> {customer, owner, kind}
    already = flog.logged_reply_ids(log=log)
    replies = rc.replies_since(creds, since, token=token, log=log)
    new: List[Dict] = []
    for r in replies:
        if r["phone"] not in meta or r["id"] in already:
            continue
        m = meta[r["phone"]]
        new.append({"received_at": r["time"], "phone": r["phone"],
                    "customer": m.get("customer", ""), "feedback": r["text"],
                    "opted_out": rc.is_opt_out(r["text"]), "message_id": r["id"],
                    "owner": m.get("owner", ""), "kind": m.get("kind", ""),
                    "rep": m.get("rep", "")})
    log("new replies to log: %d" % len(new))
    for e in new:
        tag = "  (OPT-OUT)" if e["opted_out"] else ""
        log("  <- %s  %s%s: %r" % (e["phone"], e["customer"], tag, e["feedback"][:120]))
    if not dry_run:
        flog.record_responses(new, log=log)

    # Copy every logged reply into the office's own cancels sheet, where one
    # exists (Sahil's "Sahils Cancels" Feedback column). Idempotent: a reply
    # already in the cell is never written twice. A failure here never stops
    # the reply log itself.
    try:
        from automations.cancel_feedback import office_sheets
        office_sheets.sync(dry_run=dry_run, log=log)
    except Exception as e:                                 # noqa: BLE001
        log("  (office feedback sheet sync failed: %s: %s)" % (type(e).__name__, str(e)[:160]))

    # Mark read every reply we've LOGGED (new + previously-logged) that is still
    # unread — keeps Dylan's inbox clean once the feedback is captured. Only
    # messages we logged as feedback are touched, never a personal text. A reply
    # not yet logged stays Unread, so a later run logs it before clearing it.
    logged_ids = set(already) | {e["message_id"] for e in new}
    to_mark = [r for r in replies
               if r["id"] in logged_ids and not r.get("read")]
    if to_mark:
        log("marking %d logged repl%s read…"
            % (len(to_mark), "y" if len(to_mark) == 1 else "ies"))
        if not dry_run:
            done = sum(rc.mark_read(token, r["id"], log=log) for r in to_mark)
            log("marked read: %d/%d" % (done, len(to_mark)))

    # Auto-explain: reply once to anyone confused about why we reached out.
    if explain:
        opted = flog.opted_out_phones(log=log)
        explained = flog.explained_phones(log=log) if C.ONE_EXPLANATION_PER_CUSTOMER else set()
        outbound = rc.outbound_since(creds, since, token=token, log=log)
        responded = already_responded(replies, outbound)
        log("already replied to by Dylan (left alone): %d" % len(responded))
        to_explain = select_explanations(replies, meta, opted=opted,
                                          explained=explained, responded=responded)
        log("confused replies to explain: %d" % len(to_explain))
        within_quiet = _within_quiet_hours()
        if to_explain and not dry_run and not within_quiet:
            log("outside quiet hours %s — holding all explanations this run"
                % (C.QUIET_HOURS,))
        exp_entries: List[Dict] = []
        now_iso = dt.datetime.now().isoformat(timespec="seconds")
        for r in to_explain:
            m = meta[r["phone"]]
            first = _src.first_name(m.get("customer", ""))
            status_phrase = C._status_phrase(m.get("kind", ""))
            msg = C.render_explanation(m.get("kind", ""), first)
            if dry_run:
                log("  [dry-run explain] -> %s  %s  [%s]\n      trigger: %r\n      %s"
                    % (r["phone"], m.get("customer", ""), status_phrase,
                       r["text"][:100], msg))
                continue
            if not within_quiet:
                break
            ok, mid, _ = rc.send(token, creds["send_from"], r["phone"], msg, log=log)
            exp_entries.append({
                "sent_at": now_iso, "phone": r["phone"],
                "customer": m.get("customer", ""), "status_explained": status_phrase,
                "trigger_reply": r["text"], "reply_message_id": r["id"],
                "message_id": mid or "", "owner": m.get("owner", ""),
                "kind": m.get("kind", ""), "status": "sent" if ok else "failed"})
            log("  %s explanation -> %s  %s"
                % ("sent" if ok else "FAILED", r["phone"], m.get("customer", "")))
            time.sleep(1.2)       # same gentle spacing as the outreach send
        if not dry_run and exp_entries:
            flog.record_explanations(exp_entries, log=log)
            log("explanations sent: %d, failed: %d"
                % (sum(1 for e in exp_entries if e["status"] == "sent"),
                   sum(1 for e in exp_entries if e["status"] == "failed")))

    print("=== done ===", flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="cancel_feedback")
    ap.add_argument("date", nargs="?", default=None, help="YYYY-MM-DD (default: yesterday)")
    ap.add_argument("--scope", choices=["test", "full", "sahil", "omar", "new-offices", "all"], default="test",
                    help="test = Rafael Hidalgo's office only (default); full = whole "
                         "captainship; sahil = Sahil Multani's office only; "
                         "omar = Omar Mohamad's office only; "
                         "new-offices = Ryan Mcspadden, Vincent Dodson, Hasan Salame; "
                         "all = captainship + Sahil + Omar + new offices (the daily send)")
    ap.add_argument("--live", action="store_true", help="actually SEND")
    ap.add_argument("--dry-run", action="store_true", help="the default: print, send nothing")
    ap.add_argument("--collect-responses", action="store_true",
                    help="read + log inbound replies instead of sending")
    ap.add_argument("--no-explain", action="store_true",
                    help="responses: don't auto-reply to confused customers "
                         "(explaining their account showed up cancelled/disconnected)")
    ap.add_argument("--since", default=None, help="responses: look back from this YYYY-MM-DD")
    ap.add_argument("--from-date", default=None,
                    help="send a date RANGE: sweep status dates from this YYYY-MM-DD")
    ap.add_argument("--to-date", default=None,
                    help="send a date RANGE: ...through this YYYY-MM-DD (default: today)")
    ap.add_argument("--cancel-csv", default=None, help="offline: use this cancels crosstab")
    ap.add_argument("--disconnect-csv", default=None, help="offline: use this disconnects crosstab")
    args = ap.parse_args(argv)
    if args.live and args.dry_run:
        print("✗ --live and --dry-run are mutually exclusive.")
        return 2
    day = dt.datetime.strptime(args.date, "%Y-%m-%d").date() if args.date else None
    if args.collect_responses:
        since = dt.datetime.strptime(args.since, "%Y-%m-%d").date() if args.since else None
        return collect_responses(since, dry_run=not args.live, explain=not args.no_explain)
    window = None
    if args.from_date or args.to_date:
        if not args.from_date:
            print("✗ --to-date needs --from-date (the range start).")
            return 2
        start = dt.datetime.strptime(args.from_date, "%Y-%m-%d").date()
        end = (dt.datetime.strptime(args.to_date, "%Y-%m-%d").date()
               if args.to_date else dt.date.today())
        if end < start:
            print("✗ --to-date is before --from-date.")
            return 2
        window = (start, end)
    return run(args.scope, day, window=window, dry_run=not args.live,
               cancel_csv=args.cancel_csv, disconnect_csv=args.disconnect_csv)


if __name__ == "__main__":
    raise SystemExit(main())
