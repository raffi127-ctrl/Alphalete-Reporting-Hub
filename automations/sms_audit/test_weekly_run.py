"""The Saturday run pulls and writes only the offices still recruiting."""
import contextlib
import io
import unittest
from unittest import mock

from automations.sms_audit import weekly_run as W


def calls(argv):
    seen = []
    with mock.patch.object(W, "run", side_effect=lambda m, a: seen.append((m, a)) or True), \
            contextlib.redirect_stdout(io.StringIO()):
        rc = W.main(argv)
    return rc, seen


class Offices(unittest.TestCase):
    def test_every_pull_and_sheet_skips_23965(self):
        rc, seen = calls([])
        self.assertEqual(rc, 0)
        self.assertEqual(len(seen), len(W.PULLS) + 3)
        for module, args in seen:
            self.assertNotIn("23965", " ".join(args), module)
        for _, args in seen[:len(W.PULLS)]:
            self.assertEqual(args[:2], ["--office", "11280,24065,11580"])

    def test_a_named_office_still_runs_by_hand(self):
        _, seen = calls(["--office", "23965"])
        self.assertTrue(all(a[:2] == ["--office", "23965"] for _, a in seen))


if __name__ == "__main__":
    unittest.main()
