"""python -m unittest automations.lucy_recordings_sheet.test_owner_second_rounds"""
import datetime as dt
import re
import unittest
from unittest import mock

from automations.lucy_recordings_sheet import owner_second_rounds as osr
from automations.lucy_recordings_sheet.run import norm

DAYS = [dt.date(2026, 12, 21), dt.date(2026, 12, 22)]


def one(held, total, owner="Ann", canon=norm):
    return osr.table([("Ann", ["1"])], {"1": total}, {"1": {"owner": owner, "held": held}}, canon)[0]


class TableTest(unittest.TestCase):
    def test_owner_and_afternoon_counts(self):
        held = [["Ann", True, "09:00"], ["Bob", False, "12:00"], ["Bob", False, "14:30"], ["Ann", True, ""]]
        self.assertEqual(one(held, 4), ["Ann", 2, 4, 0.5, 2, 0])

    def test_a_real_zero_is_a_zero(self):
        self.assertEqual(one([["Bob", False, "09:00"]], 1), ["Ann", 0, 1, 0.0, 0, 0])

    def test_an_office_that_marks_nobody_is_unknown_but_its_afternoon_is_known(self):
        self.assertEqual(one([["", False, "13:00"], ["", False, "09:00"]], 2), ["Ann", None, 2, None, 1, 2])

    def test_failed_read_or_no_owner_is_unknown(self):
        self.assertEqual(osr.table([("Ann", ["1"])], {"1": 2}, {"1": {"error": "x"}}, norm),
                         [["Ann", None, 2, None, None, 0]])
        self.assertEqual(one([], 2, owner=""), ["Ann", None, 2, None, None, 0])

    def test_another_spelling_counts_through_the_aliases(self):
        canon = lambda n: {"Ann Lee": "ann"}.get(n, norm(n))
        self.assertEqual(one([["Ann Lee", False, "09:00"]], 1, canon=canon)[1], 1)

    def test_most_first_unknown_last(self):
        raw = {"1": {"owner": "A", "held": [["B", False, ""]]}, "2": {"owner": "C", "held": [["C", True, ""]]},
               "3": {"owner": "D", "held": [["", False, ""]]}}
        rows = osr.table([("D", ["3"]), ("A", ["1"]), ("C", ["2"])], {"1": 1, "2": 1, "3": 1}, raw, norm)
        self.assertEqual([r[0] for r in rows], ["C", "A", "D"])


class OrgTest(unittest.TestCase):
    CONFIRMED = [{"sheet_tab": "Ann (Vz)", "as_owner": "Ann", "office_id": "1"},
                 {"sheet_tab": "Al", "as_owner": "Al", "office_id": "2"}]

    def org(self, owners, offices, owner_of, totals):
        return osr.org_owners(owners, offices, self.CONFIRMED, owner_of, totals, norm)

    def test_bot_owner_and_focus_report_owner_are_listed_once(self):
        self.assertEqual(self.org([{"id": "a", "name": "Annie"}], {"a": ["1"]}, {}, {"1": 3, "2": 4}),
                         [("Annie", ["1"]), ("Al", ["2"])])

    def test_a_moved_office_is_found_by_name(self):
        self.assertEqual(self.org([], {}, {"2": "Raf", "9": "Al"}, {"1": 1, "9": 5}),
                         [("Ann", ["1"]), ("Al", ["9"])])

    def test_never_takes_an_office_that_is_somebody_elses(self):
        self.assertEqual(self.org([{"id": "r", "name": "Raf"}], {}, {"2": "Raf"}, {"2": 4}), [("Al", ["2"])])

    def test_im_the_owner_prefix_is_dropped(self):
        self.assertEqual(self.org([{"id": "f", "name": "I'm the owner, Frank"}], {}, {"7": "Frank"}, {"7": 4}),
                         [("Frank", ["7"])])


class SectionTest(unittest.TestCase):
    def run_section(self, **kw):
        with mock.patch.object(osr, "fetch", **kw) as self.fetch, mock.patch.object(osr.time, "sleep"):
            return osr.section([{"id": "a", "name": "Ann"}, {"id": "b", "name": "Bo"}], {"a": ["1"], "b": ["2"]},
                               [], {}, {("2026-12-21", "1"): 1, ("2026-12-21", "2"): 1}, DAYS, norm, lambda m: None)

    def test_ownerville_down_leaves_the_chart_out_and_does_not_raise(self):
        for kw in ({"side_effect": RuntimeError("busy")},
                   {"return_value": {"1": {"error": "x"}, "2": {"error": "x"}}}):
            self.assertEqual(self.run_section(**kw), ("", False))
            self.assertEqual(self.fetch.call_count, 3)

    def test_a_failed_try_is_tried_again(self):
        good = {"owner": "Ann", "held": [["Ann", True, "09:00"]]}
        out, ok = self.run_section(side_effect=[RuntimeError("profile in use"), {"1": good, "2": good}])
        self.assertTrue(ok)
        self.assertIn("Ann", out)

    def test_an_empty_chart_is_never_drawn(self):
        self.assertEqual(osr.html([], DAYS), "")

    def test_no_access_is_not_a_failed_run_but_a_broken_read_is(self):
        good = {"owner": "Ann", "held": [["Ann", True, "09:00"]]}
        self.assertTrue(self.run_section(return_value={
            "1": good, "2": {"error": "Error: Not authorized for office 2."}})[1])
        self.assertFalse(self.run_section(return_value={"1": good, "2": {"error": "timeout"}})[1])

    def test_html_star_dash_and_escape(self):
        out = osr.html([["A & B", 2, 4, 0.5, 1, 1], ["Di", None, 3, None, 0, 3]], DAYS)
        for want in ("A &amp; B", ">2*<", ">—<", ">50%<"):
            self.assertIn(want, out)


class EmailOrderTest(unittest.TestCase):
    def test_owner_scorecard_is_the_first_chart(self):
        from automations.lucy_recordings_sheet import run
        with mock.patch("automations.org_sales_board.screenshot_email.send") as send, \
                mock.patch.object(run, "log"):
            run.send_email(["x@example.com"], "M", [], [["M", "Ann", 1, 2, 0.5, 8.0]], "x", False,
                           extra_html="NEW-STARTS",
                           top_html=osr.html([["Ann", 2, 4, 0.5, 1, 0]], DAYS))
        body = send.call_args[0][0].get_body(("html",)).get_content()
        at = [body.index(x) for x in ("Done by the Owner", "2nd Round Recordings", "NEW-STARTS")]
        self.assertEqual(at, sorted(at))


class ColumnsTest(unittest.TestCase):
    def test_columns_are_the_same_width_in_every_table(self):
        from automations.lucy_recordings_sheet.run import build_email_html, new_starts_html
        tables = [osr.html([["Ann", 2, 4, 0.5, 1, 0]], DAYS),
                  build_email_html("M", [], [["M", "Ann", 1, 2, 0.5, 8.0]], "x", False, {}, {}),
                  new_starts_html([["Ann", 20, 8, 0.4, 2.0, 0, 0]], ["2026-12-20"])]
        px = [[round(float(w) * full / 100) for w in re.findall(r'<th width="([\d.]+)%"', t)]
              for t, full in zip(tables, (osr.WIDTH_PX, 680, 680))]
        self.assertEqual(px, [[177] + [84] * 4, [177] + [84] * 6, [177] + [84] * 6])
        self.assertEqual([t.count("<th width=") for t in tables], [5, 7, 7])


if __name__ == "__main__":
    unittest.main()
