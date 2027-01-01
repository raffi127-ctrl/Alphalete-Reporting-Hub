"""A dropped connection is waited out; anything else still fails at once.

    python -m unittest automations.headshots.test_thread_offline
"""
import contextlib
import io
import socket
import unittest
from unittest import mock
from urllib.error import URLError

from automations.headshots import weekly_thread as W

DOWN = URLError(socket.gaierror(8, "nodename nor servname provided"))


class Offline(unittest.TestCase):
    def _go(self, answers):
        waits = []
        with mock.patch.object(W, "post_prompt", side_effect=answers) as pp, \
             contextlib.redirect_stdout(io.StringIO()):
            try:
                got = W._post_when_online(sleep=waits.append, channel="C1")
            except Exception as e:  # noqa: BLE001
                got = e
        return got, waits, pp.call_count

    def test_a_short_drop_is_not_a_failure(self):
        self.assertEqual(self._go([DOWN, "1.0"]), ("1.0", [30], 2))

    def test_still_down_after_two_minutes_fails(self):
        self.assertEqual(self._go([DOWN] * 3), (DOWN, [30, 90], 3))

    def test_a_slack_refusal_is_not_repeated_here(self):
        err = RuntimeError("channel_not_found")
        self.assertEqual(self._go([err]), (err, [], 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
