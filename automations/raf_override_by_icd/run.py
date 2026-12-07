"""Raf's 'Override by ICD' — the same thing Lucy does for Carlos, on Raf's Monthly PNL sheet.

    Maud 2026-12-07: "Lucy does this for Carlos 'Override by ICD updated' - can she do the exact same for Rafael?"

WHAT IT DOES (daily):
  1. Pulls Tableau → Overrides ICD View → MY OVERRIDE SUMMARY for the current period ± 1 (SCI adjusts
     prior weeks, so a re-pulled period replaces its rows) and upserts it into the
     'Override by ICD (Tableau)' tab of "Monthly PNL - Raf's Accounts". Same code as Carlos's
     (carlos_security_ledger.write_override_by_icd), pointed at Raf's sheet.
  2. When the newest week (or its total) changed since the last picture, exports the grid at I1
     (ICD + Total + 8 newest weeks, colored by pay period) as a PNG and sends it to a group DM of
     Raf + Maud from Lucy: "Override by ICD updated · newest P12 · wk 11/29 = $5,975".

WHY IT MUST RUN ON A RAF BOX: "MY Override Summary" is whoever Tableau is signed in as. Lucy 2 is
Carlos (chidalgo); Lucy 1/3/4 are Raf (rhidalgo). The run refuses to pull anywhere else so Carlos's
overrides can never land on Raf's sheet.

FIRST RUN: if the tab is missing it is copied from Carlos's tab (keeps the grid formula + the
pay-period colors), its data rows A2:G are cleared, then filled with Raf's numbers. While the tab has no
data rows the pull backfills every period of the year (newest first), not just the current ± 1.

  python -m automations.raf_override_by_icd.run                     # daily: refresh + picture if new week
  python -m automations.raf_override_by_icd.run --periods 1,2,...,12 # backfill
  python -m automations.raf_override_by_icd.run --no-pull --picture force --dry-run
Python 3.9-safe; macOS + Windows.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import tempfile
from pathlib import Path

from automations.carlos_finance.tiller_sync import _svc, log
from automations.carlos_finance import snapshots as snap
from automations.carlos_security_ledger import run as ledger

RAF_PNL = "1M2Vy2qo3N1AND1tVuKugtT_FizYw_6lBD3t2tcRLFYg"   # Monthly PNL - Raf's Accounts
RAF_LOGIN = "rhidalgo"
ICD_TAB = ledger.ICD_TAB                                    # 'Override by ICD (Tableau)' — same name as Carlos's
RAF_SLACK, MAUD_SLACK = "U045Z8N0ZQC", "U045USN7NCD"        # resources/owner-slack-ids.md
GROUP = [RAF_SLACK, MAUD_SLACK]
WORK = Path.home() / ".config" / "recruiting-report" / "raf_override_by_icd"
STATE = WORK / "state.json"


def _check_login() -> None:
    from automations.shared import fleet
    from automations.shared.hub_identity import machine_name
    name = machine_name()
    m = fleet.get(name)
    acct = getattr(m, "ownerville_account", None)
    if acct != RAF_LOGIN:
        raise SystemExit("refusing to pull: %s is signed in to Tableau as %s, not Raf (%s). "
                         "Run on Lucy 1, 3 or 4." % (name, acct or "unknown", RAF_LOGIN))


def ensure_tab(svc) -> str:
    gids = snap._gids(svc, RAF_PNL)
    if ICD_TAB in gids:
        return "tab already there"
    src = snap._gids(svc, ledger.PNL_SHEET_ID)[ICD_TAB]
    new = svc.sheets().copyTo(spreadsheetId=ledger.PNL_SHEET_ID, sheetId=src,
                              body={"destinationSpreadsheetId": RAF_PNL}).execute()
    svc.batchUpdate(spreadsheetId=RAF_PNL, body={"requests": [{"updateSheetProperties": {
        "properties": {"sheetId": new["sheetId"], "title": ICD_TAB}, "fields": "title"}}]}).execute()
    svc.values().clear(spreadsheetId=RAF_PNL, range="'%s'!A2:G5000" % ICD_TAB).execute()
    return "copied Carlos's tab layout to Raf's sheet (data rows cleared)"


def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:  # noqa: BLE001
        return {}


def picture(svc, mode: str, dry: bool, out_dir: Path) -> str:
    rng, week, total = snap.icd_grid(svc, RAF_PNL)
    if not week or week.startswith("#"):   # empty tab → the grid formula shows #N/A
        return "picture: grid is empty — nothing sent"
    st = _state()
    key = "%s|%s" % ("wk " + week.split("wk ")[-1] if "wk " in week else week, total)
    if mode != "force" and key == st.get("icd_key"):
        return "picture: no change (%s = %s) — not sent" % (week, total)
    gid = snap._gids(svc, RAF_PNL)[ICD_TAB]
    png = snap.export_png(gid, rng, out_dir / ("raf-override-by-icd-%s.png" % dt.date.today().isoformat()), sheet_id=RAF_PNL)
    from automations.shared.slack_metrics_post import dm_users_with_file
    res = dm_users_with_file(png, users=GROUP, comment="Override by ICD updated · newest %s = %s" % (week, total),
                             file_name=png.name, dry_run=dry)
    if not dry:
        st.update(icd_key=key, last_sent=dt.datetime.now().isoformat(timespec="seconds"))
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(st, indent=1))
    return "picture (%s, %s): %s -> %s" % (week, total, png, json.dumps(res)[:200])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--periods", default="", metavar="1,2,…", help="periods to pull (default: this month's period ± 1)")
    ap.add_argument("--no-pull", action="store_true", help="skip Tableau; only (re)make the picture from the tab")
    ap.add_argument("--picture", choices=["auto", "force", "off"], default="auto", help="auto = only when the newest week changed")
    ap.add_argument("--dry-run", action="store_true", help="make the picture but don't DM or save state")
    ap.add_argument("--out", help="folder to keep the PNG (default: temp)")
    a = ap.parse_args(argv)
    svc = _svc()
    log(ensure_tab(svc))
    if not a.no_pull:
        _check_login()
        m = dt.date.today().month
        periods = [int(x) for x in a.periods.split(",") if x.strip()]
        if not periods:
            have = svc.values().get(spreadsheetId=RAF_PNL, range="'%s'!A2:A3" % ICD_TAB).execute().get("values", [])
            # empty tab = first run on the Lucy box → backfill the whole year so the grid has history
            periods = [x for x in (m + 1, m, m - 1) if 1 <= x <= 13] if have else list(range(min(m + 1, 13), 0, -1))
        log(ledger.write_override_by_icd(svc, periods, sheet_id=RAF_PNL, out_dir=WORK))
    if a.picture != "off":
        out = Path(a.out) if a.out else Path(tempfile.mkdtemp())
        out.mkdir(parents=True, exist_ok=True)
        log(picture(svc, a.picture, a.dry_run, out))
    if not a.dry_run and not a.no_pull:
        from automations.shared.run_manifest import mark_clean
        mark_clean("raf_override_by_icd", kind="step")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
