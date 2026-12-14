"""python -m automations.nds_metrics.test_new_starts"""
import datetime as dt

from automations.nds_metrics.new_starts import starts_for_week, week_of

GRID = [
    ["Status", "Campaign", "Name", "Orientation Date"],
    ["Active", "NDS", "Zed Last", "12/16/2026"],
    ["Active", "NDS", "Amy First", "12/14/2026"],
    ["Active", "VERIZON", "Not Nds", "12/14/2026"],
    ["Active", "NDS", "Next Week", "12/21/2026"],
    ["Active", "NDS", "Last Week", "12/13/2026"],
    ["Active", "nds", "Lower Case", "12/20/26"],
    ["Active", "NDS", "", "12/15/2026"],
]


def test():
    assert week_of(dt.date(2026, 12, 16)) == (dt.date(2026, 12, 14), dt.date(2026, 12, 20))
    got = starts_for_week(GRID, dt.date(2026, 12, 14))
    assert got == [("Amy First", dt.date(2026, 12, 14)),
                   ("Zed Last", dt.date(2026, 12, 16)),
                   ("Lower Case", dt.date(2026, 12, 20))], got
    try:
        starts_for_week([["Name", "Campaign"]], dt.date(2026, 12, 14))
        raise AssertionError("missing column accepted")
    except RuntimeError:
        pass
    print("ok")


if __name__ == "__main__":
    test()
