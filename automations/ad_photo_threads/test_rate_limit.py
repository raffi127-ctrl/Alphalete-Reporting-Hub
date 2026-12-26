"""Slack says "slow down" (429) -> the ad photos wait and send the call again.
Against a small local server, through slack_sdk's real retry path."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from automations.ad_photo_threads import collect


class _Slack(BaseHTTPRequestHandler):
    refuse = 0
    calls = 0

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        cls = type(self)
        cls.calls += 1
        limited = cls.calls <= cls.refuse
        body = json.dumps({"ok": False, "error": "ratelimited"} if limited
                          else {"ok": True, "messages": []}).encode()
        self.send_response(429 if limited else 200)
        if limited:
            self.send_header("Retry-After", "7")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST

    def log_message(self, *a):
        pass


class RateLimited(unittest.TestCase):
    def setUp(self):
        self.srv = HTTPServer(("127.0.0.1", 0), _Slack)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        _Slack.calls = 0
        self.shared = []             # the list every client in the process gets
        raw = WebClient(token="xoxb-test", retry_handlers=self.shared,
                        base_url="http://127.0.0.1:%d/api/" % self.srv.server_port)
        with mock.patch("automations.shared.slack_metrics_post._client",
                        return_value=raw):
            self.cl = collect._client()

    def _read(self):
        with mock.patch("slack_sdk.http_retry.builtin_handlers.time.sleep") as nap:
            try:
                return self.cl.conversations_history(channel="C1"), nap
            except SlackApiError as e:
                return e, nap

    def test_waits_what_slack_asks_and_goes_on(self):
        _Slack.refuse = 2
        got, nap = self._read()
        self.assertTrue(got["ok"])
        self.assertEqual(_Slack.calls, 3)
        self.assertTrue(all(7 <= c.args[0] < 8 for c in nap.call_args_list))

    def test_gives_up_in_the_end(self):
        _Slack.refuse = 99
        got, _ = self._read()
        self.assertIsInstance(got, SlackApiError)
        self.assertEqual(_Slack.calls, collect.RATE_LIMIT_TRIES + 1)

    def test_other_reports_clients_are_untouched(self):
        self.assertEqual(self.shared, [])

    def test_background_stand_in_is_fine(self):
        from automations.shared import slack_metrics_post as smp
        collect.wait_when_limited(smp._SilentClient())


if __name__ == "__main__":
    unittest.main()
