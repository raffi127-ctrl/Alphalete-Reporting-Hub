# -*- coding: utf-8 -*-
"""Search Smart Circle's Tableau site for a word and print what it finds --
run on a Lucy, whose OwnerVille SSO session is the only way in.

Carlos 2026-12-06: "I believe on tableau there should be a verizon workbook
where you can see churn" -- his own Chrome stops at the Tableau sign-in and
the Lucys hold the session (shared.tableau_patchright.tableau_session), so
the look-up runs there and the answer comes back in the Mini Control
Result cell (and, with --dm, a screenshot of the results page as Lucy).

    lucy rerun tableau_find -- --q verizon
    lucy rerun tableau_find -- --q verizon --dm U046G04P5LG
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path
from typing import List, Optional
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "output" / "tableau_find"
SITE = "https://us-east-1.online.tableau.com/#/site/sci"


def _links(page) -> List[tuple]:
    """Every (text, href) on the page."""
    return [tuple(x) for x in page.eval_on_selector_all(
        "a[href]", "els => els.map(e => [e.innerText.trim(), e.href])")]


def _type_search(page, q: str, settle_ms: int) -> None:
    """The search page ignores ?q= (it opened on '655 results' with an empty
    box, 2026-12-06 18:29): type the word into the top bar and press Enter,
    the way Carlos found the workbook."""
    page.goto("%s/search" % SITE, wait_until="domcontentloaded")
    page.wait_for_timeout(settle_ms // 2)
    box = page.locator("input[placeholder*='Search']").first
    box.click()
    box.fill(q)
    page.keyboard.press("Enter")
    page.wait_for_timeout(settle_ms)


def search(page, q: str, settle_ms: int = 12_000, shot: Optional[Path] = None) -> List[str]:
    """The site's own search (the top bar's "Press Enter to see all":
    #/site/sci/search?q=...) -- what found 'Verizon Wireless Sales Metrics'
    (Credico project, Diana Phan) for Carlos on 2026-12-06 after the Explore
    list filters (type=all / workbook / view) came back empty twice. Returns
    every line of text naming the word plus every workbook / view link."""
    _type_search(page, q, settle_ms)
    text = page.inner_text("body")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    print("landed: %s | title: %s | %d text line(s)" % (page.url[:120], page.title()[:80], len(lines)))
    for ln in lines[:8]:
        print("  page: " + ln[:120])
    if shot is not None:
        page.screenshot(path=str(shot), full_page=True)
    out, seen = [], set()
    for ln in lines:
        if q.lower() in ln.lower() and ln not in seen:
            seen.add(ln)
            out.append(ln)
    for text_, href in _links(page):
        if ("/workbooks/" in href or "/views/" in href) and href not in seen:
            seen.add(href)
            out.append("%s -> %s" % (text_[:60], href))
    return out


def open_workbook(page, q: str, settle_ms: int = 12_000) -> List[str]:
    """Open the first workbook the search names and list its views (name ->
    url), the handles the screenshot / crosstab jobs need."""
    _type_search(page, q, settle_ms)
    wb = next((h for t, h in _links(page) if "/workbooks/" in h and q.lower() in (t + h).lower()), None)
    if not wb:
        wb = next((h for t, h in _links(page) if "/workbooks/" in h), None)
    if not wb:
        return ["(no workbook link on the search page)"]
    page.goto(wb if "/views" in wb else wb.rstrip("/") + "/views", wait_until="domcontentloaded")
    page.wait_for_timeout(settle_ms)
    print("workbook: %s | title: %s" % (page.url[:140], page.title()[:80]))
    out = ["workbook -> " + wb]
    for t, h in _links(page):
        if "/views/" in h and h not in out:
            out.append("%s -> %s" % (t[:60], h))
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="search Tableau (sci) for a word, on a Lucy")
    ap.add_argument("--q", required=True)
    ap.add_argument("--dm", help="Slack user id: send the results screenshot as Lucy")
    ap.add_argument("--open", action="store_true", help="open the first workbook found and list its views")
    a = ap.parse_args(argv)
    from automations.shared.tableau_patchright import tableau_session
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    png = OUT_DIR / ("tableau_find_%s_%s.png" % (a.q, dt.date.today().isoformat()))
    with tableau_session(headless=True, allow_form_login=False, verbose=False) as page:
        hits = search(page, a.q, shot=png)
        if a.open:
            hits += open_workbook(page, a.q)
    for h in hits[:40]:
        print("  " + h[:160])
    # the Mini Control Result cell shows the TAIL (~470 chars): the TL;DR last
    tldr = "; ".join(h[:60] for h in hits[:6]) or "nothing on the site names it (no workbook, view or project)"
    print("TL;DR tableau (sci) search '%s': %d hit line(s): %s" % (a.q, len(hits), tldr[:380]))
    if a.dm:
        from automations.icd_alerts.post import assert_posting_as_lucy
        from automations.shared.slack_metrics_post import _client
        assert_posting_as_lucy(log=print)
        client = _client()
        channel = client.conversations_open(users=a.dm)["channel"]["id"] if a.dm.startswith("U") else a.dm
        client.files_upload_v2(channel=channel, file=str(png), filename=png.name,
                                  initial_comment="Tableau (sci) search for *%s*: %d hit line(s)" % (a.q, len(hits)))
        print("sent %s to %s" % (png.name, a.dm))
    return 0


if __name__ == "__main__":
    sys.exit(main())
