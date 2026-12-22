import datetime as dt
import unittest
from unittest import mock

from automations.icd_sales_board import knocks_fill_days as F
from automations.icd_sales_board import knocks_log as KL
from automations.knocks_request import service
from automations.rashad_metrics import knocks_pull as KP

D = dt.date
ARGS = ["--office", "Nigel Marshall", "--from", "2026-12-18", "--to", "2026-12-20"]


class FillDays(unittest.TestCase):
    def test_never_today(self):
        self.assertEqual(F.day_list(D(2026, 12, 20), D(2026, 12, 25), D(2026, 12, 22)),
                         [D(2026, 12, 20), D(2026, 12, 21)])

    def _run(self, extra, err=None):
        got = [("Nigel Marshall", {D(2026, 12, 18): [{"Rep": "A B"}]}, err)]
        with mock.patch.object(KP, "pull_offices_days", return_value=got), \
                mock.patch.object(service, "central_today", return_value=D(2026, 12, 22)), \
                mock.patch.object(service, "resolve_office", side_effect=lambda x: x), \
                mock.patch.object(service, "save_rows") as save, \
                mock.patch.object(KL, "already_logged", return_value=False), \
                mock.patch.object(KL, "append_days", return_value=1) as app:
            return F.main(ARGS + extra), app, save

    def test_dry_run_writes_nothing(self):
        rc, app, save = self._run([])
        self.assertEqual(rc, 0)
        app.assert_not_called()
        save.assert_not_called()

    def test_apply_writes_and_a_failed_pull_does_not(self):
        rc, app, save = self._run(["--apply"])
        self.assertEqual((rc, app.call_count, save.call_count), (0, 1, 1))
        rc, app, save = self._run(["--apply"], err=RuntimeError("x"))
        self.assertEqual((rc, app.call_count, save.call_count), (1, 0, 0))


if __name__ == "__main__":
    unittest.main()
