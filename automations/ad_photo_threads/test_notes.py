"""python -m unittest automations.ad_photo_threads.test_notes"""
import unittest

from automations.ad_photo_threads import collect
from automations.ad_photo_threads.titles import TitleBook, norm


def _c(name, title, alt=()):
    return collect.Candidate(name, title, "x", "Qualify", "", "s",
                             ad=norm(title), alt_names=list(alt))


class NoteTests(unittest.TestCase):
    # Real lines off the 9/21 Irving 1st-rounds thread — one per interviewer style.
    def test_dash_style(self):
        ln = ("• Angie Barron  - Dallas, sales, marketing, customer service, looking for growth "
              "- can start asap - 3 stars :star:- Entry Level Sales Manager (Spanish Needed) ? Garland TX:white_check_mark:")
        c = _c("Angie Barron", "Entry Level Sales Manager (Spanish Needed) ? Garland TX")
        self.assertEqual(collect.note_from_line(ln, c),
                         "Dallas, sales, marketing, customer service, looking for growth - can start asap")

    def test_colon_style_stars_glued_to_title(self):
        ln = ("• Leerick Brooks: Dallas tx, target delivery, oil changing, can start asap "
              ":white_check_mark:3:star:Entry Level Assistant Manager, McKinney, TX")
        c = _c("Leerick Brooks", "Entry Level Assistant Manager, McKinney, TX")
        self.assertEqual(collect.note_from_line(ln, c),
                         "Dallas tx, target delivery, oil changing, can start asap")

    def test_star_row_style(self):
        ln = ("Devon Patrick - customer service - november 1st :white_check_mark::star::star::star::star:"
              "- Entry Level Customer Representative - AT&T (Spanish Required) ? Arlington TX")
        c = _c("Devon Patrick", "Entry Level Customer Representative - AT&T (Spanish Required) ? Arlington TX")
        self.assertEqual(collect.note_from_line(ln, c), "customer service - november 1st")

    def test_reject_reason_kept(self):
        ln = ("• Bryan Rosario: Puerto Rico, printer company, can start asap :x: declined, "
              "not willing to relocate, says the job description on indeed said it was remote ")
        c = _c("Bryan Rosario", "AT&T Sales Agent ? Arlington TX")
        self.assertEqual(collect.note_from_line(ln, c),
                         "Puerto Rico, printer company, can start asap declined, not willing to "
                         "relocate, says the job description on indeed said it was remote")

    def test_slack_spelling_and_other_ad_on_line(self):
        book = TitleBook(["Client Solutions Specialist - AT&T Services, Frisco, TX"] * 3)
        ln = ("• Shane Patrik - pringston, sales, car dealer - can start asap - 4 stars:star: "
              "- Client Solutions Specialist - AT&T Services, Frisco, TX:white_check_mark:")
        c = _c("Shane Patrick", "AT&T Sales Agent ? Arlington TX", alt=["Shane Patrik"])
        self.assertEqual(collect.candidate_line(ln, c), ln)
        self.assertEqual(collect.note_from_line(ln, c, book),
                         "pringston, sales, car dealer - can start asap")

    def test_a_teammates_question_is_not_a_description(self):
        # Eve 12/24 (made-up name): asked under the interviewer's reply.
        q = "Morning, <@U06AN63AWUS>! Which ad did Sam Rivers (12/18, 5:00 PM) apply to? Thanks!"
        self.assertTrue(collect.is_question({"text": q}))
        self.assertTrue(collect.is_question(
            {"text": "Hi <@U06AN63AWUS> Sam Rivers’s line has “[Ad]”. Which ad did she apply to?"}))
        # An interviewer's own line stays a description.
        self.assertFalse(collect.is_question({"text": ":white_check_mark:Sam Rivers//Cashier?//[Ad]"}))
        self.assertFalse(collect.is_question({"text": q + " :white_check_mark:"}))
        self.assertFalse(collect.is_question(
            {"text": q, "files": [{"mimetype": "image/png"}]}))
        self.assertFalse(collect.is_question({"text": "Sam Rivers - cashier, can start asap"}))

    def test_own_line_before_the_next_persons_ad(self):
        book = TitleBook(["Entry Level Assistant Manager Sales (Spanish Preferred)"] * 3
                         + ["AT&T Sales Representative"] * 3)
        text = (":white_check_mark: Sam Rivers//Cashier//Ad penAT&T Sales Representative //ASAP\n\n"
                ":x:Ana Lopez//Entry Level Assistant manager sales (Spanish preferred)//ASAP")
        c = collect.Candidate("Sam Rivers", "", "x", "", "", "s")
        self.assertEqual(collect.ad_in_reply(text, c, book), book.resolve("AT&T Sales Representative"))
        # The ad on the line under the name still counts (Khalil 10/21).
        self.assertEqual(collect.ad_in_reply("Sam Rivers\nAT&T Sales Representative", c, book),
                         book.resolve("AT&T Sales Representative"))

    def test_job_title_label_never_in_note(self):
        # Tre 12/15 shape (made-up names): the ad behind a "Job Title:" label,
        # sometimes spelled unlike any running ad, sometimes cut to "( )".
        c = _c("Sam Rivers", "Entry-Level Sales Associate")
        ln = "• Sam Rivers - Navy. Looking for a change.Job Title: Sales Assoc ✅ (3⭐)"
        self.assertEqual(collect.note_from_line(ln, c), "Navy. Looking for a change")
        ln = "• Sam Rivers - Target. ASAP. Job Title:Entry-Level Sales Associate ( ) ✅ (5⭐)"
        self.assertEqual(collect.note_from_line(ln, c), "Target. ASAP")
        ln = "• Sam Rivers - Job Title: Sales Assoc ✅ (4⭐)"
        self.assertEqual(collect.note_from_line(ln, c), "")

    def test_slack_markup_is_flattened(self):
        ln = "*Zoe Brooks: never turned on her camera <@U0BG45UHGLC|Jorge Pena>*"
        c = _c("Zoe Brooks", "AT&T Sales Agent ? Arlington TX")
        self.assertEqual(collect.note_from_line(ln, c), "never turned on her camera @Jorge Pena")


if __name__ == "__main__":
    unittest.main()


class CandidateBlockTests(unittest.TestCase):
    """Khalil 10/21: the name alone on its line, the ad on the next one."""

    def test_reads_down_to_the_next_bullet(self):
        from automations.ad_photo_threads.collect import candidate_block
        text = ("3:45\n• Guadalupe Flores\nMarketing coordinator. Event Marketing and Sales "
                "Assistant (Spanish required), Euless, TX.\n\n• Maria Cristina\nSales. "
                "AT&T Retail Associate - Sales (Spanish Required), McKinney, TX.:x:")
        got = candidate_block(text, "Guadalupe Flores")
        self.assertIn("Event Marketing", got)
        self.assertNotIn("McKinney", got)
        self.assertIn("McKinney", candidate_block(text, "Maria Cristina"))
        self.assertEqual(candidate_block(text, "Nobody Here"), "")
