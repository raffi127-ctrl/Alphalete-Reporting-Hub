"""Credico Sales Management → Reports pull for the DD Bulletin. RUNS ON LUCY 1.

Credico is the second DD source: its direct deposits are ADDED to each owner's
weekly figure (override_bulletin/DD_SOURCES.md). Two things about it bite:

  * THE DATE RUNS ONE WEEK FORWARD. Week ending 3.22 is pulled as Saturday the
    28th. `dd_rows.credico_saturday()` owns that rule — never hand-pick a date.
  * IT REPORTS BY COMPANY, not by person (`Abyl Acquisition Group` → Abel
    Draper). Those owners are often missing from the main DD list entirely and
    have to be ADDED, so an unmapped office is somebody's money going missing.
    Nothing is dropped silently — an office with no owner mapping is reported in
    `pull()`'s notes and raises if NONE of them map.

AN OWNER'S CREDICO DD IS THE WHOLE OFFICE, not their own agent rows. Settled
against the VA's tab (DD_SOURCES.md, "RECONCILED AGAINST THE VA TAB"): Abel's own
agent rows come to $484 against a tab figure of $6,578, while his office comes to
$6,058 — the office total is what the tab was built from. `pull()` returns office
totals for that reason; the per-agent split rides along for a human to look at.

Row cleanup (LEDGER rows, blank-name continuation rows, +/- cancellation pairs)
is shared with the Tableau crosstab and lives in `override_bulletin/dd_rows.py`.

STATUS: end to end on real data, ON LUCY 1 (that is where the saved Credico
session lives). The usual order, all read-only on Credico's side:

    lucy rerun credico_fetch        # download the week's Fee Report file(s)
    lucy rerun credico_parse        # per-owner amounts out of them
    lucy rerun credico_reconcile    # match them against the VA's DD tab

`dd_data.load()` then folds the result into the bulletin. `--discover` /
`--deep` remain for when the Reports screen changes: they dump the screen's
structure to stdout AND to the `_credico_discover` tab of the override workbook,
so the result is readable from any machine.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from automations.credico.session import BASE, credico_session
from automations.override_bulletin.dd_rows import (COMPANY_TO_OWNER, credico_saturday,
                                                   normalize, summarize)

REPORTS_URL = f"{BASE}/#/dashboard/sales-management"
WORKBOOK_ID = "1IpDs2BGLByiJCMZ7tAAMFanYVn5DEDVxCYqPGz8Wu6E"
DUMP_TAB = "_credico_discover"
# The schedule_config id this download runs under. The run-manifest is filed
# under the same name, which is where reconcile / delivery_check look.
FETCH_REPORT_ID = "credico_fetch"
OUT = Path(__file__).resolve().parents[2] / "output" / "credico"


def discover(page=None, verbose=True):
    """Dump what the Reports screen actually offers — controls, tables, frames.

    Read-only. This exists so the extraction below is written against the real
    page instead of a guess."""
    rows = [["WHAT", "DETAIL", "SELECTOR / VALUE"]]

    def grab(pg, tag):
        rows.append(["url", tag, pg.url])
        for sel, what in (("a", "link"), ("button", "button"),
                          ("input", "input"), ("select", "select")):
            for el in pg.query_selector_all(sel)[:60]:
                try:
                    txt = " ".join((el.inner_text() or "").split())[:60]
                    if not txt and sel in ("input", "select"):
                        txt = (el.get_attribute("placeholder")
                               or el.get_attribute("name")
                               or el.get_attribute("type") or "")
                    if not txt:
                        continue
                    rows.append([what, txt, (el.get_attribute("href")
                                             or el.get_attribute("id")
                                             or el.get_attribute("class") or "")[:80]])
                except Exception:  # noqa: BLE001
                    continue
        for t in pg.query_selector_all("table")[:4]:
            hdr = [" ".join((h.inner_text() or "").split())
                   for h in t.query_selector_all("th")[:12]]
            if hdr:
                rows.append(["table-headers", tag, " | ".join(hdr)[:200]])

    own = page is None
    ctx = credico_session(headless=True) if own else None
    page = ctx.__enter__() if own else page
    try:
        page.goto(REPORTS_URL, wait_until="domcontentloaded")
        page.wait_for_timeout(5000)
        grab(page, "sales-management")
        for fr in page.frames[1:4]:              # SPAs often park the grid in a frame
            try:
                grab(fr, f"frame:{(fr.url or '')[:50]}")
            except Exception:  # noqa: BLE001
                continue
    finally:
        if own:
            ctx.__exit__(None, None, None)

    if verbose:
        for r in rows:
            print("  ".join(str(c)[:70].ljust(24) for c in r))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "discover.tsv").write_text(
        "\n".join("\t".join(str(c) for c in r) for r in rows), encoding="utf-8")
    try:
        _dump_to_sheet(rows)
        print(f"\n✓ {len(rows)} row(s) → '{DUMP_TAB}' tab + output/credico/discover.tsv")
    except Exception as e:  # noqa: BLE001
        print(f"\n⚠ couldn't write the '{DUMP_TAB}' tab ({e}) — the TSV is still on disk")
    return rows


def discover_deep(week_label="7.19.26", page=None, verbose=True):
    """Drive the controls and dump the grid they produce. READ-ONLY.

    The plain `--discover` pass sees only the empty form: Select Office, Select
    Campaign, a `.calendar` text input and a Load button (AngularJS). The rows
    only exist AFTER a Load, so this picks each office/campaign in turn, sets the
    Saturday, clicks Load and dumps what comes back. Clicking Load is a read —
    nothing on Credico is modified."""
    saturday = credico_saturday(week_label)
    rows = [["WHAT", "DETAIL", "VALUE"]]
    own = page is None
    ctx = credico_session(headless=True) if own else None
    page = ctx.__enter__() if own else page
    try:
        page.goto(REPORTS_URL, wait_until="domcontentloaded")
        page.wait_for_timeout(5000)

        sels = page.query_selector_all("select")
        opts = []
        for i, s in enumerate(sels):
            vals = [(o.get_attribute("value"), " ".join((o.inner_text() or "").split()))
                    for o in s.query_selector_all("option")]
            opts.append(vals)
            for v, t in vals:
                rows.append([f"select{i}-option", t, str(v)])
        for i, inp in enumerate(page.query_selector_all("input")):
            rows.append([f"input{i}", (inp.get_attribute("type") or "") + " " +
                         (inp.get_attribute("class") or "")[:40],
                         f"value={inp.get_attribute('value')!r} "
                         f"placeholder={inp.get_attribute('placeholder')!r}"])
        rows.append(["target-date", "computed one week forward",
                     f"{saturday:%Y-%m-%d} ({saturday:%m/%d/%Y})"])

        # WHY a select may be unreachable: the native <select> is hidden behind a
        # styled widget, or its panel is collapsed. select_option() waits for
        # visibility and times out. Record the evidence before working around it.
        for i, s in enumerate(sels):
            try:
                box = s.bounding_box()
                st = s.evaluate("""el => {
                    const c = getComputedStyle(el);
                    return [c.display, c.visibility, c.opacity,
                            el.offsetParent === null ? 'no-offsetParent' : 'ok',
                            (el.className||'').slice(0,60),
                            (el.parentElement ? el.parentElement.className : '').slice(0,60)].join(' ~ ');
                }""")
                rows.append([f"select{i}-visibility", str(box), st])
            except Exception as e:  # noqa: BLE001
                rows.append([f"select{i}-visibility", "ERROR", str(e)[:200]])
        for sel, what in (("a", "nav-link"), ("[ng-click]", "ng-click"),
                          (".nav-link,.nav-item,[role=tab]", "tab")):
            for el in page.query_selector_all(sel)[:40]:
                t = " ".join((el.inner_text() or "").split())[:60]
                if t:
                    rows.append([what, t, (el.get_attribute("ng-click")
                                           or el.get_attribute("href") or "")[:80]])
        body = " ".join((page.inner_text("body") or "").split())
        for i in range(0, min(len(body), 1600), 400):
            rows.append(["body-text", f"chars {i}", body[i:i + 400]])

        # THE PANEL IS HIDDEN UNTIL A REPORT IS CHOSEN. The selects report
        # display:block/visible but have no offsetParent and no bounding box, so
        # an ancestor is display:none. The nav shows why: a Reports list —
        # Fee Reports / Personal / CDF Report, each `r.getReport(report)` — and
        # the office/campaign/date form only appears after one is picked.
        def _set(el, value):
            """Set a <select> and tell Angular. select_option() needs the element
            visible; ng-model listens for a native change event, which a
            dispatched event satisfies even from patchright's isolated world."""
            el.evaluate("""(el, v) => {
                el.value = v;
                el.dispatchEvent(new Event('change', {bubbles: true}));
                el.dispatchEvent(new Event('input', {bubbles: true}));
            }""", value)

        def _dump_tables(tag):
            tables = page.query_selector_all("table")
            if not tables:
                # Credico renders the week's figures WITHOUT <table> — record the
                # real container structure and the text, or the parser is a guess.
                body = page.inner_text("body") or ""
                after = body.split("Fee Reports", 1)[-1]
                for i in range(0, min(len(after), 2400), 400):
                    rows.append(["  text", tag, after[i:i + 400].replace("\n", " ⏎ ")])
                for sel in ("[ng-repeat]", ".row", "ul li", "div[class*=grid]",
                            "div[class*=report]", "div[class*=col]"):
                    els = page.query_selector_all(sel)
                    for el in els[:6]:
                        t = " ".join((el.inner_text() or "").split())
                        if t and len(t) > 8:
                            rows.append([f"  {sel}", tag,
                                         f"[{len(els)} el] "
                                         f"cls={(el.get_attribute('class') or '')[:40]} "
                                         f"rpt={(el.get_attribute('ng-repeat') or '')[:40]} "
                                         f"| {t[:280]}"])
                dl = [b for b in page.query_selector_all("a, button")
                      if re.search(r"download|export|csv|excel|xls|pdf|print",
                                   ((b.inner_text() or "") + " " +
                                    (b.get_attribute("href") or "") + " " +
                                    (b.get_attribute("class") or "")), re.I)]
                for b in dl[:8]:
                    rows.append(["  download?", tag,
                                 f"{' '.join((b.inner_text() or '').split())[:40]} "
                                 f"href={(b.get_attribute('href') or '')[:90]} "
                                 f"ng-click={(b.get_attribute('ng-click') or '')[:60]}"])
                return
            for t in tables[:3]:
                hdr = [" ".join((h.inner_text() or "").split())
                       for h in t.query_selector_all("th")[:16]]
                if hdr:
                    rows.append(["  headers", tag, " | ".join(hdr)[:450]])
                for tr in t.query_selector_all("tbody tr")[:10]:
                    cells = [" ".join((td.inner_text() or "").split())
                             for td in tr.query_selector_all("td")[:16]]
                    if any(cells):
                        rows.append(["  row", tag, " | ".join(cells)[:450]])

        for label in ("Fee Reports", "Personal", "CDF Report"):
            try:
                # Opening one report replaces the list, so the other links are
                # gone by the next pass. goto() alone does NOT reset a hash-router
                # SPA already sitting on that URL (no navigation event fires) —
                # reload() does.
                page.goto(REPORTS_URL, wait_until="domcontentloaded")
                page.reload(wait_until="domcontentloaded")
                page.wait_for_timeout(5000)
                link = next((el for el in page.query_selector_all("[ng-click='r.getReport(report)']")
                             if label.lower() in (el.inner_text() or "").lower()), None)
                if link is None:
                    link = page.query_selector(f"a:has-text('{label}')")
                if link is None:
                    rows.append(["REPORT", label, "no link found"])
                    continue
                link.click()
                page.wait_for_timeout(4500)
                rows.append(["REPORT", label, f"opened — url {page.url}"])

                # The opened report lists WEEK DATES (Saturdays) as links. Record
                # them, then open the one matching our computed Saturday — that
                # is where the actual figures live.
                want = f"{saturday:%Y-%m-%d}"
                # no %-m: Windows strftime rejects it (cross-platform rule)
                alts = {f"{saturday:%m/%d/%Y}",
                        f"{saturday.month}/{saturday.day}/{saturday.year}"}
                date_els = []
                for el in page.query_selector_all("a, [ng-click], li, td"):
                    t = " ".join((el.inner_text() or "").split())
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}", t or ""):
                        date_els.append((t, el))
                rows.append(["  week-dates", label,
                             ", ".join(t for t, _ in date_els[:14])[:400]])
                # FEE REPORTS IS A FILE BROWSER: date → office → file. The office
                # names under a date are links to the week's file, so capture what
                # they point AT (href / ng-click / download attr) before fetching
                # anything. Nothing is downloaded here.
                def _dump_office_links(tag):
                    lst = page.query_selector("div.report-list")
                    if lst is None:
                        return
                    for el in lst.query_selector_all("a, [ng-click], li, span"):
                        t = " ".join((el.inner_text() or "").split())
                        if not t or len(t) > 60:
                            continue
                        rows.append(["  office-link", tag,
                                     f"{t} | tag={el.evaluate('e => e.tagName')} "
                                     f"href={(el.get_attribute('href') or '')[:120]} "
                                     f"ng-click={(el.get_attribute('ng-click') or '')[:80]} "
                                     f"download={el.get_attribute('download')!r} "
                                     f"cls={(el.get_attribute('class') or '')[:40]}"])

                hit = next((el for t, el in date_els if t == want or t in alts), None)
                if hit is not None:
                    hit.click()
                    page.wait_for_timeout(6000)
                    rows.append(["  opened-week", label, f"{want} — url {page.url}"])
                    _dump_office_links(f"{label} @ {want}")
                    _dump_tables(f"{label} @ {want}")
                elif date_els:
                    t0, el0 = date_els[0]
                    el0.click()
                    page.wait_for_timeout(6000)
                    rows.append(["  opened-week", label,
                                 f"{want} NOT in the list — opened {t0} to show the shape"])
                    _dump_tables(f"{label} @ {t0}")

                vis = []
                for s in page.query_selector_all("select"):
                    if s.bounding_box():
                        o = [(x.get_attribute("value"),
                              " ".join((x.inner_text() or "").split()))
                             for x in s.query_selector_all("option")]
                        vis.append(s)
                        rows.append(["  select(visible)", label,
                                     "; ".join(f"{t}={v}" for v, t in o)[:400]])
                for i, inp in enumerate(page.query_selector_all("input")):
                    if inp.bounding_box():
                        rows.append([f"  input{i}(visible)", label,
                                     f"type={inp.get_attribute('type')} "
                                     f"class={(inp.get_attribute('class') or '')[:50]} "
                                     f"value={inp.get_attribute('value')!r}"])
                for b in page.query_selector_all("button"):
                    if b.bounding_box():
                        rows.append(["  button(visible)", label,
                                     " ".join((b.inner_text() or "").split())[:60]])

                # drive the first office x first campaign for this report
                if len(vis) >= 2:
                    ov = next((o.get_attribute("value")
                               for o in vis[0].query_selector_all("option")
                               if o.get_attribute("value")), None)
                    cv = next((o.get_attribute("value")
                               for o in vis[1].query_selector_all("option")
                               if o.get_attribute("value")), None)
                    if ov and cv:
                        _set(vis[0], ov)
                        page.wait_for_timeout(800)
                        _set(vis[1], cv)
                        page.wait_for_timeout(800)
                        cal = next((i for i in page.query_selector_all("input[type=text]")
                                    if i.bounding_box()), None)
                        if cal:
                            cal.fill(f"{saturday:%m/%d/%Y}")
                            page.keyboard.press("Escape")
                        btn = next((b for b in page.query_selector_all("button")
                                    if b.bounding_box()
                                    and "load" in (b.inner_text() or "").lower()), None)
                        if btn:
                            btn.click()
                            page.wait_for_timeout(7000)
                        rows.append(["  LOADED", label, f"office={ov} campaign={cv} "
                                     f"date={saturday:%m/%d/%Y}"])
                _dump_tables(label)
            except Exception as e:  # noqa: BLE001
                rows.append(["  ERROR", label, f"{type(e).__name__}: {e}"[:300]])
    finally:
        if own:
            ctx.__exit__(None, None, None)

    if verbose:
        for r in rows:
            print(" | ".join(str(c)[:120] for c in r))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "discover_deep.tsv").write_text(
        "\n".join("\t".join(str(c) for c in r) for r in rows), encoding="utf-8")
    try:
        _dump_to_sheet(rows)
        print(f"\n✓ {len(rows)} row(s) → '{DUMP_TAB}' tab")
    except Exception as e:  # noqa: BLE001
        print(f"\n⚠ couldn't write '{DUMP_TAB}' ({e}) — TSV is on disk")
    return rows


def from_lucy4(saturday, results, verbose=True):
    """The Saturday's Commissions file Lucy 4 already pulled for the
    commission sheet (commission_sheet.credico_pull: it holds the office's
    password and checks Credico Wednesdays from 2pm, Thursday 9:00 again),
    saved here under the name a browser download would get, so `pull` reads it
    like any other office's. Raises when Lucy 4 has not handed THAT Saturday's
    file over -- a missing office must fail the run, never pass quietly."""
    import base64
    from automations.commission_sheet import credico_pull as CP
    want = f"{saturday:%Y-%m-%d}"
    env = CP.fetch(log=lambda m: print(m, flush=True))
    have = str((env or {}).get("saturday") or "")
    if not env or have != want or not env.get("xlsx"):
        raise RuntimeError(
            f"Lucy 4 hasn't handed over this office's {want} Commissions file "
            f"(it has {have or 'nothing'}). Lucy 4 pulls it Wednesdays from 2pm "
            f"and Thursday 9:00 (credico_pull) -- once it's there, "
            f"`lucy rerun credico_fetch` picks it up.")
    name = env.get("filename") or f"{want}~Alphalete Marketing~Commissions.xlsx"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", name)
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / f"{want}_{safe}"
    dest.write_bytes(base64.b64decode(env["xlsx"]))
    parts = name.split("~")
    results[parts[1] if len(parts) >= 3 else name] = "ok"
    if verbose:
        print(f"✓ {name}: {dest} ({dest.stat().st_size:,} bytes, from Lucy 4's "
              f"pull at {env.get('pulled') or '?'})", flush=True)
    return [dest]


def fetch_all(week_label, verbose=True):
    """Download the week from EVERY Credico login (session.ACCOUNTS) — Carlos's
    sees Abel and Jahvid, Nicolas Murrugarra's only his own office (Eve
    2026-10-22). Office files land in the same folder, so `pull` adds them up
    without knowing which login brought them; the same office seen from two
    logins lands on the same file name and is never counted twice.

    One manifest for the whole run. A login that can't be replayed is a MISS on
    that manifest and fails the run — that is somebody's DD not coming home —
    but only after the other logins have downloaded theirs."""
    from automations.credico.session import ACCOUNTS
    results, got, errors = {}, [], []
    saturday = credico_saturday(week_label)
    for key, acct in ACCOUNTS.items():
        if verbose:
            print(f"\n=== Credico: {acct['label']} ===", flush=True)
        if acct.get("from_lucy4"):
            try:
                got += from_lucy4(saturday, results, verbose=verbose)
            except Exception as e:  # noqa: BLE001
                results[f"({acct['label']})"] = "Lucy 4's file not there"
                errors.append(f"{acct['label']}: {e}")
                print(f"✗ {acct['label']}: {e}", flush=True)
            continue
        try:
            got += fetch_week(week_label, verbose=verbose, account=key,
                              results=results, manifest=False)
        except Exception as e:  # noqa: BLE001
            if acct.get("new_campaign") and "not listed on Credico" in str(e):
                # A login whose campaign just started has no Fee Reports yet
                # ("No files found" — Raf, 2026-11-19). That is "nothing
                # published", not a failure; it must not turn every Thursday red.
                print(f"· {acct['label']}: nothing published yet ({e})", flush=True)
                continue
            results[f"({acct['label']})"] = f"login failed ({type(e).__name__})"
            errors.append(f"{acct['label']}: {e}")
            print(f"✗ {acct['label']}: {e}", flush=True)
    _write_fetch_manifest(week_label, f"{saturday:%Y-%m-%d}", results)
    if errors:
        raise RuntimeError("\n\n".join(errors))
    return got


def fetch_week(week_label="7.19.26", page=None, verbose=True,
               account="carlos", results=None, manifest=True):
    """Download the Fee Report file(s) for a week. Megan approved 2026-07-24.

    Path (mapped in DD_SOURCES.md): Reports → Fee Reports → the Saturday → the
    office node, which is `ng-click=r.clickNode(displayFile)` — no href, so the
    file comes from a JS handler and has to be caught as a download event.

    Also records every network call the click makes: if Credico fetches the file
    from an API URL, hitting that directly beats driving the DOM every week.

    Read-only on Credico's side — downloading a report changes nothing there."""
    saturday = credico_saturday(week_label)
    OUT.mkdir(parents=True, exist_ok=True)
    rows = [["WHAT", "DETAIL", "VALUE"]]
    got = []
    # office node text -> "ok" | why it did not land; fetch_all shares one
    # across every login so the manifest covers the whole run
    results = {} if results is None else results
    own = page is None
    ctx = credico_session(headless=True, account=account) if own else None
    page = ctx.__enter__() if own else page
    try:
        calls = []
        page.on("request", lambda r: calls.append((r.method, r.url))
                if any(k in r.url.lower() for k in
                       ("file", "report", "download", "fee", "api")) else None)

        want = f"{saturday:%Y-%m-%d}"

        def _open_week():
            """Reports → Fee Reports → the target Saturday, from a clean load."""
            page.goto(REPORTS_URL, wait_until="domcontentloaded")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_timeout(5000)
            link = next((el for el in page.query_selector_all(
                "[ng-click='r.getReport(report)']")
                if "fee" in (el.inner_text() or "").lower()), None)
            if link is None:
                raise RuntimeError("no 'Fee Reports' link on the Reports list")
            link.click()
            page.wait_for_timeout(4500)
            el = next((e for e in page.query_selector_all("a, [ng-click], li, td, div")
                       if " ".join((e.inner_text() or "").split()) == want), None)
            if el is None:
                avail = sorted({" ".join((e.inner_text() or "").split())
                                for e in page.query_selector_all("a, [ng-click], li, td, div")
                                if re.fullmatch(r"\d{4}-\d{2}-\d{2}",
                                                " ".join((e.inner_text() or "").split()))},
                               reverse=True)[:8]
                raise RuntimeError(f"week {want} not listed on Credico. "
                                   f"Available: {', '.join(avail) or 'none'}")
            el.click()
            page.wait_for_timeout(4500)

        _open_week()
        date_el = next((el for el in page.query_selector_all("a, [ng-click], li, td, div")
                        if " ".join((el.inner_text() or "").split()) == want), None)
        if date_el is None:
            avail = sorted({" ".join((el.inner_text() or "").split())
                            for el in page.query_selector_all("a, [ng-click], li, td, div")
                            if re.fullmatch(r"\d{4}-\d{2}-\d{2}",
                                            " ".join((el.inner_text() or "").split()))},
                           reverse=True)[:8]
            raise RuntimeError(f"week {want} not listed on Credico. Available: "
                               f"{', '.join(avail) or 'none'}")
        date_el.click()
        page.wait_for_timeout(4500)
        rows.append(["week", want, "opened"])

        lst = page.query_selector("div.report-list")
        nodes = [el for el in (lst.query_selector_all(".col-item") if lst else [])
                 if " ".join((el.inner_text() or "").split())]
        rows.append(["offices", want, ", ".join(
            " ".join((n.inner_text() or "").split()) for n in nodes)])

        def _items():
            """Current nodes, re-queried — clicking re-renders and stales handles."""
            lst = page.query_selector("div.report-list")
            return [(el, " ".join((el.inner_text() or "").split()))
                    for el in (lst.query_selector_all(".col-item") if lst else [])
                    if " ".join((el.inner_text() or "").split())]

        for i in range(len(nodes)):
            items = _items()
            if i >= len(items):
                break
            node, name = items[i]
            office = name
            # THREE LEVELS: week → office → file. Clicking the office reveals a
            # single file node named `<date>~<office>~Commissions.xlsx`; the
            # download only fires on THAT. Drill to the first node whose name has
            # a file extension before waiting for the download.
            # Raf's login (12/03) shows one folder MORE — the week again, then
            # the office, then the file — so keep drilling (up to 3 folders)
            # until a file node shows up instead of stopping one level short.
            if not re.search(r"\.\w{2,5}$", name):
                leaf = None
                for _depth in range(3):
                    node.click()
                    page.wait_for_timeout(3500)
                    now = _items()
                    leaf = next(((el, t) for el, t in now
                                 if re.search(r"\.\w{2,5}$", t)), None)
                    if leaf is not None or not now:
                        break
                    node, folder = now[0]
                    if office == want:
                        office = folder    # name the office, not the date
                if leaf is None:
                    rows.append(["NO FILE NODE", name,
                                 "; ".join(t for _, t in _items())[:300] or "(empty)"])
                    results[office] = "no file node under the office"
                    page.go_back()
                    page.wait_for_timeout(2500)
                    continue
                node, name = leaf
                rows.append(["file-node", name, "drilled office → file"])
            try:
                with page.expect_download(timeout=45000) as dl:
                    node.click()
                d = dl.value
                safe = re.sub(r"[^A-Za-z0-9._-]+", "-", d.suggested_filename or name)
                dest = OUT / f"{want}_{safe}"
                d.save_as(str(dest))
                size = dest.stat().st_size
                got.append(dest)
                results[office] = "ok"
                rows.append(["DOWNLOADED", name,
                             f"{dest.name} · {size:,} bytes · suffix {dest.suffix or '(none)'}"])
                if verbose:
                    print(f"✓ {name}: {dest} ({size:,} bytes)", flush=True)
            except Exception as e:  # noqa: BLE001
                # No download — the click probably drilled one level deeper.
                body = " ".join((page.inner_text("body") or "").split())
                rows.append(["NO DOWNLOAD", name, f"{type(e).__name__}: {str(e)[:120]}"])
                results[office] = f"no download ({type(e).__name__})"
                rows.append(["  after-click", name, body[-500:]])
                lst2 = page.query_selector("div.report-list")
                if lst2:
                    for el in lst2.query_selector_all(".col-item, a, li")[:12]:
                        t = " ".join((el.inner_text() or "").split())
                        if t:
                            rows.append(["  child-node", name,
                                         f"{t[:60]} ng-click="
                                         f"{(el.get_attribute('ng-click') or '')[:60]} "
                                         f"href={(el.get_attribute('href') or '')[:90]}"])
            # Re-navigate from scratch for the next office. go_back() is
            # unreliable here: a download does not push a history entry, so the
            # number of steps to unwind differs between the download and
            # drilled-but-no-download cases — which is why only the FIRST office
            # ever came back.
            if i + 1 < len(nodes):
                _open_week()

        for m, u in calls[:14]:
            rows.append(["network", m, u[:220]])
    finally:
        if own:
            ctx.__exit__(None, None, None)

    for f in got:
        rows.append(["preview", f.name, _preview(f)[:450]])
    if verbose:
        for r in rows:
            print(" | ".join(str(c)[:120] for c in r))
    try:
        _dump_to_sheet(rows)
        print(f"\n✓ {len(rows)} row(s) → '{DUMP_TAB}' tab; {len(got)} file(s) in {OUT}")
    except Exception as e:  # noqa: BLE001
        print(f"\n⚠ couldn't write '{DUMP_TAB}' ({e})")
    if manifest:
        _write_fetch_manifest(week_label, f"{saturday:%Y-%m-%d}", results)
    return got


def _fetch_manifest_units(saturday_label, results):
    """Split a fetch's office nodes into (downloaded, missed, human note).

    `results` is {office node text: "ok" | why it did not land}, built while the
    download loop walks the week folder.

    AN EMPTY WEEK IS A MISS, not a clean run with no work. Credico's folder for
    the week exists before the files do, so "the page listed no office" is the
    shape of "nothing to hand to dd_populate" — and the whole point of this
    manifest is that a run which brought home nothing must not read as delivered.

    A week that lists ONE office and downloads it IS a clean run: Credico
    publishes each office when it is ready (DD_SOURCES.md), so a single-office
    week is normal and must not go red every Thursday. The note names who came
    and who has not been published yet, which is the part a person needs.
    """
    got = sorted(o for o, r in results.items() if r == "ok")
    missed = sorted(o for o, r in results.items() if r != "ok")
    if not results:
        return [], [f"no office file published for {saturday_label}"], (
            f"Credico listed no office at all for {saturday_label}")
    owners = {COMPANY_TO_OWNER.get(_ckey(o)) for o in got}
    absent = sorted(set(COMPANY_TO_OWNER.values()) - owners)
    note = f"{len(got)}/{len(results)} office file(s) for {saturday_label}"
    if got:
        note += ": " + ", ".join(got)
    if absent and not missed:
        # Not a failure — Credico simply has not published them yet. Saying it
        # here is what keeps a short week visible: the fold reports `ok` on one
        # office and fills the other owner from Tableau alone.
        note += f" — not published yet: {', '.join(absent)}"
    return got, missed, note


def _write_fetch_manifest(week_label, saturday_label, results):
    """File this fetch's outcome where the orchestrator already looks.

    WHY (2026-09-10): credico_fetch's `verify` said `not_configured`, so a clean
    exit proved nothing to `delivery_check` and the incident thread stayed open
    after the very run that fixed it ("ran clean, but nothing can confirm it
    DELIVERED"). The download is observable, so it gets observed rather than
    declared `close_on: exit_zero`.

    Never raises: a manifest that cannot be written must not lose the files that
    were already downloaded."""
    try:
        from automations.shared import run_manifest
        succeeded, failed, note = _fetch_manifest_units(saturday_label, results)
        run_manifest.write_manifest(
            FETCH_REPORT_ID, failed=failed, succeeded=succeeded, kind="office",
            retry_args=["--fetch", "--week", week_label], note=note)
        print(f"-> manifest: {note}", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"⚠ couldn't write the run manifest ({e})", flush=True)


SCREENS = ("office-dashboard", "agent-management", "sales-management", "resource-center", "reporting-center")


def discover_screens(account="murrugarra", screens=SCREENS, verbose=True):
    """Walk ARC's top menu under one saved login and dump what each screen
    offers -- links, buttons, selects, table headers, and whether any cell
    text looks like a phone number (counted, never written). READ-ONLY: no
    Load, no download, no click on anything that is not a nav link.

    Carlos 2026-11-15: "there's got to be somewhere where we can see the
    customer's phone number before it hits the ARC file" -- the pay files
    are two weeks behind, so this looks at the live screens (Reporting
    Center, Agent Management ...) under Nico's own login, which is the only
    one that sees his Verizon campaign."""
    import re
    rows = [["WHAT", "SCREEN", "VALUE"], ["account", account, "ARC top-menu walk, read-only"]]
    phone = re.compile(r"\b\(?\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}\b")

    def grab(pg, tag):
        try:
            body = pg.inner_text("body")
        except Exception:  # noqa: BLE001
            body = ""
        rows.append(["url", tag, (pg.url or "")[:160]])
        rows.append(["body-head", tag, " ".join(body.split())[:400]])
        n_phone = len(phone.findall(body))
        rows.append(["phone-like-values", tag, str(n_phone)])
        for what, sel in (("link", "a"), ("button", "button"), ("select", "select"), ("input", "input"), ("tab", "[role=tab], .nav-tabs li")):
            for el in pg.query_selector_all(sel)[:60]:
                try:
                    txt = " ".join((el.inner_text() or "").split())[:80] or el.get_attribute("placeholder") or el.get_attribute("name") or el.get_attribute("type") or ""
                    if txt:
                        rows.append([what, tag, txt + " ~ " + (el.get_attribute("href") or el.get_attribute("ng-click") or el.get_attribute("class") or "")[:80]])
                except Exception:  # noqa: BLE001
                    continue
        for t in pg.query_selector_all("table")[:6]:
            hdr = [" ".join((h.inner_text() or "").split()) for h in t.query_selector_all("th")[:20]]
            if hdr:
                rows.append(["table-headers", tag, " | ".join(hdr)[:300]])
                cells = " ".join((t.inner_text() or "").split())
                rows.append(["table-phone-like-values", tag, str(len(phone.findall(cells)))])

    with credico_session(headless=True, account=account) as page:
        for slug in screens:
            try:
                page.goto(f"{BASE}/#/dashboard/{slug}", wait_until="domcontentloaded")
                page.wait_for_timeout(6000)
                grab(page, slug)
                for fr in page.frames[1:4]:
                    try:
                        grab(fr, f"{slug} frame:{(fr.url or '')[:40]}")
                    except Exception:  # noqa: BLE001
                        continue
            except Exception as e:  # noqa: BLE001
                rows.append(["error", slug, f"{type(e).__name__}: {str(e)[:160]}"])
    if verbose:
        for r in rows:
            print("  ".join(str(c)[:70].ljust(24) for c in r))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"discover_screens_{account}.tsv").write_text(
        "\n".join("\t".join(str(c) for c in r) for r in rows), encoding="utf-8")
    try:
        _dump_to_sheet(rows)
        print(f"\n✓ {len(rows)} row(s) → '{DUMP_TAB}' tab")
    except Exception as e:  # noqa: BLE001
        print(f"\n⚠ couldn't write the '{DUMP_TAB}' tab ({e})")
    return rows


REPORT_CENTER_URL = f"{BASE}/#/dashboard/reporting-center"
REPORT_PROBE_DEFAULT = ("Verizon Wireless Apps by Signed Date", "App History", "Submission Status Report",
                        "Application Status by Pay Period", "Verizon Auto Bill Pay by Week")


def discover_report(account="murrugarra", names=REPORT_PROBE_DEFAULT, days=14, verbose=True):
    """Open Reporting Center reports under one saved login, run each for the
    last `days` days and dump the grid's COLUMN NAMES plus a count of
    phone-like cells -- never a value. READ-ONLY: viewing a report is a read;
    nothing is exported or downloaded, nothing outside the report's own
    date inputs and its run button is clicked.

    Carlos 2026-11-15: the phone-number source before the pay file. The
    screen walk (--screens) found these reports under Nico's login; the
    Sales Verification masks the line and the Commissions file is two weeks
    behind."""
    import datetime as _dt
    import re
    rows = [["WHAT", "REPORT", "VALUE"], ["account", account, "Reporting Center probe, read-only, last %d days" % days]]
    phone = re.compile(r"\b\(?\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}\b")
    end = _dt.date.today()
    start = end - _dt.timedelta(days=days)

    def dump(pg, tag):
        body = " ".join((pg.inner_text("body") or "").split())
        rows.append(["phone-like-values", tag, str(len(phone.findall(body)))])
        for what, sel in (("button", "button"), ("select", "select"), ("input", "input"), ("link", "a")):
            for el in pg.query_selector_all(sel)[:40]:
                try:
                    txt = (" ".join((el.inner_text() or "").split())[:60] or el.get_attribute("placeholder")
                           or el.get_attribute("name") or el.get_attribute("type") or "")
                    if txt and what != "link" or (what == "link" and any(k in txt.lower() for k in ("export", "download", "csv", "excel"))):
                        rows.append([what, tag, txt + " ~ " + (el.get_attribute("ng-click") or el.get_attribute("class") or "")[:70]])
                except Exception:  # noqa: BLE001
                    continue
        for t in pg.query_selector_all("table")[:6]:
            hdr = [" ".join((h.inner_text() or "").split()) for h in t.query_selector_all("th")[:40]]
            if hdr:
                cells = " ".join((t.inner_text() or "").split())
                n_rows = len(t.query_selector_all("tr"))
                rows.append(["table-headers", tag, " | ".join(hdr)[:600]])
                rows.append(["table-size", tag, "%d row(s), %d phone-like cell(s)" % (n_rows, len(phone.findall(cells)))])
        # AngularJS grids are often divs: any header-ish row text
        for sel in (".ui-grid-header-cell", "[role=columnheader]", "thead td", ".k-grid-header th"):
            hs = [" ".join((h.inner_text() or "").split()) for h in pg.query_selector_all(sel)[:40]]
            hs = [h for h in hs if h]
            if hs:
                rows.append(["grid-headers", tag, " | ".join(hs)[:600]])
                break

    with credico_session(headless=True, account=account) as page:
        for name in names:
            tag = name
            try:
                page.goto(REPORT_CENTER_URL, wait_until="domcontentloaded")
                page.wait_for_timeout(5000)
                link = page.get_by_text(name, exact=True).first
                link.click()
                page.wait_for_timeout(5000)
                rows.append(["opened", tag, page.url[:160]])
                dump(page, tag + " (controls)")
                # office + campaign first (the grid is empty without them, 11/15)
                for sel in page.query_selector_all("select"):
                    try:
                        opts = [o.inner_text().strip() for o in sel.query_selector_all("option")]
                        pick = next((o for o in opts if "High Value" in o), None) or next((o for o in opts if o == "Verizon Wireless"), None)
                        if pick:
                            sel.select_option(label=pick)
                            sel.dispatch_event("change")
                            rows.append(["selected", tag, pick])
                    except Exception:  # noqa: BLE001
                        continue
                # date inputs: the inline text boxes (class d-inline-block) are the
                # start / end dates on these reports (11/15: no 'calendar' class)
                dates = [el for el in page.query_selector_all("input")
                         if (el.get_attribute("type") or "text") == "text"
                         and ("calendar" in (el.get_attribute("class") or "") or "d-inline-block" in (el.get_attribute("class") or "")
                              or "date" in ((el.get_attribute("placeholder") or "") + (el.get_attribute("name") or "")).lower())]
                vals = [start.strftime("%m/%d/%Y"), end.strftime("%m/%d/%Y")]
                for el, v in zip(dates[:2], vals):
                    try:
                        el.click()
                        el.fill(v)
                        el.press("Tab")
                        el.dispatch_event("change")
                    except Exception:  # noqa: BLE001
                        pass
                rows.append(["date-inputs", tag, "%d filled (%s..%s)" % (min(len(dates), 2), vals[0], vals[1])])
                ran = False
                for label in ("Load", "Run", "Search", "Submit", "Go", "View", "Generate"):
                    btn = page.get_by_role("button", name=re.compile(r"^\s*%s\b" % label, re.I))
                    if btn.count():
                        btn.first.click()
                        ran = True
                        rows.append(["clicked", tag, label])
                        break
                page.wait_for_timeout(12000 if ran else 2000)
                dump(page, tag + " (after run)" if ran else tag + " (no run button)")
            except Exception as e:  # noqa: BLE001
                rows.append(["error", tag, f"{type(e).__name__}: {str(e)[:200]}"])
    if verbose:
        for r in rows:
            print("  ".join(str(c)[:80].ljust(26) for c in r))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"discover_report_{account}.tsv").write_text(
        "\n".join("\t".join(str(c) for c in r) for r in rows), encoding="utf-8")
    try:
        _dump_to_sheet(rows)
        print(f"\n✓ {len(rows)} row(s) → '{DUMP_TAB}' tab")
    except Exception as e:  # noqa: BLE001
        print(f"\n⚠ couldn't write the '{DUMP_TAB}' tab ({e})")
    return rows


def inspect(verbose=True):
    """Dump EVERY sheet of the downloaded file(s) — the summary sheet is a
    per-campaign pivot, so the per-person rows (if any) are on another tab.
    Local only: reads output/credico/*.xlsx, never touches Credico."""
    import openpyxl
    rows = [["FILE", "SHEET/CELL", "VALUE"]]
    files = sorted(OUT.glob("*.xlsx"))
    if not files:
        rows.append(["(none)", "", f"no .xlsx in {OUT} — run --fetch first"])
    for f in files:
        wb = openpyxl.load_workbook(f, data_only=True)
        rows.append([f.name, "SHEETS", ", ".join(wb.sheetnames)])
        for sn in wb.sheetnames:
            ws = wb[sn]
            rows.append([f.name, f"{sn} dims", f"{ws.max_row} rows x {ws.max_column} cols"])
            for i, row in enumerate(ws.iter_rows(min_row=1, max_row=min(ws.max_row, 40),
                                                 values_only=True), 1):
                cells = ["" if c is None else str(c) for c in row[:14]]
                if any(c.strip() for c in cells):
                    rows.append([f.name, f"{sn} r{i}", " | ".join(cells)[:420]])
    if verbose:
        for r in rows:
            print(" | ".join(str(c)[:150] for c in r))
    try:
        _dump_to_sheet(rows)
        print(f"\n✓ {len(rows)} row(s) → '{DUMP_TAB}' tab")
    except Exception as e:  # noqa: BLE001
        print(f"\n⚠ couldn't write '{DUMP_TAB}' ({e})")
    return rows


FULL_SHEETS = ("CommissionDetail", "StatusChanges", "DetailAndStatus")


def inspect_full(needle="High-Value", sheets=FULL_SHEETS, max_cols=40, verbose=True):
    """EVERY row of the per-line sheets of the downloaded file(s) whose name
    carries `needle` -> the '_credico_discover' tab. `inspect` stops at 40 rows
    a sheet, which is a peek; this is the whole CommissionDetail (one row per
    paid line: AgentName, TransAmt, CommissionItem, SaleWeek) and StatusChanges
    (chargebacks), so a rep-by-rep check of a board against Credico's statement
    can be done from any machine. Carlos 2026-11-15: "can you confirm this
    information is accurate?" on Nico's Activation Revenue Overview. Local
    only: reads output/credico/*.xlsx, never touches Credico. Customer names
    are not on these two sheets (they sit on BonusApps, which this skips)."""
    import openpyxl
    rows = [["FILE", "SHEET/CELL", "VALUE"]]
    files = sorted(f for f in OUT.glob("*.xlsx") if needle.lower() in f.name.lower())
    if not files:
        rows.append(["(none)", "", f"no *{needle}*.xlsx in {OUT} — run --fetch first"])
    for f in files:
        wb = openpyxl.load_workbook(f, data_only=True, read_only=True)
        rows.append([f.name, "SHEETS", ", ".join(wb.sheetnames)])
        for sn in sheets:
            if sn not in wb.sheetnames:
                continue
            ws = wb[sn]
            n = 0
            for i, row in enumerate(ws.iter_rows(values_only=True), 1):
                cells = ["" if c is None else str(c) for c in row[:max_cols]]
                if any(c.strip() for c in cells):
                    rows.append([f.name, f"{sn} r{i}", " | ".join(cells)[:2000]])
                    n += 1
            rows.append([f.name, f"{sn} rows", str(n)])
    if verbose:
        print(f"-> {len(files)} file(s) matching {needle!r}, {len(rows) - 1} row(s)")
    try:
        _dump_to_sheet(rows)
        if verbose:
            print(f"\n✓ {len(rows)} row(s) → '{DUMP_TAB}' tab")
    except Exception as e:  # noqa: BLE001
        print(f"\n⚠ couldn't write '{DUMP_TAB}' ({e})")
    return rows


def reconcile(week_label="7.19.26", verbose=True):
    """Match the parsed Credico totals against the VA's tab — the answer key.

    Megan 2026-07-24: "you should be matching the VA tab." The `Org DDs Ongoing
    Report` figures already reflect however she folds Credico in, so the tab
    settles what guesswork cannot: whether an owner's Credico DD is the WHOLE
    OFFICE or only their own agent rows. Prints per-office totals, the owner's
    tab cell, and the gap. Local only — reads output/credico/ and the Sheet."""
    from automations.override_bulletin import dd_data as D
    from automations.override_bulletin import fill as F
    saturday = credico_saturday(week_label)
    aliases = F.load_alias_map()
    files = sorted(OUT.glob(f"{saturday:%Y-%m-%d}_*.xlsx"))
    rows = [["OFFICE", "WHAT", "VALUE"]]
    if not files:
        rows.append(["(none)", "", f"no workbook for {saturday:%Y-%m-%d} — run credico_fetch"])

    # credico=False: this function IS the comparison against the raw tab, so the
    # tab must be read exactly as the VA left it — a fold-in here would compare
    # Credico against a figure that already had Credico added to it.
    d = D.load(aliases=aliases, credico=False)
    tab = {r["key"]: r for r in d["icds"]}
    for f in files:
        office, entries, total = parse_workbook(f, verbose=False)
        owner = COMPANY_TO_OWNER.get(_ckey(office))
        rows.append([office, "credico office total", f"${total:,.2f}"])
        rows.append([office, "maps to owner", owner or "(UNMAPPED — add to COMPANY_TO_OWNER)"])
        per = {}
        for e in entries:
            per[e["name"]] = round(per.get(e["name"], 0) + e["amount"], 2)
        for n, v in sorted(per.items(), key=lambda kv: -kv[1])[:12]:
            rows.append([office, f"  agent {n}", f"${v:,.2f}"])
        if owner:
            row = tab.get(D._key(owner, aliases))
            if row is None:
                rows.append([office, "VA tab", f"{owner} has NO row on the DD tab"])
            else:
                wk = row["weeks"][0]
                own_rows = per.get(owner, 0.0)
                rows.append([office, f"VA tab {row['name']} {d['weeks'][0]}", f"${wk:,.2f}"])
                rows.append([office, "  tab − credico office", f"${wk - total:,.2f}"])
                rows.append([office, "  owner's OWN agent rows", f"${own_rows:,.2f}"])
                rows.append([office, "  tab − owner's own rows", f"${wk - own_rows:,.2f}"])
                rows.append([office, "  VERDICT",
                             "tab == office total (whole office)" if abs(wk - total) < 0.5
                             else ("tab == owner's own rows" if abs(wk - own_rows) < 0.5
                                   else "neither matches — Credico is ADDED to a Tableau "
                                        "figure, so the gap is the Tableau part")])
    if verbose:
        for r in rows:
            print(" | ".join(str(c)[:80] for c in r))
    try:
        _dump_to_sheet(rows)
        print(f"\n✓ {len(rows)} row(s) → '{DUMP_TAB}' tab")
    except Exception as e:  # noqa: BLE001
        print(f"\n⚠ couldn't write '{DUMP_TAB}' ({e})")
    return rows


def _ckey(s):
    return re.sub(r"[^a-z0-9 ]+", "", (s or "").lower()).strip()


def _preview(path):
    """First rows of a downloaded file, whatever it turns out to be."""
    suf = path.suffix.lower()
    try:
        if suf in (".csv", ".txt", ".tsv"):
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                return " ⏎ ".join(fh.readline().strip() for _ in range(8))
        if suf in (".xlsx", ".xlsm"):
            import openpyxl
            ws = openpyxl.load_workbook(path, data_only=True).active
            out = []
            for row in ws.iter_rows(min_row=1, max_row=8, values_only=True):
                out.append(" | ".join("" if c is None else str(c) for c in row[:12]))
            return f"[{ws.title} {ws.max_row}x{ws.max_column}] " + " ⏎ ".join(out)
        head = path.open("rb").read(8)
        return f"binary, first bytes {head!r} — needs a different parser"
    except Exception as e:  # noqa: BLE001
        return f"preview failed: {type(e).__name__}: {e}"


def _dump_to_sheet(rows):
    """Mirror discovery into a throwaway tab so it is readable from any machine."""
    from automations.recruiting_report import fill as _fill
    sh = _fill._client().open_by_key(WORKBOOK_ID)
    try:
        ws = sh.worksheet(DUMP_TAB)
        ws.clear()
    except Exception:  # noqa: BLE001
        ws = sh.add_worksheet(title=DUMP_TAB, rows=max(200, len(rows) + 20), cols=4)
    if len(rows) > ws.row_count:
        ws.add_rows(len(rows) - ws.row_count + 10)
    ws.update(values=[[str(c) for c in r] for r in rows],
              range_name=f"A1:C{len(rows)}", value_input_option="RAW")


def office_totals(saturday, verbose=True):
    """Per-OFFICE Credico figures for a report Saturday, one per downloaded file.

    Each entry is {'office','owner','total','agents','notes'}. `total` is the
    workbook's own net of `TransAmt` — that is the figure the VA tab was
    reconciled against (Abyl $6,058.00), so it is the number that gets added and
    nothing in it is re-derived. Row hygiene still runs, but only to PRODUCE THE
    NOTES: merges and +/- cancellations are net-neutral, so they cannot move the
    office total, and running them means a human still sees what the file did.
    """
    out = []
    for f in sorted(OUT.glob(f"{saturday:%Y-%m-%d}_*.xlsx")):
        office, entries, total = parse_workbook(f, verbose=verbose)
        clean, report = normalize([{"name": e["name"], "amount": e["amount"]}
                                   for e in entries])
        owner = COMPANY_TO_OWNER.get(_ckey(office))
        notes = [f"{office}: {n}" for n in summarize(clean, report)]
        if owner is None:
            # An unmapped office is somebody's money going missing — say so
            # rather than quietly returning a short total.
            notes.append(f"⚠ '{office}' (${total:,.2f}) has no owner in "
                         f"COMPANY_TO_OWNER — NOT added to anyone's week")
        out.append({"office": office, "owner": owner, "total": total,
                    "file": f.name, "notes": notes,
                    "agents": {g["name"]: g["amount"] for g in clean}})
    return out


def pull(week_label, page=None, aliases=None, verbose=True):
    """{owner name: credico_dd} for a sheet week, plus the lines a human must see.

    AN OWNER'S CREDICO DD IS THE WHOLE OFFICE, not their own agent rows. Settled
    against the VA tab (DD_SOURCES.md): Abel's own agent rows come to $484 against
    a tab figure of $6,578, while his office comes to $6,058 — the office total is
    what the tab was built from. So the office total is what is returned, and the
    per-agent split rides along in `offices` for a human to look at, never as the
    amount that gets added.

    Returns (owners, notes, offices), keyed by owner NAME as the DD tab spells it
    — the caller resolves it through ICD Aliases with its own key function, so a
    key built here can never drift from the one the tab is indexed by.

    Raises rather than returning an empty dict — a silent {} would zero every
    Credico owner's week and look like a real result.
    """
    saturday = credico_saturday(week_label)
    if verbose:
        print(f"-> credico: week {week_label} → report date {saturday:%Y-%m-%d} "
              f"(one week forward — the FOLLOWING Saturday)", flush=True)
    offices = office_totals(saturday, verbose=verbose)
    if not offices:
        raise RuntimeError(
            f"no Credico workbook for {saturday:%Y-%m-%d} in {OUT}. Not treating "
            f"that as $0 — fetch it first, ON LUCY 1:\n    lucy rerun credico_fetch")
    owners, notes = {}, []
    for o in offices:
        notes.extend(o["notes"])
        if not o["owner"]:
            continue
        owners[o["owner"]] = round(owners.get(o["owner"], 0.0) + o["total"], 2)
    if not owners:
        raise RuntimeError(
            f"{len(offices)} Credico office file(s) for {saturday:%Y-%m-%d} but "
            f"none maps to an owner: "
            f"{', '.join(o['office'] or o['file'] for o in offices)}. Add the "
            f"office to COMPANY_TO_OWNER in override_bulletin/dd_rows.py.")
    if verbose:
        print(f"-> credico: {len(offices)} office(s) → {len(owners)} owner(s), "
              f"${sum(owners.values()):,.2f}")
        for n in notes:
            print(f"   · {n}")
    return owners, notes, offices


def parse_workbook(path, verbose=True):
    """Per-agent Credico amounts out of one downloaded Commissions workbook.

    Reads the `CommissionDetail` sheet — the `CommissionSummary` tab is pivoted
    by CAMPAIGN and has no names. Columns are found BY HEADER LABEL (CLAUDE.md:
    never hardcode a column index; Credico can add one at any time).

    Returns (office_name, [{'name','amount'}], total). Names arrive
    "Last, First" and are flipped so ICD Aliases can resolve them.
    """
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    if "CommissionDetail" not in wb.sheetnames:
        raise RuntimeError(f"{path.name}: no 'CommissionDetail' sheet — "
                           f"has {', '.join(wb.sheetnames)}")
    ws = wb["CommissionDetail"]
    hdr_row = hdr = None
    for i, row in enumerate(ws.iter_rows(min_row=1, max_row=6, values_only=True), 1):
        labels = [str(c).strip().lower() if c is not None else "" for c in row]
        if "agentname" in labels and "transamt" in labels:
            hdr_row, hdr = i, labels
            break
    if hdr is None:
        raise RuntimeError(f"{path.name}: no header row with AgentName + TransAmt")
    col = {name: hdr.index(name) for name in
           ("agentname", "transamt", "officename", "commissionweek")
           if name in hdr}

    office, entries, total = "", [], 0.0
    for row in ws.iter_rows(min_row=hdr_row + 1, values_only=True):
        def g(key):
            i = col.get(key)
            return row[i] if i is not None and i < len(row) else None
        raw = g("agentname")
        amt = g("transamt")
        if raw is None and amt is None:
            continue
        office = office or str(g("officename") or "").strip()
        name = str(raw or "").strip()
        if "," in name:                       # "Draper, Abel" -> "Abel Draper"
            last, first = name.split(",", 1)
            name = f"{first.strip()} {last.strip()}".strip()
        try:
            v = float(amt)
        except (TypeError, ValueError):
            v = 0.0
        entries.append({"name": name, "amount": v})
        total += v
    if verbose:
        print(f"-> {path.name}: {len(entries)} detail row(s), office {office!r}, "
              f"total ${total:,.2f}", flush=True)
    return office, entries, round(total, 2)


def current_week():
    """The newest week label on the DD tab, e.g. '7.19.26'.

    Every --week default used to be a hard-coded '7.19.26', which is fine the
    week it is written and fetches a stale file every week after. The sheet's
    own header row says which week is current, so ask it."""
    from automations.override_bulletin import dd_data as D
    from automations.recruiting_report import fill as _fill
    ws = _fill._client().open_by_key(WORKBOOK_ID).worksheet(D.DD_TAB)
    for h in ws.row_values(1):
        if D._WEEK_RE.match((h or "").strip()):
            return h.strip()
    raise RuntimeError(f"no week column on {D.DD_TAB!r} — cannot pick a week")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Credico DD pull (Lucy 1)")
    ap.add_argument("--discover", action="store_true",
                    help="dump the Reports screen structure (read-only)")
    ap.add_argument("--deep", action="store_true",
                    help="drive office/campaign/date + Load and dump the grid "
                         "(read-only)")
    ap.add_argument("--fetch", action="store_true",
                    help="download the Fee Report file(s) for --week")
    ap.add_argument("--reconcile", action="store_true",
                    help="match parsed Credico totals against the VA's DD tab")
    ap.add_argument("--inspect", action="store_true",
                    help="dump every sheet of the downloaded file(s) (local only)")
    ap.add_argument("--inspect-full", metavar="NEEDLE", nargs="?", const="High-Value",
                    help="EVERY CommissionDetail + StatusChanges row of the file(s) whose "
                         "name carries NEEDLE (default High-Value) -> the dump tab (local only)")
    ap.add_argument("--week", help="sheet week label, e.g. 7.19.26")
    ap.add_argument("--screens", action="store_true",
                    help="walk ARC's top menu under --account and dump each screen (read-only)")
    ap.add_argument("--account", default="murrugarra", help="saved Credico login for --screens / --report")
    ap.add_argument("--report", nargs="*", metavar="NAME",
                    help="Reporting Center report(s) to open, run for the last 14 days and dump the columns of (read-only)")
    a = ap.parse_args(argv)
    if a.report is not None:
        discover_report(a.account, tuple(a.report) or REPORT_PROBE_DEFAULT)
        return 0
    if a.screens:               # before --discover: `lucy rerun credico_discover --screens` carries both
        discover_screens(a.account)
        return 0
    if a.reconcile:
        reconcile(a.week or current_week())
        return 0
    if a.inspect_full:          # before --inspect: `lucy rerun credico_inspect --inspect-full` carries both
        inspect_full(a.inspect_full)
        return 0
    if a.inspect:
        inspect()
        return 0
    if a.fetch:
        try:
            fetch_all(a.week or current_week())
        except RuntimeError as e:
            print(f"✗ {e}")
            return 1
        return 0
    if a.deep:
        discover_deep(a.week or current_week())
        return 0
    if a.discover:
        discover()
        return 0
    if a.week:
        try:
            owners, _notes, offices = pull(a.week)
        except RuntimeError as e:
            print(f"✗ {e}")
            return 1
        for o in offices:
            print(f"  {o['office'][:34]:36} ${o['total']:>12,.2f}  → "
                  f"{o['owner'] or '(UNMAPPED)'}")
        print()
        for k, v in sorted(owners.items(), key=lambda kv: -kv[1]):
            print(f"  {k:28} ${v:>12,.2f}")
        return 0
    print(f"credico report date for 7.19.26 = {credico_saturday('7.19.26'):%Y-%m-%d}")
    print("pass --discover (on Lucy 1) or --week 7.19.26")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
