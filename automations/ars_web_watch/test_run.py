import datetime as dt
import unittest

from automations.ars_web_watch import run

S, E = dt.date(2026, 11, 15), dt.date(2026, 11, 19)


class T(unittest.TestCase):
    def test_slug_matches_accented_tab(self):
        self.assertEqual(run.slug("Nicolás Luján"), "nicolas-lujan")
        self.assertEqual(run.slug("Drew Tepper New"), "drew-tepper-new")

    def test_ars_tab_counts_window_and_keeps_empty_tab(self):
        grid = [["Full Name", "Date 1st Rd"], ["a", "11/16/2026"], ["b", "11/01/2026"]]
        self.assertEqual(run.count_recent(grid, "Ellen Dent", "Date 1st Rd", S, E), {"ellen-dent": 1})
        old = [["Full Name", "Date 1st Rd"], ["b", "11/01/2026"]]
        self.assertEqual(run.count_recent(old, "Ellen Dent", "Date 1st Rd", S, E), {"ellen-dent": 0})

    def test_web_grid_groups_by_office_iso_dates(self):
        grid = [["id", "office", "Date 1st Rd"], ["1", "blue-mendoza", "2026-11-17"],
                ["2", "blue-mendoza", "2026-11-18"], ["3", "cody-cannon", "2026-11-02"]]
        self.assertEqual(run.count_recent(grid, "office", "Date 1st Rd", S, E), {"blue-mendoza": 2})

    def test_classify(self):
        web = {"a": 10, "b": 10, "c": 10, "d": 1}
        ars = {"a": 0, "b": 5, "d": 0}
        self.assertEqual(run.classify(web, ars), (["a"], ["c"]))

    def test_stale_weekly_box(self):
        box = [["10/25", "", " INTERVIEWERS RETENTION (Interviewers breakdown)"],
               ["", "OFFICE", "WEEKLY TOTAL"],
               ["INTERVIEWER", "", "QUALIFIED"],
               ["Andre Burton", "Agustina Gomez", "34"],
               ["AVERAGES", "", ""]]
        today = dt.date(2026, 12, 4)
        newest = run.newest_box(box, today)
        self.assertEqual(newest, dt.date(2026, 10, 25))
        self.assertIn("10/25", run.stale_message(newest, today))
        # last week's box in place -> quiet
        self.assertEqual(run.stale_message(dt.date(2026, 11, 22), today), "")
        self.assertTrue(run.stale_message(None, today))


class Quiet(unittest.TestCase):
    def test_office_that_stopped_logging(self):
        import datetime as dt
        from automations.ars_web_watch import run as R
        g = [["office", "Date 1st Rd"]]
        g += [["a", "2026-11-25"]] * 5 + [["a", "2026-12-07"]]       # still logging
        g += [["b", "2026-11-25"]] * 5                                # went quiet
        g += [["c", "2026-11-25"]]                                    # too few before
        self.assertEqual(R.quiet_offices(g, dt.date(2026, 12, 7)), ["b"])

    def test_workdays_back_skips_weekend(self):
        import datetime as dt
        from automations.ars_web_watch import run as R
        self.assertEqual(R.workdays_back(dt.date(2026, 12, 7), 3), dt.date(2026, 12, 3))


if __name__ == "__main__":
    unittest.main()
