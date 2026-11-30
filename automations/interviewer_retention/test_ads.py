"""Card 3.9.5: Ad Title + Star Rating from AppStream's Retention Details list.

    python -m unittest automations.interviewer_retention.test_ads
"""
import datetime as dt
import unittest

from automations.interviewer_retention import read as rd
from automations.interviewer_retention import write as wr


class CleanAd(unittest.TestCase):
    def test_prefixes_go(self):
        self.assertEqual(rd.clean_ad("[Action required] New application for AT&T Sales Rep, Frisco, TX"),
                         "AT&T Sales Rep, Frisco, TX")
        self.assertEqual(rd.clean_ad("Indeed / Retail Sales Associate"), "Retail Sales Associate")
        self.assertEqual(rd.clean_ad("Brand Ambassador - Dallas"), "Brand Ambassador - Dallas")
        self.assertEqual(rd.clean_ad(""), "")


class Star(unittest.TestCase):
    def test_dropdown_words(self):
        self.assertEqual(rd.star("3"), "3 Star")
        self.assertEqual(rd.star("5.0"), "5 Star")
        self.assertEqual(rd.star("0"), "")       # unrated -> blank, like the typed rows
        self.assertEqual(rd.star(""), "")


class AddAds(unittest.TestCase):
    def test_same_name_same_day_only(self):
        d = dt.date(2026, 11, 24)
        people = [{"key": "ana lopez", "date1": d}, {"key": "ana lopez", "date1": d + dt.timedelta(days=1)}]
        rd.add_ads(people, {d: [{"key": "ana lopez", "ad": "Sales Rep", "rating": "4 Star"}]})
        self.assertEqual((people[0]["ad"], people[0]["rating"]), ("Sales Rep", "4 Star"))
        self.assertEqual((people[1]["ad"], people[1]["rating"]), ("", ""))


class NeverBlanked(unittest.TestCase):
    def test_empty_ad_or_rating_is_not_written(self):
        self.assertIn("ad", wr.FILL_ONLY)
        self.assertIn("rating", wr.FILL_ONLY)


if __name__ == "__main__":
    unittest.main()
