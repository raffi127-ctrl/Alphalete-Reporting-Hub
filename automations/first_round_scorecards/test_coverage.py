"""python -m unittest automations.first_round_scorecards.test_coverage"""
import datetime as dt
import unittest

from automations.first_round_scorecards import coverage, fathom

DAY = dt.date(2026, 12, 1)


def at(h, m):
    return dt.datetime.combine(DAY, dt.time(h, m), fathom.CT)


def bk(office, clock, status="Interview Completed"):
    return {"office": office, "time": clock, "status": status, "name": "x"}


ALL_DAY = {"zooms": ["ZOOM 24"], "am": True, "pm": True}


class Check(unittest.TestCase):
    def test_missing_slot_goes_to_nearest_interviewer(self):
        bookings = [bk("1", "9:15 AM"), bk("1", "9:15 AM"), bk("1", "10:15 AM"),
                    bk("1", "2:45 PM")]
        recs = [("Ann", at(9, 16), "Valentina")]
        lines, unchecked = coverage.check(DAY, bookings, recs, {"Ann": ALL_DAY}, {"Ann": ["1"]})
        self.assertEqual(unchecked, [])
        self.assertEqual(len(lines), 1)
        l = lines[0]
        self.assertEqual((l["who"], l["slots"], l["recorded"]), ("Valentina", 3, 1))
        self.assertEqual(l["missing"], [at(10, 15), at(14, 45)])

    def test_only_no_shows_need_no_recording(self):
        lines, _ = coverage.check(DAY, [bk("1", "9:15 AM", "No Show")], [],
                                  {"Ann": ALL_DAY}, {"Ann": ["1"]})
        self.assertEqual(lines, [])

    def test_window(self):
        bookings = [bk("1", "9:15 AM"), bk("1", "10:15 AM")]
        recs = [("Ann", at(9, 1), ""), ("Ann", at(10, 45), "")]   # -14 ok, +30 too late
        lines, _ = coverage.check(DAY, bookings, recs, {"Ann": ALL_DAY}, {"Ann": ["1"]})
        self.assertEqual(lines[0]["missing"], [at(10, 15)])
        self.assertEqual(lines[0]["who"], "ZOOM 24")         # no name known -> the Zoom

    def test_morning_only_owner_not_asked_for_afternoon(self):
        am = {"zooms": ["ZOOM 18"], "am": True, "pm": False}
        lines, _ = coverage.check(DAY, [bk("1", "2:15 PM")], [], {"Ann": am}, {"Ann": ["1"]})
        self.assertEqual(lines, [])

    def test_other_owners_calendar_ignored_and_unmapped_listed(self):
        lines, unchecked = coverage.check(DAY, [bk("2", "9:15 AM")], [],
                                          {"Ann": ALL_DAY, "Bob": ALL_DAY}, {"Ann": ["1"]})
        self.assertEqual(lines, [])
        self.assertEqual(unchecked, ["Bob"])


    def test_copied_calendar_not_checked(self):
        bookings = [bk("1", "9:15 AM"), bk("2", "9:15 AM")]
        lines, unchecked = coverage.check(DAY, bookings, [], {"Ann": ALL_DAY, "Bob": ALL_DAY},
                                          {"Ann": ["1"], "Bob": ["2"]})
        self.assertEqual([l["owner"] for l in lines], ["Ann"])
        self.assertEqual(unchecked, ["Bob"])

    def test_alias_is_one_owner(self):
        own = {"George Delgado": ALL_DAY, "Geoge Delgado": {"zooms": ["Z2"], "am": True, "pm": True}}
        lines, _ = coverage.check(DAY, [bk("1", "9:15 AM")], [], own, {"George Delgado": ["1"]})
        self.assertEqual(len(lines), 1)

    def test_office_clock_shift(self):
        # Miami office: AppStream 4:15 PM = 3:15 PM Central
        lines, _ = coverage.check(DAY, [bk("1", "4:15 PM"), bk("1", "4:45 PM")],
                                  [("Ann", at(15, 16), "S"), ("Ann", at(15, 46), "S")],
                                  {"Ann": ALL_DAY}, {"Ann": ["1"]})
        self.assertEqual(lines[0]["missing"], [])


class Text(unittest.TestCase):
    def test_block(self):
        lines = [{"who": "Camilo", "owner": "Khalil Mansour", "slots": 10, "recorded": 7,
                  "missing": [at(10, 15), at(13, 15), at(15, 45)]},
                 {"who": "Jairo's Zoom", "owner": "Jairo Ruiz", "slots": 23, "recorded": 0,
                  "missing": [at(9, 15)] * 23},
                 {"who": "Frank's Zoom", "owner": "Frank Matos", "slots": 23, "recorded": 3,
                  "missing": [at(9, 15)] * 20},
                 {"who": "Mia", "owner": "Bob", "slots": 3, "recorded": 3, "missing": []}]
        t = coverage.day_text(DAY, lines)
        self.assertIn("*Tuesday 12/1*", t)
        self.assertIn("*Nothing recorded*\n• Jairo's Zoom (Jairo Ruiz) – 0 of 23", t)
        self.assertIn("• Camilo (Khalil) – 7 of 10 · missing 10:15, 1:15, 3:45", t)
        self.assertIn("• Frank's Zoom (Frank Matos) – 3 of 23\n", t)     # too many: no times
        self.assertIn("Everyone else recorded all their interviews", t)
        self.assertNotIn("Mia", t)

    def test_all_recorded(self):
        lines = [{"who": "Mia", "owner": "Bob", "slots": 3, "recorded": 3, "missing": []}]
        self.assertIn("Everyone recorded all their interviews", coverage.day_text(DAY, lines))

    def test_week_title_is_sunday(self):
        self.assertIn("WE 12.6", coverage.week_title(DAY))
        self.assertIn("WE 12.6", coverage.week_title(dt.date(2026, 12, 6)))

    def test_edit_drops_an_office_no_longer_audited(self):
        # Eve 12/3: Tre was on the 12/2 post after ARS stopped recruiting for him
        t = (":calendar: *Wednesday 12/2*\n\n:red_circle: *Nothing recorded*\n"
             "• Jairo's Zoom (Jairo Ruiz) – 0 of 23\n"
             "• ZOOM 19 (Tre Mitchell) – 0 of 11\n\n"
             ":large_yellow_circle: *Some missing*\n• Sharon (Samuel) – 15 of 16\n\nok")
        out = coverage.drop_lines(t, ["Tre Mitchell"])
        self.assertNotIn("Tre", out)
        self.assertIn("Jairo Ruiz", out)
        self.assertIn("Sharon", out)

    def test_edit_drops_a_group_left_empty(self):
        t = (":calendar: *X*\n\n:red_circle: *Nothing recorded*\n"
             "• ZOOM 19 (Tre Mitchell) – 0 of 11\n\n"
             ":large_yellow_circle: *Some missing*\n• A (B) – 1 of 2\n\nok")
        out = coverage.drop_lines(t, ["Tre Mitchell"])
        self.assertNotIn("Nothing recorded", out)
        self.assertIn("Some missing", out)


class FewRecorded(unittest.TestCase):
    def test_many_missing_names_the_few_recorded(self):
        # Eve 12/3: 'Frank 2 of 25' -> say which 2 were recorded
        day = dt.date(2026, 12, 2)
        slots = [dt.datetime(2026, 12, 2, 9 + i // 4, (i % 4) * 15, tzinfo=fathom.CT) for i in range(25)]
        l = {"who": "Frank's Zoom", "owner": "Frank Matos", "slots": 25, "recorded": 2,
             "got": slots[:2], "missing": slots[2:]}
        txt = coverage.day_text(day, [l])
        self.assertIn("2 of 25 · only recorded 9:00, 9:15", txt)
        self.assertNotIn("missing 9:30", txt)


if __name__ == "__main__":
    unittest.main()
