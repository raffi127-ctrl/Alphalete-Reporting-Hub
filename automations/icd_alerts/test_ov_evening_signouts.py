"""OwnerVille signs everybody out in the evening; that is not 40 alerts.

    python -m unittest automations.icd_alerts.test_ov_evening_signouts
"""
import datetime as dt
import unittest
from unittest import mock

from automations.icd_alerts import post as P

NOW = dt.datetime.now().replace(hour=21, minute=20, second=0, microsecond=0)
DROP = "KnocksProblem: Signed in to OwnerVille but it did not open a working session."
ECHO = "KnocksProblem: The last OwnerVille sign-in failed; Lucy will try once more after 20:42."


def ago(m):
    return (NOW - dt.timedelta(minutes=m)).strftime("%m/%d/%Y %H:%M:%S")


def fault(summary, first, last, office="kash", count=3):
    return {"office": office, "stage": "knocks", "summary": summary,
            "count": str(count), "first": ago(first), "last": ago(last),
            "detail": "", "platform": "", "local": "", "rownum": 5}


class WhenItIsSaid(unittest.TestCase):
    def since(self, faults, good=None):
        at = {} if good is None else {"kash": NOW - dt.timedelta(minutes=good)}
        return P.ov_out_since("kash", faults, lambda: at, NOW)

    def test_inside_the_hour_it_is_held(self):
        self.assertIsNone(self.since([fault(DROP, 50, 50), fault(ECHO, 48, 2)]))

    def test_still_out_after_the_retry_is_said(self):
        self.assertIsNotNone(self.since([fault(DROP, 95, 30), fault(ECHO, 90, 2)]))

    def test_a_good_read_in_between_starts_the_clock_again(self):
        self.assertIsNone(self.since([fault(DROP, 95, 20), fault(ECHO, 90, 2)], good=40))

    def test_back_in_is_never_said(self):
        self.assertIsNone(self.since([fault(DROP, 200, 150), fault(ECHO, 190, 100)]))

    def test_an_unreadable_clock_or_tab_hides_nothing(self):
        f = fault(DROP, 95, 2)
        self.assertIsNotNone(P.ov_out_since("kash", [f], lambda: None, NOW))
        self.assertIsNotNone(P.ov_out_since("kash", [dict(f, first="?")], lambda: {}, NOW))

    def test_other_ownerville_trouble_is_untouched(self):
        self.assertFalse(P.ov_signin_fault(fault("TimeoutError: Page.goto", 9, 1)))


class OneLinePerOffice(unittest.TestCase):
    def run_it(self, faults, threads):
        book = mock.Mock(**{"worksheet.return_value": mock.Mock(
            **{"get_all_values.return_value": [["h"]]})})
        clock = mock.Mock(wraps=dt.datetime)
        clock.now.return_value = NOW
        with mock.patch.object(P, "open_faults", return_value=faults), \
             mock.patch.object(P, "_fault_said", return_value=False), \
             mock.patch.object(P, "_fault_threads", return_value=threads), \
             mock.patch.object(P, "FAULT_THREADS_PATH", mock.MagicMock()), \
             mock.patch.object(P, "ask_office_to_sign_in"), \
             mock.patch.object(P.dt, "datetime", clock), \
             mock.patch.object(P, "_slack", return_value="1.1") as said:
            P.notify_faults(NOW.date(), send=True, book=book, log=lambda *_: None)
        return [c.args[1] for c in said.call_args_list if ":turtle:" in c.args[1]]

    def test_three_rows_one_line_and_not_again(self):
        rows = [fault(DROP, 95, 30), fault(ECHO, 90, 40), fault(ECHO.replace("42", "59"), 28, 1)]
        threads = {}
        self.assertEqual(len(self.run_it(rows, threads)), 1)
        self.assertEqual(len(self.run_it(rows, threads)), 0)

    def test_a_short_drop_says_nothing(self):
        self.assertEqual(self.run_it([fault(DROP, 40, 40), fault(ECHO, 38, 1)], {}), [])


if __name__ == "__main__":
    unittest.main()
