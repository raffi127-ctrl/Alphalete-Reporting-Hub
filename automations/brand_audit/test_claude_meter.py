"""Every answered Claude call is logged per automation; the meter never breaks a call."""
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

from automations.brand_audit import anthropic_credit as ac
from automations.brand_audit import claude_meter as cm

URL = "https://api.anthropic.com/v1/messages"
MSG = {"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
       "content": [{"type": "text", "text": "hi"}], "stop_reason": "end_turn", "stop_sequence": None,
       "usage": {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 3000,
                 "cache_creation_input_tokens": 0}}
SSE = "".join(f"event: {t}\ndata: {json.dumps(d)}\n\n" for t, d in [
    ("message_start", {"type": "message_start", "message": dict(MSG, content=[], usage={
        "input_tokens": 500, "output_tokens": 1, "cache_read_input_tokens": 0,
        "cache_creation_input_tokens": 2600})}),
    ("content_block_delta", {"type": "content_block_delta", "index": 0,
                             "delta": {"type": "text_delta", "text": "hi"}}),
    ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn"},
                       "usage": {"output_tokens": 900}}),
    ("message_stop", {"type": "message_stop"})])


class MeterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for target, value in ((cm, {"LOG_DIR": self.dir, "SUMMARY": self.dir / "summary.log"}),
                              (ac, {"SPENT_PATH": self.dir / "spent.json"})):
            for name, v in value.items():
                p = mock.patch.object(target, name, v)
                p.start()
                self.addCleanup(p.stop)

    def rows(self):
        files = list(self.dir.glob("claude-usage-*.jsonl"))
        return [json.loads(l) for f in files for l in f.read_text().splitlines()]

    def call(self, handler, url=URL, keys=()):
        t = ac.CreditFirstTransport(list(keys), inner=httpx.MockTransport(handler))
        with httpx.Client(transport=t, headers={"x-api-key": "sk-main"}) as c:
            r = c.post(url, json={"model": "m", "max_tokens": 1, "messages": []})
            return r.status_code, r.content

    def test_json_answer_is_logged_with_job_and_price(self):
        status, body = self.call(lambda req: httpx.Response(200, json=MSG))
        self.assertEqual((status, json.loads(body)["id"]), (200, "m"))   # answer untouched
        [row] = self.rows()
        self.assertEqual((row["job"], row["acct"], row["model"]),
                         ("brand_audit/test_claude_meter", "main", "claude-opus-5-5"))
        self.assertAlmostEqual(row["usd"], (1000 * 4 + 3000 * 0.4 + 200 * 20) / 1e6)

    def test_gzipped_stream_is_logged_on_the_credit_key(self):
        def handler(req):
            return httpx.Response(200, content=gzip.compress(SSE.encode()),
                                  headers={"content-type": "text/event-stream", "content-encoding": "gzip"})
        status, body = self.call(handler, keys=["sk-credit"])
        self.assertIn(b"message_stop", body)
        [row] = self.rows()
        self.assertEqual((row["in"], row["out"], row["cache_write"], row["acct"]), (500, 900, 2600, "credit"))

    def test_batch_results_are_logged_at_half_price(self):
        lines = [{"custom_id": "a", "result": {"type": "succeeded", "message": MSG}},
                 {"custom_id": "b", "result": {"type": "errored", "error": {}}}]
        body = "\n".join(json.dumps(l) for l in lines).encode()
        t = ac.CreditFirstTransport(["sk-credit"], inner=httpx.MockTransport(
            lambda req: httpx.Response(200, content=body,
                                       headers={"content-type": "application/binary"})))
        with httpx.Client(transport=t) as c:
            self.assertEqual(c.get(URL + "/batches/msgbatch_1/results").content, body)
            c.get(URL + "/batches/msgbatch_1")                       # status check: not counted
        [row] = self.rows()
        self.assertEqual(row["acct"], "batch")
        self.assertAlmostEqual(row["usd"], (1000 * 4 + 3000 * 0.4 + 200 * 20) / 1e6 / 2)

    def test_credit_batch_results_count_as_free_credit(self):
        line = {"custom_id": "a", "result": {"type": "succeeded", "message": MSG}}
        p = mock.patch.object(ac, "BATCHES_PATH", self.dir / "batches.json")
        p.start()
        self.addCleanup(p.stop)
        ac._remember_batch("msgbatch_9", "sk-credit")
        t = ac.CreditFirstTransport(["sk-credit"], inner=httpx.MockTransport(
            lambda req: httpx.Response(200, content=json.dumps(line).encode())))
        with httpx.Client(transport=t) as c:
            c.get(URL + "/batches/msgbatch_9/results")
        [row] = self.rows()
        self.assertEqual(row["acct"], "credit-batch")
        path = next(self.dir.glob("claude-usage-*.jsonl"))
        self.assertIn(f"${row['usd']:.2f} of it on free credit", cm.summary_lines(path)[0])

    def test_free_and_failed_calls_are_not_logged(self):
        self.call(lambda req: httpx.Response(200, json={"input_tokens": 5}), url=URL + "/count_tokens")
        self.call(lambda req: httpx.Response(400, json={"type": "error", "error": {"message": "bad"}}))
        self.assertEqual(self.rows(), [])

    def test_a_broken_meter_never_breaks_the_call(self):
        with mock.patch.object(cm, "record", side_effect=OSError("disk full")):
            status, body = self.call(lambda req: httpx.Response(200, json=MSG))
        self.assertEqual((status, json.loads(body)["id"]), (200, "m"))

    def test_summary_ranks_jobs_most_expensive_first(self):
        for job, out in (("cheap/job", 10), ("big/job", 100000), ("big/job", 100000)):
            cm.record(job, "main", "claude-opus-5-5", {"input_tokens": 0, "output_tokens": out})
        path = next(self.dir.glob("claude-usage-*.jsonl"))
        lines = cm.summary_lines(path)
        self.assertIn("$4.00 total", lines[0])
        self.assertEqual(lines[1:], ["$4.00 big/job (2)", "$0.00 cheap/job (1)"])

    def test_prices_pick_the_longest_matching_model(self):
        self.assertEqual(cm.price("claude-opus-5-5"), (4, 20))
        self.assertEqual(cm.price("claude-opus-5"), (5, 25))
        self.assertEqual(cm.price("claude-haiku-5-5"), (0.10, 0.50))
        self.assertEqual(cm.price("claude-sonnet-5"), (2, 10))


if __name__ == "__main__":
    unittest.main()
