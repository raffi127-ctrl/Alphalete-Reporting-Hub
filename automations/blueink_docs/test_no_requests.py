"""Blue Ink over the standard library, for a machine without `requests`.

Nothing installs Python packages on an office machine -- no pip step in
install.sh or update.sh, and the agent declares no dependencies -- so the Blue
Ink step failed on Raf's box with "No module named 'requests'" the moment it
was asked to run there (2026-12-01). Every Lucy has requests and keeps using
it; these cover the other branch.
"""
from __future__ import annotations

import json as _json
import unittest
from unittest import mock

from automations.blueink_docs import blueink as B


class TheFallbackSendsWhatTheRealOneDid(unittest.TestCase):

    def _urlopen(self, status=200, payload=b'{"ok": true}'):
        got = mock.MagicMock()
        got.status = status
        got.read.return_value = payload
        got.__enter__.return_value = got
        got.__exit__.return_value = False
        return got

    def test_a_json_body_goes_as_json_with_the_token_header(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=self._urlopen()) as up:
            res = B._urllib_request("POST", "https://x/y",
                                    {"Authorization": "Token k",
                                     "Content-Type": "application/json"},
                                    60, json={"a": 1})
        req = up.call_args[0][0]
        self.assertEqual(req.method, "POST")
        self.assertEqual(_json.loads(req.data.decode()), {"a": 1})
        self.assertEqual(req.headers["Authorization"], "Token k")
        self.assertEqual(res.json(), {"ok": True})

    def test_params_become_a_query_string(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=self._urlopen()) as up:
            B._urllib_request("GET", "https://x/y", {}, 60,
                              params={"page": 1, "per_page": 50})
        self.assertIn("page=1", up.call_args[0][0].full_url)
        self.assertIn("per_page=50", up.call_args[0][0].full_url)

    def test_a_get_sends_no_body(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=self._urlopen()) as up:
            B._urllib_request("GET", "https://x/y", {}, 60)
        self.assertIsNone(up.call_args[0][0].data)

    def test_an_http_error_comes_back_as_a_response_not_a_raise(self):
        """Blue Ink says 401 and 429 that way, and the caller turns both into
        something an owner can act on -- raising here would lose that."""
        import urllib.error
        err = urllib.error.HTTPError("https://x/y", 429, "slow down", {}, None)
        err.read = lambda: b"rate limited"
        with mock.patch("urllib.request.urlopen", side_effect=err):
            res = B._urllib_request("GET", "https://x/y", {}, 60)
        self.assertEqual(res.status_code, 429)
        self.assertFalse(res.ok)
        self.assertIn("rate limited", res.text)

    def test_204_and_an_empty_body_read_as_nothing(self):
        res = B._Resp(204, b"")
        self.assertTrue(res.ok)
        self.assertEqual(res.content, b"")


class TheModuleStillLoadsWithoutRequests(unittest.TestCase):

    def test_request_uses_the_fallback_when_requests_is_absent(self):
        """The whole point: a box with no requests still reaches Blue Ink."""
        with mock.patch.object(B, "requests", None), \
                mock.patch.object(B, "_headers", return_value={}), \
                mock.patch.object(B, "_urllib_request",
                                  return_value=B._Resp(200, b'{"x": 2}')) as uw:
            out = B._request("GET", "/bundles/1/")
        self.assertEqual(out, {"x": 2})
        uw.assert_called_once()

    def test_requests_is_still_used_where_it_exists(self):
        """Every Lucy has it, and this must not quietly change for them."""
        fake = mock.MagicMock()
        fake.request.return_value = B._Resp(200, b'{"x": 3}')
        with mock.patch.object(B, "requests", fake), \
                mock.patch.object(B, "_headers", return_value={}), \
                mock.patch.object(B, "_urllib_request") as uw:
            out = B._request("GET", "/bundles/1/")
        self.assertEqual(out, {"x": 3})
        uw.assert_not_called()
        fake.request.assert_called_once()

    def test_a_timeout_without_requests_still_retries_then_says_so(self):
        import socket
        with mock.patch.object(B, "requests", None), \
                mock.patch.object(B, "_headers", return_value={}), \
                mock.patch.object(B, "_urllib_request",
                                  side_effect=socket.timeout("slow")), \
                mock.patch("time.sleep"):
            with self.assertRaises(B.BlueInkError) as caught:
                B._request("GET", "/bundles/1/")
        self.assertIn("did not answer after", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
