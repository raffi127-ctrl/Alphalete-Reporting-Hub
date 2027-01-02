"""Door sales with nothing in SaraPlus for days is said once, not every day."""
import datetime as dt
import json
import unittest
from unittest import mock

from automations.icd_alerts import post as P

DAY = dt.date(2027, 1, 1)


def _knocks(office, by_day):
    return [["head"]] + [[office, d, json.dumps([{"rep": "A", "sale": str(n)}]),
                          "[]", "1", ""] for d, n in by_day.items()]


def _relay(office, by_day):
    rows = [["head"]]
    for d, (checks, sales) in by_day.items():
        r = [""] * 11
        r[P.COL_OFFICE], r[P.COL_DAY] = office, d
        r[P.COL_RECORDS], r[P.COL_SALES] = json.dumps(checks), json.dumps(sales)
        rows.append(r)
    return rows


K = {"2026-12-29": 22, "2026-12-30": 23, "2026-12-31": 41}
NONE = {d: ({}, {}) for d in K}


class Book:
    def __init__(self, k, r):
        self.t = {P.KNOCKS_TAB: k, P.RELAY_TAB: r}

    def worksheet(self, name):
        return mock.Mock(get_all_values=lambda: self.t[name])


class Days(unittest.TestCase):
    def _n(self, k, r):
        return len(P.missing_sales_days("sahil", DAY, _knocks("sahil", k),
                                        _relay("sahil", r)))

    def test_three_selling_days_with_nothing(self):
        self.assertEqual(self._n(K, NONE), 3)

    def test_one_check_ends_the_run(self):
        self.assertEqual(self._n(K, dict(NONE, **{"2026-12-30": ({"A": 1}, {})})), 1)

    def test_one_sale_ends_the_run(self):
        self.assertEqual(self._n(K, dict(NONE, **{"2026-12-31": ({}, {"A": {"Int": 1}})})), 0)

    def test_a_day_saraplus_was_never_read_is_not_proof(self):
        self.assertEqual(self._n(K, {}), 0)

    def test_a_day_off_is_skipped(self):
        self.assertEqual(self._n(dict(K, **{"2026-12-30": 0}), NONE), 2)

    def test_another_office_does_not_count(self):
        self.assertEqual(P.missing_sales_days("ryan-att", DAY, _knocks("ryan", K),
                                              _relay("ryan-att", NONE)), [])


class Saying(unittest.TestCase):
    F = {"office": "omar", "stage": "sweep-empty"}

    def _say(self, threads, relay=NONE, day=DAY):
        with mock.patch.object(P, "_slack", return_value="1.1") as s:
            got = P._say_missing_sales(day, self.F, "Omar's Local Office", threads,
                                       Book(_knocks("omar", K), _relay("omar", relay)),
                                       log=lambda *_: None)
        return got, s

    def test_said_once_then_quiet_for_a_week(self):
        th = {}
        got, s = self._say(th)
        self.assertTrue(got)
        self.assertIn("86 sales at the door on 3 selling days (12/29 to 12/31)",
                      s.call_args[0][1])
        got, s = self._say(th, day=DAY + dt.timedelta(days=1))
        self.assertTrue(got)
        s.assert_not_called()

    def test_said_again_after_a_week(self):
        got, s = self._say({"_missing-sales|omar": "2026-12-25"})
        self.assertTrue(got)
        s.assert_called_once()

    def test_an_ordinary_empty_read_is_left_to_the_caller(self):
        got, s = self._say({}, relay=dict(NONE, **{"2026-12-31": ({"A": 2}, {})}))
        self.assertFalse(got)
        s.assert_not_called()

    def test_unreadable_tabs_post_as_before(self):
        bad = mock.Mock()
        bad.worksheet.side_effect = RuntimeError("quota")
        self.assertFalse(P._say_missing_sales(DAY, self.F, "S", {}, bad, log=lambda *_: None))

    def test_a_post_that_did_not_go_is_not_recorded(self):
        th = {}
        with mock.patch.object(P, "_slack", return_value=None):
            with self.assertRaises(RuntimeError):
                P._say_missing_sales(DAY, self.F, "S", th,
                                     Book(_knocks("omar", K), _relay("omar", NONE)),
                                     log=lambda *_: None)
        self.assertEqual(th, {})

    def test_sahil_is_never_flagged(self):
        """Megan, 2027-01-02: he does not answer. Not the post, and not the
        ordinary hiccup line either, even when the tabs cannot be read."""
        bad = mock.Mock()
        bad.worksheet.side_effect = RuntimeError("quota")
        for book in (Book(_knocks("sahil", K), _relay("sahil", NONE)), bad):
            with mock.patch.object(P, "_slack") as s:
                self.assertTrue(P._say_missing_sales(
                    DAY, {"office": "sahil", "stage": "sweep-empty"}, "S", {},
                    book, log=lambda *_: None))
            s.assert_not_called()


class OwnRowWins(unittest.TestCase):
    def test_ryans_sale_does_not_post_ryan_atts_quiet_day(self):
        f = {"office": "ryan-att", "stage": "sweep-empty", "local": "2026-12-31T20:50:00"}
        self.assertTrue(P.empty_read_is_a_quiet_day(f, {"ryan-att": 0, "ryan": 1}))


if __name__ == "__main__":
    unittest.main()
