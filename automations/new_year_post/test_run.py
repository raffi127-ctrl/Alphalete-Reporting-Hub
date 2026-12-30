"""Lucy's midnight New Year's message: right minute, right rooms, never twice."""
import datetime as dt
import unittest
from collections import namedtuple

from automations.icd_alerts.offices import Channel as Chan
from automations.new_year_post import run as R

Office = namedtuple("Office", "key label active timezone channels")
NOW = dt.datetime(2026, 12, 30, 15, 0, tzinfo=dt.timezone(dt.timedelta(hours=-6)))


def office(key, tz, active=True):
    return Office(key, key.title(), active, tz, ())


OFFICES = {
    "ny": office("ny", "America/New_York"),
    "chi": office("chi", "America/Chicago"),
    "den": office("den", "America/Denver"),
    "la": office("la", "America/Los_Angeles"),
    "share1": office("share1", "America/Chicago"),
    "share2": office("share2", "America/New_York"),
    "off": office("off", "America/Chicago", active=False),
    "waiting": office("waiting", "America/Chicago"),
}
APPROVED = {"ny": [Chan("C_NY", "#ny-sales")], "chi": [Chan("C_CHI", "#chi-sales")],
            "den": [Chan("C_DEN", "#den-sales")], "la": [Chan("C_LA", "#la-sales")],
            "share1": [Chan("C_SHARE", "#shared")], "share2": [Chan("C_SHARE", "#shared")],
            "off": [Chan("C_OFF", "#off")]}


class FakeSlack:
    def __init__(self):
        self.held = {}          # channel -> [{id, post_at, text}]
        self.n = 0
        self.fail = set()

    def chat_scheduledMessages_list(self, channel, oldest, latest):
        return {"scheduled_messages": [m for m in self.held.get(channel, [])
                                       if int(oldest) <= m["post_at"] <= int(latest)]}

    def chat_scheduleMessage(self, channel, post_at, text):
        if channel in self.fail:
            raise RuntimeError("not_in_channel")
        self.n += 1
        self.held.setdefault(channel, []).append({"id": "Q%d" % self.n, "post_at": post_at, "text": text})
        return {"ok": True}

    def chat_deleteScheduledMessage(self, channel, scheduled_message_id):
        self.held[channel] = [m for m in self.held[channel] if m["id"] != scheduled_message_id]
        return {"ok": True}


def the_plan(now=NOW):
    return R.plan(2027, now, R.rooms(OFFICES, APPROVED))


class TheMinute(unittest.TestCase):
    def test_midnight_is_each_offices_own(self):
        utc = lambda tz: dt.datetime.fromtimestamp(R.midnight(tz, 2027), dt.timezone.utc)
        self.assertEqual(utc("America/New_York"), dt.datetime(2027, 1, 1, 5, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(utc("America/Chicago"), dt.datetime(2027, 1, 1, 6, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(utc("America/Denver"), dt.datetime(2027, 1, 1, 7, 0, tzinfo=dt.timezone.utc))
        self.assertEqual(utc("America/Los_Angeles"), dt.datetime(2027, 1, 1, 8, 0, tzinfo=dt.timezone.utc))

    def test_the_year_is_the_next_january_1(self):
        self.assertEqual(R.new_year_for(dt.datetime(2026, 12, 30, 15, 0)), 2027)
        self.assertEqual(R.new_year_for(dt.datetime(2026, 12, 31, 23, 59)), 2027)
        self.assertEqual(R.new_year_for(dt.datetime(2027, 1, 1, 0, 30)), 2027)
        self.assertEqual(R.new_year_for(dt.datetime(2027, 1, 2, 9, 0)), 2028)

    def test_a_shared_channel_gets_one_message_at_the_earliest_midnight(self):
        shared = [r for r in the_plan()["send"] if r["channel"] == "C_SHARE"]
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0]["post_at"], R.midnight("America/New_York", 2027))
        self.assertEqual(sorted(shared[0]["offices"]), ["share1", "share2"])


class TheRooms(unittest.TestCase):
    def test_switched_off_and_waiting_offices_get_nothing(self):
        p = the_plan()
        self.assertEqual(sorted(r["channel"] for r in p["send"]),
                         ["C_CHI", "C_DEN", "C_LA", "C_NY", "C_SHARE"])
        self.assertEqual([h["office"] for h in p["held"]], ["waiting"])

    def test_megans_dm_is_never_a_sales_channel(self):
        from automations.icd_alerts import offices as O
        self.assertNotIn(O.HOLDING_DM, [r["channel"] for r in the_plan()["send"]])


class TheMessage(unittest.TestCase):
    def test_it_says_what_megan_asked_for(self):
        text = R.message(2027)
        for want in ("happy new year", "thank you", "growth we had in 2026", "2027",
                     "best year yet", "10x pbns", "grateful", "lucy"):
            self.assertIn(want, text.lower())
        self.assertNotIn("{", text)
        for cut in ("snitching", "hug somebody"):          # Megan cut these
            self.assertNotIn(cut, text.lower())

    def test_blank_is_refused(self):
        old, R.MESSAGE = R.MESSAGE, "  \n "
        try:
            with self.assertRaises(ValueError):
                R.message(2027)
        finally:
            R.MESSAGE = old


class Scheduling(unittest.TestCase):
    def test_each_room_gets_one_at_its_midnight(self):
        s = FakeSlack()
        done = R.schedule(the_plan()["send"], lambda k: s, log=lambda *_: None)
        self.assertEqual(done["scheduled"], 5)
        self.assertEqual(s.held["C_LA"][0]["post_at"], R.midnight("America/Los_Angeles", 2027))
        self.assertEqual(s.held["C_NY"][0]["text"], R.message(2027))

    def test_running_it_again_never_doubles(self):
        s = FakeSlack()
        R.schedule(the_plan()["send"], lambda k: s, log=lambda *_: None)
        done = R.schedule(the_plan()["send"], lambda k: s, log=lambda *_: None)
        self.assertEqual(done, {"scheduled": 0, "already": 5, "replaced": 0, "passed": 0, "failed": 0})
        self.assertTrue(all(len(v) == 1 for v in s.held.values()))

    def test_slack_rewriting_the_emoji_is_still_the_same_message(self):
        s = FakeSlack()
        R.schedule(the_plan()["send"], lambda k: s, log=lambda *_: None)
        for held in s.held.values():            # how Slack hands it back
            held[0]["text"] = (held[0]["text"].replace("🎆", ":fireworks:").replace("❤️", ":heart:")
                               .replace("🚀", ":rocket:").replace("👀", ":eyes:")
                               .replace("🤌", ":pinched_fingers:").replace("🚪", ":door:")
                               .replace("😘", ":kissing_heart:").replace("'", "&#39;"))
        done = R.schedule(the_plan()["send"], lambda k: s, log=lambda *_: None)
        self.assertEqual((done["already"], done["replaced"]), (5, 0))

    def test_check_reads_and_changes_nothing(self):
        s = FakeSlack()
        rows = the_plan()["send"]
        self.assertEqual(R.check(rows, lambda k: s, log=lambda *_: None)["none"], 5)
        R.schedule(rows, lambda k: s, log=lambda *_: None)
        before = {k: list(v) for k, v in s.held.items()}
        done = R.check(rows, lambda k: s, log=lambda *_: None)
        self.assertEqual((done["one"], done["none"], done["extra"]), (5, 0, 0))
        self.assertEqual(before, {k: list(v) for k, v in s.held.items()})

    def test_new_wording_replaces_the_old(self):
        s = FakeSlack()
        R.schedule(the_plan()["send"], lambda k: s, log=lambda *_: None)
        old, R.MESSAGE = R.MESSAGE, R.MESSAGE + "\nP.S. {new}"
        try:
            done = R.schedule(the_plan()["send"], lambda k: s, log=lambda *_: None)
        finally:
            R.MESSAGE = old
        self.assertEqual(done["replaced"], 5)
        self.assertTrue(all(len(v) == 1 and "P.S. 2027" in v[0]["text"] for v in s.held.values()))

    def test_one_bad_room_does_not_cost_the_rest(self):
        s = FakeSlack(); s.fail.add("C_DEN")
        done = R.schedule(the_plan()["send"], lambda k: s, log=lambda *_: None)
        self.assertEqual((done["scheduled"], done["failed"]), (4, 1))

    def test_a_midnight_already_gone_is_not_sent_late(self):
        late = dt.datetime(2027, 1, 1, 0, 30, tzinfo=dt.timezone(dt.timedelta(hours=-6)))   # 12:30 AM Central
        s = FakeSlack()
        done = R.schedule(the_plan(late)["send"], lambda k: s, log=lambda *_: None)
        self.assertEqual(sorted(s.held), ["C_DEN", "C_LA"])
        self.assertEqual(done["passed"], 3)

    def test_cancel_takes_every_one_back(self):
        s = FakeSlack()
        R.schedule(the_plan()["send"], lambda k: s, log=lambda *_: None)
        done = R.cancel(the_plan()["send"], lambda k: s, log=lambda *_: None)
        self.assertEqual(done["cancelled"], 5)
        self.assertFalse(any(s.held.values()))


if __name__ == "__main__":
    unittest.main()
