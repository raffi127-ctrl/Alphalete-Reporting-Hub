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


# The wireless grid's two rows for one order: its header row, and the next row
# (the nested table holding its lines).
_ORDER_ROWS_JS = r"""(order) => {
  document.querySelectorAll('[data-shot]').forEach(e => e.removeAttribute('data-shot'));
  const rows = [...document.querySelectorAll("table[id*='WirelessDash'] tr")]
    .filter(r => [...r.children].some(c => (c.innerText || c.textContent || '').trim() === order));
  const row = rows[rows.length - 1];
  if (!row) return 'order not on the grid';
  row.setAttribute('data-shot', 'order');
  const next = row.nextElementSibling;
  if (!next) return 'no lines under the order';
  next.setAttribute('data-shot', 'lines');
  return next.offsetHeight > 0 ? 'open' : 'closed';
}"""


def line_facts(text: str) -> List[str]:
    """'Line 3 | 555-010-1111 | Cancelled | iPhone' per line off a card's
    Tracking Information blocks."""
    out, cur = [], {}
    ls = [" ".join(l.split()) for l in str(text or "").splitlines() if l.strip()]
    keys = {"-Line:": "line", "Line Number:": "number", "Line Status:": "status", "Phone:": "phone", "Ship Date:": "ship"}
    for i, l in enumerate(ls):
        k = keys.get(l)
        if not k or i + 1 >= len(ls):
            continue
        if k == "line":
            if cur:
                out.append(cur)
            cur = {}
        if cur or k == "line":
            v = ls[i + 1]
            cur.setdefault(k, "" if v.endswith(":") else v)
    if cur:
        out.append(cur)
    return ["Line %s | %s | %s | %s | ship date %s" % tuple(c.get(k) or "-" for k in ("line", "number", "status", "phone", "ship"))
            for c in out if c.get("number")]


def shots(order_id: str, wireless_order: str, day, log=print) -> int:
    """READ-ONLY pictures of one order, zipped into the private file-drop tab:
    its rows on the Wireless grid (every line with its status), and the
    customer card off Sales Order History. Carlos 2026-12-26: "what do you
    see on sara plus. take a screenshot"."""
    import io
    import zipfile
    from patchright.sync_api import sync_playwright
    from automations.nds_metrics.customer_email import open_hub_panel
    from automations.nds_metrics.run import NDS_SARA_CREDS, NDS_SARA_PROFILE, wait_for_profile
    from automations.nds_tnc_check.run import _open_card
    from automations.rc_contact_sync import config as RC, sara
    from automations.rc_contact_sync.status_probe import _wireless_panel_dump
    from automations.shared import lucy_send_file as L
    quiet = lambda *a, **k: None  # noqa: E731
    cr = json.loads(NDS_SARA_CREDS.read_text())
    wait_for_profile(log=log)
    pics = {}
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(NDS_SARA_PROFILE), headless=True, args=["--disable-sync"],
            viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            base = sara.login(page, cr["email"], cr["password"], log=log)
            try:
                page.goto(base + RC.HUB_PATH, wait_until="networkidle", timeout=RC.NAV_TIMEOUT_MS)
                _wireless_panel_dump(page, day, day, quiet)
                state = page.evaluate(_ORDER_ROWS_JS, wireless_order)
                log("SHOT|wireless grid|%s" % state)
                if state == "closed":
                    page.click("[data-shot='order'] td:first-child input, [data-shot='order'] td:first-child a, "
                               "[data-shot='order'] td:first-child button", timeout=15_000)
                    page.wait_for_timeout(3000)
                    state = page.evaluate(_ORDER_ROWS_JS, wireless_order)
                    log("SHOT|wireless grid after opening the row|%s" % state)
                for what in ("order", "lines"):
                    el = page.locator("[data-shot='%s']" % what)
                    if el.count():
                        log("SHOT|%s|%s" % (what, mask(" | ".join(el.first.inner_text().split("\n")))[:900]))
                        if el.first.is_visible():
                            pics["grid-%s.png" % what] = el.first.screenshot()
            except Exception as e:  # noqa: BLE001 -- the card may still work
                log("SHOT|wireless grid|NOT TAKEN|%s: %s" % (type(e).__name__, str(e)[:300]))
            try:
                open_hub_panel(page, base + RC.HUB_PATH, sara.open_order_history_panel,
                               nav_timeout=RC.NAV_TIMEOUT_MS, log=quiet)
                sara._set_telerik_date(page, RC.FIELD_START, day)
                sara._set_telerik_date(page, RC.FIELD_END, day)
                sara._submit(page, log=quiet)
                if page.evaluate("(o) => (document.getElementById('%s') || {innerText: ''}).innerText.includes(o)" % RC.GRID_DATA,
                                 order_id):
                    log("SHOT|history row|" + mask(page.evaluate(
                        """(c) => { const r = [...document.querySelectorAll('#' + c.gid + ' tbody > tr')]
                             .find(x => (x.innerText || '').includes(c.oid));
                             return r ? [...r.querySelectorAll('td')].map(d => (d.innerText || '').trim())
                               .filter(Boolean).join(' | ') : 'none'; }""",
                        {"gid": RC.GRID_DATA, "oid": order_id}))[:900])
                    log("SHOT|card|%s" % _open_card(page, order_id, 0))
                    card = None
                    for _ in range(40):
                        page.wait_for_timeout(700)
                        for fr in page.frames:
                            if fr != page.main_frame:
                                try:
                                    txt = fr.evaluate("() => document.body ? document.body.innerText : ''") or ""
                                except Exception:  # noqa: BLE001 -- the card is still loading
                                    continue
                                if order_id in txt and "Line Status:" in txt:
                                    card = (fr, txt)
                        if card:
                            break
                    if card:
                        page.wait_for_timeout(1500)
                        for l in line_facts(card[1]):
                            log("SHOT|card|" + l)
                        ls = [" ".join(x.split()) for x in card[1].splitlines() if x.strip()]
                        for i, l in enumerate(ls):
                            if re.search(r"(?i)cancel|status|note|comment|tracking number|order (id|number|date)", l):
                                log("SHOT|card says|" + mask(" ".join(ls[i:i + 2]))[:300])
                        at = next((i for i, l in enumerate(ls) if "Date Noted By Type" in l or l == "Date"), None)
                        for l in (ls[at:at + 60] if at is not None else []):
                            log("SHOT|note|" + mask(l)[:700])
                        pics["card.png"] = card[0].locator("body").screenshot()
                        # the order's own history, a read-only view (never the
                        # Summary Email button beside it: that one sends)
                        before = {f.url for f in page.frames}
                        said = card[0].evaluate(
                            """() => { const e = [...document.querySelectorAll('a, button, input, span')]
                                 .find(x => /^order history$/i.test((x.innerText || x.value || '').trim()));
                                 if (!e) return 'no Order History button'; e.click(); return 'clicked'; }""")
                        log("SHOT|order history|" + said)
                        page.wait_for_timeout(6000)
                        for fr in [f for pg in ctx.pages for f in pg.frames]:
                            try:
                                txt = fr.evaluate("() => document.body ? document.body.innerText : ''") or ""
                            except Exception:  # noqa: BLE001
                                continue
                            old = set(ls) if fr == card[0] else set()
                            if fr == card[0] or fr.url not in before:
                                new = [" ".join(x.split()) for x in txt.splitlines() if x.strip()]
                                for l in [x for x in new if x not in old][:80]:
                                    log("SHOT|order history says|" + mask(l)[:400])
                        pics["history.png"] = ctx.pages[-1].screenshot()
                    else:
                        log("SHOT|card|NOT TAKEN|it never showed its lines")
                else:
                    log("SHOT|card|NOT TAKEN|%s is not on the %s page" % (order_id, day))
            except Exception as e:  # noqa: BLE001
                log("SHOT|card|NOT TAKEN|%s: %s" % (type(e).__name__, str(e)[:300]))
        finally:
            ctx.close()
    if pics:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for n, b in pics.items():
                z.writestr(n, b)
        tmp = RC.CONFIG_DIR / "saraplus-shots.zip"
        tmp.write_bytes(buf.getvalue())
        try:
            L.drop(str(tmp))
        finally:
            tmp.unlink()
    log("SHOT|%d picture(s)|%s" % (len(pics), ", ".join(pics)))
    print("=== done ===", flush=True)
    return 0 if pics else 1
