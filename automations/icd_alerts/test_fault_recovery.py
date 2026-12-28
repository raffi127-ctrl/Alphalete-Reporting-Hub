"""A fault thread gets its ✅ from the code when the office reads clean again
(Colten 2026-09-24: marked by hand until now)."""
import datetime as dt
import json
import pathlib
import tempfile
import unittest
from unittest import mock

from automations.icd_alerts import post as P, offices as O

DAY = dt.date(2026, 9, 24)
NOW = dt.datetime(2026, 9, 24, 9, 40)


class RecoveredStagesTest(unittest.TestCase):
    def test_a_clean_read_after_the_fault_recovers_it(self):
        v = P.recovered_stages([{"stage": "sweep", "last": "9/24/2026 9:10:54"}],
                               {"relay": dt.datetime(2026, 9, 24, 9, 29), "knocks": None}, now=NOW)
        self.assertEqual(v, {"sweep": True})

    def test_a_read_before_the_fault_does_not(self):
        v = P.recovered_stages([{"stage": "sweep", "last": "9/24/2026 9:10:54"}],
                               {"relay": dt.datetime(2026, 9, 24, 9, 5), "knocks": None}, now=NOW)
        self.assertEqual(v, {"sweep": False})

    def test_too_soon_after_the_last_occurrence_waits(self):
        v = P.recovered_stages([{"stage": "sweep", "last": "9/24/2026 9:38:00"}],
                               {"relay": dt.datetime(2026, 9, 24, 9, 39), "knocks": None}, now=NOW)
        self.assertEqual(v, {"sweep": False})

    def test_a_sales_half_fault_is_answered_by_the_next_clean_read(self):
        # Emiliano 2026-12-17: "the sales half of the SaraPlus read failed" at
        # 2:09 had no proof at all, so its line could never get a check.
        f = [{"stage": "sales", "last": "9/24/2026 9:10:54"}]
        self.assertEqual(P.recovered_stages(f, {"relay": dt.datetime(2026, 9, 24, 9, 29),
                                                "knocks": None}, now=NOW), {"sales": True})
        self.assertEqual(P.recovered_stages(f, {"relay": dt.datetime(2026, 9, 24, 9, 5),
                                                "knocks": None}, now=NOW), {"sales": False})

    def test_a_setup_fault_is_answered_by_the_first_clean_sweep(self):
        # Drew 2026-09-28: "SaraPlus did not verify during setup" at 14:47,
        # records relayed at 14:59 -- the thread must close itself.
        v = P.recovered_stages([{"stage": "install", "last": "9/24/2026 9:10:54"}],
                               {"relay": dt.datetime(2026, 9, 24, 9, 29), "knocks": None}, now=NOW)
        self.assertEqual(v, {"install": True})

    def test_knocks_faults_need_the_knocks_relay(self):
        v = P.recovered_stages([{"stage": "knocks-slow", "last": "9/24/2026 9:10:54"}],
                               {"relay": dt.datetime(2026, 9, 24, 9, 29), "knocks": None}, now=NOW)
        self.assertEqual(v, {"knocks-slow": False})
        v = P.recovered_stages([{"stage": "knocks-slow", "last": "9/24/2026 9:10:54"}],
                               {"relay": None, "knocks": dt.datetime(2026, 9, 24, 9, 29)}, now=NOW)
        self.assertEqual(v, {"knocks-slow": True})


    def test_a_resume_push_fault_needs_a_clean_push_run(self):
        # Steve 2026-12-10: no proof existed for this stage, so it never closed.
        f = [{"stage": "resume_push", "last": "9/24/2026 9:10:54"}]
        v = P.recovered_stages(f, {"relay": dt.datetime(2026, 9, 24, 9, 29),
                                   "knocks": None, "push": None}, now=NOW)
        self.assertEqual(v, {"resume_push": False})
        v = P.recovered_stages(f, {"relay": None, "knocks": None,
                                   "push": dt.datetime(2026, 9, 24, 9, 29)}, now=NOW)
        self.assertEqual(v, {"resume_push": True})


    def test_a_not_running_report_is_answered_by_either_kind_of_records(self):
        # 2026-12-28: eight offices' "keepalive" lines had no proof at all.
        f = [{"stage": "keepalive", "last": "9/24/2026 9:10:54"}]
        good = dt.datetime(2026, 9, 24, 9, 29)
        self.assertEqual(P.recovered_stages(f, {"any": good}, now=NOW),
                         {"keepalive": True})
        self.assertEqual(P.recovered_stages(f, {"any": None}, now=NOW),
                         {"keepalive": False})

    def test_a_stuck_run_is_answered_by_either_kind_of_records(self):
        # Ryan 2026-12-10: a 3:09 hard stop held his line open all day.
        f = [{"stage": "run-timeout", "last": "9/24/2026 9:10:54"}]
        at = dt.datetime(2026, 9, 24, 9, 29)
        self.assertEqual(P.recovered_stages(f, {"relay": None, "knocks": None,
                                                "push": None, "any": None}, now=NOW),
                         {"run-timeout": False})
        self.assertEqual(P.recovered_stages(f, {"relay": None, "knocks": at,
                                                "push": None, "any": at}, now=NOW),
                         {"run-timeout": True})


class CloseRecoveredFaultsTest(unittest.TestCase):
    HEAD_F = ["Office", "Day", "Stage", "Summary", "Detail", "Count", "First At", "Last At",
              "Local Time", "Agent", "Platform", "Last Posted At"]

    def _book(self, fault_last="9/24/2026 9:10:54", relay_at="9/24/2026 9:29:06", posted="x"):
        faults = [self.HEAD_F, ["colten", "2026-09-24", "sweep", "TimeoutError", "", "2",
                                "9/24/2026 9:10:34", fault_last, "", "icd_alerts/5", "Darwin", posted]]
        relay = [["Office", "Day", "Records JSON", "Received At"], ["colten", "2026-09-24", "{}", relay_at]]
        knocks = [["Office", "Day", "a", "b", "c", "Received At"], ["colten", "2026-09-24", "", "", "", relay_at]]
        tabs = {P.FAULTS_TAB: faults, P.RELAY_TAB: relay, P.KNOCKS_TAB: knocks}
        book = mock.MagicMock()
        def ws(name):
            t = mock.MagicMock(); t.get_all_values.return_value = tabs[name]; return t
        book.worksheet.side_effect = ws
        return book

    def _run(self, book, threads, send=True):
        tmp = pathlib.Path(tempfile.mkdtemp()) / "threads.json"
        tmp.write_text(json.dumps(threads))
        posts, reacts = [], []
        client = mock.MagicMock(); client.reactions_add.side_effect = lambda **k: reacts.append(k)
        office = O.AlertOffice(key="colten", owner="Colten Wright", label="Colten's Local Office",
                               channels=(), timezone="America/New_York")
        with mock.patch.object(P, "FAULT_THREADS_PATH", tmp), \
             mock.patch.object(P, "_slack", lambda ch, text, thread_ts=None: posts.append((text, thread_ts)) or "t2"), \
             mock.patch("automations.shared.slack_metrics_post._client", return_value=client), \
             mock.patch.object(P.O, "get", lambda k: office):
            closed = P.close_recovered_faults(DAY, send=send, book=book, log=lambda *a, **k: None, now=NOW)
        return closed, posts, reacts, json.loads(tmp.read_text())

    def test_a_recovered_office_gets_a_tick_and_a_thread_reply(self):
        closed, posts, reacts, threads = self._run(self._book(), {"2026-09-24|colten": "1790259090.377869"})
        self.assertEqual(closed, ["colten"])
        self.assertEqual(reacts[0]["timestamp"], "1790259090.377869")
        self.assertEqual(reacts[0]["name"], "white_check_mark")
        self.assertEqual(posts[0][1], "1790259090.377869")
        self.assertIn("reading fine again", posts[0][0])
        self.assertIn("9:29", posts[0][0])
        self.assertIn("2026-09-24|colten|recovered", threads)

    def test_only_once(self):
        closed, posts, _r, _t = self._run(self._book(), {"2026-09-24|colten": "ts", "2026-09-24|colten|recovered": "done"})
        self.assertEqual(closed, [])
        self.assertEqual(posts, [])

    def test_still_failing_stays_red(self):
        closed, posts, _r, _t = self._run(self._book(fault_last="9/24/2026 9:38:00", relay_at="9/24/2026 9:20:00"),
                                          {"2026-09-24|colten": "ts"})
        self.assertEqual(closed, [])
        self.assertEqual(posts, [])

    def test_a_line_in_the_shared_thread_gets_its_tick_and_one_line_reply(self):
        closed, posts, reacts, threads = self._run(self._book(), {
            "2026-09-24|_calm|parent": "PARENT",
            "2026-09-24|colten|calm": "LINE"})
        self.assertEqual(closed, ["colten"])
        self.assertEqual([r["timestamp"] for r in reacts], ["LINE", "PARENT"],
                         "the office's line, then the parent once all are back")
        self.assertEqual(posts[0][1], "PARENT", "the reply stays in the thread")
        self.assertIn("is back", posts[0][0])
        self.assertIn("2026-09-24|colten|calm|recovered", threads)
        self.assertIn("2026-09-24|_calm|parent|done", threads)

    def test_the_parent_waits_for_every_office(self):
        _c, _p, reacts, threads = self._run(self._book(), {
            "2026-09-24|_calm|parent": "PARENT",
            "2026-09-24|colten|calm": "LINE",
            "2026-09-24|drew|calm": "LINE2"})
        self.assertNotIn("PARENT", [r["timestamp"] for r in reacts])
        self.assertNotIn("2026-09-24|_calm|parent|done", threads)

    def _with_probe(self, stage="probe-push-health"):
        book = self._book()
        faults = book.worksheet(P.FAULTS_TAB).get_all_values()
        faults.append(["colten", "2026-09-24", stage, "push health", "", "9",
                       "9/24/2026 5:00:00", "9/24/2026 9:35:00", "", "icd_alerts/5", "Darwin", "x"])
        tabs = {n: book.worksheet(n).get_all_values() for n in (P.FAULTS_TAB, P.RELAY_TAB, P.KNOCKS_TAB)}
        tabs[P.FAULTS_TAB] = faults
        def ws(name):
            t = mock.MagicMock(); t.get_all_values.return_value = tabs[name]; return t
        book.worksheet.side_effect = ws
        return book

    def test_a_probe_filed_that_day_does_not_hold_the_tick(self):
        # 12/4: every office with a probe row that day kept its hiccup line
        # unticked for good -- probes are stamped 'posted' but have no proof.
        for stage in ("probe-push-health", "probe-sara-trust", "apex-setup"):
            closed, _p, reacts, _t = self._run(self._with_probe(stage), {
                "2026-09-24|_calm|parent": "PARENT", "2026-09-24|colten|calm": "LINE"})
            self.assertEqual(closed, ["colten"], stage)
            self.assertEqual(reacts[0]["timestamp"], "LINE", stage)

    def test_a_real_fault_with_no_proof_still_holds_it(self):
        closed, _p, _r, _t = self._run(self._with_probe("resume_push"), {"2026-09-24|colten": "ts"})
        self.assertEqual(closed, [])

    def test_yesterday_is_looked_at_mornings_every_few_minutes(self):
        self.assertTrue(P.recheck_yesterday(dt.datetime(2026, 12, 5, 2, 10)))
        self.assertTrue(P.recheck_yesterday(dt.datetime(2026, 12, 5, 11, 50)))
        self.assertFalse(P.recheck_yesterday(dt.datetime(2026, 12, 5, 2, 11)))
        self.assertFalse(P.recheck_yesterday(dt.datetime(2026, 12, 5, 12, 0)))

    def test_an_evening_line_closes_off_the_overnight_reread(self):
        # 12/4 19:35 OwnerVille hiccup; the office's knocks for 12/4 were
        # re-read at 02:02 on 12/5. Checked the next morning, it closes, and
        # the reply goes into YESTERDAY's thread.
        book = self._book(fault_last="9/24/2026 19:35:00", relay_at="9/25/2026 2:02:00")
        tmp = pathlib.Path(tempfile.mkdtemp()) / "threads.json"
        tmp.write_text(json.dumps({"2026-09-24|_calm|parent": "PARENT",
                                   "2026-09-24|colten|calm": "LINE"}))
        posts = []
        client = mock.MagicMock()
        office = O.AlertOffice(key="colten", owner="Colten Wright", label="Colten's Local Office",
                               channels=(), timezone="America/New_York")
        with mock.patch.object(P, "FAULT_THREADS_PATH", tmp), \
             mock.patch.object(P, "_slack", lambda ch, text, thread_ts=None: posts.append(thread_ts) or "t2"), \
             mock.patch("automations.shared.slack_metrics_post._client", return_value=client), \
             mock.patch.object(P.O, "get", lambda k: office):
            closed = P.close_recovered_faults(DAY, send=True, book=book, log=lambda *a, **k: None,
                                              now=dt.datetime(2026, 9, 25, 2, 10))
        self.assertEqual(closed, ["colten"])
        self.assertEqual(posts[0], "PARENT")

    def test_dry_run_sends_nothing(self):
        closed, posts, reacts, threads = self._run(self._book(), {"2026-09-24|colten": "ts"}, send=False)
        self.assertEqual(posts, [])
        self.assertEqual(reacts, [])
        self.assertNotIn("2026-09-24|colten|recovered", threads)



class APnlLineClosesWhenThePnlWorks(unittest.TestCase):
    """Jairo 2026-12-10: "PNL Google Allow: not given" at 14:07, the Allow
    SAVED at 15:05 -- and the SAVED row itself posted as "a hiccup
    pnl-google". No PNL stage had a proof, so his line could never close."""
    HEAD_F = CloseRecoveredFaultsTest.HEAD_F
    _run = CloseRecoveredFaultsTest._run

    def _row(self, stage, summary, last, posted="x"):
        return ["colten", "2026-09-24", stage, summary, "", "1", last, last, "",
                "icd_alerts/5", "Darwin", posted]

    def _book(self, *rows):
        faults = [self.HEAD_F] + list(rows)
        empty = [["Office", "Day", "a", "b", "c", "Received At"]]
        tabs = {P.FAULTS_TAB: faults, P.RELAY_TAB: empty, P.KNOCKS_TAB: empty}
        book = mock.MagicMock()

        def ws(name):
            t = mock.MagicMock()
            t.get_all_values.return_value = tabs[name]
            return t
        book.worksheet.side_effect = ws
        return book

    NOT_GIVEN = ("pnl-google", "PNL Google Allow: not given", "9/24/2026 9:00:00")
    SAVED = ("pnl-google", "PNL Google Allow: SAVED", "9/24/2026 9:10:00")
    NOT_WRITTEN = ("pnl-week", "Jairo Ruiz: PNL not written: no Google Allow yet "
                   "(Allow window opened)", "9/24/2026 9:05:00")
    WRITTEN = ("pnl-week", "Jairo Ruiz: WE 2026-09-20, 31 reps; written "
               "https://docs.google.com/spreadsheets/d/x", "9/24/2026 9:20:00", "")

    def test_what_counts_as_the_pnl_working(self):
        self.assertTrue(P.pnl_good(*self.SAVED[:2]))
        self.assertTrue(P.pnl_good(*self.WRITTEN[:2]))
        self.assertFalse(P.pnl_good(*self.NOT_GIVEN[:2]))
        self.assertFalse(P.pnl_good(*self.NOT_WRITTEN[:2]))
        self.assertFalse(P.pnl_good("pnl-week", "Jairo Ruiz: PNL not written: "
                                    "Google Allow lost (403) -- will ask again"))
        self.assertFalse(P.pnl_good("sweep", "SAVED"))

    def test_a_saved_allow_closes_a_not_given_one(self):
        closed, *_ = self._run(self._book(self._row(*self.NOT_GIVEN),
                                          self._row(*self.SAVED)),
                               {"2026-09-24|colten": "1.1"})
        self.assertEqual(closed, ["colten"])

    def test_a_saved_allow_alone_does_not_answer_an_unwritten_week(self):
        closed, *_ = self._run(self._book(self._row(*self.NOT_GIVEN),
                                          self._row(*self.SAVED),
                                          self._row(*self.NOT_WRITTEN)),
                               {"2026-09-24|colten": "1.1"})
        self.assertEqual(closed, [])

    def test_a_written_week_closes_the_whole_line(self):
        closed, _p, reacts, _t = self._run(
            self._book(self._row(*self.NOT_GIVEN), self._row(*self.SAVED),
                       self._row(*self.NOT_WRITTEN), self._row(*self.WRITTEN)),
            {"2026-09-24|colten": "1.1"})
        self.assertEqual(closed, ["colten"])
        self.assertEqual(len(reacts), 1)

    def test_a_week_that_failed_again_after_does_not(self):
        again = ("pnl-week", "Jairo Ruiz: PNL not written: TimeoutError: x",
                 "9/24/2026 9:25:00")
        closed, *_ = self._run(self._book(self._row(*self.NOT_WRITTEN),
                                          self._row(*self.WRITTEN),
                                          self._row(*again)),
                               {"2026-09-24|colten": "1.1"})
        self.assertEqual(closed, [])


class APnlSuccessIsNotPosted(unittest.TestCase):
    def _run(self, summary):
        f = {"office": "jairo15", "stage": "pnl-google", "summary": summary,
             "count": "1", "first": "15:05", "detail": "", "platform": "Darwin",
             "rownum": 7}
        tab = mock.Mock()
        book = mock.Mock(**{"worksheet.return_value": tab})
        with mock.patch.object(P, "open_faults", return_value=[f]), \
             mock.patch.object(P, "_fault_said", return_value=False), \
             mock.patch.object(P, "_fault_threads", return_value={}), \
             mock.patch.object(P, "_save_fault_threads", create=True), \
             mock.patch.object(P, "_slack", return_value="1.1") as posted, \
             mock.patch.object(P, "ask_office_to_sign_in"), \
             mock.patch.object(P, "dm_office_people"):
            P.notify_faults(dt.date(2026, 12, 10), send=True, book=book,
                            log=lambda *_: None)
        return posted, tab

    def test_a_saved_allow_is_filed_not_posted(self):
        posted, tab = self._run("PNL Google Allow: SAVED")
        posted.assert_not_called()
        tab.update_cell.assert_called_once()


if __name__ == "__main__":
    unittest.main()


class AFailedApprovalReadHoldsTheTick(unittest.TestCase):
    """2026-09-28 20:36: a Sheets read failure was swallowed into "nobody is
    approved" and three offices' credit checks went to Megan's DM."""

    class _Missing:
        def worksheet(self, name):
            e = type("WorksheetNotFound", (Exception,), {})()
            raise e

    class _Down:
        def worksheet(self, name):
            raise ConnectionError("429 quota")

    def test_a_missing_tab_is_nothing_approved(self):
        self.assertEqual(P.approved_channels(self._Missing()), {})

    def test_any_other_failure_raises(self):
        with self.assertRaises(RuntimeError):
            P.approved_channels(self._Down())


class AResumePushHiccupClosesOnACleanRun(unittest.TestCase):
    """Steve 2026-12-10: "resume push crashed: TargetClosedError" at 9:46 sat
    in the hiccups thread with no ✅ -- a resume_push fault had no proof."""

    HEAD_F = CloseRecoveredFaultsTest.HEAD_F
    _run = CloseRecoveredFaultsTest._run

    def _book(self, result="ok", stats_last="9/24/2026 9:29:06"):
        faults = [self.HEAD_F,
                  ["colten", "2026-09-24", "resume_push",
                   "resume push crashed: TargetClosedError", "", "1",
                   "9/24/2026 9:10:54", "9/24/2026 9:10:54", "", "icd_alerts/5",
                   "Darwin", "x"],
                  ["colten", "2026-09-24", P.PUSH_STATS_STAGE, "push stats",
                   json.dumps({"result": result, "sent_run": 3}), "4",
                   "9/24/2026 8:00:00", stats_last, "", "icd_alerts/5", "Darwin", ""]]
        empty = [["Office", "Day", "a", "b", "c", "Received At"]]
        tabs = {P.FAULTS_TAB: faults, P.RELAY_TAB: empty, P.KNOCKS_TAB: empty}
        book = mock.MagicMock()

        def ws(name):
            t = mock.MagicMock()
            t.get_all_values.return_value = tabs[name]
            return t
        book.worksheet.side_effect = ws
        return book

    def test_a_clean_push_after_the_crash_ticks_it(self):
        closed, _p, reacts, _t = self._run(self._book(), {"2026-09-24|colten": "1.1"})
        self.assertEqual(closed, ["colten"])
        self.assertEqual(len(reacts), 1)

    def test_a_push_that_crashed_again_does_not(self):
        closed, _p, reacts, _t = self._run(self._book(result="crash"),
                                           {"2026-09-24|colten": "1.1"})
        self.assertEqual(closed, [])
        self.assertEqual(reacts, [])

    def test_a_push_before_the_crash_does_not(self):
        closed, *_ = self._run(self._book(stats_last="9/24/2026 9:05:00"),
                               {"2026-09-24|colten": "1.1"})
        self.assertEqual(closed, [])


class AStuckRunClosesOnLaterRecords(unittest.TestCase):
    """Ryan 2026-12-10: "a read got stuck and was restarted" (run-timeout,
    3:09) never closed, so his whole line sat open while knocks came in."""
    HEAD_F = CloseRecoveredFaultsTest.HEAD_F
    _run = CloseRecoveredFaultsTest._run

    def _book(self, knocks_at="9/24/2026 9:29:06", relay_at=None):
        faults = [self.HEAD_F,
                  ["colten", "2026-09-24", "run-timeout", "SweepTimeout", "", "1",
                   "9/24/2026 9:10:54", "9/24/2026 9:10:54", "", "icd_alerts/5",
                   "Darwin", "x"]]
        relay = [["Office", "Day", "Records JSON", "Received At"]]
        if relay_at:
            relay.append(["colten", "2026-09-24", "{}", relay_at])
        knocks = [["Office", "Day", "a", "b", "c", "Received At"]]
        if knocks_at:
            knocks.append(["colten", "2026-09-24", "", "", "", knocks_at])
        tabs = {P.FAULTS_TAB: faults, P.RELAY_TAB: relay, P.KNOCKS_TAB: knocks}
        book = mock.MagicMock()

        def ws(name):
            t = mock.MagicMock()
            t.get_all_values.return_value = tabs[name]
            return t
        book.worksheet.side_effect = ws
        return book

    def test_knocks_after_the_stop_tick_it(self):
        closed, *_ = self._run(self._book(), {"2026-09-24|colten": "1.1"})
        self.assertEqual(closed, ["colten"])

    def test_credit_checks_after_the_stop_tick_it(self):
        closed, *_ = self._run(self._book(knocks_at=None, relay_at="9/24/2026 9:29:06"),
                               {"2026-09-24|colten": "1.1"})
        self.assertEqual(closed, ["colten"])

    def test_nothing_since_the_stop_holds_it(self):
        closed, *_ = self._run(self._book(knocks_at="9/24/2026 9:05:00"),
                               {"2026-09-24|colten": "1.1"})
        self.assertEqual(closed, [])
