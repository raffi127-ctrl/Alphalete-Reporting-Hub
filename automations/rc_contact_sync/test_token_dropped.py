"""A token RingCentral drops mid-run signs in again once, instead of failing
every call after it.

The bug this pins: 2026-12-21 7:39 AM, Lucy 2. rc_contact_sync's token came
back "Token not found" (OAU-213) halfway through while other jobs were signed
in as Taylor at the same time; 23 contacts and then the inbox read all failed
and the run died.
"""
import unittest
from unittest import mock

from automations.rc_contact_sync import ringcentral as RC

DROPPED = ('{"errorCode" : "TokenInvalid", "message" : "Token not found", '
           '"errors" : [ { "errorCode" : "OAU-213" } ] }')


class _Resp:
    def __init__(self, status=200, text="{}", body=None):
        self.status_code, self.text = status, text
        self.ok = status < 400
        self.headers = {}
        self._body = body if body is not None else {}

    def json(self):
        return self._body


class _Fake:
    """Answers with `first` until the bearer changes, then 200."""

    def __init__(self, first):
        self.first, self.calls = first, []

    def __call__(self, url, headers=None, **kw):
        self.calls.append(headers["Authorization"])
        if headers["Authorization"] == "Bearer old":
            return self.first
        return _Resp(200, body={"records": [], "id": 1})


def _minted_old():
    RC._MINTED.clear()
    RC._NEWER.clear()
    RC._MINTED["old"] = ({"client_id": "c", "client_secret": "s", "jwt": "j"}, None)


class DroppedTokenSignsInAgain(unittest.TestCase):
    def setUp(self):
        _minted_old()
        self.mint = mock.patch.object(
            RC, "token_info", side_effect=lambda creds, jwt=None: (
                RC._MINTED.__setitem__("new", (creds, jwt))
                or {"access_token": "new"}))
        self.mint.start()

    def tearDown(self):
        self.mint.stop()
        RC._MINTED.clear()
        RC._NEWER.clear()

    def test_a_read_retries_with_a_new_token(self):
        fake = _Fake(_Resp(401, DROPPED))
        with mock.patch.object(RC.requests, "get", fake):
            RC._get("old", "/restapi/v1.0/account/~/extension/~/message-store")
        self.assertEqual(fake.calls, ["Bearer old", "Bearer new"])

    def test_a_contact_create_retries_too_because_nothing_was_done(self):
        fake = _Fake(_Resp(401, DROPPED))
        with mock.patch.object(RC.requests, "post", fake):
            RC.create_contact("old", "~", first="Maytham", last="Guhaish",
                              company="", phone="2145550100", notes="")
        self.assertEqual(fake.calls, ["Bearer old", "Bearer new"])

    def test_later_calls_with_the_old_string_go_straight_to_the_new_token(self):
        fake = _Fake(_Resp(401, DROPPED))
        with mock.patch.object(RC.requests, "get", fake):
            RC._get("old", "/a")
            RC._get("old", "/b")
        self.assertEqual(fake.calls, ["Bearer old", "Bearer new", "Bearer new"])
        self.assertEqual(RC.token_info.call_count, 1)


class EverythingElseFailsAsBefore(unittest.TestCase):
    def setUp(self):
        _minted_old()

    def tearDown(self):
        RC._MINTED.clear()
        RC._NEWER.clear()

    def test_a_permission_error_is_not_retried(self):
        fake = _Fake(_Resp(403, '{"errorCode" : "InsufficientPermissions"}'))
        with mock.patch.object(RC, "token_info") as mint, \
                mock.patch.object(RC.requests, "get", fake):
            with self.assertRaises(RC.RCError):
                RC._get("old", "/a")
        mint.assert_not_called()
        self.assertEqual(fake.calls, ["Bearer old"])

    def test_a_token_not_minted_here_is_not_renewed(self):
        RC._MINTED.clear()
        fake = _Fake(_Resp(401, DROPPED))
        with mock.patch.object(RC, "token_info") as mint, \
                mock.patch.object(RC.requests, "get", fake):
            with self.assertRaises(RC.RCError):
                RC._get("old", "/a")
        mint.assert_not_called()

    def test_still_dropped_after_signing_in_again_fails(self):
        def always_dropped(url, headers=None, **kw):
            return _Resp(401, DROPPED)
        with mock.patch.object(RC, "token_info",
                               return_value={"access_token": "new"}), \
                mock.patch.object(RC.requests, "get", always_dropped):
            with self.assertRaises(RC.RCError):
                RC._get("old", "/a")


if __name__ == "__main__":
    unittest.main()
