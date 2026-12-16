"""An office whose board failed, then got its mail on a later tick, is not
listed as 'got no email' in the morning notice (night of 12/15)."""
import datetime as dt
import unittest

from automations.captainship_night_knocks import state as ST

NIGHT = dt.date(2026, 12, 15)


class FailureThenSent(unittest.TestCase):
    def _data(self):
        data = {"failures": []}
        ST.record_failure(data, captain_key="jess", label="Pacific",
                          reason="Office A — board unavailable (RuntimeError)",
                          kind="office")
        ST.record_failure(data, captain_key="jess", label="Pacific",
                          reason="Office B — email not sent (gaierror: x)",
                          kind="office")
        return data

    def test_both_listed_before_any_send(self):
        self.assertEqual(len(ST.office_failures(self._data())), 2)

    def test_later_send_clears_its_line_only(self):
        data = ST.record_office_sent(self._data(), "Office A", NIGHT, "mid",
                                     "jess", ["a@example.com"])
        left = ST.office_failures(data)
        self.assertEqual([f["reason"][:8] for f in left], ["Office B"])

    def test_name_case_and_spacing_dont_matter(self):
        data = ST.record_office_sent(self._data(), "office  a", NIGHT, "mid",
                                     "jess", [])
        self.assertEqual(len(ST.office_failures(data)), 1)


if __name__ == "__main__":
    unittest.main()
