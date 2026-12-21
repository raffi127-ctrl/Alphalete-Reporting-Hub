"""Pure tests -- no AppStream, no Messages, nothing sent."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path

from automations.recruiting_day_texts import config as C
from automations.recruiting_day_texts import read as RD
from automations.recruiting_day_texts import render as R
from automations.recruiting_day_texts import texts as T

DAY = dt.date(2026, 11, 13)
OFF = C.Office(key="t", appstream_id="1", owner="Rafael Hidalgo", team="Alphalete")
H1 = ['', 'first name', 'last name', 'email', 'phone', 'rating', 'job board',
      '1st interview date/time', 'ad (subject line)', '']


def row(first, last, when):
    return ['1', first, last, 'e', 'p', '0', 'Indeed', when, 'ad', '']


class Parse(unittest.TestCase):
    def test_when(self):
        self.assertEqual(RD.parse_when("11/13/2026 12:15 PM"), (DAY, dt.time(12, 15)))
        self.assertEqual(RD.parse_when("11/13/2026 12:15 AM"), (DAY, dt.time(0, 15)))
        self.assertIsNone(RD.parse_when(""))

    def test_slots_match_timeslot_page(self):
        rows = [row("A", "a", "11/13/2026 8:15 AM"), row("B", "b", "11/13/2026 8:15 AM"),
                row("C", "c", "11/13/2026 9:15 AM")]
        d = RD.Day(day=DAY, owner="x", first=RD.timed(H1, rows, DAY, "t"))
        self.assertEqual(d.slots("first"), [(dt.time(8, 15), 2), (dt.time(9, 15), 1)])

    def test_wrong_day_or_no_time_raises(self):
        with self.assertRaises(RuntimeError):
            RD.timed(H1, [row("A", "a", "11/12/2026 8:15 AM")], DAY, "t")
        with self.assertRaises(RuntimeError):
            RD.timed(H1, [row("A", "a", "")], DAY, "t")

    def test_names_dedupe_and_case(self):
        h = ['', 'first name', 'last name', 'email']
        self.assertEqual(RD.names_of(h, [['1', 'victoria', 'newsom', ''],
                                         ['2', 'Victoria', 'Newsom', '']]),
                         ["Victoria Newsom"])

    def test_missing_column_raises(self):
        with self.assertRaises(RuntimeError):
            RD.names_of(['', 'email'], [['1', 'x']])

    def test_hired_by_is_done_by_2nd(self):
        h = ['', 'first name', 'last name', 'email', 'phone', 'done by 1st',
             'done by 2nd', 'job board', 'date and time', 'ad']
        got = RD.hired_by(h, [['1', 'Zandro', 'Diaz', '', '', 'Ana', 'Nick  Lee'],
                              ['2', 'Ana', 'Ruiz', '', '', 'Ana', 'None'],
                              ['3', 'Bo', 'Kim', '', '', 'Ana', '']])
        self.assertEqual(got, {"zandro diaz": "Nick Lee"})   # None/blank = left out

    def test_hired_by_column_gone_raises(self):
        with self.assertRaises(RuntimeError):
            RD.hired_by(['', 'first name', 'last name'], [['1', 'A', 'B']])

    def test_days_back_skips_sundays(self):
        got = RD.days_back(dt.date(2026, 11, 17), 3)      # a Tuesday
        self.assertEqual(got, [dt.date(2026, 11, 16), dt.date(2026, 11, 14),
                               dt.date(2026, 11, 13)])

    def test_second_round_by_walks_back_and_stops(self):
        from unittest import mock
        H = ['', 'first name', 'last name', 'done by 2nd']
        pages = {"Nov 13, 2026": [['1', 'Zandro', 'Diaz', 'Nick Lee']],
                 "Nov 12, 2026": [['1', 'Zandro', 'Diaz', 'Old Try'],
                                  ['2', 'Ana', 'Ruiz', 'Eveliz Wright']]}
        seen = []

        class Page:
            def evaluate(self, _js):
                return {"header": H, "rows": pages[seen[-1]]}

        class App:
            page = Page()
            def detail_href(self, lbl, hdr):
                assert lbl == C.L_SECOND
                n = len(pages.get(hdr, []))
                return "x?count=%d&d=%s" % (n, hdr)
            def _goto_detail(self, h):
                seen.append(h.split("&d=")[1])

        with mock.patch("automations.ad_photo_threads.appstream_ads.open_week"):
            got = RD.second_round_by(App(), ["Zandro Diaz", "Ana Ruiz"],
                                     dt.date(2026, 11, 17), look_back=10, log=lambda m: None)
        self.assertEqual(got, {"zandro diaz": "Nick Lee",          # newest wins
                               "ana ruiz": "Eveliz Wright"})
        self.assertEqual(seen, ["Nov 13, 2026", "Nov 12, 2026"])   # stopped there

    def test_hired_by_survives_the_hand_off(self):
        d = RD.Day(day=DAY, owner="x", ns_scheduled=["Zandro Diaz"],
                   ns_hired_by={"zandro diaz": "Nick Lee"})
        _, _, back, _ = RD.from_payload(RD.to_payload(C.office("eveliz"), "showed", d))
        self.assertEqual(back.ns_hired_by, {"zandro diaz": "Nick Lee"})
        p = RD.to_payload(C.office("eveliz"), "showed", d)
        del p["ns_hired_by"]                       # a payload queued before this
        self.assertIsNone(RD.from_payload(p)[2].ns_hired_by)
        d.ns_hired_by = {}                         # looked, nobody found: stays {}
        _, _, back, _ = RD.from_payload(RD.to_payload(C.office("raf"), "showed", d))
        self.assertEqual(back.ns_hired_by, {})

    def _walk(self, pages, names, contacts=None):
        from unittest import mock
        logs = []

        class Page:
            def evaluate(self, _js):
                return {"header": self.H, "rows": pages[self.at]}

        page = Page()
        page.H = ['', 'first name', 'last name', 'email', 'phone', 'done by 2nd']

        class App:
            def __init__(self):
                self.page = page
            def detail_href(self, lbl, hdr):
                return "x?count=%d&d=%s" % (len(pages.get(hdr, [])), hdr)
            def _goto_detail(self, h):
                page.at = h.split("&d=")[1]

        with mock.patch("automations.ad_photo_threads.appstream_ads.open_week"):
            got = RD.second_round_by(App(), names, dt.date(2026, 11, 18),
                                     contacts=contacts, look_back=6, log=logs.append)
        return got, "\n".join(logs)

    def test_second_round_matches_past_punctuation_and_by_phone(self):
        pages = {"Nov 12, 2026": [['1', 'Mason', "O'Donnell", '', '', 'JD Mascorro'],
                                  ['2', 'Bobby', 'Kim', 'bk@x.com', '(214) 555-0199',
                                   'Nick Lee']]}
        got, _ = self._walk(pages, ["Mason Odonnell", "Robert Kim"],
                            contacts={"robert kim": ["2145550199"]})
        self.assertEqual(got, {"mason odonnell": "JD Mascorro",
                               "robert kim": "Nick Lee"})

    def test_a_miss_says_why(self):
        pages = {"Nov 13, 2026": [['1', 'Mason', 'Odonnell', '', '', 'None']],
                 "Nov 12, 2026": [['1', 'Mason', 'Hawkins', '', '', 'Ana']]}
        got, log = self._walk(pages, ["Mason Odonnell", "Mason Reed"])
        self.assertEqual(got, {})
        self.assertIn("Mason Odonnell: had a 2nd round on 11/13, but nobody", log)
        self.assertIn("Mason Reed: not on any 2nd-round page", log)
        self.assertIn("Mason Hawkins (11/12)", log)

    def test_contacts_of_new_start_page(self):
        h = ['', 'First Name', 'Last Name', 'Email', 'Phone', 'rating']
        self.assertEqual(RD.contacts_of(h, [['1', 'Mason', 'Odonnell', 'M@X.com',
                                             '+1 214-555-0100', '5'],
                                            ['2', 'No', 'Contact', '', '', '']]),
                         {"mason odonnell": ["m@x.com", "2145550100"]})


class Copy(unittest.TestCase):
    def test_empty_day_sends_nothing(self):
        d = RD.Day(day=DAY, owner="x")
        self.assertIsNone(T.morning(OFF, d))
        self.assertIsNone(T.showed(OFF, d))

    def test_showed(self):
        d = RD.Day(day=DAY, owner="x", ns_scheduled=["A", "B", "C", "D"],
                   ns_showed=["A", "C", "D"])
        msg = T.showed(OFF, d)
        self.assertEqual(msg, "New Starts Update: 3/4 showed — 75% retention")
        with tempfile.TemporaryDirectory() as t:
            self.assertTrue(R.showed_png(d, Path(t) / "s.png").exists())
            d.ns_hired_by = {"a": "Nick Lee"}
            self.assertTrue(R.showed_png(d, Path(t) / "h.png").exists())
            # Raf 11/18: looked, nobody found -> the column still shows (dashes)
            from PIL import Image
            d.ns_hired_by = {}
            wide = Image.open(R.showed_png(d, Path(t) / "e.png")).width
            d.ns_hired_by = None                   # the lookup failed -> no column
            narrow = Image.open(R.showed_png(d, Path(t) / "n.png")).width
            self.assertEqual(wide, Image.open(Path(t) / "h.png").width)
            self.assertLess(narrow, wide)

    def test_morning_counts(self):
        d = RD.Day(day=DAY, owner="x", first=[(dt.time(8), "a")] * 3)
        self.assertEqual(T.morning(OFF, d),
                         "Good Morning Alphalete Team \u2600\ufe0f Here\u2019s today's Schedule:")

    def test_short_page_adds_a_note_and_survives_the_hand_off(self):
        d = RD.Day(day=DAY, owner="x", first=[(dt.time(8), "a")] * 94,
                   short={C.L_FIRST: [96, 94]})
        want = ("Good Morning Alphalete Team \u2600\ufe0f Here\u2019s today's Schedule:"
                "\nNote: AppStream shows 96 first interviews today, but only 94 names are listed.")
        self.assertEqual(T.morning(OFF, d), want)
        o2, _, d2, _ = RD.from_payload(RD.to_payload(C.OFFICES["khalil"], "morning", d))
        self.assertEqual(d2.short, {C.L_FIRST: [96, 94]})
        old = RD.to_payload(C.OFFICES["khalil"], "morning", d)
        old.pop("short")                           # queued by code from before 12/21
        self.assertEqual(RD.from_payload(old)[2].short, {})

    def test_render(self):
        d = RD.Day(day=DAY, owner="Rafael Hidalgo", first=[(dt.time(8, 15), "a")],
                   ns_scheduled=["Arielle Adams"])
        with tempfile.TemporaryDirectory() as t:
            p = R.morning_png(d, Path(t) / "x.png")
            self.assertTrue(p.exists() and p.stat().st_size > 1000)

    def test_fmt_time_no_platform_strftime(self):
        self.assertEqual(R.fmt_time(dt.time(0, 5)), "12:05 AM")
        self.assertEqual(R.fmt_time(dt.time(13, 0)), "1:00 PM")


class NewStartTimes(unittest.TestCase):
    def test_sorted_by_time_unknown_last_and_drawn(self):
        d = RD.Day(day=DAY, owner="Atef Choudhury",
                   ns_scheduled=["Zed Last", "Amy Early", "No Time"],
                   ns_times={"zed last": dt.time(10, 0), "amy early": dt.time(8, 30)})
        self.assertEqual([n for _, n in d.ns_with_times()],
                         ["Amy Early", "Zed Last", "No Time"])
        with tempfile.TemporaryDirectory() as t:
            self.assertTrue(R.morning_png(d, Path(t) / "x.png").exists())

    def test_clock(self):
        self.assertEqual(RD.parse_clock("12:30 PM"), dt.time(12, 30))
        self.assertIsNone(RD.parse_clock(""))

    def test_times_ride_the_hand_off(self):
        from automations.recruiting_day_texts import run as RUN
        d = RD.Day(day=DAY, owner="x", ns_scheduled=["Amy Early"],
                   ns_times={"amy early": dt.time(8, 30)})
        p = RUN.decode(RUN.encode(RD.to_payload(C.OFFICES["raf"], "morning", d)))
        self.assertEqual(RD.from_payload(p)[2].ns_times, {"amy early": dt.time(8, 30)})


class Config(unittest.TestCase):
    def test_new_offices_start_dry(self):
        self.assertEqual(C.Office(key="x", appstream_id="1", owner="y", team="z").mode, "dry")

    def test_company_name_follows_the_icd(self):
        o = C.Office(key="x", appstream_id="1", owner="Jacob Dover", team="Rockstar")
        d = RD.Day(day=DAY, owner="x", first=[(dt.time(8), "a")])
        self.assertTrue(T.morning(o, d).startswith("Good Morning Rockstar Team"))
        with self.assertRaises(TypeError):
            C.Office(key="x", appstream_id="1", owner="y")      # no company name
        self.assertIs(C.office("11280"), C.OFFICES["raf"])

    def test_group_approved_on_another_row(self):
        """11/20: Carlos's NEW A Players is approved on 'carlos-b2batt', and the
        'carlos' row only holds Box B2B -- the lookup must read the row that
        actually holds the approval, and still refuse an unapproved group."""
        from unittest import mock
        from automations.recruiting_day_texts import run as RUN
        approved = {
            "carlos": [{"group": "Box B2B", "chat_guid": "g1"}],
            "carlos-b2batt": [{"group": "NEW A Players", "chat_guid": "g2",
                               "require_handles": ["+1"]}],
        }
        with mock.patch("automations.icd_alerts.post.approved_texts",
                        return_value=approved):
            self.assertEqual(RUN.dest_for(C.OFFICES["carlos"])["group"], "NEW A Players")
            stray = C.Office(key="carlos", appstream_id="1", owner="y", team="z",
                             group="NEW A Players")
            with self.assertRaises(RuntimeError):
                RUN.dest_for(stray)


class Clock(unittest.TestCase):
    def setUp(self):
        from zoneinfo import ZoneInfo
        from automations.recruiting_day_texts import run as RUN
        self.RUN, self.Z = RUN, ZoneInfo

    def at(self, h, m, tz="America/Chicago", day=16):
        return dt.datetime(2026, 11, day, h, m, tzinfo=self.Z(tz))

    def test_each_zone_at_its_own_seven(self):
        et = C.Office(key="e", appstream_id="1", owner="a b", team="t", tz="America/New_York")
        pt = C.Office(key="p", appstream_id="1", owner="a b", team="t", tz="America/Los_Angeles")
        self.assertTrue(self.RUN.is_due(et, "morning", self.at(6, 5)))
        self.assertFalse(self.RUN.is_due(pt, "morning", self.at(6, 5)))
        self.assertTrue(self.RUN.is_due(pt, "morning", self.at(9, 5)))
        self.assertFalse(self.RUN.is_due(et, "morning", self.at(7, 0)))   # next zone's slot

    def test_carlos_reads_at_six_for_the_morning_pdf(self):
        # Carlos 2026-11-29: his schedule is a page of the 6:30 Morning Reports PDF.
        carlos, cody = C.OFFICES["carlos"], C.OFFICES["cody"]
        self.assertTrue(self.RUN.is_due(carlos, "morning", self.at(6, 2)))
        self.assertFalse(self.RUN.is_due(carlos, "morning", self.at(7, 2)))   # once, not twice
        self.assertFalse(self.RUN.is_due(cody, "morning", self.at(6, 2)))     # others keep 7:00
        self.assertTrue(self.RUN.is_due(cody, "morning", self.at(7, 2)))
        self.assertTrue(self.RUN.is_due(carlos, "showed", self.at(15, 50)))   # 4pm text unchanged

    def test_never_sunday(self):
        o = C.Office(key="c", appstream_id="1", owner="a b", team="t")
        self.assertFalse(self.RUN.is_due(o, "morning", self.at(7, 5, day=15)))

    def test_dry_offices_never_dispatched(self):
        self.assertTrue(all(o.mode == "live" for o in self.RUN.due_offices("morning", self.at(7, 5))))

    def test_payload_survives_names_with_quotes(self):
        d = RD.Day(day=DAY, owner="Rafael Hidalgo", first=[(dt.time(8, 15), "Pat O'Brien")],
                   ns_scheduled=["Zoë D'Angelo"], ns_showed=[])
        s = self.RUN.encode(RD.to_payload(C.OFFICES["raf"], "morning", d, {"first": 120.0}))
        self.assertNotIn(" ", s); self.assertNotIn(",", s); self.assertNotIn("'", s)
        o, mode, d2, avg = RD.from_payload(self.RUN.decode(s))
        self.assertEqual((o.key, mode, d2.first, d2.ns_scheduled, avg),
                         ("raf", "morning", d.first, d.ns_scheduled, {"first": 120.0}))


class RedAlert(unittest.TestCase):
    def test_low_only_when_clearly_under_usual(self):
        d = RD.Day(day=DAY, owner="x", first=[(dt.time(8), "a")] * 76,
                   second=[(dt.time(9), "b")] * 29)
        self.assertEqual(RD.low_flags(d, {"first": 120.0, "second": 30.0}), {"first": 120.0})
        self.assertEqual(RD.low_flags(d, {}), {})
        tiny = RD.Day(day=DAY, owner="x", first=[(dt.time(8), "a")])
        self.assertEqual(RD.low_flags(tiny, {"first": 3.0}), {})       # too small to judge

    def test_closed_days_do_not_drag_the_average(self):
        self.assertEqual(RD.average([52, 63, 72, 0]), 62.333333333333336)
        self.assertEqual(RD.average([0, 0]), 0.0)

    def test_alert_compares_mornings_never_full_days(self):
        # 2026-11-15: Raf's Monday read 27 the day before vs a 210 final --
        # the * must only ever weigh a morning against earlier mornings.
        with tempfile.TemporaryDirectory() as t:
            old = RD.MORNINGS
            RD.MORNINGS = Path(t) / "m.json"
            try:
                o = C.OFFICES["raf"]
                today = dt.date.today()
                day = lambda n: RD.Day(day=today - dt.timedelta(days=7 * n), owner="x",
                                       first=[(dt.time(8), "a")] * n * 10)
                self.assertEqual(RD.morning_usual(o, today), {})   # no history: no *
                RD.morning_record(o, day(1))                       # 10
                self.assertEqual(RD.morning_usual(o, today), {})   # 1 morning: still no *
                RD.morning_record(o, day(2))                       # 20
                RD.morning_record(o, day(2))                       # a resend never doubles
                self.assertEqual(RD.morning_usual(o, today), {"first": 15.0})
            finally:
                RD.MORNINGS = old

    def test_red_note_drawn(self):
        d = RD.Day(day=DAY, owner="Rafael Hidalgo", first=[(dt.time(8), "a")] * 10)
        with tempfile.TemporaryDirectory() as t:
            plain = R.morning_png(d, Path(t) / "a.png")
            alert = R.morning_png(d, Path(t) / "b.png", low={"first": 40.0})
            from PIL import Image
            self.assertGreater(Image.open(alert).height, Image.open(plain).height)


class OfficeList(unittest.TestCase):
    def test_one_group_per_icd_and_40_live(self):
        ids = [o.appstream_id for o in C.OFFICES.values()]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(o.group for o in C.OFFICES.values()))
        self.assertEqual(sum(o.mode == "live" for o in C.OFFICES.values()), 40)


class BundledEmptyMorning(unittest.TestCase):
    """Carlos's morning schedule is a page of the Morning Reports PDF. On a
    day with nothing on the calendar the PDF must not wait for it (2026-12-05
    it held to its 7:30 last tick)."""

    def setUp(self):
        from automations.recruiting_day_texts import run as RUN
        self.RUN = RUN
        self.empty = RD.Day(day=DAY, owner="Carlos Hidalgo")
        self.busy = RD.Day(day=DAY, owner="Carlos Hidalgo", first=[(dt.time(9), "Pat Doe")])

    def test_the_reader_hands_carlos_empty_day_over(self):
        from unittest import mock
        with mock.patch.object(RD, "read_day", return_value=self.empty), \
             mock.patch.object(self.RUN, "hand_off") as ho:
            self.RUN.one(None, C.office("carlos"), "morning", DAY, send=True)
            ho.assert_called_once()
            self.assertEqual(ho.call_args[0][0]["office"], "carlos")
            ho.reset_mock()
            self.RUN.one(None, C.office("raf"), "morning", DAY, send=True)    # own text
            self.RUN.one(None, C.office("carlos"), "morning", DAY, send=False)
            self.RUN.one(None, C.office("carlos"), "showed", DAY, send=True)
            ho.assert_not_called()

    def test_deliver_marks_the_page_empty_and_records_nothing(self):
        from unittest import mock
        p = self.RUN.decode(self.RUN.encode(RD.to_payload(C.office("carlos"), "morning", self.empty)))
        with mock.patch.object(self.RUN, "_state", return_value={}), \
             mock.patch.object(RD, "morning_record") as rec, \
             mock.patch("automations.text_bundles.store.mark_none") as none, \
             mock.patch("automations.b2b_dispositions.text_post.send_to_group") as send:
            self.RUN.deliver(p)
        none.assert_called_once_with("morning", "schedule", DAY, "empty calendar")
        rec.assert_not_called()
        send.assert_not_called()

    def test_deliver_with_a_schedule_is_unchanged(self):
        from unittest import mock
        p = RD.to_payload(C.office("carlos"), "morning", self.busy)
        with mock.patch.object(self.RUN, "_state", return_value={}), \
             mock.patch.object(self.RUN, "_remember"), \
             mock.patch.object(RD, "morning_usual", return_value={}), \
             mock.patch.object(RD, "morning_record") as rec, \
             mock.patch.object(self.RUN, "build", return_value=("Good Morning", [])), \
             mock.patch("automations.text_bundles.store.mark_none") as none, \
             mock.patch("automations.b2b_dispositions.text_post.send_to_group") as send:
            self.RUN.deliver(p)
        none.assert_not_called()
        rec.assert_called_once()
        self.assertEqual(send.call_args[0][0], "BUNDLE:morning:schedule")

    def test_a_broken_bundle_never_fails_the_delivery(self):
        from unittest import mock
        p = RD.to_payload(C.office("carlos"), "morning", self.empty)
        with mock.patch.object(self.RUN, "_state", return_value={}), \
             mock.patch("automations.text_bundles.store.mark_none", side_effect=OSError("disk")):
            self.RUN.deliver(p)       # logs, no raise


class _FillingPage:
    """A detail page whose rows arrive a few at a time after it opens."""

    def __init__(self, steps):
        self.steps, self.i = steps, 0

    def evaluate(self, js):
        rows = self.steps[min(self.i, len(self.steps) - 1)]
        self.i += 1
        return {"header": ["first name"], "rows": [["x"]] * rows}


class _App:
    def __init__(self, *pages):
        self.pages, self.loads = list(pages), 0
        self.page = None

    def _goto_detail(self, href):
        self.page = self.pages[min(self.loads, len(self.pages) - 1)]
        self.loads += 1


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class DetailPageFillsIn(unittest.TestCase):
    """Monday 12/7 7:35: 9 offices failed on 'cell says 34, detail page listed 0'
    -- the page was read before its rows had drawn."""

    def _read(self, app, n):
        clock = _Clock()
        heard = []
        t = RD._detail_rows(app, "h", n, "js", log=heard.append, label="L",
                            sleep=clock.sleep, clock=clock)
        return t, heard, app.loads

    def test_waits_for_every_row_the_cell_promised(self):
        t, heard, loads = self._read(_App(_FillingPage([0, 0, 12, 30, 34])), 34)
        self.assertEqual(len(t["rows"]), 34)
        self.assertEqual(loads, 1)
        self.assertEqual(heard, [])

    def test_a_page_that_never_fills_is_loaded_once_more(self):
        t, heard, loads = self._read(_App(_FillingPage([2]), _FillingPage([2, 6])), 6)
        self.assertEqual(len(t["rows"]), 6)
        self.assertEqual(loads, 2)

    def test_still_short_after_two_loads_comes_back_short(self):
        t, heard, loads = self._read(_App(_FillingPage([21])), 23)
        self.assertEqual(len(t["rows"]), 21)       # read_day sends it with a note
        self.assertEqual(loads, 2)
        self.assertIn("giving up", heard[-1])


def _focus_rows(owner="Pat Owner", monday="7", numbers=True):
    """A Daily Focus section as the Sheet hands it back (made-up office)."""
    blank = [""] * 12
    def r(label, *days):
        return ["", "", label] + list(days) + [""] * (9 - len(days))
    n = (lambda *v: v) if numbers else (lambda *v: ("",) * len(v))
    return [
        ["Weekly goal", "Daily Goal", owner + "\nCurrent Week"] + [""] * 9,
        blank,
        r("Office Focus Report", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"),
        r("", monday, "8", "9", "10", "11"),
        r("APPS / PULL", *n("10", "12", "9", "", "")),
        r("1ST BOOKED", *n("5", "6", "4", "7", "3")),
    ]


class FocusPicture(unittest.TestCase):
    """Dana 2026-12-10: her Daily Recruiting Focus section, texted with the
    morning schedule. The picture is the Sheet, so the checks are the product."""

    THU = dt.date(2026, 12, 10)     # Monday of that week is the 7th

    def setUp(self):
        from automations.recruiting_day_texts import focus as F
        from automations.recruiting_day_texts import run as RUN
        self.F, self.RUN = F, RUN

    def test_this_week_with_numbers_passes(self):
        self.F.check(_focus_rows(), "Pat Owner", self.THU)
        self.F.check(_focus_rows(), "Pat Owner", dt.date(2026, 12, 12))   # Saturday, same week

    def test_last_weeks_board_is_never_texted(self):
        with self.assertRaises(ValueError) as e:
            self.F.check(_focus_rows(monday="30"), "Pat Owner", self.THU)
        self.assertIn("did not reach it", str(e.exception))

    def test_an_empty_week_is_never_texted(self):
        with self.assertRaises(ValueError) as e:
            self.F.check(_focus_rows(numbers=False), "Pat Owner", self.THU)
        self.assertIn("no numbers", str(e.exception))

    def test_section_is_found_by_exact_owner(self):
        rows = _focus_rows(owner="Pat Owner 2")
        self.assertIsNone(self.F.anchor(rows, "Pat Owner"))
        with self.assertRaises(ValueError):
            self.F.check(rows, "Pat Owner", self.THU)

    def test_the_line_above_the_picture(self):
        self.assertEqual(self.F.text(self.THU), "Daily Recruiting Focus Report 12/10 \U0001F4CA")

    def test_only_offices_that_asked_get_it(self):
        self.assertEqual(C.office("dana").focus_tab, "Dana Iverson")
        self.assertEqual([k for k, o in C.OFFICES.items() if o.focus_tab], ["dana"])
        from unittest import mock
        with mock.patch.object(self.RUN, "hand_off") as ho:
            self.RUN.focus(C.office("raf"), self.THU, send=True)
            ho.assert_not_called()
            self.RUN.focus(C.office("dana"), self.THU, send=True)
        self.assertEqual(ho.call_args[0][0],
                         {"office": "dana", "owner": "Dana Iverson", "mode": "focus",
                          "day": "2026-12-10"})

    def test_a_dry_run_draws_but_never_hands_off(self):
        from unittest import mock
        with mock.patch.object(self.F, "picture", return_value=Path("x.png")) as pic, \
             mock.patch.object(self.RUN, "hand_off") as ho:
            self.RUN.focus(C.office("dana"), self.THU, send=False)
        pic.assert_called_once()
        ho.assert_not_called()

    def test_deliver_texts_the_picture_once_to_her_group(self):
        from unittest import mock
        p = self.RUN.decode(self.RUN.encode(
            {"office": "dana", "owner": "Dana Iverson", "mode": "focus", "day": "2026-12-10"}))
        dest = {"group": "LUCY AI", "chat_guid": "any;+;made-up"}
        with mock.patch.object(self.RUN, "_state", return_value={}), \
             mock.patch.object(self.RUN, "_remember") as rem, \
             mock.patch.object(self.RUN, "dest_for", return_value=dest), \
             mock.patch.object(self.F, "picture", return_value=Path("x.png")), \
             mock.patch("automations.b2b_dispositions.text_post.send_to_group",
                        return_value={}) as send:
            self.RUN.deliver(p)
        self.assertEqual(send.call_args[0][:3],
                         ("LUCY AI", "Daily Recruiting Focus Report 12/10 \U0001F4CA", [Path("x.png")]))
        rem.assert_called_once_with("dana|focus|2026-12-10")
        with mock.patch.object(self.RUN, "_state", return_value={"dana|focus|2026-12-10": "x"}), \
             mock.patch.object(self.F, "picture") as pic, \
             mock.patch("automations.b2b_dispositions.text_post.send_to_group") as send:
            self.RUN.deliver(p)
        pic.assert_not_called()
        send.assert_not_called()

    def test_a_bad_tab_fails_the_delivery_and_sends_nothing(self):
        from unittest import mock
        p = {"office": "dana", "owner": "Dana Iverson", "mode": "focus", "day": "2026-12-10"}
        with mock.patch.object(self.RUN, "_state", return_value={}), \
             mock.patch.object(self.F, "picture", side_effect=ValueError("old week")), \
             mock.patch("automations.b2b_dispositions.text_post.send_to_group") as send:
            with self.assertRaises(ValueError):
                self.RUN.deliver(p)
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
