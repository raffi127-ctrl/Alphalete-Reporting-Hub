"""The box keeps asking while the relay keeps handing out headshots.

    python -m unittest automations.icd_alerts.test_headshot_jobs_rounds

WHY (Megan 2026-12-07, "the headshots seem to be uploading super slow"). The
relay hands out 3 per ask and the box asked every 10 minutes, so 14 queued
headshots took ~50 minutes though each batch took ~3. Mocked throughout: no
relay, no browser, no OwnerVille.
"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.icd_alerts import headshot_jobs as H

REC = {"office_key": "raf", "relay_url": "u", "relay_key": "k"}


def jobs(*ids):
    return [{"job_id": i, "name": i, "mode": "live"} for i in ids]


def worked(js, status="uploaded", **_kw):
    return [{"job_id": j["job_id"], "result": {"status": status}} for j in js]


class Rounds(unittest.TestCase):
    def run_with(self, batches, work=worked):
        with mock.patch.object(H.C, "active_enrollments", return_value=[REC]), \
                mock.patch.object(H, "fetch_jobs", side_effect=batches) as f, \
                mock.patch.object(H, "_work", side_effect=work), \
                mock.patch.object(H, "send_result", return_value=True):
            n = H.run_once(log=lambda *_: None)
        return n, f.call_count

    def test_keeps_asking_until_the_queue_is_empty(self):
        n, asks = self.run_with([jobs("a", "b", "c"), jobs("d", "e", "f"),
                                 jobs("g"), []])
        self.assertEqual((n, asks), (7, 4))

    def test_stops_at_the_round_cap(self):
        n, asks = self.run_with([jobs("x", "y", "z")] * 20)
        self.assertEqual((n, asks), (3 * H.MAX_ROUNDS, H.MAX_ROUNDS))

    def test_deferred_stops_the_round(self):
        n, asks = self.run_with(
            [jobs("a", "b", "c"), jobs("d")],
            work=lambda js, **kw: worked(js, status="deferred"))
        self.assertEqual(asks, 1)


if __name__ == "__main__":
    unittest.main()
