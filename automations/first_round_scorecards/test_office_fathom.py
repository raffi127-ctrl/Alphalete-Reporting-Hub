"""Office thread: owner tag + Fathom links for FATHOM_LINKS offices (Raf, 2026-12-01).

    python -m unittest automations.first_round_scorecards.test_office_fathom
"""
import datetime as dt
import unittest
from unittest import mock

from automations.first_round_scorecards import office_post as op


# The tests need offices with and without a tag; since 12/02 nearly every
# office has one, so pin the mechanism to Isaiah alone here.
_REAL_LINKS = op.FATHOM_LINKS


def setUpModule():
    op.FATHOM_LINKS = {"Isaiah Revelle": "U05TRK2LV33"}


def tearDownModule():
    op.FATHOM_LINKS = _REAL_LINKS

DAY = dt.date(2026, 12, 1)


def _row(office, time, who="Ana"):
    return {"interviewer": who, "date": DAY.isoformat(), "time": time, "score": 70,
            "office": office, "doc": "d" + time, "flags": [], "missed": [], "coaching": []}


def _meeting(owner, hhmm, url):
    h, m = map(int, hhmm.split(":"))
    start = dt.datetime.combine(DAY, dt.time(h, m), tzinfo=op.fathom.CT)
    return {"owner": owner, "share_url": url,
            "recording_start_time": start.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


class FathomLinks(unittest.TestCase):
    def test_links_match_owner_and_minute(self):
        rows = [_row("Isaiah Revelle", "10:00"), _row("Isaiah Revelle", "11:30"),
                _row("Carlos Hidalgo", "10:00")]
        op.add_fathom(rows, DAY, meetings=[_meeting("Isaiah Revelle", "10:00", "https://f/a"),
                                           _meeting("Carlos Hidalgo", "10:00", "https://f/c")],
                      doc_link=lambda d: "")
        self.assertEqual(rows[0]["fathom"], "https://f/a")
        self.assertEqual(rows[1]["fathom"], "")          # no recording at 11:30
        self.assertNotIn("fathom", rows[2])              # not a FATHOM_LINKS office

    def test_missing_link_read_from_the_audit_doc(self):
        # Gabby 12/1 1:47 PM: graded from Fathom, not in the day's list -> doc's link
        rows = [_row("Isaiah Revelle", "13:47"), _row("Isaiah Revelle", "10:00")]
        rows[0]["doc"], rows[1]["doc"] = "d1", "d2"
        asked = []
        op.add_fathom(rows, DAY, meetings=[_meeting("Isaiah Revelle", "10:00", "https://f/a")],
                      doc_link=lambda d: asked.append(d) or "https://f/doc")
        self.assertEqual(rows[0]["fathom"], "https://f/doc")
        self.assertEqual(rows[1]["fathom"], "https://f/a")
        self.assertEqual(asked, ["d1"])                  # only the one missing a link

    def test_reply_lists_recordings(self):
        r = _row("Isaiah Revelle", "10:00")
        r["fathom"] = "https://f/a"
        text = op.person_text("Ana", 70, [r])
        self.assertIn("🎥 *Fathom recordings:*  <https://f/a|10:00 AM>", text)

    def test_head_tags_owner_live_not_in_sample(self):
        live = op.head_text("Isaiah Revelle", DAY)
        self.assertIn("<@U05TRK2LV33>", live)
        self.assertNotIn("<@", op.head_text("Isaiah Revelle", DAY, sample=True))
        self.assertNotIn("<@", op.head_text("Carlos Hidalgo", DAY))
        with mock.patch.dict(op.FATHOM_LINKS, {"Rafael Hidalgo": "U045Z8N0ZQC"}):
            raf = op.head_text("Rafael Hidalgo", DAY)             # asked off, 2026-12-26
        self.assertNotIn("<@", raf)
        self.assertIn("recordings are in the thread", raf)
        # restyle finds the thread by its first line: unchanged
        self.assertEqual(live.split("\n")[0], op.head_text("Carlos Hidalgo", DAY)
                         .replace("Carlos Hidalgo", "Isaiah Revelle"))


class Scores(unittest.TestCase):
    """Megan, 2026-12-14: "their grades should also be shown on the cards
    posted in the recruiting chats"."""

    def test_office_threads_show_scores(self):
        self.assertTrue(op.SHOW_SCORES)

    def test_scores_in_the_overview_and_the_pdf_note(self):
        rows = [_row("Carlos Hidalgo", "10:00", who="Zoe"), _row("Carlos Hidalgo", "11:00", who="Bo")]
        rows[0]["score"], rows[1]["score"] = 30, 90
        _, _, _, replies = op.posts(rows, DAY)[0]
        self.assertIn("/100", replies[0][1])
        self.assertIn("🟢  Bo — *90*", replies[0][1])
        self.assertEqual(op.pdf_note("Bo", [rows[1]]).split("\n")[0],
                         "*Bo* — 90/100 🟢  ·  1 interview")


class NoScores(unittest.TestCase):
    """Camila, 2026-12-01: scores for her + Perla, not for the interviewers.
    Megan, 2026-12-14: scores back on in the office threads. The no-score
    format stays one switch away, so these run it with the switch off."""

    def setUp(self):
        self._show, op.SHOW_SCORES = op.SHOW_SCORES, False

    def tearDown(self):
        op.SHOW_SCORES = self._show

    def test_no_score_color_or_ranking_in_the_thread(self):
        rows = [_row("Carlos Hidalgo", "10:00", who="Zoe"), _row("Carlos Hidalgo", "11:00", who="Bo")]
        rows[0]["score"], rows[1]["score"] = 30, 90
        _, _, _, replies = op.posts(rows, DAY)[0]
        self.assertEqual([n for n, _ in replies], [op.OVERVIEW, "Bo", "Zoe"])   # by name
        self.assertEqual(replies[0][1], "Today's 1st rounds: *2 interviews*\n\n"
                                        "• Bo — 1 interview\n• Zoe — 1 interview")
        for _, text in replies:
            self.assertNotIn("/100", text)
            for dot in ("🔴", "🔵", "🟢"):
                self.assertNotIn(dot, text)
        self.assertTrue(replies[1][1].startswith(op.DIVIDER + "\n*Bo* — 1 interview"))
        self.assertEqual(op._reply_name(replies[1][1]), "Bo")      # restyle still finds it

    def test_pdf_note_has_no_score(self):
        self.assertEqual(op.pdf_note("Ana", [_row("Carlos Hidalgo", "10:00")]).split("\n")[0],
                         "*Ana* — 1 interview")

    def test_summary_keeps_the_scores(self):
        text = op.summary_text([_row("Carlos Hidalgo", "10:00")], DAY)
        self.assertIn("70 - *Ana*", text)          # Megan 12/11: score first


if __name__ == "__main__":
    unittest.main()
