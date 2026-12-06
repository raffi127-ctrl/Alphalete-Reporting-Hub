"""By-rep Activation + Churn boards for the B2B Metrics thread (Carlos
2026-09-05).

THE ASK, in Carlos's words: the Activation-by-Rep screenshot gains the 31-60
day rate next to 0-30, both with a TOTAL row for the office; and a NEW churn
screenshot in the same style — one column per churn bucket (0-30 / 30 / 60 /
90 / 120 day), rows = ACTIVE reps only, with the office total row being the
TRUE office total (every rep, gone ones included), never just the sum of the
active rows shown.

DATA (probed live on Lucy 2, 2026-09-05 — geometry in the 'B2B Diag' tab):
  * churn:      the CHURNRATES rep view's '1 Rep Churn' crosstab — one row
                per rep x colour band x measure (Activated SPE/SP /
                Disconnect count (SPE/SP) / Churn Rate), buckets as columns;
                a reading lives in exactly ONE colour band. Its 'Grand Total'
                rep rows ARE the true office totals.
  * activation: the ACTIVATION RATES csv the vantura_churn pipeline already
                parses — activation_rates.parse_rep_rates (per-rep 0-30 /
                31-60) + parse_rates (true office totals).
  * ACTIVE reps: the office's Vantura Sales Board rep rows — the board IS the
                working roster (the audit maintains it); Name Aliases bridges
                spelling differences.

RENDER: self-contained HTML -> PNG (headless Chrome), same pattern and
saturated bands as activation_board.py. Churn cells carry Tableau's OWN
colour; activation cells are neutral until Carlos names banding rules.

  lucy rerun b2b_rep_boards -- --probe     # geometry probe (read-only)
  lucy rerun b2b_rep_boards -- --build     # build both PNGs -> B2B Shot tabs
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parents[2] / "output" / "b2b_metrics_preview"

# Carlos's EXPANDED churn view — the one whose 'Churn Rates Owner (+/-) Rep'
# table the thread screenshots; its crosstab carries the Rep dimension.
CHURN_VIEW = (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "ATTTRACKER-B2B/CHURNRATES/7419b960-0fb1-41d5-a11e-76f0e81c0547/"
    "CarlosLocalOfficeEXPANDEDCHURN")
# "Carlos's Team" left Tableau's team filter 2026-10-13 and this saved view went
# blank; every pull opens that filter to all teams (offices.with_all_teams).
from automations.b2b_metrics.offices import with_all_teams  # noqa: E402

CHURN_REP_SHEET = "1 Rep Churn"
BUCKETS = ["0-30 Day", "30 Day", "60 Day", "90 Day", "120 Day"]

M_ACT = "Activated SPE/SP"
M_DISC = "Disconnect count (SPE/SP)"
M_RATE = "Churn Rate"

DIAG_TAB = "B2B Diag"
SHOT_TAB_CHURN = "B2B Shot"
SHOT_TAB_ACT = "B2B Shot AR"

SALES_BOARD_SHEET = "1Hltk25zTudsaoYJFKvKqWlpT_4MF5_ZZq734XKVCJKY"

# The BYOD-split product field + its four members (Carlos's own list). The
# field name is URL-encoded in the raw-paren house style ([[…]] — percent-
# encoding the parens makes Tableau select NOTHING, proven 2026-09-05).
PRODUCTS = ["AIR", "BYOD WIRELESS", "NON BYOD WIRELESS", "NEW INTERNET"]
# URL filter value per product. Tableau renamed AIR/AWB -> AIR on 2026-09-23;
# asking for both keeps the Air pull non-empty on either side of the rename.
FILTER_MEMBERS = {"AIR": "AIR,AIR/AWB"}
BYOD_FIELD_URL = ("Product%20Type%20(Broken%20Out)%20(BYOD/Non%20BYOD)")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("\r", " ")).strip().lower()


def _clean_num(v: str) -> str:
    """'2.0' -> '2', '0.00' -> '0', '1,118' -> '1118' — the product-filtered
    crosstabs export counts as decimals (probed 2026-09-05)."""
    try:
        f = float(str(v).replace(",", ""))
        return str(int(f)) if f == int(f) else str(f)
    except ValueError:
        return v


# --------------------------------------------------------------- churn parse
def parse_rep_churn(grid: list, owner_prefix: str = "CARLOS HIDALGO") -> dict:
    """{rep: {bucket: {'act','disc','rate','color'}}} + a '__TOTAL__' entry
    from the export's own Grand Total rows (the TRUE office totals).

    A reading lives in exactly ONE colour band per rep/bucket (probed
    2026-09-05); a blank never overwrites a real value."""
    hdr = [str(h or "").strip() for h in grid[0]]
    need = ["Rep", "0-30 Day"]
    if any(c not in hdr for c in need):
        raise RuntimeError(f"'{CHURN_REP_SHEET}': header {hdr} missing {need}")
    i_rep = hdr.index("Rep")
    i_owner = hdr.index("OWNER & OFFICE") if "OWNER & OFFICE" in hdr else None
    i_color = next((i for i, h in enumerate(hdr) if "color" in h.lower()), None)
    i_measure = hdr.index("0-30 Day") - 1
    bucket_ix = {b: hdr.index(b) for b in BUCKETS if b in hdr}
    if len(bucket_ix) != len(BUCKETS):
        raise RuntimeError(
            f"'{CHURN_REP_SHEET}': buckets found {sorted(bucket_ix)}")

    out: dict = {}
    for r in grid[1:]:
        if len(r) <= max(bucket_ix.values()):
            continue
        rep = str(r[i_rep] or "").replace("\r", " ").strip()
        full = str(r[0] or "").strip()
        # Grand Total spelling depends on the pull: unfiltered exports carry
        # rep='Grand Total'; product-filtered ones carry
        # rep.Full Name='Grand Total' with Rep='Total' (probed 2026-09-05).
        if "grand total" in rep.lower() or "grand total" in full.lower():
            rep = "__TOTAL__"
        if not rep:
            continue
        if rep != "__TOTAL__" and i_owner is not None:
            own = str(r[i_owner] or "").replace("\r", " ").upper()
            if own and not own.startswith(owner_prefix.upper()):
                continue
        measure = str(r[i_measure] or "").strip()
        if measure not in (M_ACT, M_DISC, M_RATE):
            continue
        color = str(r[i_color] or "").strip() if i_color is not None else ""
        slot = out.setdefault(rep, {b: {} for b in BUCKETS})
        for b, ci in bucket_ix.items():
            v = str(r[ci] or "").strip()
            if not v:
                continue
            cell = slot[b]
            if measure == M_ACT:
                cell["act"] = _clean_num(v)
            elif measure == M_DISC:
                cell["disc"] = _clean_num(v)
            else:
                cell["rate"] = v
            if color and not cell.get("color"):
                cell["color"] = color
    # Grand Total rows are absent from this worksheet's export (proven
    # 2026-09-05 — the dashboard's Grand Total lives in another sheet); the
    # caller supplies the office totals from 'ICD Churn' instead.
    return out


def parse_office_churn(grid: list,
                       owner_prefix: str = "CARLOS HIDALGO") -> dict:
    """{bucket: cell} — the TRUE office totals, from the view's 'ICD Churn'
    sheet (per owner x product x bucket; every rep's orders, gone reps
    included). A 'Total' product row is used verbatim when the export carries
    one; otherwise act/disc are summed across the product rows — numerator
    and denominator separately, never the published rates."""
    hdr = [str(h or "").strip() for h in grid[0]]
    if "0-30 Day" not in hdr:
        raise RuntimeError(f"'ICD Churn': header {hdr}")
    i_owner = 0
    i_prod = next((i for i, h in enumerate(hdr) if "product" in h.lower()), 1)
    i_measure = hdr.index("0-30 Day") - 1
    bucket_ix = {b: hdr.index(b) for b in BUCKETS if b in hdr}
    acc = {b: {"act": 0.0, "disc": 0.0} for b in BUCKETS}
    total_rows = {b: {} for b in BUCKETS}
    saw_total = False
    for r in grid[1:]:
        if len(r) <= max(bucket_ix.values()):
            continue
        own = str(r[i_owner] or "").replace("\r", " ").upper()
        if not own.startswith(owner_prefix.upper()):
            continue
        prod = str(r[i_prod] or "").strip()
        measure = str(r[i_measure] or "").strip()
        if measure not in (M_ACT, M_DISC):
            continue
        for b, ci in bucket_ix.items():
            v = str(r[ci] or "").replace(",", "").strip()
            if not v:
                continue
            try:
                f = float(v)
            except ValueError:
                continue
            if prod.lower() == "total":
                saw_total = True
                total_rows[b]["act" if measure == M_ACT else "disc"] = f
            else:
                acc[b]["act" if measure == M_ACT else "disc"] += f
    src = total_rows if saw_total else acc
    out = {}
    for b in BUCKETS:
        a, d = src[b].get("act", 0.0), src[b].get("disc", 0.0)
        if not a:
            out[b] = {}
            continue
        out[b] = {"act": str(int(a)), "disc": str(int(d)),
                  "rate": "{:.1f}%".format(100.0 * d / a)}
    return out


# ------------------------------------------------------------- active roster
def active_reps(log=print) -> set:
    """Normalised names with a Vantura Sales Board rep row — the working
    roster — expanded through the Name Aliases tab. The AT&T board is its own
    "NDS Sales Board" tab since 2026-10-02 (titled "Sales Board" until the
    2026-10-03 rename; board_ws finds either); read_board stops at the
    totals label, so the SUMIFS subtotal / stats rows never read as reps."""
    from automations.recruiting_report.fill import open_by_key
    from automations.vantura_boards import MAIN_CAMPAIGN, board_ws, read_board
    sh = open_by_key(SALES_BOARD_SHEET)
    names = {_norm(r["name"])
             for r in read_board(board_ws(sh, MAIN_CAMPAIGN))}
    try:
        for r in sh.worksheet("Name Aliases").get_all_values():
            vals = [_norm(c) for c in r if str(c).strip()]
            if len(vals) > 1 and names & set(vals):
                names.update(vals)
    except Exception as e:  # noqa: BLE001
        log(f"  (aliases unavailable: {type(e).__name__})")
    log(f"  active roster: {len(names)} name(s) off the Sales Board")
    return names


# ------------------------------------------------------------------- render
_CSS = """
<style>
 body{margin:0;font-family:'Helvetica Neue',Arial,sans-serif}
 .board{display:inline-block;padding:14px;background:#fff}
 .title{background:#1f3b64;color:#fff;text-align:center;font-weight:700;
        font-size:22px;padding:10px 18px}
 .sub{color:#555;text-align:center;font-weight:700;font-size:16px;
      padding:8px 0}
 table{border-collapse:collapse;margin:0 auto}
 th,td{border:1px solid #999;padding:6px 12px;font-size:13px;text-align:center}
 th.wh{background:#efefef;font-weight:700}
 td.lbl{text-align:left;font-weight:400;min-width:200px}
 td.grand{font-weight:700}
 .pct{font-weight:700;font-size:14px}
 .frac{font-size:11px}
 td.blank{background:#fff}
</style>"""

_BAND = {"Green": {"bg": "#1e8e3e", "fg": "#ffffff"},
         "Yellow": {"bg": "#ffe14d", "fg": "#000000"},
         "Red": {"bg": "#e04141", "fg": "#ffffff"}}


def _cell(cell: dict) -> str:
    if not cell or ("rate" not in cell and "disc" not in cell):
        return '<td class="blank"></td>'
    band = _BAND.get(cell.get("color", ""), {"bg": "#f4f4f4", "fg": "#000"})
    frac = ""
    if cell.get("disc") is not None and cell.get("act"):
        frac = f'<div class="frac">({cell.get("disc", "?")}/{cell["act"]})</div>'
    rate = f'<div class="pct">{cell.get("rate", "")}</div>'
    return (f'<td style="background:{band["bg"]};color:{band["fg"]}">'
            f"{frac}{rate}</td>")


def render_table_png(title: str, subtitle: str, columns: list, rows: list,
                     out_path: Path, side_html: str = "") -> Path:
    """rows = [(label, sublabel, is_total, {col: cell-dict})]; cell-dict keys
    act/disc/rate/color (rate pre-formatted, e.g. '11.1%'). A non-empty
    sublabel anywhere adds a second label column (the per-product breakout —
    the rep's name prints once, on their first product row, like Tableau).
    `side_html` (a <table>) goes to the RIGHT of the table, tops aligned
    (owner_churn's churn-tier chart, Carlos 2026-12-06); empty = the page
    is exactly what it always was."""
    two_col = any(r[1] for r in rows)
    ths = "".join(f'<th class="wh">{c}</th>' for c in columns)
    lbl_ths = ('<th class="wh"></th><th class="wh">Product</th>'
               if two_col else '<th class="wh"></th>')
    trs = []
    for label, sublabel, is_total, cells in rows:
        g = " grand" if is_total else ""
        tds = "".join(_cell(cells.get(c)) for c in columns)
        lbl = f'<td class="lbl{g}">{label}</td>'
        if two_col:
            lbl += f'<td class="lbl{g}" style="min-width:120px">{sublabel}</td>'
        trs.append(f"<tr>{lbl}{tds}</tr>")
    table = f"<table><tr>{lbl_ths}{ths}</tr>" + "".join(trs) + "</table>"
    if side_html:
        # margin:0 on both tables: the page CSS centres a table with auto
        # margins, which inside the flex row would push the two apart
        table = ('<div class="siderow" style="display:flex;gap:36px;align-items:flex-start;'
                 'justify-content:center"><style>.siderow>table{margin:0}</style>'
                 f"{table}{side_html}</div>")
    html = (f"<html><head><meta charset='utf-8'>{_CSS}</head><body>"
            f'<div class="board"><div class="title">{title}</div>'
            f'<div class="sub">{subtitle}</div>'
            f"{table}</div></body></html>")
    return _capture_board(html, out_path)


def _capture_board(html: str, out_path: Path, width: int = 1400) -> Path:
    """Write the page beside `out_path` and screenshot its .board."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".html")
    tmp.write_text(html, encoding="utf-8")
    from patchright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = None
        for kw in ({"channel": "chrome"}, {}):
            try:
                browser = p.chromium.launch(headless=True, **kw)
                break
            except Exception:  # noqa: BLE001
                continue
        if browser is None:
            raise RuntimeError("no headless Chrome/Chromium to render")
        try:
            page = browser.new_page(device_scale_factor=2,
                                    viewport={"width": width, "height": 900})
            page.goto(tmp.as_uri(), wait_until="networkidle")
            page.query_selector(".board").screenshot(path=str(out_path))
        finally:
            browser.close()
    return out_path


_SECT_CSS = """
<style>
 .sect{background:#dfe7f1;color:#1f3b64;font-weight:700;font-size:15px;
       text-align:left;padding:8px 12px;margin:16px auto 0;width:fit-content;
       min-width:560px;border:1px solid #999;border-bottom:none}
 .banner td.lbl{font-weight:700}
 .gap{height:6px}
 .row{display:flex;gap:18px;align-items:flex-start;justify-content:center;
      margin-top:4px}
 .col{display:inline-block;vertical-align:top}
 .col .sect{margin:0;min-width:0;width:auto;border-bottom:1px solid #999}
 .col table{margin:0}
</style>"""


def render_sections_png(title: str, subtitle: str, columns: list, banner: list,
                        sections: list, out_path: Path, layout: str = "stack") -> Path:
    """One picture, several tables (Carlos 2026-11-14, Churn by Rep): an
    optional `banner` table first (rows as in render_table_png), then each
    (heading, rows) of `sections` as its own table under a shaded heading --
    stacked (`layout="stack"`) or side by side (`"row"`, Carlos: "more
    across from each other, not going down"). Same cells, bands and label
    columns as render_table_png."""
    ths = "".join(f'<th class="wh">{c}</th>' for c in columns)

    def table(rows, cls=""):
        two_col = any(r[1] for r in rows)
        lbl_ths = ('<th class="wh"></th><th class="wh">Product</th>'
                   if two_col else '<th class="wh"></th>')
        trs = []
        for label, sublabel, is_total, cells in rows:
            g = " grand" if is_total else ""
            tds = "".join(_cell(cells.get(c)) for c in columns)
            lbl = f'<td class="lbl{g}">{label}</td>'
            if two_col:
                lbl += f'<td class="lbl{g}" style="min-width:120px">{sublabel}</td>'
            trs.append(f"<tr>{lbl}{tds}</tr>")
        return f'<table class="{cls}"><tr>{lbl_ths}{ths}</tr>' + "".join(trs) + "</table>"

    body = table(banner, "banner") if banner else ""
    if layout == "row":
        body += '<div class="row">' + "".join(
            f'<div class="col"><div class="sect">{heading}</div>{table(rows)}</div>'
            for heading, rows in sections) + "</div>"
    else:
        for heading, rows in sections:
            body += f'<div class="sect">{heading}</div>' + table(rows)
    html = (f"<html><head><meta charset='utf-8'>{_CSS}{_SECT_CSS}</head><body>"
            f'<div class="board"><div class="title">{title}</div>'
            f'<div class="sub">{subtitle}</div>' + body + "</div></body></html>")
    return _capture_board(html, out_path, width=2300 if layout == "row" else 1400)


# -------------------------------------------------------------------- build
def churn_by_rep_capture(o, out_dir, log=print, today=None):
    """Thread capture (runner ITEMS): the churn-by-rep board PNG."""
    import shutil
    churn_png, _ = _ensure_built(log=log)
    dst = Path(out_dir) / "churn_by_rep.png"
    shutil.copyfile(churn_png, dst)
    return dst


def activation_by_rep_capture(o, out_dir, log=print, today=None):
    """Thread capture (runner ITEMS): the activation-by-rep board PNG."""
    import shutil
    _, act_png = _ensure_built(log=log)
    dst = Path(out_dir) / "activation_by_rep.png"
    shutil.copyfile(act_png, dst)
    return dst


def _ensure_built(log=print, max_age_min=45):
    """Render both boards at most once per run window — the two thread items
    share one pull instead of opening two CDP sessions minutes apart."""
    import time as _t
    churn_png = OUT_DIR / "churn_by_rep.png"
    act_png = OUT_DIR / "activation_by_rep.png"
    fresh = all(p.exists()
                and (_t.time() - p.stat().st_mtime) < max_age_min * 60
                for p in (churn_png, act_png))
    if not fresh:
        _render_both(log=log)
    if not (churn_png.exists() and act_png.exists()):
        raise RuntimeError("rep boards did not render")
    return churn_png, act_png


def _render_both(log=print) -> int:
    """Pull both exports on Lucy 2 and render both PNGs into OUT_DIR."""
    import csv as _csv
    import datetime as dt

    from patchright.sync_api import sync_playwright
    from automations.shared import tableau_patchright as tp
    from automations.shared.tableau_patchright import (
        download_crosstab_patchright)
    from automations.vantura_churn import cdp_pull
    from automations.vantura_churn import activation_rates as ar
    from automations.vantura_churn import compute

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    act_rows = None

    with cdp_pull._cdp_lock(label="b2b rep_boards build", log=log):
        cdp_pull._kill_ours()
        proc = cdp_pull._launch()
        try:
            with sync_playwright() as p:
                browser = None
                for attempt in range(10):
                    time.sleep(5)
                    try:
                        browser = p.chromium.connect_over_cdp(
                            "http://127.0.0.1:{}".format(cdp_pull.CDP_PORT))
                        break
                    except Exception:  # noqa: BLE001
                        if attempt == 9:
                            raise
                ctx = (browser.contexts[0] if browser.contexts
                       else browser.new_context())
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                tp._ensure_tableau_authenticated(page, verbose=False,
                                                 allow_form_login=True)
                # One '1 Rep Churn' pull PER PRODUCT (Carlos 2026-09-05:
                # each rep broken out by category). The worksheet carries no
                # product column, but the BYOD-split field URL-filters it —
                # raw-paren house style, value with a raw slash.
                for prod in PRODUCTS:
                    pv = FILTER_MEMBERS.get(prod, prod).replace(" ", "%20")
                    purl = with_all_teams(
                        CHURN_VIEW + "?" + BYOD_FIELD_URL + "=" + pv)
                    download_crosstab_patchright(
                        purl, CHURN_REP_SHEET,
                        OUT_DIR / f"rep_churn_{prod.replace('/', '_').replace(' ', '_')}.csv",
                        page=page, verbose=False)
                    log(f"  [churn] pulled rep sheet for {prod}")
                icd_csv = OUT_DIR / "office_churn.csv"
                download_crosstab_patchright(with_all_teams(CHURN_VIEW),
                                             "ICD Churn",
                                             icd_csv, page=page,
                                             verbose=False)
                # per-rep activation lives on the 'Activation Office'
                # worksheet of CARLOSLOCALEXPANDED (see activation_rates.py)
                act_rep_csv = OUT_DIR / "rep_activation.csv"
                download_crosstab_patchright(ar.VIEW_URL, ar.REP_SHEET,
                                             act_rep_csv, page=page,
                                             verbose=False)
                # office-level activation totals: the plain csv export
                import io
                for label, url in ar.csv_urls():
                    r = page.context.request.get(url, timeout=300_000)
                    body = r.body() or b""
                    log(f"  [act {label}] status={r.status} "
                        f"bytes={len(body):,}")
                    if r.status == 200 and len(body) > 200:
                        act_rows = list(_csv.reader(io.StringIO(
                            body.decode("utf-8-sig", "replace"))))
                        break
        finally:
            cdp_pull._kill_ours()
            try:
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass

    today = dt.date.today().strftime("%B %d, %Y")
    roster = active_reps(log=log)

    # ---- churn board: rep x PRODUCT x bucket, assembled from the four
    # product-filtered pulls. Guard: if every product returned the same
    # Grand Total the URL filter was inert — refuse to render a wrong board.
    per_product, prod_totals = {}, {}
    for prod in PRODUCTS:
        fn = OUT_DIR / f"rep_churn_{prod.replace('/', '_').replace(' ', '_')}.csv"
        parsed = parse_rep_churn(compute._load_grid(fn))
        prod_totals[prod] = parsed.pop("__TOTAL__", {})
        per_product[prod] = parsed
    sig = {p: str(t.get("0-30 Day", {})) for p, t in prod_totals.items()}
    if len(set(sig.values())) <= 1:
        raise RuntimeError(
            "product URL filter looks INERT — all four pulls carry the same "
            f"Grand Total ({sig}); not rendering a wrong board")
    total = parse_office_churn(compute._load_grid(OUT_DIR / "office_churn.csv"))
    # Cache the per-product OFFICE 0-30 churn for the churn preview's
    # decelerator block (Carlos 2026-09-13: his live Non-BYOD was 1.6%%
    # while the block showed the week-old email's 4.9%% — the preview reads
    # this instead of the email seed whenever it's fresh).
    try:
        import json as _json
        _pmap = {"NEW INTERNET": "internet", "NON BYOD WIRELESS": "nonbyod",
                 "BYOD WIRELESS": "byod", "AIR": "air"}
        _cache = {"date": dt.date.today().isoformat(), "office": "carlos",
                  "churn_0_30": {}}
        for _prod, _key in _pmap.items():
            _c = (prod_totals.get(_prod) or {}).get("0-30 Day") or {}
            _r = str(_c.get("rate") or "").replace("%", "").strip()
            if not _r:
                continue
            def _f(v):
                try:
                    return float(str(v).strip())
                except (TypeError, ValueError):
                    return None
            _cache["churn_0_30"][_key] = {
                "pct": float(_r), "act": _f(_c.get("act")),
                "disc": _f(_c.get("disc"))}
        if _cache["churn_0_30"]:
            (OUT_DIR / "office_churn_by_product.json").write_text(
                _json.dumps(_cache))
            log("  cached per-product office churn for the decel block: "
                + ", ".join("%s %.1f%%" % (k, v["pct"])
                            for k, v in _cache["churn_0_30"].items()))
    except Exception as _e:  # noqa: BLE001 — cache is a bonus, never fatal
        log(f"  (per-product churn cache skipped: {_e})")
    all_reps = sorted({r for d in per_product.values() for r in d})
    rows, dropped = [("Office Total (all reps)", "All products", True,
                      total)], 0
    for rep in all_reps:
        if _norm(rep) not in roster:
            dropped += 1
            continue
        first = True
        for prod in PRODUCTS:
            cells = per_product[prod].get(rep)
            if not cells or not any(cells[b] for b in BUCKETS):
                continue
            rows.append((rep if first else "", prod, False, cells))
            first = False
    log(f"  churn: {len(rows) - 1} rep-product row(s), {dropped} inactive "
        "rep(s) dropped (their numbers still count in the office total)")
    churn_png = render_table_png(
        "CHURN RATES BY REP", f"Carlos's B2B Office — {today} "
        "(active reps by product; total = whole office)", BUCKETS, rows,
        OUT_DIR / "churn_by_rep.png")
    log(f"  churn board rendered ({churn_png.stat().st_size:,} bytes)")

    # ---- activation board
    if not act_rows:
        log("  activation csv unavailable — activation board skipped")
        return 1
    office = ar.parse_rates(act_rows)
    try:
        reps = ar.parse_rep_rates(
            compute._load_grid(OUT_DIR / "rep_activation.csv"))
    except Exception as e:  # noqa: BLE001
        log(f"  per-rep activation grid unusable ({e}) — office totals "
            "only this pass")
        reps = {}

    # The office's agreed activation bands (Megan 2026-07-19) — the SAME rule
    # set that colours the churn tab's activation columns, deliberately not
    # Tableau's own 'Activation Color' (it bands 31-60 differently; see
    # vantura_churn.fill.BANDS). Carlos 2026-09-05: "do whatever rules are on
    # the activation rates tab for those colors."
    from automations.vantura_churn.fill import BANDS as _ACT_BANDS

    def _act_color(window, rate):
        if rate is None:
            return ""
        for floor, name in _ACT_BANDS[window]:
            if rate >= floor:
                return name.capitalize()
        return ""

    def _acell(d, window):
        if not d or d.get("rate") is None:
            return {}
        return {"act": str(d["sold"]), "disc": str(d["activated"]),
                "rate": f"{round(d['rate'] * 100, 1)}%",
                "color": _act_color(window, d["rate"])}

    cols = ["0-30 Day", "31-60 Day"]
    a_rows = [("Office Total (all reps)", "", True,
               {"0-30 Day": _acell(office.get("0-30"), "0-30"),
                "31-60 Day": _acell(office.get("31-60"), "31-60")})]
    a_dropped = 0
    for rep, d in sorted(reps.items()):
        if _norm(rep) not in roster:
            a_dropped += 1
            continue
        a_rows.append((rep, "", False,
                       {"0-30 Day": _acell(d.get("0-30"), "0-30"),
                        "31-60 Day": _acell(d.get("31-60"), "31-60")}))
    log(f"  activation: {len(a_rows) - 1} active rep row(s), "
        f"{a_dropped} inactive dropped")
    act_png = render_table_png(
        "ACTIVATION RATES BY REP", f"Carlos's B2B Office — {today} "
        "(activated/sold; total = whole office)", cols, a_rows,
        OUT_DIR / "activation_by_rep.png")
    log(f"  activation board rendered ({act_png.stat().st_size:,} bytes)")
    return 0


def build(log=print) -> int:
    """Preview flow: render both boards and b64 them into the B2B Shot tabs
    for the mini to decode."""
    from automations.vantura_churn import cdp_pull
    rc = _render_both(log=log)
    for png, tab in ((OUT_DIR / "churn_by_rep.png", SHOT_TAB_CHURN),
                     (OUT_DIR / "activation_by_rep.png", SHOT_TAB_ACT)):
        if png.exists():
            cdp_pull._upload_png(png.read_bytes(), tab=tab)
            log(f"  {png.name} -> {tab!r} ({png.stat().st_size:,} bytes)")
    return rc


def _upload_diag(lines) -> None:
    from automations.recruiting_report import fill as _fill
    sh = _fill._client().open_by_key(
        "1eJ3-BeOvbGaWV5XZ8BNgJT9QrgbaToAf9W2PdMABTAw")
    try:
        t = sh.worksheet(DIAG_TAB)
    except Exception:  # noqa: BLE001
        t = sh.add_worksheet(title=DIAG_TAB, rows=400, cols=1)
    t.clear()
    t.update([[ln[:4900]] for ln in lines][:400], "A1")


def probe(argv_url: str = "") -> int:
    from patchright.sync_api import sync_playwright
    from automations.shared import tableau_patchright as tp
    from automations.vantura_churn import cdp_pull
    from automations.vantura_churn import activation_rates as ar

    lines = []

    def log(msg):
        print(msg, flush=True)
        lines.append(str(msg))

    url = argv_url or CHURN_VIEW
    with cdp_pull._cdp_lock(label="b2b rep_boards probe", log=log):
        cdp_pull._kill_ours()
        proc = cdp_pull._launch()
        try:
            with sync_playwright() as p:
                browser = None
                for attempt in range(10):
                    time.sleep(5)
                    try:
                        browser = p.chromium.connect_over_cdp(
                            "http://127.0.0.1:{}".format(cdp_pull.CDP_PORT))
                        break
                    except Exception:  # noqa: BLE001
                        if attempt == 9:
                            raise
                ctx = (browser.contexts[0] if browser.contexts
                       else browser.new_context())
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                tp._ensure_tableau_authenticated(page, verbose=False,
                                                 allow_form_login=True)
                ar.probe_view(page, url, log=log)
        finally:
            cdp_pull._kill_ours()
            try:
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
    _upload_diag(lines)
    print("probe output -> sheet tab {!r} ({} line(s))".format(
        DIAG_TAB, len(lines)), flush=True)
    return 0


def probe_csv() -> int:
    """Does ANY CHURNRATES export carry Rep x Product x bucket granularity?
    (Carlos 2026-09-05: the by-rep board must break each rep out by product,
    the way the dashboard does.) Fetches the plain dashboard .csv candidates
    and re-downloads '1 Rep Churn' with the product filter FORCED in the URL,
    logging headers + sample rows to the B2B Diag tab."""
    import csv as _csv
    import io

    from patchright.sync_api import sync_playwright
    from automations.shared import tableau_patchright as tp
    from automations.shared.tableau_patchright import (
        download_crosstab_patchright)
    from automations.vantura_churn import cdp_pull, compute

    lines = []

    def log(msg):
        print(msg, flush=True)
        lines.append(str(msg))

    base_csv = ("https://us-east-1.online.tableau.com/t/sci/views/"
                "ATTTRACKER-B2B/CHURNRATES.csv?:refresh=yes")
    cv = "Carlos%20Local%20Office%20EXPANDED%20CHURN"
    candidates = [("custom-view", f"{base_csv}&:customView={cv}"),
                  ("bare", base_csv)]
    prod_url = (CHURN_VIEW + "?Product%20Type%20(Broken%20Out)="
                "AIR,AIR/AWB,WIRELESS,NEW%20INTERNET")
    with cdp_pull._cdp_lock(label="b2b rep_boards probe-csv", log=log):
        cdp_pull._kill_ours()
        proc = cdp_pull._launch()
        try:
            with sync_playwright() as p:
                browser = None
                for attempt in range(10):
                    time.sleep(5)
                    try:
                        browser = p.chromium.connect_over_cdp(
                            "http://127.0.0.1:{}".format(cdp_pull.CDP_PORT))
                        break
                    except Exception:  # noqa: BLE001
                        if attempt == 9:
                            raise
                ctx = (browser.contexts[0] if browser.contexts
                       else browser.new_context())
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                tp._ensure_tableau_authenticated(page, verbose=False,
                                                 allow_form_login=True)
                for label, url in candidates:
                    try:
                        r = page.context.request.get(url, timeout=300_000)
                        body = r.body() or b""
                        log(f"[csv {label}] status={r.status} "
                            f"bytes={len(body):,}")
                        if r.status != 200 or len(body) < 200:
                            continue
                        rows = list(_csv.reader(io.StringIO(
                            body.decode("utf-8-sig", "replace"))))
                        hdr = [h.strip() for h in rows[0]]
                        log(f"[csv {label}] {len(rows)-1} rows, cols: {hdr}")
                        has = {k: [h for h in hdr if k in h.lower()]
                               for k in ("rep", "product", "day", "bucket")}
                        log(f"[csv {label}] rep-ish={has['rep']} "
                            f"product-ish={has['product']} "
                            f"day-ish={has['day']} bucket-ish={has['bucket']}")
                        for r2 in rows[1:6]:
                            log(f"[csv {label}]   {[str(c)[:24] for c in r2]}")
                    except Exception as ex:  # noqa: BLE001
                        log(f"[csv {label}] ERR {str(ex)[:200]}")
                # '1 Rep Churn' with the product members forced in the URL —
                # does the crosstab gain a product column?
                try:
                    dst = OUT_DIR / "probe_rep_churn_products.csv"
                    OUT_DIR.mkdir(parents=True, exist_ok=True)
                    download_crosstab_patchright(prod_url, CHURN_REP_SHEET,
                                                 dst, page=page,
                                                 verbose=False)
                    grid = compute._load_grid(dst)
                    hdr = [str(h or "").strip() for h in grid[0]]
                    log(f"[xtab +products] {len(grid)-1} rows, cols: {hdr}")
                    for r2 in grid[1:6]:
                        log(f"[xtab +products]   {[str(c)[:24] for c in r2]}")
                except Exception as ex:  # noqa: BLE001
                    log(f"[xtab +products] ERR {str(ex)[:200]}")
        finally:
            cdp_pull._kill_ours()
            try:
                proc.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
    _upload_diag(lines)
    print(f"probe-csv output -> {DIAG_TAB!r} ({len(lines)} line(s))",
          flush=True)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="b2b_metrics.rep_boards")
    ap.add_argument("--probe", action="store_true",
                    help="enumerate + download the churn view's worksheets; "
                         "geometry to the B2B Diag tab (read-only)")
    ap.add_argument("--probe-csv", action="store_true",
                    help="probe the CHURNRATES exports for rep x product "
                         "granularity (read-only)")
    ap.add_argument("--build", action="store_true",
                    help="pull both exports, render both boards, b64 them "
                         "into the B2B Shot tabs (preview flow)")
    ap.add_argument("--url", default="", help="probe a different view URL")
    args = ap.parse_args(argv)
    if args.probe:
        return probe(args.url)
    if args.probe_csv:
        return probe_csv()
    if args.build:
        return build()
    ap.error("pass --probe, --probe-csv or --build")
    return 2


if __name__ == "__main__":
    sys.exit(main())
