"""Owner commission sheets on a clock (Maud 2026-12-07) — runs on Lucy 4.

  build  TUESDAY 11:30 PM: for every owner in owner_pct.OWNERS with
         "scheduled": True — pull their newest DD + Order Log, check it is
         last week's (else stop: Tableau hasn't published yet), build the
         sheet (their "option"; Option 2 = everyone 35%, owner updates) and
         upload it to <owner>/Commission Sheets as "<INI> M.D.YY".
  sync   WEDNESDAY 1 AM + every 30 min 8 AM-8 PM (--email: the owner's
         weekly email, once — owner_email.py): on this week's sheet, move any % typed on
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
    cf = O.comm_folder(svc, folder, write=False, sub=O.OWNERS.get(owner, {}).get("comm_sub"))
    if not cf:
        return None
    name = O.sheet_name(owner, sunday)
    hit = [f for f in O._children(svc, cf) if f["name"].strip() == name]
    return hit[0]["id"] if hit else None


#: Owners with no DD lines this week (new, no sales yet — e.g. Vincent Dodson,
#: Maud 12/7): skipped quietly, no sheet, no email, not a failure. Remembered
#: per week once Wednesday's first sync confirms it, so later syncs don't
#: re-pull Tableau for them every 30 minutes.
NO_DD_STATE = Path.home() / ".config" / "recruiting-report" / "owner_comm_no_dd.json"


class NoDD(Exception):
    pass


def _no_dd(owner, sunday, remember=False):
    import json
    st = json.loads(NO_DD_STATE.read_text()) if NO_DD_STATE.exists() else {}
    key = f"{owner}|{sunday.isoformat()}"
    if remember:
        st[key] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
        NO_DD_STATE.parent.mkdir(parents=True, exist_ok=True)
        NO_DD_STATE.write_text(json.dumps(st, indent=1))
    return key in st


_SCOPE_DD = {}


def scope_dd(scope):
    """One DD download per scope (Captain / Downline) per run, shared by every
    owner — 30+ owners one download each would run past Wednesday 1 AM."""
    if scope not in _SCOPE_DD:
        from urllib.parse import quote
        from automations.pay_structure.dd_pull import DD_SHEET, DD_VIEW
        from automations.shared.tableau_patchright import (download_crosstab_patchright,
                                                           tableau_session)
        dd = Path(tempfile.mkdtemp(prefix="owner_weekly_dd_")) / f"dd_{scope}.csv"
        url = f"{DD_VIEW}?{quote('Downline or Captain')}={quote(scope)}"
        try:                                 # (download_crosstab_patchright retries 3x)
            with tableau_session(headless=True) as page:
                download_crosstab_patchright(url, DD_SHEET, dd, page=page, verbose=False)
        except Exception as e:               # noqa: BLE001
            _log(f"   whole {scope} DD wouldn't download ({str(e)[:100]}) — "
                 "pulling each owner's DD on its own instead")
            _SCOPE_DD[scope] = None
            return None
        _SCOPE_DD[scope] = dd
        _log(f"   (pulled the {scope} DD once for everyone)")
    return _SCOPE_DD[scope]


def _pull(owner):
    # "no DD" only when the DD came down fine and has no lines for this owner;
    # a failed download is a real failure (shows on the Hub card)
    shared = scope_dd(O.scope(owner))
    dd, ol = O.pull(owner, tempfile.mkdtemp(prefix="owner_weekly_"), dd=shared)
    rows = read_crosstab(Path(dd))
    ix = {n.strip(): i for i, n in enumerate(rows[0])}
    mine = [r for r in rows[2:]
            if P._name_key(r[ix["cl.ICD Owner Name"]]) == P._name_key(O.tableau_name(owner))]
    if not mine:
        raise NoDD("no DD lines")
    return dd, ol, mine, ix


def build(owner):
    sunday = last_sunday()
    _log(f"== {owner}: build for WE {sunday:%m/%d}")
    if this_weeks_sheet(owner, sunday):
        _log(f"   {O.sheet_name(owner, sunday)!r} already there — nothing to build")
        return True
    if _no_dd(owner, sunday):
        _log("   no DD lines this week (already checked) — skipped, no sheet / email")
        return True
    try:
        dd, ol, mine, ix = _pull(owner)
    except NoDD:
        _log(f"   no DD lines in Tableau for {owner} — no sales yet? skipped, no sheet / email")
        return "no_dd"
    got = P.dd_sunday(mine, ix)
    if got != sunday:
        _log(f"   STOPPED: Tableau's newest DD for {owner} is WE {got}, not WE {sunday} "
             "— not published yet; Wednesday's sync will try again")
        return False
    O.run(owner, dd, ol, upload=True)
    return True


def sync(owner, email=False):
    sunday = last_sunday()
    _log(f"== {owner}: sync WE {sunday:%m/%d}")
    sid = this_weeks_sheet(owner, sunday)
    if not sid:
        _log("   no sheet for this week yet — building it first")
        b = build(owner)
        if b == "no_dd":
            _no_dd(owner, sunday, remember=True)     # Wednesday: stop re-checking today
            return True
        if not b:
            return False
        sid = this_weeks_sheet(owner, sunday)
        if not sid:
            return False
    ok = True
    try:
        O.sync(owner, sid, write=True, log=_log)
    except O.NeedsMaud as e:                 # e.g. no All in One: still email the sheet
        _log(f"   PNL STOPPED — ask Maud: {e}")
        ok = False
    if email and O.OWNERS.get(owner, {}).get("email", True):   # Wednesday, once a week
        from automations.commission_sheet import owner_email
        owner_email.send_week(owner, sid, sunday, log=_log)
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=("build", "sync"))
    ap.add_argument("--owner")
    ap.add_argument("--email", action="store_true",
                    help="sync: also send this week's email (once per owner)")
    a = ap.parse_args(argv)
    todo = owners(a.owner)
    if not todo:
        _log("no scheduled owners (owner_pct.OWNERS[...]['scheduled'])")
        return 0
    bad = []
    for o in todo:
        try:
            ok = build(o) if a.mode == "build" else sync(o, email=a.email)
            ok = bool(ok)                            # "no_dd" = skipped, not a failure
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
