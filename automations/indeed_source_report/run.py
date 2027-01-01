"""Refresh the CURRENT month of the Source Report - Indeed dashboard.

  python -m automations.indeed_source_report.run            # live, all offices
  python -m automations.indeed_source_report.run --dry-run  # pull + report, write nothing
  python -m automations.indeed_source_report.run --office 11580
  python -m automations.indeed_source_report.run --month 2026-07

Only the month being refreshed is rewritten; earlier months on the DATA tab are
left exactly as they are. Each manager's YTD block is then recomputed from every
month present, because YTD depends on the month that just changed.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import traceback
import urllib.parse

from . import fetch, parse, sheet
from automations.shared import appstream_access
from .offices import OFFICES, month_window, owner_expect, same_owner

# Hub identity. log_completed self-registers a Report Library card under this
# id on the first real run, so the report is visible on the Hub (card + pill +
# needs-attention strip) — Megan's standing rule: a LaunchAgent report must
# publish its runs, or silence and success look identical.
CARD_ID = "indeed-source-report"
CARD_NAME = "Source Report - Indeed (Source Report)"
# The `standalone-` family prefix matters: the mini's watcher files this
# report's misses as `standalone-indeed-source-report` (notify.py builds
# `standalone-<registry id>`), and a bare un-prefixed key lives outside every
# incident family — on 2026-08-21 the 4:02 crash post and the watcher's 4:08
# "didn't run clean" post couldn't find each other and the channel got both.
# Same key = one thread, whichever side speaks first, and a clean run here
# closes the watcher's post too.
INCIDENT_KEY = "standalone-indeed-source-report"
LABEL = "*Indeed Source Report*"
# deploy/indeed_source_report.sh runs this twice back to back: Alphalete, then
# SCI (INDEED_SOURCE_SPREADSHEET_ID pointed at SCI's workbook). On ONE key, the
# SCI pass's clean run closed the Alphalete pass's failure a few minutes after
# it opened — 10/9: "1 of 17 did not refresh" (Rafael Hidalgo 11280) went ✅
# while his rows were still stale. Each pass gets its own thread.
if sheet.SPREADSHEET_ID != sheet.DEFAULT_SPREADSHEET_ID:
    INCIDENT_KEY += "-sci"
    LABEL = "*Indeed Source Report (SCI)*"


def _publish_outcome(status, headline, details, *, started_at=None,
                     dry_run=False):
    """Hub run row + corrections-channel alert, both best-effort.

    Standing rules this implements (same shape as applicant_tracker/run.py):
    every run lands in Hub Activity so the card's pill tells the truth, and
    every failure posts to #claudecorrections-and-requests in real time —
    NOT into a log nobody reads. A clean run closes the incident thread.
    Skipped entirely on --dry-run. Under the orchestrator (HUB_REPORT_ID set)
    the pill row is the orchestrator's job; the alert is still ours."""
    if dry_run:
        return
    import os
    if not os.environ.get("HUB_REPORT_ID"):
        try:
            from automations.shared import hub_activity
            hub_activity.log_completed(CARD_ID, CARD_NAME, status=status,
                                       started_at=started_at)
        except Exception:  # noqa: BLE001 — reporting never sinks the report
            pass
    try:
        if status == "success":
            from automations.shared import incident_thread as _inc
            _inc.resolve_if_open(INCIDENT_KEY, what=LABEL,
                                 detail="Clean refresh — every office wrote.")
        else:
            from automations.day_orchestrator import notify
            notify.post_alert(headline, details, tag=INCIDENT_KEY,
                              incident=INCIDENT_KEY,
                              label=LABEL)
    except Exception as e:  # noqa: BLE001 — Slack must not fail the run
        print("  (corrections post skipped: %s)" % e, flush=True)


def _headline(exc):
    """First line of an exception — what belongs in a one-line FAIL row.

    Playwright errors are multi-line (the message, then a Call log). Slicing
    the raw string at N chars cuts mid-call-log and reads as garbage; the
    first line alone is the part that identifies the failure. The full text
    goes to the log right next to it.
    """
    txt = str(exc).strip()
    return (txt.splitlines() or [""])[0][:200] or exc.__class__.__name__


YTD_LABEL = "YTD (all months)"

# Board mirrors: after every refresh, each target workbook's hidden
# 'Indeed Ad Data' gets that roster's slice of the freshly written data
# (values only — no IMPORTRANGE auth, no other managers' numbers leak onto
# an owner's board). These sheets are NOT shared with the service account,
# so the push authenticates with the personal OAuth token explicitly.
# Targets: Jamis's sales board + Carlos's Captainship Dashboard (2026-08-23).
BOARD_PUSH = [
    ("1wDWeiS0IuzwsYFGF-s6mA6by8CtBtI5eOEnNmahBd6s", ["Jamis Garay"]),
    ("1gK_QL06yPzHdSh6cNbaQ9lp7qSofoneti3kWxOgdf8I", ["Jackie LeRoy"]),
    ("1TJpMQWJXnunqs3yrL_LV0-JZrjZEsGKtVzu5skGue6s", ["Justin Wood"]),
    ("1VZEEpW--Us6_4UHhBJX8fYhY44Wu6CtJ3AdFtppZccc", ["Joshua Murphy"]),
    ("1-gJfYtz8teNIMpYpMPVk5bBqomZWqu5yRfUGTfjqTlQ", ["Dhyey Patel"]),
    ("1CmUEyC_rwidScsLeuE1WywKUvqHE7avtytFLQgzD1pU", ["Jeff Starr"]),
    ("1MxORzw6WFGxSXCuJf1hVok68eMOvRX02T9fhauVDFq0", ["Kinsey Guenther"]),
    ("1XtKmB-C_hXFgBKyyBWbW9h8fG5riVXAM5ckaOClxQAs", ["George Hipolito"]),
    ("1PZwxUYDodOJ6LkxGrgB5ytDi0Fbd4h-mZJdM5q4ADnU", ["Atef Choudhury"]),
    ("1n2d5vDiwwj6d3bFBIe5OcuEWEEc1OFn2Hp28wuaSFOY", ["Joey Ramirez"]),
    ("1LOi7JPQ8j0qlbe3PvgZumaHuWCd2HKLNYDRGZOBxrnE", ["Vincent Smith"]),
    ("1oVqhWqb7_TW_B9aH0peIsmp2NHMtKdXKjpOE3-7PNnQ", ["Sabrina Alicea"]),
    # Captainship Dashboard row removed 2026-10-02 — Carlos trashed it 9/7.
]


def push_boards(new_rows, periods):
    """Mirror manager slices into the captainship board workbooks. Best-effort:
    a board failure must never sink the main refresh."""
    from automations.funnel_board.roster import CAPTAINSHIP_NAMES
    creds = sheet._oauth()
    if creds is None:
        print("[indeed_source_report] board push skipped — no OAuth token here", flush=True)
        return
    from google.auth.transport.requests import AuthorizedSession
    bs = AuthorizedSession(creds)
    for ssid, managers in BOARD_PUSH:
        mgrs = managers or CAPTAINSHIP_NAMES
        rows = _numeric([r for r in new_rows if r and r[0] in mgrs])
        if not rows:
            print("  board %s: empty slice, left alone" % ssid[:10], flush=True)
            continue
        try:
            rng = lambda a1: urllib.parse.quote("'Indeed Ad Data'!%s" % a1, safe="")
            # Same transient 429/5xx retry as the main workbook — 12 boards back
            # to back is exactly where a momentary quota answer shows up, and a
            # skipped board leaves that owner looking at yesterday's numbers.
            sheet.request(bs, "post",
                          "%s/%s/values/%s:clear" % (sheet.API, ssid, rng("A2:U6000")),
                          json={})
            sheet.request(bs, "put", "%s/%s/values/%s" % (sheet.API, ssid, rng("A2")),
                          params={"valueInputOption": "RAW"},
                          json={"majorDimension": "ROWS", "values": rows})
            n = max(len(mgrs), len(periods))
            sheet.request(bs, "put", "%s/%s/values/%s" % (sheet.API, ssid, rng("W2")),
                          params={"valueInputOption": "RAW"},
                          json={"majorDimension": "ROWS", "values":
                                [[mgrs[i] if i < len(mgrs) else "",
                                  periods[i] if i < len(periods) else ""]
                                 for i in range(n)]})
            print("  board %s: %d rows" % (ssid[:10], len(rows)), flush=True)
            import time as _t
            _t.sleep(4)                     # 60-writes/min quota headroom
        except Exception as e:  # noqa: BLE001
            print("  !! board %s push failed: %s" % (ssid[:10], str(e)[:120]), flush=True)


# Managers whose dashboard merges an ad across cities: same account + same
# role = one row, cities listed together in the City column (their own call —
# Carlos, 2026-08-22). Everyone else keeps the per-city split, which is what
# exposes a dead posting in one metro next to a producing one in another.
# Managers whose pull uses the FULL calendar month (1st -> month END) every
# run, instead of 1st -> today (Carlos 2026-09-05: "for me specifically, every
# day it's looking from the 1st to the end of the month" — testing whether the
# report's end-date filter drops anything stamped past the pull day). Everyone
# else keeps the 1st -> today window.
FULL_MONTH_MANAGERS = {"Carlos Hidalgo"}

CITY_AGNOSTIC = {"Carlos Hidalgo",
                 # Jamis (Carlos 2026-08-24): merge same-account,
                 # same-core-title ads across cities on HIS report
                 # only (e.g. the two Meritum "Event Marketing ..."
                 # rows) — the rest of the captainship keeps the
                 # per-city split.
                 "Jamis Garay"}


def _numeric(rows):
    """Re-type numeric strings in the data columns (G.. = index 6+).

    Fresh parses produce real ints/floats, but rows recycled from the sheet
    ("kept existing rows") arrive however the sheet holds them — and the
    early seeds were written as text. Text numbers kill the dashboard's
    traffic-light conditional formats (numeric CF conditions skip strings),
    which is exactly the all-white Source Report Carlos reported 8/23. RAW
    input never date-mangles, so real numbers here are coercion-safe; the
    text columns (Manager..City, index 0-5) are never touched.
    """
    out = []
    for r in rows:
        rr = list(r)
        for i in range(6, len(rr)):
            v = rr[i]
            if isinstance(v, str) and v.strip():
                try:
                    f = float(v)
                    rr[i] = int(f) if f == int(f) else f
                except ValueError:
                    pass
        out.append(rr)
    return out


def rows_for(manager, period, ads):
    out, tot = [], parse.blank()
    for g in ads:
        for f in parse.FIELDS:
            tot[f] += g["rec"][f]
    for g in ads:
        out.append([manager, period] + parse.display(
            parse.account_name(g["inbox"]), g["inbox"], g["title"], g["city"],
            g["variants"], g["rec"]))
    out.append([manager, period] + parse.display(
        "TOTAL", "", "", "", sum(g["variants"] for g in ads), tot))
    return out


# How long the end-of-pass retry waits before asking AppStream again for the
# offices it turned away (see fetch.AppStreamBusy).
LATE_RETRY_PAUSE_MS = 180000


def _with_late_retry(targets, busy, page, pause_ms=None):
    """Yield every office, then — once the roster is done — each office that
    landed in `busy` while it ran, after a pause. `busy` is filled by the loop
    body as it goes, so the second round sees exactly the offices AppStream
    refused, and an office refused again on that round is a real FAIL."""
    for t in targets:
        yield t
    if not busy:
        return
    pause = LATE_RETRY_PAUSE_MS if pause_ms is None else pause_ms
    print("  …waiting %ds, then retrying %d office(s) AppStream turned away"
          % (pause // 1000, len(busy)), flush=True)
    page.wait_for_timeout(pause)
    for t in list(busy):
        yield t


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--month", help="YYYY-MM (default: current month)")
    ap.add_argument("--office", action="append", help="limit to office id(s)")
    ap.add_argument("--headed", action="store_true")
    a = ap.parse_args(argv)
    run_started = dt.datetime.now()

    period, rng, start, end = month_window(a.month)
    # Month END for the FULL_MONTH_MANAGERS window, even mid-month.
    _s = dt.datetime.strptime(start, "%m-%d-%Y").date()
    _nxt = dt.date(_s.year + (_s.month == 12), (_s.month % 12) + 1, 1)
    end_full = (_nxt - dt.timedelta(days=1)).strftime("%m-%d-%Y")
    targets = [(o, n) for o, n in OFFICES if not a.office or o in a.office]
    print("[indeed_source_report] %s (%s) — %d offices" % (period, rng, len(targets)),
          flush=True)

    # PREFLIGHT. Pulling 28 offices takes ~12 minutes; discovering only then that
    # this machine's credential cannot write the workbook wastes the whole run and
    # reads as a mysterious failure. Prove the write BEFORE the browser opens.
    sess = sheet.session(verbose=True)
    if not a.dry_run:
        try:
            sheet.probe_write(sess)
        except Exception as e:  # noqa: BLE001 — the reason matters more than the trace
            # A preflight failure has TWO very different causes and they need
            # two different messages. Google being momentarily unavailable is
            # not a credential problem, and saying it is sends whoever reads
            # the channel off re-installing keys that were always fine — which
            # is exactly what the 2026-08-27 4:00am 503 did.
            if sheet.is_transient(e):
                print("[indeed_source_report] ABORT — Google's Sheets API would not "
                      "answer the preflight write, even after %d tries: %s"
                      % (sheet._RETRIES, str(e)[:200]), flush=True)
                print("  This is Google-side, not a credential problem. Nothing was "
                      "pulled and nothing was changed; the next scheduled pass "
                      "re-pulls the whole month anyway.", flush=True)
                _publish_outcome(
                    "failed",
                    "🗂️ *Indeed Source Report ABORTED — Google Sheets would not "
                    "answer*",
                    ["• Preflight write got `%s` after %d retries, before anything "
                     "was pulled." % (str(e)[:160], sheet._RETRIES),
                     "• Google-side blip, *not* a credential problem — nothing on "
                     "this machine needs fixing.",
                     "• Nothing was pulled and nothing was changed. The next "
                     "scheduled pass (12:00 / 5:00pm) re-pulls the whole month, so "
                     "this heals itself; re-run it from the Hub to catch up sooner."],
                    started_at=run_started, dry_run=a.dry_run)
                return 3
            print("[indeed_source_report] ABORT — cannot write the workbook as this "
                  "machine's identity: %s" % str(e)[:200], flush=True)
            print("  fix: install the applicant_tracker service-account key here "
                  "(preferred), or share the workbook with this machine's Google "
                  "account. Nothing was pulled and nothing was changed.", flush=True)
            _publish_outcome(
                "failed",
                "🗂️ *Indeed Source Report ABORTED — this machine can't write "
                "the workbook*",
                ["• Preflight write failed before anything was pulled: %s"
                 % str(e)[:200],
                 "• Fix: install the applicant_tracker service-account key on "
                 "this machine (`set_applicant_service_account` action), or "
                 "share the workbook with its Google account.",
                 "• Nothing was pulled and nothing was changed."],
                started_at=run_started, dry_run=a.dry_run)
            return 3

    from automations.shared.tableau_patchright import appstream_direct_session
    fresh, failures, flags = {}, [], []
    rescued_total = 0             # "[Action required] New application for …"
    # allow_form_login ONLY on a headed run. AppStream's login form has had an
    # interactive human-check since v2026.08.20.1, so unattended that path can
    # never complete — it dies with "console never rendered #searchMC after
    # login", which reads like a site change and sends whoever picks it up
    # hunting for the wrong thing. `lucy rerun indeed_source_report` is
    # unattended even though a person typed it: there is no browser in front of
    # anyone to answer the check. With False the run stops on the reuse failure
    # and prints the one thing that fixes it (re-seed). Same fix as
    # ad_sales_board (6501686); this report is the other half of that pair.
    with appstream_direct_session(headless=not a.headed, verbose=False,
                                  allow_form_login=a.headed) as page:
        tok = fetch.token(page)
        refused, expect = [], owner_expect()
        busy = []                 # offices AppStream turned away — tried again last
        relogins = 0
        for oid, name in _with_late_retry(targets, busy, page):
            try:
                fetch.select_office(page, tok, oid)
                o_end = end_full if name in FULL_MONTH_MANAGERS else end
                if o_end != end:
                    print("  (%s pulls the full month window: %s to %s)"
                          % (name, start, o_end), flush=True)
                html, owner, nrows = fetch.source_report(page, tok, start, o_end)
                want = expect.get(str(oid))
                if want and not same_owner(owner, want):
                    fetch.select_office(page, tok, oid)
                    html, owner, nrows = fetch.source_report(page, tok, start,
                                                             o_end)
                if want and not same_owner(owner, want):
                    raise RuntimeError(
                        "WRONG OFFICE: asked for %r, the report came back for "
                        "%r. Nothing was written for %s." % (want, owner, name))
                appstream_access.opened(oid, dry_run=a.dry_run)
                rescued_total += len(parse.WRAPPER.findall(html))
                ads, fl = parse.ads_for_month(html)
                if name in CITY_AGNOSTIC:
                    ads, fl = parse.merge_across_cities(ads), []
                fresh[name] = ads
                for f in fl:
                    flags.append((name, period) + f)
                print("  OK   %-38s owner=%-22s raw=%-4d ads=%d"
                      % (name, owner[:22], nrows, len(ads)), flush=True)
            except fetch.OfficeNotAssigned as e:
                since = appstream_access.lost(oid, dry_run=a.dry_run)
                refused.append((oid, name, _headline(e), since))
                print("  GONE %-38s AppStream no longer opens it%s"
                      % (name, " (reported %s)" % since if since else ""),
                      flush=True)
            except fetch.AppStreamLoggedOut as e:
                # Session died mid-run: log back in once (twice at most) and
                # try this office again at the end (see fetch.AppStreamLoggedOut).
                if relogins < 2 and (oid, name) not in busy:
                    try:
                        tok = fetch.relogin(page)
                        relogins += 1
                        busy.append((oid, name))
                        continue
                    except Exception as e2:  # noqa: BLE001
                        e = e2
                failures.append((oid, name, _headline(e)))
                print("  FAIL %-38s %s" % (name, _headline(e)[:70]), flush=True)
            except fetch.AppStreamBusy as e:
                if (oid, name) not in busy:
                    busy.append((oid, name))
                    print("  LATER %-37s %s — trying again at the end"
                          % (name, _headline(e)[:60]), flush=True)
                    continue
                failures.append((oid, name, _headline(e)))
                print("  FAIL %-38s %s" % (name, _headline(e)[:70]), flush=True)
            except Exception as e:  # noqa: BLE001 — one office must not kill the run
                failures.append((oid, name, _headline(e)))
                print("  FAIL %-38s %s" % (name, _headline(e)[:70]), flush=True)
                # ...and then the WHOLE error, unclipped. Every layer of this
                # report used to trim a per-office failure before a human saw
                # it — 70 chars in the log, 160 in Slack — so on 2026-08-24 a
                # Playwright click timeout reached the channel cut off at
                # "- locator r", and the line that actually says why ("locator
                # resolved to", "element is not visible", "intercepts pointer
                # events") existed NOWHERE. A failure you cannot read is a
                # failure you cannot fix; the log is what keeps all of it.
                for ln in str(e).strip().splitlines():
                    print("       | %s" % ln.rstrip()[:200], flush=True)

    # Alert the day an office is lost, then skip it (appstream_access).
    many = appstream_access.too_many(len(refused), len(targets))
    failures += [(o, n, e) for o, n, e, since in refused if many or not since]

    if not fresh:
        print("nothing pulled — leaving the sheet alone", flush=True)
        return 1

    existing = sheet.get_values(sess, sheet.data_range("A2:U20000"))
    # Drop the current month ONLY for managers this run actually pulled, so a
    # --office run (or an office that failed above) leaves everyone else's month
    # standing instead of silently deleting it. YTD always goes: it is rebuilt
    # below for every manager, pulled or not.
    pulled = set(fresh)
    keep = [r for r in existing
            if len(r) > 1 and r[0]
            and r[1] != YTD_LABEL
            and not (r[1] == period and r[0] in pulled)]
    # Keep the tab's Manager picker in step with the roster. The Y:Z lists on
    # 'Indeed Ad Data' feed C3's dropdown (via the AA FILTER) and were parked
    # ONCE in August — every roster add since (South Shore, Badawi, Lujan,
    # Cameron) was pulled but invisible in the picker (found 2026-09-21).
    try:
        from automations.funnel_board.roster import ORG_NAMES, CAPTAINSHIP_NAMES
        _n = max(len(ORG_NAMES), len(CAPTAINSHIP_NAMES), 39)
        _rows = [[ORG_NAMES[i] if i < len(ORG_NAMES) else "",
                  CAPTAINSHIP_NAMES[i] if i < len(CAPTAINSHIP_NAMES) else ""]
                 for i in range(_n)]
        sheet.put_values(sess, "'%s'!Y2:Z%d" % (sheet.DATA_TAB, 1 + _n), _rows)
        print("[indeed_source_report] picker rosters refreshed "
              "(%d org / %d captainship)" % (len(ORG_NAMES), len(CAPTAINSHIP_NAMES)),
              flush=True)
    except Exception as e:  # noqa: BLE001 — picker refresh must not sink the run
        print("[indeed_source_report] picker roster refresh skipped: %s"
              % str(e)[:120], flush=True)

    print("[indeed_source_report] refreshed %d managers; kept %d existing rows"
          % (len(pulled), len(keep)), flush=True)

    new = list(keep)
    for name, ads in fresh.items():
        new.extend(rows_for(name, period, ads))

    # YTD depends on the month we just replaced, so rebuild it for every manager
    # that has any month present — including managers not pulled in this run.
    per_mgr = {}
    for r in new:
        if r[1] == YTD_LABEL:
            continue
        per_mgr.setdefault(r[0], []).append(r)
    for mgr, mrows in per_mgr.items():
        ads = [dict(inbox=r[3] or "", title=r[4], city=r[5] or "",
                    base=parse.base_role(r[4]), variants=int(r[6] or 1),
                    titles=[r[4]],
                    rec=dict(zip(parse.FIELDS,
                                 [int(r[7] or 0), 0, int(r[9] or 0), int(r[10] or 0),
                                  int(r[11] or 0), int(r[13] or 0), int(r[14] or 0),
                                  int(r[16] or 0), int(r[17] or 0), int(r[18] or 0),
                                  int(r[19] or 0)])))
               for r in mrows if r[2] != "TOTAL"]
        # removed% is stored, not the count — recover it so YTD's Removed % is right
        for r, ad in zip([r for r in mrows if r[2] != "TOTAL"], ads):
            pct = r[8]
            ad["rec"]["removed"] = int(round(float(pct) * ad["rec"]["apps"])) if pct else 0
        y = parse.ytd_from(ads)
        new.extend(rows_for(mgr, YTD_LABEL, y))

    order = {n: i for i, (_, n) in enumerate(OFFICES)}
    porder = {}
    for r in new:
        porder.setdefault(r[1], len(porder))
    new.sort(key=lambda r: (order.get(r[0], 999), r[1] == YTD_LABEL, porder.get(r[1], 0)))
    new = _numeric(new)

    managers = sorted({r[0] for r in new}, key=lambda m: order.get(m, 999))
    periods = sorted({r[1] for r in new if r[1] != YTD_LABEL}) + [YTD_LABEL]

    if a.dry_run:
        print("\nDRY RUN — would write %d rows (%d managers, periods: %s)"
              % (len(new), len(managers), ", ".join(periods)), flush=True)
    else:
        sheet.clear(sess, sheet.data_range("A2:U20000"))
        sheet.put_values(sess, sheet.data_range("A2"), new)
        sheet.put_values(sess, sheet.data_range("W2"), [[managers[i] if i < len(managers) else "",
                                            periods[i] if i < len(periods) else ""]
                                           for i in range(max(len(managers), len(periods)))])
        print("[indeed_source_report] wrote %d rows" % len(new), flush=True)
        push_boards(new, periods)

    if rescued_total:
        # Until 2026-08-27 every one of these was thrown away: NOISE's
        # `action required` rule (written for Indeed's BILLING mail) matched
        # Indeed's forwarded-application subject too. The count is printed so
        # the size of what was being lost is visible on the run, not inferred —
        # the row TOTAL can't show it, because an unwrapped subject folds into
        # an ad row that already exists rather than adding one.
        print("\n%d '[Action required] New application for …' subject(s) were "
              "unwrapped and counted as real applicants (they were dropped "
              "before 2026-08-27)." % rescued_total, flush=True)
    if flags:
        print("\nCity-less pieces left unmerged (wording could not pick a city):", flush=True)
        for name, per, inbox, base, cities, apps in flags:
            print("   %-30s %-14s %-32s apps=%-5d runs in: %s"
                  % (name[:30], per, base[:32], apps, ", ".join(cities)), flush=True)
    if failures:
        print("\nFAILED OFFICES (%d) — their rows were left untouched:" % len(failures),
              flush=True)
        for oid, name, err in failures:
            print("   %-8s %-30s %s" % (oid, name[:30], err), flush=True)
        _publish_outcome(
            "partial",
            "🗂️ *Indeed Source Report — %d of %d office(s) did not refresh*"
            % (len(failures), len(targets)),
            ["• %s (%s): %s" % (name, oid, str(err)[:160])
             for oid, name, err in failures]
            + ["• Their rows were left untouched; every other office wrote."],
            started_at=run_started, dry_run=a.dry_run)
        return 2
    _publish_outcome("success", "", [], started_at=run_started,
                     dry_run=a.dry_run)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        # A crash outside main's own handling (session died, parse blew up)
        # must still reach the Hub + corrections channel — an unhandled
        # traceback in a launchd log is the definition of failing silently.
        _tail = traceback.format_exc().strip().splitlines()[-1][:200]
        _publish_outcome(
            "failed",
            "🗂️ *Indeed Source Report CRASHED before finishing*",
            ["• %s" % _tail,
             "• Full traceback in output/logs/indeed_source_report_*.log on "
             "the machine that ran it."],
            dry_run=("--dry-run" in sys.argv))
        sys.exit(1)
