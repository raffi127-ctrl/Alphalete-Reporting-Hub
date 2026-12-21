"""Read pages on AT&T Knowledge+ (attknowledgeplus.com) with Carlos's SARA login.

READ-ONLY. Carlos 2026-12-20: "check knowledge plus ... Lucy uses my Sara
logins to get in". Knowledge+ has a "SARA sign in" button; this opens it in
the NDS SaraPlus profile Lucy 2 already uses (so the SaraPlus trust cookie is
there), lets the SARA login fill itself from the NDS creds file if Knowledge+
asks, then visits the pages/searches asked for and uploads what it saw --
url, title, visible text, links -- to the control sheet's 'KPlus Read' tab
(base64 JSON) plus a screenshot of the last page to 'KPlus Shot'.

    lucy rerun kplus_read                       # sign in + home page
    lucy rerun kplus_read --search samsung_tiered   (_ = space)
    lucy rerun kplus_read --click Promotions
    lucy rerun kplus_read --path "/asset/view?id=2927"

Never clicks anything that changes data; never prints the password.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Dict, List
from urllib.parse import quote_plus

BASE = "https://attknowledgeplus.com"
TAB = "KPlus Read"
SHOT_TAB = "KPlus Shot"

_DUMP_JS = """() => {
  const vis = e => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const links = [];
  document.querySelectorAll('a[href]').forEach(a => {
    const t = (a.innerText || a.getAttribute('aria-label') || a.title || '').trim();
    if (vis(a)) links.push([t.slice(0, 120), a.href.slice(0, 300)]);
  });
  const inputs = [];
  document.querySelectorAll('input,button,select,textarea').forEach(e => {
    if (!vis(e)) return;
    inputs.push([e.tagName, e.type || '', e.name || '', e.id || '',
                 (e.placeholder || e.innerText || e.value || '').trim().slice(0, 60)]);
  });
  const frames = Array.from(document.querySelectorAll('iframe')).map(f => f.src.slice(0, 300));
  return {text: (document.body ? document.body.innerText : '').slice(0, 60000),
          links: links.slice(0, 400), inputs: inputs.slice(0, 80), frames};
}"""


def _dump(page, label: str, log) -> Dict:
    try:
        page.wait_for_load_state("networkidle", timeout=20000)
    except Exception:  # noqa: BLE001
        pass
    time.sleep(2)
    d = page.evaluate(_DUMP_JS)
    d.update({"label": label, "url": page.url, "title": page.title()})
    log("[kplus] %s -> %s (%d chars, %d links)"
        % (label, page.url[:120], len(d["text"]), len(d["links"])))
    return d


def _fill_login(page, email: str, password: str, log) -> bool:
    """Fill a visible email/user + password form (Knowledge+'s own or the
    SARA one it hands off to). True when something was submitted."""
    pw = page.locator("input[type=password]:visible")
    if pw.count() == 0:
        return False
    user = page.locator(
        "input[type=email]:visible, input[name*=user i]:visible, "
        "input[id*=user i]:visible, input[name*=email i]:visible, "
        "input[id*=email i]:visible, input[type=text]:visible").first
    try:
        user.fill(email, timeout=5000)
    except Exception as e:  # noqa: BLE001
        log("[kplus] no user field (%s)" % type(e).__name__)
    pw.first.fill(password)
    btn = page.locator(
        "button[type=submit]:visible, input[type=submit]:visible, "
        "button:has-text('Sign In'):visible, button:has-text('Log In'):visible, "
        "a:has-text('Sign In'):visible").first
    try:
        btn.click(timeout=5000)
    except Exception:  # noqa: BLE001
        pw.first.press("Enter")
    log("[kplus] submitted a login form on %s" % page.url[:100])
    return True


def _okay(page, log) -> None:
    """Close Knowledge+'s 'Location Permission Request' box (geolocation is
    already granted on the context; the box still wants its Okay)."""
    try:
        b = page.locator("button:has-text('Okay'):visible")
        if b.count():
            b.first.click(timeout=4000)
            log("[kplus] clicked Okay on the location box")
            time.sleep(2)
    except Exception:  # noqa: BLE001
        pass


def main(argv: List[str] = None) -> int:
    ap = argparse.ArgumentParser(prog="kplus_read")
    ap.add_argument("--search", action="append", default=[],
                    help="Knowledge+ search term (repeatable)")
    ap.add_argument("--path", action="append", default=[],
                    help="Knowledge+ path or full url to read (repeatable)")
    ap.add_argument("--click", action="append", default=[],
                    help="home-page tile text to open, spaces as _ (repeatable)")
    ap.add_argument("--open", action="append", default=[],
                    help="Promotions document title to open + fetch its PDF, spaces as _")
    a = ap.parse_args(argv)

    from patchright.sync_api import sync_playwright
    from automations.nds_metrics.run import (NDS_SARA_CREDS, NDS_SARA_PROFILE,
                                             wait_for_profile)
    from automations.rc_contact_sync.status_probe import _upload_bytes, _upload_shot
    log = lambda m: print(m, flush=True)  # noqa: E731
    cr = json.loads(NDS_SARA_CREDS.read_text())
    NDS_SARA_PROFILE.mkdir(parents=True, exist_ok=True)
    wait_for_profile(log=log)
    pages: List[Dict] = []
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(NDS_SARA_PROFILE), headless=True, args=["--disable-sync"],
            viewport={"width": 1500, "height": 1100},
            permissions=["geolocation"],
            geolocation={"latitude": 32.7767, "longitude": -96.7970})
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(BASE + "/sara-sign-in", wait_until="domcontentloaded",
                      timeout=60000)
            pages.append(_dump(page, "sara-sign-in", log))
            _okay(page, log)
            # ONE submit only: a wrong guess repeated can lock the SARA login.
            if _fill_login(page, cr["email"], cr["password"], log):
                time.sleep(8)
                _okay(page, log)
                pages.append(_dump(page, "after-login", log))
            if "attknowledgeplus.com" not in page.url:
                page.goto(BASE + "/", wait_until="domcontentloaded", timeout=60000)
            pages.append(_dump(page, "home", log))
            for term in a.search:
                term = term.replace("_", " ")
                page.goto(BASE + "/home", wait_until="domcontentloaded", timeout=60000)
                time.sleep(4)
                box = page.locator("input[placeholder*='Search']:visible").first
                box.fill(term)
                box.press("Enter")
                time.sleep(6)
                pages.append(_dump(page, "search:" + term, log))
            for label in a.click:
                label = label.replace("_", " ")
                page.goto(BASE + "/home", wait_until="domcontentloaded", timeout=60000)
                time.sleep(4)
                try:
                    page.get_by_text(label, exact=True).first.click(timeout=8000)
                    time.sleep(6)
                    pages.append(_dump(page, "click:" + label, log))
                except Exception as e:  # noqa: BLE001
                    log("[kplus] could not click %r: %s" % (label, type(e).__name__))
            pdf_n = 0
            for title in a.open:
                title = title.replace("_", " ")
                page.goto(BASE + "/asset/list?id=16&name=Promotions",
                          wait_until="domcontentloaded", timeout=60000)
                time.sleep(5)
                pdf_urls: List[str] = []
                page.on("response", lambda r: pdf_urls.append(r.url)
                        if "pdf" in (r.headers.get("content-type") or "").lower() else None)
                try:
                    page.get_by_text(title, exact=True).first.click(timeout=8000)
                except Exception:  # noqa: BLE001 — not under Promotions: search it
                    try:
                        box = page.locator("input[placeholder*='Search']:visible").first
                        box.fill(title)
                        box.press("Enter")
                        time.sleep(6)
                        page.get_by_text(title, exact=False).nth(1).click(timeout=8000)
                    except Exception as e:  # noqa: BLE001
                        log("[kplus] could not open %r: %s" % (title, type(e).__name__))
                        continue
                time.sleep(8)
                d = _dump(page, "open:" + title, log)
                srcs = page.evaluate("""() => Array.from(document.querySelectorAll(
                    'iframe,embed,object,a[href]')).map(e => e.src || e.data || e.href || '')
                    .filter(u => /pdf|blob:|download|file/i.test(u))""")
                d["pdf_candidates"] = list(dict.fromkeys(pdf_urls + srcs))[:20]
                pages.append(d)
                for u in d["pdf_candidates"]:
                    if u.startswith("blob:"):
                        continue
                    try:
                        resp = page.request.get(u, timeout=60000)
                        body = resp.body()
                    except Exception as e:  # noqa: BLE001
                        log("[kplus] fetch failed %s: %s" % (u[:80], type(e).__name__))
                        continue
                    if body[:4] == b"%PDF":
                        pdf_n += 1
                        _upload_bytes(body, "KPlus PDF %d" % pdf_n, log=log)
                        d.setdefault("pdf_tabs", []).append(["KPlus PDF %d" % pdf_n, u])
                        break
            for path in a.path:
                url = path if path.startswith("http") else BASE + path
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
                pages.append(_dump(page, "path:" + path, log))
            try:
                _upload_shot(page.screenshot(full_page=True), SHOT_TAB, log)
            except Exception as e:  # noqa: BLE001
                log("[kplus] screenshot failed: %s" % e)
        finally:
            ctx.close()
    blob = json.dumps(pages, ensure_ascii=False).encode()
    _upload_bytes(blob, TAB, log=log)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
