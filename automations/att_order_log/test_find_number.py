"""Offline checks for find_number (no Tableau). Made-up numbers only."""
import datetime as dt

from automations.att_order_log import find_number as F

GRID = [["Owner & Office", "Rep", "Customer  Name", "spe.TN"],
        ["OWNER", "REP A", "SHOP ONE", "(555) 010-0199"],
        ["OWNER", "REP A", "SHOP ONE", "5550100199"],
        ["OWNER", "REP B", "SHOP TWO", ""],
        ["", "", "", ""]]


def test_number_formats_match():
    n, phones, hits = F.search(GRID, F.needle_of("+1 555-010-0199"))
    assert (n, phones, len(hits)) == (3, 2, 2)
    assert hits[0]["Customer Name"] == "SHOP ONE"


def test_no_match_and_blank_phones_are_counted():
    assert F.search(GRID, "5550100100") == (3, 2, [])


def test_short_number_refused():
    try:
        F.needle_of("0199")
    except ValueError:
        return
    raise AssertionError("a 4-digit search should be refused")


def test_windows_cover_every_day_once():
    s, e = dt.date(2025, 12, 1), dt.date(2026, 6, 7)
    days = [a + dt.timedelta(days=i) for a, b in F.windows(s, e)
            for i in range((b - a).days + 1)]
    assert sorted(days) == [s + dt.timedelta(days=i) for i in range((e - s).days + 1)]


D2D = [["Owner Name", "Rep", "Customer Name", "sp.Customer Phone", "Order Number", "Install Date"],
       ["OWNER X", "REP C GP", "PERSON ONE", "555-010-0177", "99-000000000000001", ""],
       ["OWNER X", "REP D", "PERSON TWO", "", "99-000000000000002", "1/2/2027"]]


def test_d2d_order_number_prints_every_filled_column():
    _u, _s, show, phone = F.VIEWS["d2d"]
    n, phones, hits = F.search(D2D, F.needle_of("99-000000000000001"), show, phone)
    assert (n, phones, len(hits)) == (2, 1, 1)
    assert hits[0] == {"Owner Name": "OWNER X", "Rep": "REP C GP", "Customer Name": "PERSON ONE",
                       "sp.Customer Phone": "555-010-0177", "Order Number": "99-000000000000001"}


def test_paid_view_is_the_activation_date_log():
    assert "117748c0" in F.VIEWS["d2d-paid"][0] and F.VIEWS["d2d-paid"][2] is None


def test_b2b_view_still_default():
    assert F.VIEWS["b2b"][1] == "Order Log" and F.VIEWS["b2b"][2] == F.SHOW


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
