"""make_nds_team_parser: a team-filtered NDS churn file, or nothing.

  python -m unittest automations.owners_metrics_churn.test_nds_team_parser
"""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from automations.owners_metrics_churn import pull


def _rep(num, denom):
    return {p: {"num": num, "denom": denom, "pct": "x"} for p in pull.NDS_PERIODS}


class TeamParser(unittest.TestCase):
    def _run(self, reps):
        fake = {"office_total": {"0-30": {"num": 999, "denom": 1000}},
                "reps": reps}
        with mock.patch.object(pull, "parse_nds", return_value=fake):
            return pull.make_nds_team_parser("Dana")(Path("x.csv"))

    def test_office_is_the_teams_own_sum(self):
        out = self._run({"Dana Iverson": _rep(3, 100), "Kyle Campas": _rep(1, 100)})
        self.assertEqual(out["office_total"]["0-30"],
                         {"num": 4, "denom": 200, "pct": "2.00%"})
        self.assertEqual(set(out["reps"]), {"Dana Iverson", "Kyle Campas"})

    def test_filter_ignored_whole_site_refused(self):
        reps = {f"Owner {i}": _rep(1, 10) for i in range(60)}
        with self.assertRaises(RuntimeError):
            self._run(reps)

    def test_empty_file_refused(self):
        with self.assertRaises(RuntimeError):
            self._run({})

    def test_tagged_nds(self):
        self.assertEqual(pull.make_nds_team_parser("Dana").program, "nds")


if __name__ == "__main__":
    unittest.main()
