"""Give Lucy 4's Sheets account Editor on owners' Drive folders.

Why (2026-12-09): the owner commission run uploads each week's sheet with the
Drive token (Raf's account) and then opens it with the Sheets token
(Lucy 4's own account) to fill it and push the All in One PNL. 12 of 31
owner folders were not shared with the Sheets account, so the sheet landed
but could not be opened: an empty `PermissionError` and no owner email.

Folder-level share = every file inside (the weekly sheet, the All in One)
opens too. No notification email goes to anyone. Undo = remove that Editor
from the folder in Drive.

DRY by default (lists what it would share); --apply shares.

    python -m automations.commission_sheet.share_owner_folders --owners "Kash Rai,Hammad Haque"
    python -m automations.commission_sheet.share_owner_folders --owners ... --apply
"""
from __future__ import annotations

import argparse
import os
import sys

from automations.commission_sheet import owner_pct as O

#: Lucy 4's Sheets identity (workflows/lucy4-provisioning.md). Override with
#: OWNER_COMM_SHEETS_ACCOUNT if a run ever moves to another Lucy.
SHEETS_ACCOUNT = os.environ.get("OWNER_COMM_SHEETS_ACCOUNT",
                                "alphaletereporting" + "@gmail.com")


def _has_editor(svc, fid, account):
    perms = svc.permissions().list(
        fileId=fid, fields="permissions(emailAddress,role)",
        supportsAllDrives=True).execute().get("permissions", [])
    return any((p.get("emailAddress") or "").lower() == account.lower()
               and p.get("role") in ("owner", "organizer", "fileOrganizer", "writer")
               for p in perms)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--owners", required=True,
                    help="comma-separated owner names, as in owner_pct.OWNERS")
    ap.add_argument("--apply", action="store_true", help="share (default: dry run)")
    a = ap.parse_args(argv)
    from automations.commission_sheet.drive_auth import service
    svc = service()
    bad = 0
    for owner in [x.strip() for x in a.owners.split(",") if x.strip()]:
        try:
            fid, _ = O.owner_folder(svc, owner, need_board=False)
            if _has_editor(svc, fid, SHEETS_ACCOUNT):
                print(f"{owner}: already shared — nothing to do")
                continue
            if not a.apply:
                print(f"{owner}: WOULD share folder {fid} (Editor)")
                continue
            svc.permissions().create(
                fileId=fid, sendNotificationEmail=False, supportsAllDrives=True,
                body={"type": "user", "role": "writer",
                      "emailAddress": SHEETS_ACCOUNT}).execute()
            print(f"{owner}: shared folder {fid} (Editor)")
        except Exception as e:  # noqa: BLE001 — next owner still runs
            bad += 1
            print(f"{owner}: FAILED {type(e).__name__}: {str(e)[:200]}")
    print(f"done — {bad} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
