"""Put one file on one row of a rep's Charter "Upload Documents" section.

The click path is resources/charter-onboarding-map.md, "Click path": Charter
campaign -> search -> Edit -> "<Name> - Set Status" -> Upload Documents ->
the row's hidden file input -> "Uploaded" -> Save Changes.

The safety rules are the headshot bot's (headshots/ov_upload.py), reused, not
copied: the search is pinned to the Charter campaign only (a Spectrum rep not
on Charter comes back not_found, never falls through to RES-AT&T), two profiles
with the name stop the run, and the window must carry this rep's own name
before a file goes in.

ROW CHECKED AGAIN RIGHT BEFORE THE UPLOAD (Megan 11/30): the team still uploads
some by hand. A row that already says "Uploaded" is left alone -- reported as
already_on_file, nothing saved -- so a person's upload is never replaced.

The row is the <tr> that holds BOTH the label and a file input: the Set Status
window also has a separate "BACKGROUND CHECK" step, which a bare text match on
"Background Check" would find first.
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Optional

from automations.charter_uploads import config as C


class DocUploadError(RuntimeError):
    pass


def _doc_row(modal, label: str):
    pat = re.compile(r"^\s*" + re.escape(label) + r"\b", re.I | re.M)
    return (modal.locator("tr")
            .filter(has=modal.page.locator("input[type='file']"))
            .filter(has_text=pat).first)


def _close(modal) -> None:
    try:
        modal.get_by_role("button", name="Close").last.click(timeout=5000)
    except Exception:                                       # noqa: BLE001
        pass


def _open_section(page, row, who: str, label: str):
    """Edit -> this rep's Set Status window -> the document row, visible."""
    from automations.headshots import ov_upload as U
    U._click_any(row, "Edit", page=page)
    modal = page.locator(".modal:visible, [role='dialog']:visible").filter(
        has_text="Set Status").first
    modal.wait_for(state="visible", timeout=20000)
    U._require_own_window(modal, who)
    doc = _doc_row(modal, label)
    if not doc.count() or not doc.is_visible():
        U._click_any(modal, "UPLOAD DOCUMENTS", page=page)
        doc = _doc_row(modal, label)
        doc.wait_for(state="visible", timeout=15000)
    return modal, doc


def upload_on_page(page, name: str, path: Optional[Path], label: str, *,
                   dry_run: bool = True, rqst: Optional[str] = None,
                   verbose: bool = True) -> dict:
    """Upload `path` to `name`'s `label` row on Charter. Returns a result dict:
    status = uploaded | already_on_file | would_upload | not_found | ambiguous.
    """
    from automations.headshots import ov_upload as U
    why: dict = {}
    row, campaign, matched = U.find_rep(page, name, verbose=verbose, rqst=rqst,
                                        campaigns=[C.CHARTER_CAMPAIGN],
                                        why=why)
    if row is None and why.get("ambiguous"):
        return {"status": "ambiguous", "name": name, "ids": why["ambiguous"]}
    if row is None:
        return {"status": "not_found", "name": name,
                "why": f"not on {C.CHARTER_CAMPAIGN}"}
    who = matched or name
    extra = {"matched_as": matched} if matched and matched != name else {}

    modal, doc = _open_section(page, row, who, label)
    if U._row_says_uploaded(doc):
        _close(modal)
        return {"status": "already_on_file", "name": name, **extra}
    if dry_run:
        _close(modal)
        return {"status": "would_upload", "name": name, **extra}
    if path is None or not Path(path).exists():
        _close(modal)
        raise DocUploadError(f"{name}: file missing: {path}")

    send = U.plain_named(Path(path))
    try:
        doc.locator("input[type='file']").first.set_input_files(str(send))
        doc.get_by_text("Uploaded", exact=False).first.wait_for(timeout=90000)
    finally:
        if send != Path(path):
            import shutil
            shutil.rmtree(send.parent, ignore_errors=True)
    if verbose:
        print(f"  {name}: {label} uploaded -- saving")
    U._click_any(modal, "Save Changes", page=page)
    try:
        page.wait_for_load_state("networkidle", timeout=60000)
    except Exception:                                       # noqa: BLE001
        pass
    time.sleep(2)

    # Read it back: open the window again and the row must say Uploaded.
    row2, _, _ = U.find_rep(page, name, verbose=False, rqst=rqst,
                            campaigns=[campaign])
    verified = False
    if row2 is not None:
        try:
            m2, d2 = _open_section(page, row2, who, label)
            verified = U._row_says_uploaded(d2)
            _close(m2)
        except Exception as e:                              # noqa: BLE001
            print(f"  {name}: read-back failed ({type(e).__name__})")
    return {"status": "uploaded", "name": name, "verified": verified, **extra}
