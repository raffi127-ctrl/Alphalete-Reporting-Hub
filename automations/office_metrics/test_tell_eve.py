"""Lucy tells Eve whether an office's email went out, only on the days asked."""
import datetime as dt
import unittest

from automations.office_metrics import email_digest as D
from automations.office_metrics.offices import OFFICES

DAY = dt.date(2027, 1, 1)


class FakeSlack:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    def chat_postMessage(self, **kw):
        if self.fail:
            raise RuntimeError("slack down")
        self.sent.append(kw)


class TellEve(unittest.TestCase):
    def setUp(self):
        self.o, self.c = OFFICES["alex-roberts"], FakeSlack()

    def test_sent(self):
        self.assertTrue(D.tell_eve(self.o, {"ok": True, "boards": 18}, day=DAY, client=self.c))
        self.assertEqual(self.c.sent[0]["channel"], D.EVE_SLACK)
        self.assertIn("Salió", self.c.sent[0]["text"])

    def test_not_sent_says_why(self):
        D.tell_eve(self.o, {"ok": False, "reason": "no boards"}, day=DAY, client=self.c)
        self.assertIn("NO salió: no boards", self.c.sent[0]["text"])

    def test_other_days_and_offices_are_silent(self):
        self.assertFalse(D.tell_eve(self.o, {"ok": True}, day=dt.date(2027, 1, 2), client=self.c))
        self.assertFalse(D.tell_eve(OFFICES["christian"], {"ok": True}, day=DAY, client=self.c))
        self.assertEqual(self.c.sent, [])

    def test_slack_down_does_not_raise(self):
        self.assertFalse(D.tell_eve(self.o, {"ok": True}, day=DAY, client=FakeSlack(fail=True)))


if __name__ == "__main__":
    unittest.main()
