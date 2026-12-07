"""Download a rep's PASSED Sterling background report from Client Hub.

Mapped 11/30 by hand (resources/charter-onboarding-map.md, "Getting the
background check report from Sterling") and the selectors read off the live
page 12/7:

  * Order Search:  input#quickSearchTextbox, type "First Last", Enter.
  * Results:       an ag-grid; each [role=row] has cells with col-id
                   candidateName ("Zabka, Airyana Rakel"), status ("Archived
                   Order" / "Archived Invite" / ...), result ("Pass"), package
                   ("Sterling - Elite"), id, createdDate.
  * The order:     click its candidateName cell -> side panel whose header
                   reads "Order Result:Passed".
  * Download:      [data-testid="side-bar-action-downloads"] on the right rail.
                   The PDF arrives 30-60 s later with no sign on the page, so
                   it is caught as a browser download, never looked for in a
                   Downloads folder.

THE GATE (Megan 11/30): only an order whose panel says "Order Result:
Passed" goes up. Failed, Consider, Review, Pending, a drug screen's Clear, an
invite, no result yet -> nothing is downloaded, and the reason is answered.

Ships to office computers: stdlib + patchright (+ pypdf when it is there).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from automations.charter_uploads.names import name_fits

SEARCH = "input#quickSearchTextbox"
DOWNLOAD = '[data-testid="side-bar-action-downloads"]'
DASHBOARD = "https://sterlingcheck.app/dashboard/#/dashboard/"
ORDER_STATUSES = ("archived order", "completed", "complete")


class ReportError(RuntimeError):
    pass


def _split_candidate(s: str) -> Tuple[str, str]:
    """'Zabka, Airyana Rakel' -> ('Airyana Rakel', 'Zabka')."""
    if "," in s:
        fam, giv = s.split(",", 1)
        return giv.strip(), fam.strip()
    bits = s.split()
    return " ".join(bits[:-1]), (bits[-1] if bits else "")


def pick_order(rows: List[Dict], first: str, last: str) -> Tuple[Optional[Dict], str]:
    """The background-check order to download for (first, last), or
    (None, why). Pure: rows are {id, candidate, status, result, package,
    created} as read off the grid."""
    mine = []
    for r in rows:
        giv, fam = _split_candidate(r.get("candidate", ""))
        if name_fits(first, last, giv, fam):
            mine.append(r)
    if not mine:
        return None, "no Sterling order under this name"
    checks = [r for r in mine
              if "drug" not in r.get("package", "").lower()
              and "invite" not in r.get("status", "").lower()]
    if not checks:
        return None, "only invites (or a drug screen) -- no background check yet"
    passed = [r for r in checks
              if r.get("result", "").strip().lower() == "pass"
              and r.get("status", "").strip().lower() in ORDER_STATUSES]
    if not passed:
        r = sorted(checks, key=lambda x: x.get("created", ""))[-1]
        return None, ("background check is %s%s" % (
            r.get("status") or "open",
            (", result " + r["result"]) if r.get("result") else ", no result yet"))
    elite = [r for r in passed if "elite" in r.get("package", "").lower()]
    pool = elite or passed
    return sorted(pool, key=lambda x: x.get("created", ""))[-1], ""


_ROWS_JS = """() => [...document.querySelectorAll('[role=row]')].map(r => {
  const o = {};
  r.querySelectorAll('[col-id]').forEach(c => { o[c.getAttribute('col-id')] = (c.innerText || '').trim(); });
  return o;
}).filter(o => o.candidateName)"""


def search(page, name: str, *, first: str = "", last: str = "",
           timeout_ms: int = 30000) -> List[Dict]:
    """Order Search for `name`; the grid's rows."""
    box = page.locator(SEARCH).first
    box.wait_for(state="visible", timeout=timeout_ms)
    box.fill("")
    box.fill(name)
    box.press("Enter")
    page.get_by_text(re.compile(r"Order Search for", re.I)).first.wait_for(
        timeout=timeout_ms)
    # The grid fills a beat after the title, and its HEADER row reads like a
    # row (Raf's box 12/7: stopping at the first non-empty read answered "no
    # Sterling order" with only the header loaded). So: wait for a DATA row
    # carrying this person's name; give up after ~15 s, which is what a
    # name Sterling truly doesn't have costs.
    if not (first and last):
        first, _, last = name.partition(" ")
    rows: List[Dict] = []
    for _ in range(20):
        page.wait_for_timeout(750)
        rows = _data_rows(page.evaluate(_ROWS_JS))
        if any(name_fits(first, last, *_split_candidate(r["candidate"]))
               for r in rows):
            break
    return rows


def _data_rows(raw: List[Dict]) -> List[Dict]:
    out = []
    for o in raw or []:
        if o.get("id", "").strip().upper() == "ID":      # the header row
            continue
        out.append({"id": o.get("id", ""), "candidate": o.get("candidateName", ""),
                    "status": o.get("status", ""), "result": o.get("result", ""),
                    "package": o.get("package", ""), "created": o.get("createdDate", "")})
    return out


def reset(page, *, timeout_ms: int = 60000) -> None:
    """Back to a clean dashboard between people: go there AND reload.

    Raf's box 12/7: after the first order's side panel opened, every later
    row click timed out -- going to the dashboard by its #-route keeps the
    page's own state (the open panel) alive. A reload drops it."""
    page.goto(DASHBOARD, timeout=timeout_ms)
    page.reload(timeout=timeout_ms)
    page.locator(SEARCH).first.wait_for(state="visible", timeout=timeout_ms)


_RESULT_JS = """() => { for (const e of document.querySelectorAll('div, span')) {
  const t = (e.textContent || '').replace(/\\s+/g, ' ').trim();
  const m = t.match(/^Order Result:\\s*([A-Za-z][A-Za-z ]*)$/);
  if (m && t.length < 40) return m[1].trim(); } return ''; }"""


def panel_result(page) -> str:
    """'Passed', 'Consider', ... off the open order's header, or ''.
    The header is a short block whose whole text is "Order Result:Passed"."""
    for _ in range(20):
        got = page.evaluate(_RESULT_JS)
        if got:
            return got
        page.wait_for_timeout(500)
    return ""


def open_order(page, order_id: str) -> str:
    """Click the order's row; the result its panel shows."""
    row = page.locator("[role=row]").filter(
        has=page.locator(f'[col-id="id"]:text-is("{order_id}")')).first
    row.locator('[col-id="candidateName"]').first.click()
    page.get_by_text(f"#{order_id}").first.wait_for(timeout=30000)
    return panel_result(page)


def download(page, out_dir: Path, *, timeout_ms: int = 180000) -> Path:
    """Press Download and save the file it produces.

    Caught on EVERY page of the browser, not only this one: whether Sterling
    starts the file from this tab or from one it opens is not something the
    11/30 hand run could see (the file just appeared in Downloads 30-60 s
    later), and a download that starts in another tab never reaches this
    tab's listener."""
    import time
    out_dir.mkdir(parents=True, exist_ok=True)
    got: list = []
    ctx = page.context

    def watch(pg):
        pg.on("download", lambda d: got.append(d))

    for pg in ctx.pages:
        watch(pg)
    ctx.on("page", watch)
    page.locator(DOWNLOAD).first.click()
    end = time.time() + timeout_ms / 1000
    while not got and time.time() < end:
        page.wait_for_timeout(1000)
    if not got:
        raise ReportError("Sterling's Download gave no file in %d s"
                          % (timeout_ms // 1000))
    dl = got[0]
    path = out_dir / (dl.suggested_filename or "report.pdf")
    dl.save_as(str(path))
    return path


def check_pdf(path: Path, first: str, last: str) -> str:
    """'' when the file is this person's PASSED Elite report, else why.

    Page 1 of a real one carries "Order Result:PASSED" and "Sterling - Elite"
    (Nicholas Garcia, 11/30). Without pypdf on this computer the panel gate
    above is the check, and the file must at least be a PDF of real size."""
    data = path.read_bytes()
    if not data.startswith(b"%PDF") or len(data) < 20_000:
        return "the download is not a full PDF report"
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        text = " ".join((PdfReader(str(path)).pages[0].extract_text() or "").split())
    except Exception as e:                                  # noqa: BLE001
        return f"the PDF could not be read ({type(e).__name__})"
    flat = text.replace(" ", "").upper()
    if "ORDERRESULT:PASSED" not in flat:
        return "page 1 does not say Order Result: PASSED"
    if "ELITE" not in flat:
        return "page 1 does not say Sterling - Elite"
    if last.replace(" ", "").replace("-", "").upper()[:5] not in \
            flat.replace("-", ""):
        return f"page 1 does not carry {last}"
    return ""


def fetch(page, first: str, last: str, out_dir: Path) -> Dict:
    """One person: search -> pick -> gate -> download -> check.
    {'status': 'ready', 'path'} or {'status': 'not_ready'|'error', 'why'}."""
    name = f"{first} {last}"
    try:
        rows = search(page, name, first=first, last=last)
    except Exception as e:                                  # noqa: BLE001
        return {"status": "error", "why": f"search failed ({type(e).__name__})"}
    order, why = pick_order(rows, first, last)
    if order is None:
        return {"status": "not_ready", "why": why}
    shown = open_order(page, order["id"])
    if shown.lower() != "passed":
        return {"status": "not_ready",
                "why": f"Sterling's order says {shown or 'no result'}, not Passed"}
    try:
        path = download(page, out_dir)
    except Exception as e:                                  # noqa: BLE001
        return {"status": "error", "why": f"download failed ({type(e).__name__})"}
    bad = check_pdf(path, first, last)
    if bad:
        return {"status": "error", "why": bad}
    return {"status": "ready", "path": str(path), "order": order["id"]}
