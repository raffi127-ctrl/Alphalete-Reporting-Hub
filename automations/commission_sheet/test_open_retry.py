"""Owner comm sheets wait out Google's 429 on EVERY Sheets call, not only the
open (Hasan Salame, WE 12/13: every Wednesday sync from 1 PM to 8 PM died on
one "Read requests per minute" 429, so his PNL missed the afternoon's edits)."""
import unittest
from unittest import mock

import gspread
import gspread.http_client as hc

from automations.commission_sheet import owner_pct as O
from automations.recruiting_report import fill


def _api_error(code):
    resp = mock.Mock(status_code=code)
    resp.json.return_value = {"error": {"code": code, "status": "RESOURCE_EXHAUSTED",
                                        "message": "Quota exceeded for quota metric "
                                                   "'Read requests'"}}
    return gspread.exceptions.APIError(resp)


class OpenTurnsOnRetry(unittest.TestCase):
    def setUp(self):
        self._request = hc.HTTPClient.request
        self._flag = fill._global_retry_installed
        fill._global_retry_installed = False

    def tearDown(self):
        hc.HTTPClient.request = self._request
        fill._global_retry_installed = self._flag

    def _open(self):
        with mock.patch("automations.commission_sheet.drive_auth.load_credentials",
                        return_value=object()), \
             mock.patch.object(gspread, "authorize", return_value="raf-client"), \
             mock.patch.object(fill, "open_by_key", return_value="sheet") as ob:
            self.assertEqual(O.open_by_key("abc"), "sheet")
        ob.assert_called_once_with("abc", client="raf-client")

    def test_opening_with_rafs_login_turns_the_retry_on(self):
        self._open()
        self.assertTrue(getattr(hc.HTTPClient.request, "_sheets_retry_wrapped", False))

    def test_a_read_that_gets_one_429_still_comes_back(self):
        calls = []

        def flaky(self_, method, *a, **k):
            calls.append(method)
            if len(calls) == 1:
                raise _api_error(429)
            return "values"
        hc.HTTPClient.request = flaky
        self._open()
        with mock.patch.object(fill.time, "sleep") as slept:
            got = hc.HTTPClient.request(mock.Mock(), "get", "https://sheets.googleapis.com/x")
        self.assertEqual(got, "values")
        self.assertEqual(len(calls), 2)
        slept.assert_called_once()

    def test_a_real_fault_is_not_retried(self):
        calls = []

        def denied(self_, method, *a, **k):
            calls.append(method)
            raise _api_error(403)
        hc.HTTPClient.request = denied
        self._open()
        with mock.patch.object(fill.time, "sleep") as slept, \
             self.assertRaises(gspread.exceptions.APIError):
            hc.HTTPClient.request(mock.Mock(), "get", "https://sheets.googleapis.com/x")
        self.assertEqual(len(calls), 1)
        slept.assert_not_called()


if __name__ == "__main__":
    unittest.main()
