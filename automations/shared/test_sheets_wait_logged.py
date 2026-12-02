"""Every Google Sheets wait leaves one line in the run log (lucy-cleanup, 2026-12-02).

ABP % took 13s for some offices and 80s or 210s for others on 12/02 with
nothing in the log: 30s+ quota waits inside the shared retry. Pinned here:
  * fill._retry prints one stderr line per wait, saying how long and which call
  * sheets_retry.call / open_sheet do the same
  * nothing goes to stdout (some callers print JSON there for a parent)
  * no wait, no line; a non-retryable error still raises at once
  * each run ends with one line counting its Sheets reads and writes

  python -m automations.shared.test_sheets_wait_logged

3.9-safe. No network: every Google call here is a fake.
"""
from __future__ import annotations

import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

import gspread

from automations.recruiting_report import fill
from automations.shared import sheets_retry


class _Resp:
    def __init__(self, code):
        self.status_code = code
        self.text = ""

    def json(self):
        return {"error": {"code": self.status_code, "message": "x", "status": "x"}}


def _api_error(code):
    e = gspread.exceptions.APIError.__new__(gspread.exceptions.APIError)
    e.response = _Resp(code)
    e.code = code
    e.args = ("quota",)
    return e


def _flaky(code, fail_times):
    calls = {"n": 0}

    def values_get(*_a, **_k):
        calls["n"] += 1
        if calls["n"] <= fail_times:
            raise _api_error(code)
        return {"values": [["ok"]]}
    return values_get


def _capture(fn):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        result = fn()
    return result, out.getvalue(), err.getvalue()


class FillRetry(unittest.TestCase):
    def test_each_quota_wait_is_one_line_on_stderr(self):
        with mock.patch.object(fill.time, "sleep") as slept:
            got, out, err = _capture(lambda: fill._retry(_flaky(429, 2)))
        self.assertEqual(got, {"values": [["ok"]]})
        self.assertEqual(slept.call_count, 2)
        lines = [l for l in err.splitlines() if "Google Sheets" in l]
        self.assertEqual(len(lines), 2)
        self.assertIn("too many requests", lines[0])
        self.assertIn("values_get", lines[0])
        self.assertIn("try 1/6", lines[0])
        self.assertRegex(lines[0], r"waiting 3\ds")
        self.assertEqual(out, "")

    def test_server_error_wait_is_logged_too(self):
        with mock.patch.object(fill.time, "sleep"):
            _, _, err = _capture(lambda: fill._retry(_flaky(503, 1)))
        self.assertIn("Google error 503", err)

    def test_no_wait_no_line(self):
        with mock.patch.object(fill.time, "sleep"):
            _, out, err = _capture(lambda: fill._retry(_flaky(429, 0)))
        self.assertEqual((out, err), ("", ""))

    def test_not_retryable_raises_without_a_line(self):
        with mock.patch.object(fill.time, "sleep"):
            err = io.StringIO()
            with redirect_stderr(err), self.assertRaises(gspread.exceptions.APIError):
                fill._retry(_flaky(403, 1))
        self.assertEqual(err.getvalue(), "")

    def test_a_broken_logger_never_breaks_the_retry(self):
        with mock.patch.object(fill.time, "sleep"), \
             mock.patch.object(sheets_retry, "say_waiting", side_effect=RuntimeError("x")):
            got = fill._retry(_flaky(429, 1))
        self.assertEqual(got, {"values": [["ok"]]})


class SharedRetry(unittest.TestCase):
    def test_call_logs_each_wait(self):
        waits = []
        _, out, err = _capture(lambda: sheets_retry.call(
            _flaky(429, 2), tries=4, sleeper=waits.append))
        self.assertEqual(waits, [1.0, 2.0])
        self.assertEqual(err.count("Google Sheets: too many requests"), 2)
        self.assertIn("try 2/4", err)
        self.assertEqual(out, "")

    def test_open_sheet_logs_each_wait(self):
        client = mock.Mock()
        client.open_by_key.side_effect = [_api_error(429), "book"]
        got, _, err = _capture(lambda: sheets_retry.open_sheet(
            client, "id", sleeper=lambda s: None))
        self.assertEqual(got, "book")
        self.assertEqual(err.count("Google Sheets"), 1)


class CallCount(unittest.TestCase):
    """Each run ends with one line: how many Sheets reads and writes it made."""

    def setUp(self):
        self.calls = mock.patch.dict(fill._CALLS, {"reads": 0, "writes": 0})
        self.calls.start()
        self.reported = mock.patch.object(fill, "_calls_reported", True)
        self.reported.start()

    def tearDown(self):
        self.reported.stop()
        self.calls.stop()

    def _wrapped(self):
        import gspread.http_client as hc
        def orig(self, method, *a, **k):         # a plain function: a Mock
            return "ok"                            # looks already-wrapped
        with mock.patch.object(hc.HTTPClient, "request", orig), \
                mock.patch.object(fill, "_global_retry_installed", False):
            fill._install_global_retry()
            return hc.HTTPClient.request

    def test_reads_and_writes_are_counted(self):
        w = self._wrapped()
        w(None, "get", "u")
        w(None, "GET", "u")
        w(None, "post", "u")
        self.assertEqual(fill._CALLS, {"reads": 2, "writes": 1})
        _, out, err = _capture(fill._report_calls)
        self.assertEqual(out, "")
        self.assertIn("Google Sheets this run: 2 reads, 1 writes", err)

    def test_no_calls_no_line(self):
        _, out, err = _capture(fill._report_calls)
        self.assertEqual((out, err), ("", ""))

    def test_the_exit_line_is_registered_once(self):
        with mock.patch.object(fill, "_calls_reported", False), \
                mock.patch("atexit.register") as reg:
            fill._count_call("GET")
            fill._count_call("POST")
        self.assertEqual(reg.call_count, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
