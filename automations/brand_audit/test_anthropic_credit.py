"""The plan-credit keys are tried first; the main key answers everything else."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import httpx

from automations.brand_audit import anthropic_credit as ac
from automations.brand_audit import credentials

MAIN, CREDIT_A, CREDIT_B = "sk-main", "sk-credit-a", "sk-credit-b"
URL = "https://api.anthropic.com/v1/messages"
OK = {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
      "content": [{"type": "text", "text": "hi"}], "stop_reason": "end_turn",
      "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
USED_UP = {"type": "error", "error": {"type": "invalid_request_error", "message":
           "Your credit balance is too low to access the Anthropic API."}}


class Fake:
    """Inner transport: answers per key, records which keys were used."""

    def __init__(self, answers):
        self.answers, self.seen = answers, []

    def __call__(self, request):
        key = request.headers.get("x-api-key")
        self.seen.append(key)
        status, body = self.answers.get(key, (200, OK))
        return httpx.Response(status, json=body)


class CreditFirstTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = mock.patch.object(ac, "SPENT_PATH", Path(self.tmp.name) / "spent.json")
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def send(self, fake, keys, method="POST", url=URL):
        t = ac.CreditFirstTransport(keys, inner=httpx.MockTransport(fake))
        with httpx.Client(transport=t, headers={"x-api-key": MAIN}) as c:
            return c.request(method, url, json={"model": "m", "max_tokens": 1, "messages": []})

    def test_credit_key_answers_when_it_has_credit(self):
        fake = Fake({})
        self.assertEqual(self.send(fake, [CREDIT_A]).status_code, 200)
        self.assertEqual(fake.seen, [CREDIT_A])

    def test_used_up_key_is_skipped_for_a_day_then_tried_again(self):
        fake = Fake({CREDIT_A: (400, USED_UP)})
        self.assertEqual(self.send(fake, [CREDIT_A, CREDIT_B]).status_code, 200)
        self.assertEqual(fake.seen, [CREDIT_A, CREDIT_B])
        fake.seen.clear()
        self.send(fake, [CREDIT_A, CREDIT_B])
        self.assertEqual(fake.seen, [CREDIT_B])           # A skipped today
        with mock.patch.object(ac.time, "time", return_value=time.time() + ac.RETRY_AFTER_S + 1):
            fake.seen.clear()
            self.send(fake, [CREDIT_A, CREDIT_B])
        self.assertEqual(fake.seen, [CREDIT_A, CREDIT_B])  # tried again a day later

    def test_all_used_up_falls_back_to_main_key(self):
        fake = Fake({CREDIT_A: (400, USED_UP), CREDIT_B: (400, USED_UP)})
        r = self.send(fake, [CREDIT_A, CREDIT_B])
        self.assertEqual((r.status_code, r.json()["id"]), (200, "msg_1"))
        self.assertEqual(fake.seen, [CREDIT_A, CREDIT_B, MAIN])

    def test_rate_limit_goes_to_main_without_marking_spent(self):
        fake = Fake({CREDIT_A: (429, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow"}})})
        self.assertEqual(self.send(fake, [CREDIT_A]).status_code, 200)
        self.assertEqual(fake.seen, [CREDIT_A, MAIN])
        self.assertEqual(ac.live_keys([CREDIT_A]), [CREDIT_A])

    def test_a_real_bad_request_comes_back_as_is(self):
        bad = {"type": "error", "error": {"type": "invalid_request_error", "message": "max_tokens: required"}}
        fake = Fake({CREDIT_A: (400, bad)})
        r = self.send(fake, [CREDIT_A])
        self.assertEqual((r.status_code, r.json()), (400, bad))
        self.assertEqual(fake.seen, [CREDIT_A])

    def test_batches_stay_on_the_main_key(self):
        fake = Fake({})
        for method, url in (("POST", URL + "/batches"), ("GET", URL + "/batches/msgbatch_1"),
                            ("GET", URL + "/batches/msgbatch_1/results"),
                            ("POST", URL + "/batches/msgbatch_1/cancel")):
            self.send(fake, [CREDIT_A], method=method, url=url)
        self.assertEqual(fake.seen, [MAIN] * 4)

    def test_other_endpoints_use_the_main_key(self):
        fake = Fake({})
        self.send(fake, [CREDIT_A], method="GET", url="https://api.anthropic.com/v1/models")
        self.assertEqual(fake.seen, [MAIN])


class ClientTest(unittest.TestCase):
    def test_no_credit_keys_sends_everything_on_the_main_key(self):
        with mock.patch.object(credentials, "_file", return_value={"anthropic_api_key": MAIN}), \
                mock.patch.dict("os.environ", {"ANTHROPIC_CREDIT_KEYS": ""}):
            c = credentials.anthropic_client(max_retries=1)
        self.assertEqual((c.api_key, c.max_retries), (MAIN, 1))
        self.assertEqual(c._client._transport._keys, [])

    def test_sdk_call_is_answered_on_the_credit_key(self):
        fake = Fake({})
        keys = {"anthropic_api_key": MAIN, "anthropic_credit_keys": [CREDIT_A]}
        real = ac.CreditFirstTransport.__init__

        def init(self, k, inner=None):
            real(self, k, inner=httpx.MockTransport(fake))

        with mock.patch.object(credentials, "_file", return_value=keys), \
                mock.patch.object(ac.CreditFirstTransport, "__init__", init):
            msg = credentials.anthropic_client(max_retries=0).messages.create(
                model="claude-opus-5-5", max_tokens=1, messages=[{"role": "user", "content": "hi"}])
        self.assertEqual((msg.content[0].text, fake.seen), ("hi", [CREDIT_A]))

    def test_keys_from_env_comma_list(self):
        with mock.patch.object(credentials, "_file", return_value={}), \
                mock.patch.dict("os.environ", {"ANTHROPIC_CREDIT_KEYS": " a , b ,"}):
            self.assertEqual(credentials.anthropic_credit_keys(), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
