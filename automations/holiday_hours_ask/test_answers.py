"""python -m unittest automations.holiday_hours_ask.test_answers"""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from automations.holiday_hours_ask import answers as A
from automations.holiday_hours_ask import run as R
from automations.icd_alerts import offices as O

D = dt.date
ONE = R.holidays(2027)[0]          # Memorial Day, Mon 5/31
TG = R.holidays(2027)[3]           # Thanksgiving Thu 11/25 + Fri 11/26
XM = R.holidays(2027)[4]           # Christmas Eve Fri 12/24 + Christmas Day Sat 12/25
NY = R.holidays(2027)[5]
MEGAN, EVE = "U04G5HJBGFN", "U088E2KJEV8"


def office(key="a", **kw):
    base = dict(key=key, owner="Ann", slack_user_id="U1", day_start="13:30", day_end="20:30",
                sat_start="10:45", sat_end="17:00", saturday=True)
    base.update(kw)
    return SimpleNamespace(**base)


def short(r):
    if r is None or "unclear" in r:
        return r
    return {d.isoformat()[5:]: ("off" if "off" in v else "usual" if "usual" in v
                                else "%s-%s" % (v.get("start", "?"), v.get("end", "?")))
            for d, v in r.items()}


class ParseTest(unittest.TestCase):
    def test_plain_hours(self):
        for text, want in (("12 to 8", "12:00-20:00"), ("12-8", "12:00-20:00"),
                           ("We're going 10am-6pm", "10:00-18:00"), ("noon to 8:30", "12:00-20:30"),
                           ("10a-6p", "10:00-18:00"), ("1-8pm", "13:00-20:00"),
                           ("we will be doing 11:30 - 7", "11:30-19:00"), ("13:00-19:00", "13:00-19:00"),
                           ("10:30am-6:30pm", "10:30-18:30")):
            self.assertEqual(short(A.parse(text, ONE)), {"05-31": want}, text)

    def test_off_and_no_change(self):
        for text in ("off", "We are closed that day", "Closed Monday", "we're off :tada:"):
            self.assertEqual(short(A.parse(text, ONE)), {"05-31": "off"}, text)
        for text in ("no change", "No", "same hours", "Normal hours for us", "nope"):
            self.assertEqual(short(A.parse(text, ONE)), {"05-31": "usual"}, text)

    def test_half_an_answer_keeps_the_other_end(self):
        self.assertEqual(short(A.parse("starting at 11", ONE)), {"05-31": "11:00-?"})
        self.assertEqual(short(A.parse("done by 5", ONE)), {"05-31": "?-17:00"})
        self.assertEqual(short(A.parse("off at 5", ONE)), {"05-31": "?-17:00"})
        self.assertEqual(short(A.parse("starting at 10 and done by 4", ONE)), {"05-31": "10:00-16:00"})

    def test_two_days(self):
        for text, want in (
                ("Off both days", {"12-24": "off", "12-25": "off"}),
                ("Christmas Eve 10-4, closed Christmas", {"12-24": "10:00-16:00", "12-25": "off"}),
                ("Eve 10 to 4 and off Christmas Day", {"12-24": "10:00-16:00", "12-25": "off"}),
                ("We're off Christmas but working the eve 10-3", {"12-24": "10:00-15:00", "12-25": "off"}),
                ("12/24 10-4 and 12/25 off", {"12-24": "10:00-16:00", "12-25": "off"}),
                ("Friday 10-4", {"12-24": "10:00-16:00"}),
                ("Christmas Eve, 10 to 4", {"12-24": "10:00-16:00"}),
                ("10 to 4", {"12-24": "10:00-16:00", "12-25": "10:00-16:00"})):
            self.assertEqual(short(A.parse(text, XM)), want, text)
        self.assertEqual(short(A.parse("Thursday and Friday off", TG)), {"11-25": "off", "11-26": "off"})
        self.assertEqual(short(A.parse("Off Thanksgiving, normal Friday", TG)), {"11-25": "off", "11-26": "usual"})
        self.assertEqual(short(A.parse("NYE 11-5, off new years day", NY)), {"12-31": "11:00-17:00", "01-01": "off"})
        self.assertEqual(short(A.parse("off the 1st, regular hours on the 31st", NY)),
                         {"12-31": "usual", "01-01": "off"})

    def test_never_guesses(self):
        for text in ("maybe a half day?", "around 11ish", "9 to 11", "12 to 8 or maybe 1 to 8",
                     "Yes we start early", "Hours are changing", "off, 12 to 8", "6 to 2",
                     "12 to 8 Christmas Eve, 10 to 4 Christmas Eve"):
            self.assertEqual(A.parse(text, XM if "Christmas" in text else ONE), {"unclear": True}, text)

    def test_not_an_answer(self):
        for text in ("Logged back in, thanks!", "ok", "Thanks Lucy!", ":+1:", ""):
            self.assertIsNone(A.parse(text, ONE), text)


class SettleTest(unittest.TestCase):
    def test_rows_per_office(self):
        rows = A.settle(A.parse("12 to 8", ONE), [office("a"), office("b")], R.usual_hours)
        self.assertEqual(rows, [("a", "2027-05-31", "12:00", "20:00"), ("b", "2027-05-31", "12:00", "20:00")])

    def test_off_and_usual(self):
        rows = A.settle(A.parse("Off Thanksgiving, normal Friday", TG), [office()], R.usual_hours)
        self.assertEqual(rows, [("a", "2027-11-25", "off", ""), ("a", "2027-11-26", "", "")])

    def test_a_start_borrows_the_usual_end(self):
        self.assertEqual(A.settle(A.parse("starting at 11", ONE), [office()], R.usual_hours),
                         [("a", "2027-05-31", "11:00", "20:30")])

    def test_nothing_to_borrow_is_not_settled(self):
        sunday = R.holidays(2027)[1]                       # July 4, 2027
        self.assertIsNone(A.settle(A.parse("starting at 11", sunday), [office()], R.usual_hours))


class WordsTest(unittest.TestCase):
    def test_set(self):
        t = R.confirm_text("U1", [("a", "2027-12-24", "10:00", "16:00"), ("a", "2027-12-25", "off", "")])
        self.assertEqual(t, "Got it, <@U1>! \u2705\n\u2022 *Friday, December 24:* 10:00 AM to 4:00 PM\n"
                            "\u2022 *Saturday, December 25:* off\nMy boards and call-outs will follow that. "
                            "Not right? Reply with the fix.")

    def test_no_change(self):
        self.assertEqual(R.confirm_text("U1", [("a", "2027-05-31", "", "")]),
                         "Got it, <@U1>! No change, so I'll keep your usual hours. \u2705")

    def test_two_offices_on_different_hours_is_for_a_person(self):
        self.assertIsNone(R.confirm_text("U1", [("a", "2027-05-31", "11:00", "20:30"),
                                               ("b", "2027-05-31", "11:00", "21:00")]))

    def test_unclear_hands_it_to_megan_and_eve(self):
        t = R.unclear_text("U1", [MEGAN, EVE])
        self.assertIn("<@U1>", t); self.assertIn("<@%s>" % MEGAN, t); self.assertIn("<@%s>" % EVE, t)
        self.assertNotIn("<@", R.unclear_text(MEGAN, [MEGAN, EVE]))


class FakeSlack:
    def __init__(self, top, thread=()):
        self.top, self.thread, self.sent = list(top), list(thread), []

    def auth_test(self):
        return {"user_id": "ULUCY"}

    def conversations_history(self, **kw):
        return {"messages": [m for m in self.top if float(m["ts"]) >= float(kw["oldest"])]}

    def conversations_replies(self, **kw):
        return {"messages": [{"ts": kw["ts"], "user": "ULUCY"}] + self.thread}

    def chat_postMessage(self, **kw):
        self.sent.append(kw)
        return {"ts": "9%03d.0" % len(self.sent)}


def q(replies=0):
    return {"ts": "100.0", "user": "ULUCY", "text": "question", "reply_count": replies}


def msg(ts, user, text, **kw):
    return dict({"ts": ts, "user": user, "text": text}, **kw)


ENTRY = {"channel": "G1", "ts": "100.0", "owner": "Ann", "people": ["U1", "UH", MEGAN, EVE],
         "offices": ["a"], "days": [["2027-05-31", "Memorial Day"]]}


class ReadTest(unittest.TestCase):
    def test_a_dm_message_counts_while_the_question_is_lucys_last_word(self):
        c = FakeSlack([q(), msg("101.0", "U1", "12 to 8")])
        self.assertEqual([m["text"] for m in R.new_messages(c, "ULUCY", dict(ENTRY), [MEGAN, EVE])], ["12 to 8"])

    def test_after_another_lucy_message_the_dm_is_about_something_else(self):
        c = FakeSlack([q(), msg("101.0", "ULUCY", "Lucy cannot sign into OwnerVille"),
                       msg("102.0", "U1", "it was off")])
        self.assertEqual(R.new_messages(c, "ULUCY", dict(ENTRY), [MEGAN, EVE]), [])

    def test_her_own_answer_does_not_close_the_door(self):
        c = FakeSlack([q(), msg("101.0", "U1", "12 to 8"), msg("102.0", "ULUCY", "Got it"),
                       msg("103.0", "U1", "actually 11 to 7")])
        e = dict(ENTRY, said=["102.0"])
        self.assertEqual([m["text"] for m in R.new_messages(c, "ULUCY", e, [MEGAN, EVE])],
                         ["12 to 8", "actually 11 to 7"])

    def test_megan_and_eve_answer_only_in_the_thread(self):
        c = FakeSlack([q(1), msg("101.0", MEGAN, "12 to 8")], [msg("102.0", EVE, "off", thread_ts="100.0")])
        got = R.new_messages(c, "ULUCY", dict(ENTRY), [MEGAN, EVE])
        self.assertEqual([(m["user"], m["thread"]) for m in got], [(EVE, True)])

    def test_strangers_and_bots_are_ignored(self):
        c = FakeSlack([q(1), msg("101.0", "UX", "12 to 8"), msg("102.0", "UB", "12 to 8", bot_id="B1")],
                      [msg("103.0", "UX", "off", thread_ts="100.0")])
        self.assertEqual(R.new_messages(c, "ULUCY", dict(ENTRY), [MEGAN, EVE]), [])


class ActTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.marker = Path(self.tmp.name) / "asked.json"
        for target, name, val in ((R, "MARKER", self.marker), (R, "READ_GAP_SECONDS", 0),
                                  (O, "get", lambda k: office(k)), (O, "APPROVERS", {MEGAN: "Megan", EVE: "Eve"})):
            p = mock.patch.object(target, name, val); p.start(); self.addCleanup(p.stop)
        self.saved = []
        self.now = dt.datetime(2027, 5, 29, 12, 0)

    def go(self, c, entry, *, live=True, send=True, hid="2027-05-31", uid="U1", releases=None):
        self.marker.write_text(json.dumps({hid: {uid: entry}}))
        with mock.patch.object(R, "ANSWERS_LIVE", live):
            bad = R.read_answers(self.now, send=send, log=lambda *_: None, client=c,
                                 save=lambda rows, who: self.saved.append((rows, who)), sleep=lambda _s: None,
                                 releases=releases or {})
        return bad, json.loads(self.marker.read_text())[hid][uid]

    def test_a_clear_answer_is_set_and_confirmed_where_it_was_given(self):
        c = FakeSlack([q(), msg("101.0", "U1", "12 to 8")])
        bad, e = self.go(c, dict(ENTRY))
        self.assertEqual(bad, 0)
        self.assertEqual(self.saved, [([("a", "2027-05-31", "12:00", "20:00")], "Ann, in Slack")])
        self.assertIn("12:00 PM to 8:00 PM", c.sent[0]["text"]); self.assertNotIn("thread_ts", c.sent[0])
        self.assertEqual(e["handled"], "101.0"); self.assertEqual(e["said"], ["9001.0"])

    def test_a_thread_answer_is_confirmed_in_the_thread(self):
        c = FakeSlack([q(1)], [msg("101.0", "U1", "off", thread_ts="100.0")])
        self.go(c, dict(ENTRY))
        self.assertEqual(c.sent[0]["thread_ts"], "100.0")
        self.assertEqual(self.saved[0][0], [("a", "2027-05-31", "off", "")])

    def test_unclear_is_handed_over_once_and_nothing_is_set(self):
        c = FakeSlack([q(), msg("101.0", "U1", "maybe a half day?"), msg("102.0", "U1", "probably early")])
        self.go(c, dict(ENTRY))
        self.assertEqual(self.saved, []); self.assertEqual(len(c.sent), 1)
        self.assertIn("<@%s>" % MEGAN, c.sent[0]["text"])

    def test_hours_lucy_cannot_follow_are_handed_over_and_not_set(self):
        c = FakeSlack([q(), msg("101.0", "U1", "8 to 12")])
        self.go(c, dict(ENTRY))
        self.assertEqual(self.saved, [])
        self.assertIn("outside the ones I can follow", c.sent[0]["text"]); self.assertIn("<@%s>" % EVE, c.sent[0]["text"])

    def test_early_hours_are_set_once_the_office_computer_reads_them(self):
        c = FakeSlack([q(), msg("101.0", "U1", "8 to 12")])
        self.go(c, dict(ENTRY), releases={"a": R.HOLIDAY_READ_SINCE})
        self.assertEqual(self.saved[0][0], [("a", "2027-05-31", "08:00", "12:00")])
        self.assertIn("8:00 AM to 12:00 PM", c.sent[0]["text"])

    def test_megan_sets_it_in_the_thread_after_a_handover(self):
        c = FakeSlack([q(1), msg("101.0", "U1", "maybe a half day?")], [msg("103.0", MEGAN, "12 to 5", thread_ts="100.0")])
        self.go(c, dict(ENTRY))
        self.assertEqual(self.saved[0][0], [("a", "2027-05-31", "12:00", "17:00")])

    def test_nothing_is_read_twice(self):
        c = FakeSlack([q(), msg("101.0", "U1", "12 to 8")])
        _bad, e = self.go(c, dict(ENTRY))
        self.go(c, e)
        self.assertEqual(len(self.saved), 1); self.assertEqual(len(c.sent), 1)

    def test_chatter_is_not_an_answer(self):
        c = FakeSlack([q(), msg("101.0", "U1", "Thanks Lucy!")])
        self.go(c, dict(ENTRY))
        self.assertEqual((self.saved, c.sent), ([], []))

    def test_switched_off_touches_nothing(self):
        c = FakeSlack([q(), msg("101.0", "U1", "12 to 8")])
        _bad, e = self.go(c, dict(ENTRY), live=False)
        self.assertEqual((self.saved, c.sent), ([], [])); self.assertNotIn("handled", e)

    def test_a_dry_run_touches_nothing(self):
        c = FakeSlack([q(), msg("101.0", "U1", "12 to 8")])
        self.go(c, dict(ENTRY), send=False)
        self.assertEqual((self.saved, c.sent), ([], []))

    def test_megans_preview_is_answered_but_changes_nothing_even_when_off(self):
        c = FakeSlack([q(), msg("101.0", MEGAN, "12 to 8")])
        e = dict(ENTRY, people=[MEGAN], offices=[], preview=True, ts="100.0")
        self.now = dt.datetime.fromtimestamp(200.0)
        self.go(c, e, live=False, hid="preview", uid=MEGAN)
        self.assertEqual(self.saved, [])
        self.assertTrue(c.sent[0]["text"].startswith("_Test only. Nothing was changed._\n"))
        self.assertIn("12:00 PM to 8:00 PM", c.sent[0]["text"])

    def test_after_the_holiday_nobody_is_read(self):
        c = FakeSlack([q(), msg("101.0", "U1", "12 to 8")])
        self.now = dt.datetime(2027, 6, 1, 9, 0)
        self.go(c, dict(ENTRY))
        self.assertEqual((self.saved, c.sent), ([], []))


NEW = R.HOLIDAY_READ_SINCE
OLD = "2026.12.31.12"


class CanFollowTest(unittest.TestCase):
    """Lucy only confirms hours the office's own computer reads knocks for."""

    def test_inside_the_everyday_reading_day_needs_no_update(self):
        self.assertTrue(R.can_follow(office(), D(2027, 5, 31), "12:00", "20:00"))
        self.assertTrue(R.can_follow(office(), D(2027, 5, 31), "10:00", "21:30", OLD))
        self.assertTrue(R.can_follow(office(), D(2027, 12, 25), "10:00", "16:00"))      # a Saturday

    def test_off_and_usual_always(self):
        self.assertTrue(R.can_follow(office(), D(2027, 7, 4), "off", ""))
        self.assertTrue(R.can_follow(office(), D(2027, 7, 4), "", ""))

    def test_an_early_holiday_start_is_followed_on_an_updated_computer(self):
        self.assertTrue(R.can_follow(office(), D(2027, 5, 31), "08:00", "12:00", NEW))
        self.assertTrue(R.can_follow(office(), D(2027, 5, 31), "07:00", "15:00", "2027.03.02.1"))
        self.assertFalse(R.can_follow(office(), D(2027, 5, 31), "08:00", "12:00", OLD))
        self.assertFalse(R.can_follow(office(), D(2027, 5, 31), "08:00", "12:00", ""))
        self.assertFalse(R.can_follow(office(), D(2027, 5, 31), "06:30", "12:00", NEW))  # before the read opens

    def test_a_worked_sunday_holiday(self):
        self.assertTrue(R.can_follow(office(), D(2027, 7, 4), "12:00", "18:00", NEW))
        self.assertFalse(R.can_follow(office(), D(2027, 7, 4), "12:00", "18:00", OLD))
        self.assertFalse(R.can_follow(office("valeria"), D(2027, 7, 4), "12:00", "18:00", NEW))  # set-time boards

    def test_an_ordinary_day_is_not_a_holiday(self):
        self.assertFalse(R.can_follow(office(), D(2027, 6, 1), "08:00", "12:00", NEW))
        self.assertFalse(R.can_follow(office(), D(2027, 6, 6), "12:00", "18:00", NEW))   # a plain Sunday

    def test_the_end_never_moves_past_what_posts_today(self):
        self.assertFalse(R.can_follow(office(), D(2027, 5, 31), "12:00", "22:00", NEW))
        self.assertFalse(R.can_follow(office(), D(2027, 12, 25), "10:00", "19:00", NEW))    # Saturday past 5

    def test_hours_an_office_already_keeps_are_followed(self):
        late_sat = office(sat_end="20:30")
        self.assertTrue(R.can_follow(late_sat, D(2027, 12, 25), "12:00", "20:30"))
        self.assertTrue(R.can_follow(office("steve"), D(2027, 12, 25), "12:00", "20:30"))  # his own later end


class OfficeComputerTest(unittest.TestCase):
    """The half that runs on the office's own computer (icd_alerts/config)."""

    def test_the_two_calendars_are_one(self):
        from automations.icd_alerts import config as C
        for year in (2027, 2028, 2029, 2030):
            asked = {d for y in (year - 1, year) for h in R.holidays(y) for d, _n in h if d.year == year}
            self.assertEqual(C.holiday_dates(year), asked, year)

    def test_the_read_is_open_seven_to_ten_on_a_holiday_only(self):
        from automations.icd_alerts import config as C
        at = lambda y, mo, d, h, mi=0: dt.datetime(y, mo, d, h, mi)
        self.assertTrue(C.holiday_knocks_now(at(2027, 5, 31, 7, 0)))
        self.assertTrue(C.holiday_knocks_now(at(2027, 5, 31, 22, 0)))
        self.assertTrue(C.holiday_knocks_now(at(2027, 7, 4, 9, 30)))            # a Sunday
        self.assertTrue(C.holiday_knocks_now(at(2028, 1, 1, 8, 0)))
        self.assertFalse(C.holiday_knocks_now(at(2027, 5, 31, 6, 59)))
        self.assertFalse(C.holiday_knocks_now(at(2027, 5, 31, 22, 1)))
        self.assertFalse(C.holiday_knocks_now(at(2027, 6, 1, 9, 0)))
        self.assertFalse(C.holiday_knocks_now(at(2027, 6, 6, 12, 0)))           # a plain Sunday

    def test_the_release_that_carries_it_is_the_one_being_shipped_or_older(self):
        shipped = (Path(R.__file__).resolve().parents[1] / "icd_alerts" / "agent_release.txt").read_text().strip()
        self.assertLessEqual(R._rel(R.HOLIDAY_READ_SINCE), R._rel(shipped))


class FieldEndTest(unittest.TestCase):
    """The recap, the day's last line and the day-complete check all ask
    offices.field_end, so a holiday's hours move them too."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(O, "ONE_OFF_CACHE", Path(self.tmp.name) / "one_off.json"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(O, "_ONE_OFF_MEMO", (None, {})); p.start(); self.addCleanup(p.stop)
        O.ONE_OFF_CACHE.write_text(json.dumps({"a": {"2027-05-31": ["12:00", "17:00"]},
                                               "b": {"2027-05-31": ["off"]}}))

    def test_field_end(self):
        at = dt.datetime(2027, 5, 31, 18, 0)
        self.assertEqual(O.field_end(office("a"), at), "17:00")
        self.assertIsNone(O.field_end(office("b"), at))
        self.assertEqual(O.field_end(office("c"), at), "20:30")
        self.assertEqual(O.field_end(office("c"), dt.datetime(2027, 6, 5, 12, 0)), "17:00")     # Saturday
        self.assertIsNone(O.field_end(office("c", saturday=False), dt.datetime(2027, 6, 5, 12, 0)))
        self.assertIsNone(O.field_end(office("c"), dt.datetime(2027, 6, 6, 12, 0)))             # Sunday

    def test_the_day_is_over_when_the_owner_said(self):
        from automations.icd_alerts import gap_callouts as G
        self.assertTrue(G.after_the_bell(office("a"), dt.datetime(2027, 5, 31, 17, 30)))
        self.assertFalse(G.after_the_bell(office("c"), dt.datetime(2027, 5, 31, 17, 30)))
        self.assertFalse(G.after_the_bell(office("b"), dt.datetime(2027, 5, 31, 21, 0)))        # off: no bell at all

    def test_the_day_complete_check_follows_it(self):
        from automations.rashad_metrics import knocks_relay as KR
        self.assertEqual(KR._window_end(office("a"), D(2027, 5, 31)), "17:00")
        self.assertIsNone(KR._window_end(office("b"), D(2027, 5, 31)))
        self.assertEqual(KR._window_end(office("c"), D(2027, 5, 31)), "20:30")


class HoursTabTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(O, "ONE_OFF_CACHE", Path(self.tmp.name) / "one_off.json"); p.start(); self.addCleanup(p.stop)
        p = mock.patch.object(O, "_ONE_OFF_MEMO", (None, {})); p.start(); self.addCleanup(p.stop)

    def put(self, rows):
        O.ONE_OFF_CACHE.write_text(json.dumps(O.one_off_rows_to_map(rows)))

    def test_last_row_wins_and_blank_goes_back_to_usual(self):
        m = O.one_off_rows_to_map([["a", "2027-05-31", "12:00", "20:00"], ["a", "2027-05-31", "off", ""],
                                   ["b", "2027-05-31", "11:00", "19:00"], ["b", "2027-05-31", "", ""],
                                   ["c", "2027-05-31", "noonish", "8"], ["", "2027-05-31", "off", ""]])
        self.assertEqual(m, {"a": {"2027-05-31": ["off"]}, "b": {}})

    def test_no_file_means_usual_hours(self):
        a = office("a")
        self.assertTrue(O.in_field_hours(a, dt.datetime(2027, 5, 31, 14, 0)))
        self.assertFalse(O.in_field_hours(a, dt.datetime(2027, 5, 31, 12, 30)))

    def test_hours_an_owner_gave_are_used_that_day_only(self):
        self.put([["a", "2027-05-31", "12:00", "17:00"]])
        a, b = office("a"), office("b")
        self.assertTrue(O.in_field_hours(a, dt.datetime(2027, 5, 31, 12, 30)))
        self.assertFalse(O.in_field_hours(a, dt.datetime(2027, 5, 31, 18, 0)))
        self.assertFalse(O.in_field_hours(b, dt.datetime(2027, 5, 31, 12, 30)))
        self.assertFalse(O.in_field_hours(a, dt.datetime(2027, 6, 1, 12, 30)))
        self.assertEqual(O.extra_field_day(a, dt.datetime(2027, 5, 31, 9, 0)), ("12:00", "17:00"))

    def test_off_means_quiet_all_day(self):
        self.put([["a", "2027-05-31", "off", ""]])
        self.assertFalse(O.in_field_hours(office("a"), dt.datetime(2027, 5, 31, 14, 0)))
        self.assertIsNone(O.extra_field_day(office("a"), dt.datetime(2027, 5, 31, 14, 0)))

    def test_what_is_written_in_the_code_wins(self):
        self.put([["nicolas", "2026-12-31", "off", ""]])
        self.assertTrue(O.in_field_hours(office("nicolas"), dt.datetime(2026, 12, 31, 12, 30)))


class TickTest(unittest.TestCase):
    def test_the_question_goes_once_a_day_from_ten(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(R, "MARKER", Path(tmp) / "m.json"), \
                mock.patch.object(R, "run", return_value=0) as run, mock.patch.object(R, "read_answers", return_value=0):
            R.tick(dt.datetime(2027, 5, 28, 9, 45), send=True, log=lambda *_: None)
            run.assert_not_called()
            R.tick(dt.datetime(2027, 5, 28, 10, 0), send=True, log=lambda *_: None)
            R.tick(dt.datetime(2027, 5, 28, 10, 15), send=True, log=lambda *_: None)
            self.assertEqual(run.call_count, 1)
            R.tick(dt.datetime(2027, 5, 29, 10, 0), send=True, log=lambda *_: None)
            self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
