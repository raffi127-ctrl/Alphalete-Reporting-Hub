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

It shares the Octo run's lock (oat_processing.octo_lookup), so the 5am / 1pm
phone-lookup + billing run and this one never open the same profile at once.
A profile open on another computer is skipped (never stopped) and picked up
by the next run -- the report answers for any past day, so nothing is lost.
"""
from __future__ import annotations  # the office machines run Python 3.9

import argparse
import datetime as dt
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


def one_account(p, prof: Dict, st: Dict, today: dt.date, backfill_from: Optional[dt.date],
                redo: bool) -> str:
    title = prof["title"]
    account = store.account_name(title)
    ws = O.octo_start(prof["uuid"], _log)
    if not ws:
        return "skipped: " + O.last_start_error()
    page = None
    try:
        browser = p.chromium.connect_over_cdp(ws, timeout=60000)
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
        return "error: " + str(e).split("\n")[0][:140]
    finally:
        try:
            if page:
                page.close()
        except Exception:  # noqa: BLE001
            pass
        O.octo_stop(prof["uuid"])


def run(office_id: str, accounts: Optional[List[str]], backfill_from: Optional[dt.date],
        to_sheet: bool, redo: bool, max_min: int) -> int:
    today = dt.date.today()
    waited = 0
    while O._lock_held():                               # the 5am / 1pm Octo run is at work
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
                result[prof["title"]] = one_account(p, prof, st, today, backfill_from, redo)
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
    a = ap.parse_args(argv)
    if a.sheet_only:
        store.to_sheet(store.load(a.office), dt.datetime.now(), _log)
        return 0
    return run(a.office, [x for x in a.accounts.split(",") if x.strip()] or None,
               dt.date.fromisoformat(a.start) if a.start else None,
               not a.no_sheet, a.redo, a.max_min)


if __name__ == "__main__":
    sys.exit(main())
