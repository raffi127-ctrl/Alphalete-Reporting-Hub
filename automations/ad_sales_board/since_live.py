"""Since-live funnel for Carlos's Ad Sales Board — ONE window per ad.

WHY (Carlos 2026-10-30). AppStream's Source Report only counts a funnel event
when the APPLY date and the EVENT date both fall inside the report's window.
The board built its since-live funnel by summing week-sized windows, so anyone
who applied one week and was booked/brought-on-board the next vanished from
every slice: October showed 65 trainings on the month-window report and 4 on
the board. Week windows can never see cross-week events; a window that starts
at the ad's POSTING DATE and ends today always contains both dates.

WHAT IT DOES. Reads the ads on 'carlos' live ads' (title, city, posting date;
deduped to the NEWEST posting per title+city, capped at 35 days back — Carlos
chose per-version scoring 2026-11-11: a close-and-repost starts the window
over, and the closed version's applicants and their later bookings drop off
the board on purpose; the dead repost must not wear the old version's
trainings. Cross-WEEK events within a version stay covered because the
window still spans that version's whole life), then pulls ONE Source Report
per DISTINCT posting date — [posting date → today+LOOKAHEAD] for office
11580 — and writes each ad family's funnel totals to the hidden 'SL Funnel'
tab. The board's far-right funnel columns read that tab, so "since live"
finally means since live. Pull/CPA stay on the intraday day-cell path; this
feed only carries the two-date stages (bookings, showings, training/BOB).

SCHEDULE: the Carlos fast-lane wrapper calls this on EVERY 30-minute tick
with --max-age-hours 5; the module skips in one sheet read (no browser) while
'SL Funnel' is fresh. The first cut gated on the wrapper's clock instead —
07/13h and minute<30, measured AFTER the main pass finished — so one slow
pass or skipped tick lost the day's shot with no retry, and the feed sat
frozen 10/30→11/02. Staleness retries itself 30 minutes later.
MANUAL:   lucy rerun since_live_funnel   (machine: Lucy 2; no flag = no gate)

Writes the 'SL Funnel' tab, plus one daily snapshot of the same rows to
hidden 'SL History' (first run of the day) — the raw material for week-over-
week "scheduled this week" diffs. Wrong-office pulls are refused the same way
run.py refuses them: the report's owner line must name Carlos.
"""
from __future__ import annotations  # Lucy 2 / mini run Python 3.9

import argparse
import datetime as dt
import re
import sys

from automations.ad_sales_board import names, sheet
from automations.indeed_source_report import fetch, parse
from automations.indeed_source_report.sheet import request as _request

OFFICE_ID = "11580"
OWNER = "CARLOS HIDALGO"
LIVE_RANGE = "'carlos'' live ads'!A2:I100"
SL_TAB = "SL Funnel"
HIST_TAB = "SL History"
HEADERS = ["Ad Title", "City", "Posted", "Apps", "Removed", "Sent to CL",
           "FR Booked", "FR Showed", "SR Booked", "SR Showed",
           "Trn Booked", "Trn Showed", "Day1 Booked", "Day1 Showed", "Updated",
           "Account"]
# 'Account' (column P, last on purpose -- everything reads this tab by column
# position) is filled ONLY for a title + city that runs on two or more Indeed
# accounts at once, with the account as the board spells it
# (parse.account_name of the inbox); blank on every other row. Carlos
# 2026-11-30: Hawk and Revolt both ran 'AT&T Sales Representative' in Dallas,
# and one family meant one board line, one window (restarted at the newer
# posting) and both accounts' applicants summed.
MAX_AGE_DAYS = 35      # bound the fetch count; the board hides older weeks anyway
LOOKAHEAD_DAYS = 28    # window END runs into the future: funnel events carry
                       # the APPOINTMENT date, not the booking date, so the
                       # office's forward-dated trainings/starts (2026-10-30:
                       # "2 tomorrow, 10 Monday") vanish past the horizon.
                       # 14 was too tight — a first day of training set three
                       # weeks out is routine; 28 covers it for pennies.
MAX_WINDOW_DAYS = 60   # AppStream's Source Report answers a period longer than
                       # 62 days with NO TABLE (the page just falls back to the
                       # login's home office). An ad exactly MAX_AGE_DAYS old
                       # asked for 35 + 28 = 63 days, so the whole feed died on
                       # every such day: no 'SL History' snapshot on 11/24-27,
                       # 12/1-2, 12/7-8 2026, each the 35th day of a posting,
                       # and a snapshot on all 30 days whose longest window was
                       # 62 or less. Found 2026-12-08 when Carlos's board had
                       # shown Sunday's interviews for two days. The oldest
                       # ads give up 1-3 days of lookahead; nothing else moves.


def _sl_range(a1):
    return "'%s'!%s" % (SL_TAB, a1)


def _as_date(v):
    """Live-ads 'Date Posted' arrives as a sheets serial (UNFORMATTED) or text."""
    if isinstance(v, (int, float)):
        return dt.date(1899, 12, 30) + dt.timedelta(days=int(v))
    s = str(v).strip().split()
    if not s:
        return None
    try:
        return dt.datetime.strptime(s[0], "%m/%d/%Y").date()
    except ValueError:
        return None


def _live_ads(sess, today):
    """(title, city, posted) per ad family — NEWEST posting wins, closed rows
    included. Same title+city reposted (close the ad, repost it minutes later
    at a new budget) shares a board row, but the window starts at the LATEST
    version's posting date, so the row shows what the ad running now has
    produced — Carlos 2026-11-11, after Titanium's $49 repost (3 pull, zero
    bookings of its own) showed up wearing the old $53 version's 3 trainings.
    Was OLDEST 2026-11-02→11-11; the old versions' full history stays in
    'SL History' snapshots from that span. Carried prior-week copies never
    get close stamps, so open/closed can't be trusted for version-picking;
    the posting date alone is."""
    best = {}
    for r in sheet.get_values(sess, LIVE_RANGE):
        r = list(r) + [""] * 9
        posted, title, loc = r[1], r[5], r[8]
        if not str(title).strip():
            continue
        d = _as_date(posted)
        if d is None or (today - d).days > MAX_AGE_DAYS:
            continue
        city = re.sub(r"\s\d{5}$", "", str(loc)).strip()
        t = str(title).strip()
        # Family key is the CANONICAL title+city, not the raw strings. The
        # tab holds near-duplicate spellings of one family ('Verizon Retail
        # Associate (Bilingual Spanish Required)' on Iron vs '...required)'
        # on Pinnacle, same Dallas city, 2026-11-04): raw keys made them two
        # registry entries that canon-compare equal, so claim_registry_ad saw
        # two exact candidates for every one of that ad's groups and returned
        # None — the family vanished from 'SL Funnel'. Display spelling stays
        # first-seen (the tab is newest-week-first), the date stays oldest.
        key = (parse._canon_text(t), parse._canon_text(city))
        cur = best.get(key)
        if cur is None:
            best[key] = (t, city, d)
        elif d > cur[2]:
            best[key] = (cur[0], cur[1], d)
    return list(best.values())


def _live_ads_split(sess, today):
    """(ads, split). `ads` is _live_ads with a fourth field, the Indeed
    Account: "" for every family that runs on one account (those entries are
    _live_ads' own, untouched), and one entry PER ACCOUNT -- each with that
    account's newest posting date -- for a title + city that two or more
    accounts posted inside the window. `split` maps those families' canonical
    (title, city) to their account names as the tab spells them."""
    base = _live_ads(sess, today)
    accts = {}
    for r in sheet.get_values(sess, LIVE_RANGE):
        r = list(r) + [""] * 9
        posted, acct, title, loc = r[1], r[3], r[5], r[8]
        if not str(title).strip() or not str(acct).strip():
            continue
        d = _as_date(posted)
        if d is None or (today - d).days > MAX_AGE_DAYS:
            continue
        city = re.sub(r"\s\d{5}$", "", str(loc)).strip()
        key = (parse._canon_text(str(title).strip()), parse._canon_text(city))
        fam = accts.setdefault(key, {})
        a = parse._squeeze(acct)
        cur = fam.get(a)
        if cur is None:
            fam[a] = (str(acct).strip(), d)
        elif d > cur[1]:
            fam[a] = (cur[0], d)
    split = {k: [name for name, _d in v.values()]
             for k, v in accts.items() if len(v) > 1}
    ads = []
    for t, c, d in base:
        key = (parse._canon_text(t), parse._canon_text(c))
        if key in split:
            ads.extend((t, c, ad, name) for name, ad in accts[key].values())
        else:
            ads.append((t, c, d, ""))
    return ads, split


def _split_families(sess, today):
    """Canonical (title, city) pairs that run on two or more accounts -- what
    run.py hands parse.fold_into_registry so each account keeps its own row."""
    return set(_live_ads_split(sess, today)[1])


def _closed_families(sess, today):
    """{(canon title, canon city): close date} for families whose NEWEST week
    block on the live-ads tab is fully closed — Carlos closed the ad and did
    not repost it. run.py X's out those families' remaining day cells so a
    blank Thursday reads "closed, nothing coming", not "day not pulled yet"
    (Carlos 2026-11-04). Only the newest block votes: prior-week rows are
    carried copies that never get a close stamp, and a close-and-repost puts
    an open row in the same block, which keeps the family live. Close date =
    the block's LATEST close (close, repost, close again)."""
    fams = {}
    for r in sheet.get_values(sess, LIVE_RANGE):
        r = list(r) + [""] * 9
        we, posted, closed, title, loc = r[0], r[1], r[2], r[5], r[8]
        if not str(title).strip():
            continue
        d = _as_date(posted)
        if d is None or (today - d).days > MAX_AGE_DAYS:
            continue
        wk = _as_date(we)
        if wk is None:
            continue
        city = re.sub(r"\s\d{5}$", "", str(loc)).strip()
        # _canon_city, not _canon_text: the tab's Locations carry the state
        # ("Fort Worth, TX"), a stream group's city may not — run.py looks
        # these keys up with the same normalizer so both forms meet.
        key = (parse._canon_text(str(title).strip()), parse._canon_city(city))
        fams.setdefault(key, []).append((wk, _as_date(closed)))
    out = {}
    for key, rows in fams.items():
        newest = max(wk for wk, _c in rows)
        block = [c for wk, c in rows if wk == newest]
        if block and all(c is not None for c in block):
            out[key] = max(block)
    return out


def _ensure_tab(sess, title, n_rows=200):
    """Create a hidden tab if the workbook doesn't have it yet."""
    r = _request(sess, "get", "%s/%s" % (sheet.API, sheet.SPREADSHEET_ID),
                      params={"fields": "sheets.properties.title"})
    titles = [s["properties"]["title"] for s in r.json().get("sheets", [])]
    if title in titles:
        return
    _request(sess, "post",
                  "%s/%s:batchUpdate" % (sheet.API, sheet.SPREADSHEET_ID),
                  json={"requests": [{"addSheet": {"properties": {
                      "title": title, "hidden": True,
                      "gridProperties": {"rowCount": n_rows, "columnCount": 16}}}}]})
    print("[since_live] created hidden tab %r" % title, flush=True)


def _append_history(sess, rows):
    """One snapshot of the SL rows per calendar day into 'SL History' (the
    day's first successful run wins). Weekly funnel diffs read this: events
    carry appointment dates, so "2nd rounds / trainings / starts scheduled
    this week" = latest snapshot this Monday minus latest snapshot last
    Monday (Carlos 2026-11-02). Monday 07:05's snapshot is the prior week's
    closing state."""
    today_iso = dt.date.today().isoformat()
    col = sheet.get_values(sess, "'%s'!A:A" % HIST_TAB)
    if col and col[-1] and str(col[-1][0])[:10] == today_iso:
        return
    hist = [[today_iso] + r[:14] for r in rows]
    _request(sess, "post",
             "%s/%s/values/%s:append" % (sheet.API, sheet.SPREADSHEET_ID,
                                         "'%s'!A1" % HIST_TAB),
             params={"valueInputOption": "RAW",
                     "insertDataOption": "INSERT_ROWS"},
             json={"majorDimension": "ROWS", "values": hist})
    print("[since_live] snapshot %s -> %r (%d rows)"
          % (today_iso, HIST_TAB, len(hist)), flush=True)


def sum_by_family(groups, ads, split):
    """({(title, city, account): summed record}, {same key: the account as the
    board spells it}) for one report window. A family on one account has
    account "" and takes every group that claims it, as it always has; a split
    family's groups go to the account their inbox belongs to
    (parse.match_account), and an inbox that fits none of them is left out."""
    fam_keys = list(dict.fromkeys((ft, fc) for ft, fc, _pd, _a in ads))
    by_fam, shown = {}, {}
    for g in groups:
        fam = parse.claim_registry_ad(g["title"], g["city"], fam_keys)
        if fam is None:
            continue
        acct = ""
        names_ = split.get((parse._canon_text(fam[0]), parse._canon_text(fam[1])))
        if names_:
            acct = parse.match_account(g.get("inbox"), names_)
            if acct is None:
                continue
            shown[fam + (acct,)] = parse.account_name(g["inbox"])
        tot = by_fam.setdefault(fam + (acct,), parse.blank())
        for f in parse.FIELDS:
            tot[f] += g["rec"][f]
    return by_fam, shown


def window_end(start, today):
    """Last day of the Source Report window for an ad posted on `start`:
    LOOKAHEAD_DAYS past today, but never more than MAX_WINDOW_DAYS after the
    posting (see MAX_WINDOW_DAYS -- a longer period comes back with no table)."""
    return min(today + dt.timedelta(days=LOOKAHEAD_DAYS),
               start + dt.timedelta(days=MAX_WINDOW_DAYS))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--max-age-hours", type=float, default=0,
                    help="skip (rc 0) while 'SL Funnel' is younger than this; "
                         "0 = always run. The wrapper passes 5 on every tick.")
    a = ap.parse_args(argv)
    today = dt.date.today()
    fetch.GROUP_SUBJECT = True            # same split-cities pull as the board

    sess = sheet.session(verbose=True)
    if a.max_age_hours and not a.dry_run:
        try:
            cell = sheet.get_values(sess, _sl_range("O2"))
            age_h = ((dt.datetime.now()
                      - dt.datetime.fromisoformat(str(cell[0][0])))
                     .total_seconds() / 3600.0)
        except Exception:
            age_h = None                   # no tab / no rows / bad stamp → run
        if age_h is not None and 0 <= age_h < a.max_age_hours:
            print("[since_live] fresh (%.1fh old < %gh) — skipping"
                  % (age_h, a.max_age_hours), flush=True)
            return 0
    if not a.dry_run:
        sheet.probe_write(sess)
        _ensure_tab(sess, SL_TAB)
        _ensure_tab(sess, HIST_TAB, n_rows=2000)

    ads, split = _live_ads_split(sess, today)
    if not ads:
        print("[since_live] no ads within %d days — nothing to do" % MAX_AGE_DAYS,
              flush=True)
        return 0
    dates = sorted({d for _t, _c, d, _a in ads})
    for (st, sc), names_ in sorted(split.items()):
        print("[since_live] one line per account: %s | %s -> %s"
              % (st[:50], sc, ", ".join(sorted(names_))), flush=True)
    print("[since_live] %d ads, %d windows: %s" %
          (len(ads), len(dates), ", ".join(d.isoformat() for d in dates)),
          flush=True)

    from automations.shared.tableau_patchright import appstream_direct_session
    fmt = lambda d: d.strftime("%m-%d-%Y")  # noqa: E731
    rows, misses = [], []
    with appstream_direct_session(headless=True, verbose=False,
                                  allow_form_login=False) as page:
        tok = fetch.token(page)
        fetch.select_office(page, tok, OFFICE_ID)
        for d in dates:
            html, owner, _n = fetch.source_report(
                page, tok, fmt(d), fmt(window_end(d, today)))
            got = {w for w in str(owner).lower().split() if w.isalpha()}
            want = {w for w in OWNER.lower().split()}
            if not (got & want):
                print("[since_live] ABORT — window %s came back for %r, not %s; "
                      "another job owns the session or the switch failed. "
                      "Nothing written." % (d, owner, OWNER), flush=True)
                return 3
            # Same prep as the board's weekly pull: unwrap the
            # "[Action required] New application for" subjects first (they
            # are real ads), and keep split cities (group-by-subject mode).
            groups, _flags = parse.ads_for_month(names.WRAPPER.sub("", html),
                                                 fold_cityless=False)
            # Claim each stream group for the ONE family it belongs to and sum
            # — exact (title, city) lookups missed most of an ad whose emails
            # arrive under variant subjects (Magma Irving 2026-11-03: 9 of 11
            # apps came titled 'Sales Representative', no '- AT&T', no city,
            # so the family row showed 1 app). Claims are judged against ALL
            # families, not just this window's, so a variant that two ads
            # could own stays unmatched instead of guessed.
            by_fam, shown = sum_by_family(groups, ads, split)
            stamp = dt.datetime.now().isoformat(timespec="seconds")
            for t, c, pd, acct in ads:
                if pd != d:
                    continue
                rec = by_fam.get((t, c, acct))
                if rec is None:
                    misses.append("%s | %s | %s%s" % (t[:50], c, d,
                                                      " | " + acct if acct else ""))
                    continue
                rows.append([t, c, d.isoformat(), rec["apps"], rec["removed"],
                             rec["scl"], rec["b1"], rec["s1"], rec["b2"],
                             rec["s2"], rec["tb"], rec["ts"], rec["nb"],
                             rec["ns"], stamp, shown.get((t, c, acct), "")])

    rows.sort(key=lambda r: (-int(r[3] or 0), r[0]))
    print("[since_live] matched %d/%d ads" % (len(rows), len(ads)), flush=True)
    for m in misses:
        print("   unmatched (no stream rows yet, or title drift): %s" % m,
              flush=True)
    if a.dry_run:
        for r in rows:
            print("   " + " | ".join(str(x) for x in r[:14] + r[15:]), flush=True)
        return 0
    sheet.clear(sess, _sl_range("A1:P200"))
    sheet.put_values(sess, _sl_range("A1"), [HEADERS] + rows)
    print("[since_live] wrote %d rows to %r" % (len(rows), SL_TAB), flush=True)
    _append_history(sess, rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
