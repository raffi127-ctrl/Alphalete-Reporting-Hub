"""SaraPlus Customers -> Search Options, READ-ONLY: who is behind a phone
number or a SARA order id, submitted order or not.

The reports only list submitted orders, and Activities leaves the customer
and phone blank, so a port a rep started and never finished shows on neither.
Carlos 2026-12-26: "on sara plus check if any one has tried to port these
numbers over".

    lucy rerun nds_wireless_pull --find 5550101111,NG123456789 --customers

It only types into the search boxes and presses Search. Nothing is saved,
opened for editing or submitted. Python 3.9-safe.
"""
from __future__ import annotations

import json
import re
from typing import List, Sequence

PATH = "ServicePages/CustomerRecords.aspx"
_EMAIL = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9.-]+)")

# The search box under a label: the visible text input nearest after the
# label's own text. Marked with an attribute so it can be filled normally.
_MARK_JS = r"""([label, attr]) => {
  document.querySelectorAll('[' + attr + ']').forEach(e => e.removeAttribute(attr));
  const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const norm = s => (s || '').replace(/\s+/g, ' ').replace(/:$/, '').trim().toLowerCase();
  const boxes = [...document.querySelectorAll('input')].filter(e => vis(e) && ['text', 'tel', 'search', ''].includes(e.type || ''));
  const own = [...document.querySelectorAll('label,span,td,div,th,p,b')].filter(e => vis(e) && !e.children.length && norm(e.textContent) === norm(label));
  let hit = boxes.find(b => norm(b.placeholder) === norm(label));
  // the search form is the LAST place these labels appear (a customer card repeats some)
  for (const l of own.reverse()) {
    if (hit) break;
    hit = boxes.find(b => l.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
  }
  if (!hit) return '';
  hit.setAttribute(attr, '1');
  return hit.id || hit.name || 'box';
}"""

_FORM_JS = r"""() => {
  const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  return [...document.querySelectorAll('input,select,button,a[id]')].filter(vis)
    .filter(e => e.type !== 'hidden' && e.type !== 'password')
    .map(e => e.tagName + ':' + (e.type || '') + ' #' + e.id + ' ' + (e.placeholder || '') + ' = ' +
      ((e.tagName === 'A' || e.tagName === 'BUTTON' ? e.innerText : e.value) || '').replace(/\s+/g, ' ').slice(0, 40)).slice(0, 70);
}"""


def mask(text: str) -> str:
    return _EMAIL.sub(r"\1***@\2", str(text or ""))


def kind(term: str) -> str:
    """Which search box a term goes in."""
    return "Phone Number" if re.fullmatch(r"\d{10}", term) else "SARA Order ID"


def lines_of(text: str, cap: int = 170) -> List[str]:
    """The page's text: one line per non-blank line, e-mails masked."""
    out = [mask(" ".join(l.split())) for l in str(text or "").splitlines()]
    return [l[:220] for l in out if l][:cap]


def search(terms: Sequence[str], log=print) -> int:
    from patchright.sync_api import sync_playwright
    from automations.nds_metrics.run import NDS_SARA_CREDS, NDS_SARA_PROFILE, wait_for_profile
    from automations.rc_contact_sync import config as RC, sara
    cr = json.loads(NDS_SARA_CREDS.read_text())
    wait_for_profile(log=log)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(NDS_SARA_PROFILE), headless=True, args=["--disable-sync"],
            viewport={"width": 1600, "height": 1000})
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            base = sara.login(page, cr["email"], cr["password"], log=log)
            for n, term in enumerate(terms):
                try:
                    page.goto(base + PATH, wait_until="networkidle", timeout=RC.NAV_TIMEOUT_MS)
                    page.wait_for_timeout(1500)
                    if n == 0:
                        log("CUST|page %s" % sara.page_state(page))
                        for c in page.evaluate(_FORM_JS):
                            log("CUST|control|" + mask(c))
                    box = page.evaluate(_MARK_JS, [kind(term), "data-find"])
                    if not box:
                        log("CUST|%s|NOT SEARCHED|no %r box on the page" % (term, kind(term)))
                        continue
                    page.click("[data-find='1']", timeout=15_000)
                    page.keyboard.type(term, delay=40)
                    page.keyboard.press("Tab")
                    typed = page.eval_on_selector("[data-find='1']", "e => e.value")
                    btn = page.locator("input[type=submit][value='Search' i]:visible, input[type=button][value='Search' i]:visible, "
                                       "button:visible:text-is('Search'), a:visible:text-is('Search')").last
                    btn.click(timeout=15_000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=45_000)
                    except Exception:  # noqa: BLE001
                        pass
                    page.wait_for_timeout(4000)
                    log("CUST|%s|searched by %s (box %s holds %r)" % (term, kind(term), box, typed))
                    for l in lines_of(page.evaluate("() => document.body.innerText")):
                        log("CUST|%s|%s" % (term, l))
                except Exception as e:  # noqa: BLE001 -- one bad search must not hide the others
                    log("CUST|%s|NOT SEARCHED|%s: %s" % (term, type(e).__name__, mask(str(e))[:300]))
        finally:
            ctx.close()
    print("=== done ===", flush=True)
    return 0
