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
        self.assertIn("• 10:15, 1:15, 3:45 → Camilo (Khalil) 7 of 10", t)
        self.assertIn("→ Frank's Zoom (Frank Matos) 3 of 23\n", t)    # orange, by slots
        self.assertIn("Everyone else recorded all their interviews", t)
        self.assertNotIn("Mia", t)

    def test_all_recorded(self):
        lines = [{"who": "Mia", "owner": "Bob", "slots": 3, "recorded": 3, "missing": []}]
        self.assertIn("Everyone recorded all their interviews", coverage.day_text(DAY, lines))

    def test_week_title_is_sunday(self):
        self.assertIn("WE 12.6", coverage.week_title(DAY))
        self.assertIn("WE 12.6", coverage.week_title(dt.date(2026, 12, 6)))

    def test_own_recording_listed_not_checked(self):
        t = coverage.day_text(DAY, [], [])
        self.assertIn("record on their own, not on Fathom): Jairo Ruiz", t)

    def test_opening_post_tags_camila_and_perla_once(self):
        txt = coverage.opening_text(DAY)
        self.assertTrue(txt.startswith(coverage.week_title(DAY)))
        self.assertEqual(txt.count("<@U07FWSYP3NV>"), 1)
        self.assertEqual(txt.count("<@U07R68ZGHT6>"), 1)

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
        self.assertIn("• 9:00, 9:15 → Frank's Zoom (Frank Matos) 2 of 25", txt)
        self.assertNotIn("missing 9:30", txt)


class Orange(unittest.TestCase):
    # Eve 12/3: 3rd colour -- 3/4 or more MISSING = orange 'Almost nothing recorded'
    def _l(self, rec, slots):
        miss = [dt.datetime(2026, 12, 3, 9, 0, tzinfo=fathom.CT)] * (slots - rec)
        return {"who": "Ana", "owner": "Bo Co", "slots": slots, "recorded": rec,
                "missing": miss, "got": []}

    def test_three_quarters_missing_is_orange(self):
        txt = coverage.day_text(dt.date(2026, 12, 3), [self._l(3, 12), self._l(4, 12)])
        orange = txt.split(coverage.ORANGE)[1].split(coverage.YELLOW)[0]
        yellow = txt.split(coverage.YELLOW)[1]
        self.assertIn("3 of 12", orange)        # 9 of 12 missing = 3/4
        self.assertIn("4 of 12", yellow)
        self.assertLess(txt.index(coverage.ORANGE), txt.index(coverage.YELLOW))

    def test_regroup_an_old_post(self):
        old = (":calendar: *Wednesday 12/3*\n\n" + coverage.YELLOW + "\n"
               "• A (B) – 2 of 25\n• C (D) – 9 of 10 · missing 3:45\n\n"
               ":large_orange_circle: *A few missing*\n• E (F) – 1 of 2\n\nok")
        new = coverage.regroup(old)
        self.assertIn(coverage.ORANGE + "\n• A (B)", new)
        self.assertIn(coverage.YELLOW + "\n", new)
        self.assertIn("• C (D)", new.split(coverage.YELLOW)[1])
        self.assertIn("• E (F)", new.split(coverage.YELLOW)[1])
        self.assertNotIn("A few missing", new)
        self.assertEqual(coverage.regroup(new), new)


class SameSlots(unittest.TestCase):
    # Eve 12/3: people with the very same slots share one line, most missing first
    def test_shared_line_and_order(self):
        t = lambda m: dt.datetime(2026, 12, 3, 9, m, tzinfo=fathom.CT)
        a = {"who": "Vicky", "owner": "Rafael H", "slots": 14, "recorded": 2,
             "got": [t(15), t(30)], "missing": [t(0)] * 12}
        b = {"who": "Isabella", "owner": "Carlos X", "slots": 13, "recorded": 2,
             "got": [t(30), t(15)], "missing": [t(0)] * 11}
        c = {"who": "Frank's Zoom", "owner": "Frank Matos", "slots": 25, "recorded": 1,
             "got": [t(45)], "missing": [t(0)] * 24}
        rows = coverage.same_slots([b, a, c], "got")
        self.assertEqual(rows, [
            "• 9:45 → Frank's Zoom (Frank Matos) 1 of 25",
            "• 9:15, 9:30 → Vicky (Rafael) 2 of 14 · Isabella (Carlos) 2 of 13"])

    def test_regroup_leaves_a_grouped_post_alone(self):
        txt = coverage.ORANGE + "  _x_\n• 9:15 → A (B) 1 of 9"
        self.assertEqual(coverage.regroup(txt), txt)


if __name__ == "__main__":
    unittest.main()


class SubLineTest(unittest.TestCase):
    """Eve 12/3: '(slots recorded, the rest are missing)' / '(missing slots)'
    sit on their own line under the group title."""

    def test_sub_on_its_own_line(self):
        import datetime as _dt
        from automations.first_round_scorecards import coverage as c
        t = lambda h, m: _dt.datetime(2026, 12, 2, h, m)   # noqa: E731
        lines = [
            {"who": "Ann", "owner": "Bo Lee", "slots": 10, "recorded": 1,
             "got": [t(9, 15)], "missing": [t(10, 0)] * 9},
            {"who": "Cy", "owner": "Di Ray", "slots": 4, "recorded": 3,
             "got": [t(9, 0)] * 3, "missing": [t(2, 45)]},
        ]
        rows = c.day_text(_dt.date(2026, 12, 2), lines).split("\n")
        i = rows.index(c.ORANGE)
        self.assertEqual(rows[i + 1], "_(slots recorded, the rest are missing)_")
        j = rows.index(c.YELLOW)
        self.assertEqual(rows[j + 1], "_(missing slots)_")
        self.assertTrue(rows[j + 2].startswith("•"))

    def test_drop_lines_takes_the_sub_with_the_title(self):
        from automations.first_round_scorecards import coverage as c
        text = "\n".join([":calendar: *Wednesday 12/2*", "", c.YELLOW, "_(missing slots)_",
                          "• 3:45 → Camilo (Tre) 9 of 10", "", ":white_check_mark: x"])
        out = c.drop_lines(text, ["Tre Mitchell"])
        self.assertNotIn("missing slots", out)
        self.assertNotIn(c.YELLOW, out)
