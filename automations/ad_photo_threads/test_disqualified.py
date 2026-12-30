"""python -m unittest automations.ad_photo_threads.test_disqualified

Fake Slack and an in-memory state only: nothing here touches the real ones."""
import copy
import datetime as dt
import unittest
from unittest import mock

from automations.ad_photo_threads import config, disqualified as dq, post
from automations.ad_photo_threads.test_weekly import ThreadSlack, cand, day, fake_uploads

MON = dt.date(2026, 12, 28)
FRI = dt.date(2027, 1, 1)
O = {"key": "rafael"}
CH = "CTEST"


class Slack(ThreadSlack):
    def __init__(self):
        super().__init__()
        self.pins = set()

    def chat_update(self, **kw):
        for m in self.msgs:
            if m["ts"] == kw["ts"]:
                m["text"] = kw["text"]

    def conversations_history(self, **kw):
        return {"messages": [dict(m, pinned_to=["CTEST"] if m["ts"] in self.pins else [])
                             for m in self.msgs if m["ts"] == m["thread_ts"]]}

    def pins_add(self, **kw):
        self.pins.add(kw["timestamp"])

    def pins_remove(self, **kw):
        self.pins.remove(kw["timestamp"])

    def pinned(self):
        return [m["text"] for m in self.msgs if m["ts"] in self.pins]

    def headers(self):
        return [m["text"] for m in self.msgs if m["ts"] == m["thread_ts"]]


def at(d, h=17):
    return dt.datetime(d.year, d.month, d.day, h)


class DisqualifiedTest(unittest.TestCase):
    def setUp(self):
        self.state = {}
        self.cl = Slack()
        self.days = {}
        for p in (mock.patch.object(post, "_load_state", lambda: copy.deepcopy(self.state)),
                  mock.patch.object(post, "_save_state", self._save),
                  mock.patch.object(post, "_uploads", fake_uploads),
                  mock.patch.object(config, "DISQUALIFIED_OFFICES", {"rafael"}),
                  mock.patch("automations.shared.slack_metrics_post.wait_for_share",
                             lambda *a, **k: True)):
            p.start()
            self.addCleanup(p.stop)

    def _save(self, s):
        self.state = copy.deepcopy(s)

    def build(self, d, **kw):
        return day(d, self.days.get(d, []))

    def due(self, d, h=17):
        return dq.if_due(O, CH, d, at(d, h), cl=self.cl, build=self.build)

    def test_who_counts(self):
        blank = cand("Blank")
        blank.qualify = ""
        self.assertTrue(dq.is_dq(cand("No", ok=False)))
        self.assertFalse(dq.is_dq(cand("Yes")))
        self.assertFalse(dq.is_dq(cand("Left", q="Disqualify - Declined")))
        self.assertFalse(dq.is_dq(blank))

    def test_a_slack_only_person_who_declined_is_out(self):
        c = cand("Jess", ok=False)
        c.notes = ["declined, not interested"]
        self.assertTrue(dq.is_dq(c))            # on the sheet: the sheet decides
        c.unlisted = True
        self.assertFalse(dq.is_dq(c))
        c.notes = ["poor communication"]
        self.assertTrue(dq.is_dq(c))

    def test_daily_once_with_people_in_the_thread(self):
        self.days[MON] = [cand("Ann", ok=False), cand("Bob"),
                          cand("Cy", ok=False, ad=None)]
        self.due(MON)
        self.assertEqual(self.cl.headers(), ["*Disqualified · Monday 12/28*"])
        replies = self.cl.thread(self.cl.msgs[0]["ts"])
        self.assertIn("❌ Ann", replies[0])
        self.assertIn("Ad not known", replies[1])
        self.assertEqual(replies[-1], "*Day total · Monday 12/28*\n👥 People seen: *3*\n"
                                      "❌ Disqualified: *2* (67%)")
        self.assertNotIn("Bob", "".join(replies))
        self.assertEqual(self.due(MON), [])
        self.assertEqual(len(self.cl.headers()), 1)

    def test_friday_posts_the_week_too(self):
        self.days = {MON: [cand("Ann", ok=False)], FRI: [cand("Dee", ok=False)]}
        self.due(FRI)
        self.assertEqual(self.cl.headers(), ["*Disqualified · Friday 1/1*",
                                             "*Weekly Disqualified · WE 1.3*"])
        week = "".join(self.cl.thread(self.cl.msgs[3]["ts"]))
        self.assertIn("Ann · 4⭐ · Camila · Mon 12/28", week)
        self.assertIn("Dee", week)

    def test_holiday_friday_still_closes_the_week(self):
        self.days = {MON: [cand("Ann", ok=False)]}
        self.assertEqual(self.due(FRI, 17), [])
        self.due(FRI, 18)
        self.assertEqual(self.cl.headers(), ["*Weekly Disqualified · WE 1.3*"])

    def test_empty_sheet_waits_and_nobody_dq_says_so(self):
        self.assertEqual(self.due(MON), [])
        self.assertFalse(dq.done(CH, dq.DAILY, MON))
        self.days[MON] = [cand("Bob")]
        self.due(MON)
        self.assertEqual(self.cl.headers(),
                         ["*Disqualified · Monday 12/28 -- no disqualifieds today*"])
        self.assertEqual(self.cl.pinned(), self.cl.headers())
        self.assertIn("People seen: *1*", self.cl.thread(self.cl.msgs[0]["ts"])[0])
        self.assertTrue(dq.done(CH, dq.DAILY, MON))

    def test_stars_only_posts_nothing_until_someone_is_marked(self):
        stars = cand("Bob")
        stars.qualify, stars.unrated = "", True
        for d in (MON, FRI):
            self.days[d] = [stars]
            self.assertEqual(self.due(d, 19), [])
            self.assertFalse(dq.done(CH, dq.DAILY, d))
        self.assertEqual(self.cl.msgs, [])
        self.days[MON] = [stars, cand("Ann", ok=False)]
        self.due(MON)
        self.assertEqual(self.cl.headers(), ["*Disqualified · Monday 12/28*"])
        self.due(FRI, 19)                       # Friday unmarked, the week isn't
        self.assertEqual(self.cl.headers()[1:], ["*Weekly Disqualified · WE 1.3*"])

    def test_died_halfway_finishes_in_the_same_thread(self):
        self.days[MON] = [cand("Ann", ok=False), cand("Eli", ok=False, ad="plano")]
        real, calls = self.cl.files_upload_v2, []

        def flaky(**kw):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("slack down")
            return real(**kw)
        self.cl.files_upload_v2 = flaky
        with self.assertRaises(RuntimeError):
            self.due(MON)
        self.due(MON)
        self.assertEqual(len(self.cl.headers()), 1)
        self.assertEqual(len(self.cl.thread(self.cl.msgs[0]["ts"])), 3)

    def test_pins_keep_two_dailies_and_one_weekly(self):
        ad = self.cl.chat_postMessage(text="*AT&T Sales Agent*")["ts"]
        self.cl.pins_add(timestamp=ad)
        fri = FRI - dt.timedelta(days=7)
        for d in (fri, MON, MON + dt.timedelta(days=1), FRI):
            self.days[d] = [cand("Ann", ok=False)]
            self.due(d)
            if d == MON:
                self.assertEqual(self.cl.pinned()[1:], [
                    "*Disqualified · Friday 12/25*", "*Weekly Disqualified · WE 12.27*",
                    "*Disqualified · Monday 12/28*"])
        self.assertEqual(self.cl.pinned(), [
            "*AT&T Sales Agent*", "*Disqualified · Tuesday 12/29*",
            "*Disqualified · Friday 1/1*", "*Weekly Disqualified · WE 1.3*"])

    def test_a_pin_that_fails_never_costs_the_post(self):
        self.days[MON] = [cand("Ann", ok=False)]
        self.cl.conversations_history = mock.Mock(side_effect=RuntimeError("down"))
        self.assertEqual(len(self.due(MON)), 1)
        self.assertTrue(dq.done(CH, dq.DAILY, MON))

    def test_off_and_sample(self):
        self.days[MON] = [cand("Ann", ok=False)]
        with mock.patch.object(config, "DISQUALIFIED_OFFICES", set()):
            self.assertEqual(self.due(MON), [])
        self.assertEqual(self.cl.msgs, [])
        dq.publish(dq.DAILY, MON, [self.build(MON)], CH, cl=self.cl, record=False)
        self.assertEqual(self.state, {})


if __name__ == "__main__":
    unittest.main()
