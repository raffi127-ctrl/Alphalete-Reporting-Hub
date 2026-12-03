"""Ad ledger -- one permanent record per Indeed posting, its numbers per day.

WHY (Carlos 2026-11-29). The board matched an ad by title + city, so a
close-and-repost wore the old version's row, last week's numbers changed
when this week's ad was posted, and cost was guessed as budget x days. Indeed
itself knows every posting by its own id and what each one spent on each
day; this job copies that into Carlos's workbook, where nothing overwrites it.

WHAT IT DOES. For each of the office's Indeed accounts (its Octo profile,
on the office computer): reads the jobs list and the Jobs-and-campaigns
report -- the posting's whole life in one question, then one question per
day -- and writes 'Ad Ledger' (one row per posting) and 'Ad Daily' (one row
per posting per day) to the Vantura Master Sales Board workbook. READ-ONLY on Indeed; see indeed.py for the rules.

    python -m automations.ad_ledger.run                    # daily: last 3 days + any gap
    python -m automations.ad_ledger.run --from 2026-10-01  # backfill every day since
    python -m automations.ad_ledger.run --sheet-only       # rewrite the tabs from the local file
    python -m automations.ad_ledger.run --accounts "Peak Sales Strategies" --no-sheet

It shares the Octo run's lock (oat_processing.octo_lookup), so that run and
this one never open the same profile at once. A profile open on another
computer is skipped (never stopped) and picked up by the next run -- the
report answers for any past day, so nothing is lost.

ONE OPENING PER ACCOUNT (Carlos 2026-12-01). His accounts were being opened
five times a day by two jobs -- the Octo run's billing check at 5am and 1pm,
this ledger at 6:15, 2:15 and 9:15. "why so often? lets do once at 4am, once
at 12pm, and then 7pm" (2026-12-02: "lets move the 12pm to 230pm and the 7pm
to 8pm"). So this sweep runs at 4:00, 14:30 and 20:00 and, with
--billing (what the schedule passes), reads each account's billing in the
SAME opening: octo_lookup.billing_on, the Octo run's own read, on the context
this sweep already holds. It files the same tally the Octo run files, so Lucy
1's 'Billing Holds' and its Slack notes go on unchanged, and it tells the
Octo run it has been done (mark_billing_swept), so 5am keeps only its phone
lookups and 3:30pm opens nothing. If this sweep does not run, the Octo run's
slots are still there and do the billing check as before.

    python -m automations.ad_ledger.run --billing                      # what launchd runs
    python -m automations.ad_ledger.run --billing --no-report --no-sheet --accounts "Market Minds"   # a look, nothing filed
"""
from __future__ import annotations  # the office machines run Python 3.9

import argparse
import datetime as dt
import os
import platform
import sys
import time
from typing import Dict, List, Optional

from automations.ad_ledger import indeed, store
from automations.oat_processing import octo_lookup as O

OFFICE_ID = "11580"
LEDGER_START = dt.date(2026, 10, 1)     # Carlos 2026-11-30: "october - today" (the tracker's own first postings are 10/18)
DAILY_DAYS = 3                          # re-read today and the two days before, every run
GAP_LOOKBACK = 14                       # and any day in the last two weeks a run missed
LOCK_WAIT_MIN = 40
BILLING_MISSES_OK = 3                   # this many accounts unread (open elsewhere, walled) still counts as the check done


def _log(msg: str) -> None:
    print("%s  %s" % (dt.datetime.now().strftime("%m-%d %H:%M:%S"), msg), flush=True)


def _days(a: dt.date, b: dt.date) -> List[dt.date]:
    return [a + dt.timedelta(days=i) for i in range((b - a).days + 1)] if b >= a else []


def days_wanted(wide: List[Dict], start: dt.date, today: dt.date, done: set) -> List[dt.date]:
    """Backfill: every day one of the account's postings was alive between
    `start` and today, less the days already read."""
    want = set()
    for r in wide or []:
        if not (r.get("impressions") or r.get("applies") or r.get("spend") or r.get("clicks")):
            continue
        try:
            first = dt.date.fromisoformat(str(r.get("created"))[:10]) - dt.timedelta(days=1)
        except ValueError:
            first = start
        try:
            last = dt.date.fromisoformat(str(r.get("last_activity"))[:10]) + dt.timedelta(days=1)
        except ValueError:
            last = today
        for d in _days(max(first, start), min(last, today)):
            want.add(d)
    return sorted(d for d in want if d.isoformat() not in done)


def billing_summary(office_id: str, bill: Dict[str, Dict], minutes: float, now: dt.datetime) -> Dict:
    """What this sweep read about billing, in the Octo run's own tally shape
    (octo_lookup.run builds the same keys; billing_holds on Lucy 1 reads
    'billing', 'billing_mail' and 'at'). `bill` = {profile title: billing_on's
    record, or {'status': why it was not opened}}."""
    s: Dict = {"office": str(office_id), "date": now.date().isoformat(), "at": now.strftime("%H:%M"),
               "found": [], "missing": [], "accounts": {}, "billing": {}, "billing_problems": [],
               "billing_mail": {}, "csv_rows": None, "snapshot": "(lookups off)", "listed": 0,
               "skipped_recent": 0, "elapsed_min": round(minutes, 1),
               "ran": {"argv": sys.argv[1:], "release": O._release(), "host": platform.node()[:40],
                       "pid": os.getpid(), "lookups": False, "billing": True, "kick": "",
                       "by": "ad_ledger"}}
    for title, b in bill.items():
        mail = b.get("mail") or {}
        if mail:
            s["billing_mail"][title] = {k: v for k, v in mail.items()
                                        if k in ("declined", "declined_first", "paid", "live", "signed_in")}
        status = b.get("status") or "error"
        if status == "problem" and b.get("hits"):
            s["billing"][title] = "PROBLEM: " + O._short_hit(b["hits"][0])
            s["billing_problems"].append([title, b["hits"][0]])
            s["accounts"][title] = "billing only"
        elif status == "ok":
            s["billing"][title] = "ok"
            s["accounts"][title] = "billing only"
        elif "hits" in b:                                # opened, not read: walled / blank / error
            s["billing"][title] = status + (" (%s)" % str(b["error"])[:80] if b.get("error") else "")
            s["accounts"][title] = "billing only"
        else:                                            # never opened: the Octo run's own words
            s["billing"][title] = s["accounts"][title] = status
    checked = [t for t, v in s["billing"].items() if v == "ok" or v.startswith("PROBLEM")]
    s["checked"] = len(checked)
    s["result"] = "0 found, 0 not; billing: %d account(s) read, %d alert(s)" % (
        len(checked), len(s["billing_problems"]))
    return s


def one_account(p, prof: Dict, st: Dict, today: dt.date, backfill_from: Optional[dt.date],
                redo: bool, bill: Optional[Dict] = None, shot_dir=None) -> str:
    title = prof["title"]
    account = store.account_name(title)
    ws = O.octo_start(prof["uuid"], _log)
    if not ws:
        why = O.last_start_error()
        if bill is not None:
            bill[title] = {"status": why if why == "in use on another computer" else "could not start (%s)" % why}
        return "skipped: " + why
    page = None
    try:
        browser = p.chromium.connect_over_cdp(ws, timeout=60000)
        if bill is not None:
            # first, and on its own tab: a ledger read that fails below must not cost the billing check
            b = bill[title] = O.billing_on(browser.contexts[0], title, shot_dir, _log)
            _log("    %-28s billing: %s" % (title, "ALERT -- " + b["hits"][0][:120] if b.get("hits")
                                          else b.get("status")))
        page = browser.contexts[0].new_page()
        page.set_viewport_size({"width": 1700, "height": 1300})
        jobs, why = indeed.read_jobs(page, O.walled, O.wait_clear, _log)
        if jobs is None:
            return why
        rep = indeed.Report(page, O.walled, O.wait_clear, _log)
        why = rep.open()
        if why != "ok":
            return why
        start = min(LEDGER_START, backfill_from or LEDGER_START)
        wide = rep.ask(start, today, fresh=True)
        if wide is None:
            return "report gave no answer"
        done = set() if redo else set(st["days_done"].get(account) or [])
        if backfill_from:
            want = days_wanted(wide, backfill_from, today, done)
        else:
            recent = _days(today - dt.timedelta(days=DAILY_DAYS - 1), today)
            gaps = [d for d in days_wanted(wide, max(start, today - dt.timedelta(days=GAP_LOOKBACK)), today, done)
                    if d not in recent]
            want = sorted(set(recent) | set(gaps))
        got: Dict[str, List[Dict]] = {}
        failed = 0
        for d in want:
            rows = rep.ask(d, d, fresh=True)
            if rows is None:
                failed += 1
                if failed >= 3:
                    _log("    %s: three days in a row would not load -- leaving the rest for the next run" % title)
                    break
                continue
            failed = 0
            got[d.isoformat()] = rows
        store.merge_account(st, account, jobs, wide, got, today, final_before=today - dt.timedelta(days=1))
        live = sum(1 for j in jobs if j.get("status") not in ("Closed",))
        return "ok: %d postings listed (%d not closed), %d in the report, %d of %d days read" % (
            len(jobs), live, len(wide), len(got), len(want))
    except Exception as e:  # noqa: BLE001
        if bill is not None and title not in bill:
            bill[title] = {"status": "error", "hits": [], "error": str(e).split("\n")[0][:120]}
        return "error: " + str(e).split("\n")[0][:140]
    finally:
        try:
            if page:
                page.close()
        except Exception:  # noqa: BLE001
            pass
        O.octo_stop(prof["uuid"])


def run(office_id: str, accounts: Optional[List[str]], backfill_from: Optional[dt.date],
        to_sheet: bool, redo: bool, max_min: int, billing: bool = False, report: bool = True) -> int:
    today = dt.date.today()
    bill: Optional[Dict] = {} if billing else None
    shot_dir = (O._out_dir() / ("octo-billing-%s" % today.isoformat())) if billing else None
    waited = 0
    while O._lock_held():                               # the 5am / 3:30pm Octo run is at work
        if waited >= LOCK_WAIT_MIN:
            _log("the Octo run still holds its lock after %d min -- not starting" % waited)
            return 3
        time.sleep(60)
        waited += 1
    ok, why, _ = O.ensure_octo(_log)
    if not ok:
        _log("Octo: " + why)
        return 2
    profs = O.profiles(office_id)
    if accounts:
        pick = {a.strip().lower() for a in accounts}
        profs = [x for x in profs if x["title"].lower() in pick or store.account_name(x["title"]).lower() in pick]
    st = store.load(office_id)
    result: Dict[str, str] = {}
    t0 = time.time()
    # Octo cannot run headless (Indeed walls a headless browser), so do what the
    # 5am run does: keep its windows behind everything, off the owner's screen.
    guard = O._focus_guard()
    O._write_lock()
    try:
        with O._sync_playwright()() as p:
            for prof in profs:
                if max_min and (time.time() - t0) > max_min * 60:
                    result[prof["title"]] = "not reached: out of time"
                    continue
                O._write_lock()                         # keep the lock young on a long backfill
                t1 = time.time()
                result[prof["title"]] = one_account(p, prof, st, today, backfill_from, redo, bill, shot_dir)
                store.save(office_id, st)
                _log("%-30s %s  (%.0fs)" % (prof["title"], result[prof["title"]], time.time() - t1))
                time.sleep(2)
    finally:
        O._clear_lock()
        try:
            if guard:
                guard.stop()
        except Exception:  # noqa: BLE001
            pass
    st["runs"] = (st.get("runs") or [])[-29:] + [{
        "at": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "mode": "backfill from %s" % backfill_from if backfill_from else "daily",
        "minutes": round((time.time() - t0) / 60, 1), "accounts": result}]
    store.save(office_id, st)
    if bill is not None:
        # THE BILLING CHECK'S TALLY, filed the way the Octo run files its own.
        # Only a sweep of EVERY account that read nearly all of them counts as
        # the check done; anything less and the Octo run's own slot still runs.
        summary = billing_summary(office_id, bill, (time.time() - t0) / 60, dt.datetime.now())
        _log("billing: %d of %d account(s) read, %d alert(s)%s" % (
            summary["checked"], len(profs), len(summary["billing_problems"]),
            "" if report else " -- not filed (--no-report)"))
        whole = not accounts and summary["checked"] >= max(1, len(profs) - BILLING_MISSES_OK)
        if report:
            O._report(office_id, summary, log=_log)
            if whole:
                O.mark_billing_swept()
            else:
                _log("billing: not a whole sweep -- the Octo run's own billing slot stays on")
    bad = [a for a, r in result.items() if not r.startswith("ok")]
    _log("done in %.1f min -- %d of %d accounts read%s" % (
        (time.time() - t0) / 60, len(result) - len(bad), len(result),
        ("; not read: " + "; ".join("%s (%s)" % (a, result[a]) for a in bad)) if bad else ""))
    if to_sheet:
        try:
            store.to_sheet(st, dt.datetime.now(), _log)
        except Exception as e:  # noqa: BLE001 -- the local file has it; the next run writes it
            _log("sheet write failed (%s) -- the local file is saved; --sheet-only retries" % str(e).split("\n")[0][:120])
            return 4
    return 0 if not bad else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--office", default=OFFICE_ID)
    ap.add_argument("--accounts", default="", help="comma-separated account names; default every profile")
    ap.add_argument("--from", dest="start", default="", help="YYYY-MM-DD: backfill every day since")
    ap.add_argument("--redo", action="store_true", help="re-read days already read")
    ap.add_argument("--no-sheet", action="store_true")
    ap.add_argument("--sheet-only", action="store_true")
    ap.add_argument("--max-min", type=int, default=0, help="stop starting new accounts after this many minutes")
    ap.add_argument("--billing", action="store_true",
                    help="read each account's billing in the same opening and file the Octo run's tally")
    ap.add_argument("--no-report", action="store_true", help="with --billing: read and print, file nothing")
    a = ap.parse_args(argv)
    if a.sheet_only:
        store.to_sheet(store.load(a.office), dt.datetime.now(), _log)
        return 0
    return run(a.office, [x for x in a.accounts.split(",") if x.strip()] or None,
               dt.date.fromisoformat(a.start) if a.start else None,
               not a.no_sheet, a.redo, a.max_min, billing=a.billing, report=not a.no_report)


if __name__ == "__main__":
    sys.exit(main())
