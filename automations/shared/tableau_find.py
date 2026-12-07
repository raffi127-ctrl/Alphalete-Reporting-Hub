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


TYPES = ("workbook", "view", "project")


def search(page, q: str, settle_ms: int = 12_000, shot: Optional[Path] = None) -> List[str]:
    """The site's FLAT lists -- every workbook, every view, every project
    across all folders -- each filtered by `q`, and every line of text that
    names the word. (type=all is the project TREE: on the sci site that is
    one top-level folder, so a filter there matched nothing even though the
    first run, 2026-12-06 18:20, was signed in -- 'You've filtered out all
    the content' over 'US-Sales Network'.)"""
    seen, out = set(), []
    for t in TYPES:
        page.goto("%s/explore?type=%s&search=%s" % (SITE, t, quote(q)), wait_until="domcontentloaded")
        page.wait_for_timeout(settle_ms)
        text = page.inner_text("body")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        # evidence of WHERE the page landed, so a zero means "nothing on the
        # site" and not "the sign-in page": the url, the title, the first lines
        print("landed [%s]: %s | title: %s | %d text line(s)" % (t, page.url[:120], page.title()[:80], len(lines)))
        for ln in lines[:8]:
            print("  page: " + ln[:120])
        if shot is not None and t == "workbook":
            page.screenshot(path=str(shot), full_page=True)
        for ln in lines:
            if q.lower() in ln.lower() and ln not in seen:
                seen.add(ln)
                out.append("[%s] %s" % (t, ln))
    return out


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="search Tableau (sci) for a word, on a Lucy")
    ap.add_argument("--q", required=True)
    ap.add_argument("--dm", help="Slack user id: send the results screenshot as Lucy")
    a = ap.parse_args(argv)
    from automations.shared.tableau_patchright import tableau_session
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    png = OUT_DIR / ("tableau_find_%s_%s.png" % (a.q, dt.date.today().isoformat()))
    with tableau_session(headless=True, allow_form_login=False, verbose=False) as page:
        hits = search(page, a.q, shot=png)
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
