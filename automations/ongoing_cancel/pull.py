"""Pull the Internet Cancel Rates (Daily) Crosstab from the RafExpanded custom view."""
from __future__ import annotations

import csv
import os
import tempfile
from pathlib import Path
from typing import Optional

from automations.shared.tableau_patchright import download_crosstab_patchright

# Default = Raf's RafExpanded; override via ONGOING_CANCEL_VIEW_URL (e.g.
# Rashad's RashadExpanded) so the same pull serves any owner's cancel-rate view.
VIEW_URL = os.environ.get("ONGOING_CANCEL_VIEW_URL") or (
    "https://us-east-1.online.tableau.com/#/site/sci/views/"
    "CancelRatesRunningSumRaf/InternetCancelRatesDoD/"
    "d54dda09-87e8-44c3-a8a9-a9cdbabf062a/RafExpanded?:iid=1"
)
WORKSHEET = "Internet Cancel Rates (Daily)"
RATE_METRIC = "Internet Cancel Rates Running Sum along sp.Order Date"
# The two summable count measures behind the rate (running sums along Order Date).
# Used by the office slice: office rate = sum(cancels)/sum(sales) — the rate itself
# can't be averaged, but these counts sum cleanly (same trick as churn).
CANCELS_METRIC = "Running Sum of Canceled Internet Orders along sp.Order Date"
SALES_METRIC = "Running Sum of Internet Sales along sp.Order Date"


def _num(v: str):
    v = (v or "").strip().replace(",", "")
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


# New internet only, upgrades out (Dylan 2026-12-13): the view counts every
# internet sale, so its rate read lower than the Metrics tab's "0-30 day New
# Internet cancel rate". The view has no product dropdown, but takes the field
# as a URL filter.
NEW_INTERNET_FILTER = "Product%20Type%20(Broken%20Out)=NEW%20INTERNET"

# Offices that still count upgrades. Empty: Oren's (Jean's cancels) kept them
# 2026-12-13 -> 12-21, then Raf + Dylan OK'd new internet only (#omnia-sales,
# 2026-12-21). Add an owner here to keep their upgrades in again.
KEEP_UPGRADES_OWNERS: tuple = ()


def keeps_upgrades(owner: str) -> bool:
    return (owner or "").strip().upper() in {o.upper() for o in KEEP_UPGRADES_OWNERS}


def new_internet_only(url: str) -> str:
    """`url` narrowed to new internet. Only this D2D workbook: the B2B probe
    borrows this module with a view of its own, which is left alone."""
    if "CancelRatesRunningSumRaf/" not in url or NEW_INTERNET_FILTER in url:
        return url
    return url + ("&" if "?" in url else "?") + NEW_INTERNET_FILTER


def fetch_crosstab(out_path: Optional[Path] = None, verbose: bool = False,
                   with_upgrades: Optional[bool] = None) -> Path:
    """`with_upgrades` None = decided by the office being sliced."""
    out_path = out_path or Path(tempfile.gettempdir()) / "ongoing_cancel.csv"
    if with_upgrades is None:
        with_upgrades = keeps_upgrades(os.environ.get("ONGOING_CANCEL_SLICE_OWNER", ""))
    url = VIEW_URL if with_upgrades else new_internet_only(VIEW_URL)
    download_crosstab_patchright(url, WORKSHEET, out_path, verbose=verbose)
    return out_path


def parse(path: Path, days: int = 7) -> dict:
    """Parse the Crosstab into:
      {
        "days": ['05/26/2026', '05/25/2026', ...],   # newest-first, len=days
        "rows": [
          {"owner": "Rafael Hidalgo", "rep": "Aya Al-Khafaji",
           "per_day": {"05/26/2026": ("0.0%", "Green"), ...}},
          ...
        ],
        "grand_total_per_day": {"05/26/2026": "7.2%", ...},
        # cancels/sales behind each rate (Dylan 2026-11-24: "1/10" next to 10%)
        # — {(owner, rep) | "Grand Total": {day: (cancels, sales)}}
        "counts": {...},
      }
    Per-day color is whichever Green/Yellow row had a value for that date.
    """
    with open(path, "r", encoding="utf-16-le") as f:
        rows = list(csv.reader(f, delimiter="\t"))
    header = [h.lstrip("﻿").strip() for h in rows[0]]
    owner_i = header.index("Owner Name")
    rep_i = header.index("Rep")
    color_i = header.index("Internet Cancel Color (Running Sum)")
    metric_i = color_i + 1
    date_cols = header[metric_i + 1:]
    target_days = date_cols[:days]

    # SLICE MODE (office_metrics, opt-in): ONGOING_CANCEL_SLICE_OWNER points
    # fetch_crosstab at the ALL-OFFICE view (AllExpanded) and this keeps only that
    # office's rows, then RECOMPUTES the office rate from its reps' summed counts
    # (cancels/sales) — the all-office view has one combined Grand Total, and the
    # rate can't be averaged, but the counts sum cleanly. Unset = the original
    # per-office-view behaviour, byte-identical.
    slice_owner = os.environ.get("ONGOING_CANCEL_SLICE_OWNER", "").strip()

    grand_totals: dict = {}
    by_rep: dict = {}
    office_cancels: dict = {}          # slice: day -> summed cancels
    office_sales: dict = {}            # slice: day -> summed sales
    counts: dict = {}                  # (owner, rep) | "Grand Total" -> {day: [c, s]}
    for r in rows[1:]:
        if len(r) <= metric_i:
            continue
        owner = (r[owner_i] or "").strip()
        rep = (r[rep_i] or "").strip()
        color = (r[color_i] or "").strip()
        metric = (r[metric_i] or "").strip()

        if slice_owner and owner.upper() != slice_owner.upper():
            continue                   # slicing: keep only this office's rows

        if metric == RATE_METRIC:
            if owner == "Grand Total":
                for di, day in enumerate(target_days, start=metric_i + 1):
                    if di < len(r) and r[di].strip():
                        grand_totals[day] = r[di].strip()
                continue
            if not rep or rep == "Total":
                continue
            key = (owner, rep)
            slot = by_rep.setdefault(key, {})
            for day in target_days:
                di = header.index(day)
                if di >= len(r):
                    continue
                val = (r[di] or "").strip()
                if not val:
                    continue
                slot[day] = (val, color)
        elif metric in (CANCELS_METRIC, SALES_METRIC):
            slot_i = 0 if metric == CANCELS_METRIC else 1
            if owner == "Grand Total":
                ckey = "Grand Total"
            elif not rep or rep == "Total":
                continue               # sum only real reps → recompute the total
            else:
                ckey = (owner, rep)
            cslot = counts.setdefault(ckey, {})
            bucket = office_cancels if metric == CANCELS_METRIC else office_sales
            for day in target_days:
                di = header.index(day)
                if di >= len(r):
                    continue
                n = _num(r[di])
                if n is None:
                    continue
                cslot.setdefault(day, [None, None])[slot_i] = n
                if slice_owner and ckey != "Grand Total":
                    bucket[day] = bucket.get(day, 0.0) + n

    if slice_owner:                    # recompute the office total: cancels/sales
        grand_totals = {}
        for day in target_days:
            sales = office_sales.get(day)
            if sales:
                grand_totals[day] = f"{office_cancels.get(day, 0.0) / sales * 100:.1f}%"
        counts["Grand Total"] = {
            d: [office_cancels.get(d, 0.0), office_sales[d]]
            for d in target_days if office_sales.get(d)
        }

    sorted_keys = sorted(by_rep.keys(), key=lambda k: (k[0].lower(), k[1].lower()))
    return {
        "days": target_days,
        "rows": [
            {"owner": o, "rep": rep, "per_day": by_rep[(o, rep)]}
            for (o, rep) in sorted_keys
        ],
        "grand_total_per_day": grand_totals,
        "counts": counts,
    }
