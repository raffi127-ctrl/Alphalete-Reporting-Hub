"""Owner commission sheets on a clock (Maud 2026-12-07) — runs on Lucy 4.

  build  TUESDAY 11:30 PM: for every owner in owner_pct.OWNERS with
         "scheduled": True — pull their newest DD + Order Log, check it is
         last week's (else stop: Tableau hasn't published yet), build the
         sheet (their "option"; Option 2 = everyone 35%, owner updates) and
         upload it to <owner>/Commission Sheets as "<INI> M.D.YY".
  sync   WEDNESDAY every 30 min: on this week's sheet, move any % typed on
         the payout tab to the rep tab, re-lay the rep-tab tops, then push
         the sheet to the owner's All in One PNL so manual changes land
         there (fill_pnl only rewrites cells it wrote; owners with
         "pnl": False — test owners like Cy — are a dry run).
         No sheet yet for the week (late Tableau) -> it builds first.

Clock: LaunchAgent com.alphalete.owner-comm-sheets on Lucy 4
(deploy/owner_comm_sheets.sh picks build on Tuesday, sync otherwise).

    python -m automations.commission_sheet.owner_weekly build [--owner X]
    python -m automations.commission_sheet.owner_weekly sync  [--owner X]
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
from pathlib import Path

from automations.commission_sheet import owner_pct as O
from automations.commission_sheet import pct_payout as P
from automations.commission_sheet.sources import read_crosstab


def _log(m=""):
    print(m, flush=True)


def last_sunday(today=None):
    """The Sunday that ended last week (Mon -> yesterday, Sun -> a week ago)."""
    today = today or dt.date.today()
    return today - dt.timedelta(days=today.weekday() + 1)


def owners(only=None):
    out = [o for o, c in O.OWNERS.items() if c.get("scheduled")]
    return [o for o in out if not only or o.lower() == only.lower()]


def this_weeks_sheet(owner, sunday):
    from automations.commission_sheet.drive_auth import service
    svc = service()
    folder, _ = O.owner_folder(svc, owner, need_board=False)
    cf = O.comm_folder(svc, folder, write=False)
    if not cf:
        return None
    name = O.sheet_name(owner, sunday)
    hit = [f for f in O._children(svc, cf) if f["name"].strip() == name]
    return hit[0]["id"] if hit else None


def build(owner):
    sunday = last_sunday()
    _log(f"== {owner}: build for WE {sunday:%m/%d}")
    if this_weeks_sheet(owner, sunday):
        _log(f"   {O.sheet_name(owner, sunday)!r} already there — nothing to build")
        return True
    dd, ol = O.pull(owner, tempfile.mkdtemp(prefix="owner_weekly_"))
    rows = read_crosstab(Path(dd))
    ix = {n.strip(): i for i, n in enumerate(rows[0])}
    got = P.dd_sunday([r for r in rows[2:]
                       if P._name_key(r[ix["cl.ICD Owner Name"]]) == P._name_key(owner)], ix)
    if got != sunday:
        _log(f"   STOPPED: Tableau's newest DD for {owner} is WE {got}, not WE {sunday} "
             "— not published yet; Wednesday's sync will try again")
        return False
    O.run(owner, dd, ol, upload=True)
    return True


def sync(owner):
    sunday = last_sunday()
    _log(f"== {owner}: sync WE {sunday:%m/%d}")
    sid = this_weeks_sheet(owner, sunday)
    if not sid:
        _log("   no sheet for this week yet — building it first")
        if not build(owner):
            return False
        sid = this_weeks_sheet(owner, sunday)
        if not sid:
            return False
    O.sync(owner, sid, write=True, log=_log)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=("build", "sync"))
    ap.add_argument("--owner")
    a = ap.parse_args(argv)
    todo = owners(a.owner)
    if not todo:
        _log("no scheduled owners (owner_pct.OWNERS[...]['scheduled'])")
        return 0
    bad = []
    for o in todo:
        try:
            ok = (build if a.mode == "build" else sync)(o)
        except O.NeedsMaud as e:
            _log(f"   STOPPED — ask Maud: {e}")
            ok = False
        except Exception as e:                       # noqa: BLE001 — next owner still runs
            _log(f"   !! {o}: {type(e).__name__}: {e}")
            ok = False
        if not ok:
            bad.append(o)
    _log(f"done — {len(todo) - len(bad)}/{len(todo)} ok" + (f"; check: {bad}" if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
