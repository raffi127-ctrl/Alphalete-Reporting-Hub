"""B2B track for the 2nd-round auditor (raf/b2b.py).

    python -m unittest automations.audit_bot.test_b2b
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

RAF = Path(__file__).resolve().parent / "raf"
sys.path.insert(0, str(RAF))

import b2b  # noqa: E402

FILLED = dict(
    B2B_LAW_OF_AVERAGES="20 businesses a day, 8 good conversations, 1 signup",
    B2B_SCHEDULE="Monday-Friday 9am-6pm",
    B2B_FRAMING=("face-to-face with the business owner", "at their place of business"),
)


def _runtime(tmp: Path, owner_name: str, aliases=()) -> Path:
    (tmp / "slack_pending.json").write_text(json.dumps(
        {"slack-1790000000_000100": {"user": "U1"}}))
    (tmp / "reps.json").write_text(json.dumps(
        {"reps": {"U1": {"first_name": "Ana", "owner_id": "o1"}}}))
    (tmp / "owners.json").write_text(json.dumps(
        {"owners": [{"id": "o1", "name": owner_name, "aliases": list(aliases)}]}))
    return tmp


AUDIO = Path("slack-1790000000_000100_interview.m4a")


class Live(unittest.TestCase):
    """Raf filled all three blanks 2026-12-09 → B2B is on."""

    def test_on(self):
        self.assertTrue(b2b.ready())
        self.assertIn("Monday-Friday 8am-6pm + Saturday 9am-5pm", b2b.rules())
        # Eveliz 12/9: "business owner" was getting flagged under D2D grading.
        self.assertIn('"business owner"', b2b.rules())
        self.assertIn("NEVER flag it", b2b.rules())
        self.assertIn("we go directly to the business to speak with the business owner", b2b.rules())


@mock.patch.object(b2b, "B2B_FRAMING", None)
class Off(unittest.TestCase):
    """Any blank emptied → nobody changes."""

    def test_not_ready(self):
        self.assertFalse(b2b.ready())
        self.assertEqual(b2b.rules(), "")

    def test_b2b_owner_still_graded_d2d_while_off(self):
        with tempfile.TemporaryDirectory() as t:
            rt = _runtime(Path(t), "Eveliz Wright")
            self.assertEqual(b2b.track_for(AUDIO, rt), "d2d")


@mock.patch.multiple(b2b, **FILLED)
class On(unittest.TestCase):

    def track(self, owner, aliases=()):
        with tempfile.TemporaryDirectory() as t:
            return b2b.track_for(AUDIO, _runtime(Path(t), owner, aliases))

    def test_b2b_owners(self):
        for name in ("Eveliz Wright", "eveliz", "Roshan Amin Ahmad", "Max Johnson",
                     "Valeria Tristan"):
            self.assertEqual(self.track(name), "b2b", name)

    def test_alias_counts(self):
        self.assertEqual(self.track("Evelyn W.", aliases=["Eveliz"]), "b2b")

    def test_d2d_owners_untouched(self):
        for name in ("Ryan McSpadden", "Maxwell Smith", "Colten Wright", "Samuel Acay",
                     "Valeria Rodea", "Valeria Zavala", "Valeria"):
            self.assertEqual(self.track(name), "d2d", name)

    def test_new_rep_is_decided_from_the_recording(self):
        """Megan 12/9: a new rep's FIRST audit must already be the right
        campaign, so no owner on file = 'unknown' (Gemini decides), not D2D."""
        with tempfile.TemporaryDirectory() as t:
            rt = _runtime(Path(t), "Eveliz Wright")
            self.assertEqual(b2b.track_for(Path("manual_upload.m4a"), rt), "unknown")
            (rt / "reps.json").write_text(json.dumps({"reps": {"U1": {"owner_id": None}}}))
            self.assertEqual(b2b.track_for(AUDIO, rt), "unknown")
            (rt / "reps.json").write_text("not json")
            self.assertEqual(b2b.track_for(AUDIO, rt), "unknown")

    def test_decide_rules(self):
        known, decide = b2b.rules(), b2b.rules(decide_from_audio=True)
        self.assertIn("THIS IS A B2B INTERVIEW", known)
        self.assertNotIn("DECIDE FROM THE RECORDING", known)
        self.assertIn("DECIDE FROM THE RECORDING FIRST", decide)
        self.assertIn('IGNORE everything from here down', decide)
        # same B2B rules either way, only the opening differs
        self.assertEqual(known.split("## Posture Score", 1)[1],
                         decide.split("## Posture Score", 1)[1])

    def test_graded_b2b(self):
        self.assertTrue(b2b.graded_b2b("| Posture | B2B Framing | Pay Explanation | Overall |"))
        self.assertFalse(b2b.graded_b2b("| Posture | D2D Framing | Pay Explanation | Overall |"))

    def test_rules_carry_the_answers(self):
        r = b2b.rules()
        for v in (FILLED["B2B_LAW_OF_AVERAGES"], FILLED["B2B_SCHEDULE"],
                  *FILLED["B2B_FRAMING"], "| Posture | B2B Framing | Pay Explanation | Overall |"):
            self.assertIn(v, r)
        self.assertNotIn("{", r)


class Poster(unittest.TestCase):
    """The PDF's score box says B2B Framing only on a B2B report."""

    def setUp(self):
        try:
            import poster
        except Exception as e:  # noqa: BLE001 — weasyprint etc. only on the mini
            self.skipTest(f"poster not importable here: {e}")
        self.poster = poster

    def test_label(self):
        d2d = "| Posture | D2D Framing | Pay Explanation | Overall |\n|---|---|---|---|\n| 4/5 | 3/5 | 6/7 | 8/10 |\n"
        b = d2d.replace("D2D Framing", "B2B Framing")
        self.assertEqual(self.poster._parse_metadata(d2d)["framing_label"], "D2D Framing")
        m = self.poster._parse_metadata(b)
        self.assertEqual(m["framing_label"], "B2B Framing")
        self.assertEqual((m["d2d"], m["pay"], m["overall"]), ("3/5", "6/7", "8/10"))


if __name__ == "__main__":
    unittest.main()
