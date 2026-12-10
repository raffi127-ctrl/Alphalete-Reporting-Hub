"""READ-ONLY: Smart Circle's own DNQ pages (who is disqualified from the rep tier bonus, which weeks, why).

Carlos 2026-12-10: "understand what causes a rep to be D and Q, and look at
Tableau and see how you can find out what sales the rep is disqualified from
getting a tier bonus on."

  lucy rerun nds_metrics_probe --dnq-pages [--page TieredBonusDNQ,...] [--rows 60]

Opens each page, lists its dropdowns (choices, people lists by size only), the
sheets behind it, and prints every sheet's header, its row count and the rows of
Carlos's office. The whole answer goes to this machine's own 'Order Log Check'
tab. Nothing is posted. Python 3.9-safe.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
from pathlib import Path
from typing import List, Sequence

from automations.nds_metrics.activation_hunt import PAGE, _texts
from automations.nds_metrics.run import OUT_DIR

PAGES = ("TieredBonusDNQ", "RepTierBonus-DNQRepCounts")
OWNER = ("CARLOS", "HIDALGO")


def rows_of(path: Path) -> List[List[str]]:
    raw = Path(path).read_bytes()
    for enc in ("utf-16", "utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            break
    delim = "\t" if text.count("\t") > text.count(",") else ","
    return [[" ".join(c.split()) for c in r] for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]


def mine(rows: Sequence[Sequence[str]]) -> List[List[str]]:
    """The header row(s) and the rows of Carlos's office (an owner cell can be blank on a row under its owner)."""
    out, on = [], False
    for r in rows[1:]:
        first = " ".join(r[:3]).upper()
        if any(c.strip() for c in r[:1]):
            on = all(t in " ".join(r).upper() for t in OWNER)
        if on or all(t in first for t in OWNER):
            out.append(list(r))
    return out


def dropdowns(page, fr, log) -> None:
    boxes = fr.locator(".tabComboBox")
    n = min(boxes.count(), 16)
    titles = _texts(fr.locator("[class*='aramTitle'], .fltrTitle, [class*='FilterTitle']"), 30)
    log("[dnq]   titles: %s" % " | ".join(titles)[:500])
    for i in range(n):
        try:
            cur = " ".join((boxes.nth(i).inner_text(timeout=5_000) or "").split())
            boxes.nth(i).click(timeout=10_000)
        except Exception as e:  # noqa: BLE001
            log("[dnq]   box %d: %s" % (i, str(e).splitlines()[0][:80]))
            continue
        page.wait_for_timeout(1_800)
        got: List[str] = []
        for sel in (".tabMenuItemName", "[role='option']", "[role='menuitem']", ".QFCheckbox", "[role='checkbox']"):
            got = _texts(fr.locator(sel), 40)
            if got:
                break
        log("[dnq]   box %d shows %r: %s" % (i, cur[:40], "%d choices (people)" % len(got) if any("[" in t for t in got)
                                             else " | ".join(t[:40] for t in got)[:700] or "no choices read"))
        for _ in range(2):
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)


def entry(args: Sequence[str]) -> int:
    args = list(args)
    pages = PAGES
    if "--page" in args:
        pages = tuple(p.strip() for p in args[args.index("--page") + 1].split(",") if p.strip())
    most = int(args[args.index("--rows") + 1]) if "--rows" in args else 80
    kept: List[str] = []

    def say(m):
        kept.append(str(m))
        print(str(m)[:1000], flush=True)
    from automations.recruiting_report.opt_phase import _wait_viz_loaded
    from automations.shared.tableau_patchright import download_crosstab_patchright, tableau_session
    out_dir = OUT_DIR / "dnq"
    out_dir.mkdir(parents=True, exist_ok=True)
    with tableau_session(verbose=False) as page:
        for name in pages:
            url = "%s/%s?:iid=1" % (PAGE, name)
            say("[dnq] == %s" % name)
            page.goto(url, wait_until="domcontentloaded")
            fr = page.frame_locator('iframe[title="Data Visualization"]')
            try:
                fr.locator('[data-tb-test-id="viz-viewer-toolbar-button-download"]').wait_for(state="visible", timeout=90_000)
                _wait_viz_loaded(page)
                body = fr.locator("body").inner_text(timeout=20_000)
                words = [" ".join(t.split()) for t in body.splitlines() if t.strip()]
                say("[dnq]   text on the page: %s" % " / ".join(dict.fromkeys(words))[:3000])
                dropdowns(page, fr, say)
            except Exception as e:  # noqa: BLE001
                say("[dnq]   page: %s" % str(e).splitlines()[0][:160])
            sheets: List[str] = []
            try:
                download_crosstab_patchright(url, "(no such sheet)", out_dir / "none.csv", verbose=False, page=page)
            except Exception as e:  # noqa: BLE001 -- its message lists the sheets there are
                m = re.search(r"thumb\(s\): (\[.*\])", str(e), re.S)
                sheets = re.findall(r"'([^']+)'|\"([^\"]+)\"", m.group(1)) if m else []
                sheets = [a or b for a, b in sheets]
                say("[dnq]   sheets behind it: %s%s" % (sheets, "" if sheets else " (%s)" % str(e).splitlines()[0][:160]))
            for sh in sheets[:8]:
                out = out_dir / ("%s_%s_%s.csv" % (name, re.sub(r"\W+", "_", sh), dt.date.today().isoformat()))
                try:
                    download_crosstab_patchright(url, sh, out, verbose=False, page=page)
                    rows = rows_of(out)
                except Exception as e:  # noqa: BLE001
                    say("[dnq]   sheet %r: %s" % (sh, str(e).splitlines()[0][:160]))
                    continue
                own = mine(rows)
                say("[dnq]   sheet %r: %d row(s); header %s" % (sh, len(rows), " | ".join(rows[0])[:900] if rows else "-"))
                for r in (own or rows[1:])[:most]:
                    say("[dnq]      %s" % " | ".join(r)[:600])
    from automations.nds_metrics.orderlog_lines import own_tab
    tab = own_tab(len(kept) + 5, 1, log=say)
    if tab is not None:
        tab.update([[k[:9000]] for k in kept], "A1", value_input_option="RAW")
    print("=== done ===", flush=True)
    return 0
