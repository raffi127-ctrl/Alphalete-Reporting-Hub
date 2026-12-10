"""LUCY 4, Wednesday afternoons: pull Credico's weekly Commissions file and hand
it to Lucy 1, which adds the Spectrum lines to this week's RH sheet.

Maud's Loom 2026-12-02: Credico ARC (arc.credico.com) posts the week's fee
report Wednesday between 1 and 4pm CT, under Sales Management -> Fee Reports
-> <Saturday> -> Alphalete Marketing -> "<Saturday>~Alphalete Marketing~
Commissions.xlsx". The Saturday we want is this week's RH sheet's Sunday + 6
(RH 11.29.26 <- 2026-12-05). Check at 2pm and every 30 min until it's there.

Why two machines (Maud 2026-12-02: keep the Credico login on Lucy 4): Lucy 4
holds the login (set_credico_login, credico-creds.json); Lucy 1 holds the
Drive / Tableau / board access the RH sheet needs. So this job only downloads
and hands the file over — base64-chunked into a tab of the shared control
sheet, the same relay rc_contact_sync_raf.pull_raf uses — and Lucy 1's
30-minute commission refresh (weekly_drop --refresh) picks it up and re-makes
the sheet with the Spectrum lines (pct_payout.rebuild, hand entries kept).

A pass when the report isn't posted yet, or when this Saturday's file is
already handed over, does nothing.

    python -m automations.commission_sheet.credico_pull            # dry run: look only
    python -m automations.commission_sheet.credico_pull --write    # download + hand off
    python -m automations.commission_sheet.credico_pull --show     # what's handed over

Python 3.9-safe. Cross-platform.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path
from typing import Optional

from automations.commission_sheet import credico as CR
from automations.commission_sheet import set_credico_login as LOGIN

ARC_URL = "https://arc.credico.com/"
REPORTS_URL = ARC_URL + "#/dashboard/sales-management"
OFFICE = "Alphalete Marketing"
LOCATION = "USA"
#: control-sheet tab Lucy 4 writes and Lucy 1 reads
TAB = "Credico Commissions"
#: Lucy 1's RH-sheet pass (weekly_drop --refresh), queued right after a handoff.
REFRESH_REPORT = "commission_refresh_0930"
PROFILE_DIR = Path.home() / ".config" / "recruiting-report" / "credico_profile"
TIMEOUT_MS = 60000


def _log(msg=""):
    print(msg, flush=True)


def target_saturday(today: Optional[dt.date] = None) -> dt.date:
    """This week's report: the Sunday on/before today (the RH sheet's week) + 6."""
    today = today or dt.date.today()
    sunday = today - dt.timedelta(days=(today.weekday() + 1) % 7)
    return sunday + dt.timedelta(days=6)


# --- the handoff ---------------------------------------------------------------
def fetch(log=_log) -> Optional[dict]:
    """The handed-over envelope {"pulled","saturday","filename","xlsx"} or None."""
    try:
        from automations.rc_contact_sync.status_probe import CONTROL_SHEET
        from automations.recruiting_report import fill as _fill
        t = _fill._client().open_by_key(CONTROL_SHEET).worksheet(TAB)
        chunks = [c[0] for c in t.get_values("A1:A400") if c and c[0]]
        return json.loads(base64.b64decode("".join(chunks))) if chunks else None
    except Exception as e:                                  # noqa: BLE001
        log("credico handoff: nothing readable on %r (%s)" % (TAB, type(e).__name__))
        return None


def save_xlsx(env: dict, folder: Path) -> Path:
    """Write the handed-over file to `folder` and return its path."""
    out = Path(folder) / (env.get("filename") or "credico.xlsx")
    out.write_bytes(base64.b64decode(env["xlsx"]))
    return out


# --- the site --------------------------------------------------------------------
def _signed_in(page) -> bool:
    return "#/login" not in page.url


def _sign_in(page, log=_log):
    user, pw = LOGIN.load()
    if not user or not pw:
        raise RuntimeError("no Credico login on this machine — run "
                           "python -m automations.commission_sheet.set_credico_login")
    log("signing in to Credico ARC as %s" % user)
    page.fill("input[ng-model='login.credentials.username']", user)
    page.fill("input[ng-model='login.credentials.password']", pw)
    page.select_option("select[ng-model='login.instance']", label=LOCATION)
    page.click("input[type=submit]")
    page.wait_for_function("() => !location.hash.includes('/login')", timeout=TIMEOUT_MS)
    if not _signed_in(page):
        raise RuntimeError("Credico sign-in didn't go through — check the saved login")


def download(saturday: dt.date, folder: Path, *, headless=True, log=_log) -> Optional[Path]:
    """The <saturday> Commissions.xlsx into `folder`, or None when not posted yet."""
    from patchright.sync_api import sync_playwright
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    day = saturday.strftime("%Y-%m-%d")
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(PROFILE_DIR), headless=headless, accept_downloads=True)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(ARC_URL, wait_until="networkidle", timeout=TIMEOUT_MS)
            page.wait_for_timeout(1500)
            if not _signed_in(page):
                _sign_in(page, log=log)
            page.goto(REPORTS_URL, wait_until="networkidle", timeout=TIMEOUT_MS)
            page.get_by_text("Fee Reports", exact=True).first.click()
            page.wait_for_timeout(2500)
            dates = page.get_by_text(day, exact=True)
            if dates.count() == 0:
                log("the %s report isn't posted yet" % day)
                return None
            dates.first.click()
            page.wait_for_timeout(2000)
            page.get_by_text(OFFICE, exact=True).first.click()
            page.wait_for_timeout(2000)
            name = "%s~%s~Commissions.xlsx" % (day, OFFICE)
            link = page.get_by_text(name, exact=True)
            if link.count() == 0:
                log("the %s report is there but has no %r yet" % (day, name))
                return None
            with page.expect_download(timeout=TIMEOUT_MS) as dl:
                link.first.click()
            out = Path(folder) / name
            dl.value.save_as(str(out))
            log("downloaded %s (%s bytes)" % (name, "{:,}".format(out.stat().st_size)))
            return out
        finally:
            ctx.close()


def run(write: bool, headless=True, log=_log) -> int:
    sat = target_saturday()
    env = fetch(log=log)
    if env and env.get("saturday") == sat.isoformat():
        log("the %s file is already handed over (%s) — nothing to do"
            % (sat, env.get("pulled")))
        return 0
    if not write:
        log("(dry run) would look for the %s report and hand it over; add --write" % sat)
        return 0
    work = Path(tempfile.mkdtemp(prefix="credico_"))
    path = download(sat, work, headless=headless, log=log)
    if path is None:
        return 0
    head, rows = CR.read(path)                      # refuse a file we can't use
    got = CR.week_saturday(rows, head)
    if got != sat:
        raise RuntimeError("downloaded file is for %s, wanted %s" % (got, sat))
    from automations.rc_contact_sync.status_probe import _upload_bytes
    data = path.read_bytes()
    envl = {"pulled": dt.datetime.now().isoformat(timespec="seconds"),
            "saturday": sat.isoformat(), "filename": path.name,
            "lines": len(rows), "xlsx": base64.b64encode(data).decode()}
    if not _upload_bytes(json.dumps(envl).encode(), TAB, log=log):
        log("HANDOFF FAILED — Lucy 1 will not see this file")
        return 1
    log("handed over: %d Credico line(s) for %s" % (len(rows), sat))
    # Lucy 1 adds it now, not on its next 30-min pass (Maud 2026-12-09)
    try:
        from automations.day_orchestrator import mini_control as MC
        MC.enqueue("rerun", REFRESH_REPORT, by="credico_pull", machine="Lucy 1", auto=True)
        log("queued %s on Lucy 1 — Spectrum goes on the RH sheet in a few minutes"
            % REFRESH_REPORT)
    except Exception as e:                          # noqa: BLE001
        log("could not queue Lucy 1 (%s: %s) — it adds Spectrum on its next 30-min pass"
            % (type(e).__name__, e))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="download + hand over")
    ap.add_argument("--show", action="store_true", help="what's handed over now")
    ap.add_argument("--headed", action="store_true", help="show the browser")
    a = ap.parse_args(argv)
    if a.show:
        env = fetch()
        if not env:
            _log("nothing handed over")
            return 0
        _log("%s for %s, %s line(s), pulled %s" % (env.get("filename"), env.get("saturday"),
                                                  env.get("lines"), env.get("pulled")))
        return 0
    try:
        return run(a.write, headless=not a.headed)
    except RuntimeError as e:
        _log("STOPPED: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
