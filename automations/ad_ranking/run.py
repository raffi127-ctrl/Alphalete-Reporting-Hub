"""Carlos's Indeed ads, ranked by cost per 2nd round -- rebuilt every morning
for the Morning Reports PDF, A Players chat only.

Carlos 2026-12-18, of the PDF built for him by hand on 12/17: "Remake this
every morning and add to the morning files in the Aplayers text chain".

    python -m automations.ad_ranking.run --drop          # what launchd runs (Lucy 2, 5:00)
    python -m automations.ad_ranking.run --preview-tab   # build now, picture to this
                                                         # machine's 'Claude Preview' tab
    python -m automations.ad_ranking.run --out x.png     # build now, just the picture

Reads (all read only): the Vantura 'Ad Ledger' (the 4 AM Octo sweep on
Carlos's Mac mini keeps it), the Source Report by inbox + subject (one window
per posting date), ApplicantStream's per-person lists, the hub's 'Call List'.
--drop puts the picture in today's morning bundle (text_bundles part
"ad_ranking", which only A Players gets). It never texts on its own: once
today's PDF has gone it leaves the page out and says so. Once a day: a later
tick sees today's page and stops. Python 3.9-safe.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import fcntl
import sys
from pathlib import Path
from typing import List, Optional

from automations.ad_ranking import build as B
from automations.ad_ranking import render as RN
# The Call List lives in the Alphalete Org Applicant Tracker (NOT the Recruiting
# Dashboard, whose id was here until 12/19: "WorksheetNotFound: Call List").
from automations.ad_sales_board.names import CALL_LIST_TAB, TRACKER_ID as HUB_BOOK

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "output" / "ad_ranking"
LEDGER_BOOK = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"     # Vantura Master Sales Board
LEDGER_TAB = "Ad Ledger"
DAILY_TAB = "Ad Daily"
CALL_LIST_CHUNK = 40000          # rows read from the bottom at a time
OFFICE = "11580"
BUNDLE, PART = "morning", "ad_ranking"
CAPTION = "Indeed Ads — Carlos, ranked by cost per 2nd round"
LEDGER_STALE_HOURS = 20          # sweeps run 4 AM and 9 PM


def _log(m: str) -> None:
    print("[ad_ranking] " + m, flush=True)


@contextlib.contextmanager
def _lock():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    f = open(OUT_DIR / "run.lock", "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        yield False
        return
    try:
        yield True
    finally:
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()


def read_ledger():
    """(Ad Ledger rows, Ad Daily rows), headers first."""
    from automations.recruiting_report.fill import open_by_key, _retry
    book = open_by_key(LEDGER_BOOK)
    return tuple(_retry(book.worksheet(t).get_all_values) for t in (LEDGER_TAB, DAILY_TAB))


def read_call_list(since: dt.date) -> List[List[str]]:
    """Call List rows (A:I) from the bottom up until they reach `since`."""
    from automations.recruiting_report.fill import open_by_key, _retry
    ws = open_by_key(HUB_BOOK).worksheet(CALL_LIST_TAB)
    end = ws.row_count
    rows: List[List[str]] = []
    while end > 1:
        start = max(2, end - CALL_LIST_CHUNK + 1)
        got = _retry(ws.get, "A%d:I%d" % (start, end))
        rows = list(got) + rows
        dates = [d for d in (B._date(r[7]) for r in got if len(r) > 7) if d]
        _log("call list rows %d-%d: %d read, earliest %s" % (start, end, len(got), min(dates) if dates else "-"))
        if dates and min(dates) <= since - dt.timedelta(days=3):
            break
        end = start - 1
    return rows


# First days are in the morning. A build from noon on counts today's first days
# as already come, so the people who showed this morning are in "Showed /
# scheduled" and the ones who did not are too (Carlos 12/21, a Monday afternoon:
# "we had new starts show so take that into account"). Before noon -- the 5 AM
# build -- today's first days are still ahead.
FIRST_DAY_DONE_HOUR = 12


def labels_for(today: dt.date, starts_done: bool = False):
    def f(d: dt.date):
        if d < today:
            return [B.L_OFFER]
        if d == today and starts_done:
            return [B.L_2ND]
        return [B.L_2ND, B.L_START]
    return f


def gather(today: dt.date, starts_done: bool = False):
    """(ads with numbers, warnings, spend-through line)."""
    from automations.ad_sales_board import source_dump as SD
    from automations.second_round_report import appstream_people as AP
    ledger, daily = read_ledger()
    ads = B.ads_from_ledger(ledger, today, B.last_spend(daily))
    if not ads:
        raise RuntimeError("no live ads on the Ad Ledger")
    _log("%d ads (%d live) from the Ad Ledger" % (len(ads), sum(1 for a in ads if a["live"])))
    wins = B.windows(ads, today)
    header, rows = SD.dump(wins, log=_log)
    funnel = B.from_dump(ads, SD.LEAD + header, rows, log=_log)
    first = min(a["posted"] for a in ads)
    people_rows = AP.pull(first, today + dt.timedelta(days=28), OFFICE, log=_log,
                          labels_for=labels_for(today, starts_done))
    idx = B.call_list_index(read_call_list(first))
    people = B.people_counts(people_rows, idx, ads, today, log=_log)
    ads = B.metrics(ads, funnel, people)
    mark_down(ads, today)
    return ads, warnings(ads, today), spend_line(ads)


def mark_down(ads, today: dt.date) -> None:
    """a["down"] = True for a live ad Indeed is not showing: Flagged / Paused
    (usually a payment hold), or on an account quiet_accounts names (paused by
    Indeed). The page tints its title box light red (Carlos 2026-12-25: "if the
    ad is down on this ad rankings page (if there's a billing issue), let's
    highlight the ad title box in some light red")."""
    quiet = {acct for acct, _n, _last in quiet_accounts(ads, today)}
    for a in ads:
        a["down"] = bool(a["live"] and (a["status"].lower() in ("flagged", "paused")
                                        or a["account"] in quiet))


def quiet_accounts(ads, today: dt.date):
    """[(account, ads, last day with spend)] -- every live ad on the account has
    gone two full days without spend and none is flagged: paused by Indeed, or
    the sweep cannot read it (Kinetic since 12/17)."""
    by = {}
    for a in ads:
        if a["live"]:
            by.setdefault(a["account"], []).append(a)
    out = []
    for acct, L in sorted(by.items()):
        if any(a["status"].lower() != "open" for a in L) or min(a["posted"] for a in L) >= today - dt.timedelta(days=2):
            continue
        last = max([a["last"] for a in L if a["last"]] or [None], key=lambda d: d or dt.date.min)
        if last is None or last < today - dt.timedelta(days=2):
            out.append((acct, len(L), last))
    return out


def warnings(ads, today: dt.date) -> List[str]:
    out = []
    for acct, n, last in quiet_accounts(ads, today):
        out.append("<b>%s: no spend%s</b> on its %d ad%s. The account is paused, or the Indeed sweep cannot read it."
                   % (acct, " since %s %d" % (last.strftime("%A, %B"), last.day) if last else " yet", n, "" if n == 1 else "s"))
    flagged = [a for a in ads if a["live"] and a["status"].lower() in ("flagged", "paused")]
    if flagged:
        out.append("<b>Indeed shows %d ad%s as %s</b> (flagged is usually a payment hold): %s."
                   % (len(flagged), "" if len(flagged) == 1 else "s",
                      "/".join(sorted({a["status"].title() for a in flagged})),
                      "; ".join("%s, %s" % (a["account"], RN._city(a)) for a in flagged)))
    stamps = [a["updated"] for a in ads if a.get("updated")]
    if stamps:
        try:
            upd = dt.datetime.strptime(max(stamps), "%Y-%m-%d %H:%M")
            if dt.datetime.now() - upd > dt.timedelta(hours=LEDGER_STALE_HOURS):
                out.append("<b>Spend and budgets are from %s</b>: the Indeed sweep has not updated since."
                           % upd.strftime("%A %-I:%M %p"))
        except ValueError:
            pass
    return out


def spend_line(ads) -> str:
    lasts = [a["last"] for a in ads if a.get("last")]
    stamps = [a["updated"] for a in ads if a.get("updated")]
    if not lasts:
        return ""
    d = max(lasts)
    s = "Spend through %s, %s %d" % (d.strftime("%A"), d.strftime("%B"), d.day)
    if stamps:
        try:
            u = dt.datetime.strptime(max(stamps), "%Y-%m-%d %H:%M")
            s += " (Indeed sweep %s)" % u.strftime("%-I:%M %p").lower().replace(" ", "")
        except ValueError:
            pass
    return s + "."


def page_done(day: dt.date) -> bool:
    from automations.text_bundles import store as ST
    return (ST.bundle_dir(BUNDLE, day) / ("%s.json" % PART)).exists()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--drop", action="store_true", help="build and put it in today's morning PDF")
    ap.add_argument("--force", action="store_true", help="with --drop: rebuild even if today's is in")
    ap.add_argument("--out", default=None, help="also write the picture here")
    ap.add_argument("--preview-tab", action="store_true",
                    help="put the picture in this machine's 'Claude Preview' tab (texts nobody)")
    a = ap.parse_args(argv)
    now = dt.datetime.now()
    today = now.date()
    if a.drop:
        from automations.text_bundles import store as ST
        if ST.is_sent(BUNDLE, today):
            _log("today's morning PDF already went -- the page waits for tomorrow (never texted alone)")
            return 0
        if page_done(today) and not a.force:
            _log("today's page is already in the morning PDF -- nothing to do")
            return 0
    with _lock() as got:
        if not got:
            _log("another run is building it right now -- leaving it to that one")
            return 0
        ads, warn, spend = gather(today, starts_done=now.hour >= FIRST_DAY_DONE_HOUR)
        now = dt.datetime.now()
        png = RN.render_png(RN.page_html(ads, now, warn, spend), OUT_DIR / ("ad_ranking_%s.png" % today.isoformat()))
        S = B.sections(ads)
        for name in ("mine", "new", "raf"):
            for x in S[name]:
                _log("%-5s %-14s %-44s %-14s $%-7.0f 2nds %3d showed %2d/%-3d hires %2d/%-3d first days %d/%d +%d"
                     % (name, x["account"][:14], x["title"][:44], RN._city(x)[:14], x["spend"], x["s2"],
                        x["s2s"], x["due2"], x["hire"], x["off"], x["hs"], x["due_st"], x["sched"]))
        _log("picture: %s" % png)
        if a.out:
            Path(a.out).write_bytes(png.read_bytes())
        if a.preview_tab:
            from automations.shared import preview_tab as PT
            PT.upload(png, log=_log)
        if a.drop:
            from automations.text_bundles import config as C
            from automations.text_bundles import store as ST
            if ST.is_sent(BUNDLE, today):
                _log("today's morning PDF went while this was building -- left out (never texted alone)")
                return 0
            ST.drop(C.token(BUNDLE, PART), CAPTION, [png], now=now)
            _log("in today's morning PDF (A Players only)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
