"""Night prefill (Carlos 2026-12-16: "starting at 1 a.m. ... every hour"): the
walk reads numbers and emails once an hour from 1 AM and sends nobody; the Octo
lookup follows at :20 and signs a signed-out account back in first.

Run:  PYTHONPATH=. python -m unittest automations.oat_processing.test_night_prefill
"""
import datetime as dt
import unittest
from unittest import mock

from automations.icd_alerts import resume_push as P
from automations.oat_processing import indeed_signin as S
from automations.oat_processing import octo_lookup as O


def at(h, m=0, day=17):                      # 2026-12-17 is a Thursday
    return dt.datetime(2026, 12, day, h, m)


class NightPush(unittest.TestCase):
    def test_nobody_is_sent_at_night(self):
        for h, m in ((1, 0), (3, 30), (5, 0), (5, 29)):
            self.assertEqual(P.weekend_mode(True, "11580", at(h, m))[:2], (False, True), (h, m))

    def test_the_morning_push_is_live(self):
        self.assertEqual(P.weekend_mode(True, "11580", at(5, 30))[:2], (True, False))
        self.assertEqual(P.weekend_mode(True, "11580", at(0, 59))[:2], (True, False))

    def test_other_offices_have_no_night(self):
        self.assertFalse(P.night_now(at(2), "11280"))
        self.assertEqual(P.weekend_mode(True, "11280", at(2))[:2], (True, False))

    def _due(self, now, last, ids=("11580",)):
        with mock.patch.object(P, "office_ids", lambda record=None: list(ids)), \
             mock.patch.object(P, "_state", lambda: {"last_start": last.isoformat() if last else None}), \
             mock.patch.object(P, "_past_stop", lambda now, oid=None: False), \
             mock.patch.object(P, "_lock_held", lambda now=None: False):
            return P.due(now)

    def test_once_an_hour_on_the_hour(self):
        self.assertFalse(self._due(at(0, 50), at(14, 50, 16)))
        self.assertTrue(self._due(at(1, 0), at(14, 50, 16)))
        self.assertFalse(self._due(at(1, 30), at(1, 1)))
        self.assertFalse(self._due(at(1, 59), at(1, 1)))
        self.assertTrue(self._due(at(2, 0), at(1, 1)))
        self.assertTrue(self._due(at(5, 0), at(4, 2)))

    def test_no_night_pass_runs_into_the_first_push(self):
        self.assertFalse(self._due(at(5, 10), at(4, 2)))
        self.assertTrue(self._due(at(5, 30), at(5, 1)))

    def test_another_office_waits_for_half_past_five(self):
        self.assertFalse(self._due(at(2, 0), at(14, 50, 16), ids=("11280",)))
        self.assertTrue(self._due(at(5, 30), at(14, 50, 16), ids=("11280",)))

    def test_daytime_is_still_every_fifteen_minutes(self):
        self.assertFalse(self._due(at(9, 10), at(9, 0)))
        self.assertTrue(self._due(at(9, 15), at(9, 0)))


class NightLookup(unittest.TestCase):
    def setUp(self):
        # the slots themselves, for an office that still uses them (SweepOnly has Carlos's)
        so = mock.patch.object(O, "SWEEP_ONLY_OFFICES", set())
        so.start()
        self.addCleanup(so.stop)

    def test_slots(self):
        self.assertIsNone(O.slot_now(at(1, 10)))
        self.assertEqual(O.slot_now(at(1, 20)), "night1")
        self.assertEqual(O.slot_now(at(2, 20)), "night2")
        self.assertEqual(O.slot_now(at(3, 20)), "night3")
        self.assertIsNone(O.slot_now(at(4, 0)))          # the ad ledger's sweep
        self.assertTrue(O.slot_has_lookups("night1"))
        self.assertTrue(O.is_night("night2"))
        self.assertFalse(O.is_night("am"))
        self.assertFalse(O.is_night(None))

    def _kick(self, offices):
        got = []
        with mock.patch.object(O, "enabled", lambda: list(offices)), \
             mock.patch.object(O, "due", lambda now=None: "night1"), \
             mock.patch.object(O, "_state", dict), \
             mock.patch.object(O, "_save_state", lambda st: None), \
             mock.patch.object(O, "_log_path", lambda: "/dev/null"), \
             mock.patch.object(O.subprocess, "Popen", lambda argv, **k: got.append(argv)):
            O.maybe_kick(log=lambda m: None)
        return got

    def test_the_night_kick_is_his_office_lookups_only(self):
        (argv,) = self._kick(["11280", "11580"])
        self.assertIn("--no-billing", argv)
        self.assertNotIn("--billing-only", argv)
        self.assertEqual(argv[-2:], ["--office", "11580"])

    def test_another_office_gets_no_night_run(self):
        self.assertEqual(self._kick(["11280"]), [])


class OffHisScreen(unittest.TestCase):
    """Carlos 2026-12-16: no Octo windows once the 5:30 push starts."""

    def setUp(self):
        # the slots themselves, for an office that still uses them (SweepOnly has Carlos's)
        so = mock.patch.object(O, "SWEEP_ONLY_OFFICES", set())
        so.start()
        self.addCleanup(so.stop)

    def test_the_stop_is_ten_minutes_before_the_first_push(self):
        self.assertEqual(O.hands_off_at("11580", at(4, 0)), at(5, 20))
        self.assertIsNone(O.hands_off_at("11580", at(14, 30)))     # the afternoon sweep keeps its time
        self.assertIsNone(O.hands_off_at("11280", at(4, 0)))

    def test_it_follows_the_push_time(self):
        with mock.patch.object(P, "DAY_START", (6, 0)):
            self.assertEqual(O.hands_off_at("11580", at(4, 0)), at(5, 50))

    def test_the_five_am_slot_does_not_start_late(self):
        self.assertFalse(O.morning_over("11580", at(5, 0)))
        self.assertTrue(O.morning_over("11580", at(5, 20)))
        self.assertTrue(O.morning_over("11580", at(6, 30)))
        self.assertFalse(O.morning_over("11280", at(6, 30)))

    def _kick_at(self, now):
        got, saved = [], []

        class Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return now
        with mock.patch.object(O, "enabled", lambda: ["11580"]), \
             mock.patch.object(O.dt, "datetime", Clock), \
             mock.patch.object(O, "_lock_held", lambda n=None: False), \
             mock.patch.object(O, "kick_request", lambda now=None: None), \
             mock.patch.object(O, "billing_swept_recently", lambda now=None: True), \
             mock.patch.object(O, "_state", dict), \
             mock.patch.object(O, "_save_state", saved.append), \
             mock.patch.object(O, "_log_path", lambda: "/dev/null"), \
             mock.patch.object(O.subprocess, "Popen", lambda argv, **k: got.append(argv)):
            O.maybe_kick(log=lambda m: None)
        return len(got)

    def test_nothing_opens_between_the_push_start_and_the_afternoon(self):
        self.assertEqual(self._kick_at(at(5, 0)), 1)
        for h, m in ((5, 20), (5, 30), (6, 15), (6, 59), (9, 0), (12, 0)):
            self.assertEqual(self._kick_at(at(h, m)), 0, (h, m))


class SweepOnly(unittest.TestCase):
    """Carlos 2026-12-17: 4am and 9pm (the ad ledger's sweep) and no other opening."""

    def _kick(self, slot, offices, request=None):
        got, saved = [], []
        with mock.patch.object(O, "enabled", lambda: list(offices)), \
             mock.patch.object(O, "due", lambda now=None: slot), \
             mock.patch.object(O, "kick_request", lambda now=None: request), \
             mock.patch.object(O, "morning_over", lambda o, now=None: False), \
             mock.patch.object(O, "billing_swept_recently", lambda now=None: False), \
             mock.patch.object(O, "_state", dict), \
             mock.patch.object(O, "_save_state", saved.append), \
             mock.patch.object(O, "_log_path", lambda: "/dev/null"), \
             mock.patch.object(O.subprocess, "Popen", lambda argv, **k: got.append(argv)):
            O.maybe_kick(log=lambda m: None)
        return got, saved

    def test_no_slot_opens_his_accounts(self):
        for slot in [s[0] for s in O.SLOTS + O.NIGHT_SLOTS]:
            self.assertEqual(self._kick(slot, ["11580"]), ([], []), slot)

    def test_another_office_keeps_its_slots(self):
        (argv,), _ = self._kick("pm", ["11280", "11580"])
        self.assertEqual(argv[-2:], ["--office", "11280"])

    def test_a_run_somebody_asked_for_still_runs(self):
        for slot in (None, "night1"):
            (argv,), _ = self._kick(slot, ["11580"], {"id": "x", "lookups": True, "billing": False})
            self.assertEqual(argv[-2:], ["--office", "11580"])


class Email(unittest.TestCase):
    def test_the_applicants_own_address(self):
        self.assertEqual(O.pick_email("Pat Sample\npat.sample@example.com\nDallas"), "pat.sample@example.com")

    def test_indeeds_and_the_accounts_own_are_not_the_applicant(self):
        t = "conversation-x1@indeedemail.com hr@titanium-tx.com noreply@indeed.com"
        self.assertEqual(O.pick_email(t, ["titanium-tx.com"]), "")

    def test_two_addresses_is_unsure(self):
        self.assertEqual(O.pick_email("a@example.com b@example.org"), "")


    def test_only_the_applicants_part_of_the_page_is_read(self):
        asked = []
        class Page:
            def evaluate(self, js):
                asked.append(js)
                return "pat.sample@example.com"
        self.assertEqual(O.candidate_email(Page()), "pat.sample@example.com")
        self.assertIn("querySelector('main')", asked[0])


class SignIn(unittest.TestCase):
    def test_one_tile_or_the_profiles_own_domain(self):
        self.assertEqual(S.pick_tile(["someone@gmail.com"], ["titanium-tx.com"]), 0)
        self.assertEqual(S.pick_tile(["a@gmail.com", "hr@titanium-tx.com"], ["titanium-tx.com"]), 1)

    def test_never_guesses_between_two(self):
        self.assertIsNone(S.pick_tile(["a@gmail.com", "b@gmail.com"], ["titanium-tx.com"]))
        self.assertIsNone(S.pick_tile([], ["titanium-tx.com"]))

    def test_only_his_office(self):
        self.assertEqual(S.AUTO_SIGNIN_OFFICES, {"11580"})

    def test_google_asking_for_a_password_stops(self):
        class Page:
            url = "https://accounts.google.com/x"
            def wait_for_timeout(self, ms): pass
            def is_closed(self): return False
            def evaluate(self, js): return "Enter your password"
        self.assertTrue(S._google(Page(), {"domains": []}).startswith(S.NEEDS))


if __name__ == "__main__":
    unittest.main()
