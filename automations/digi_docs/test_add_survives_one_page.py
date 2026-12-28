"""One slow page right after creating somebody never ends the add pass.

2026-12-28: the 10:30 add created Homer Cerda Jr, the "Add Sales Rep" button was
slow to appear, and the pass stopped on person 11 of 62.
Run: python -m unittest automations.digi_docs.test_add_survives_one_page
"""
import contextlib
import types
import unittest
from unittest import mock

from automations.digi_docs import run as R

MISSING = "not in the Add Sales Rep employee list"
SLOW = "couldn't click 'Add Sales Rep' — see the HTML dump above"


class Refused(RuntimeError):
    pass


class OVUploadError(RuntimeError):
    pass


class AddSurvives(unittest.TestCase):
    def _run(self, script):
        """script: {name: [outcome or exception, ...]} in call order."""
        calls = []

        def add(page, name, **kw):
            calls.append(name)
            step = script[name].pop(0)
            if isinstance(step, Exception):
                raise step
            return step

        ov = types.SimpleNamespace(Refused=Refused, add_sales_rep=add,
                                   present=lambda *a: False)
        people = [types.SimpleNamespace(name=n, person=object())
                  for n in script]
        post = types.SimpleNamespace(post_add_summary=lambda *a, **k: None,
                                     post_add_failures=lambda *a, **k: None,
                                     alert_failure=lambda *a, **k: None)
        added, refused = [], []
        import automations.digi_docs as pkg
        with mock.patch.dict("sys.modules",
                             {"automations.digi_docs.slack_post": post}), \
                mock.patch.object(pkg, "slack_post", post, create=True), \
                mock.patch.object(R, "_create_missing", return_value=True), \
                mock.patch.object(R, "_add_pass_should_yield", return_value=[]), \
                mock.patch.object(R, "_start_charter_bg"), \
                mock.patch.object(R, "_settings_for", return_value=None):
            R._work(ov, page_ctx=contextlib.nullcontext(object()), do_add=True,
                    do_send=False, send=[], add_list=people, dry=False,
                    added=added, done=[], refused=refused)
        return calls, added, refused

    def test_a_slow_page_after_creating_goes_to_the_back_of_the_line(self):
        calls, added, refused = self._run({
            "Homer Cerda Jr": [Refused(MISSING), OVUploadError(SLOW), "added"],
            "Janet Hawkins": ["added"]})
        self.assertEqual(calls[-1], "Homer Cerda Jr")
        self.assertEqual(added, ["Janet Hawkins", "Homer Cerda Jr"])
        self.assertEqual(refused, [])

    def test_still_failing_is_named_and_the_rest_are_added(self):
        _, added, refused = self._run({
            "Homer Cerda Jr": [Refused(MISSING), OVUploadError(SLOW),
                               Refused(MISSING), OVUploadError(SLOW)],
            "Janet Hawkins": ["added"]})
        self.assertEqual(added, ["Janet Hawkins"])
        self.assertEqual(len(refused), 1)
        self.assertIn("Homer Cerda Jr", refused[0])

    def test_a_button_that_never_appeared_gets_a_second_try(self):
        _, added, refused = self._run({
            "Felipe Garcia": [OVUploadError(SLOW), "added"]})
        self.assertEqual((added, refused), (["Felipe Garcia"], []))


if __name__ == "__main__":
    unittest.main()
