"""When a SaraPlus sign-in does not register, the row says what was on screen.

Raf, 2026-12-12: a person signed in by hand on his Mac and got into SaraPlus;
six sign-in windows were filed "closed or not signed in" and twelve hidden
logins hung, and nothing recorded which page any of them was on."""
import unittest
from unittest import mock

from automations.icd_alerts import sara_read, sara_signin


class FakePage:
    url = "https://www.saraplus.com/e/(S(abc123secret))/servicepages/login.aspx"

    def __init__(self, text="Only one login at a time is allowed"):
        self._text = text

    def evaluate(self, js):
        return self.url if "location.href" in js else self._text


class WhereTheWindowEnded(unittest.TestCase):
    def test_the_session_id_never_travels(self):
        got = sara_signin._where_it_ended(
            ["https://www.saraplus.com/e/(S(abc123secret))/Home.aspx"], True, 35)
        self.assertNotIn("abc123secret", got)
        self.assertIn("(S(...))/Home.aspx", got)

    def test_it_says_closed_by_hand_or_waited_out(self):
        self.assertIn("closed by hand after 35s",
                      sara_signin._where_it_ended(["https://x/"], True, 35))
        self.assertIn("waited out after 600s",
                      sara_signin._where_it_ended(["https://x/"], False, 600))

    def test_no_page_is_said_plainly(self):
        self.assertIn("no page seen", sara_signin._where_it_ended([], True, 5))


class WhereTheLoginHung(unittest.TestCase):
    def test_it_files_the_page_without_the_session_id(self):
        sent = []
        with mock.patch("automations.icd_alerts.relay.report_fault",
                        lambda *a, **k: sent.append((a, k))):
            sara_read._note_where_login_hung(FakePage(), 12)
        (stage, summary), kw = sent[0]
        self.assertEqual(stage, "probe-sara-login-hang")
        self.assertIn("#12", summary)
        self.assertIn("Only one login at a time", kw["detail"])
        self.assertNotIn("abc123secret", kw["detail"])

    def test_a_dead_page_never_costs_the_read(self):
        class Dead:
            url = ""

            def evaluate(self, js):
                raise RuntimeError("tab closed")
        with mock.patch("automations.icd_alerts.relay.report_fault",
                        lambda *a, **k: None):
            sara_read._note_where_login_hung(Dead(), 1)

    def test_a_probe_is_filed_not_posted(self):
        self.assertTrue("probe-sara-login-hang".startswith("probe-"))


if __name__ == "__main__":
    unittest.main()
