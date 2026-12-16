"""Every office's script on Camila's sheet, read line by line (2026-12-16):
the grader checks what each office's own PDF says."""
import re
import unittest

from automations.first_round_scorecards import grade


def portions(office):
    return dict(grade.build(office)["portions"])


def rules(office):
    return dict(re.findall(r"^- (\w+): (.*)$", grade.build(office)["rules"], re.M))


class Formats(unittest.TestCase):
    def test_frank_and_jose_book_the_2nd_round_on_the_call(self):
        for office in ("Frank Matos", "José Velazquez"):
            p = portions(office)
            self.assertIn("Are you available tomorrow or the day after?", p["wrap_up"])
            self.assertIn("within 6 months to oversee one of our big clients", p["management"])

    def test_colten_and_ryan_on_the_scripts_the_sheet_links(self):
        # Megan 12/16: "use whatever is linked on the sheet"
        self.assertEqual(grade.build("Colten Wright")["rules"].replace("Doral", ""),
                         grade.build("Jairo Ruiz")["rules"].replace("Doral", ""))
        self.assertIn("Are you available tomorrow or the day after?",
                      portions("Colten Wright")["wrap_up"])
        ryan, roshan = grade.build("Ryan McSpadden"), grade.build("Roshan Ahmad")
        self.assertEqual(ryan["portions"], roshan["portions"])
        self.assertEqual(ryan["rules"], roshan["rules"])

    def test_drew_gets_the_call_before_5pm(self):
        self.assertEqual(portions("Drew Tepper")["wrap_up"], grade.WRAP_UP)
        self.assertNotIn("hiring manager will be expecting", rules("Drew Tepper")["cancel_ok"])


class ShowUp(unittest.TestCase):
    def test_booking_offices_offer_tomorrow_and_expect_them(self):
        for office in ("Jairo Ruiz", "George Delgado", "Samuel Acay", "Frank Matos"):
            r = rules(office)
            self.assertIn("tomorrow or the day after", r["wrap_up"], office)
            self.assertIn("hiring manager will be expecting", r["wrap_up"], office)
            self.assertIn("hiring manager will be expecting", portions(office)["wrap_up"], office)
            # the script's own "let us know" line isn't telling them it's fine to cancel
            self.assertIn("is NOT this flag", r["cancel_ok"], office)

    def test_box_script_says_tomorrow_and_phone_on_you(self):
        r = rules("Roshan Ahmad")["wrap_up"]
        self.assertIn("2nd round is tomorrow", r)
        self.assertIn("phone on them", r)


class Lines(unittest.TestCase):
    def test_face_to_face_as_every_pdf_says_it(self):
        for office in ("Rafael Hidalgo", "Atef Choudhury", "Nii Teiko"):
            self.assertTrue(portions(office)["face_to_face"].endswith(
                "call center work or anything like that."), office)

    def test_pay_check_in_only_where_the_script_has_it(self):
        for office in ("Rafael Hidalgo", "Omar Mohammad", "Miguel Zaragoza"):
            self.assertIn("comfortable compensation", portions(office)["check_ins"], office)
            self.assertIn("comfortable compensation", rules(office)["check_ins"], office)
        for office in ("Atef Choudhury", "Cody Cannon", "Isaiah Revelle", "Rashad Reed",
                       "Nii Teiko", "Nicolas Lujan", "Hasan Salame"):
            self.assertNotIn("comfortable compensation", portions(office)["check_ins"], office)
            self.assertNotIn("comfortable compensation", rules(office)["check_ins"], office)

    def test_pay_numbers_from_each_pdf(self):
        for office in ("Hasan Salame", "Joshua Ghorbani", "Nicolas Lujan"):
            p = portions(office)
            self.assertIn("$900 - $1200", p["pay_entry"], office)
            self.assertIn("$110k - $150k", p["pay_executive"], office)
        self.assertIn("$800 - $1200", portions("Miguel Zaragoza")["pay_entry"])
        self.assertIn("$1000 - $1500", portions("Rafael Hidalgo")["pay_entry"])

    def test_sheet_hours_or_the_pdfs_40_hours(self):
        for office in ("Khalil Mansour", "Omar Mohammad"):
            self.assertIn("either counts", rules(office)["schedule"], office)
        self.assertNotIn("either counts", rules("Rafael Hidalgo")["schedule"])

    def test_ellens_pay_numbers(self):
        r = rules("Ellen Dent")
        self.assertIn("$800 a week", r["off_script_pay"])
        self.assertIn("$160,000-180,000", r["off_script_pay"])
        self.assertIn("NOT a flag", r["base_pay"])


class PushedTo2nd(unittest.TestCase):
    def test_the_intro_line_is_not_the_flag(self):
        self.assertIn("own intro", rules("Atef Choudhury")["pushed_to_2nd"])

    def test_profits_leaves_the_day_to_day_too(self):
        r = rules("Jairo Ruiz")["pushed_to_2nd"]
        self.assertIn("the day-to-day details", r)
        self.assertNotIn("the day-to-day details", rules("Rafael Hidalgo")["pushed_to_2nd"])


if __name__ == "__main__":
    unittest.main()
