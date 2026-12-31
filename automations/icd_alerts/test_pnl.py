"""The PNL's DD check: the arithmetic, without a browser."""
import datetime as dt
import unittest

from automations.icd_alerts import pnl as P

CSV = (
    "﻿cl.ICD Owner Name,cl.DD Week,REP.Name,Total $ to ICD\n"
    "Jairo Ruiz,10/18/2026,Jane Doe (12345),\"$1,000.50\"\n"
    "Jairo Ruiz,10/18/2026,Jane Doe (12345),200\n"
    "Jairo Ruiz,10/18/2026,,($50.00)\n"
    "Jairo Ruiz,10/11/2026,Jane Doe (12345),300\n"
    "Carlos Hidalgo,10/18/2026,Someone Else (9),999\n"
)


class DdByRep(unittest.TestCase):
    def test_sums_per_rep_per_week_for_the_owner_only(self):
        weeks, seen = P.dd_by_rep(CSV, "Jairo Ruiz")
        we = dt.date(2026, 10, 18)
        self.assertEqual(weeks[we], {"Jane Doe": 1200.5, P.NO_REP: -50.0})
        self.assertEqual(weeks[dt.date(2026, 10, 11)], {"Jane Doe": 300.0})
        self.assertEqual(seen["owners"], 2)

    def test_owner_login_file_without_owner_column_is_all_theirs(self):
        text = "cl.DD Week,REP.Name,Total $ to ICD\n10/18/2026,A B (1),10\n"
        weeks, seen = P.dd_by_rep(text, "Jairo Ruiz")
        self.assertEqual(weeks, {dt.date(2026, 10, 18): {"A B": 10.0}})
        self.assertIn("owner", seen["missing"])

    def test_line_says_what_was_missing(self):
        weeks, seen = P.dd_by_rep("Foo,Bar\n1,2\n", "Jairo Ruiz")
        self.assertTrue(P.check_line(weeks, seen).startswith("DD file has no"))

    def test_line_gives_newest_week_total(self):
        weeks, seen = P.dd_by_rep(CSV, "Jairo Ruiz")
        self.assertIn("WE 2026-10-18: 2 reps $1,150.50", P.check_line(weeks, seen))

    def test_only_offices_that_asked(self):
        self.assertTrue(P.wanted({"office_key": "jairo15"}))
        self.assertFalse(P.wanted({"office_key": "kash"}))

    def test_check_due_office_hours_and_once(self):
        noon = dt.datetime(2026, 10, 29, 12)
        self.assertTrue(P.check_due({}, noon))
        self.assertFalse(P.check_due({}, dt.datetime(2026, 10, 29, 3)))
        self.assertFalse(P.check_due({"dd_ok_v4": "2026-10-29"}, noon))


    def test_check_takes_the_first_sheet_with_data(self):
        import unittest.mock as m
        found = [("DDDETAIL", "ERROR 404"), ("DDDETAILORG", "ICD.Full Name\nX\n"),
                 ("ICDddDetail", CSV)]
        with m.patch.object(P, "fetch_dd_csvs", return_value=found), \
                m.patch("automations.icd_alerts.ov_read._context") as ctx, \
                m.patch("patchright.sync_api.sync_playwright"):
            ctx.return_value.pages = [object()]
            ok, line, _ = P.check({"owner": "Jairo Ruiz"})
        self.assertTrue(ok)
        self.assertTrue(line.startswith("ICDddDetail DD OK"))

    def test_owner_cut_line_by_line_with_icd_rep_name(self):
        text = ("cl.DD Week,cl.ICD Owner Name,cl.ICD Rep Name,Total $ to ICD\n"
                "10/18/2026,Jairo Ruiz,A B (1),10\n10/18/2026,Jairo Ruiz,A B (1),5\n")
        weeks, seen = P.dd_by_rep(text, "Jairo Ruiz")
        self.assertEqual(weeks, {dt.date(2026, 10, 18): {"A B": 15.0}})

    def test_long_format_keeps_only_the_icd_total_measure(self):
        text = ("cl.DD Week,cl.ICD Owner Name,cl.ICD Rep Name,Measure Names,Measure Values\n"
                "10/18/2026,Jairo Ruiz,A B (1),Total $ to ICD,\"1,000\"\n"
                "10/18/2026,Jairo Ruiz,A B (1),Units,3\n"
                "10/18/2026,Jairo Ruiz,,Total $ to ICD,50\n")
        weeks, seen = P.dd_by_rep(text, "Jairo Ruiz")
        self.assertEqual(weeks, {dt.date(2026, 10, 18): {"A B": 1000.0, P.NO_REP: 50.0}})
        self.assertEqual(seen["measures"], ["Total $ to ICD", "Units"])
        self.assertIn("money from 'Total $ to ICD'", P.check_line(weeks, seen))

    def test_long_format_without_a_money_measure_lists_them(self):
        text = ("cl.DD Week,cl.ICD Rep Name,Measure Names,Measure Values\n"
                "10/18/2026,A B,Units,3\n")
        weeks, seen = P.dd_by_rep(text, "x")
        self.assertEqual(P.check_line(weeks, seen),
                         "DD file has no money measure (measures: Units)")

    def test_money_column_found_by_hint(self):
        text = "cl.DD Week,cl.ICD Rep Name,cl.Some $ To ICD Paid\n10/18/2026,A B,7\n"
        weeks, seen = P.dd_by_rep(text, "x")
        self.assertEqual(seen["total_col"], "cl.Some $ To ICD Paid")


APEX = ("Pay Period,10/19/2026 - 10/25/2026\n"
        "Owner\nFirst Name,Last Name,Gross Pay\nJAIRO,RUIZ,5000\nTotal,5000\n"
        "Sales Reps\nFirst Name,Last Name,Gross Pay\n"
        "DANNY,PEREZ,400\nYAMELY,FERNANDEZ,300\nNEW,GUY,50\nTotal,750\n"
        "Company Total,5750\n")


class ApexTests(unittest.TestCase):
    def test_reps_only_never_the_owner(self):
        per, pay = P.apex_pay(APEX)
        self.assertEqual(per, (dt.date(2026, 10, 19), dt.date(2026, 10, 25)))
        self.assertEqual(pay, {"Danny Perez": 400.0, "Yamely Fernandez": 300.0,
                               "New Guy": 50.0})

    def test_match_by_full_then_first_last(self):
        hit, miss, extra = P.match_reps(
            {"Danny Alexander Perez": 1, "Yamely Fernandez": 2, "Gone Rep": 3,
             P.NO_REP: 4}, ["Danny Perez", "Yamely Fernandez", "New Guy"])
        self.assertEqual(hit, ["Danny Alexander Perez", "Yamely Fernandez"])
        self.assertEqual(miss, ["Gone Rep"])
        self.assertEqual(extra, ["New Guy"])

    def test_line_carries_no_money(self):
        per, pay = P.apex_pay(APEX)
        weeks = {dt.date(2026, 10, 25): {"Danny Perez": 900.0, "Gone Rep": 10}}
        line = P.apex_line(per, pay, weeks)
        self.assertEqual(line, "Apex OK: period 10/19-10/25, 3 people paid; "
                         "DD WE 2026-10-25 reps found in Apex 1/2; "
                         "DD not in Apex: Gone Rep; "
                         "Apex not in DD: New Guy, Yamely Fernandez")
        self.assertNotIn("$", line)
        self.assertNotIn("400", line)

    def test_sun_sat_period_matches_the_next_dd_sunday(self):
        # Apex closes Sun-Sat (11/22-11/28); the DD calls that week 11/29.
        per = (dt.date(2026, 11, 22), dt.date(2026, 11, 28))
        weeks = {dt.date(2026, 11, 29): {"Danny Perez": 1.0}}
        self.assertEqual(P.dd_week_for(per, weeks), dt.date(2026, 11, 29))
        line = P.apex_line(per, {"Danny Perez": 5.0}, weeks)
        self.assertIn("DD WE 2026-11-29 reps found in Apex 1/1", line)
        self.assertNotIn("no DD week", line)

    def test_same_day_wins_and_two_days_off_is_no_match(self):
        per = (dt.date(2026, 10, 19), dt.date(2026, 10, 25))
        both = {dt.date(2026, 10, 25): {}, dt.date(2026, 10, 26): {}}
        self.assertEqual(P.dd_week_for(per, both), dt.date(2026, 10, 25))
        far = {dt.date(2026, 10, 27): {"X": 1.0}}
        self.assertIsNone(P.dd_week_for(per, far))
        self.assertIn("no DD week ending 2026-10-25",
                      P.apex_line(per, {"X": 1.0}, far))

    def test_apex_waits_for_the_dd_then_hourly(self):
        import time
        noon = dt.datetime(2026, 10, 29, 12)
        self.assertFalse(P.apex_due({}, noon))
        self.assertTrue(P.apex_due({"dd_ok_v4": "x"}, noon))
        self.assertFalse(P.apex_due({"dd_ok_v4": "x", "apex_ok_v2": "y"}, noon))
        # the old flag (set before the DD-week fix) no longer stops it
        self.assertTrue(P.apex_due({"dd_ok_v4": "x", "apex_ok_v1": "y"}, noon))
        self.assertFalse(P.apex_due({"dd_ok_v4": "x",
                                     "apex_tried_v1": time.time()}, noon))
        self.assertFalse(P.apex_due({"dd_ok_v4": "x"},
                                    dt.datetime(2026, 10, 29, 22)))

    def test_setup_still_wanted_until_the_login_is_saved(self):
        from unittest import mock
        with mock.patch.object(P, "_apex_login_saved", return_value=False):
            self.assertTrue(P.setup_still_wanted("jairo15"))
            self.assertFalse(P.setup_still_wanted("someone_else"))
        with mock.patch.object(P, "_apex_login_saved", return_value=True):
            self.assertFalse(P.setup_still_wanted("jairo15"))

    def test_apex_window_is_offered(self):
        from automations.icd_alerts import autoprompt as AU
        self.assertEqual(AU.SYSTEMS["apex"]["module"],
                         "automations.icd_alerts.apex_signin")

    def test_stopped_sign_in_never_reopens_the_owner_window(self):
        """Eve 2026-11-23: the owner gave his login once; Lucy failing is
        ours to fix -- tell Eve + Megan, never ask him again."""
        import inspect
        src = inspect.getsource(P)
        block = src.split("if L.stopped():", 1)[1].split("else:", 1)[0]
        self.assertNotIn("offer(", block)
        self.assertIn("_tell_approvers_stopped", block)

    def test_stopped_note_goes_to_the_approver_stage(self):
        from unittest import mock
        from automations.icd_alerts import apex_2fa_setup as S
        from automations.icd_alerts import relay as R

        class L:
            MAX_FAILS = 2

            @staticmethod
            def _state():
                return {"last": "2026-11-24T09:01 failed at after password"}

        with mock.patch.object(R, "report_fault") as rf:
            P._tell_approvers_stopped(
                {"office_key": "jairo15", "owner": "Jairo Ruiz"}, L)
        stage, text = rf.call_args[0][:2]
        self.assertEqual(stage, S.SETUP_STAGE)
        self.assertIn("failed at after password", text)
        self.assertIn("NOT asked again", text)


class ApexCheckNeverHoldsTheTick(unittest.TestCase):
    """Jairo 2026-12-01 13:18 CT: the hourly Apex check hung inside the tick
    and the whole Mac went quiet. It now runs on its own, with a limit."""

    def test_due_apex_check_is_started_not_run(self):
        from unittest import mock
        from automations.icd_alerts import pnl
        saved = {}
        with mock.patch.object(pnl, "wanted", return_value=True),              mock.patch.object(pnl.C, "active_enrollments",
                               return_value=[{"office_key": "jairo15"}]),              mock.patch.object(pnl, "_load", return_value={}),              mock.patch.object(pnl, "_save", side_effect=saved.update),              mock.patch.object(pnl, "check_due", return_value=False),              mock.patch.object(pnl, "apex_due", return_value=True),              mock.patch.object(pnl, "start_apex_check") as start,              mock.patch.object(pnl, "run_apex_check") as inline,              mock.patch.dict(pnl.os.environ, {}, clear=False):
            pnl.os.environ.pop("LUCY_NO_PNL", None)
            self.assertTrue(pnl.maybe_run(log=lambda *a: None))
        start.assert_called_once()
        inline.assert_not_called()
        self.assertIn("apex_tried_v1", saved)   # no second start next tick

    def test_watchdog_fires_when_stuck(self):
        import threading
        from unittest import mock
        from automations.icd_alerts import pnl
        fired = threading.Event()
        release = threading.Event()

        def hang(log=print):
            release.wait(5)
            return 0
        with mock.patch.object(pnl, "run_apex_check", side_effect=hang):
            def stuck():
                fired.set()
                release.set()
            pnl.run_apex_check_limited(log=lambda *a: None, max_s=0.2,
                                       stuck=stuck)
        self.assertTrue(fired.is_set())

    def test_watchdog_quiet_when_quick(self):
        from unittest import mock
        from automations.icd_alerts import pnl
        called = []
        with mock.patch.object(pnl, "run_apex_check", return_value=1):
            self.assertEqual(pnl.run_apex_check_limited(
                log=lambda *a: None, max_s=5,
                stuck=lambda: called.append(1)), 1)
        self.assertEqual(called, [])

    def _told(self, **how):
        """What reaches us when run_apex_check ends this way."""
        from unittest import mock
        from automations.icd_alerts import pnl
        from automations.icd_alerts import relay as R
        rec = {"office_key": "jairo15", "owner": "Jairo Ruiz"}
        with mock.patch.object(pnl.C, "active_enrollments", return_value=[rec]), \
                mock.patch.object(pnl, "_load", return_value={"pnl_test_v1": "x"}), \
                mock.patch.object(pnl, "_save"), \
                mock.patch.object(pnl, "read_apex", **how), \
                mock.patch.object(R, "report_fault") as rf:
            try:
                pnl.run_apex_check_limited(log=lambda *a: None, max_s=5)
            except (Exception, SystemExit):
                pass
        return [c[0][1] for c in rf.call_args_list]

    def test_busy_is_said(self):
        self.assertIn("busy (sign-in window open)", self._told(
            return_value=("busy (sign-in window open)", None))[0])

    def test_a_crash_is_said_even_a_systemexit(self):
        told = self._told(side_effect=SystemExit("APEX SESSION EXPIRED"))
        self.assertEqual(len(told), 1)
        self.assertIn("crashed: SystemExit: APEX SESSION EXPIRED", told[0])

    def test_stuck_says_it_and_exits(self):
        from unittest import mock
        from automations.icd_alerts import pnl
        from automations.icd_alerts import relay as R
        exits = []
        with mock.patch.object(pnl, "_close_apex_chrome", return_value=2),              mock.patch.object(pnl, "wanted", return_value=True),              mock.patch.object(pnl.C, "active_enrollments",
                               return_value=[{"office_key": "jairo15"}]),              mock.patch.object(pnl, "_owner_name", return_value="Jairo Ruiz"),              mock.patch.object(R, "report_fault") as rf:
            pnl._stuck(log=lambda *a: None, exit=exits.append)
        self.assertEqual(exits, [3])
        self.assertIn("stuck", rf.call_args[0][1])


if __name__ == "__main__":
    unittest.main()


class NamesApexDoesNotKnow(unittest.TestCase):
    def test_hints_without_money(self):
        dd = {"Ana Choy Lozano": 1234.0, "Ahmed Shakh": 55.0, "Bret Yu": 0.0,
              "Jane Doe": 10.0, P.NO_REP: 5.0}
        apex = {"Sales Reps": {"Ana Choy": 987.0, "Ahmed Shaikh": 1.0,
                               "Jane Doe": 2.0},
                "Contractors": {}, "Office Admins": {"Ana Perez": 3.0},
                "Owner": {}}
        said, who = P.names_report(dd, apex)
        self.assertEqual(said, "3 DD reps not in Apex by name")
        self.assertIn("Ana Choy Lozano -> Ana Choy / Ana Perez [Office Admins]", who)
        self.assertIn("Ahmed Shakh -> Ahmed Shaikh", who)
        self.assertIn("Bret Yu (nothing in DD, not on the sheet) -> nobody similar", who)
        self.assertNotIn("Jane", who)
        for money in ("1234", "987", "55"):
            self.assertNotIn(money, said + who)

    def test_owed_once_and_only_where_asked(self):
        from unittest import mock
        with mock.patch.object(P.C, "active_enrollments",
                               return_value=[{"office_key": "colten"}]):
            noon = dt.datetime(2026, 12, 31, 12)
            done = {"dd_ok_v4": "x", "apex_ok_v2": "y"}
            self.assertTrue(P.apex_due(done, noon))
            self.assertFalse(P.apex_due(dict(done, names_v1="z"), noon))
        with mock.patch.object(P.C, "active_enrollments",
                               return_value=[{"office_key": "jairo15"}]):
            self.assertFalse(P.names_owed({}))


class ChangePasswordPageIsNotASignIn(unittest.TestCase):
    """Colten 2026-12-31: signed in, on Apex's change-password page, read as
    'session expired' every hour."""

    def _page(self, url, **counts):
        from unittest import mock
        page = mock.Mock(url=url)
        page.locator.side_effect = lambda sel: mock.Mock(
            count=lambda: counts.get("link" if "payrolls" in sel else "pw", 0))
        page.inner_text.return_value = ""
        return page

    def test_with_the_payroll_link_he_is_signed_in(self):
        from automations.carlos_payroll_pull import run as AP
        u = "https://apex.herbjoyent.com/Identity/Account/Manage/ChangePassword"
        self.assertFalse(AP.logged_out(self._page(u, pw=3, link=1)))
        self.assertTrue(AP.logged_out(self._page(u, pw=3, link=0)))

    def test_the_real_login_still_reads_as_signed_out(self):
        from automations.carlos_payroll_pull import run as AP
        u = "https://apex.herbjoyent.com/Identity/Account/Login"
        self.assertTrue(AP.logged_out(self._page(u, pw=1, link=0)))


class PnlTest(unittest.TestCase):
    """The one test against the hand-made PNL (Eve 2026-12-03)."""

    def test_sealed_text_opens_with_a_real_oaep(self):
        try:
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric import padding, rsa
        except ImportError:
            self.skipTest("cryptography not installed here")
        import base64
        import json
        import zlib
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        n = key.public_key().public_numbers().n
        body = {"week": "2025-06-15", "people": [["Sales Reps", "Ana Sanz",
                                                  {"Gross Pay": 1955.0}]] * 40}
        text = P.seal(body, n, 65537)
        self.assertTrue(text.startswith(P.BACKTEST_SEAL))
        blob = base64.b64decode(text[len(P.BACKTEST_SEAL):])
        pad = padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                           algorithm=hashes.SHA256(), label=None)
        raw = b"".join(key.decrypt(blob[i:i + 256], pad)
                       for i in range(0, len(blob), 256))
        self.assertEqual(json.loads(zlib.decompress(raw)), body)

    def test_sixty_people_fit_one_row(self):
        import random
        people = [["Sales Reps", "Person%02d Lastname%02d" % (i, i),
                   {f: round(random.uniform(0, 5000), 2)
                    for f in P.BACKTEST_FIELDS}] for i in range(60)]
        text = P.seal({"week": "2025-06-15", "period": ["2025-06-09",
                                                        "2025-06-15"],
                       "people": people, "all_count": 391})
        self.assertLess(len(text), P.SEALED_MAX)

    def test_name_with_middle_words_meets_the_hand_sheet(self):
        import hashlib
        from unittest import mock
        hashes_ = frozenset(hashlib.sha256((P.BACKTEST_SALT + k).encode())
                            .hexdigest()[:16] for k in ("paulino andreu",))
        with mock.patch.object(P, "BACKTEST_NAMES", hashes_):
            self.assertTrue(P.on_hand_sheet("Paulino Andres Andreu Maza"))
            self.assertTrue(P.on_hand_sheet("PAULINO ANDREU"))
            self.assertFalse(P.on_hand_sheet("Paulino Gomez"))
            self.assertFalse(P.on_hand_sheet("Somebody Else"))

    def test_weeks_find_their_apex_period(self):
        d = dt.date
        periods = [(0, d(2026, 11, 22), d(2026, 11, 28)),
                   (5, d(2025, 6, 9), d(2025, 6, 15)),     # Mon-Sun
                   (6, d(2025, 6, 1), d(2025, 6, 7))]      # Sun-Sat
        got = P.backtest_targets(periods, (d(2025, 6, 15), d(2025, 6, 8),
                                           d(2025, 5, 25)))
        self.assertEqual([(g[0], g[3]) for g in got],
                         [(5, d(2025, 6, 15)), (6, d(2025, 6, 8))])

    def test_apex_people_keeps_every_section(self):
        text = ("Pay Period,06/09/2025 - 06/15/2025\n"
                "Owner\nFirst Name,Last Name,Gross Pay,Net Pay\nJAIRO,RUIZ,1000,800\nTotal,1000\n"
                "Office Admins\nFirst Name,Last Name,Gross Pay,Net Pay\nANALAY,MARTINEZ,940,700\nTotal,940\n"
                "Sales Reps\nFirst Name,Last Name,Gross Pay,Net Pay\nANA,SANZ,\"1,955.00\",1500\nTotal,1955\n")
        per, people = P.apex_people(text)
        self.assertEqual(per, (dt.date(2025, 6, 9), dt.date(2025, 6, 15)))
        self.assertEqual([p[:2] for p in people],
                         [["Owner", "Jairo Ruiz"], ["Office Admins", "Analay Martinez"],
                          ["Sales Reps", "Ana Sanz"]])
        self.assertEqual(people[2][2], {"Gross Pay": 1955.0, "Net Pay": 1500.0})

    def test_apex_check_runs_again_once_for_the_test(self):
        from unittest import mock
        noon = dt.datetime(2026, 12, 3, 12)
        done = {"dd_ok_v4": "x", "apex_ok_v2": "y"}
        jairo = [{"office_key": "jairo15"}]
        with mock.patch.object(P.C, "active_enrollments", return_value=jairo):
            self.assertTrue(P.apex_due(dict(done), noon))
            self.assertFalse(P.apex_due(dict(done, pnl_test_v1="z"), noon))
        with mock.patch.object(P.C, "active_enrollments",
                               return_value=[{"office_key": "colten"}]):
            self.assertFalse(P.apex_due(dict(done, names_v1="z"), noon))
