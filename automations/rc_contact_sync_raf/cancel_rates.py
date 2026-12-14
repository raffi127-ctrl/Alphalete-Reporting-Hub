"""Per-rep ATT-fiber ongoing cancel rate for the wrap-up posts.

Reuses automations.ongoing_cancel (the "🔁 Ongoing Cancel" report every office's
metrics post already runs) pointed at the shared ALL-OFFICE AllExpanded view, so
ONE pull covers every rep across every office. The rate is the latest
running-sum day per rep, verbatim ('8.0%'), keyed by the title-cased rep name —
which comes from the same ATTTRACKER workbook as the Order Log, so it lines up
with the reps in the post.

Fails OPEN: any trouble pulling/parsing returns {} and the post simply omits the
cancel % rather than failing or guessing a number.
"""
from __future__ import annotations

import os
from typing import Dict

from automations.shared.name_case import titlecase_name


def _latest_rates(parsed) -> Dict[tuple, str]:
    """{(owner, title-cased rep): newest rate} from a parsed crosstab."""
    days = parsed.get("days", []) or []
    out: Dict[tuple, str] = {}
    for row in parsed.get("rows", []) or []:
        rep = titlecase_name(row.get("rep", ""))
        if not rep:
            continue
        per_day = row.get("per_day", {}) or {}
        # newest day (days is newest-first) that has a value
        rate = next((per_day[d][0] for d in days
                     if d in per_day and per_day[d] and per_day[d][0]), None)
        if rate:
            out[(row.get("owner", ""), rep)] = rate.strip()
    return out


def fetch_map(log=print, every_office: bool = False) -> Dict[str, str]:
    """{title-cased rep name: latest cancel-rate string}. {} on any failure.

    `every_office`: also read the offices that still count upgrades
    (pull.KEEP_UPGRADES_OWNERS) from the unfiltered view, so a wrap-up says the
    same % as that office's Ongoing Cancel. If that second pull fails their reps
    are left out, never shown with the other number."""
    try:
        from automations.office_metrics.offices import ALL_OFFICE_CANCEL_VIEW
        os.environ["ONGOING_CANCEL_VIEW_URL"] = ALL_OFFICE_CANCEL_VIEW
        os.environ.pop("ONGOING_CANCEL_SLICE_OWNER", None)   # want every rep
        from automations.ongoing_cancel import pull as ocp
        rates = _latest_rates(ocp.parse(ocp.fetch_crosstab(), days=7))
        if every_office and ocp.KEEP_UPGRADES_OWNERS:
            rates = {k: v for k, v in rates.items() if not ocp.keeps_upgrades(k[0])}
            try:
                full = _latest_rates(ocp.parse(
                    ocp.fetch_crosstab(with_upgrades=True), days=7))
                rates.update({k: v for k, v in full.items()
                              if ocp.keeps_upgrades(k[0])})
            except Exception as e:                         # noqa: BLE001
                log("cancel rates: no with-upgrades pull (%s: %s) — %s omitted"
                    % (type(e).__name__, str(e)[:160],
                       ", ".join(ocp.KEEP_UPGRADES_OWNERS)))
        out = {rep: rate for (_owner, rep), rate in rates.items()}
        log("cancel rates: loaded %d rep(s) from the all-office view" % len(out))
        return out
    except Exception as e:                                 # noqa: BLE001
        log("cancel rates: could not load (%s: %s) — cancel %% omitted"
            % (type(e).__name__, str(e)[:160]))
        return {}
