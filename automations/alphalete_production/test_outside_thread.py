"""Raf 11/29 (Loom "Post Screenshots Outside Threads"):

  * Highrollers + Total Week Production ride ON the 🐺 parent (and stay in the thread)
  * Lanes + Spectrum Sales Board ALSO go out as their own channel posts
  * a rerun never posts an own post twice

    python -m automations.alphalete_production.test_outside_thread

Nothing is posted: the Slack client is a fake.
"""
from __future__ import annotations

import datetime as dt
import os
import unittest
from unittest import mock

from automations.alphalete_production import capture as C
from automations.alphalete_production import pages as P
from automations.alphalete_production import slack_post as SP

TODAY = dt.date(2026, 12, 1)


class FakeClient:
    def __init__(self, history=()):
        self.calls = []
        self.history = list(history)
        self.n = 0

    def _ts(self):
        self.n += 1
        return f"100.{self.n}"

    def chat_postMessage(self, **k):
        self.calls.append(("chat", k))
        return {"ts": self._ts()}

    def files_upload_v2(self, **k):
        self.calls.append(("upload", k))
        ts = self._ts()
        return {"ok": True, "files": [{"id": "F" + ts, "_ts": ts}]}

    def files_info(self, file):
        return {"file": {"shares": {"private": {"C1": [{"ts": "share-" + file}]}}}}

    def reactions_add(self, **k):
        pass

    def conversations_history(self, **k):
        return {"messages": [{"ts": "9.9", "text": t} for t in self.history]}

    def conversations_replies(self, **k):
        return {"messages": []}


def _caps():
    return [(dict(s), f"/x/{s['id']}.png") for s in P.SECTIONS
            if s["kind"] not in ("team", "zeros")]


class OutsideThreadTest(unittest.TestCase):
    def setUp(self):
        self.sleep = mock.patch.object(SP.time, "sleep", lambda s: None)
        self.sleep.start()
        os.environ.pop("ALPHALETE_NEW_THREAD", None)

    def tearDown(self):
        self.sleep.stop()

    def test_flags(self):
        by = {s["id"]: s for s in P.SECTIONS}
        self.assertTrue(by["highrollers"].get("on_parent"))
        self.assertTrue(by["rank_apps"].get("on_parent"))
        self.assertTrue(by["lanes"].get("own_post"))
        self.assertTrue(by["spectrum_sales"].get("own_post"))
        self.assertEqual(by["spectrum_sales"]["campaign"], "Spectrum")

    def test_fresh_post_layout(self):
        cl = FakeClient()
        caps = _caps()
        res = SP._post_thread(cl, "C1", caps, P.SECTIONS, TODAY)
        self.assertTrue(res["ok"])
        first = cl.calls[0]
        # parent = ONE upload with the header text + the 2 parent images
        self.assertEqual(first[0], "upload")
        self.assertIn("Alphalete Production 12/01/2026", first[1]["initial_comment"])
        self.assertEqual([f["filename"] for f in first[1]["file_uploads"]],
                         ["highrollers.png", "rank_apps.png"])
        self.assertNotIn("thread_ts", first[1])
        parent_ts = res["thread_ts"]
        self.assertTrue(parent_ts.startswith("share-"))
        # the 2 own posts: top-level (no thread_ts), captioned with the date
        own = [k for kind, k in cl.calls[1:] if "thread_ts" not in k]
        self.assertEqual([k["initial_comment"] for k in own],
                         ["*Spectrum Sales Board 12/01/2026*", "*Lanes 12/01/2026*"])
        # every image (incl. the parent + own ones) is still in the thread
        threaded = [k["filename"] for kind, k in cl.calls if k.get("thread_ts") == parent_ts]
        self.assertEqual(len(threaded), len(caps))

    def test_rerun_skips_own_posts_already_out(self):
        cl = FakeClient(history=["*:wolf: Alphalete Production 12/01/2026*",
                                 "*Lanes 12/01/2026*",
                                 "*Spectrum Sales Board 12/01/2026*"])
        caps = [c for c in _caps() if c[0]["id"] in ("lanes", "spectrum_sales")]
        SP._post_thread(cl, "C1", caps, P.SECTIONS, TODAY)
        top = [k for kind, k in cl.calls if "thread_ts" not in k]
        self.assertEqual(top, [])          # no new parent, no duplicate own posts

    def test_no_parent_images_is_plain_text(self):
        cl = FakeClient()
        caps = [c for c in _caps() if c[0]["id"] == "daily_production"]
        SP._post_thread(cl, "C1", caps, P.SECTIONS, TODAY)
        self.assertEqual(cl.calls[0][0], "chat")


class CampaignFilterTest(unittest.TestCase):
    def _grid(self, camps):
        rows = [["", "", "", "", "Campaign"], ["", "", ""], ["#", "", "Name"]]
        for i, c in enumerate(camps):
            rows.append([str(i), "", f"Rep {i}", "", c])
        rows.append(["", "", "", "", ""])
        rows.append(["", "", "TOTALS", "", ""])
        return rows

    def test_hides_everything_but_spectrum(self):
        g = self._grid(["Spectrum", "ATT", "Fiber-Wireless", "Spectrum"])
        self.assertEqual(C.campaign_hidden_values(g, 4, "Spectrum"),
                         ["", "ATT", "Fiber-Wireless"])

    def test_refuses_when_nobody_is_spectrum(self):
        g = self._grid(["ATT", "ATT"])
        with self.assertRaises(RuntimeError):
            C.campaign_hidden_values(g, 4, "Spectrum")


if __name__ == "__main__":
    unittest.main()
