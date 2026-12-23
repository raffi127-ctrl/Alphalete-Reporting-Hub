"""Spectrum transfers: DD "D MARTIN" vs form "Durell Martin" (Maud 2026-12-23)."""
import datetime as dt
import unittest

from automations.commission_sheet.pct_transfers import spectrum_hits


def line(cust, rep="Aric Dale", day="12/7/2026", src="Spectrum", acct=""):
    return {"Customer Name": cust, "Rep Full Name": rep, "Sale Date": day,
            "_src": src, "_acct": acct}


class SpectrumHits(unittest.TestCase):
    DAY = dt.date(2026, 12, 7)

    def hits(self, form, *lines, acct="", frm="Aric Dale"):
        return spectrum_hits(form, acct, self.DAY, (frm, "Erron Ferrand"), list(lines))

    def test_initial_and_surname(self):
        self.assertEqual(self.hits("Durell Martin", line("D MARTIN")), [0])

    def test_two_word_surname(self):
        self.assertEqual(self.hits("Durell Ruvalcaba Santana", line("D RUVALCABA SANTANA")), [0])

    def test_other_person_rep_or_source(self):
        self.assertEqual(self.hits("Durell Martin", line("B MARTIN"), line("D MARTINEZ"),
                                   line("D MARTIN", rep="Jay Turnage"),
                                   line("D MARTIN", src=None)), [])

    def test_another_weeks_sale_needs_the_account(self):
        far = line("D MARTIN", day="11/7/2026", acct="8317100890191371")
        self.assertEqual(self.hits("Durell Martin", far), [])
        self.assertEqual(self.hits("Durell Martin", far, acct="8317100890191371"), [0])


class PnlNames(unittest.TestCase):
    def test_first_and_last_name(self):
        from automations.commission_sheet.rep_pnl import same_person
        self.assertFalse(same_person("Daniela Gonzalez", "Angel Gonzalez"))
        self.assertFalse(same_person("Jordan Ruiz", "Jordan Sullivan"))
        self.assertTrue(same_person("Justin Carlos Avila", "Justin Avila"))
        self.assertTrue(same_person("Pranish Shreshta", "Pranish Shrestha"))


if __name__ == "__main__":
    unittest.main()
