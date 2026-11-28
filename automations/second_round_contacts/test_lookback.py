"""Eve 2026-11-28: the adds always look back a month, and a removal can come
back for a month."""
import datetime as dt
import unittest
from unittest import mock

from automations.second_round_contacts import config as C
from automations.second_round_contacts import rules
from automations.second_round_contacts import run as RUN
from automations.second_round_contacts import state as S

T = dt.date(2026, 11, 28)


def person(first, phone):
    return {"first_name": first, "last_name": "X", "phone": phone, "email": ""}


class LookbackReads(unittest.TestCase):
    def test_reads_a_month_of_weeks_for_the_brought_on_marks(self):
        seen = {}

        def fake(_a, office, labels, weeks, today=None):
            seen["labels"], seen["weeks"] = tuple(labels), list(weeks)
            return []
        with mock.patch.object(RUN, "read_weeks", fake):
            RUN.lookback_found(None, ["11280"], T)
        self.assertEqual(seen["labels"], C.LOOKBACK_LABELS)
        self.assertLessEqual(seen["weeks"][0], T - dt.timedelta(days=30))
        self.assertLessEqual(seen["weeks"][-1], T)

    def test_a_failed_read_only_loses_the_lookback(self):
        with mock.patch.object(RUN, "read_weeks", side_effect=RuntimeError("x")):
            self.assertEqual(RUN.lookback_found(None, ["11280"], T), [])


class LookbackKeepers(unittest.TestCase):
    def test_bob_is_added(self):
        a = person("Brian", "9729511105")
        got = RUN.lookback_keepers([(C.LABEL_BOB, dt.date(2026, 11, 20), a)], T)
        self.assertEqual(len(got), 1)

    def test_old_bob_who_started_is_added(self):
        a = person("Bryson", "4696101233")
        got = RUN.lookback_keepers([(C.LABEL_BOB, dt.date(2026, 11, 1), a),
                                    (C.LABEL_NS_SHOWED, dt.date(2026, 11, 7), a)], T)
        self.assertEqual(len(got), 2)

    def test_someone_the_rules_would_delete_is_left_out(self):
        # start showed 4 weeks ago, never badged -> decide() deletes only when
        # progress is KNOWN; unknown waits, so they are added. A start booked
        # 4 weeks ago that never showed is a no-show -> left out.
        a = person("Old", "2145550101")
        got = RUN.lookback_keepers([(C.LABEL_NS_SCHED, dt.date(2026, 10, 31), a)], T)
        self.assertEqual(got, [])


class RestoreWindow(unittest.TestCase):
    def gone(self, removed):
        return {"status": S.REMOVED, "second_round": removed, "removed": removed,
                "removed_by": rules.EVENING}

    def test_a_month(self):
        self.assertEqual(C.RESTORE_DAYS, 30)
        self.assertTrue(rules.restorable(self.gone("2026-10-29"), T))
        self.assertFalse(rules.restorable(self.gone("2026-10-28"), T))

    def test_bob_inside_the_month_brings_them_back(self):
        back, _ = rules.restore(self.gone("2026-11-25"), {"bob": dt.date(2026, 11, 27)}, T)
        self.assertTrue(back)


if __name__ == "__main__":
    unittest.main()
