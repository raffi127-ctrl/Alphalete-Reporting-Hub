"""Fill days MISSING from an office's knocks history ('Knocks Daily').

WHY (Eve, 2026-12-22): Nigel Marshall's reps moved to NDS and his office was
still read under AT&T, so every day from 12/07 came back empty and was never
written. Once the campaign is right in knocks_pull.CAMPAIGN_OVERRIDES, this
reads those days again and writes the ones that are not on the tab.

It only ADDS days. A day already on the tab is left exactly as it is
(knocks_log.append_days refuses it), and today is refused: it is not over.
No Slack, no text. DRY RUN unless --apply.

    python -m automations.icd_sales_board.knocks_fill_days --office "Nigel Marshall" --from 2026-12-07 --to 2026-12-21
    ... --apply
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys


def day_list(first: dt.date, last: dt.date, today: dt.date) -> list:
    """first..last, never today or later. Sundays stay in: some reps knock."""
    last = min(last, today - dt.timedelta(days=1))
    return [first + dt.timedelta(days=i) for i in range((last - first).days + 1)]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--office", required=True, help="the owner's OwnerVille name")
    ap.add_argument("--from", dest="first", required=True, type=dt.date.fromisoformat)
    ap.add_argument("--to", dest="last", required=True, type=dt.date.fromisoformat)
    ap.add_argument("--apply", action="store_true", help="write the missing days")
    a = ap.parse_args(argv)

    from automations.icd_sales_board import knocks_log as KL
    from automations.knocks_request import service
    from automations.rashad_metrics.knocks_pull import (
        campaign_for_office, pull_offices_days)

    days = day_list(a.first, a.last, service.central_today())
    if not days:
        print("no finished days in that range")
        return 1
    office = service.resolve_office(a.office)
    print("%s, campaign %s, %s .. %s" % (
        office, campaign_for_office(office), days[0], days[-1]))
    _name, by_day, err = pull_offices_days([(office, days)], verbose=False)[0]
    if err is not None:
        print("PULL FAILED: %s: %s" % (type(err).__name__, str(err)[:300]))
        return 1
    entries = [(d, office, by_day.get(d) or []) for d in days]
    if not a.apply:
        for d, _o, rows in entries:
            on = KL.already_logged(d, office) if rows else False
            print("  %s: %d rep(s)%s" % (d, len(rows), " - already on the tab" if on else ""))
        print("DRY RUN - nothing written")
        return 0
    kept: list = []
    n = KL.append_days(entries, kept=kept)
    for d, _o, rows in entries:
        if rows:
            service.save_rows(office, d, rows)      # this Lucy's week-so-far board
    print("SUMMARY %s: %d day(s) added, %d row(s): %s" % (
        office, len(kept), n, ", ".join(str(d) for d, _ in kept) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
