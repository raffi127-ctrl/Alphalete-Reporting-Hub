"""Tick "Privacy Notice Signed" on the OBCL for each rep who signed it on Charter.

Megan 2026-12-07: "a lot of the spectrum onboarding just did the privacy doc -
we need to scan and mark the OBCL as done if it's done".

The Privacy Notice is the one Charter document the REP signs
(resources/charter-onboarding-map.md, row 8): until they do, its row in the
rep's Upload Documents section reads "Waiting for signature". This reads that
row for every showed Spectrum rep whose box is still unticked -- read only on
OwnerVille, nothing is uploaded or saved there -- and ticks the OBCL box for
each row that no longer waits.

    python -m automations.charter_uploads.privacy            # read, say
    python -m automations.charter_uploads.privacy --live     # ...and tick
"""
from __future__ import annotations

import argparse
import re
import sys
from typing import Dict, List

from automations.charter_uploads import config as C

ROW_PRIVACY = "Privacy Notice"
COL_PRIVACY = "Privacy Notice Signed"
WAITING = re.compile(r"waiting\s+for\s+signature", re.I)
SIGNED = re.compile(r"\b(signed|completed?|uploaded)\b", re.I)


def owed(values) -> List[str]:
    """Showed Spectrum reps whose Privacy Notice box is unticked on every copy."""
    from automations.charter_uploads import obcl
    from automations.shared import obcl_charts
    out, seen = [], set()
    ticked = set()
    for chart in obcl_charts.find_charts(values, first_label=obcl.COL_FIRST,
                                         last_label=obcl.COL_LAST):
        end = chart.get("end_row") or chart["start_row"]
        for r in range(chart["start_row"], end + 1):
            row = values[r - 1] if r - 1 < len(values) else []
            first = obcl._cell(row, chart, obcl.COL_FIRST)
            last = obcl._cell(row, chart, obcl.COL_LAST)
            if first and last and obcl._cell(row, chart, COL_PRIVACY).upper() == "TRUE":
                ticked.add(obcl._key(first, last))
    for p in obcl.showed(values):
        k = obcl._key(p.first, p.last)
        if k not in ticked and k not in seen:
            seen.add(k)
            out.append(p.name)
    return out


def classify(text: str) -> str:
    """'signed' | 'waiting' | 'unknown' off the row's text."""
    if WAITING.search(text or ""):
        return "waiting"
    if SIGNED.search(text or ""):
        return "signed"
    return "unknown"


def _label_row(modal, label: str):
    """The document row by its label alone. NOT ov_docs._doc_row: that one
    needs a file input, and the Privacy Notice row has none -- the rep signs
    it, nobody uploads it (12/7: every read timed out on that)."""
    pat = re.compile(r"^\s*" + re.escape(label) + r"\b", re.I | re.M)
    return modal.locator("tr").filter(has_text=pat).first


def _open_documents(page, row, who: str):
    """Edit -> this rep's own Set Status window -> Upload Documents."""
    from automations.headshots import ov_upload as U
    U._click_any(row, "Edit", page=page)
    modal = page.locator(".modal:visible, [role='dialog']:visible").filter(
        has_text="Set Status").first
    modal.wait_for(state="visible", timeout=20000)
    U._require_own_window(modal, who)
    if not _label_row(modal, ROW_PRIVACY).is_visible():
        U._click_any(modal, "UPLOAD DOCUMENTS", page=page)
    return modal


def read_rows(names: List[str], *, log=print) -> Dict[str, Dict]:
    """{name: {'status', 'text'}} -- one OwnerVille session, read only."""
    from automations.charter_uploads import ov_docs
    from automations.digi_docs import ownerville as ov
    from automations.headshots import ov_upload as U
    out: Dict[str, Dict] = {}
    with ov.session(headless=True) as page:
        for name in names:
            try:
                why: dict = {}
                row, _campaign, matched = U.find_rep(
                    page, name, verbose=False, campaigns=[C.CHARTER_CAMPAIGN],
                    why=why)
                if row is None:
                    out[name] = {"status": "ambiguous" if why.get("ambiguous")
                                 else "not_found", "text": ""}
                else:
                    modal = _open_documents(page, row, matched or name)
                    doc = _label_row(modal, ROW_PRIVACY)
                    doc.wait_for(state="visible", timeout=15000)
                    text = " ".join(doc.inner_text().split())
                    ov_docs._close(modal)
                    out[name] = {"status": classify(text), "text": text[:200]}
            except Exception as e:                          # noqa: BLE001
                out[name] = {"status": "error",
                             "text": f"{type(e).__name__}: {str(e).splitlines()[0][:120]}"}
            log(f"  {name:28} {out[name]['status']:9} | {out[name]['text']}")
    return out


def run(*, live: bool, log=print) -> Dict[str, Dict]:
    from automations.charter_uploads import obcl
    from automations.headshots import sheet_log
    _ws, values = obcl.open_week()
    names = owed(values)
    log(f"Privacy Notice unticked for {len(names)} showed Spectrum rep(s)")
    got = read_rows(names, log=log) if names else {}
    for name, r in got.items():
        if r["status"] == "signed":
            t = sheet_log.log_upload(name, dry_run=not live, verbose=False,
                                     col_label=COL_PRIVACY, every_copy=True)
            r["obcl"] = t.get("status")
            log(f"  {name}: OBCL {r['obcl']}")
    return got


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--live", action="store_true",
                    help="tick the OBCL (default: read and say only)")
    a = ap.parse_args(argv)
    run(live=a.live)
    return 0


if __name__ == "__main__":
    sys.exit(main())
