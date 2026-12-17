"""Wednesday: this week's %-payout workbook into Raf's Commission Sheets folder.

Maud 2026-11-24. Every Wednesday morning:

  1  download Tableau "ORG DD Detail" (the newest DD week)
  2  build the %-payout workbook from it (pct_payout.py — Edited, payout tab,
     one tab per rep, Raw; % rules from Raf's sales board). Last week's held
     new starts' sales are carried in from last week's RH sheet.
  3  upload it as a Google Sheet into "Commission Sheets", named
     `RH M.D.YY` — the week-ending SUNDAY (DD week is the Saturday, +1 day)
  4  keep only the 2 newest of THESE workbooks in that folder; MOVE the older
     ones into "Rafael/<year>". Moved, never deleted or trashed.

Only this job's own sheets count — named exactly `RH M.D.YY` (or the one-off
`RH M.D.YY - Maudy`). Alisson's weekly payroll sheets (`RH 11.15- Alisson`)
and anything else in the folder are left alone (Maud 2026-11-24), and never
count as "this week's sheet already exists".

Guards:
  * the DD's week must be last week (Sunday on or before today, within 7 days).
    If Tableau hasn't published the new week yet, stop — never upload last
    week's numbers under this week's name.
  * if one of OUR workbooks for this week already exists, don't make a second one
    (the archive step still runs, so a re-run is safe).
  * a file that can't be moved is reported and skipped; the rest still move.

Drive access is commission_sheet.drive_auth (full-Drive token for the account
that owns Raf's folders). One-time setup on the machine that runs this:
`python -m automations.commission_sheet.drive_auth`.

    python -m automations.commission_sheet.weekly_drop                 # dry run
    python -m automations.commission_sheet.weekly_drop --write
    python -m automations.commission_sheet.weekly_drop --write --suffix " - Maudy"
    python -m automations.commission_sheet.weekly_drop --dd-file dd.csv --write
    python -m automations.commission_sheet.weekly_drop --refresh --write   # 30-min pass
"""
from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

from automations.commission_sheet import config as C

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SHEET_MIME = "application/vnd.google-apps.spreadsheet"
#: This job's sheets: "RH 11.29.26", and the first, hand-run "RH 11.22.26 - Maudy".
OURS = re.compile(r"^RH \d{1,2}\.\d{1,2}\.\d{2}(\s*-\s*Maudy)?$", re.I)


def is_ours(name: str) -> bool:
    return bool(OURS.match((name or "").strip()))


def our_sheets(svc):
    """[(week, file)] newest first — only this job's sheets."""
    from automations.commission_sheet.newweek import survey
    live, _ = survey(svc)
    return [(w, f) for w, f in live if is_ours(f["name"])]


def _log(msg: str = "") -> None:
    print(msg, flush=True)


def dd_week_sunday(dd_path: Path) -> dt.date:
    """Week-ending Sunday of the DD in this file (DD week is a Saturday)."""
    from automations.commission_sheet.sources import (dominant_dd_week,
                                                      read_crosstab)
    rows = read_crosstab(dd_path)
    week, n, total = dominant_dd_week(rows, 0)
    if not week:
        raise RuntimeError("no cl.DD Week dates in the DD download")
    return week + dt.timedelta(days=(6 - week.weekday()) % 7)


def check_fresh(sunday: dt.date, today: Optional[dt.date] = None) -> None:
    today = today or dt.date.today()
    age = (today - sunday).days
    if not 0 <= age < 7:
        raise RuntimeError(
            f"DD week ends {sunday:%m/%d/%Y}, which is not last week "
            f"(today {today:%m/%d/%Y}) — Tableau may not have published the "
            "new week yet. Nothing uploaded.")


def name_for(sunday: dt.date, suffix: str = "") -> str:
    from automations.commission_sheet.newweek import _name_for
    return _name_for(sunday) + suffix


def existing_for_week(live, sunday: dt.date) -> List[dict]:
    return [f for w, f in live if w == sunday]


def upload(svc, xlsx: Path, name: str) -> dict:
    from googleapiclient.http import MediaFileUpload
    media = MediaFileUpload(str(xlsx), mimetype=XLSX_MIME, resumable=True)
    return svc.files().create(
        body={"name": name, "mimeType": SHEET_MIME,
              "parents": [C.COMMISSION_FOLDER_ID]},
        media_body=media, fields="id,name,webViewLink",
        supportsAllDrives=True).execute()


def archive_old(svc, write: bool) -> dict:
    """Move every one of OUR workbooks past the newest KEEP_RECENT into Rafael/<year>."""
    from automations.commission_sheet.newweek import _year_folder
    live = our_sheets(svc)
    keep, old = live[:C.KEEP_RECENT], live[C.KEEP_RECENT:]
    for w, f in keep:
        _log(f"  stays     {f['name'].strip()!r}")
    moved, failed = [], []
    for w, f in old:
        label = f"{f['name'].strip()!r} -> Rafael/{w.year}"
        if not write:
            _log(f"  would move {label}")
            continue
        try:
            target = _year_folder(svc, w.year)
            svc.files().update(fileId=f["id"], addParents=target,
                               removeParents=C.COMMISSION_FOLDER_ID,
                               fields="id", supportsAllDrives=True).execute()
            moved.append(f["name"].strip())
            _log(f"  moved     {label}")
        except Exception as e:                      # noqa: BLE001
            failed.append(f["name"].strip())
            _log(f"  ✗ could not move {label}: {type(e).__name__}: {e}")
    return {"moved": moved, "failed": failed, "to_move": len(old)}


def run(write: bool, dd_file: Optional[Path], suffix: str) -> int:
    from automations.commission_sheet import pct_payout
    from automations.commission_sheet.drive_auth import service

    work = Path(tempfile.mkdtemp(prefix="commission_drop_"))
    if dd_file:
        dd = dd_file
    else:
        from automations.commission_sheet.sources import fetch_dd
        _log("1  downloading ORG DD Detail from Tableau…")
        dd = fetch_dd(work / "dd.csv")
    sunday = dd_week_sunday(dd)
    check_fresh(sunday)
    name = name_for(sunday, suffix)
    _log(f"   DD week ending Sunday {sunday:%m/%d/%Y} -> {name!r}")

    svc = service()
    ours = our_sheets(svc)
    already = existing_for_week(ours, sunday)
    # Last week's held new starts get paid this week: carry their sales over
    # from last week's sheet (Maud 2026-11-24).
    prev = existing_for_week(ours, sunday - dt.timedelta(days=7))
    carry_from = prev[0]["id"] if prev else None

    if already:
        _log(f"3  already in Commission Sheets for this week: "
             f"{[f['name'].strip() for f in already]} — not making another")
    else:
        xlsx = work / f"{name}.xlsx"
        _log("2  building the workbook…")
        if not carry_from:
            _log("   (no sheet for last week — nothing to carry over)")
        pct_payout.main(dd, xlsx, carry_from=carry_from, write_transfers=write)
        if write:
            made = upload(svc, xlsx, name)
            _log(f"3  uploaded {made['name']!r}  {made.get('webViewLink', '')}")
            try:
                n = pct_payout.add_checkboxes(made["id"])
                _log(f"   {n} Lost Leadership Pay drop-downs added")
                pct_payout.fit_columns(made["id"])
                pct_payout.group_columns(made["id"])
                pct_payout.refresh_rep_tabs(made["id"], log=_log)
            except Exception as e:                  # noqa: BLE001
                _log(f"   !! checkboxes not added ({type(e).__name__}: {e}) — "
                     "the cells show FALSE; type TRUE to tick")
        else:
            _log(f"3  would upload {name!r} to Commission Sheets")

    _log(f"4  keep the newest {C.KEEP_RECENT}, archive the rest:")
    res = archive_old(svc, write)
    if not write:
        _log("\n(dry run — nothing uploaded or moved; add --write)")
        return 0
    if res["failed"]:
        _log(f"\n{len(res['failed'])} workbook(s) could not be moved — "
             "the account needs permission to move them, or move them by hand.")
        return 1
    return 0


def refresh(write: bool) -> int:
    """Every 30 min Wed-Fri: re-check Raf's board (levels, apps, T/X, guarantee,
    gas…) onto the payout tab, then re-lay this week's sheet's rep-tab tops so NPA /
    Clawback / Other / Training / Extra Bonus typed in since show up (Maud
    2026-11-24). Only the newest of OUR sheets; a pass with nothing new is a no-op."""
    from automations.commission_sheet import pct_payout
    from automations.commission_sheet.drive_auth import service
    ours = our_sheets(service())
    if not ours:
        _log("no RH sheet in Commission Sheets — nothing to refresh")
        return 0
    week, f = ours[0]
    if (dt.date.today() - week).days > 7:
        _log(f"newest sheet {f['name'].strip()!r} is not this week's — left alone")
        return 0
    _log(f"refreshing rep tabs on {f['name'].strip()!r}")
    if not write:
        _log("(dry run — add --write)")
        return 0
    try:
        if add_spectrum(ours, week, f):
            return 0                # the re-make already synced + re-laid the tabs
    except Exception as e:                          # noqa: BLE001
        _log(f"!! Spectrum not added ({type(e).__name__}: {e}) — tries again next pass")
    pct_payout.sync_from_board(f["id"], log=_log)
    pct_payout.refresh_rep_tabs(f["id"], log=_log)
    return 0


def add_spectrum(ours, week: dt.date, f: dict) -> Optional[str]:
    """Credico's Spectrum lines onto this week's RH sheet (Maud 2026-12-02).
    Lucy 4 (credico_pull) hands the "<Saturday>~Alphalete Marketing~
    Commissions.xlsx" over on Wednesday afternoon; the first pass here after
    that re-makes the sheet with them (pct_payout.rebuild: hand entries and
    hand moves kept, the old version to the Drive trash). Skipped once the
    sheet has a "Raw Spectrum" tab. Returns the new sheet id, or None."""
    from automations.commission_sheet import credico_pull as CP
    from automations.commission_sheet import pct_payout
    from automations.recruiting_report.fill import open_by_key
    want = week + dt.timedelta(days=6)
    titles = [w.title for w in open_by_key(f["id"]).worksheets()]
    if pct_payout.TAB_RAW_SPECTRUM in titles:
        return None
    env = CP.fetch(log=_log)
    if not env or env.get("saturday") != want.isoformat():
        _log(f"   Spectrum: no Credico file for {want:%m/%d} handed over yet")
        return None
    work = Path(tempfile.mkdtemp(prefix="commission_spectrum_"))
    xlsx = CP.save_xlsx(env, work)
    from automations.commission_sheet.sources import fetch_dd
    _log(f"   Spectrum: {env.get('filename')} ({env.get('lines')} lines) — re-making "
         f"{f['name'].strip()!r} with it")
    dd = fetch_dd(work / "dd.csv")
    if dd_week_sunday(dd) != week:
        raise RuntimeError(f"Tableau DD is for {dd_week_sunday(dd)}, the sheet is {week}")
    prev = existing_for_week(ours, week - dt.timedelta(days=7))
    new = pct_payout.rebuild(f["id"], dd, work / "rh.xlsx", f["name"].strip(),
                             carry_from=prev[0]["id"] if prev else None,
                             spectrum=xlsx, write_transfers=True, log=_log)
    _log(f"   Spectrum added — new sheet {new}")
    dm_spectrum_ready(f["name"].strip(), new, env, log=_log)
    return new


#: Maud Miller's Slack id — DM'd when the Spectrum DD lands (Maud 2026-12-09)
SPECTRUM_DM_USER = "U045USN7NCD"


def dm_spectrum_ready(sheet_name: str, sheet_id: str, env: dict, log=_log) -> None:
    """Slack DM (as Lucy) that Credico's Spectrum file is on the RH sheet.
    Never stops the refresh if Slack fails."""
    text = (f":white_check_mark: Spectrum DD is in — {env.get('filename')} "
            f"({env.get('lines')} lines). *{sheet_name}* was re-made with it "
            f"(your typed entries kept): https://docs.google.com/spreadsheets/d/{sheet_id}/edit")
    from automations.commission_sheet import pct_payout
    if pct_payout.RAF_UNCLAIMED:              # Maud 2026-12-17: always tell her
        text += ("\n:mag: *Raf's code, no rep yet* (Extra on DD until you find who): "
                 + pct_payout.raf_unclaimed_text())
    try:
        from automations.shared.slack_metrics_post import _bot_client
        cl = _bot_client()
        ch = cl.conversations_open(users=SPECTRUM_DM_USER)["channel"]["id"]
        cl.chat_postMessage(channel=ch, text=text)
        log("   Spectrum: DM'd Maud")
    except Exception as e:                          # noqa: BLE001
        log(f"   !! Spectrum DM not sent ({type(e).__name__}: {e})")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true", help="actually upload + move")
    ap.add_argument("--dd-file", type=Path, help="use this DD crosstab")
    ap.add_argument("--refresh", action="store_true",
                    help="only re-lay this week's sheet's rep tabs (the 30-min pass)")
    ap.add_argument("--suffix", default="", help='added to the name, e.g. " - Maudy"')
    a = ap.parse_args(argv)
    try:
        if a.refresh:
            return refresh(a.write)
        return run(a.write, a.dd_file, a.suffix)
    except RuntimeError as e:
        _log(f"STOPPED: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
