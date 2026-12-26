"""A picture upload whose connection never opened is sent again
(vincent_metrics 2026-12-26, New Internet ABP %)."""
import unittest
from unittest import mock
from urllib.error import URLError

from automations.shared import slack_metrics_post as smp

UPLOAD = "slack_sdk.web.base_client._upload_file_via_v2_url"
OK = {"status": 200, "headers": {}, "body": "OK"}


def _handshake():
    return URLError(TimeoutError("_ssl.c:1112: The handshake operation timed out"))


class UploadRetry(unittest.TestCase):
    def send(self, *results):
        cl = smp._recording_client_class()(token="xoxb-test")
        with mock.patch(UPLOAD, side_effect=list(results)) as up, \
                mock.patch.object(smp.time, "sleep"):
            try:
                got = cl._upload_file(url="u", data=b"x", logger=None, timeout=1,
                                      proxy=None, ssl=None)
            except Exception as e:  # noqa: BLE001
                got = e
        return got, up.call_count

    def test_never_connected_is_sent_again(self):
        got, n = self.send(_handshake(), _handshake(), OK)
        self.assertEqual((got.status, n), (200, 3))

    def test_errno_60_inside_the_handshake(self):
        """The exact 12/26 error: no word "handshake" in the message."""
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            src = "def do_handshake():\n    raise TimeoutError(60, 'Operation timed out')\n"
            ns = {}
            exec(compile(src, os.path.join(d, "ssl.py"), "exec"), ns)
            try:
                ns["do_handshake"]()
            except TimeoutError as e:
                err = URLError(e)
        got, n = self.send(err, OK)
        self.assertEqual((got.status, n), (200, 2))

    def test_a_timeout_after_connecting_is_not(self):
        got, n = self.send(URLError(TimeoutError("The read operation timed out")), OK)
        self.assertIsInstance(got, URLError)
        self.assertEqual(n, 1)

    def test_gives_up_in_the_end(self):
        got, n = self.send(*[_handshake() for _ in range(9)])
        self.assertIsInstance(got, URLError)
        self.assertEqual(n, smp.UPLOAD_CONNECT_RETRIES + 1)


if __name__ == "__main__":
    unittest.main()
