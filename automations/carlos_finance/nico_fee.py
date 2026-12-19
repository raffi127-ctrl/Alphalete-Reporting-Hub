"""Nico's management fee picture, every morning, to Carlos + Nico (Carlos 2026-12-19).

    "every morning you'll get updated charges from indeed so moving forward send this
     screenshot to nico and i via slack through lucy like you send other stuff"

The tab "Nico's management fee" on Carlos's Business & Personal P&L is all live formulas
(Indeed charges and Nico's payments come from the Ledger tab), so this only takes the
picture and posts it to ONE group DM from Lucy. Runs on Lucy 2 after the Tiller sync.
Refuses to send if the tab shows an error or a $0 Indeed week, and sends once a day.
Python 3.9-safe.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import tempfile
from pathlib import Path

from automations.carlos_finance.snapshots import CARLOS_SLACK, _gids, export_png
from automations.carlos_finance.tiller_sync import PNL, _svc, log

NICO_SLACK = "U047D64M0RW"   # Nico Murrugarra, resources/owner-slack-ids.md
GROUP = [CARLOS_SLACK, NICO_SLACK]
TAB = "Nico's management fee"
LOG_HEADER = "Week ending"
STATE = Path.home() / ".config" / "recruiting-report" / "carlos_nico_fee.json"


def check(rows: list) -> tuple:
    """(last row with something in it, problem or ""). rows = the tab's B:F as shown."""
    last = max((i for i, r in enumerate(rows) if any(str(c).strip() for c in r)), default=-1) + 1
    for i, r in enumerate(rows, 1):
        bad = [c for c in r if str(c).startswith("#")]
        if bad:
            return last, "row %d shows %s" % (i, bad[0])
    indeed = next((r for r in rows if r and str(r[0]).strip() == "Indeed"), [])
    amount = str(indeed[1]).replace("$", "").replace(",", "") if len(indeed) > 1 else ""
    try:
        if float(amount) <= 0:
            return last, "Indeed for the last finished week is %s" % indeed[1]
    except ValueError:
        return last, "no Indeed amount on the tab"
    if not any(r and str(r[0]).strip() == LOG_HEADER for r in rows):
        return last, "the week-by-week table is missing"
    return last, ""


def _sent_on() -> str:
    try:
        return json.loads(STATE.read_text()).get("sent", "")
    except Exception:  # noqa: BLE001
        return ""


def run(*, dry: bool, force: bool = False, out_dir: Path = None) -> int:
    today = dt.date.today()
    if not dry and not force and _sent_on() == today.isoformat():
        log("nico fee: already sent today, not sending again")
        return 0
    svc = _svc()
    rows = svc.values().get(spreadsheetId=PNL, range="'%s'!B1:F200" % TAB.replace("'", "''")).execute().get("values", [])
    last, problem = check(rows)
    if problem:
        log("nico fee: NOT sent, %s" % problem)
        return 1
    out = (out_dir or Path(tempfile.mkdtemp())) / ("nicos-management-fee-%s.png" % today.isoformat())
    png = export_png(_gids(svc)[TAB], "A1:G%d" % last, out, landscape=False)
    from automations.shared.slack_metrics_post import dm_users_with_file
    comment = "Nico's management fee · %s %d" % (today.strftime("%a %b"), today.day)
    res = dm_users_with_file(png, users=GROUP, comment=comment, file_name=png.name, dry_run=dry)
    log("nico fee: %s -> %s" % (png, json.dumps(res)[:200]))
    if dry:
        return 0
    if not res.get("ok"):
        return 1
    if res.get("mode") != "group_dm":
        log("WARNING nico fee: group DM failed, fell back to %s" % res.get("mode"))
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"sent": today.isoformat()}))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="make the picture, don't send")
    ap.add_argument("--force", action="store_true", help="send even if it already went out today")
    ap.add_argument("--out", help="folder to keep the PNG (default: temp)")
    a = ap.parse_args(argv)
    out = Path(a.out) if a.out else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    return run(dry=a.dry_run, force=a.force, out_dir=out)


if __name__ == "__main__":
    raise SystemExit(main())
