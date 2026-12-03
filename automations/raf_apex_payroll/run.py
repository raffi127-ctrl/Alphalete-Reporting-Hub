"""Raf's Thursday Apex payroll -- the RH commission sheet into Apex Payroll Entry.

    python -m automations.raf_apex_payroll.run               # DRY RUN (default): read + show the plan
    python -m automations.raf_apex_payroll.run --write       # save the lines in Apex
    python -m automations.raf_apex_payroll.run --we 2026-12-06 --write

WHY (Maud 2026-12-03: "I want you to login without me"). Until now Claude typed
every rep into Apex by hand each Thursday in Maud's Chrome. Lucy now does it
by herself with Maud's own Apex user (no 2-step code).

WHEN: hand-run only. Maud says the week's commission sheet + PNL are final,
then Claude queues it on Lucy 4 through the Mini Control queue:
    rerun raf_apex_payroll            -> dry run (shows the plan)
    rerun raf_apex_payroll --write    -> saves in Apex
Never scheduled: payroll must not go in before her OK.

What it does:
  1. reads the RH sheet for the week (default: last Sunday) -- payout tab +
     Extra Payouts notes (sheet.py);
  2. opens Apex under the lock, finds that week's pay period, refuses if it is
     already submitted (Locked) or complete;
  3. works out each rep's Commission Adjustment / Bonus / Net Pay Addition
     (plan.py: Final Pay - Clawback, never Amjad or Jay, ...);
  4. --write: saves ONLY the lines that differ, one PUT each (what "Save &
     Recalculate" sends), then reads the period back and checks every line +
     the Sales Rep Payroll Total. NEVER submits -- Maud submits.
Prints names and totals only.
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

from automations.raf_apex_payroll import apex as A
from automations.raf_apex_payroll import plan as PL
from automations.raf_apex_payroll import sheet as S


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def last_sunday(today: dt.date) -> dt.date:
    return today - dt.timedelta(days=today.weekday() + 1)


def check(after: dict, plan: PL.Plan) -> list:
    """Lines that did not end up as planned (names only)."""
    by_pp = {int(e["PayPeriodID"]): e for e in A.sales_entries(after)}
    bad = []
    for c in plan.changes:
        e = by_pp.get(c.pay_period_id) or {}
        for k, v in c.target.items():
            got = e.get(k)
            ok = (str(got or "").strip() == str(v).strip()) if k == "Comments" \
                else abs(round(float(got or 0), 2) - round(float(v), 2)) < PL.CENT
            if not ok:
                bad.append(f"{c.apex_name} ({k})")
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--we", type=dt.date.fromisoformat, help="week-ending Sunday (default: last Sunday)")
    ap.add_argument("--write", action="store_true", help="save in Apex (default is a dry run)")
    ap.add_argument("--show", action="store_true", help="show the browser (debug)")
    a = ap.parse_args(argv)
    we = a.we or last_sunday(dt.date.today())
    mode = "WRITE" if a.write else "DRY RUN (nothing saved)"
    log(f"Raf Apex payroll WE {we:%m/%d/%Y} -- {mode}")

    try:
        f, reps = S.read(we)
    except S.SheetError as e:
        log(f"STOPPED -- {e}")
        return 1
    log(f"sheet: {f['name']} -- {len(reps)} rows")

    try:
        with A.session(write=a.write, headless=not a.show, log=log) as ax:
            per = ax.period(PL_CORP, we)
            pid = int(per["PayrollID"])
            if per.get("Locked") or per.get("Complete"):
                log(f"STOPPED -- Apex pay period {pid} is already "
                    f"{'complete' if per.get('Complete') else 'submitted'}; nothing changed")
                return 1
            before = ax.payroll(pid)
            if not before.get("CanUpdate", True):
                log(f"STOPPED -- this Apex login cannot edit pay period {pid}")
                return 1
            entries = A.sales_entries(before)
            plan = PL.build(reps, entries)
            log(f"Apex pay period {pid} ({str(per['StartDate'])[:10]} .. {str(per['EndDate'])[:10]}), "
                f"{len(entries)} sales reps in Apex; now ${float(before.get('SalesPayrollTotal') or 0):,.2f}")
            for line in plan.lines():
                log("  " + line)
            if not a.write:
                for c in plan.changes:
                    log(f"  would save: {c.apex_name}")
                log("dry run -- nothing saved in Apex")
                return 0

            by_pp = {int(e["PayPeriodID"]): e for e in entries}
            failed = []
            for c in plan.changes:
                ok, status = ax.save_entry(pid, PL.entry_body(by_pp[c.pay_period_id], c.target))
                if not ok:
                    failed.append(f"{c.apex_name} ({status})")
            log(f"saved {len(plan.changes) - len(failed)} of {len(plan.changes)} lines")
            after = ax.payroll(pid)
            total = round(float(after.get("SalesPayrollTotal") or 0), 2)
            bad = check(after, plan)
            if failed:
                log("  NOT saved: " + ", ".join(failed))
            if bad:
                log("  read back different from the plan: " + ", ".join(bad))
            if abs(total - plan.expected_total) >= PL.CENT:
                log(f"  Sales Rep Payroll Total ${total:,.2f} -- expected ${plan.expected_total:,.2f}")
            if failed or bad or abs(total - plan.expected_total) >= PL.CENT:
                log("FINISHED WITH PROBLEMS -- check Apex before submitting")
                return 1
            log(f"DONE -- Sales Rep Payroll Total ${total:,.2f} (matches). NOT submitted: "
                "Maud reviews and clicks Submit Payroll.")
            return 0
    except A.ApexError as e:
        log(f"STOPPED -- {e}")
        return 1


PL_CORP = 109136      # Alphalete Marketing Inc. (accounts.PAYROLL_ACCOUNTS)

if __name__ == "__main__":
    sys.exit(main())
