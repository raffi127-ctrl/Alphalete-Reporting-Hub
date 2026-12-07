"""python -m unittest automations.first_round_scorecards.test_uploads"""
import datetime as dt
import unittest

from automations.first_round_scorecards import uploads as u

ROSTER = ["Agustina Gomez", "Belen Chiara Vazquez", "Camila Geraci", "Carmen Molina",
          "Emilia Serrano", "Francesca Oderda Subrini", "Luciana Garcia", "Nicole Paz",
          "Violeta Bracamonte Lucca", "Jessica Funes"]
DAY = dt.date(2026, 12, 7)


class Match(unittest.TestCase):
    def test_tracker_spellings(self):
        for seen, want in [("Agustina Gómez", "Agustina Gomez"), ("Agustina", "Agustina Gomez"),
                           ("Belén Vazques", "Belen Chiara Vazquez"), ("Camila G", "Camila Geraci"),
                           ("Carmen", "Carmen Molina"), ("Francesa Oderda Subrini", "Francesca Oderda Subrini"),
                           ("Luciana García Cayetano", "Luciana Garcia"), ("Nicole Garcia", "Nicole Paz"),
                           ("Violeta Bracamonte", "Violeta Bracamonte Lucca")]:
            self.assertEqual(u.match(seen, ROSTER), want, seen)

    def test_not_on_list(self):
        for seen in ["Camila Paredes", "Gonzalo Serrano", "Rafaela Ali", "Jess Seinfeld", "Owner", ""]:
            self.assertIsNone(u.match(seen, ROSTER), seen)


class Check(unittest.TestCase):
    def test_day(self):
        tracker = [["2026-12-07", "Camila G"], ["2026-12-07", "Camila Geraci"],
                   ["2026-12-07", "Carmen"], ["2026-12-07", "Rafaela Ali"],
                   ["2026-12-06", "Nicole Paz"], ["2026-12-07", "Jessica Funes"]]
        roster = [[n, "Sí"] for n in ROSTER] + [["Old Girl", "No"]]
        ups = [["2026-12-07", "Carmen Molina", "link", "2026-12-07 14:23"],
               ["2026-12-06", "Camila Geraci", "link"]]
        res = u.check(DAY, tracker, roster, ups)
        self.assertEqual(res["missing"], ["Camila Geraci", "Jessica Funes"])
        self.assertEqual(res["uploaded"], ["Carmen Molina"])
        self.assertEqual(res["not_listed"], ["Rafaela Ali"])

    def test_inactive_not_tagged(self):
        res = u.check(DAY, [["2026-12-07", "Old Girl"]], [["Old Girl", "No"]], [])
        self.assertEqual(res["missing"], [])

    def test_text_tags_and_preview(self):
        res = {"missing": ["Camila Geraci", "Jessica Funes"], "uploaded": ["Carmen Molina"]}
        live = u.day_text(DAY, res)
        self.assertIn("<@U09B9F26QD9>", live)
        self.assertIn("*Jessica Funes*", live)          # no Slack ID -> name
        self.assertIn("1 of 3 uploaded", live)
        self.assertNotIn("<@", u.day_text(DAY, res, tag=False))

    def test_all_uploaded(self):
        txt = u.day_text(DAY, {"missing": [], "uploaded": ["Carmen Molina"]})
        self.assertIn("Everyone who interviewed today uploaded (1 of 1)", txt)

    def test_due(self):
        ct = dt.timezone(dt.timedelta(hours=-6))
        u._state = lambda: {"days": ["2026-12-04"]}
        self.assertFalse(u.due(dt.datetime(2026, 12, 7, 16, 30, tzinfo=ct)))
        self.assertTrue(u.due(dt.datetime(2026, 12, 7, 16, 45, tzinfo=ct)))
        self.assertFalse(u.due(dt.datetime(2026, 12, 4, 17, 0, tzinfo=ct)))   # done
        self.assertFalse(u.due(dt.datetime(2026, 12, 5, 17, 0, tzinfo=ct)))   # Saturday



class NoUploadTest(unittest.TestCase):
    def test_camila_paredes_never_tagged_nor_reported(self):
        res = u.check(DAY, [["2026-12-07", "Camila Paredes"], ["2026-12-07", "Carmen"]],
                       [["Carmen Molina", "Sí"], ["Camila Paredes", "Sí"]], [])
        self.assertEqual(res["missing"], ["Carmen Molina"])
        self.assertEqual(res["not_listed"], [])


class OpeningTest(unittest.TestCase):
    def test_thread_opens_tagging_camila_and_perla_only(self):
        txt = u.opening_text(DAY)
        self.assertIn("<@U07FWSYP3NV> <@U07R68ZGHT6>", txt)    # Camila + Perla
        self.assertEqual(txt.count("<@"), 2)                     # no interviewers here
        self.assertTrue(txt.startswith(u.day_title(DAY)))
        self.assertNotIn("<@", u.opening_text(DAY, tag=False))     # preview to Eve
        self.assertIn("Monday 12/7", txt)                        # one thread per day
        self.assertNotIn("WE ", txt)


if __name__ == "__main__":
    unittest.main()
