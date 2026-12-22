"""The new required 'Await Call' template pick (Khalil, 2026-12-21)."""
import unittest

from automations.oat_processing import run as R


class _Page:
    def __init__(self, result):
        self.result, self.frames = result, []

    def evaluate(self, js):
        assert "await" in js
        return self.result

    def wait_for_timeout(self, ms):
        pass


class AwaitPick(unittest.TestCase):
    def setUp(self):
        R._AWAIT_SEEN_LOGGED.clear()

    def test_picks_await_call_ai(self):
        p = _Page({"seen": [{"name": "smsTmp", "cur": "-- Select --",
                             "opts": ["-- Select --", "Await Call SMS", "Await Call AI"]}],
                   "picked": "Await Call AI"})
        self.assertEqual(R.pick_await_template(p), "Await Call AI")

    def test_no_match_picks_nothing(self):
        p = _Page({"seen": [{"name": "smsTmp", "opts": ["Await Call SMS"]}], "picked": ""})
        self.assertEqual(R.pick_await_template(p), "")

    def test_page_without_the_choice_is_a_no_op(self):
        self.assertEqual(R.pick_await_template(_Page({"seen": [], "picked": ""})), "")

    def test_a_page_error_never_raises(self):
        class Boom(_Page):
            def evaluate(self, js):
                raise RuntimeError("detached")
        self.assertEqual(R.pick_await_template(Boom({})), "")

    def test_the_js_wants_await_call_ai_only(self):
        self.assertIn(r"await\s*call\s*ai", R._AWAIT_PICK_JS)


if __name__ == "__main__":
    unittest.main()
