"""The Metrics-thread pointer can fail without taking the log down (12/28/2026)."""
import datetime as dt
import socket
import unittest
from unittest import mock

from automations.shared import slack_metrics_post as smp
from automations.spectrum_order_log import run as S

DAY = dt.date(2026, 12, 28)


class Pointer(unittest.TestCase):
    def _go(self, texts, post_error=None):
        client = mock.Mock()
        client.conversations_replies.return_value = {
            "messages": [{"text": t} for t in texts]}
        with mock.patch.object(smp, "find_metrics_thread_ts",
                               return_value="1.2"), \
             mock.patch.object(smp, "post_reply_text_only",
                               side_effect=post_error) as post:
            S.post_pointer(client, "📡 Spectrum Order Log", DAY)
        return post

    def test_a_slack_timeout_does_not_raise(self):
        post = self._go([], socket.timeout("The read operation timed out"))
        post.assert_called_once()

    def test_not_repeated_when_already_in_the_thread(self):
        post = self._go([":satellite_antenna: Spectrum Order Log — posted in "
                         "the channel :point_down: (open it and tap your name)"])
        post.assert_not_called()

    def test_what_it_posts_is_what_it_looks_for(self):
        post = self._go([":clipboard: Order Log — posted in the channel as A–F"])
        self.assertIn(S.POINTER_TEXT, post.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
