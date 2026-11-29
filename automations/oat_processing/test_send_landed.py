"""Send confirmation (Megan 2026-11-29: Michael Maese was sent but filed 'did not stick')."""
import unittest
from unittest import mock

from automations.oat_processing import run as R


class Landed(unittest.TestCase):
    def _run(self, names, total=None):
        it = iter(names)
        page = mock.MagicMock()
        with mock.patch.object(R, "_body", lambda p: ""), \
             mock.patch.object(R, "read_current_name", lambda p: next(it, names[-1])), \
             mock.patch.object(R, "_queue_total", lambda p: total):
            return R._send_landed(page, "Michael Maese", None, timeout_ms=2500)

    def test_unreadable_page_after_send_is_moved_on(self):
        self.assertEqual(self._run(["", "", ""]), "moved_unread")

    def test_same_person_still_there_is_unknown(self):
        self.assertEqual(self._run(["michael maese", "", "michael maese"]), "unknown")

    def test_next_person_is_sent(self):
        self.assertEqual(self._run(["", "jane doe"]), "sent")


if __name__ == "__main__":
    unittest.main()
