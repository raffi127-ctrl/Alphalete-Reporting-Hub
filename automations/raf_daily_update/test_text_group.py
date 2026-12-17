"""The Daily Update as a group text (text_group.py) -- Cody's ASC A-Players."""
import datetime as dt
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

from automations.raf_daily_update import layout as L
from automations.raf_daily_update import offices as OFF
from automations.raf_daily_update import text_group as TG

CT = ZoneInfo("America/Chicago")
DAY = dt.date(2026, 12, 17)        # a Thursday


def row(first, last, status, phone="13615551234", int2="Anthony Ruiz",
        bob_date=""):
    return {"date": "12/17", "int1": "", "int2": int2, "first": first,
            "last": last, "phone": phone, "status": status,
            "bob_date": bob_date, "time": "", "email": "x@y.z", "ad": "ad"}


class Body(unittest.TestCase):
    # Megan 2026-12-17: exactly these two lines, the picture carries the rest.
    def test_two_lines_header_and_count(self):
        rows = [row("Jane", "Doe", L.BOB, bob_date="12/21"),
                row("Sam", "Lee", L.DECLINED),
                row("No", "Show", L.NO_SHOW)]
        self.assertEqual(TG.body(rows, DAY),
                         "Daily Update 12/17 \u2014 2nd Rounds\n"
                         "Accepted the position (1):")

    def test_no_names_or_phones_in_the_text(self):
        text = TG.body([row("Jane", "Doe", L.BOB)], DAY)
        self.assertNotIn("Jane", text)
        self.assertNotIn("555", text)

    def test_nobody_accepted_is_a_zero(self):
        self.assertTrue(TG.body([row("Sam", "Lee", L.DECLINED)], DAY)
                        .endswith("Accepted the position (0):"))


class Clock(unittest.TestCase):
    cody = OFF.OFFICES["cody"]

    def at(self, h, m, day=DAY):
        return dt.datetime(day.year, day.month, day.day, h, m, tzinfo=CT)

    def test_only_the_630_tick_is_due(self):
        # Megan 2026-12-17: 6:30 PM local. Lucy 1's clock ticks
        # 2:45 / 3:45 / 4:45 / 5:45 / 6:30 PM CT.
        for h, m in ((14, 45), (15, 45), (16, 45), (17, 45)):
            self.assertFalse(TG.is_due(self.cody, self.at(h, m)), (h, m))
        self.assertTrue(TG.is_due(self.cody, self.at(18, 30)))
        self.assertTrue(TG.is_due(self.cody, self.at(18, 37)))   # a late tick
        self.assertFalse(TG.is_due(self.cody, self.at(19, 15)))

    def test_the_clock_plist_ticks_at_630_mon_to_sat(self):
        import plistlib
        from pathlib import Path
        p = (Path(__file__).resolve().parents[2] / "deploy"
             / "com.alphalete.recruiting-day-texts.plist")
        ivs = plistlib.loads(p.read_bytes())["StartCalendarInterval"]
        days = {i["Weekday"] for i in ivs if (i["Hour"], i["Minute"]) == (18, 30)}
        self.assertEqual(days, {1, 2, 3, 4, 5, 6})

    def test_local_time(self):
        self.assertEqual(TG.local_time(self.cody), "6:30 PM")

    def test_never_sunday(self):
        self.assertFalse(TG.is_due(self.cody, self.at(18, 30, dt.date(2026, 12, 20))))

    def test_saturday_runs(self):
        self.assertTrue(TG.is_due(self.cody, self.at(18, 30, dt.date(2026, 12, 19))))

    def test_dispatch_queues_nothing_on_a_dry_run(self):
        logs = []
        with mock.patch.object(TG, "due", return_value=[self.cody]):
            self.assertEqual(TG.dispatch(dry_run=True, log=logs.append), 0)
        self.assertIn("daily_update_offices --office cody --post", logs[0])


class Offices(unittest.TestCase):
    def test_cody_is_a_text_office_not_slack(self):
        o = OFF.OFFICES["cody"]
        self.assertEqual(o.office_id, "21151")
        self.assertEqual(o.text_group, "ASC A-Players")
        self.assertTrue(o.text_live)           # Megan's go, 2026-12-17
        self.assertEqual(list(OFF.text_offices()), ["cody"])

    def test_slack_offices_unchanged(self):
        for k in ("raf", "omar", "algemar", "cyrus", "vincent"):
            self.assertEqual(OFF.OFFICES[k].text_group, "")


class Payload(unittest.TestCase):
    def test_round_trip_keeps_only_what_the_text_needs(self):
        rows = [row("Jane", "O'Brien", L.BOB)]
        p = TG.payload(OFF.OFFICES["cody"], DAY, rows)
        s = TG.encode(p)
        self.assertTrue(s.startswith("b64:"))
        for bad in (" ", "'", '"', ","):
            self.assertNotIn(bad, s)
        back = TG.decode(s)
        self.assertEqual(back["rows"][0]["last"], "O'Brien")
        self.assertNotIn("email", back["rows"][0])
        self.assertNotIn("ad", back["rows"][0])


class Send(unittest.TestCase):
    def test_dry_run_sends_nothing(self):
        logs = []
        with mock.patch.object(TG, "_preview") as pv, \
                mock.patch.object(TG, "deliver") as dv:
            TG.send([row("Jane", "Doe", L.BOB)], DAY, "img.png",
                    OFF.OFFICES["cody"], live=False, log=logs.append)
        pv.assert_not_called()
        dv.assert_not_called()
        self.assertTrue(any("not sent" in m for m in logs))

    def test_not_live_previews_to_megan_once(self):
        not_live = OFF.Office(key="cody", office_id="21151", owner="Cody Cannon",
                              text_group="ASC A-Players")
        state = {}
        with mock.patch.object(TG, "_preview") as pv, \
                mock.patch.object(TG, "_state", side_effect=lambda: state), \
                mock.patch.object(TG, "_remember",
                                  side_effect=lambda k: state.update({k: 1})):
            for _ in range(2):
                TG.send([row("Jane", "Doe", L.BOB)], DAY, "img.png",
                        not_live, live=True, log=lambda m: None)
        self.assertEqual(pv.call_count, 1)

    def test_live_hands_off_to_lucy_1(self):
        live = OFF.Office(key="cody", office_id="21151", owner="Cody Cannon",
                          text_group="ASC A-Players", text_live=True)
        with mock.patch.object(TG, "_this_machine", return_value="Lucy 3"), \
                mock.patch("automations.day_orchestrator.mini_control.enqueue") as enq:
            TG.send([row("Jane", "Doe", L.BOB)], DAY, "img.png", live,
                    live=True, log=lambda m: None)
        args, kw = enq.call_args
        self.assertEqual(args[0], "rerun")
        self.assertIn("--office cody --deliver-text b64:", args[1])
        self.assertEqual(kw["machine"], "Lucy 1")

    def test_deliver_refuses_a_not_live_office(self):
        not_live = OFF.Office(key="cody", office_id="21151", owner="Cody Cannon",
                              text_group="ASC A-Players")
        p = TG.payload(not_live, DAY, [row("Jane", "Doe", L.BOB)])
        with mock.patch.object(OFF, "get", return_value=not_live), \
                mock.patch("automations.b2b_dispositions.text_post.send_to_group") as s:
            TG.deliver(p, log=lambda m: None)
        s.assert_not_called()

    def test_live_deliver_texts_the_group_once(self):
        p = TG.payload(OFF.OFFICES["cody"], DAY, [row("Jane", "Doe", L.BOB)])
        state = {}
        dest = {"group": "ASC A-Players", "chat_guid": "g"}
        with mock.patch.object(TG, "_state", side_effect=lambda: state), \
                mock.patch.object(TG, "_remember",
                                  side_effect=lambda k: state.update({k: 1})), \
                mock.patch.object(TG, "_image", return_value="img.png"), \
                mock.patch.object(TG, "dest_for", return_value=dest), \
                mock.patch("automations.b2b_dispositions.text_post.send_to_group",
                           return_value={"ok": True}) as s:
            TG.deliver(p, log=lambda m: None)
            TG.deliver(p, log=lambda m: None)          # a second run: no resend
        s.assert_called_once()
        args, kw = s.call_args
        self.assertEqual(args[0], "ASC A-Players")
        self.assertEqual(args[1], "Daily Update 12/17 \u2014 2nd Rounds\n"
                                  "Accepted the position (1):")
        self.assertEqual(args[2], ["img.png"])
        self.assertEqual(kw["dest"], dest)
        self.assertFalse(kw["dry_run"])


class HubCard(unittest.TestCase):
    def test_pill_counts_only_the_5pm_offices(self):
        from automations import hub_cards
        card = hub_cards._second_round_post_card()
        self.assertEqual(card["daily_runs"], 5)
        self.assertIn("ASC A-Players", card["breakdown"])


if __name__ == "__main__":
    unittest.main()
