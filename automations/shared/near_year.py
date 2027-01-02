"""A month/day with no year, read as the real date it means.

The sheets write '12/27' and 'WE 1.3' with no year. Stamping them with
today's year is right eleven months out of twelve and wrong at New Year: on
1/2/2027 'WE 12.27' became December 2027, and on 12/31/2026 '1/1' became
January 2026 (Country Sales Board and the captain boards showed 0, 2027-01-02).
"""
import datetime as dt
from typing import Optional


def near_date(month: int, day: int, near: dt.date, ahead: int = 60) -> Optional[dt.date]:
    """The latest month/day that is not more than `ahead` days after `near`.
    None when there is no such day (2/30, 13/1)."""
    limit = near + dt.timedelta(days=ahead)
    for year in (near.year + 1, near.year, near.year - 1):
        try:
            d = dt.date(year, int(month), int(day))
        except ValueError:
            continue
        if d <= limit:
            return d
    return None
