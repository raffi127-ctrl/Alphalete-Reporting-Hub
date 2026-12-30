import datetime as dt
import pathlib
import plistlib
import tempfile
import unittest
from unittest import mock

from automations.lucy_screens import feeds, new_year as ny
from automations.lucy_screens import run

NOON = dt.datetime(2027, 1, 5, 12, 0).timestamp()


class Seasons(unittest.TestCase):
    def test_new_year_look_dec_29_to_jan_15(self):
        self.assertFalse(ny.is_new_year(dt.date(2026, 12, 28)))
        self.assertTrue(ny.is_new_year(dt.date(2026, 12, 29)))
        self.assertTrue(ny.is_new_year(dt.date(2027, 1, 15)))
        self.assertFalse(ny.is_new_year(dt.date(2027, 1, 16)))
        self.assertFalse(ny.is_new_year(dt.date(2027, 7, 1)))

    def test_balloons_stop_after_jan_1(self):
        self.assertTrue(ny.is_balloons(dt.date(2026, 12, 29)))
        self.assertTrue(ny.is_balloons(dt.date(2027, 1, 1)))
        self.assertFalse(ny.is_balloons(dt.date(2027, 1, 2)))
        self.assertFalse(ny.is_balloons(dt.date(2027, 2, 1)))

    def test_the_whole_year_is_on_lucy_5(self):
        import re
        with tempfile.TemporaryDirectory() as d, mock.patch.object(run, "SALES_PAGE", pathlib.Path(d) / "s.html"):
            for day in (dt.datetime(2026, 12, 30, 9), dt.datetime(2027, 1, 1, 9)):
                run.write_sales(day.timestamp())
                got = re.findall(r"s\">(\d)</b>", run.SALES_PAGE.read_text(encoding="utf-8"))
                self.assertEqual("".join(got), "2027")

    def test_the_year_is_right_on_both_sides_of_midnight(self):
        for d in (dt.date(2026, 12, 31), dt.date(2027, 1, 1), dt.date(2027, 1, 15)):
            self.assertIn('Date.parse("2027-01-01T00:00:00-06:00")', ny.countdown_page(d))

    def test_everyday_look_comes_back(self):
        late = dt.datetime(2027, 5, 1, 12).timestamp()
        self.assertEqual(run.lights(late), "")
        self.assertNotIn("Resolutions", run.page([], late))
        self.assertIn("All green", run.page([], late))
        self.assertIn("No update from this Lucy", run.runs_page({}, late))

    def test_lucy_5_through_the_season(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(run, "SALES_PAGE", pathlib.Path(d) / "s.html"), \
                mock.patch.object(feeds, "sales", return_value=None), \
                mock.patch.object(feeds, "last_week", return_value=None):
            for day, words in ((dt.datetime(2027, 1, 1, 23, 59), ">7</b>"), (dt.datetime(2027, 1, 2, 0, 1), "Sales Today"),
                               (dt.datetime(2027, 1, 16, 9), "Love Notes from Lucy"),
                               (dt.datetime(2027, 2, 14, 9), "Love Notes from Lucy"),
                               (dt.datetime(2027, 2, 15, 0, 1), "Pot of Gold"),
                               (dt.datetime(2027, 3, 17, 9), "Pot of Gold"),
                               (dt.datetime(2027, 3, 18, 0, 1), "Sales Garden"),
                               (dt.datetime(2027, 4, 30, 9), "Sales Garden"),
                               (dt.datetime(2027, 5, 1, 9), "Sales Today")):
                run.write_sales(day.timestamp())
                self.assertIn(words, run.SALES_PAGE.read_text(encoding="utf-8"), day)

    def test_lucy_6_is_the_clock_every_month(self):
        self.assertEqual(run.SCREENS["Lucy 6"], run.CLOCK)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(run, "CLOCK_PAGE", pathlib.Path(d) / "c.html"):
            for month in range(1, 13):
                run.write_clock(dt.datetime(2027, month, 5, 9).timestamp())
                self.assertIn("<title>Clock</title>", run.CLOCK_PAGE.read_text(encoding="utf-8"))
            self.assertIn("Happy New Year", ny.clock_page(NOON))
            self.assertNotIn("Happy ", ny.clock_page(dt.datetime(2027, 5, 5).timestamp()))


class Florals(unittest.TestCase):
    def test_every_theme_has_its_own_flowers_and_leaves(self):
        def corner(*day):
            html = ny.greenery(now=dt.datetime(2027, *day, 12).timestamp())
            return html[html.index('<svg class="gar"'):]
        looks = [corner(1, 5), corner(2, 1), corner(3, 1), corner(5, 1), corner(4, 1)]
        self.assertEqual(len(set(looks)), 5)
        self.assertIn(ny.ANEMONES, looks[0])
        self.assertIn(ny.ROSES, looks[1])
        self.assertIn(ny.DAISIES, looks[2])
        self.assertIn(ny.ANEMONES, ny.greenery())      # the countdown and the balloons


class Reload(unittest.TestCase):
    def test_a_new_page_reaches_the_monitor_within_a_minute(self):
        for html in (ny.countdown_page(dt.date(2026, 12, 30)), ny.balloons_page("2027"), ny.clock_page(NOON),
                     ny.valentine_page(dt.date(2027, 2, 1)), ny.love_note_page(NOON), ny.sales_page(None, NOON)):
            self.assertIn('http-equiv="refresh" content="60"', html)


class AfterTheHoliday(unittest.TestCase):
    def test_happy_new_year_comes_off_the_year_round_pages(self):
        for day, there in ((dt.date(2027, 1, 15), True), (dt.date(2027, 4, 30), True), (dt.date(2027, 5, 1), False)):
            now = dt.datetime.combine(day, dt.time(12)).timestamp()
            for html in (ny.sales_page(None, now), ny.next_page([], None, now)):
                self.assertEqual('class="hny"' in html, there, day)


class Valentine(unittest.TestCase):
    DAY = dt.datetime(2027, 2, 1, 12).timestamp()

    def pages(self, now):
        return (ny.sales_page(None, now), ny.next_page([], None, now), run.page([], now), run.page(None, now),
                run.runs_page({}, now), ny.love_note_page(now), ny.clock_page(now))

    def test_takes_over_from_new_year_on_jan_16_on_every_screen(self):
        for day, words, bg in ((dt.date(2027, 1, 15), "Happy New Year", ny.BG),
                               (dt.date(2027, 1, 16), "Happy Valentine&rsquo;s Day", ny.VAL_BG),
                               (dt.date(2027, 2, 14), "Happy Valentine&rsquo;s Day", ny.VAL_BG)):
            for html in self.pages(dt.datetime.combine(day, dt.time(0, 1)).timestamp()):
                self.assertIn(words, html, day)
                self.assertIn(bg, html, day)
                self.assertEqual("New Year" in html, words == "Happy New Year", day)

    def test_lucy_1_counts_the_days_and_flips_on_the_day(self):
        self.assertIn("<b>29</b><p>days</p>", ny.valentine_page(dt.date(2027, 1, 16)))
        self.assertIn("<b>1</b><p>day</p>", ny.valentine_page(dt.date(2027, 2, 13)))
        self.assertIn('class="day"', ny.valentine_page(dt.date(2027, 2, 14)))

    def test_lucy_1_shows_it_only_in_season(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(run, "PHOTO_PAGE", pathlib.Path(d) / "p.html"):
            for day, there in ((dt.date(2027, 1, 15), False), (dt.date(2027, 1, 16), True),
                               (dt.date(2027, 2, 14), True), (dt.date(2027, 2, 15), False)):
                run.write_photo(day)
                self.assertEqual("Valentine" in run.PHOTO_PAGE.read_text(encoding="utf-8"), there, day)

    def test_a_new_note_every_hour_none_twice_in_a_workday(self):
        self.assertEqual(len({ny.note_for(self.DAY + h * 3600) for h in range(-5, 12)}), 17)
        self.assertEqual(ny.note_for(self.DAY), ny.note_for(self.DAY + 3540))

    def test_last_week_is_the_same_weekday_and_nothing_is_not_a_goal(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(feeds, "LAST_WEEK_CACHE", pathlib.Path(d) / "l.json"):
            self.assertIsNone(feeds.last_week(self.DAY, lambda day: {}))
            read = mock.Mock(return_value={"A": 3, "B": 4})
            self.assertEqual([feeds.last_week(self.DAY, read), feeds.last_week(self.DAY + 600, read)], [7, 7])
            read.assert_called_once_with(dt.date(2027, 1, 25))

    def test_hearts_say_what_the_glasses_said(self):
        got = run.page([{"title": "A", "ts": self.DAY - 60, "working": False, "waiting": False, "who": ""}],
                       self.DAY, [("Mon", 0, 0), ("Today", 1, 2)])
        for words in ("1 of 2 fixed", "none", "<b>1 not green.</b>"):
            self.assertIn(words, got)
        self.assertNotIn("read Slack", got)
        self.assertNotIn("All green", run.page(None, self.DAY))


class Patrick(unittest.TestCase):
    DAY = dt.datetime(2027, 3, 1, 12).timestamp()       # a Monday
    pages = Valentine.pages

    def test_takes_over_from_valentines_on_feb_15_on_every_screen(self):
        for day, words, bg in ((dt.date(2027, 2, 14), "Happy Valentine&rsquo;s Day", ny.VAL_BG),
                               (dt.date(2027, 2, 15), "Happy St. Patrick&rsquo;s Day", ny.PAT_BG),
                               (dt.date(2027, 3, 17), "Happy St. Patrick&rsquo;s Day", ny.PAT_BG)):
            for html in self.pages(dt.datetime.combine(day, dt.time(0, 1)).timestamp()):
                self.assertIn(words, html, day)
                self.assertIn(bg, html, day)

    def test_lucy_1_counts_down_only_in_season(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(run, "PHOTO_PAGE", pathlib.Path(d) / "p.html"):
            for day, words in ((dt.date(2027, 2, 15), "<b>30</b><p>days</p>"), (dt.date(2027, 3, 16), "<b>1</b><p>day</p>"),
                               (dt.date(2027, 3, 17), 'class="day"')):
                run.write_photo(day)
                self.assertIn(words, run.PHOTO_PAGE.read_text(encoding="utf-8"), day)
            run.write_photo(dt.date(2027, 3, 18))
            self.assertNotIn("Patrick", run.PHOTO_PAGE.read_text(encoding="utf-8"))

    def test_the_pot_is_full_at_last_weeks_same_day(self):
        def page(n, goal):
            return ny.pot_page({"at": self.DAY, "got": {"A": n}}, goal, self.DAY)
        self.assertIn("full at 1,200, what we did last Monday", page(300, 1200))
        self.assertIn("We passed last Monday&rsquo;s 1,200!", page(1200, 1200))
        for words in ("last Monday", "full at"):
            self.assertNotIn(words, page(300, None))
        self.assertIn("read sales right now", ny.pot_page(None, 5, self.DAY))

    def test_shamrocks_say_what_the_glasses_said(self):
        got = run.page([{"title": "A", "ts": self.DAY - 60, "working": False, "waiting": False, "who": ""}],
                       self.DAY, [("Mon", 0, 0), ("Today", 1, 2)])
        for words in ("Alerts That Need Luck", "1 of 2 fixed", "<b>1 not green.</b>"):
            self.assertIn(words, got)


class Spring(unittest.TestCase):
    pages = Valentine.pages
    NOW = dt.datetime(2027, 4, 5, 12).timestamp()

    def test_easter_is_the_right_sunday(self):
        for day in ((2024, 3, 31), (2025, 4, 20), (2026, 4, 5), (2027, 3, 28), (2028, 4, 16), (2038, 4, 25)):
            self.assertEqual(ny.easter(day[0]), dt.date(*day))

    def test_easter_then_spring_on_every_screen_with_no_gap(self):
        for day, words in ((dt.date(2027, 3, 18), "Happy Easter"), (dt.date(2027, 3, 28), "Happy Easter"),
                           (dt.date(2027, 3, 29), "Happy Spring"), (dt.date(2027, 4, 30), "Happy Spring")):
            for html in self.pages(dt.datetime.combine(day, dt.time(0, 1)).timestamp()):
                self.assertIn(words, html, day)
                self.assertIn(ny.SPR_BG, html, day)

    def test_lucy_1_counts_to_easter_then_says_spring(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(run, "PHOTO_PAGE", pathlib.Path(d) / "p.html"):
            for day, words in ((dt.date(2027, 3, 18), "<b>10</b><p>days</p>"), (dt.date(2027, 3, 27), "<b>1</b><p>day</p>"),
                               (dt.date(2027, 3, 28), "Happy<br>Easter"), (dt.date(2027, 3, 29), "Happy<br>Spring")):
                run.write_photo(day)
                self.assertIn(words, run.PHOTO_PAGE.read_text(encoding="utf-8"), day)
            run.write_photo(dt.date(2027, 5, 1))
            self.assertNotIn("Spring", run.PHOTO_PAGE.read_text(encoding="utf-8"))

    def test_the_garden_shows_the_whole_total_and_never_a_made_up_one(self):
        got = {f"Owner {k}": k for k in range(1, 11)}
        page = ny.garden_page({"at": self.NOW, "got": got}, self.NOW)
        self.assertIn("<b>55</b> sales", page)
        self.assertEqual(page.count('class="sway"'), 8)
        self.assertIn("read sales right now", ny.garden_page(None, self.NOW))
        self.assertIn("No sales in yet today", ny.garden_page({"at": self.NOW, "got": {}}, self.NOW))
        self.assertIn("read newer numbers", ny.garden_page({"at": self.NOW - 7200, "got": got}, self.NOW))


class EcoProblems(unittest.TestCase):
    def _page(self, eco, now=NOON):
        return ny.next_page([], eco, now)

    def test_unread_is_never_drawn_as_every_office_good(self):
        self.assertIn("read the offices right now", self._page(None))
        self.assertNotIn("Every office is good", self._page(None))
        self.assertIn("Every office is good", self._page({"at": NOON, "got": []}))

    def test_names_the_icd_and_the_problem(self):
        got = self._page({"at": NOON, "got": [
            {"icd": "A Person", "issue": "Sara login needed", "last": "2027-01-02 19:54"}]})
        for words in ("A Person", "Sara login needed", "last sales reading Jan 2", "problems (1)"):
            self.assertIn(words, got)

    def test_the_count_sits_where_the_clock_was(self):
        page = ny.next_page([], None, NOON, {"at": NOON, "got": 45})
        self.assertIn("<b>45</b>", page)
        self.assertNotIn('class="clk"', page)
        self.assertIn("office count right now", ny.next_page([], None, NOON))

    def test_an_icd_with_two_campaigns_counts_once_and_an_empty_tab_is_not_zero(self):
        from types import SimpleNamespace as N
        from automations.icd_alerts import offices as O
        got = {"a": N(owner="A Person", active=True), "a2": N(owner="A Person", active=True),
               "b": N(owner="B Person", active=True), "c": N(owner="C Person", active=False)}
        with mock.patch.object(O, "all_offices", return_value=got), mock.patch.object(O, "sheet_offices", return_value=got):
            self.assertEqual(feeds.read_eco_count(dt.date(2027, 1, 5)), 2)
        with mock.patch.object(O, "sheet_offices", return_value={}), self.assertRaises(RuntimeError):
            feeds.read_eco_count(dt.date(2027, 1, 5))

    def test_a_long_list_keeps_the_real_count(self):
        got = self._page({"at": NOON, "got": [{"icd": f"P{k}", "issue": "x", "last": ""} for k in range(12)]})
        self.assertIn("problems (12)", got)
        self.assertIn("+ 5 more", got)

    def test_problems_come_from_the_lucyeco_pages_own_words(self):
        from automations.icd_sales_board import enrollment as EN
        rows = [{"ICD": "Bad", "Last reading": "2027-01-02 19:54\n" + EN.SARA_LOGIN},
                {"ICD": "New", "Last reading": EN.NEVER_SET_UP},
                {"ICD": "Fine", "Last reading": "2027-01-05 11:59"}, {"ICD": "Off ECO", "Last reading": ""}]
        with mock.patch.object(EN, "rows", return_value=rows):
            got = feeds.read_eco_problems(dt.date(2027, 1, 5))
        self.assertEqual([(x["icd"], x["last"]) for x in got], [("Bad", "2027-01-02 19:54"), ("New", "")])
        with mock.patch.object(EN, "rows", return_value=[]), self.assertRaises(RuntimeError):
            feeds.read_eco_problems(dt.date(2027, 1, 5))


class Alerts(unittest.TestCase):
    def test_only_a_clean_read_with_nothing_open_gets_fireworks(self):
        self.assertIn('class="fw"', run.page([], NOON))
        self.assertNotIn('class="fw"', run.page(None, NOON))
        self.assertIn("read Slack right now", run.page(None, NOON))
        self.assertNotIn("All green", run.page(None, NOON))

    def _a(self, k, **kw):
        return dict({"title": f"Alert {k}", "ts": NOON - 60, "working": False, "waiting": False, "who": ""}, **kw)

    def test_same_groups_as_the_everyday_page(self):
        got = run.page([self._a(1), self._a(2, working=True, who="Eve"), self._a(3, waiting=True),
                        self._a(4, clean_at=NOON - 30)], NOON)
        for words in ("<b>4 not green.</b>", "Nobody on it yet", "Being worked on", "Waiting on a source",
                      "Ran clean", "Eve", "Alert 1", "Alert 2", "Alert 3", "Alert 4"):
            self.assertIn(words, got)

    def test_a_long_list_never_hides_the_real_count(self):
        got = run.page([self._a(k) for k in range(20)], NOON)
        self.assertIn("<b>20 not green.</b>", got)
        self.assertEqual(got.count('class="card"'), 5)
        self.assertIn("+ 15 more", got)

    def test_glasses_count_each_alert_once_and_agree_with_the_list(self):
        def post(ago, text, *marks):
            return {"ts": str(NOON - ago), "text": text, "reactions": [{"name": x} for x in marks]}
        msgs = [post(60, "x _incident \u00b7 a \u00b7 open 2027-01-05_"),
                post(120, "x _incident \u00b7 a \u00b7 superseded 2027-01-05_"),
                post(180, "x _incident \u00b7 b \u00b7 open 2027-01-05_", "white_check_mark"),
                post(240, ":large_green_circle: *Nothing to do*"),
                post(86400, "a person's post", "white_check_mark")]
        days = run.by_day(msgs, run.open_alerts(msgs), NOON)
        self.assertEqual(len(days), run.HISTORY_DAYS)
        self.assertEqual(days[-2:], [("Mon", 1, 1), ("Today", 1, 2)])
        self.assertEqual(sum(t - f for _, f, t in days), len(run.open_alerts(msgs)))
        self.assertIn("1 of 2 fixed", run.page(run.open_alerts(msgs), NOON, days))

    def test_titles_are_escaped(self):
        self.assertIn("&lt;b&gt;x", run.page([self._a(1, title="<b>x")], NOON))


class RunsBoard(unittest.TestCase):
    def board(self, **kinds):
        rows = [{"name": n, "status": s} for s, names in kinds.items() for n in names]
        return run.runs_page({"Lucy 1": {"at": NOON, "running": [{"name": "Live One", "secs": 90}], "reports": rows}}, NOON)

    def test_running_left_and_every_finished_report(self):
        page = self.board(DONE=["Good One", "Good Two"], FAILED=["Broken One"], PENDING=["Same"] * 3, STILL_TRYING=["Later"])
        for words in ("Live One", "<small>1m</small>", "Left to run &middot; 4", "<b>3&times;</b> Same", "Later",
                      "Done &middot; 2", "Good One", "Good Two"):
            self.assertIn(words, page)
        self.assertNotIn("Broken One", page)        # Lucy 4 has those

    def test_a_full_morning_names_every_report(self):
        names = [f"Report {k:03d}" for k in range(200)]
        page = self.board(PENDING=names)
        for n in names:
            self.assertIn(n, page)
        self.assertNotIn("Done &middot;", page)

    def test_a_silent_lucy_says_so_and_never_all_done(self):
        page = run.runs_page({}, NOON)
        self.assertIn("No update from this Lucy", page)
        self.assertNotIn("Nothing running", page)

    def test_the_lobby_tv_is_not_a_report(self):
        self.assertEqual(run.running_now("10:00 python -u -m automations.lobby_tv.run\n", {}), [])


class Sales(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        p = mock.patch.object(feeds, "SALES_CACHE", pathlib.Path(self.d.name) / "sales.json")
        p.start(), self.addCleanup(p.stop)

    def test_read_every_five_minutes_not_every_tick(self):
        read = mock.Mock(return_value={"A": 3})
        for k in range(5):
            feeds.sales(NOON + 60 * k, read)
        self.assertEqual(read.call_count, 1)
        feeds.sales(NOON + feeds.SALES_EVERY, read)
        self.assertEqual(read.call_count, 2)

    def test_failed_read_keeps_the_last_good_numbers_and_says_so(self):
        feeds.sales(NOON, lambda d: {"A": 3})
        got = feeds.sales(NOON + 3600, mock.Mock(side_effect=RuntimeError("down")))
        self.assertEqual(got["got"], {"A": 3})
        page = ny.sales_page(got, NOON + 3600)
        self.assertIn("as of 12:00", page)
        self.assertIn("read newer numbers", page)

    def test_yesterday_never_shows_as_today(self):
        feeds.sales(NOON, lambda d: {"A": 3})
        got = feeds.sales(NOON + 86400, mock.Mock(side_effect=RuntimeError("down")))
        self.assertIsNone(got)
        page = ny.sales_page(got, NOON + 86400)
        self.assertIn("read sales right now", page)
        self.assertNotIn("No sales in yet", page)

    def test_total_counts_everyone_not_only_the_bars(self):
        page = ny.sales_page({"at": NOON, "got": {f"O{k}": 2 for k in range(12)}}, NOON)
        self.assertIn("<b>24</b>sales across the org", page)
        self.assertEqual(page.count('class="sb"'), 7)


class Next(unittest.TestCase):
    TUE = dt.datetime(2027, 1, 5, 12, 0)

    def test_weekday_sunday_is_0_and_7(self):
        sat = dt.datetime(2027, 1, 9, 12, 0)
        for wd in (0, 7):
            self.assertEqual(ny.starts({"Hour": 8, "Minute": 0, "Weekday": wd}, sat),
                             [dt.datetime(2027, 1, 10, 8, 0)])
        self.assertEqual(ny.starts({"Hour": 8, "Minute": 0, "Weekday": 3}, sat), [])

    def test_hourly_and_past_and_tomorrow(self):
        self.assertEqual(len(ny.starts({"Minute": 10}, self.TUE)), 24)
        self.assertEqual(ny.starts({"Hour": 4, "Minute": 0}, self.TUE), [dt.datetime(2027, 1, 6, 4, 0)])
        self.assertEqual(ny.starts({"Hour": 4, "Minute": 0, "Day": 15}, self.TUE), [])

    def test_reads_installed_timers_and_leaves_out_chores(self):
        with tempfile.TemporaryDirectory() as d:
            def put(name, when, key="StartCalendarInterval"):
                (pathlib.Path(d) / f"com.alphalete.{name}.plist").write_bytes(
                    plistlib.dumps({"Label": f"com.alphalete.{name}", key: when}))
            put("lineup-post", {"Hour": 20, "Minute": 0})
            put("raf-daily-update", {"Hour": 17, "Minute": 0})
            put("hub-watch", {"Hour": 13, "Minute": 0})
            put("rc-autoread", [{"Minute": m} for m in range(0, 60, 10)])
            put("lucy-screens", 60, "StartInterval")
            (pathlib.Path(d) / "com.alphalete.bad.plist").write_text("nope")
            got = ny.upcoming(self.TUE, pathlib.Path(d))
        self.assertEqual([x["name"] for x in got], ["Raf daily update", "Line up post"])

    def test_same_job_on_many_lucys_is_one_line_and_past_ones_drop(self):
        j = {"at": NOON + 60, "name": "Morning reports"}
        fleet = {"Lucy 1": {"next": [j, {"at": NOON - 60, "name": "Old"}]}, "Lucy 2": {"next": [j]}, "Lucy 3": {}}
        self.assertEqual(ny.merge_next(fleet, NOON),
                         [{"at": NOON + 60, "name": "Morning reports", "who": "2 Lucys"}])


if __name__ == "__main__":
    unittest.main()
