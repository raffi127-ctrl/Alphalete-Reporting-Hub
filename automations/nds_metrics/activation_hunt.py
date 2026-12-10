"""READ-ONLY: is AT&T's activation date still anywhere on the NDS Tableau pages?

Carlos 2026-12-10, about the order log's activation dates that stop at 12/2:
"If you know that the order log was switched, don't you just need to rebuild it
so that it matches with the new changes? ... make sure you read through the
email and the order log, and make sure that you can't find the activation date."

  lucy rerun nds_metrics_probe --activation-hunt              (Lucy 2)
  ... --pages ORDERLOG,ActivationOpportunityReport            only these pages
  ... --no-page                                               skip opening the ORDER LOG itself

  1. Every page of the NDS-SN workbook: the columns of its .csv, and for each
     column that holds dates the newest one and how many fall after AT&T's last
     posted day.
  2. The ORDER LOG's 'Search Date Range' choices, and what comes back when the
     window since 12/3 is put on each one.
  3. The ORDER LOG page itself: its dropdowns, the sheets behind it, and the
     fields 'View Data' offers (the summary, and the full data when SCI allows it).

Column names, option names and counts only, never a customer's value. Nothing is
written to a board and nothing is posted.
Python 3.9-safe (Lucy runtime).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from typing import Dict, List, Optional, Sequence, Tuple
from urllib.parse import quote

from automations.nds_metrics.run import _parse_date

WORKBOOK = "NDS-SNRES-ATT-OOFWorkbook"
BASE = "https://us-east-1.online.tableau.com/t/sci/views/%s" % WORKBOOK
PAGE = "https://us-east-1.online.tableau.com/#/site/sci/views/%s" % WORKBOOK
LAST_POSTED = dt.date(2026, 12, 2)
# the pages of the workbook on 2026-12-10 (tableau_find --q NDS-SN --open)
PAGES = ("ORDERLOG", "ActivationOpportunityReport", "DetailedMetrics", "ChurnActivationRateRep", "CHURNRATES",
         "NDSWeeklyMetricsRep", "NDSDailyTracker", "OrderTieredBonus-RepLevel", "OrderTieredBonus-OfficeLevel",
         "OrderTieredBonus-RepRanking", "TieredBonusDNQ", "RepTierBonus-DNQRepCounts", "LowMetricsLastWeek",
         "CaptainsTeam", "CaptainMed_HighCreditView", "ProductSalesSummaryRep", "ActivityDataRep", "CREDITRISK",
         "GENERICSSN", "Top100RepsView", "PortCarrier", "ATTAirSuppression")
# what 'Search Date Range' might be called for the day AT&T turned a line on; a value the parameter does
# not know is ignored and answers exactly like 'Order Date', which is how a real choice is told apart
RANGES = ("Order Date", "Activation Date", "Active Date", "DTR Active Date", "Activated Date", "Posted Date",
          "DTR Posted Date", "Status Date", "DTR Status Date", "Install Date", "DD Date", "Direct Deposit Date",
          "Disconnect Date", "Ship Date", "Delivered Date", "Due Date")


def table(body: bytes) -> Tuple[List[str], List[List[str]]]:
    """(header, rows) of a Tableau .csv answer; ([], []) when it is not one (a sign-in page, an error)."""
    text = (body or b"").decode("utf-8-sig", errors="replace")
    if "<html" in text[:4000].lower() or "<!doctype" in text[:4000].lower():
        return [], []
    rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    return ([h.strip() for h in rows[0]], rows[1:]) if rows else ([], [])


def date_columns(header: Sequence[str], rows: Sequence[Sequence[str]], after: dt.date = LAST_POSTED
                 ) -> List[Tuple[str, int, dt.date, dt.date, int]]:
    """Every column whose filled cells are mostly dates -> (name, filled, oldest, newest, how many fall after `after`)."""
    out = []
    for i, h in enumerate(header):
        cells = [r[i].strip() for r in rows if i < len(r) and r[i].strip()]
        days = [d for d in (_parse_date(c) for c in cells) if d]
        if cells and len(days) >= 0.6 * len(cells):
            out.append((h, len(cells), min(days), max(days), sum(1 for d in days if d > after)))
    return out


def describe(label: str, header: Sequence[str], rows: Sequence[Sequence[str]], log=print) -> None:
    log("[hunt] %s: %d row(s), %d column(s): %s" % (label, len(rows), len(header), " | ".join(h[:40] for h in header)[:900]))
    for h, n, lo, hi, late in date_columns(header, rows):
        log("[hunt]    dates in %r: %d filled, %s .. %s, %d after %s" % (h, n, lo, hi, late, LAST_POSTED))


def _get(page, url: str, log=print, timeout: int = 180_000) -> bytes:
    try:
        r = page.context.request.get(url, timeout=timeout)
        body = r.body() or b""
        if r.status != 200:
            log("[hunt]    HTTP %s (%d bytes)" % (r.status, len(body)))
            return b""
        return body
    except Exception as e:  # noqa: BLE001
        log("[hunt]    no answer: %s" % str(e).splitlines()[0][:120])
        return b""


def order_log_url(start: dt.date, end: dt.date, search: str) -> str:
    return ("%s/ORDERLOG.csv?Start%%20Date=%s&End%%20Date=%s&Search%%20Date%%20Range=%s&:refresh=yes"
            % (BASE, start.isoformat(), end.isoformat(), quote(search)))


def _col(header: Sequence[str], *names: str) -> Optional[int]:
    low = [h.lower() for h in header]
    return next((low.index(n.lower()) for n in names if n.lower() in low), None)


def facts(header: Sequence[str], rows: Sequence[Sequence[str]]) -> Dict[str, object]:
    """What one window of the order log holds: lines, and how many are active for SaraPlus with no AT&T day."""
    i_id, i_spe, i_act, i_ord = (_col(header, "spe.Name"), _col(header, "spe.Status"), _col(header, "DTR Active Date"),
                                 _col(header, "sp.Order Date (copy)"))
    g = lambda r, i: r[i].strip() if i is not None and i < len(r) else ""   # noqa: E731
    seen = {}
    for r in rows:
        seen.setdefault(g(r, i_id) or tuple(r), r)
    ids, one = frozenset(seen), list(seen.values())
    sold = [d for d in (_parse_date(g(r, i_ord)) for r in one) if d]
    return {"ids": ids, "lines": len(one), "active": sum(g(r, i_spe).lower() == "active" for r in one),
            "active_no_day": sum(g(r, i_spe).lower() == "active" and not g(r, i_act) for r in one),
            "sold": "%s .. %s" % (min(sold), max(sold)) if sold else "-"}


def ranges(page, today: dt.date, log=print) -> List[str]:
    """Which 'Search Date Range' values the ORDER LOG really knows, and what each returns since 12/3."""
    start, real, base = LAST_POSTED + dt.timedelta(days=1), [], None
    for name in RANGES:
        h, rows = table(_get(page, order_log_url(start, today, name), log=log))
        if not h:
            log("[hunt] Search Date Range = %r: nothing readable came back" % name)
            continue
        f = facts(h, rows)
        if name == "Order Date":
            base = f
        same = base is not None and name != "Order Date" and f["ids"] == base["ids"]
        if not same:
            real.append(name)
        log("[hunt] Search Date Range = %r, %s .. %s: %s line(s), %s SaraPlus Active (%s of them with no AT&T day), sold %s%s"
            % (name, start, today, f["lines"], f["active"], f["active_no_day"], f["sold"],
               "  <- same as Order Date, so not a choice" if same else ""))
    return real


def _texts(loc, most: int = 60) -> List[str]:
    out = []
    for j in range(min(loc.count(), most)):
        try:
            out.append(" ".join((loc.nth(j).inner_text(timeout=2_500) or "").split()))
        except Exception:  # noqa: BLE001
            out.append("")
    return [t for t in out if t]


def order_log_page(page, log=print) -> None:
    """The ORDER LOG as a person opens it: dropdowns + their choices, the sheets behind it, View Data's fields."""
    from automations.recruiting_report.opt_phase import _parse_view_data_text, _wait_viz_loaded
    page.goto("%s/ORDERLOG?:iid=1" % PAGE, wait_until="domcontentloaded")
    fr = page.frame_locator('iframe[title="Data Visualization"]')
    dl = fr.locator('[data-tb-test-id="viz-viewer-toolbar-button-download"]')
    dl.wait_for(state="visible", timeout=90_000)
    _wait_viz_loaded(page)
    for sel in (".fltrTitle", ".QuickFilterTitle", ".ParamTitle", ".ParameterControlTitle", "[class*='aramTitle']"):
        got = _texts(fr.locator(sel), 40)
        if got:
            log("[hunt] order log page %s: %s" % (sel, " | ".join(t[:40] for t in got)[:700]))
    boxes = fr.locator(".tabComboBox")
    n = min(boxes.count(), 16)
    log("[hunt] order log page: %d dropdown(s)" % n)
    for i in range(n):
        try:
            cur = " ".join((boxes.nth(i).inner_text(timeout=5_000) or "").split())
            boxes.nth(i).click(timeout=10_000)
        except Exception as e:  # noqa: BLE001
            log("[hunt]    box %d: not clickable (%s)" % (i, str(e).splitlines()[0][:80]))
            continue
        page.wait_for_timeout(2_000)
        got = []
        for sel in (".tabMenuItemName", "[role='option']", "[role='menuitem']", ".QFCheckbox", "[role='checkbox']"):
            got = _texts(fr.locator(sel), 40)
            if got:
                break
        # owner / rep lists are people: their size only
        people = any("[" in t for t in got) or len(got) > 25
        log("[hunt]    box %d shows %r: %s" % (i, cur[:40], "%d choice(s), not listed" % len(got) if people
                                              else " | ".join(t[:40] for t in got)[:500] or "no choices read"))
        for _ in range(2):
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
    # the sheets behind the page
    try:
        dl.click(timeout=10_000)
        page.wait_for_timeout(1_800)
        fr.locator('[data-tb-test-id="download-flyout-download-crosstab-MenuItem"]').click(timeout=10_000)
        page.wait_for_timeout(9_000)
        log("[hunt] order log page, sheets behind it: %s" % (" | ".join(_texts(fr.locator('[data-tb-test-id^="sheet-thumbnail-"]'), 30)) or "none listed"))
    except Exception as e:  # noqa: BLE001
        log("[hunt] order log page, sheets: %s" % str(e).splitlines()[0][:120])
    for _ in range(3):
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
    # View Data: the summary's fields, then whatever other tables SCI lets this login see
    win = _open_view_data(page, fr, dl, log=log)
    if win is None:
        return
    try:
        win.wait_for_timeout(5_000)
        _say_fields(win, "summary", _parse_view_data_text, log)
        tabs = win.locator("[role='tab']")
        names = _texts(tabs, 20)
        log("[hunt] View Data tabs: %s" % (" | ".join(names) or "none"))
        for j in range(1, min(tabs.count(), 8)):
            try:
                tabs.nth(j).click(timeout=8_000)
                win.wait_for_timeout(8_000)
                _say_fields(win, "tab %r" % (names[j] if j < len(names) else j), _parse_view_data_text, log)
            except Exception as e:  # noqa: BLE001
                log("[hunt] View Data tab %d: %s" % (j, str(e).splitlines()[0][:120]))
    finally:
        win.close()


def _open_view_data(page, fr, dl, log=print):
    item = fr.locator('[data-tb-test-id="download-flyout-download-data-MenuItem"]')
    box = page.query_selector('iframe[title="Data Visualization"]').bounding_box()
    for xy in (None, (0.30, 0.30), (0.30, 0.40), (0.50, 0.35), (0.50, 0.50), (0.20, 0.25), (0.70, 0.45)):
        if xy:
            page.mouse.click(box["x"] + box["width"] * xy[0], box["y"] + box["height"] * xy[1])
            page.wait_for_timeout(1_500)
        try:
            before = set(page.context.pages)
            dl.click(timeout=10_000)
            page.wait_for_timeout(1_500)
            if item.get_attribute("aria-disabled", timeout=5_000) == "true":
                page.keyboard.press("Escape")
                continue
            item.click(timeout=10_000)
            page.wait_for_timeout(7_000)
            win = next((p for p in page.context.pages if p not in before), None)
            if win is not None:
                log("[hunt] View Data opened (clicked %s)" % (xy or "nothing"))
                return win
        except Exception as e:  # noqa: BLE001
            log("[hunt] View Data try %s: %s" % (xy, str(e).splitlines()[0][:100]))
        page.keyboard.press("Escape")
    log("[hunt] View Data never opened: the menu item stays off for this login")
    return None


def _say_fields(win, label: str, parse, log) -> None:
    txt = win.evaluate("() => document.body ? document.body.innerText : ''") or ""
    m = re.search(r"([\d,]+)\s+rows?\D{0,6}(\d+)\s+fields?", txt)
    fields, _ = parse(txt)
    log("[hunt] View Data %s: %s; %d field name(s): %s" % (label, m.group(0).replace("\n", " ") if m else "no row/field count",
                                                          len(fields), " | ".join(fields)[:1800]))


def entry(args: Sequence[str]) -> int:
    args, today = list(args), dt.date.today()
    kept: List[str] = []

    def say(m):
        kept.append(str(m))
        print(m, flush=True)
    pages = PAGES
    if "--pages" in args:
        pages = tuple(p.strip() for p in args[args.index("--pages") + 1].split(",") if p.strip())
    from automations.shared.tableau_patchright import tableau_session
    with tableau_session(verbose=False) as page:
        for v in pages:
            url = (order_log_url(today - dt.timedelta(days=60), today, "Order Date") if v == "ORDERLOG"
                   else "%s/%s.csv?:refresh=yes" % (BASE, quote(v)))
            h, rows = table(_get(page, url, log=say))
            if h:
                describe(v, h, rows, log=say)
            else:
                say("[hunt] %s: no table came back" % v)
        if "ORDERLOG" in pages:
            say("[hunt] real 'Search Date Range' choices among the ones tried: %s" % (", ".join(ranges(page, today, log=say)) or "none"))
        if "--no-page" not in args:
            try:
                order_log_page(page, log=say)
            except Exception as e:  # noqa: BLE001
                say("[hunt] the order log page: %s: %s" % (type(e).__name__, str(e).splitlines()[0][:160]))
    from automations.nds_metrics.orderlog_lines import own_tab
    tab = own_tab(len(kept) + 5, 1, log=say)
    if tab is not None:
        tab.update([[k[:8000]] for k in kept], "A1", value_input_option="RAW")
        print("[hunt] %d line(s) -> this machine's own 'Order Log Check' tab" % len(kept), flush=True)
    print("=== done ===", flush=True)
    return 0
