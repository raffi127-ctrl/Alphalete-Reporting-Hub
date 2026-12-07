"""per_office must not reuse a stale shared Box export all day (2026-12-07).

The 7:00 --require-fresh pass pulled before the extract landed, so Ryan's newest
sale in the file was 12/03. The 8:30 pass and every re-run reused that file and
held his thread, while Tableau already had 12/05. A stale file is pulled again;
a fresh one is still reused (one pull serves every office).

No network, no Slack: the pull is stubbed.
"""
import csv
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.box_order_log import clean, per_office

TODAY = dt.date(2026, 12, 7)
RYAN = "RYAN MCSPADDEN - TEST OFFICE"
ROSHAN = "ROSHAN - TEST OFFICE"


def _write(path: Path, rows):
    with open(path, "w", newline="", encoding="utf-16") as fh:   # Tableau crosstab
        w = csv.DictWriter(fh, fieldnames=[clean.OWNER_OFFICE_COL, "Sale Date"],
                           delimiter="\t")
        w.writeheader()
        for office, day in rows:
            w.writerow({clean.OWNER_OFFICE_COL: office,
                        "Sale Date": day.strftime("%m/%d/%Y")})


class StaleSharedFile(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.shared = self.tmp / "box_order_log_all_2026-12-07.csv"
        p1 = mock.patch.object(per_office, "_shared_team_file",
                               return_value=self.shared)
        p1.start()
        self.addCleanup(p1.stop)
        self.pulls = []

        def fake_pull(dest, **_kw):
            self.pulls.append(Path(dest))
            _write(Path(dest), [(RYAN, dt.date(2026, 12, 5)),
                                (ROSHAN, dt.date(2026, 12, 6))])
            return Path(dest), None, ""
        p3 = mock.patch.object(per_office.boxrun, "_pull", side_effect=fake_pull)
        p3.start()
        self.addCleanup(p3.stop)

    def test_stale_offices_names_only_the_behind_one(self):
        _write(self.shared, [(RYAN, dt.date(2026, 12, 3)),
                             (ROSHAN, dt.date(2026, 12, 6))])
        self.assertEqual(per_office._stale_offices(self.shared, [RYAN, ROSHAN],
                                                   TODAY), [RYAN])

    def test_fresh_file_is_reused_without_a_pull(self):
        _write(self.shared, [(RYAN, dt.date(2026, 12, 5)),
                             (ROSHAN, dt.date(2026, 12, 6))])
        with mock.patch.object(per_office, "_stale_offices", return_value=[]):
            out = per_office._ensure_team_export("", False, [RYAN, ROSHAN])
        self.assertEqual(out, self.shared)
        self.assertEqual(self.pulls, [])

    def test_stale_file_is_pulled_again_and_replaced(self):
        _write(self.shared, [(RYAN, dt.date(2026, 12, 3)),
                             (ROSHAN, dt.date(2026, 12, 6))])
        with mock.patch.object(per_office, "_stale_offices", return_value=[RYAN]):
            out = per_office._ensure_team_export("", False, [RYAN, ROSHAN])
        self.assertEqual(out, self.shared)
        self.assertEqual(len(self.pulls), 1)
        self.assertNotEqual(self.pulls[0], self.shared)   # pulled beside it first
        self.assertEqual(per_office._stale_offices(self.shared, [RYAN, ROSHAN],
                                                   TODAY), [])

    def test_failed_repull_keeps_the_earlier_file(self):
        _write(self.shared, [(RYAN, dt.date(2026, 12, 3))])
        before = self.shared.read_bytes()
        with mock.patch.object(per_office, "_stale_offices", return_value=[RYAN]), \
                mock.patch.object(per_office.boxrun, "_pull",
                                  side_effect=RuntimeError("tableau down")):
            out = per_office._ensure_team_export("", False, [RYAN])
        self.assertEqual(out, self.shared)
        self.assertEqual(self.shared.read_bytes(), before)

    def test_no_file_yet_pulls_straight_into_the_shared_path(self):
        out = per_office._ensure_team_export("", False, [RYAN])
        self.assertEqual(out, self.shared)
        self.assertEqual(self.pulls, [self.shared])


if __name__ == "__main__":
    unittest.main()
