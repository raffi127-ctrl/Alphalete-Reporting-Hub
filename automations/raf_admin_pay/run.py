"""Raf Admin Pay -- Thursday refresh of Maud's Google Drive workbook.

    python -m automations.raf_admin_pay.run              # live: pull, build, replace the Drive file
    python -m automations.raf_admin_pay.run --dry-run    # pull + build, save locally, no upload
    python -m automations.raf_admin_pay.run --seed-inc PATH   # once: put the frozen Inc. history on Drive

What it does (Maud 2026-12-01: "updated every week on Thursday mornings"):
  1. reads every pay period from Raf's Apex accounts "(Admins)" and "(OS)"
     (pull.py -- read-only, Lucy signs in by herself);
  2. takes Alphalete Marketing Inc.'s history from a frozen TSV on Drive (no
     current admin has been paid there since Oct 2026, and Lucy has no login
     for it);
  3. rebuilds the workbook (build.py) through the newest FINISHED week with admin
     pay entered in BOTH accounts (not "marked Complete": on Thursday the week is
     in but not yet Complete -- Maud 2026-12-03 wanted WE 11/29 that day);
  4. replaces the content of the SAME Drive file (an .xlsx, so the link stays;
     Drive keeps the old version in its history). The Bonuses tab's hand-typed
     row is read from the current file first and written back;
  5. copies one admin's Apex bonus into Raf's ARS + Hidalgo sheets (bonus_push.py).
All-or-nothing: if either account cannot be read, the Drive file is left as is
and the run exits 1 with the reason.

Payroll never goes to the repo (it is public) or the log -- only counts.
Drive token: raffi127's full-Drive token (commission_sheet.drive_auth), which
is pushed to Lucy 4 (the runner).
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import sys
import tempfile
from pathlib import Path

from automations.raf_admin_pay import bonus_push as BP
from automations.raf_admin_pay import build as B
from automations.raf_admin_pay import extras as X
from automations.raf_admin_pay import pull as P
from automations.raf_admin_pay.accounts import ACCOUNTS

XLSX_ID = "1UDxbPLrFz5XOEjD67QmFQSTiyfdHBHrj"      # Maud's "Raf Admin Pay - Current Admins"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
INC_TAG = ("raf_admin_pay", "inc_history")          # appProperties of the frozen Inc. TSV
INC_NAME = "Raf Admin Pay - Inc. account history (Lucy uses this, do not edit).tsv"
LOCAL_OUT = Path.home() / "Downloads" / "Raf Admin Pay - Current Admins (Lucy dry run).xlsx"


def log(msg: str) -> None:
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def _drive():
    from automations.commission_sheet import drive_auth
    return drive_auth.service()


def _find_inc(svc, tag=INC_TAG):
    q = (f"appProperties has {{ key='{tag[0]}' and value='{tag[1]}' }} "
         "and trashed = false")
    files = svc.files().list(q=q, fields="files(id,name,modifiedTime)",
                             supportsAllDrives=True, includeItemsFromAllDrives=True
                             ).execute().get("files", [])
    return files[0] if files else None


def seed_inc(path: Path, tag=INC_TAG, name=INC_NAME, mime="text/tab-separated-values") -> int:
    from googleapiclient.http import MediaFileUpload
    svc = _drive()
    parent = svc.files().get(fileId=XLSX_ID, fields="parents",
                             supportsAllDrives=True).execute().get("parents", [])
    media = MediaFileUpload(str(path), mimetype=mime)
    have = _find_inc(svc, tag)
    if have:
        svc.files().update(fileId=have["id"], media_body=media,
                           supportsAllDrives=True).execute()
        log(f"replaced {name} on Drive ({have['id']})")
    else:
        f = svc.files().create(body={"name": name, "parents": parent,
                                     "appProperties": {tag[0]: tag[1]}},
                               media_body=media, fields="id",
                               supportsAllDrives=True).execute()
        log(f"put {name} on Drive next to the workbook ({f['id']})")
    return 0


def _download(svc, file_id: str) -> bytes:
    from googleapiclient.http import MediaIoBaseDownload
    buf = io.BytesIO()
    dl = MediaIoBaseDownload(buf, svc.files().get_media(fileId=file_id))
    done = False
    while not done:
        _, done = dl.next_chunk()
    return buf.getvalue()


def load_settings(svc) -> dict:
    """Maud's fixes / loans / extra people (extras.py) -- a private file on Drive."""
    import json
    from googleapiclient.http import MediaIoBaseDownload
    f = _find_inc(svc, X.SETTINGS_TAG)
    if not f:
        raise RuntimeError("the settings file is not on Drive -- run --seed-settings once")
    buf = io.BytesIO()
    dl = MediaIoBaseDownload(buf, svc.files().get_media(fileId=f["id"]))
    done = False
    while not done:
        _, done = dl.next_chunk()
    return json.loads(buf.getvalue().decode("utf-8-sig"))


def _download_inc(svc, to: Path) -> Path:
    from googleapiclient.http import MediaIoBaseDownload
    f = _find_inc(svc)
    if not f:
        raise RuntimeError("the frozen Inc. history TSV is not on Drive -- run --seed-inc once")
    buf = io.BytesIO()
    dl = MediaIoBaseDownload(buf, svc.files().get_media(fileId=f["id"]))
    done = False
    while not done:
        _, done = dl.next_chunk()
    out = to / "acct_109136.tsv"
    out.write_bytes(buf.getvalue())
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="build locally, do not touch Drive's workbook")
    ap.add_argument("--seed-inc", type=Path, help="upload the frozen Inc. history TSV, then stop")
    ap.add_argument("--seed-settings", type=Path, help="upload Maud's settings JSON (extras.py), then stop")
    ap.add_argument("--show", action="store_true", help="show the browser (debug)")
    ap.add_argument("--no-push", action="store_true", help="don't touch Raf's ARS / Hidalgo sheets")
    a = ap.parse_args(argv)
    if a.seed_inc:
        return seed_inc(a.seed_inc)
    if a.seed_settings:
        return seed_inc(a.seed_settings, X.SETTINGS_TAG, X.SETTINGS_NAME, "application/json")

    today = dt.date.today()
    svc = _drive()
    with tempfile.TemporaryDirectory(prefix="raf_admin_pay_") as tmp:
        tmp = Path(tmp)
        files, ends = [_download_inc(svc, tmp)], []
        try:
            settings = load_settings(svc)
            more, adjust, notes = X.gather(svc, settings, tmp, today, log=log)
        except Exception as e:  # noqa: BLE001 -- all-or-nothing, like an Apex miss
            log(f"STOPPED -- Drive workbook left as it was. Settings / extra sheets: {type(e).__name__}: {e}")
            return 1
        for key in ACCOUNTS:
            extra = ACCOUNTS[key].get("extra")
            only = settings.get("apex_only", {}).get(key) if extra else None
            if extra and not only:
                continue
            try:
                d = P.pull(key, log=log, headless=not a.show, only=only)
            except P.PullError as e:
                log(f"STOPPED -- Drive workbook left as it was. {e}")
                return 1
            if not extra:                     # the newest week comes from Raf's two accounts
                ends.append(P.latest_paid(d, today.isoformat()))
            f = tmp / f"acct_{key}.tsv"
            f.write_text(P.to_tsv(d), encoding="utf-8")
            files.append(f)
        if not all(ends):
            log("STOPPED -- an account has no admin pay at all. Drive workbook left as it was.")
            return 1
        last_we = dt.date.fromisoformat(min(ends))
        bon, manual = settings.get("bonuses"), {}
        if bon:
            try:
                manual = B.read_manual(_download(svc, XLSX_ID), bon)
            except Exception as e:  # noqa: BLE001 -- never rebuild without Maud's typed bonuses
                log(f"STOPPED -- could not read the typed Bonuses from the Drive workbook: {type(e).__name__}: {e}")
                return 1
            log(f"Bonuses tab: kept {sum(len(v) for v in manual.values())} typed amount(s)")
            try:
                monthly = X.monthly_people(svc, bon)
            except Exception as e:  # noqa: BLE001 -- all-or-nothing
                log(f"STOPPED -- could not read the monthly bonus sheet: {type(e).__name__}: {e}")
                return 1
            manual.update(monthly)
            if monthly:
                log(f"Bonuses tab: {sum(len(v) for v in monthly.values())} month(s) from the monthly bonus sheet")
        out = tmp / "Raf Admin Pay - Current Admins.xlsx"
        n = B.build(sorted(files) + more, out, last_we, today, log=log,
                    adjust=adjust, notes_extra=notes, bonuses=bon, manual=manual)
        log(f"built through WE {last_we:%m/%d/%Y}: {n['admins']} current admins, "
            f"{n['weeks']} weeks, {n['rows']} lines")
        if a.dry_run:
            LOCAL_OUT.write_bytes(out.read_bytes())
            log(f"dry run -- saved {LOCAL_OUT}, Drive untouched")
        else:
            from googleapiclient.http import MediaFileUpload
            svc.files().update(fileId=XLSX_ID, media_body=MediaFileUpload(str(out), mimetype=XLSX_MIME),
                               supportsAllDrives=True).execute()
            log(f"Drive workbook updated (same link): https://docs.google.com/spreadsheets/d/{XLSX_ID}/edit")
        bp = settings.get("bonus_push")
        if bp and not a.no_push:
            try:
                BP.push(svc, bp, n["bonus"].get(bp["name"], {}), last_we, log=log, write=not a.dry_run)
            except Exception as e:  # noqa: BLE001 -- the workbook is already done; say what's left
                log(f"bonus push FAILED (workbook is updated; ARS / Hidalgo bonus cells not written): "
                    f"{type(e).__name__}: {e}")
                return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
