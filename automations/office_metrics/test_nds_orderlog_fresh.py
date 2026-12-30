"""runner --fresh must reach the NDS order log's own daily cache."""
import contextlib
import datetime as dt
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.office_metrics import nds_orderlog as n


class _Resp:
    status = 200

    def body(self):
        return b"new," * 300


class _Page:
    def __init__(self):
        self.context = self
        self.request = self
        self.calls = 0

    def get(self, url, timeout=None):
        self.calls += 1
        return _Resp()


class FreshTest(unittest.TestCase):
    def _pull(self, age_s, fresh_env):
        page = _Page()

        @contextlib.contextmanager
        def session(verbose=False):
            yield page

        with tempfile.TemporaryDirectory() as d:
            cache = Path(d) / "nds_orderlog_{}.csv".format(dt.date.today().isoformat())
            cache.write_bytes(b"old," * 300)
            t = time.time() - age_s
            os.utime(str(cache), (t, t))
            with mock.patch.object(n.tempfile, "gettempdir", return_value=d), \
                    mock.patch.object(n, "tableau_session", session), \
                    mock.patch.object(n, "_looks_like_export", return_value=True), \
                    mock.patch.dict(os.environ, {n.FRESH_ENV: fresh_env}):
                body = n.pull().read_bytes()
        return page.calls, body[:3]

    def test_normal_run_keeps_the_morning_file(self):
        self.assertEqual(self._pull(6 * 3600, ""), (0, b"old"))

    def test_fresh_replaces_the_morning_file(self):
        self.assertEqual(self._pull(6 * 3600, "1"), (1, b"new"))

    def test_fresh_shares_a_recent_file(self):
        self.assertEqual(self._pull(300, "1"), (0, b"old"))


if __name__ == "__main__":
    unittest.main()
