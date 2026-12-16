"""Camila's office sheet (2026-12-16) laid on top of each office's script."""
import json
import unittest
from unittest import mock

from automations.first_round_scorecards import grade, office_facts, script_watch


def portions(office):
    return dict(grade.build(office)["portions"])


class Snapshot(unittest.TestCase):
    def test_every_office_in_the_sheet_is_graded_as_itself(self):
        facts = office_facts.load()
        self.assertGreaterEqual(len(facts), 33)
        self.assertEqual([o for o in facts if o not in grade.OFFICES], [])

    def test_no_notes_column(self):
        # the sheet's NOTES (age limits, ...) never reach grading
        for f in office_facts.load().values():
            self.assertEqual(set(f), {"city", "pay", "schedule", "schedule_raw", "script_raw"})

    def test_sheet_spellings(self):
        self.assertEqual(grade.office_for("Oren Shezab"), "Oren Shezab")
        self.assertEqual(grade.office_for("Omar Mohammed"), "Omar Mohammad")
        self.assertEqual(grade.office_for("Jose Velasquez"), "José Velazquez")
        self.assertEqual(grade.office_for("Kareem Abdul Sultan"), "Kareem Sultan")


class Pay(unittest.TestCase):
    def test_offices_that_skip_the_pay_are_not_graded_on_it(self):
        for office in ("Khalil Mansour", "Jamis Garay", "Frank Matos", "José Velazquez"):
            b = grade.build(office)
            self.assertIn("pay", b["na"], office)
            self.assertFalse({"pay_entry", "pay_assistant", "pay_executive"} & set(portions(office)))
            self.assertIn("quoted any pay number at all", b["rules"])
            self.assertNotIn("compensation", portions(office)["check_ins"])

    def test_offices_that_cover_pay_still_are(self):
        for office in ("Rafael Hidalgo", "Algemar Kennel", "Atef Choudhury", "Oren Shezab"):
            self.assertNotIn("pay", grade.build(office)["na"], office)
            self.assertIn("pay_entry", portions(office))

    def test_scored_without_the_pay(self):
        r = {"is_interview": True, "script_office": "Khalil Mansour",
             "items": {k: {"happened": kind == "must", "note": ""} for k, _, kind in grade.ITEMS}}
        r["items"]["pay"] = {"happened": False, "note": ""}
        self.assertEqual(grade.score(r)["score"], 100)

    def test_a_script_read_from_slack_still_skips_the_pay(self):
        fmt = {"na": set(), "drop": set(), "lines": {"pay_entry": "x"}, "keys": {}, "rules": {}}
        with mock.patch.dict(grade.OFFICES, {"Jamis Garay": {"format": "auto:Jamis Garay"}}), \
                mock.patch.dict(grade.FORMATS, {"auto:Jamis Garay": fmt}):
            self.assertIn("pay", grade.build("Jamis Garay")["na"])
        self.assertEqual(fmt["na"], set())           # the saved script isn't changed


class Hours(unittest.TestCase):
    def test_her_hours_replace_the_standard_line(self):
        self.assertIn("11:45 AM to 8:30 PM", portions("Khalil Mansour")["schedule"])
        self.assertIn("9:00 AM to 6:00 PM", portions("Nicolas Lujan")["schedule"])
        self.assertIn("10:00 AM to 8:00 PM", portions("Omar Mohammad")["schedule"])
        self.assertIn("11:30 AM to 8:30 PM", portions("Miguel Zaragoza")["schedule"])
        self.assertIn("the days and the hours", grade.build("Khalil Mansour")["rules"])

    def test_an_offices_own_script_hours_stay(self):
        self.assertIn("8:00 to 6:00", portions("Ellen Dent")["schedule"])
        self.assertIn("11am to 8pm", portions("Isaiah Revelle")["schedule"])
        self.assertEqual(portions("Algemar Kennel")["schedule"], grade._STD_40)

    def test_vincent_is_on_rashads_script(self):
        v, r = portions("Vincent Dodson"), portions("Rashad Reed")
        for k in ("pay_entry", "pay_assistant", "schedule"):
            self.assertEqual(v[k], r[k])

    def test_carlos_unchanged(self):
        b = grade.build("Carlos Hidalgo")
        self.assertEqual(b["na"], {"schedule", "commute"})
        self.assertIn("$1200 to $2000", portions("Carlos Hidalgo")["pay_entry"])


class City(unittest.TestCase):
    def test_commute_line_names_the_city(self):
        self.assertIn("located in El Paso,", portions("Algemar Kennel")["commute"])
        self.assertIn("located in Dallas,", portions("Khalil Mansour")["commute"])
        self.assertIn("located in Orlando (send", portions("Samuel Acay")["commute"])
        self.assertIn("(CITY)", portions("")["commute"])        # no office = as before


class ScriptWatch(unittest.TestCase):
    def test_sheet_offices_first_look_is_only_remembered(self):
        self.assertLessEqual(script_watch.FROM_SHEET, set(grade.OFFICES))


class Refresh(unittest.TestCase):
    def test_reads_by_header_and_keeps_the_sentence(self):
        csv = ("F,OFFICE OWNER,SCRIPT,CITY,NOTES,Goes over PAY,Goes over SCHEDULE\n"
               "1,Khalil Mansour,K.pdf,Dallas,Age limit,NO,\"NO PAY. M-F 11:45 to 8:30 S 10 to 6\"\n"
               "2,Kareen Sultan,R.pdf,Canoga Park,,YES,Mon to Fri 9 to 5\n"
               "3,Cody Cannon,C.pdf,Corpus Christi,,YES,PLUS 40 HS\n")
        saved = {}

        resp = mock.Mock(content=csv.encode())
        with mock.patch("requests.get", return_value=resp), \
                mock.patch.object(office_facts.Path, "write_text",
                                  lambda self, t, encoding=None: saved.update(json.loads(t))), \
                mock.patch("builtins.print"):
            office_facts.refresh("https://docs.google.com/spreadsheets/d/abc/edit")
        self.assertEqual(saved["Khalil Mansour"]["schedule"],
                         office_facts.load()["Khalil Mansour"]["schedule"])    # same hours
        self.assertEqual(saved["Kareem Sultan"]["schedule"], "The schedule is Mon to Fri 9 to 5.")
        self.assertIsNone(saved["Cody Cannon"]["schedule"])
        self.assertFalse(saved["Khalil Mansour"]["pay"])
        self.assertNotIn("NOTES", json.dumps(saved))


if __name__ == "__main__":
    unittest.main()
