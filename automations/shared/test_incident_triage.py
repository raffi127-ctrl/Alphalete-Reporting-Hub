"""Triage is a SORTING decision, so the tests are about which bucket, not about
Slack. Every case here is a real shape seen in #claudecorrections-and-requests.

The bias under test: NEEDS_YOU is the expensive verdict (it sends a person to
open a thread), so it must never win while the orchestrator still has retry
budget and the failure looks transient.
"""
import datetime as dt
import pathlib
import unittest
from unittest import mock

from automations.shared import incident_triage as tri

DAY = dt.date(2026, 8, 26)


def _classify(key="failure-x", tail="", opened=DAY.isoformat(), repeats=0,
              hour=6, needs_human=False):
    # `x` stands in for a report something DOES re-run — the bucket tests are
    # about the tail and the clock, not whether a rerun path exists.
    with mock.patch.object(tri, "_log_tail", return_value=tail.lower()), \
         mock.patch.object(tri, "_UNSCHEDULED_RERUNS",
                           tri._UNSCHEDULED_RERUNS | {"x"}):
        return tri.classify(key, day=DAY, opened=opened, repeats=repeats,
                            now_hour=hour, needs_human=needs_human)


class Buckets(unittest.TestCase):

    def test_deleted_tableau_view_is_yours_even_at_4am(self):
        """The signature outranks the clock: no number of retries brings a
        deleted view back, so it must not sit in :pending: until noon."""
        v = _classify(tail="Traceback\n  view not found: OPT AUTOMATIONPULL")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("Tableau view", v.reason)

    def test_skool_email_missing_tab_names_the_tab(self):
        """2026-10-12: the refusal was in the log and triage said it wasn't."""
        tail = ("Refusing to send: the newest tab is 'D2D OBCL 10.5' (dated "
                "2026-10-05), but today is 2026-10-12.\n"
                "  That means this week's lineup hasn't been built yet.")
        v = _classify(tail=tail)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("D2D OBCL tab", tri.line_for(v))
        self.assertNotIn("reason isn't in the log", tri.line_for(v))

    def test_expired_login_early_is_lucys(self):
        v = _classify(tail="appstream session expired — no live token")
        self.assertEqual(v.bucket, tri.LUCY)

    def test_same_expired_login_after_noon_is_yours(self):
        """Past the backstop the loop has stopped retrying, so 'pending' would
        be a lie — nothing is going to pick it up again."""
        v = _classify(tail="appstream session expired", hour=13)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("noon", v.reason)

    def test_source_not_posted_is_waiting(self):
        v = _classify(tail="waiting on source: no board posted today")
        self.assertEqual(v.bucket, tri.WAITING)

    def test_open_since_yesterday_is_yours(self):
        """A full morning of automatic retries already lost. Whatever the log
        says, day two is a person's."""
        v = _classify(tail="timed out", opened="2026-08-25")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("yesterday", v.reason)

    def test_retry_budget_spent_is_yours(self):
        v = _classify(tail="connection reset", repeats=3)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("3 times", v.reason)

    def test_two_repeats_is_still_lucys(self):
        """MAX_RUN_RETRIES is 3 — at two it has budget left."""
        v = _classify(tail="connection reset", repeats=2)
        self.assertEqual(v.bucket, tri.LUCY)

    def test_unreadable_log_early_stays_with_lucy(self):
        v = _classify(tail="")
        self.assertEqual(v.bucket, tri.LUCY)

    def test_unreadable_log_after_noon_is_yours(self):
        v = _classify(tail="", hour=12)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)

    def test_the_word_held_in_normal_output_is_not_a_hold(self):
        """2026-08-27: the recruiter-retention fill prints 'same week (counts
        held)' on every ordinary run, and a REAL failure underneath it went out
        as 'Waiting on the source. Nothing for you to do.'"""
        v = _classify(tail="low-performer chart: 2 recruiter(s) <=50% — "
                           "same week (counts held) | "
                           "traceback: connection reset")
        self.assertNotEqual(v.bucket, tri.WAITING)

    def test_the_orchestrators_own_hold_wording_still_waits(self):
        v = _classify(tail="exit 75 — ran, held with a note (see orch.log)")
        self.assertEqual(v.bucket, tri.WAITING)

    def test_a_behind_order_log_hold_waits_even_after_noon(self):
        """joseph_metrics 2026-09-29: Order Log + Cancels held on a stale
        Tableau export read 'Needs one of you' at the noon cut-off."""
        tail = ("  ✅  Knocks  (  40s)\n"
                "  ❌  Order Log  (⏳ HELD — Order Log data behind (exit 75 after 90s))\n"
                "  ❌  Canceled Orders  (⏳ HELD — Order Log data behind (exit 75 after 60s))")
        for hour in (6, 14):
            v = _classify(key="drop-joseph_metrics", tail=tail, hour=hour)
            self.assertEqual(v.bucket, tri.WAITING)
            self.assertIn("Tableau", tri.line_for(v))

    def test_a_real_failure_next_to_a_hold_is_not_waiting(self):
        tail = ("  ❌  Order Log  (⏳ HELD — Order Log data behind (exit 75 after 90s))\n"
                "  ❌  Wireless Churn  (exit 1 after 30s)")
        v = _classify(key="drop-joseph_metrics", tail=tail, hour=14)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)

    def test_a_google_500_is_a_blip_like_502_and_503(self):
        """The real 2026-09-12 drop: `daily_production_el: APIError: [500]:
        Internal error encountered.` 502 and 503 were listed and 500 was not, so
        the one Google actually returns fell past every signature."""
        v = _classify(tail="apierror: apierror: [500]: internal error encountered.")
        self.assertEqual(v.bucket, tri.LUCY)
        self.assertIn("briefly down", v.reason)

    def test_a_five_hundred_inside_a_bigger_number_is_not_a_signature(self):
        """Bare "500" would match 1500 knocks and half the timestamps in a log."""
        v = _classify(tail="filled 1500 rows; no error")
        self.assertNotIn("briefly down", v.reason)


class OurSlackSetupIsNotASourceBlip(unittest.TestCase):
    """2026-11-08: the Sunday knock run died on Slack 'channel_not_found' and
    the thread said "The source was briefly down" -- wait, when it was ours."""

    TAIL = ("[wkd] posted nigel marshall.\n"
            "slack_sdk.errors.slackapierror: the request to the slack api "
            "failed. (url: https://slack.com/api/conversations.history)\n"
            "the server responded with: {'ok': false, 'error': "
            "'channel_not_found'}")

    def test_channel_not_found_is_a_fix_not_a_wait(self):
        v = _classify(tail=self.TAIL)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("channel", v.reason)
        self.assertNotIn("briefly down", v.reason)

    def test_it_wins_over_a_stray_503_in_the_same_tail(self):
        v = _classify(tail="retrying after 503 earlier\n" + self.TAIL)
        self.assertNotIn("briefly down", v.reason)

    def test_a_bare_502_or_503_inside_a_number_is_not_a_blip(self):
        for tail in ("office #25031 posted", "ts 1794137503.1 read",
                     "line 502, in run"):
            self.assertNotIn("briefly down", _classify(tail=tail).reason, tail)

    def test_real_502_503_wording_is_still_a_blip(self):
        for tail in ("apierror: [503]: the service is currently unavailable.",
                     "<httperror 503 when requesting https://sheets...>",
                     "502 server error: bad gateway for url"):
            v = _classify(tail=tail)
            self.assertEqual(v.bucket, tri.LUCY, tail)
            self.assertIn("briefly down", v.reason, tail)

    def test_a_real_slack_blip_is_still_transient(self):
        v = _classify(tail="slackapierror: {'ok': false, 'error': "
                           "'internal_error'} [500]: internal error encountered")
        self.assertEqual(v.bucket, tri.LUCY)
        self.assertIn("briefly down", v.reason)


class NobodyIsComingBackForIt(unittest.TestCase):
    """:pending: and the purple circle both say 'it gets picked up on its own'.
    Only tableau failures are retried, and only a report with a readiness probe
    is re-checked — for the rest that sentence ends the day with an empty tab."""

    def _with(self, cfg, **kw):
        with mock.patch.object(tri, "_reports", return_value=cfg):
            return _classify(**kw)

    def test_appstream_report_that_nothing_retries_is_yours(self):
        v = self._with({"recruiter_retention_daily": {
                            "source_type": "appstream", "data_sources": []}},
                       key="failure-recruiter_retention_daily",
                       tail="appstream session expired")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("lucy rerun recruiter_retention_daily", tri.line_for(v))

    def test_one_missed_pass_after_noon_is_not_a_persons(self):
        """12/31 4:39 PM: told "Needs one of you" 8 seconds after one miss."""
        v = self._with({"new_start_thread_replies": {
            "own_agent": "com.alphalete.new-start-thread-replies"}},
                       key="failure-new_start_thread_replies", tail="", hour=16)
        self.assertNotEqual(v.bucket, tri.NEEDS_YOU)

    def test_a_report_on_its_own_launchagent_is_not_a_persons_job(self):
        """2026-09-20: the thread told the room "Nothing re-runs it on its own
        — `lucy rerun new_start_thread_replies`" while
        com.alphalete.new-start-thread-replies was re-running it every 30
        minutes. The queue tab has that agent's own rerun landing at 10:30:07,
        exit 0, fifteen minutes after the line was posted. Asking a person for
        work that is already happening is the same false alarm as a watcher
        guessing a cadence nobody told it."""
        v = self._with({"new_start_thread_replies": {
                            "source_type": "api", "data_sources": [],
                            "own_agent": "com.alphalete.new-start-thread-replies"}},
                       key="failure-new_start_thread_replies",
                       tail="connection reset")
        self.assertEqual(v.bucket, tri.LUCY)
        self.assertNotIn("Nothing re-runs it", tri.line_for(v))

    def test_the_same_report_without_the_declaration_is_still_yours(self):
        """own_agent is DECLARED, never inferred — the plist lives on a machine
        this code can't read. Undeclared keeps the old, safe answer."""
        v = self._with({"new_start_thread_replies": {
                            "source_type": "api", "data_sources": []}},
                       key="failure-new_start_thread_replies",
                       tail="connection reset")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("Nothing re-runs it", tri.line_for(v))

    def test_tableau_report_is_still_lucys(self):
        v = self._with({"b2b_metrics": {"source_type": "tableau",
                                        "data_sources": []}},
                       key="failure-b2b_metrics", tail="connection reset")
        self.assertEqual(v.bucket, tri.LUCY)

    def test_a_readiness_probe_counts_as_automatic(self):
        v = self._with({"org_sales_board": {"source_type": "sheets",
                                            "data_sources": ["box_order_log"]}},
                       key="failure-org_sales_board", tail="no board posted")
        self.assertEqual(v.bucket, tri.WAITING)

    def test_a_readiness_probe_does_not_retry_a_run_that_errored(self):
        """2026-10-06: org_active_headcount_email (api, two slack: probes) died
        on a Drive 502 and the thread said "Lucy has this … re-runs it every 25
        minutes". The probe only re-checks a HELD report; a run that errored is
        terminal, so nothing came back for it."""
        v = self._with({"org_active_headcount_email": {
                            "source_type": "api",
                            "data_sources": ["slack:org_board_posted"]}},
                       key="failure-org_active_headcount_email",
                       tail="Drive upload timed out — retry 2/3")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("lucy rerun org_active_headcount_email",
                      tri.line_for(v))

    def _day_status(self, rid, status):
        """Today's orchestrator day_state says `rid` is `status`."""
        from automations.day_orchestrator import state as _st
        return mock.patch.object(tri, "_failed_for_good_today",
                                 lambda r, d: status == _st.FAILED)

    def test_a_tableau_report_the_loop_gave_up_on_is_yours(self):
        """2026-10-10: new_owners_scan timed out 2x by 07:24 and the
        orchestrator logged "not retrying again"; at 08:15 the thread said
        "Lucy has this … re-runs it about every 25 minutes until noon".
        Tableau's retry is mid-pass — once FAILED, nothing comes back."""
        with self._day_status("new_owners_scan", "FAILED"):
            v = self._with({"new_owners_scan": {"source_type": "tableau",
                                                "data_sources": []}},
                           key="failure-new_owners_scan", tail="timed out")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("lucy rerun new_owners_scan", tri.line_for(v))

    def test_a_tableau_report_still_mid_retry_is_lucys(self):
        """Attempt 1 timed out, attempt 2 is queued: that one IS coming back."""
        with self._day_status("new_owners_scan", "STILL_TRYING"):
            v = self._with({"new_owners_scan": {"source_type": "tableau",
                                                "data_sources": []}},
                           key="failure-new_owners_scan", tail="timed out")
        self.assertEqual(v.bucket, tri.LUCY)

    def test_a_dropped_part_still_gets_the_parts_retry(self):
        """`drop-` = it ran and missed a part (INCOMPLETE). The orchestrator
        does press 'retry failed only' on those, so the promise is true."""
        v = self._with({"aya_metrics": {"source_type": "ownerville",
                                        "data_sources": [],
                                        "verify": {"type": "manifest"}}},
                       key="drop-aya_metrics", tail="connection reset")
        self.assertEqual(v.bucket, tri.LUCY)

    def test_the_same_report_FAILING_outright_is_yours(self):
        """A terminal FAILED report is never touched by the parts retry."""
        v = self._with({"aya_metrics": {"source_type": "ownerville",
                                        "data_sources": [],
                                        "verify": {"type": "manifest"}}},
                       key="failure-aya_metrics", tail="connection reset")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)

    def test_a_custom_keyed_thread_finds_its_report(self):
        """2026-10-08: `applicant-tracker-gaps` canons to nothing in the
        schedule, took the unknown-id branch, and told the channel "Lucy has
        this … re-runs it about every 25 minutes until noon". Nothing re-runs
        applicant_sync; it sat three hours. And the command it hands over must
        carry the phase — a bare `lucy rerun applicant_sync` errors."""
        v = self._with({"applicant_sync": {"source_type": "appstream",
                                           "data_sources": []}},
                       key="applicant-tracker-gaps", tail="")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        line = tri.line_for(v)
        self.assertIn("lucy rerun applicant_sync morning --office", line)
        self.assertIn("--skip-call-list", line)

    def test_an_id_thats_not_a_report_is_left_alone(self):
        """A `drop-` key can name a SOURCE. Inventing a rerun command for it is
        worse than the promise we're removing."""
        v = self._with({}, key="drop-box-order-log", tail="connection reset")
        self.assertEqual(v.bucket, tri.LUCY)

    def test_an_unscheduled_wrapper_that_failed_is_yours(self):
        """2026-10-10: recruiting_chain (its own LaunchAgent, no schedule entry)
        failed at 1am and got "Lucy has this … re-runs it about every 25
        minutes until noon". Nothing did; its next pass is the 1pm refresh."""
        v = self._with({}, key="failure-recruiting_chain", tail="")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        line = tri.line_for(v)
        self.assertNotIn("25 minutes", line)
        self.assertIn("1 PM", line)
        self.assertNotIn("lucy rerun recruiting_chain", line)

    def test_an_unknown_wrapper_gets_the_hub_card_not_a_bad_command(self):
        """`lucy rerun` only knows schedule keys — never hand out one that errors."""
        v = self._with({}, key="failure-vantura_churn_daily", tail="")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("re-run it from its Hub card", tri.line_for(v))
        self.assertNotIn("lucy rerun", tri.line_for(v))

    def test_an_unscheduled_agent_that_fires_again_is_still_lucys(self):
        """bg_check_sync runs every hour 8am-9pm on its own agent — that IS a
        re-run, and asking a person for it is the opposite false alarm."""
        v = self._with({}, key="failure-bg_check_sync", tail="connection reset")
        self.assertEqual(v.bucket, tri.LUCY)

    # THE DASHED-ID CASES. Every test above hands the classifier a key spelled
    # the same way as its config entry; real `drop-` keys are not spelled that
    # way, which is why this whole class passed while doing nothing in
    # production for the half of the channel that arrives as a dropped section.
    # section_drop_alert: "this side has the dashed manifest id, notify.py the
    # underscore registry one."

    def test_a_dashed_drop_key_still_finds_its_config_entry(self):
        """`drop-alphalete-production` IS `alphalete_production`. Before
        2026-09-12 the lookup missed, took the unknown-id branch, and promised a
        retry for all 409 reports — 275 of which nothing re-runs."""
        v = self._with({"owner_chat_texts": {"source_type": "local",
                                             "data_sources": []}},
                       key="drop-owner-chat-texts", tail="connection reset")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("Nothing re-runs it", tri.line_for(v))

    def test_the_rerun_command_uses_the_id_lucy_actually_accepts(self):
        """`lucy rerun` resolves by exact dict lookup (registry.resolve_report),
        so the dashed manifest id comes back 'unknown report_id'. A line that
        hands somebody a command that errors is worse than no line."""
        v = self._with({"owner_chat_texts": {"source_type": "local",
                                             "data_sources": []}},
                       key="drop-owner-chat-texts", tail="connection reset")
        self.assertIn("lucy rerun owner_chat_texts", tri.line_for(v))
        self.assertNotIn("owner-chat-texts", tri.line_for(v))

    def test_a_dashed_drop_key_on_a_manifest_report_is_still_lucys(self):
        """The parts retry DOES press 'retry failed only' on a manifest-verified
        report — alphalete_production's real shape. Resolving the id must not
        turn a true promise into a red circle."""
        v = self._with({"alphalete_production": {
                            "source_type": "local", "data_sources": [],
                            "verify": {"type": "manifest",
                                       "report_id": "alphalete-production"}}},
                       key="drop-alphalete-production", tail="connection reset")
        self.assertEqual(v.bucket, tri.LUCY)


class TheLine(unittest.TestCase):
    """Megan 2026-08-26: simple, clear, no fluff. Enforced, not just intended."""

    def test_no_emoji_in_any_line(self):
        for bucket in (tri.NEEDS_YOU, tri.LUCY, tri.WAITING):
            line = tri.line_for(tri.Verdict("k", bucket, "Something broke."))
            self.assertNotIn(":", line.replace("*", ""),
                             "emoji/colons belong in the reaction layer")

    def test_every_line_says_what_to_do(self):
        for bucket in (tri.NEEDS_YOU, tri.LUCY, tri.WAITING):
            line = tri.line_for(tri.Verdict("k", bucket, "Something broke."))
            self.assertTrue(
                "Needs one of you" in line or "Nothing for you to do" in line,
                "a triage line that doesn't say whether to act is fluff: " + line)

    def test_lines_stay_short(self):
        for bucket in (tri.NEEDS_YOU, tri.LUCY, tri.WAITING):
            line = tri.line_for(tri.Verdict("k", bucket, "Something broke."))
            self.assertLess(len(line), 220, "this is the wall of text we removed")


class NoRerunFixesThisOne(unittest.TestCase):
    """An alert that already KNOWS a person has to do it (2026-09-24).

    `blueink_session` opened 07:46 on Lucy 2; triage graded it at 08:15 on a
    machine with no log for it and said "*Lucy has this.* … She re-runs it
    about every 25 minutes until noon. Nothing for you to do." Nothing re-runs
    a Google SSO sign-in, and the reply two lines above said so. If anyone had
    believed the triage line, Monday 7:30 would have sent no packets."""

    def test_the_declaration_beats_the_no_log_guess(self):
        v = _classify(key="blueink_session", tail="", needs_human=True)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)

    def test_without_it_the_same_incident_reads_as_lucys(self):
        """The bug, pinned: nothing else in the incident says otherwise, so
        the flag is carrying the whole verdict."""
        self.assertEqual(_classify(key="blueink_session", tail="").bucket,
                         tri.LUCY)

    def test_it_never_promises_a_rerun_or_a_wait(self):
        line = tri.line_for(_classify(needs_human=True))
        for promise in ("Lucy has this", "re-runs it", "until noon",
                        "Nothing for you to do", "Waiting on the source"):
            self.assertNotIn(promise, line)

    def test_it_hands_nobody_a_rerun_command(self):
        """There isn't one. A line that pastes a command which cannot fix it
        is how the reader learns to stop reading these."""
        self.assertNotIn("lucy rerun", tri.line_for(_classify(needs_human=True)))

    def test_it_obeys_the_house_line_rules(self):
        line = tri.line_for(_classify(needs_human=True))
        self.assertIn("Needs one of you", line)
        self.assertNotIn(":", line.replace("*", ""))
        self.assertLess(len(line), 220)

    def test_a_transient_signature_does_not_talk_it_round(self):
        """Several of these DO time out on the way down — the Blue Ink sweep
        exits on a dead session after opening a browser. The producer's
        declaration outranks the log."""
        v = _classify(tail="session expired — read timed out", needs_human=True)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)

    def test_the_first_morning_says_more_than_the_clock(self):
        """Opened today, and the wording still has to be about the fix, not
        about how long it has been open — that is the day it gets read."""
        v = _classify(needs_human=True, opened=DAY.isoformat())
        self.assertIn("somebody has to do it", tri.line_for(v))

    def test_day_two_still_says_it_needs_a_person(self):
        v = _classify(needs_human=True, opened="2026-08-25")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("somebody has to do it", tri.line_for(v))

    def test_nothing_else_is_affected(self):
        """The flag is opt-in: an ordinary early failure is still Lucy's."""
        self.assertEqual(_classify(tail="timed out").bucket, tri.LUCY)


class TheDeclarationTravelsInThePost(unittest.TestCase):
    """It has to survive the trip between machines, which is the whole reason
    it is in the marker and not in the per-machine index."""

    def _scan(self, text):
        msgs = [{"ts": "1.0", "text": text, "reactions": []}]
        with mock.patch.object(tri.inc, "_history", return_value=msgs), \
             mock.patch.object(tri.inc, "_load_index", return_value={}):
            return tri._open_incidents(None, "C1", DAY, {})[0]

    def test_read_back_off_a_parent_this_machine_never_wrote(self):
        rows = self._scan(
            "*Blue Ink* — the session on Lucy 2 expired\n\n"
            + tri.inc.marker("blueink_session", "open", DAY, needs_human=True))
        self.assertEqual([r["needs_human"] for r in rows], [True])

    def test_a_post_written_before_this_existed_still_parses(self):
        rows = self._scan("*Something* — broke\n\n"
                          + tri.inc.marker("failure-a", "open", DAY))
        self.assertEqual([(r["key"], r["needs_human"]) for r in rows],
                         [("failure-a", False)])

    def test_the_flag_is_not_swallowed_into_the_key_or_the_date(self):
        rows = self._scan("*Blue Ink* — broke\n\n"
                          + tri.inc.marker("blueink_session", "open", DAY,
                                           needs_human=True))
        self.assertEqual(rows[0]["key"], "blueink_session")
        self.assertEqual(rows[0]["opened"], DAY.isoformat())


class ReportId(unittest.TestCase):

    def test_strips_every_family_prefix(self):
        self.assertEqual(tri.report_id("failure-b2b_metrics"), "b2b_metrics")
        self.assertEqual(tri.report_id("drop-daily_metrics"), "daily_metrics")
        self.assertEqual(tri.report_id("b2b_metrics"), "b2b_metrics")


class OneReactionOnly(unittest.TestCase):
    """A post wearing two answers is worse than an unmarked one."""

    def setUp(self):
        self.calls = []

        def fake_react(client, channel, ts, name, remove=False):
            self.calls.append(("remove" if remove else "add", name))
            return True

        self.p = mock.patch.object(tri.inc, "_react", fake_react)
        self.p.start()
        self.addCleanup(self.p.stop)

    def test_switching_bucket_removes_the_old_circle(self):
        tri._apply(None, "C1", "1.0", tri.NEEDS_YOU,
                   [tri.inc.WORKING_REACTION], dry_run=False)
        self.assertIn(("remove", tri.inc.WORKING_REACTION), self.calls)
        self.assertIn(("add", tri.NEEDS_YOU_REACTION), self.calls)

    def test_already_correct_costs_no_api_calls(self):
        changed = tri._apply(None, "C1", "1.0", tri.LUCY,
                             [tri.inc.WORKING_REACTION], dry_run=False)
        self.assertFalse(changed)
        self.assertEqual(self.calls, [])

    def test_never_touches_the_white_check(self):
        tri._apply(None, "C1", "1.0", tri.LUCY,
                   ["white_check_mark", tri.NEEDS_YOU_REACTION], dry_run=False)
        self.assertNotIn(("remove", "white_check_mark"), self.calls)


class TheMarkIsReadBack(unittest.TestCase):
    """reactions.add answering ok is not proof the circle is on the post.

    The case this is here for (Megan 2026-08-27): an incident graded `waiting`
    at 08:15, _react raised nothing, the log recorded nothing, and the post wore
    no circle all day. A post with NO answer silently drops out of the morning
    list, which is the one thing this module exists to prevent — so the mark is
    read back, retried once, and said out loud if it still isn't there.
    """

    def setUp(self):
        self.calls = []
        self.p = mock.patch.object(
            tri.inc, "_react",
            lambda client, channel, ts, name, remove=False:
                self.calls.append(("remove" if remove else "add", name)) or True)
        self.p.start()
        self.addCleanup(self.p.stop)

    def _readback(self, *answers):
        it = iter(answers)
        return mock.patch.object(tri.inc, "reactions_now",
                                 lambda *a, **k: next(it))

    def test_a_mark_that_lands_is_not_retried(self):
        with self._readback([tri.NEEDS_YOU_REACTION]):
            ok = tri._apply(None, "C1", "1.0", tri.NEEDS_YOU, [], dry_run=False)
        self.assertTrue(ok)
        self.assertEqual(self.calls, [("add", tri.NEEDS_YOU_REACTION)])

    def test_a_mark_that_vanishes_is_added_again(self):
        with self._readback([], [tri.inc.WAITING_REACTION]):
            ok = tri._apply(None, "C1", "1.0", tri.WAITING, [], dry_run=False)
        self.assertTrue(ok)
        self.assertEqual(self.calls, [("add", tri.inc.WAITING_REACTION)] * 2)

    def test_a_mark_that_never_lands_is_reported_false(self):
        with self._readback([], []):
            ok = tri._apply(None, "C1", "1.0", tri.WAITING, [], dry_run=False)
        self.assertFalse(ok)

    def test_an_unreadable_post_is_trusted_not_hammered(self):
        """None means 'couldn't tell', which must never become a retry loop."""
        with self._readback(None):
            ok = tri._apply(None, "C1", "1.0", tri.LUCY, [], dry_run=False)
        self.assertTrue(ok)
        self.assertEqual(self.calls, [("add", tri.inc.WORKING_REACTION)])

    def test_dry_run_reads_nothing_back(self):
        with mock.patch.object(tri.inc, "reactions_now",
                               side_effect=AssertionError("read in dry run")):
            self.assertTrue(
                tri._apply(None, "C1", "1.0", tri.WAITING, [], dry_run=True))


class WhatGetsGraded(unittest.TestCase):
    """The ✅ outranks the marker text — the bug the first dry run caught, where
    6 already-fixed posts were about to get a red circle."""

    def _scan(self, messages, prior=None):
        with mock.patch.object(tri.inc, "_history", return_value=messages), \
             mock.patch.object(tri.inc, "_load_index", return_value={}):
            return tri._open_incidents(None, "C1", DAY, prior)

    @staticmethod
    def _post(key, opened, reactions=(), extra=""):
        return {"ts": "1.0",
                "text": "*Something* — broke{}\n\n_incident · {} · open {}_"
                        .format(extra, key, opened),
                "reactions": [{"name": r} for r in reactions]}

    def test_check_mark_wins_over_an_open_marker(self):
        gradeable, fixed, _, _ = self._scan([
            self._post("failure-a", DAY.isoformat(), ["white_check_mark"])])
        self.assertEqual(gradeable, [])
        self.assertEqual(fixed, ["failure-a"])

    def test_resolved_in_the_text_also_counts_as_fixed(self):
        gradeable, fixed, _, _ = self._scan([
            self._post("failure-a", DAY.isoformat(), extra=" · RESOLVED 8/26")])
        self.assertEqual(gradeable, [])
        self.assertEqual(fixed, ["failure-a"])

    def test_a_week_old_marker_is_stale_not_urgent(self):
        gradeable, _, stale, _ = self._scan([
            self._post("failure-a", "2026-08-01")])
        self.assertEqual(gradeable, [])
        self.assertEqual(stale, ["failure-a"])

    def test_a_genuinely_open_post_is_graded(self):
        gradeable, fixed, stale, _ = self._scan([
            self._post("failure-a", DAY.isoformat())])
        self.assertEqual([g["key"] for g in gradeable], ["failure-a"])
        self.assertEqual((fixed, stale), ([], []))

    def test_resolved_marker_state_is_ignored_entirely(self):
        gradeable, fixed, stale, gated = self._scan([{
            "ts": "1.0",
            "text": "*x* — y\n\n_incident · failure-a · resolved 2026-08-26_",
            "reactions": []}])
        self.assertEqual((gradeable, fixed, stale, gated), ([], [], [], []))

    def test_a_pending_someone_else_set_is_left_alone(self):
        """:pending: means a PERSON is on it — the one signal that stops two
        people starting the same ticket. Red is the vaguer claim; it loses."""
        gradeable, _, _, gated = self._scan([
            self._post("failure-a", DAY.isoformat(), ["pending"])])
        self.assertEqual(gradeable, [])
        self.assertEqual(gated, ["failure-a"])

    def test_a_pending_triage_itself_assigned_is_still_ours(self):
        gradeable, _, _, gated = self._scan(
            [self._post("failure-a", DAY.isoformat(), ["pending"])],
            prior={"failure-a": {"bucket": tri.LUCY}})
        self.assertEqual([g["key"] for g in gradeable], ["failure-a"])
        self.assertEqual(gated, [])

    def test_approval_gate_purple_is_left_alone(self):
        """The gate's purple already points at a person and says which action
        they owe. Red would say 'needs a code fix' about a working report."""
        gradeable, _, _, gated = self._scan([
            self._post("standalone-drafts", DAY.isoformat(),
                       ["large_purple_circle"])])
        self.assertEqual(gradeable, [])
        self.assertEqual(gated, ["standalone-drafts"])

    def test_a_purple_triage_itself_assigned_is_still_ours(self):
        gradeable, _, _, gated = self._scan(
            [self._post("failure-a", DAY.isoformat(), ["large_purple_circle"])],
            prior={"failure-a": {"bucket": tri.WAITING}})
        self.assertEqual([g["key"] for g in gradeable], ["failure-a"])
        self.assertEqual(gated, [])


class NoticesNotWork(unittest.TestCase):
    """A `drop-tableau-stale-` key is an upstream feed running behind, not a
    broken report. Its own alert says there is nothing on our side to change, so
    a red circle on it sends two people to open a thread that tells them to go
    away — the precise way a red circle stops being believed."""

    KEY = "drop-tableau-stale-atttracker2-1-d2d-fiberleadperformance"

    def test_never_red_however_old(self):
        v = _classify(key=self.KEY, tail="", opened="2026-08-01", hour=15)
        self.assertEqual(v.bucket, tri.WAITING)

    def test_beats_the_age_rule(self):
        """The age rule is checked first for everything else — this must jump it,
        because these stay open for days by their nature."""
        v = _classify(key=self.KEY, opened="2026-08-25")
        self.assertNotEqual(v.bucket, tri.NEEDS_YOU)

    def test_line_does_not_promise_a_rerun(self):
        v = _classify(key=self.KEY, opened="2026-08-25")
        line = tri.line_for(v)
        self.assertIn("Nothing to do", line)
        self.assertNotIn("re-runs it", line)
        self.assertNotIn("Needs one of you", line)

    def test_an_ordinary_drop_key_is_unaffected(self):
        v = _classify(key="drop-daily_metrics", opened="2026-08-25")
        self.assertEqual(v.bucket, tri.NEEDS_YOU)


class StaleFeedThatAlreadyShipped(unittest.TestCase):
    """The half the 2026-08-26 notice rule got wrong.

    A feed running behind that NOTHING has consumed is a notice. The same feed
    AFTER a report pulled off it is a delivery that went out with old numbers,
    and only a person can decide whether to re-send. On 2026-09-15 box_order_log
    posted `THIS 9.14-9.20 paid=0` off a feed stuck at 9/12 while this thread
    said "Nothing to do"; Carlos caught it, we didn't.
    """

    KEY = "drop-tableau-stale-b2bboxenergytracker-boxorderlog-order-log"

    def _with_state(self, reports):
        """Point the freshness STATE_DIR at a temp dir holding one day's state."""
        import json as _json
        import tempfile
        from pathlib import Path as _Path
        from automations.shared import tableau_freshness as _tf
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slug = self.KEY[len("drop-tableau-stale-"):]
        d = _Path(tmp.name)
        (d / "{}-{}.json".format(slug, DAY.isoformat())).write_text(
            _json.dumps({"alerted": True, "reports": reports}))
        return mock.patch.object(_tf, "STATE_DIR", d)

    def test_nobody_pulled_yet_is_still_just_a_notice(self):
        with self._with_state([]):
            v = _classify(key=self.KEY, opened=DAY.isoformat())
        self.assertEqual(v.bucket, tri.WAITING)
        self.assertIn("Nothing to do", tri.line_for(v))

    def test_no_state_file_at_all_is_still_just_a_notice(self):
        """A missing/unreadable state file must degrade quiet, never raise."""
        v = _classify(key=self.KEY, opened=DAY.isoformat())
        self.assertEqual(v.bucket, tri.WAITING)
        self.assertIn("Nothing to do", tri.line_for(v))

    def test_a_report_already_ran_off_it_needs_a_person(self):
        with self._with_state(["box_order_log"]):
            v = _classify(key=self.KEY, opened=DAY.isoformat())
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        line = tri.line_for(v)
        self.assertIn("box_order_log", line)
        self.assertNotIn("Nothing to do", line)

    def test_the_line_says_catching_up_will_not_fix_it(self):
        """The whole point: waiting repairs the FEED, never what already went out."""
        with self._with_state(["box_order_log", "tableau_screenshots_box"]):
            v = _classify(key=self.KEY, opened=DAY.isoformat())
        line = tri.line_for(v)
        self.assertIn("does NOT fix what was already", line)
        self.assertIn("re-send", line.lower())

    def test_every_hit_report_is_named(self):
        with self._with_state(["tableau_screenshots_box", "box_order_log"]):
            v = _classify(key=self.KEY, opened=DAY.isoformat())
        line = tri.line_for(v)
        for r in ("box_order_log", "tableau_screenshots_box"):
            self.assertIn(r, line)

    def test_still_beats_the_age_rule(self):
        """An old one that already shipped is NEEDS_YOU for the RIGHT reason —
        the delivery, not the age. The age rule would have said 'code fix'."""
        with self._with_state(["box_order_log"]):
            v = _classify(key=self.KEY, opened="2026-08-01", hour=15)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("box_order_log", tri.line_for(v))


class PinnedFilterShippedNothing(StaleFeedThatAlreadyShipped):
    """`kind: unconfirmed-filter` — the "hit by" reports ABORTED before
    exporting (2026-09-16/17), so the line must not ask anyone to re-send."""

    KEY = "drop-tableau-stale-box-b2bboxenergytracker-boxorderlog-filters"

    def _with_state(self, reports, kind="unconfirmed-filter"):
        import json as _json
        import tempfile
        from pathlib import Path as _Path
        from automations.shared import tableau_freshness as _tf
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slug = self.KEY[len("drop-tableau-stale-"):]
        d = _Path(tmp.name)
        (d / "{}-{}.json".format(slug, DAY.isoformat())).write_text(
            _json.dumps({"alerted": True, "reports": reports, "kind": kind}))
        return mock.patch.object(_tf, "STATE_DIR", d)

    def test_nobody_pulled_yet_is_still_just_a_notice(self):
        pass  # not applicable: a filter notice always needs the view fixed

    def test_the_line_says_catching_up_will_not_fix_it(self):
        pass  # the stale-feed wording; replaced below

    def test_abort_is_not_a_resend(self):
        with self._with_state(["box_order_log"]):
            v = _classify(key=self.KEY, opened=DAY.isoformat())
        line = tri.line_for(v)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("nothing to re-send", line)
        self.assertNotIn("already ran off it", line)
        self.assertIn("(All)", line)

    def test_no_hits_still_names_something_to_rerun(self):
        with self._with_state([]):
            v = _classify(key=self.KEY, opened=DAY.isoformat())
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("re-run the report", tri.line_for(v))


class FindingsAreNotFailures(unittest.TestCase):
    """A `finding-` key is a run that did its WHOLE job and is reporting what it
    noticed on the board. notify.py posts it correctly — "the run itself was
    fine … nothing to re-run and nothing is missing" — and then the generic
    branches contradicted that inside its own thread: "It failed and the reason
    isn't in the log", "It did not finish". Megan 2026-09-02, on the Vantura
    audit: both false, both sitting under a post that had just said the opposite.

    It still needs a person (the fix is on the BOARD), so NEEDS_YOU is right.
    Only the sentence was wrong."""

    KEY = "finding-vantura-board-audit"

    def test_still_needs_a_person(self):
        v = _classify(key=self.KEY, opened="2026-09-02", hour=13)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)

    def test_never_says_it_failed_or_did_not_finish(self):
        for hour in (8, 13, 15):
            line = tri.line_for(_classify(key=self.KEY, opened="2026-09-02",
                                          hour=hour))
            self.assertNotIn("It did not finish", line)
            self.assertNotIn("reason isn't in the log", line)
            self.assertIn("run itself was fine", line)

    def test_beats_the_age_rule(self):
        """Stays open until a person corrects the board, so the age rule must not
        relabel it 'Automatic retries have not fixed it' — nothing retries it."""
        line = tri.line_for(_classify(key=self.KEY, opened="2026-08-25", hour=15))
        self.assertNotIn("Automatic retries", line)
        self.assertIn("run itself was fine", line)

    def test_does_not_promise_a_rerun_will_help(self):
        line = tri.line_for(_classify(key=self.KEY, opened="2026-09-02"))
        self.assertIn("Re-running will not clear it", line)

    def test_an_ordinary_failure_key_is_unaffected(self):
        v = _classify(key="failure-daily_focus", opened="2026-09-02", hour=13)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("It did not finish", tri.line_for(v))


class ABlankThatIsTheRightAnswer(unittest.TestCase):
    """2026-09-19: captainship-cancel-rate posted "ran fine — every tab filled.
    Not a break and nothing to re-run", and triage put a red circle on it with
    "Needs one of you … it is fixed on the board". A blank for an owner with no
    sales in the window IS the right answer — nothing to do until the same ICDs
    stay blank for days."""

    KEY = "finding-captainship-cancel-rate"

    def test_first_day_is_nothing_to_do(self):
        for hour in (6, 8, 13):
            v = _classify(key=self.KEY, opened=DAY.isoformat(), hour=hour)
            self.assertEqual(v.bucket, tri.WAITING)
            line = tri.line_for(v)
            self.assertIn("Nothing to do", line)
            self.assertNotIn("Needs one of you", line)
            self.assertNotIn("fixed on the board", line)

    def test_two_days_is_still_nothing(self):
        v = _classify(key=self.KEY, opened=(DAY - dt.timedelta(days=2)).isoformat())
        self.assertEqual(v.bucket, tri.WAITING)

    def test_stuck_for_days_needs_a_person(self):
        opened = (DAY - dt.timedelta(days=tri.BLANK_ICD_DAYS)).isoformat()
        v = _classify(key=self.KEY, opened=opened, hour=13)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn(opened, tri.line_for(v))
        self.assertIn("Captain's Bonus Teams", tri.line_for(v))

    def test_recognised_by_manifest_kind_too(self):
        with mock.patch("automations.shared.run_manifest.read_manifest",
                        return_value={"kind": "unfilled_icd"}):
            v = _classify(key="finding-some-new-fill")
        self.assertEqual(v.bucket, tri.WAITING)


class FinishesStrandedMarkers(unittest.TestCase):
    """A post with the ✅ and an `open` marker is closed to a person and open to
    every machine. Triage has always DETECTED that state — it has to, or it
    would put a red circle on a fixed post — and only ever counted it. It
    finishes them now (Megan 2026-08-26)."""

    def _run(self, fixed, close_result=None, close_raises=None):
        close = mock.Mock(side_effect=close_raises) if close_raises else \
            mock.Mock(return_value=close_result or {"closed": [], "not_ours": []})
        with mock.patch.object(tri, "_open_incidents",
                               return_value=([], fixed, [], [])), \
             mock.patch.object(tri, "_load_state", return_value={}), \
             mock.patch.object(tri, "_save_state"), \
             mock.patch.object(tri.inc, "_client", return_value=None), \
             mock.patch.object(tri.inc, "close_stranded", close):
            out = tri.run(day=DAY, channel="C1", dry_run=True)
        return out, close

    def test_a_stranded_marker_gets_finished(self):
        _, close = self._run(["failure-a"],
                             {"closed": ["failure-a"], "not_ours": []})
        self.assertEqual(close.call_count, 1)
        self.assertTrue(close.call_args.kwargs.get("dry_run"))

    def test_no_stranded_markers_costs_no_extra_scan(self):
        """The common case is a clean channel — don't pay for a second walk."""
        _, close = self._run([])
        self.assertEqual(close.call_count, 0)

    def test_bookkeeping_never_breaks_the_triage_pass(self):
        """The reactions are the point; finishing a marker is a bonus."""
        out, close = self._run(["failure-a"],
                               close_raises=RuntimeError("slack down"))
        self.assertEqual(close.call_count, 1)
        self.assertEqual(out, {tri.NEEDS_YOU: [], tri.LUCY: [], tri.WAITING: [],
                               # ended-without-being-fixed, counted since
                               # 2026-09-09 so a roll-over can't leave quietly
                               "superseded": []})


if __name__ == "__main__":
    unittest.main()


class TheLogItReads(unittest.TestCase):
    """The log is named after the SCHEDULE key; a `drop-` key carries the DASHED
    manifest id. Reading only the incident's spelling meant a dropped section
    never had a log, never matched a signature, and was told in its own thread
    that the reason wasn't in the log — with the reason quoted directly above.
    """

    def _repo(self, filename, body):
        import tempfile
        d = pathlib.Path(tempfile.mkdtemp())
        (d / "output" / "logs").mkdir(parents=True)
        (d / "output" / "logs" / filename).write_text(body)
        return d

    def test_a_dashed_incident_id_finds_the_underscore_log(self):
        repo = self._repo("orch-2026-08-26-alphalete_production.log",
                          "Traceback\nview not found: OPT AUTOMATIONPULL")
        cfg = {"alphalete_production": {"source_type": "local",
                                        "data_sources": [],
                                        "verify": {"type": "manifest"}}}
        with mock.patch.object(tri, "REPO_ROOT", repo), \
             mock.patch.object(tri, "_reports", return_value=cfg):
            v = tri.classify("drop-alphalete-production", day=DAY,
                             opened=DAY.isoformat(), now_hour=6)
        # The deleted-view signature has to win at 4am — that is the whole point
        # of _CODE_CHANGE, and it could never fire on a dropped section before.
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("Tableau view", v.reason)

    def test_standalone_launchagent_log_is_read(self):
        """bg_check_sync runs on its own LaunchAgent: no orch- file, but its
        wrapper's bg-check-sync-<date>-HHMMSS.log held the 429 (2026-10-01)."""
        repo = self._repo(
            "bg-check-sync-{}-100003.log".format(DAY.isoformat()),
            "gspread.exceptions.APIError: APIError: [429]: Quota exceeded")
        with mock.patch.object(tri, "REPO_ROOT", repo), \
             mock.patch.object(tri, "_reports", return_value={}), \
             mock.patch.object(tri, "reruns_itself", return_value=True):
            v = tri.classify("failure-bg_check_sync", day=DAY,
                             opened=DAY.isoformat(), now_hour=10)
        self.assertEqual(v.bucket, tri.LUCY)
        self.assertIn("rate-limited", v.reason)
        self.assertNotIn("no log", v.reason)

    def test_no_log_anywhere_does_not_claim_one_was_read(self):
        """Triage grades incidents from all three machines but reads logs off
        the local disk, so "the reason isn't in the log" is a claim about a file
        this machine never had."""
        repo = self._repo("unrelated.log", "x")
        with mock.patch.object(tri, "REPO_ROOT", repo), \
             mock.patch.object(tri, "_reports", return_value={}):
            v = tri.classify("drop-something", day=DAY,
                             opened=DAY.isoformat(), now_hour=6)
        self.assertIn("no log for it on this machine", v.reason)
        self.assertNotIn("isn't in the log", v.reason)


class TheExpectedMissIsInThePost(unittest.TestCase):
    """2026-12-12: daily_rep_breakdown runs on Lucy 3, triage runs elsewhere,
    so there is no log here — and Kiarri McBroom's "expected, no action" sat in
    the thread's first reply while triage said "It did not finish." at noon."""

    POST = ("*daily-rep-breakdown* — Kiarri McBroom\n"
            ":white_check_mark: *daily-rep-breakdown* ran fine and posted. "
            "_1 owner(s) still missing after retry sweep: expected, no action "
            "— terminated / pending access / no tab (Kiarri McBroom (name not "
            "found in ownerville))._")

    def _with_post(self, post, hour=13):
        with mock.patch.object(tri, "_log_tail", return_value=""):
            return tri.classify("drop-daily-rep-breakdown", day=DAY,
                                opened=DAY.isoformat(), now_hour=hour,
                                post_text=post.lower())

    def test_after_noon_with_no_log_here_it_is_nothing_to_do(self):
        v = self._with_post(self.POST)
        self.assertEqual(v.bucket, tri.WAITING)
        self.assertEqual(v.line, tri._EXPECTED_MISS_LINE)
        self.assertNotIn("did not finish", tri.line_for(v))

    def test_post_words_do_not_trip_the_log_signatures(self):
        """Only the expected-miss check reads the post: 're-run' in a fix line
        must not be taken for a transient error the loop will retry."""
        post = ("*recruiting_chain* dropped 1 section — it did NOT post.\n"
                "*Fix:* re-run only the missing section. session expired")
        v = self._with_post(post, hour=6)
        self.assertNotIn("session", v.reason.lower())

    def test_the_thread_is_read_only_for_a_dropped_section(self):
        client = mock.Mock()
        self.assertEqual(tri._expected_miss_text(
            client, "C1", "failure-daily_rep_breakdown", "1.2", DAY), "")
        client.conversations_replies.assert_not_called()

    def test_the_thread_is_skipped_when_the_log_here_already_says_it(self):
        client = mock.Mock()
        with mock.patch.object(tri, "_log_tail",
                               return_value="expected, no action — x"):
            self.assertEqual(tri._expected_miss_text(
                client, "C1", "drop-daily-rep-breakdown", "1.2", DAY), "")
        client.conversations_replies.assert_not_called()

    def test_the_thread_text_comes_back_lowercased(self):
        client = mock.Mock()
        client.conversations_replies.return_value = {
            "messages": [{"text": "Parent"}, {"text": "Expected, No Action — K"}]}
        with mock.patch.object(tri, "_log_tail", return_value=""):
            got = tri._expected_miss_text(
                client, "C1", "drop-daily-rep-breakdown", "1.2", DAY)
        self.assertIn("expected, no action", got)

    def test_a_slack_error_never_breaks_triage(self):
        client = mock.Mock()
        client.conversations_replies.side_effect = RuntimeError("ratelimited")
        with mock.patch.object(tri, "_log_tail", return_value=""):
            self.assertEqual(tri._expected_miss_text(
                client, "C1", "drop-daily-rep-breakdown", "1.2", DAY), "")


class TheBrakeIsNotATimeout(unittest.TestCase):
    """2026-12-13: the evening 2nd-round pass finished in 35 minutes and exited
    1 because the safety brake held three offices; its log is full of
    OwnerVille lookups that read "TimeoutError", and the thread said "It timed
    out" -- after the cut-off, "Re-running will not fix it" with the wrong why."""

    TAIL = ("  aalya vasquez: ownerville read failed (timeouterror)\n"
            "  algemar kennel: removals held this pass -- the standing rules "
            "would take 26 of 60 tracked people off at once (over 25%)\n"
            "  algemar kennel: audit: 0 removed, 0 put back, 0 graduated "
            "(hired+badged), 34 waiting, 26 held (this office's removals are "
            "on hold)\n--- step 2 exit=1 ---")

    def test_the_brake_wins_over_the_timeout_after_the_cut_off(self):
        v = _classify(key="failure-linkedin-2nd-round-contacts", tail=self.TAIL, hour=19)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("brake", v.reason)
        self.assertNotIn("timed out", v.reason)

    def test_and_before_it(self):
        v = _classify(key="failure-linkedin-2nd-round-contacts", tail=self.TAIL, hour=8)
        self.assertEqual(v.bucket, tri.NEEDS_YOU)
        self.assertIn("released by hand", v.reason)

    def test_a_plain_timeout_is_still_a_timeout(self):
        v = _classify(tail="readtimeout: timed out after 30s", hour=8)
        self.assertIn("timed out", v.reason)
