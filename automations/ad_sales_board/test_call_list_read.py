"""The Call List is read in pieces, each retried on its own (2026-12-10: one
46 MB read hit the 120 s timeout three times and the 1 PM recruiting chain
posted without the Ad Sales Board)."""
import unittest
from unittest import mock

import requests

from automations.ad_sales_board import names as N


class _Resp:
    def __init__(self, body, status=200):
        self._body, self.status_code = body, status

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(str(self.status_code))


class _Sess:
    """Serves a fake 'Call List' of `rows` (row 2 onward) on a `grid`-row tab."""

    def __init__(self, rows, grid, fail=None):
        self.rows, self.grid, self.calls = rows, grid, []
        self.fail = dict(fail or {})        # range -> [exception or status, ...]

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, timeout))
        if "/values/" not in url:
            return _Resp({"sheets": [
                {"properties": {"title": "Other", "gridProperties": {"rowCount": 9}}},
                {"properties": {"title": N.CALL_LIST_TAB,
                                "gridProperties": {"rowCount": self.grid}}}]})
        rng = url.split("/values/", 1)[1]
        todo = self.fail.get(rng)
        if todo:
            what = todo.pop(0)
            if isinstance(what, int):
                return _Resp({}, status=what)
            raise what
        a, b = rng.split("!A", 1)[1].split(":I")
        lo, hi = int(a), int(b)
        got = self.rows[lo - 2:hi - 1]
        while got and not got[-1]:          # the API drops trailing blank rows
            got = got[:-1]
        return _Resp({"values": got})


def _row(i):
    return ["Owner %d" % i, "F", "L", "e%d@x.co" % i, "", "", "", 46000 + i, "Ad"]


class ReadInPieces(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(N, "CHUNK_ROWS", 3)
        p.start()
        self.addCleanup(p.stop)

    def test_every_row_comes_back_in_order_across_pieces(self):
        rows = [_row(i) for i in range(8)]
        sess = _Sess(rows, grid=12)
        got = N._read_call_list(sess, "API", sleep=lambda s: None)
        self.assertEqual(got, rows)
        ranges = [u.split("/values/", 1)[1] for u, _t in sess.calls if "/values/" in u]
        self.assertEqual(ranges, ["'Call List'!A2:I4", "'Call List'!A5:I7",
                                  "'Call List'!A8:I10", "'Call List'!A11:I12"])
        self.assertTrue(all(t == N.CHUNK_TIMEOUT for _u, t in sess.calls))

    def test_a_blank_stretch_in_the_middle_does_not_end_the_read(self):
        rows = [_row(0), [], [], [], [], _row(5)]
        got = N._read_call_list(_Sess(rows, grid=7), "API", sleep=lambda s: None)
        self.assertIn(_row(5), got)

    def test_a_slow_piece_is_retried_not_fatal(self):
        rows = [_row(i) for i in range(5)]
        sess = _Sess(rows, grid=6, fail={"'Call List'!A5:I6": [
            requests.exceptions.ReadTimeout("slow"), 429]})
        naps = []
        self.assertEqual(N._read_call_list(sess, "API", sleep=naps.append), rows)
        self.assertEqual(naps, [15, 30])

    def test_a_piece_that_keeps_timing_out_still_raises(self):
        sess = _Sess([_row(0)], grid=3, fail={"'Call List'!A2:I3": [
            requests.exceptions.ReadTimeout("slow")] * N.CHUNK_TRIES})
        with self.assertRaises(requests.exceptions.ReadTimeout):
            N._read_call_list(sess, "API", sleep=lambda s: None)

    def test_a_refusal_is_not_retried(self):
        sess = _Sess([_row(0)], grid=3, fail={"'Call List'!A2:I3": [403]})
        with self.assertRaises(requests.exceptions.HTTPError):
            N._read_call_list(sess, "API", sleep=lambda s: None)
        self.assertEqual(sum(1 for u, _t in sess.calls if "/values/" in u), 1)


if __name__ == "__main__":
    unittest.main()
