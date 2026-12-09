"""What Sterling has INSIDE a background-check order: each search's status.

Megan 2026-12-09: "if they get marked unperformable or review we need to have
that as the status on the OBCL." Sterling EMAILS an order's result, but one
search inside a still-Pending order can sit at REVIEW for weeks with no email
at all -- one 12/7 new start had State Search (Validator) at REVIEW from
11/25 while the order read Pending. The BG sync reads only email, so the
OBCL said "Taken - Pending", and reception found it by opening the order by hand.

This is the office-computer half: the `bg_services` office job, done with the
office's own Sterling login (the one sterling_send signs in with). It ONLY
READS. What it hands back is each flagged search's NAME and status words --
never the Identifier column, which carries the SSN on an SSN trace.

Client Hub, read off the live page 12/9:
  * Order Search: input#quickSearchTextbox, "Last, First", Enter; an ag-grid of
    [role=row] with [col-id] cells (candidateName, status, result, package...).
    "First Last" matches ANY of the words, so a two-word surname brought back
    every Garcia (120) and the person was not on the page we read; "Last,
    First" puts them first (12/9). See search_terms.
  * The order: click its candidateName cell -> side panel ("#<id>" in its
    header). Overview -> "Submitted Services": a plain <table> whose cells
    carry data-testid description-*, identifier*, createdOn*, completedOn*,
    status*, etaResult*.
  * A search's ETA/Result says CLEAR / PASSED / COMPLETE when done, a date
    while pending, and REVIEW (or CONSIDER) / UNPERFORMABLE when Sterling
    wants somebody to look.

Ships to office computers: stdlib + patchright.
"""
from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

DASHBOARD = "https://sterlingcheck.app/dashboard/#/dashboard/"
SEARCH = "input#quickSearchTextbox"

UNPERFORMABLE = "Unperformable"
REVIEW = "Review"
PENDING = "pending"
_REVIEW_WORDS = ("REVIEW", "CONSIDER")


# --- pure: picking the order and judging what is inside it -----------------

def _split_candidate(s: str) -> Tuple[str, str]:
    """'Doe, Jane Marie' -> ('Jane Marie', 'Doe')."""
    if "," in s:
        fam, giv = s.split(",", 1)
        return giv.strip(), fam.strip()
    bits = s.split()
    return " ".join(bits[:-1]), (bits[-1] if bits else "")


def _fits(first: str, last: str, candidate: str) -> bool:
    from automations.charter_uploads.names import name_fits
    return name_fits(first, last, *_split_candidate(candidate))


def pick_check(rows: List[Dict], first: str, last: str) -> Tuple[Optional[Dict], str]:
    """The person's background-check ORDER, whatever state it is in, or
    (None, why). An invite is not an order (nothing has been run yet), and a
    drug screen is a different order. Several checks: the Elite one, newest."""
    mine = [r for r in rows if _fits(first, last, r.get("candidate", ""))]
    if not mine:
        return None, "no Sterling order under this name"
    checks = [r for r in mine
              if "drug" not in r.get("package", "").lower()
              and "invite" not in r.get("status", "").lower()]
    if not checks:
        return None, "only invites (or a drug screen) -- nothing run yet"
    elite = [r for r in checks if "elite" in r.get("package", "").lower()]
    return sorted(elite or checks, key=lambda r: r.get("created", ""))[-1], ""


def verdict(services: List[Dict]) -> Tuple[str, List[str]]:
    """(Unperformable | Review | pending, [the searches that say so]).

    Unperformable wins over Review: it is the one Sterling says it will close
    the candidate on if nobody answers ("If there is no feedback from you, we
    will assume that this person is no longer a candidate")."""
    def words(s):
        return " ".join(str(s.get(k) or "") for k in ("status", "result")).upper()
    unp = [s.get("service", "") for s in services if "UNPERFORM" in words(s)]
    if unp:
        return UNPERFORMABLE, unp
    rev = [s.get("service", "") for s in services
           if any(w in words(s).split() for w in _REVIEW_WORDS)]
    if rev:
        return REVIEW, rev
    return PENDING, []


# --- the page ----------------------------------------------------------------

_ROWS_JS = """() => [...document.querySelectorAll('[role=row]')].map(r => {
  const o = {};
  r.querySelectorAll('[col-id]').forEach(c => { o[c.getAttribute('col-id')] = (c.innerText || '').trim(); });
  return o;
}).filter(o => o.candidateName)"""

# Only the three columns this needs. The Identifier column (the SSN on an SSN
# trace) is never read.
_SERVICES_JS = """() => {
  const h = [...document.querySelectorAll('h1,h2,h3,h4,h5,h6,div,span')]
    .find(e => (e.textContent || '').trim() === 'Submitted Services');
  let box = h;
  for (let i = 0; i < 6 && box && !box.querySelector('table'); i++) box = box.parentElement;
  const t = box && box.querySelector('table');
  if (!t) return null;
  const cell = (r, p) => { const c = r.querySelector('td[data-testid^="' + p + '"]');
                           return c ? (c.innerText || '').trim() : null; };
  return [...t.querySelectorAll('tr')]
    .map(r => ({service: cell(r, 'description'), status: cell(r, 'status'),
                result: cell(r, 'etaResult')}))
    .filter(o => o.service !== null);
}"""


def _rows(page) -> List[Dict]:
    out = []
    for o in page.evaluate(_ROWS_JS) or []:
        if o.get("id", "").strip().upper() == "ID":          # the header row
            continue
        out.append({"id": o.get("id", ""), "candidate": o.get("candidateName", ""),
                    "status": o.get("status", ""), "result": o.get("result", ""),
                    "package": o.get("package", ""), "created": o.get("createdDate", "")})
    return out


def search_terms(first: str, last: str) -> List[str]:
    """What to type into Order Search, best first.

    "Last, First" is how Sterling files a name, and it ranks that person at the
    top: tried live 12/9 on six real people -- one-word, two-word and hyphenated
    surnames, up to 151 results -- first data row every time. "First Last" is
    kept as the fallback only: it matches ANY word, so a two-word surname
    drowned the person under every Garcia / Hernandez and the check answered
    "no Sterling order" for two people who had one."""
    return [f"{last}, {first}", f"{first} {last}"]


def search(page, first: str, last: str, *, timeout_ms: int = 30000) -> List[Dict]:
    """Order Search (see search_terms); the grid's data rows. Waits for a row
    carrying this person's name (the header row fills first and reads like a
    row -- Raf's box, 12/7), gives up on a wording after ~15 s, and tries the
    next."""
    rows: List[Dict] = []
    for term in search_terms(first, last):
        box = page.locator(SEARCH).first
        box.wait_for(state="visible", timeout=timeout_ms)
        box.fill("")
        box.fill(term)
        box.press("Enter")
        page.get_by_text(re.compile(r"Order Search for", re.I)).first.wait_for(
            timeout=timeout_ms)
        for _ in range(20):
            page.wait_for_timeout(750)
            rows = _rows(page)
            if any(_fits(first, last, r["candidate"]) for r in rows):
                return rows
    return rows


def reset(page, *, timeout_ms: int = 60000) -> None:
    """A clean dashboard between people: go there AND reload, or the last
    person's open side panel blocks the next row click (Raf's box, 12/7)."""
    page.goto(DASHBOARD, timeout=timeout_ms)
    page.reload(timeout=timeout_ms)
    page.locator(SEARCH).first.wait_for(state="visible", timeout=timeout_ms)


def services(page, order_id: str, *, timeout_ms: int = 30000) -> List[Dict]:
    """Open the order and read its Submitted Services table."""
    row = page.locator("[role=row]").filter(
        has=page.locator(f'[col-id="id"]:text-is("{order_id}")')).first
    row.locator('[col-id="candidateName"]').first.click()
    page.get_by_text(f"#{order_id}").first.wait_for(timeout=timeout_ms)
    got: Optional[List[Dict]] = None
    for _ in range(30):
        got = page.evaluate(_SERVICES_JS)
        if got:
            return got
        page.wait_for_timeout(500)
    raise RuntimeError("the order opened but its Submitted Services table "
                       "never appeared")


def read_one(page, first: str, last: str) -> Dict:
    """{'status': 'read', 'order', 'order_status', 'verdict', 'flagged'} or
    {'status': 'not_found'|'error', 'why'}."""
    try:
        rows = search(page, first, last)
    except Exception as e:                                  # noqa: BLE001
        return {"status": "error", "why": f"search failed ({type(e).__name__})"}
    order, why = pick_check(rows, first, last)
    if order is None:
        return {"status": "not_found", "why": why}
    try:
        got = services(page, order["id"])
    except Exception as e:                                  # noqa: BLE001
        return {"status": "error", "order": order["id"],
                "why": f"{type(e).__name__}: {str(e)[:120]}"}
    v, flagged = verdict(got)
    return {"status": "read", "order": order["id"],
            "order_status": order.get("status", ""), "verdict": v,
            "flagged": flagged}


def run(payload: Dict, *, office_key: str, log=print) -> Dict:
    """The `bg_services` office job. -> {'status': 'done'|'error',
    'people': {name: read_one(...)}}. Never raises. Read-only, so live and
    dry are the same walk."""
    people = [p for p in (payload.get("people") or [])
              if str(p.get("first") or "").strip() and str(p.get("last") or "").strip()]
    if not people:
        return {"status": "error", "error": "nobody in the job"}
    from patchright.sync_api import sync_playwright

    from automations.icd_alerts import config as C
    from automations.icd_alerts import sterling_send as SS
    creds = C.sterling_creds()
    if not creds:
        return {"status": "error", "error": "this computer has no Sterling login saved"}
    out: Dict[str, Dict] = {}
    try:
        with sync_playwright() as p:
            ctx = SS._context(p, headless=True)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                SS.sign_in(page, creds, office_key=office_key, log=log)
                try:
                    SS.clear_multi_user(page, log)       # "Multiple user alert" -> Yes
                except Exception:                           # noqa: BLE001
                    pass
                page = SS._live_page(ctx, page)
                page.goto(DASHBOARD, timeout=SS.STEP_TIMEOUT_MS)
                page.locator(SEARCH).first.wait_for(timeout=SS.STEP_TIMEOUT_MS)
                for i, person in enumerate(people):
                    first, last = person["first"].strip(), person["last"].strip()
                    name = f"{first} {last}"
                    try:
                        if i:
                            page = SS._live_page(ctx, page)
                            reset(page, timeout_ms=SS.STEP_TIMEOUT_MS)
                        out[name] = read_one(page, first, last)
                    except Exception as e:                  # noqa: BLE001
                        out[name] = {"status": "error",
                                     "why": f"{type(e).__name__}: {str(e)[:120]}"}
                    r = out[name]
                    log(f"bg_services: {name} -> {r.get('verdict') or r['status']}"
                        + (f" ({', '.join(r['flagged'])})" if r.get("flagged") else "")
                        + (f" ({r['why']})" if r.get("why") else ""))
            finally:
                try:
                    ctx.close()
                except Exception:                           # noqa: BLE001
                    pass
    except Exception as e:                                  # noqa: BLE001
        return {"status": "error", "error": f"Sterling: {type(e).__name__}: {str(e)[:160]}",
                "people": out}
    return {"status": "done", "people": out}
