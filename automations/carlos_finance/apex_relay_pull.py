"""Carlos's Apex payroll -> 'Payroll (Apex)' + 'Apex Net Pay Detail' on his P&L,
read on HIS relay machine (Lucy Eco), not in a Chrome window on Lucy 2.

Why (Carlos 2027-01-02: "Through Lucy eco and my relay machine you have access
to my apex"): the Lucy 2 Chrome session kept expiring and needed him to sign in
by hand. His relay machine holds his own Apex login (carlos_sterling/apex.py)
and signs in by itself, read-only. This asks it, over the office-jobs relay,
for the newest N finished pay periods (carlos_sterling/paperwork.payroll) and
upserts what comes back, keyed by period end -- same rows, same shape as
carlos_payroll_pull. Re-running is harmless.

    python -m automations.carlos_finance.apex_relay_pull              # newest 3
    python -m automations.carlos_finance.apex_relay_pull --periods 4
    python -m automations.carlos_finance.apex_relay_pull --dry-run
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import time

OFFICE = "carlos-b2batt"
KIND = "bg_services"          # the relay only takes kinds it knows; status.run_job routes by "what"
WAIT_S = 40 * 60


def ask(periods: int, log=print, wait_s: int = WAIT_S) -> dict:
    from automations.office_admin import relay_client as RC
    jid = RC.request_job(OFFICE, KIND, {"what": "payroll", "periods": periods}, mode="live")
    log(f"asked the relay machine for {periods} pay period(s), job {jid}")
    end = time.time() + wait_s
    while time.time() < end:
        time.sleep(30)
        s = RC.job_status(OFFICE, jid)
        if s.get("answered"):
            return s.get("result") or {}
    raise SystemExit(f"the relay machine did not answer in {wait_s // 60} minutes (job {jid})")


def _tot(t: dict) -> dict:
    keys = ("Owner", "Office Admins", "Sales Reps", "Contractors", "Company",
            "OwnerDraw", "OwnerOther", "AdminAdd", "RepAdd", "Deduct")
    return {k: float(t.get(k) or 0) for k in keys}


def write(res: dict, dry_run: bool, log=print) -> int:
    from automations.carlos_payroll_pull import run as AP
    from automations.carlos_finance.tiller_sync import _svc
    periods = res.get("periods") or []
    if res.get("status") != "done" or not periods:
        log(f"relay machine said: {res.get('status')} -- {res.get('error') or 'no periods'}")
        return 1
    svc = _svc()
    for p in sorted(periods, key=lambda x: x["per"][1]):
        per = tuple(dt.date.fromisoformat(x) for x in p["per"])
        log(AP.upsert_row(per, _tot(p["tot"]), p.get("file") or "", dry_run))
        rows = p.get("people") or []
        pend = (per[1] - AP.EPOCH).days
        if dry_run:
            log(f"DRY-RUN {len(rows)} net-pay detail rows for {per[1]}")
            continue
        vals = svc.values().get(spreadsheetId=AP.PNL_SHEET_ID, range=f"'{AP.DETAIL_TAB}'!A1:K3000",
                                valueRenderOption="UNFORMATTED_VALUE").execute().get("values", []) or [AP.DETAIL_HEADER]
        keep = [r for r in vals[1:] if not (len(r) > 1 and r[1] == pend)]
        new = sorted(keep + rows, key=lambda r: (r[1], r[3], r[4]), reverse=True)
        svc.values().clear(spreadsheetId=AP.PNL_SHEET_ID, range=f"'{AP.DETAIL_TAB}'!A1:K3000").execute()
        svc.values().update(spreadsheetId=AP.PNL_SHEET_ID, range=f"'{AP.DETAIL_TAB}'!A1:K{len(new) + 1}",
                            valueInputOption="RAW", body={"values": [AP.DETAIL_HEADER] + new}).execute()
        log(f"net-pay detail: {len(rows)} rows for period ending {per[1]}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--periods", type=int, default=3)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    return write(ask(a.periods), a.dry_run)


if __name__ == "__main__":
    sys.exit(main())
