"""The 'charter_bg' office job: Sterling report -> Charter's Background Check row.

RUNS ON THE OFFICE'S OWN COMPUTER (Megan 2026-12-07: "I want this to run on
Raf's eco machine so we know it's working"). That box already holds the
office's Sterling login and signs in with the emailed code through Lucy 1 --
it has sent Raf's BG invites since 11/20 (sterling_send) -- and its own
OwnerVille login. So both halves happen here, with this office's logins,
and nothing is carried between machines but names and results.

    Hub  -> relay  "charter_bg for raf: these people"   (run.py --bg)
    box  -> Sterling: Order Search -> PASSED order -> Download -> check PDF
         -> OwnerVille: Charter -> rep -> Background Check row -> Upload
            (skipped when the row already says Uploaded) -> Save -> read back
    box  -> relay  one line per person
    Hub  <- relay  ticks "BG Report Uploaded" on the OBCL for each verified one

Dry (`mode` dry) signs in to both, finds and downloads each report, checks
it, and finds the Charter row -- and uploads nothing.

Never opens a window: Sterling's browser is hidden like every Sterling job,
and OwnerVille goes through ownerville_here, which shows one only for a
sign-in a person has to do (feedback: ECO runs in the background).
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Dict, List


def _why(e: Exception) -> str:
    """The error's first line AND its last: a Playwright timeout's last
    call-log line is the one that says what was in the way."""
    lines = [ln.strip() for ln in str(e).splitlines() if ln.strip()]
    head = f"{type(e).__name__}: {lines[0][:100] if lines else ''}"
    if len(lines) > 1:
        head += f" ... {lines[-1][:160]}"
    return head


def _sterling_reports(people: List[Dict], out: Path, *, office_key: str,
                      log=print) -> Dict[str, Dict]:
    """{name: fetch result} -- one Sterling sign-in for everyone."""
    from patchright.sync_api import sync_playwright

    from automations.charter_uploads import sterling_reports as SR
    from automations.icd_alerts import config as C
    from automations.icd_alerts import sterling_send as SS
    creds = C.sterling_creds()
    if not creds:
        raise RuntimeError("this computer has no Sterling login saved")
    got: Dict[str, Dict] = {}
    with sync_playwright() as p:
        ctx = SS._context(p, headless=True)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            SS.sign_in(page, creds, office_key=office_key, log=log)
            try:
                SS.clear_multi_user(page, log)     # "Multiple user alert" -> Yes
            except Exception:                           # noqa: BLE001
                pass
            page = SS._live_page(ctx, page)
            page.goto(SR.DASHBOARD, timeout=SS.STEP_TIMEOUT_MS)
            page.locator(SR.SEARCH).first.wait_for(timeout=SS.STEP_TIMEOUT_MS)
            for i, person in enumerate(people):
                first, last = person["first"], person["last"]
                name = f"{first} {last}"
                try:
                    if i:
                        page = SS._live_page(ctx, page)
                        SR.reset(page, timeout_ms=SS.STEP_TIMEOUT_MS)
                    got[name] = SR.fetch(page, first, last, out)
                except Exception as e:                      # noqa: BLE001
                    got[name] = {"status": "error", "why": _why(e)}
                log(f"charter_bg: Sterling {name} -> {got[name]['status']}"
                    + (f" ({got[name].get('why')})" if got[name].get("why") else ""))
        finally:
            try:
                ctx.close()
            except Exception:                               # noqa: BLE001
                pass
    return got


def _ov_uploads(ready: Dict[str, Dict], *, live: bool, office_key: str,
                log=print) -> Dict[str, Dict]:
    from automations.charter_uploads import config as CU
    from automations.charter_uploads import ov_docs
    from automations.icd_alerts import config as C
    from automations.icd_alerts.ov_session import ownerville_here
    from automations.shared import ownerville_knocks as K
    out: Dict[str, Dict] = {}
    with ownerville_here(headless=True, log=log) as page:
        rqst = K.capture_rqst(page)
        if not rqst:
            raise RuntimeError("OwnerVille is not signed in on this computer")
        try:
            for name, r in ready.items():
                try:
                    out[name] = ov_docs.upload_on_page(
                        page, name, Path(r["path"]), CU.ROW_BG,
                        dry_run=not live, rqst=rqst)
                except Exception as e:                      # noqa: BLE001
                    out[name] = {"status": "error",
                                 "error": f"{type(e).__name__}: {str(e)[:120]}"}
                log(f"charter_bg: OwnerVille {name} -> {out[name]['status']}")
        finally:
            # Put the session back on this office's own campaign: OwnerVille's
            # campaign is sticky, and the knocks read must not inherit Charter.
            try:
                rec = C.enrollment_for(office_key) or {}
                cid = C.CAMPAIGN_IDS.get(
                    str(rec.get("campaign") or "att").strip().lower(), "")
                if cid:
                    K.pin_campaign(page, rqst, cid, log=log)
            except Exception:                               # noqa: BLE001
                pass
    return out


def run(payload: Dict, *, live: bool, office_key: str, log=print) -> Dict:
    """-> {'status': 'done'|'error', 'people': {name: {...}}}. Never raises."""
    people = [p for p in (payload.get("people") or [])
              if str(p.get("first") or "").strip() and str(p.get("last") or "").strip()]
    if not people:
        return {"status": "error", "error": "nobody in the job"}
    res: Dict[str, Dict] = {}
    with tempfile.TemporaryDirectory(prefix="lucy-charter-bg-") as tmp:
        try:
            got = _sterling_reports(people, Path(tmp), office_key=office_key,
                                    log=log)
        except Exception as e:                              # noqa: BLE001
            return {"status": "error",
                    "error": f"Sterling: {type(e).__name__}: {str(e)[:160]}"}
        ready = {n: r for n, r in got.items() if r["status"] == "ready"}
        for n, r in got.items():
            if r["status"] != "ready":
                res[n] = {"status": r["status"], "why": r.get("why", "")}
        if ready:
            try:
                ov = _ov_uploads(ready, live=live, office_key=office_key,
                                 log=log)
            except Exception as e:                          # noqa: BLE001
                ov = {n: {"status": "error",
                          "error": f"OwnerVille: {type(e).__name__}: {str(e)[:120]}"}
                      for n in ready}
            for n, r in ov.items():
                r["order"] = ready[n].get("order", "")
                res[n] = r
    return {"status": "done", "people": res}
