"""A ticked Blue Ink box (= Blue Ink shows them signed) is never sent again.

2026-12-08: two new starts who had already signed (one whose email was
corrected after the send, one the team hand-sent) were on the WILL SEND list,
because the list only checked our log and Blue Ink's by-email history.
Offline: no Sheets, no Blue Ink, nothing sent.
"""
import contextlib
import io
import unittest

from automations.blueink_docs import run
from automations.blueink_docs.roster import NewStart


def _person(first, last, email, tick="", row=10):
    return NewStart(first=first, last=last, email=email, phone="",
                    final_status="Showed Up To CR", bg_status="Passed",
                    friday="", trainer="", tab="D2D OBCL 12.7", row=row,
                    section=1, blueink_col=17, blueink_val=tick)


def _report(people, sent_map=None):
    with contextlib.redirect_stdout(io.StringIO()) as out:
        to_send, dupes = run._report(people, sent_map or {}, "D2D OBCL 12.7")
    return to_send, dupes, out.getvalue()


class SignedGuard(unittest.TestCase):
    def test_ticked_box_is_not_sent(self):
        done = _person("Alex", "Poe", "alex@example.com", "TRUE")
        to_send, dupes, out = _report([done])
        self.assertEqual(to_send, [])
        self.assertEqual(dupes, [])
        self.assertIn("already signed", out)

    def test_unticked_box_still_sends(self):
        new = _person("Pat", "Doe", "pat@example.com", "FALSE")
        blank = _person("Sam", "Roe", "sam@example.com", "", row=11)
        to_send, _, _ = _report([new, blank])
        self.assertEqual([p.name for p in to_send], ["Pat Doe", "Sam Roe"])

    def test_not_starting_reason_wins_over_tick(self):
        gone = _person("Lee", "Moe", "lee@example.com", "TRUE")
        gone.skip_reason = "Final Status says No Show"
        to_send, _, out = _report([gone])
        self.assertEqual(to_send, [])
        self.assertIn("No Show", out)


if __name__ == "__main__":
    unittest.main()
