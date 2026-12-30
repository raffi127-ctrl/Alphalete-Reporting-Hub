"""Another job switching the ApplicantStream office costs a wait, not the audit."""
import unittest
from unittest import mock

from automations.reception_contacts_check import run as A
from automations.second_round_contacts.run import WrongOffice


class ReadAll(unittest.TestCase):
    def go(self, *effects):
        reads = [("r%d" % i, mock.Mock(side_effect=e)) for i, e in enumerate(effects)]
        with mock.patch.object(A.time, "sleep") as nap, \
             mock.patch.object(A, "walker_running", return_value=False):
            errors = A.read_all(mock.MagicMock(), reads)
        return errors, nap.call_count, [r.call_count for _w, r in reads]

    def test_wrong_office_is_read_again_after_one_wait(self):
        self.assertEqual(self.go([WrongOffice(), None], [WrongOffice(), None], [None]),
                         ([], 1, [2, 2, 1]))

    def test_still_wrong_is_reported(self):
        self.assertEqual(self.go([WrongOffice(), WrongOffice()], [None]),
                         (["r0: WrongOffice"], 1, [2, 1]))

    def test_other_errors_are_not_retried_and_do_not_stop_the_rest(self):
        self.assertEqual(self.go([ValueError()], [None]), (["r0: ValueError"], 0, [1, 1]))


class HourlyFeed(unittest.TestCase):
    def go(self, running, left=A.WALKER_WAIT_S):
        with mock.patch.object(A.time, "sleep") as nap, \
             mock.patch.object(A, "walker_running", side_effect=running):
            return A.wait_for_walker(left), nap.call_count

    def test_not_running_costs_nothing(self):
        self.assertEqual(self.go([False]), (A.WALKER_WAIT_S, 0))

    def test_waits_until_it_is_done(self):
        self.assertEqual(self.go([True, True, True, False, False]),
                         (A.WALKER_WAIT_S - 2 * A.WALKER_LOOK_S, 2))

    def test_gives_up_when_the_time_is_spent(self):
        self.assertEqual(self.go([True] * 9, left=2 * A.WALKER_LOOK_S), (0, 2))

    def test_the_wait_is_with_the_session_closed(self):
        order = []
        session = mock.MagicMock()
        session.return_value.__enter__.side_effect = lambda *a: order.append("open")
        session.return_value.__exit__.side_effect = lambda *a: order.append("close")
        with mock.patch.object(A.time, "sleep"), \
             mock.patch.object(A, "wait_for_walker", side_effect=lambda n: order.append("wait") or n):
            A.read_all(session, [("r", mock.Mock(side_effect=[WrongOffice(), None]))])
        self.assertEqual(order, ["wait", "open", "close", "wait", "open", "close"])


class ReadAppstream(unittest.TestCase):
    def test_both_offices_and_the_week_ahead_come_back(self):
        import datetime as dt
        a = {"first_name": "Ana", "last_name": "Diaz", "phone": "2145550101", "email": ""}
        tab = [mock.Mock(account=A.ACCOUNT, offices=["1", "2"])]
        calls = []

        def weeks(app, office, *_a):
            calls.append(office)
            if len(calls) == 1:
                raise WrongOffice()
            return [("x", dt.date(2026, 12, 27), a)]
        with mock.patch("automations.applicant_tracker.applicantstream.session"), \
             mock.patch("automations.second_round_contacts.roster.read", return_value=tab), \
             mock.patch("automations.second_round_contacts.run.read_weeks", side_effect=weeks), \
             mock.patch.object(A, "read_coming", return_value=[{"name": "B"}]), \
             mock.patch.object(A, "walker_running", return_value=False), \
             mock.patch.object(A.time, "sleep"):
            out, coming, errors = A.read_appstream(dt.date(2026, 12, 27), True)
        self.assertEqual((calls, len(out), len(coming), errors), (["1", "2", "1"], 2, 1, []))


if __name__ == "__main__":
    unittest.main()
