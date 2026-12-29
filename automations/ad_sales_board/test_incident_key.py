"""Each ads list opens and closes only its own incident thread: a clean run of
one list used to close another list's failure (12/29, twice in one morning)."""
import unittest
from unittest import mock

from automations.ad_sales_board import run, sheet

SCI = "1aWWdtMtv1ivZa8fv10cbEzJJUNrO7h9YA8fVvfiRqlg"
MAIN = sheet.DEFAULT_SPREADSHEET_ID


class IncidentKeyTest(unittest.TestCase):
    def _publish(self, status, book, offices=None):
        """The (key, label, headline) one outcome really reaches Slack with."""
        with mock.patch.object(sheet, "SPREADSHEET_ID", book), \
                mock.patch.object(run, "RUN_OFFICES", offices), \
                mock.patch.object(run, "NO_ACTIVITY", True), \
                mock.patch("automations.shared.incident_thread"
                           ".resolve_if_open") as close, \
                mock.patch("automations.day_orchestrator.notify"
                           ".post_alert") as post:
            run._publish_outcome(
                status, "*Ad Sales Board \u2014 1 of 15 did not refresh*", ["x"])
        if status == "success":
            post.assert_not_called()
            return close.call_args[0][0], close.call_args[1]["what"], ""
        close.assert_not_called()
        kw = post.call_args[1]
        self.assertEqual(kw["incident"], kw["tag"])
        return kw["incident"], kw["label"], post.call_args[0][0]

    def test_main_list_keeps_the_watcher_key(self):
        self.assertEqual(self._publish("success", MAIN)[:2],
                         ("standalone-ad-sales-board", "*Ad Sales Board*"))

    def test_no_list_can_close_another(self):
        lanes = [(MAIN, None), (SCI, None), (MAIN, ["11580"])]
        opened = [self._publish("partial", *l)[0] for l in lanes]
        closed = [self._publish("success", *l)[0] for l in lanes]
        self.assertEqual(opened, closed)          # each closes its own...
        self.assertEqual(len(set(opened)), 3)     # ...and nobody else's

    def test_the_post_says_which_list(self):
        _k, label, head = self._publish("partial", SCI)
        self.assertEqual(label, "*Ad Sales Board (SCI)*")
        self.assertTrue(head.startswith("*Ad Sales Board (SCI) \u2014 1 of"))

    def test_office_order_does_not_matter(self):
        self.assertEqual(run._lane(["2", "1"]), run._lane(["1", "2"]))


if __name__ == "__main__":
    unittest.main()
