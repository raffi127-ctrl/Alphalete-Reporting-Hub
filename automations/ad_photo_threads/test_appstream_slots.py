"""Tre 12/10: photo-only slot replies get their people off AppStream's calendar."""
import datetime as dt
import unittest

from automations.ad_photo_threads import collect, config, post

DAY = dt.date(2026, 12, 9)


class SlotMinutes(unittest.TestCase):
    def test_times(self):
        self.assertEqual(collect.slot_minutes("2pm"), 14 * 60)
        self.assertEqual(collect.slot_minutes("2:40"), 14 * 60 + 40)
        self.assertEqual(collect.slot_minutes("*3:20 PM*"), 15 * 60 + 20)
        self.assertEqual(collect.slot_minutes("10:20am"), 10 * 60 + 20)
        self.assertEqual(collect.slot_minutes("12:00"), 12 * 60)
        self.assertEqual(collect.slot_minutes("9:40"), 9 * 60 + 40)
        # Tre 12/10 and 12/11
        self.assertEqual(collect.slot_minutes("2PM SLOT"), 14 * 60)
        self.assertEqual(collect.slot_minutes("3:40 SLOT"), 15 * 60 + 40)
        self.assertEqual(collect.slot_minutes("6pm slot"), 18 * 60)
        self.assertEqual(collect.slot_minutes("1:20 interviews"), 13 * 60 + 20)

    def test_tre_titles(self):
        rx = config.office("tre")["sources"][0]["thread_re"]
        for t in ("WEDNESDY 12/9", "THURSDAY 12/10 FIRST RNDS", "FRIDAY 12/11 INTERVIEWS",
                  "MISSION III MANAGEMENT - 1st Rounds - November 13",
                  "First Rounds 12/14", "1st rounds - Tuesday 12/15"):
            self.assertTrue(rx.search(t), t)
        for t in ("FRIDAY 12/11 2ND RNDS", "Friday 12/11 orientation", "End of Day Report",
                  "1st Round Scorecards — Tre — Mon 11/30", "First Rounds recap 12/14"):
            self.assertFalse(rx.search(t), t)

    def test_audit_sees_a_new_wording(self):
        from automations.ad_photo_threads import channel_audit as ca
        for t in ("THURSDAY 12/10 FIRST RNDS", "FRIDAY 12/11 CANDIDATES"):
            self.assertTrue(ca._ANY_FIRST_ROUNDS.search(t), t)
        self.assertFalse(ca._ANY_FIRST_ROUNDS.search("FRIDAY 12/11 2ND ROUNDS"))

    def test_not_a_slot(self):
        for t in ("", "NO SHOW 3:20", "no show for 3:20", "Chazz Treat: 2pm", "WEDNESDY 12/9", "13:00"):
            self.assertIsNone(collect.slot_minutes(t), t)


class FridayPeople(unittest.TestCase):
    def test_saturday_due_once_and_only_slot_offices(self):
        from automations.ad_photo_threads import run
        tre, other = config.office("tre"), config.office("jacob")
        sat9 = dt.datetime(2026, 12, 19, 9, 5)
        self.assertTrue(run.saturday_due(tre, sat9, {}))
        self.assertFalse(run.saturday_due(tre, sat9, {run._SATURDAY_KEY: {"tre": "2026-12-19"}}))
        self.assertFalse(run.saturday_due(tre, dt.datetime(2026, 12, 19, 8, 59), {}))
        self.assertFalse(run.saturday_due(tre, dt.datetime(2026, 12, 18, 17, 0), {}))
        self.assertFalse(run.saturday_due(other, sat9, {}))

    def test_find_can_include_today(self):
        from types import SimpleNamespace
        from automations.ad_photo_threads import unthreaded
        fri, seen = dt.date(2026, 12, 11), []
        def build(d, **kw):
            seen.append(d)
            return SimpleNamespace(candidates=[])
        unthreaded.find(fri, build=build, lookback=2)
        self.assertNotIn(fri, seen)
        unthreaded.find(fri, build=build, lookback=2, today=True)
        self.assertIn(fri, seen)


class SlotRows(unittest.TestCase):
    BOOKED = [
        {"office": "21182", "time": "2:00 PM", "name": "Ana  Lopez", "status": "Interview Completed"},
        {"office": "21182", "time": "2:00 PM", "name": "Bo Diaz", "status": "No Show"},
        {"office": "21182", "time": "2:40 PM", "name": "Cy Ray", "status": ""},
        {"office": "21182", "time": "3:20 PM", "name": "Di Ko", "status": "Canceled"},
    ]

    def test_people_at_each_slot(self):
        rows = collect.appstream_slot_rows(
            DAY, [("1.1", 14 * 60), ("1.2", 14 * 60 + 40), ("1.3", 15 * 60 + 20)],
            "21182", booked=self.BOOKED)
        self.assertEqual([(r[config.COL_NAME], r["_ts"]) for r in rows],
                         [("Ana Lopez", "1.1"), ("Cy Ray", "1.2")])
        self.assertTrue(all(r["_appstream"] and r[config.COL_QUALIFY] == "" for r in rows))
        self.assertEqual(rows[0][config.COL_DATE], "12/09/2026")

    def test_nothing_without_slots_or_office(self):
        self.assertEqual(collect.appstream_slot_rows(DAY, [], "21182", booked=self.BOOKED), [])
        self.assertEqual(collect.appstream_slot_rows(DAY, [("1", 840)], "", booked=self.BOOKED), [])


class Verdict(unittest.TestCase):
    def cand(self, qualify, from_as):
        return collect.Candidate(name="X", title_raw="", interviewer="", qualify=qualify,
                                 stars="", source="s", from_appstream=from_as)

    def test_unknown_is_not_removed(self):
        a = self.cand("", True)
        self.assertEqual(post._mark(a), "❔")
        self.assertEqual(post._mark(self.cand("", False)), "❌")   # sheet rows: as before
        self.assertEqual(post._mark(self.cand("Qualify", True)), "✅")
        st = post.day_stats([a, self.cand("Qualify", False), self.cand("Disqualify", False)])
        self.assertEqual((st["n"], st["removed"]), (2, 1))

    def test_tre_live_only(self):
        """Live for Tre (12/10); nobody else, trial flag or not."""
        try:
            config.use(config.office("tre"))
            self.assertTrue(config.SLOTS_FROM_APPSTREAM)
            config.SLOTS_TRIAL = True
            config.use(config.office("kash"))
            self.assertFalse(config.SLOTS_FROM_APPSTREAM)
        finally:
            config.SLOTS_TRIAL = False
            config.use(config.office("rafael"))


if __name__ == "__main__":
    unittest.main()


class WeeklyList(unittest.TestCase):
    """Eve 12/11: the week's list showed Tre's AppStream people as ❌."""
    def test_appstream_person_is_question_mark(self):
        from automations.ad_photo_threads import weekly
        a = collect.Candidate(name="Ana Lopez", title_raw="", interviewer="", stars="", source="", qualify="", from_appstream=True)
        b = collect.Candidate(name="Bo Diaz", title_raw="", interviewer="", stars="", source="", qualify="Disqualify")
        text = weekly.list_text("Monday", [a, b])
        self.assertIn("❔ Ana Lopez", text)
        self.assertIn("❌ Bo Diaz", text)

    def test_signature_unchanged_for_everyone_else(self):
        from automations.ad_photo_threads import weekly
        b = collect.Candidate(name="Bo Diaz", title_raw="", interviewer="", stars="", source="", qualify="Disqualify")
        a = collect.Candidate(name="Bo Diaz", title_raw="", interviewer="", stars="", source="", qualify="Disqualify", from_appstream=True)
        self.assertEqual(weekly.signature([b]), weekly.signature([a]))
        a.qualify = ""
        self.assertNotEqual(weekly.signature([b]), weekly.signature([a]))
