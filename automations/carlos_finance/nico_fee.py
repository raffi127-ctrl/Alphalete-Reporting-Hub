"""Nico's management fee picture, every morning, to Carlos + Nico (Carlos 2026-12-19).

    "every morning you'll get updated charges from indeed so moving forward send this
     screenshot to nico and i via slack through lucy like you send other stuff"

The tab "Nico's management fee" on Carlos's Business & Personal P&L is all live formulas
(Indeed charges and Nico's payments come from the Ledger tab), so this only takes the
picture and posts it to ONE group DM from Lucy. Runs on Lucy 2 after the Tiller sync.
Carlos 12/19 also asked for two override totals on it: his off Nico (a live formula on the tab) and
Nico's off Atef. The second lives in another workbook (the org override bulletin, filled Fridays), so
refresh_atef() copies it over before each picture.
Refuses to send if the tab shows an error, or $0 Indeed after Tuesday, and sends once a day.
Carlos 12/25: the middle box is THIS week (Indeed so far); the top tiles stay on the last full week.
Python 3.9-safe.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
import tempfile
from pathlib import Path

from automations.carlos_finance.snapshots import CARLOS_SLACK, _gids, export_png
from automations.carlos_finance.tiller_sync import PNL, _svc, log

NICO_SLACK = "U047D64M0RW"   # Nico Murrugarra, resources/owner-slack-ids.md
GROUP = [CARLOS_SLACK, NICO_SLACK]
TAB = "Nico's management fee"
LOG_HEADER = "Week ending"
BULLETIN = "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E"   # Alphalete Org/Captainship Reports
BULLETIN_TAB = "Org Overrides Ongoing Report"
NICO_ROW, ATEF_OWNER = "Nicolas Murrugarra", "Atef Choudhury"
ATEF_LABEL = "Nico's overrides off Atef"
STATE = Path.home() / ".config" / "recruiting-report" / "carlos_nico_fee.json"


def check(rows: list, today: dt.date = None) -> tuple:
    """(last row with something in it, problem or ""). rows = the tab's B:F as shown.
    The Indeed line is THIS week's charges so far (Carlos 12/25), so $0 is normal early in the week
    (Sunday-Tuesday: nothing has posted yet). Later in the week $0 means the Ledger feed broke."""
    last = max((i for i, r in enumerate(rows) if any(str(c).strip() for c in r)), default=-1) + 1
    for i, r in enumerate(rows, 1):
        bad = [c for c in r if str(c).startswith("#")]
        if bad:
            return last, "row %d shows %s" % (i, bad[0])
    indeed = next((r for r in rows if r and str(r[0]).strip() == "Indeed"), [])
    amount = str(indeed[1]).replace("$", "").replace(",", "") if len(indeed) > 1 else ""
    today = today or dt.date.today()
    try:
        if float(amount) < 0 or (float(amount) == 0 and today.weekday() not in (6, 0, 1)):
            return last, "Indeed for this week is %s" % indeed[1]
    except ValueError:
        return last, "no Indeed amount on the tab"
    if not any(r and str(r[0]).strip() == LOG_HEADER for r in rows):
        return last, "the week-by-week table is missing"
    return last, ""


def _money(x) -> float:
    try:
        return float(re.sub(r"[$,\s]", "", str(x)) or 0)
    except ValueError:
        return 0.0


def nico_weeks(rows: list) -> dict:
    """{week Sunday: Nico's override} from the bulletin tab (header cells like ' 12.13.26 ')."""
    row = next((r for r in rows if r and str(r[0]).strip() == NICO_ROW), [])
    out = {}
    for c, head in enumerate(rows[0] if rows else []):
        m = re.match(r"^\s*(\d{1,2})\.(\d{1,2})\.(\d{2})\s*$", str(head))
        if m and c < len(row) and _money(row[c]):
            out[dt.date(2000 + int(m.group(3)), int(m.group(1)), int(m.group(2)))] = _money(row[c])
    return out


def all_from_atef(nico: dict, atef: dict) -> bool:
    """The bulletin only has Nico's TOTAL. It is all Atef as long as it stays a fixed multiple of Carlos's
    own override off Atef (3.261x in every week to 12/13/26). If Nico gets a second ICD, the multiple moves."""
    ratios = [nico[w] / atef[w] for w in sorted(nico) if atef.get(w)]
    if not ratios:
        return False
    mid = statistics.median(ratios)
    return all(abs(r / mid - 1) < 0.02 for r in ratios)


def refresh_atef(svc, tab_rows: list, dry: bool) -> str:
    """Put Nico's total + newest week in the box. Any doubt = leave the old number and say so in the log."""
    n = next((i for i, r in enumerate(tab_rows, 1) if r and str(r[0]).strip().startswith(ATEF_LABEL)), 0)
    if not n:
        return "no '%s' box on the tab" % ATEF_LABEL
    nico = nico_weeks(svc.values().get(spreadsheetId=BULLETIN, range="'%s'!A1:ZZ60" % BULLETIN_TAB).execute().get("values", []))
    if not nico:
        return "WARNING no weeks found for %s, kept the old number" % NICO_ROW
    atef = {}
    for r in svc.values().get(spreadsheetId=PNL, range="'Override by ICD (Tableau)'!A2:F5000").execute().get("values", []):
        if len(r) > 5 and r[3] == ATEF_OWNER:
            atef[dt.datetime.strptime(r[0], "%b %d, %Y").date()] = _money(r[5])
    if not all_from_atef(nico, atef):
        return "WARNING %s's total no longer tracks Atef alone, kept the old number" % NICO_ROW
    total, last = round(sum(nico.values()), 2), max(nico)
    note = "$%s in the week of %s %d" % (format(int(nico[last] + 0.5), ","), last.strftime("%b"), last.day)
    if not dry:
        svc.values().update(spreadsheetId=PNL, range="'%s'!E%d:F%d" % (TAB.replace("'", "''"), n, n),
                            valueInputOption="USER_ENTERED", body={"values": [[total, note]]}).execute()
    return "%s, %s" % (total, note)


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
    try:
        log("nico fee: Nico off Atef = %s" % refresh_atef(svc, rows, dry))
    except Exception as e:  # noqa: BLE001  (the rest of the picture is still right; the box shows its own week)
        log("WARNING nico fee: Nico off Atef not refreshed (%s: %s)" % (type(e).__name__, str(e)[:120]))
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
