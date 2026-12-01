"""HTTP-based Tableau view downloader — bypasses the Crosstab dialog UI.

Tableau Cloud exposes a direct CSV-export URL for any view:
  https://us-east-1.online.tableau.com/t/{site}/views/{workbook}/{view}.csv

A GET on that URL returns the view's data as a regular CSV file IF the
caller is authenticated. We piggyback on the auth state of the debug-port
Chrome (which the user is logged into via SSO) by lifting its session
cookies and reusing them on the requests session.

Why this exists: the UI-driven download_crosstab() function in
opt_phase.py works for most Tableau views but FAILS for a specific
class (Activation Rates, Weekly Metrics, Lead Penetration, etc.) where
Tableau's React layer ignores synthetic thumbnail clicks — even
page.mouse.click() with real coords. Diagnosed exhaustively 2026-05-21.
The HTTP path doesn't trigger any of that UI machinery, so it works for
the views the UI path can't.

PAT auth was explored but disabled by the site admin. Session cookies
are sufficient for the GET endpoints we need.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
from pathlib import Path
from typing import Dict, List, Optional

import requests
from patchright.sync_api import sync_playwright

from automations.recruiting_report import fetch_office
from automations.recruiting_report.opt_phase import (
    _find_tableau_page,
    _reauth_tableau,
)

TABLEAU_BASE = "https://us-east-1.online.tableau.com"
TABLEAU_SITE = "sci"


def _grab_session() -> requests.Session:
    """Build a requests.Session pre-loaded with Tableau SSO cookies.

    Repointed 2026-07-01 to the PATCHRIGHT tableau session — the old CDP debug
    Chrome on :9222 no longer runs on the mini, so connect_over_cdp failed
    ("retrieving websocket url from http://localhost:9222"). Production callers
    (opt_nds) already pass their own patchright session via
    requests_session_from_page(page); this fallback now uses the same source, so
    a caller that omits `session` no longer hits the dead CDP path."""
    from automations.shared.tableau_patchright import (
        tableau_session, requests_session_from_page,
    )
    with tableau_session(verbose=False) as page:
        return requests_session_from_page(page)


def download_view_csv(workbook: str, view: str, out_path: Path,
                      session: Optional[requests.Session] = None,
                      timeout: int = 120,
                      params: Optional[Dict[str, str]] = None) -> Path:
    """GET the .csv export of a Tableau view + save it to disk.
    `workbook` and `view` are the URL slugs (e.g. 'DropshipV_2' and
    'ACTIVATIONRATES'). Reuses `session` if provided; otherwise grabs
    a fresh one from the debug Chrome.

    `params` (e.g. {'Min Date': '2026-05-11', 'Max Date': '2026-05-17'})
    are passed as query params to pin the view's date filter — the .csv
    endpoint honors them the same way the dashboard URL does."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    s = session or _grab_session()
    url = f"{TABLEAU_BASE}/t/{TABLEAU_SITE}/views/{workbook}/{view}.csv"
    r = s.get(url, params=params or {}, allow_redirects=True, timeout=timeout)
    # Access ledger (Megan 2026-08-17) — this HTTP path bypasses the patchright
    # chokepoint, so it has to report itself or the census undercounts.
    try:
        from automations.shared import tableau_ledger
        tableau_ledger.record(url, sheet=view, kind="http_csv",
                              extra=json.dumps(params or {}, sort_keys=True),
                              ok=(r.status_code == 200))
    except Exception:
        pass
    if r.status_code != 200:
        raise RuntimeError(
            f"Tableau CSV download failed for {workbook}/{view}: "
            f"HTTP {r.status_code} ({len(r.content)} bytes)")
    ct = (r.headers.get("content-type") or "").lower()
    if "csv" not in ct:
        raise RuntimeError(
            f"Tableau CSV download returned unexpected content-type "
            f"{ct!r} for {workbook}/{view}")
    out_path.write_bytes(r.content)
    # SCI's 12/1/26 Order Log layout -> old column names too (no-op otherwise).
    from automations.shared import order_log_columns
    order_log_columns.translate_file(out_path)
    # Freshness gate (2026-08-17). This HTTP path bypasses the patchright
    # chokepoint where the shared check lives, exactly as it bypassed the access
    # ledger above — so a view pulled this way would have been the one blind spot
    # in "every stale pull is heard". opt_je / opt_nds ride this.
    try:
        from automations.shared import tableau_freshness
        tableau_freshness.check_export(out_path, view_url=url, sheet=view,
                                       needs=_pinned_needs(params))
    except Exception:
        pass
    return out_path


def _pinned_needs(params: Optional[Dict[str, str]],
                  today: Optional[dt.date] = None) -> Optional[dt.date]:
    """The date a week-pinned pull can reach at most: its 'Max Date'. A pull
    pinned to Mon 9/14..Sun 9/20 and judged on Tue 9/22 has 9/20 as its
    newest row BY DESIGN — the daily bar ('needs 9/21') opened a false stale
    thread on DropshipV_2/SARAPLUSSALESSUMMARYBYDAY (2026-09-22). Only ever
    loosens: a Max Date at or past the daily bar returns None (default bar)."""
    raw = (params or {}).get("Max Date")
    if not raw:
        return None
    try:
        pinned = dt.date.fromisoformat(str(raw)[:10])
    except ValueError:
        return None
    from automations.shared.tableau_freshness import DEFAULT_MAX_DAYS_BEHIND
    today = today or dt.date.today()
    if pinned < today - dt.timedelta(days=DEFAULT_MAX_DAYS_BEHIND):
        return pinned
    return None


def parse_csv(path: Path) -> List[List[str]]:
    """Parse a Tableau-exported CSV — comma-delimited, ISO-8859-1
    encoded (Tableau Cloud's quirk). Returns rows."""
    if not path.exists() or path.stat().st_size == 0:
        return []
    text = path.read_text(encoding="iso-8859-1", errors="replace")
    return list(csv.reader(io.StringIO(text)))


def _norm_owner(s: str) -> str:
    """Same normalizer as opt_nds._norm_owner — strip [city, state]
    suffix, lowercase, collapse whitespace."""
    import re
    s = (s or "").strip()
    s = re.split(r"[\[\n]", s, maxsplit=1)[0].strip()
    return " ".join(s.lower().split())


def col_idx(header: List[str], label: str) -> Optional[int]:
    """Find column index by header text (case-insensitive, whitespace-
    trimmed). Returns None if not found."""
    target = " ".join((label or "").lower().split())
    for i, h in enumerate(header):
        if " ".join((h or "").lower().split()) == target:
            return i
    return None


# ------------------------------------------------------- per-view parsers


def parse_activation(path: Path,
                     bucket: str = "60+ Days") -> Dict[str, str]:
    """{normalized owner: 'Activation Rate' for the given bucket} from
    the Activation Rates CSV. Bucket defaults to '60+ Days' since
    that's the metric we map to 'Activation % by Week'."""
    rows = parse_csv(path)
    if not rows:
        return {}
    header = rows[0]
    owner_i = col_idx(header, "Owner & Office")
    bucket_i = col_idx(header, "Sales Date Bucket")
    rate_i = col_idx(header, "Activation Rate")
    if owner_i is None or bucket_i is None or rate_i is None:
        return {}
    out: Dict[str, str] = {}
    for r in rows[1:]:
        if len(r) <= max(owner_i, bucket_i, rate_i):
            continue
        if (r[bucket_i] or "").strip() != bucket:
            continue
        owner = _norm_owner(r[owner_i])
        if owner:
            out[owner] = (r[rate_i] or "").strip()
    return out


def parse_weekly_metrics_cancel(path: Path) -> Dict[str, str]:
    """{normalized owner: '0-30 Day Cancel Rate 4wk avg'} from the NDS
    Weekly Metrics CSV. The CSV is in long format (Measure Names /
    Measure Values per row); we filter to the Cancel Fraud Review %
    measure."""
    rows = parse_csv(path)
    if not rows:
        return {}
    header = rows[0]
    owner_i = col_idx(header, "Owner & Office")
    measure_i = col_idx(header, "Measure Names")
    value_i = col_idx(header, "Measure Values")
    if owner_i is None or measure_i is None or value_i is None:
        return {}
    out: Dict[str, str] = {}
    target = "cancel fraud review"   # looser match — exact label tbd
    for r in rows[1:]:
        if len(r) <= max(owner_i, measure_i, value_i):
            continue
        m = (r[measure_i] or "").strip().lower()
        if target not in m:
            continue
        owner = _norm_owner(r[owner_i])
        if owner:
            out[owner] = (r[value_i] or "").strip()
    return out


def parse_weekly_metrics_office(path: Path) -> Dict[str, Dict[str, str]]:
    """{normalized owner: {'Next Up %': '12.99%', 'Extra/Premium %': '...'}}
    from the same NDS Weekly Metrics CSV the cancel rate reads.

    Sara Plus is the primary source for those two rows, but it only carries our
    own org — 14 of the 47 owners on the NDS tracker (measured 2026-09-22) — so
    every owner outside it had both rows blank on the NDS Program - Focus
    Report. Eve found this view holds them for 58 owners: "next up y extra
    premium tambien se podrian sacar de ... NDS Weekly Metrics(Rep)".

    The export is per REP, plus ONE row per owner whose Rep Name is literally
    'All' — the office's own figure, and the only row read here. (The cancel
    parser above takes whatever row comes last instead; that lands on 'All'
    because Tableau sorts it last, which is luck, not a rule. Don't copy it.)

    Values arrive as fractions (0.129870130) and are formatted the way the Sara
    path formats them, so one tab can never show a fraction in one row and a
    percent in the next.
    """
    rows = parse_csv(path)
    if not rows:
        return {}
    header = rows[0]
    owner_i = col_idx(header, "Owner & Office")
    rep_i = col_idx(header, "Rep Name")
    measure_i = col_idx(header, "Measure Names")
    value_i = col_idx(header, "Measure Values")
    if None in (owner_i, rep_i, measure_i, value_i):
        return {}
    # sheet row label -> substring of the Tableau measure name (which carries a
    # trailing dot: 'Next Up %.', 'Extra&Premium %.')
    wanted = {"next up %": "Next Up %", "extra&premium %": "Extra/Premium %"}
    out: Dict[str, Dict[str, str]] = {}
    for r in rows[1:]:
        if len(r) <= max(owner_i, rep_i, measure_i, value_i):
            continue
        if (r[rep_i] or "").strip().lower() != "all":
            continue
        label = wanted.get((r[measure_i] or "").strip().lower().rstrip("."))
        if not label:
            continue
        try:
            value = float(str(r[value_i]).replace(",", "").strip())
        except (ValueError, TypeError):
            continue
        owner = _norm_owner(r[owner_i])
        if owner:
            out.setdefault(owner, {})[label] = f"{value:.2%}"
    return out


def parse_lead_penetration(path: Path) -> Dict[str, int]:
    """{normalized owner: total Lead Count summed across all rows}.
    Each ICD has multiple rows (one per Customer Zip). We sum to get
    the per-ICD total."""
    rows = parse_csv(path)
    if not rows:
        return {}
    header = rows[0]
    owner_i = col_idx(header, "ICD Owner Name")
    measure_i = col_idx(header, "Measure Names")
    value_i = col_idx(header, "Measure Values")
    if owner_i is None or measure_i is None or value_i is None:
        return {}
    totals: Dict[str, int] = {}
    target = "lead count"
    for r in rows[1:]:
        if len(r) <= max(owner_i, measure_i, value_i):
            continue
        m = (r[measure_i] or "").strip().lower()
        if target not in m:
            continue
        owner = _norm_owner(r[owner_i])
        try:
            val = int(float((r[value_i] or "0").replace(",", "")))
        except ValueError:
            continue
        if owner:
            totals[owner] = totals.get(owner, 0) + val
    return totals


def parse_sara_plus_byday(path: Path,
                          metrics: Optional[List[str]] = None
                          ) -> Dict[str, Dict[str, int]]:
    """Parse SARAPLUSSALESSUMMARYBYDAY: {normalized owner: {metric: total}}.

    The CSV is long-format with one row per (owner, metric, day). We sum
    across all days in the file to get the week-to-date total per metric
    per rep. Tableau exports only the currently-filtered week (Sales Week
    = This Week on the dashboard), so this naturally scopes to the
    current week.

    Confirmed columns (2026-05-21): ICD Owner Name | Measure Names |
    Order Date | Owner & Office | Measure Values. 361 rows for a
    mid-week pull (5 metrics × 6+ reps × 4-5 days).

    `metrics` filter is case-insensitive against Measure Names. Default
    keeps all five (ATV/DTV/Internet/AIA/Wireless Lines)."""
    rows = parse_csv(path)
    if not rows:
        return {}
    header = rows[0]
    owner_i = col_idx(header, "ICD Owner Name")
    measure_i = col_idx(header, "Measure Names")
    value_i = col_idx(header, "Measure Values")
    if owner_i is None or measure_i is None or value_i is None:
        return {}
    wanted = None
    if metrics is not None:
        wanted = {m.strip().lower() for m in metrics}
    out: Dict[str, Dict[str, int]] = {}
    for r in rows[1:]:
        if len(r) <= max(owner_i, measure_i, value_i):
            continue
        owner = _norm_owner(r[owner_i])
        metric = (r[measure_i] or "").strip()
        if not owner or not metric:
            continue
        if wanted is not None and metric.lower() not in wanted:
            continue
        try:
            val = int(float((r[value_i] or "0").replace(",", "")))
        except ValueError:
            continue
        bucket = out.setdefault(owner, {})
        bucket[metric] = bucket.get(metric, 0) + val
    return out
