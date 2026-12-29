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
to 8pm"; 2026-12-17: "moving forward lets do 4:00am and 9:00PM. lets stop the
number look up. it can do it 4 and 9 if needed"). So this sweep runs at 4:00
and 21:00, they are the only times his accounts are opened, and, with
--billing (what the schedule passes), reads each account's billing in the
SAME opening: octo_lookup.billing_on, the Octo run's own read, on the context
this sweep already holds. It files the same tally the Octo run files, so Lucy
1's 'Billing Holds' and its Slack notes go on unchanged, and it tells the
Octo run it has been done (mark_billing_swept). The Octo run's own slots open
nothing for his office any more (octo_lookup.SWEEP_ONLY_OFFICES).

THE PHONE LOOKUPS RIDE THE SAME OPENING (Carlos 2026-12-02: "why don't you
see what indeed account the ad came from and go straight to the octobrowser
account to grab the phone number?" ... "check it at the new times"). Before
this the numbers were looked up once, at 5am, off yesterday's list, so anyone
the day's walks flagged "no number" waited a day. Now every sweep takes the
walk's newest flagged list (octo_lookup.wanted -- the same list, less anyone
already found this week), and on each account it opens anyway it reads those
people's numbers off Indeed's Call pop-up (octo_lookup.lookup_names_on) into
output/phone-lookups.csv, which the next walk types in and sends. Whatever
times the sweep runs at, the lookups run at. --no-lookups turns it off; a
backfill (--from) never looks anyone up.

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
from pathlib import Path
from typing import Dict, List, Optional

from automations.ad_ledger import cards as CD
from automations.ad_ledger import indeed, store
from automations.oat_processing import indeed_signin as S
from automations.oat_processing import octo_lookup as O

OFFICE_ID = "11580"
LEDGER_START = dt.date(2026, 10, 1)     # Carlos 2026-11-30: "october - today" (the tracker's own first postings are 10/18)
DAILY_DAYS = 3                          # re-read today and the two days before, every run
GAP_LOOKBACK = 14                       # and any day in the last two weeks a run missed
LOCK_WAIT_MIN = 40
BILLING_MISSES_OK = 3                   # this many accounts unread (walled, would not start) still counts as the check done; see whole_sweep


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


def whole_sweep(summary: Dict, n_profiles: int) -> bool:
    """Did this sweep do the billing check, so the Octo run's own slot can
    stay shut? An account open on ANOTHER computer is not a miss the slot
    could make good -- the Octo run skips it for the same reason -- so it is
    left out of the count. (2026-12-03: four accounts were open elsewhere at
    4am, the sweep read the other 13, called itself partial, and the 5am slot
    opened those same 13 again for nothing. Carlos wants each account opened
    at the three sweeps and no more.) An account signed out of Indeed is the
    same kind of miss: the slot would open it and meet the same sign-in page
    (2026-12-06: 16 of 17 signed out). Of the accounts this computer COULD
    read, all but BILLING_MISSES_OK have to have been read."""
    cannot = sum(1 for v in (summary.get("billing") or {}).values()
                 if v in ("in use on another computer", "signed out"))
    return summary.get("checked", 0) >= max(1, n_profiles - cannot - BILLING_MISSES_OK)


def billing_summary(office_id: str, bill: Dict[str, Dict], minutes: float, now: dt.datetime,
                    look: Optional[Dict] = None) -> Dict:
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
    if look:
        add_lookups(s, look)
    checked = [t for t, v in s["billing"].items() if v == "ok" or v.startswith("PROBLEM")]
    s["checked"] = len(checked)
    s["result"] = "%d found, %d not; billing: %d account(s) read, %d alert(s)" % (
        len(s["found"]), len(s["missing"]), len(checked), len(s["billing_problems"]))
    return s


def add_lookups(s: Dict, look: Dict) -> None:
    """The lookups into the tally, the way the Octo run writes them: found =
    [name, domain], missing = [name, domain, why], accounts[title] = 'N of M
    found'. `look` = {"info": wanted()'s info, "results": {title: [rec]},
    "csv_rows": n or None}."""
    info = look.get("info") or {}
    s["snapshot"] = info.get("snapshot") or "(no flagged snapshot)"
    s["snapshot_at"] = info.get("snapshot_at")
    s["listed"] = info.get("listed") or 0
    s["skipped_recent"] = info.get("skipped_recent") or 0
    s["csv_rows"] = look.get("csv_rows")
    s["ran"]["lookups"] = True
    for title, recs in (look.get("results") or {}).items():
        n = 0
        for r in recs:
            if r.get("status") == "found":
                n += 1
                s["found"].append([r["name"], r.get("domain", "")])
            else:
                s["missing"].append([r["name"], r.get("domain", ""), r.get("status") or "?"])
        if recs and title:
            s["accounts"][title] = "%d of %d found" % (n, len(recs))


def walk_out_dir() -> Path:
    """The output/ folder the office's WALK reads and writes: its flagged
    no-number list (oat-flagged-*.json) and output/phone-lookups.csv. This
    sweep runs from its own clone (~/alphalete-ad-ledger), so its own output/
    is NOT that folder; the installed agent's is (~/.lucy-reports/app). A
    machine without an installed agent (a hand-run) uses this tree's own."""
    from automations.icd_alerts.boot_schedule import INSTALLED_ROOT
    out = Path(INSTALLED_ROOT) / "output"
    return out if out.is_dir() else O._out_dir()


def plan_lookups(office_id: str, profs: List[Dict], today: dt.date, out: Optional[Path] = None):
    """(info, {profile title: [people]}) -- the walk's newest no-number list
    (octo_lookup.wanted: less anyone already found this week), each person
    under the Octo profile of the account they applied through. People whose
    account has no profile go in info['no_profile'] with that reason; people
    whose profile is not in this sweep (--accounts) are left for another."""
    items, info = O.wanted(office_id, today, out=out)
    allp = O.profiles(office_id)
    here = {x["title"] for x in profs}
    by_title: Dict[str, List[Dict]] = {}
    lost: List[Dict] = []
    for it in items:
        pr = O.profile_for(it["account"], office_id, allp)
        if pr is None:
            lost.append(dict(it, status="no Octo profile for this account"))
        elif pr["title"] in here:
            by_title.setdefault(pr["title"], []).append(it)
    info["no_profile"] = lost
    return info, by_title


def save_lookups(look: Dict[str, List[Dict]], today: dt.date, write: bool,
                 out: Optional[Path] = None) -> Optional[int]:
    """The numbers found into output/phone-lookups.csv -- the file the walk
    reads -- merged the Octo run's way. Nothing written with --no-report."""
    found = [dict(r, office_id=r.get("office_id") or OFFICE_ID)
             for recs in look.values() for r in recs if r.get("status") == "found" and r.get("phone")]
    if not write:
        _log("phone lookups: %d number(s) read -- not written (--no-report)" % len(found))
        return None
    path = (out / O.CSV_NAME) if out else O.csv_path()
    rows = O.merge_rows(O.read_csv(path), found, today)
    O.write_csv(path, rows)
    try:
        O.save_missing([r for recs in look.values() for r in recs], today,
                       O.missing_path(out))
    except Exception as e:  # noqa: BLE001 -- the numbers are what matter
        _log("phone lookups: could not note who has no number (%s)" % type(e).__name__)
    _log("phone lookups: %s now %d row(s) for the walk (%d new this sweep)" % (
        path, len(rows), len(found)))
    return len(rows)


def _cookie_note(browser, title: str) -> None:
    """One log line per account: how long Indeed's cookies have left (names
    and hours only -- never a value). Carlos 2026-12-08: accounts keep coming
    up signed out; this shows whether Indeed's sign-in runs out between
    sweeps or is cut short. Never raises."""
    if browser is None:
        return
    try:
        got = browser.new_browser_cdp_session().send("Storage.getCookies") or {}
        now = time.time()
        ind = [c for c in got.get("cookies") or [] if "indeed.com" in str(c.get("domain") or "")]
        soon = sorted((c["expires"] - now, c.get("name") or "?") for c in ind
                      if (c.get("expires") or -1) > 0 and c["expires"] - now < 7 * 86400)
        _log("    %-28s indeed cookies: %d; ending within 7 days: %s" % (
            title, len(ind), ", ".join("%s +%.0fh" % (n, s / 3600) for s, n in soon[:6]) or "none"))
    except Exception as e:  # noqa: BLE001
        _log("    %-28s indeed cookies: not read (%s)" % (title, type(e).__name__))


def one_account(p, prof: Dict, st: Dict, today: dt.date, backfill_from: Optional[dt.date],
                redo: bool, bill: Optional[Dict] = None, shot_dir=None,
                names: Optional[List[Dict]] = None, look: Optional[Dict] = None,
                office_id: str = "", cards: Optional[Dict] = None) -> str:
    title = prof["title"]
    account = store.account_name(title)
    ws = O.octo_start(prof["uuid"], _log)
    if not ws:
        why = O.last_start_error()
        if bill is not None:
            bill[title] = {"status": why if why == "in use on another computer" else "could not start (%s)" % why}
        if names and look is not None:
            look[title] = [dict(it, status="account " + ("in use" if why == "in use on another computer"
                                                          else "could not start")) for it in names]
        return "skipped: " + why
    page = None
    browser = None
    try:
        browser = p.chromium.connect_over_cdp(ws, timeout=60000)
        if office_id in S.AUTO_SIGNIN_OFFICES:
            # SIGNED OUT = NOTHING BELOW CAN BE READ (Carlos 2026-12-16; the 8pm and
            # 4am sweeps had read 1 account of 17). Back in with its own Google
            # account first; what needs a person is skipped as before.
            S.ensure_signed_in(browser.contexts[0], prof, _log, O)
        if bill is not None:
            # first, and on its own tab: a ledger read that fails below must not cost the billing check
            b = bill[title] = O.billing_on(browser.contexts[0], title, shot_dir, _log)
            _log("    %-28s billing: %s" % (title, "ALERT -- " + b["hits"][0][:120] if b.get("hits")
                                          else b.get("status")))
            if cards is not None and b.get("status") in ("ok", "problem"):
                # THE CARD IT PAYS WITH, for Carlos's Slack copy of the ad ranking
                # (2026-12-29): on an alert, the sweep after one, or once a week.
                alert = bool(b.get("hits"))
                if CD.due(cards.get(account), alert):
                    CD.remember(cards, account, CD.read_card(browser.contexts[0], title, _log))
                cards.setdefault(account, {})["alert"] = alert
        if names and look is not None:
            # the no-number people who applied through this account, on its own tab
            try:
                look[title] = O.lookup_names_on(browser.contexts[0], names, _log,
                                                time.time() + O.ACCOUNT_BUDGET_MIN * 60)
            except Exception as e:  # noqa: BLE001 -- the ledger read below still runs
                look[title] = [dict(it, status="error", error=str(e).split("\n")[0][:120]) for it in names]
            _log("    %-28s phone lookups: %d of %d found" % (
                title, sum(1 for r in look[title] if r.get("status") == "found"), len(names)))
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
        if names and look is not None and title not in look:
            look[title] = [dict(it, status="error") for it in names]
        return "error: " + str(e).split("\n")[0][:140]
    finally:
        try:
            if page:
                page.close()
        except Exception:  # noqa: BLE001
            pass
        _cookie_note(browser, title)
        # the browser quits by itself, as when Carlos closes the window (2026-12-08 sign-outs)
        O.octo_close(prof["uuid"], browser, _log)


def run(office_id: str, accounts: Optional[List[str]], backfill_from: Optional[dt.date],
        to_sheet: bool, redo: bool, max_min: int, billing: bool = False, report: bool = True,
        lookups: bool = True) -> int:
    today = dt.date.today()
    bill: Optional[Dict] = {} if billing else None
    cards: Optional[Dict] = CD.load(str(office_id)) if billing else None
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
    # WHO NEEDS A NUMBER, by the account they applied through; those accounts first
    walk_out = walk_out_dir() if lookups and not backfill_from else None
    look_info, by_title = (plan_lookups(office_id, profs, today, walk_out) if walk_out
                           else (None, {}))
    look: Dict[str, List[Dict]] = {}
    if look_info is not None:
        _log("phone lookups: %d to look up (%s in %s; %d listed, %d found this week already)" % (
            sum(len(v) for v in by_title.values()), look_info.get("snapshot") or "no flagged snapshot", walk_out,
            look_info.get("listed") or 0, look_info.get("skipped_recent") or 0))
        look.update({"": look_info.pop("no_profile")} if look_info.get("no_profile") else {})
        profs = sorted(profs, key=lambda x: -len(by_title.get(x["title"]) or []))
    t0 = time.time()
    # THE 4AM SWEEP IS OFF HIS SCREEN BEFORE THE FIRST PUSH (Carlos 2026-12-16):
    # it can start late behind a night lookup, so the clock stops it too.
    stop = O.hands_off_at(office_id)
    # Octo cannot run headless (Indeed walls a headless browser), so do what the
    # 5am run does: keep its windows behind everything, off the owner's screen.
    guard = O._focus_guard()
    O._write_lock()
    try:
        with O._sync_playwright()() as p:
            for prof in profs:
                names = by_title.get(prof["title"])
                if ((max_min and (time.time() - t0) > max_min * 60)
                        or (stop is not None and time.time() >= stop.timestamp())):
                    result[prof["title"]] = "not reached: out of time"
                    if names:
                        look[prof["title"]] = [dict(it, status="out_of_time") for it in names]
                    continue
                O._write_lock()                         # keep the lock young on a long backfill
                t1 = time.time()
                result[prof["title"]] = one_account(p, prof, st, today, backfill_from, redo, bill, shot_dir,
                                                    names, look, office_id=str(office_id), cards=cards)
                store.save(office_id, st)
                if cards is not None:
                    CD.save(str(office_id), cards)
                _log("%-30s %s  (%.0fs)" % (prof["title"], result[prof["title"]], time.time() - t1))
                # EACH ACCOUNT'S NUMBERS GO ON THE LIST AS SOON AS IT IS DONE
                # (Carlos 2026-12-13: "make it happen faster"). They used to wait
                # for the last account, so 28 numbers found by 6:20 PM sat in
                # memory until 6:45 while the push walked past those people. The
                # merge is by name + account, so writing again at the end is safe.
                if names and look_info is not None and any(
                        r.get("status") == "found" for r in (look.get(prof["title"]) or [])):
                    try:
                        save_lookups(look, today, report, walk_out)
                    except Exception as e:  # noqa: BLE001 -- the end-of-run save still runs
                        _log("phone lookups: early save failed (%s)" % type(e).__name__)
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
    looked = None
    if look_info is not None:
        looked = {"info": look_info, "results": look, "csv_rows": save_lookups(look, today, report, walk_out)}
    if bill is not None or (looked and looked["results"]):
        # THE BILLING CHECK'S TALLY, filed the way the Octo run files its own.
        # Only a sweep of EVERY account that read nearly all of them counts as
        # the check done; anything less and the Octo run's own slot still runs.
        summary = billing_summary(office_id, bill or {}, (time.time() - t0) / 60, dt.datetime.now(), looked)
        _log("billing: %d of %d account(s) read, %d alert(s)%s" % (
            summary["checked"], len(profs), len(summary["billing_problems"]),
            "" if report else " -- not filed (--no-report)"))
        whole = bill is not None and not accounts and whole_sweep(summary, len(profs))
        if report:
            O._report(office_id, summary, log=_log)
            if bill is None:
                pass
            elif whole:
                O.mark_billing_swept()
            else:
                _log("billing: not a whole sweep -- the unread accounts wait for the next one (4am / 9pm)")
    bad = [a for a, r in result.items() if not r.startswith("ok")]
    _log("done in %.1f min -- %d of %d accounts read%s" % (
        (time.time() - t0) / 60, len(result) - len(bad), len(result),
        ("; not read: " + "; ".join("%s (%s)" % (a, result[a]) for a in bad)) if bad else ""))
    if cards is not None and to_sheet and report:
        try:
            CD.to_sheet(cards, _log)
        except Exception as e:  # noqa: BLE001 -- the local file has it; the next sweep writes it
            _log("cards: sheet write failed (%s)" % str(e).split("\n")[0][:120])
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
    ap.add_argument("--no-lookups", action="store_true",
                    help="skip the no-number people's phone lookups this sweep does on the accounts it opens")
    a = ap.parse_args(argv)
    if a.sheet_only:
        store.to_sheet(store.load(a.office), dt.datetime.now(), _log)
        return 0
    return run(a.office, [x for x in a.accounts.split(",") if x.strip()] or None,
               dt.date.fromisoformat(a.start) if a.start else None,
               not a.no_sheet, a.redo, a.max_min, billing=a.billing, report=not a.no_report,
               lookups=not a.no_lookups)


if __name__ == "__main__":
    sys.exit(main())
