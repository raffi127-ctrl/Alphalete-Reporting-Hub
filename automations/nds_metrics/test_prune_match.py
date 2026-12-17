"""--prune finds a section's thread reply by its bold title (emoji or not)
or, for a file upload whose text is empty, by the upload's filename --
including the house workbook's 'Order Log 11-09-2026.xlsx' (the 11/9 prune
missed the morning copy because 'order_log' never matched that name).

  python -m unittest automations.nds_metrics.test_prune_match
"""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.nds_metrics import run as R
from automations.nds_metrics.run import reply_is_section


def _m(text="", *names):
    return {"text": text, "files": [{"name": n} for n in names]}


class PruneMatch(unittest.TestCase):
    def test_caption_with_unicode_or_shortcode_emoji(self):
        self.assertTrue(reply_is_section(
            _m("\U0001F4C4 *NDS Order Log*\nSource: Tableau"), "order_log", "NDS Order Log"))
        self.assertTrue(reply_is_section(
            _m(":page_facing_up: *NDS Order Log*"), "order_log", "NDS Order Log"))

    def test_filename_matches_when_the_text_is_empty(self):
        self.assertTrue(reply_is_section(
            _m("", "Order Log 11-09-2026.xlsx"), "order_log", "NDS Order Log"))
        self.assertTrue(reply_is_section(
            _m("", "nds_revenue_board.png"), "revenue_board", "NDS Revenue Board"))

    def test_other_replies_are_left_alone(self):
        index = _m("In this thread:\n:page_facing_up: NDS Order Log\n"
                   ":dollar: NDS Activation Report Overview")
        self.assertFalse(reply_is_section(index, "order_log", "NDS Order Log"))
        self.assertFalse(reply_is_section(
            _m("\U0001F4B0 *NDS Revenue Board*", "nds_revenue_board.png"),
            "order_log", "NDS Order Log"))
        self.assertFalse(reply_is_section(
            _m("*NDS Knocks Board — Mon–Sat 11/2–11/7*",
               "weekly_knock_dispositions_2026-11-07.png"),
            "knocks_final", "NDS Knocks Board — Day Prior"))


class DropOld(unittest.TestCase):
    """2026-12-17: five boards went up again corrected; the wrong copies come out."""

    @staticmethod
    def _m(ts, text, name="x.png"):
        return {"ts": ts, "text": text, "files": [{"name": name}] if name else []}

    def _thread(self):
        return [self._m("100.0", "NDS Metrics", None),
                self._m("101.0", ":calendar: *NDS Activation Rate by Week Ending*\nSource: Sara", "nds_activation_by_week.png"),
                self._m("102.0", ":calendar: *NDS Activation Rate by Week Ending (Tableau)*", "nds_activation_by_week_tableau.png"),
                self._m("103.0", ":calendar: *NDS Activation Rate by Week Ending \u2014 by Team*", "nds_activation_by_team.png"),
                self._m("104.0", ":busts_in_silhouette: *NDS Teams Board*"),
                self._m("105.0", "*Teams board again: it counts new starts.*", None),
                self._m("106.0", ":busts_in_silhouette: *NDS Teams Board*"),
                self._m("107.0", "", "Screenshot.png"),
                self._m("108.0", ":calendar: *NDS Activation Rate by Week Ending*", "nds_activation_by_week.png")]

    def test_only_the_older_copy_of_a_named_board(self):
        got = [(sid, m["ts"]) for sid, m in R.older_copies(self._thread(), {"activation_by_week", "teams_board"})]
        self.assertEqual(got, [("activation_by_week", "101.0"), ("teams_board", "104.0")])

    def test_a_board_posted_once_is_never_deleted(self):
        self.assertEqual(R.older_copies(self._thread(), {"activation_by_week_tableau", "activation_by_team"}), [])

    def test_it_lists_until_told_yes(self):
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "t.json"
            sp.write_text(json.dumps({"ts": "100.0", "posted": ["teams_board"]}))
            with mock.patch.object(R, "_state_path", return_value=sp), \
                    mock.patch("automations.shared.slack_metrics_post._client") as c:
                c.return_value.conversations_replies.return_value = {"messages": self._thread()}
                self.assertEqual(R.drop_old({"teams_board"}, dt.date(2026, 12, 17), log=lambda _m: None), 1)
                c.return_value.chat_delete.assert_not_called()
                R.drop_old({"teams_board"}, dt.date(2026, 12, 17), log=lambda _m: None, live=True)
                c.return_value.chat_delete.assert_called_once_with(channel=R.CHANNEL[1], ts="104.0")


if __name__ == "__main__":
    unittest.main()
