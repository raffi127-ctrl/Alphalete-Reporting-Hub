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
import time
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


#: owner -> why their run came back short this pass, when it returned False
#: without raising (Tableau not published, PNL stopped). Read by main().
_WHY = {}

TABLEAU_LATE = "Tableau hasn't published last week's DD yet"

#: Lucy 4's Sheets identity — what a folder needs to be shared with.
SHEETS_ACCOUNT = "alphaletereporting" + "@gmail.com"


def explain(err) -> str:
    """One plain-English reason (with the fix) for an owner that failed.

    2026-12-09: 15 of 31 owners failed and #claudecorrections only said
    "Owner Commission Sheets failed"; the why (an empty PermissionError, a
    Drive 403/404) was in a log on Lucy 4. Megan: put the detail in the alert."""
    if isinstance(err, str):
        return err
    msg = str(err)
    if isinstance(err, PermissionError) or "PermissionError" in type(err).__name__:
        return ("Lucy 4 can't open the owner's Drive folder — share the folder with "
                f"{SHEETS_ACCOUNT} (Editor)")
    if "insufficientParentPermissions" in msg:
        return "Raf's Drive account can't save into the owner's folder — give it Editor on the folder"
    if "notFound" in msg or "File not found" in msg:
        return "the Drive folder saved for this owner doesn't exist anymore — which folder is theirs?"
    if "Notify people" in msg or "no Google account" in msg:
        return "couldn't share the sheet: one of the owner's emails isn't a Google account"
    if isinstance(err, O.NeedsMaud):
        return f"needs Maud: {msg[:160]}"
    return f"{type(err).__name__}: {msg[:160]}"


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
        return "no_dd"
    try:
        dd, ol, mine, ix = _pull(owner)
    except NoDD:
        _log(f"   no DD lines in Tableau for {owner} — no sales yet? skipped, no sheet / email")
        return "no_dd"
    got = P.dd_sunday(mine, ix)
    if got != sunday:
        _log(f"   STOPPED: Tableau's newest DD for {owner} is WE {got}, not WE {sunday} "
             "— not published yet; Wednesday's sync will try again")
        _WHY[owner] = TABLEAU_LATE + " — the next run tries again"
        return False
    O.run(owner, dd, ol, upload=True)
    return True


def sync(owner, email=False):
    sunday = last_sunday()
    _log(f"== {owner}: sync WE {sunday:%m/%d}")
    sid = this_weeks_sheet(owner, sunday)
    if not sid and _no_dd(owner, sunday):
        # 12/9: Salik (no DD lines) was skipped fine at 1 AM, then every later
        # sync counted him as a failure — build() says "already checked, skip"
        # (True), there's no sheet to find, and sync returned False.
        _log("   no DD lines this week (already checked) — skipped, no sheet / email")
        return True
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
            _WHY[owner] = "the sheet was built but isn't in the owner's Commission Sheets folder"
            return False
    ok = True
    try:
        O.sync(owner, sid, write=True, log=_log)
    except O.NeedsMaud as e:                 # e.g. no All in One: still email the sheet
        _log(f"   PNL STOPPED — ask Maud: {e}")
        _WHY[owner] = f"sheet emailed, but the PNL didn't update — needs Maud: {str(e)[:160]}"
        ok = False
    if email and O.OWNERS.get(owner, {}).get("email", True):   # Wednesday, once a week
        from automations.commission_sheet import owner_email
        owner_email.send_week(owner, sid, sunday, log=_log)
    return ok


# The internet or Google dropping out for a few minutes (2026-12-15: 27 of 30
# owners in one go). Those owners are done again after a wait, in this run.
NET_WAIT_S = 300
NET_TRIES = 2
_NET = ("ServerNotFoundError", "ConnectionError", "TransportError", "URLError",
        "gaierror", "ReadTimeout", "ConnectTimeout", "TimeoutError", "timeout",
        "RemoteDisconnected", "ConnectionResetError")


def _network(err) -> bool:
    return any(c.__name__ in _NET for c in type(err).__mro__)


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
    bad, why, net, tries = [], {}, [], 0
    queue = list(todo)
    while queue:
        o = queue.pop(0)
        last = not queue
        try:
            ok = build(o) if a.mode == "build" else sync(o, email=a.email)
            ok = bool(ok)                            # "no_dd" = skipped, not a failure
            if not ok:
                why[o] = explain(_WHY.get(o, "stopped without saying why — see the log"))
        except O.NeedsMaud as e:
            _log(f"   STOPPED — ask Maud: {e}")
            ok, why[o] = False, explain(e)
        except Exception as e:                       # noqa: BLE001 — next owner still runs
            _log(f"   !! {o}: {type(e).__name__}: {e}")
            ok, why[o] = False, explain(e)
            if _network(e) and tries < NET_TRIES:
                net.append(o)
                why.pop(o)
                ok = True                            # not decided yet
        if not ok:
            bad.append(o)
        if last and net:
            tries += 1
            _log(f"   the internet dropped for {len(net)} owner(s): waiting "
                 f"{NET_WAIT_S // 60} min, then them again ({tries}/{NET_TRIES})")
            time.sleep(NET_WAIT_S)
            queue, net = net, []
    _log(f"done — {len(todo) - len(bad)}/{len(todo)} ok" + (f"; check: {bad}" if bad else ""))
    _record_delivery(a.mode, todo, why, one_owner=bool(a.owner))
    _report(a.mode, len(todo), why)
    return 1 if bad else 0


def not_emailed(todo, sunday):
    """Owners still owed this week's email (no-DD owners aren't owed one)."""
    from automations.commission_sheet import owner_email
    sent = owner_email._sent()
    return [o for o in todo
            if O.OWNERS.get(o, {}).get("email", True)
            and f"{o}|{sunday.isoformat()}" not in sent
            and not _no_dd(o, sunday)]


def _record_delivery(mode, todo, why, one_owner=False):
    """Proof of delivery for shared/delivery_check, so a clean run closes its own
    alert ("ran clean, but nothing can confirm it DELIVERED", 2026-12-30).

    Delivered = every owner synced AND this week's email is out. One small file,
    overwritten each run. alert=False on a miss: _report() already posts the
    owner-by-owner alert. A build alone delivers nothing, so a clean one records
    nothing; a one-owner run can't speak for the rest. Never sinks the run."""
    if one_owner or (mode == "build" and not why):
        return
    try:
        from automations.shared import run_manifest
        owed = [] if mode == "build" else [
            o for o in not_emailed(todo, last_sunday()) if o not in why]
        missed = list(why) + [f"{o} (email not sent yet)" for o in owed]
        run_manifest.write_manifest(
            "owner_comm_sheets", kind="owner", failed=missed,
            succeeded=[o for o in todo if o not in why and o not in owed],
            retry_args=["sync", "--email"], alert=not missed)
        _log(f"   delivery record: {len(todo) - len(missed)}/{len(todo)} owners done")
    except Exception as e:                           # noqa: BLE001
        _log(f"   (delivery record skipped: {type(e).__name__}: {e})")


def alert_lines(mode, total, why):
    """(title, body) for #claudecorrections: owners grouped by reason."""
    groups = {}
    for owner, reason in why.items():
        groups.setdefault(reason, []).append(owner)
    title = (f":x: *Owner Commission Sheets ({mode})* — {len(why)} of {total} "
             "owner(s) didn't get their sheet/email")
    body = [f"• *{reason}*\n    {', '.join(owners)}"
            for reason, owners in sorted(groups.items(), key=lambda g: -len(g[1]))]
    if all(r.startswith(TABLEAU_LATE) for r in why.values()):
        body.append("_Nothing to do — the next run tries again on its own._")
    else:
        body.append("_*Needs a person:* the next run retries, but it fails again "
                    "until the fix above is done._")
    return title, body


def _report(mode, total, why):
    """Say WHAT failed, owner by owner, in the channel and on the Hub card.
    Best-effort: an alert never sinks the run."""
    try:
        from automations.day_orchestrator import hub_publish
        hub_publish.write_failure_reason(
            "owner_comm_sheets",
            (f"{len(why)} of {total} owners failed: " + "; ".join(
                sorted({r for r in why.values()}))) if why else "")
    except Exception:                                # noqa: BLE001
        pass
    if not why:
        return
    try:
        from automations.day_orchestrator import notify
        title, body = alert_lines(mode, total, why)
        # Red circle ("Needs one of you") unless every owner is only waiting on
        # Tableau: a missing share or a wrong folder is never fixed by the next
        # run, and the 12/9 thread said "Lucy has this, she re-runs it" (Eve).
        human = any(not r.startswith(TABLEAU_LATE) for r in why.values())
        notify.post_alert(title, body, tag="owner_comm_sheets",
                          incident="failure-owner_comm_sheets",
                          label="Owner Commission Sheets", needs_human=human)
    except Exception as e:                           # noqa: BLE001
        _log(f"   (corrections alert skipped: {e})")


if __name__ == "__main__":
    sys.exit(main())
