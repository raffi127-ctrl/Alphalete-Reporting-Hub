"""The Office Access list is read whole, not just its first 100 rows.

2026-12-23: the account passed 100 offices, the table's biggest page is 100,
and Natalia Gwarda ("Zora Industries", last by name) was announced as LOST
while her access was never touched.

    python -m unittest automations.knocks_access_watch.test_all_pages
"""
import unittest

from automations.knocks_access_watch import audit as A


class _Loc:
    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    first = property(lambda self: self)

    def wait_for(self, **_k):
        pass

    def locator(self, sel):
        return _Loc(self.page, self.sel + " " + sel)

    def all(self):
        p = self.page
        if self.sel.endswith("option"):
            return [_Opt(v) for v in ("10", "25", "50", "100")]
        if self.sel.endswith("tbody tr"):
            return [_Row(r) for r in p.offices[p.at:p.at + p.size]]
        return []

    def select_option(self, value):
        self.page.size = int(value)

    def click(self, **_k):
        if not self.page.stuck:
            self.page.at += self.page.size

    def inner_text(self, **_k):
        p = self.page
        if not p.footer:
            raise RuntimeError("no footer")
        return "Showing %d to %d of %d entries" % (
            p.at + 1, min(p.at + p.size, len(p.offices)), len(p.offices))


class _Opt:
    def __init__(self, v):
        self.v = v

    def get_attribute(self, _n):
        return self.v


class _Cell:
    def __init__(self, t):
        self.t = t

    def inner_text(self):
        return self.t


class _Row:
    def __init__(self, cells):
        self.cells = cells

    def locator(self, _sel):
        return self

    def all(self):
        return [_Cell(c) for c in self.cells]


class _Page:
    def __init__(self, n, stuck=False, footer=True):
        self.offices = [(str(i), "Office %03d" % i, "Owner %03d" % i) for i in range(n)]
        self.at, self.size, self.stuck, self.footer = 0, 25, stuck, footer
        self.url = ""

    def goto(self, url, **_k):
        self.url = url if "rqst=" in url else url + "?rqst=ABC123"

    def locator(self, sel):
        return _Loc(self, sel)

    def wait_for_function(self, *_a, **_k):
        pass

    def wait_for_timeout(self, _ms):
        pass


class ReadsEveryPage(unittest.TestCase):
    def test_office_past_the_100th_is_read(self):
        rows = A.read_office_access(_Page(123))
        self.assertEqual(len(rows), 123)
        self.assertEqual(rows[-1][2], "Owner 122")
        self.assertEqual(len({r[0] for r in rows}), 123)

    def test_one_page_and_a_small_login_still_read(self):
        self.assertEqual(len(A.read_office_access(_Page(100))), 100)
        self.assertEqual(len(A.read_office_access(_Page(18))), 18)

    def test_a_page_that_never_turns_raises_instead_of_losing_offices(self):
        with self.assertRaises(RuntimeError):
            A.read_office_access(_Page(123, stuck=True))

    def test_short_read_without_a_footer_still_raises(self):
        with self.assertRaises(RuntimeError):
            A.read_office_access(_Page(20, footer=False))


if __name__ == "__main__":
    unittest.main()
