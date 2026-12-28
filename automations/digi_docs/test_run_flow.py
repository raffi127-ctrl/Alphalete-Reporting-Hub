"""The two ways this run could finish without telling anybody.

Both were real (2026-08-26) and both are the same class of bug: the channel is
the only thing most people see, so a run that says nothing is a run that didn't
happen as far as the office is concerned.

  1. A fatal error -- a session that won't open, a browser that dies mid-batch
     -- threw straight past the Slack post. The morning where NOBODY got their
     documents was the one morning nobody was told; only the Hub card went red.
  2. A week where nobody needed documents still posted "*0* new starts sent
     digi docs", which is the blank board that trains people to stop reading.

Nothing here touches OwnerVille, the Sheet or Slack — and getting that right
took a correction worth recording. Patching `sys.modules` alone is NOT enough:
`from automations.digi_docs import slack_post` reads the ATTRIBUTE on the
package, which is already bound to the real module the moment any other test
imports it. On 2026-08-26 that let this suite make a real chat.postMessage
call; it only failed because the stub's thread_ts was invalid. So the package
attribute is patched too, and `_no_slack` asserts the real sender is never
reached.

EVERY stub site needs BOTH patches -- 2026-11-21 found three that had only the
sys.modules half, which is a stub that quietly stops applying the moment any
other test imports the module first. One of them failed in a full suite and
passed alone; the other two never failed at all, which is worse.

AND THE GUARD'S MESSAGE MUST NEVER PRINT ON A CLEAN RUN. One test used to let
the guard BE its injected failure, so "a test reached the REAL Slack sender"
appeared on every green run -- which is how a line that means "something is
unstubbed" becomes something people scroll past. A test that wants a failing
send injects its own.
"""
from __future__ import annotations

import sys
import types
import unittest
from unittest import mock


class _Cand:
    def __init__(self, name="Dana Reyes"):
        self.name = name
        self.row = 7
        self.digi_col = 12
        self.digi_val = ""
        self.eligible = True
        self.skip_reason = ""


class _Args:
    live = True
    add_only = False
    send_only = True
    both = False
    tab = ""
    only = ""
    due_now = False
    today = False
    office = ""             # run.py reads args.office on the due-now path


def _fake_ov(*, session_raises=None):
    """Stand-in for automations.digi_docs.ownerville."""
    ov = types.ModuleType("automations.digi_docs.ownerville")

    class Refused(RuntimeError):
        pass

    ov.Refused = Refused
    ov.config = types.SimpleNamespace(DOCS_NEEDED_STATE="REQUIRED ACTION")

    class _FakePage:
        """Only what the run actually calls on a page outside ownerville."""

        def wait_for_timeout(self, ms):
            pass

    class _Session:
        def __enter__(self):
            if session_raises:
                raise session_raises
            return _FakePage()

        def __exit__(self, *a):
            return False

    ov.session = lambda **kw: _Session()
    # Never reached in these tests -- the session is what fails.
    ov.open_set_status = lambda *a, **k: (object(), "Dana Reyes")
    ov.docs_row_state = lambda modal: "COMPLETED"
    ov.add_sales_rep = lambda *a, **k: "exists"
    return ov


class _Recorder:
    """Captures the Slack call instead of making it."""

    def __init__(self):
        self.calls = []
        self.alerts = []

    def post(self, sent, refused, attested, *, fatal="", dry_run=True):
        self.calls.append({"sent": sent, "refused": list(refused),
                           "fatal": fatal, "dry_run": dry_run})
        return True


def _run(ov, recorder, args=None):
    import automations.digi_docs as pkg
    from automations.digi_docs import run as R

    mark = types.ModuleType("automations.digi_docs.mark")
    mark.tint = lambda ws, cands, dry_run=True: 0
    slack = types.ModuleType("automations.digi_docs.slack_post")
    slack.post = recorder.post
    slack.clear_reported = lambda: None
    slack.alert_failure = lambda line, dry_run=True: recorder.alerts.append(line)

    ws = types.SimpleNamespace(title="D2D OBCL 8.24", id=0)
    # THESE TESTS RUN WITH live=True, SO THE SIDE EFFECTS ARE REAL.
    # _write_back records refusals as a finding manifest, and on 2026-09-07 a
    # plain `python -m unittest` on Megan's laptop wrote output/manifests/
    # digi_docs.json with the FIXTURE names in it — "Dana Reyes: 3 employees
    # match" — which the orchestrator then posted to #claudecorrections as a
    # real open finding. A test suite must not be able to page anybody.
    # [[feedback_no_blind_test_sweeps]]
    from automations.shared import run_manifest as _rm
    with mock.patch.object(_rm, "write_manifest",
                           lambda *a, **k: None), \
        mock.patch("automations.day_orchestrator.hub_publish."
                   "write_failure_reason", lambda *a, **k: None), \
        mock.patch.dict(sys.modules, {
            "automations.digi_docs.ownerville": ov,
            "automations.digi_docs.mark": mark,
            "automations.digi_docs.slack_post": slack}), \
        mock.patch.object(pkg, "ownerville", ov, create=True), \
        mock.patch.object(pkg, "mark", mark, create=True), \
        mock.patch.object(pkg, "slack_post", slack, create=True), \
        mock.patch.object(R, "_open_tab", lambda tab="": (ws, [])), \
        mock.patch.object(R, "_flag_terminated", lambda people: None), \
        mock.patch.object(R.roster, "candidates", lambda v, t: [_Cand()]), \
        mock.patch.object(R.roster, "to_send", lambda c: [_Cand()]):
        return R._phases(args or _Args())


class _NoNetwork(unittest.TestCase):
    """Belt and braces: if a stub ever slips, fail the test instead of
    reaching Slack. slack_metrics_post is the only thing that actually
    sends."""

    def setUp(self):
        # THE SENT LIST IS A REAL FILE (2026-09-28). These tests run with
        # live=True, so a send inside one of them wrote
        # output/logs/.digi-docs-sent-<today> in the repo — and the next test
        # read it back and skipped its own person. Give every test its own.
        import tempfile
        from automations.digi_docs import run as _R
        _led = f"{tempfile.mkdtemp()}/.digi-docs-sent"
        _p = mock.patch.object(_R, "sent_ledger_path", lambda: _led)
        _p.start()
        self.addCleanup(_p.stop)

        def _boom(*a, **k):
            raise AssertionError(
                "a test reached the REAL Slack sender — stub it")
        self._patches = [
            mock.patch("automations.shared.slack_metrics_post."
                       "post_reply_text_only", _boom),
            mock.patch("automations.shared.slack_metrics_post."
                       "ensure_named_thread", _boom),
        ]
        for pt in self._patches:
            pt.start()
            self.addCleanup(pt.stop)


class LateAddsAreAddedNotRefused(_NoNetwork):
    """The add pass runs ONCE at 11:00; the send pass ticks all day.

    Megan 2026-09-07, after Brittany Brandon reached the chart after 11:00,
    was never added, and surfaced half an hour before her start as "not found
    in OwnerVille": "we need to correct the issue".

    A person who is not in OwnerVille is not a failure to report — it is an add
    that has not happened yet. The send pass does it and carries on to their
    bundle in the same pass."""

    def _ov_missing_until_added(self):
        ov = _fake_ov()
        state = {"added": False, "add_calls": [], "opens": 0}

        def _open(page, name, **kw):
            state["opens"] += 1
            if not state["added"]:
                raise ov.Refused(f"{name}: not found in OwnerVille "
                                 "(tried ['RES-AT&T'])")
            return object(), name

        def _add(page, name, **kw):
            state["add_calls"].append({"name": name,
                                       "known_absent": kw.get("known_absent")})
            state["added"] = True
            return "added"

        ov.open_set_status = _open
        ov.add_sales_rep = _add
        ov.docs_row_state = lambda modal: "REQUIRED ACTION"
        ov.open_docs_portal = lambda page, modal: object()
        ov.generate_bundle = lambda tab, name, dry_run=True, **kw: None
        ov.confirm_generated = lambda tab, name: True
        ov.tick_attestations = lambda page, modal, dry_run=True: ["BG", "Drug"]
        ov.close_tab = lambda tab: None
        return ov, state

    def test_a_missing_person_is_added_then_sent(self):
        ov, state = self._ov_missing_until_added()
        rec = _Recorder()
        _run(ov, rec)
        self.assertEqual(1, len(state["add_calls"]),
                         "the missing person should have been added")
        self.assertEqual(2, state["opens"], "exactly one retry, never a loop")
        self.assertEqual([], rec.alerts,
                         "a late add is not a refusal — nobody should be paged")
        self.assertEqual(1, rec.calls[0]["sent"], "their bundle still went")

    def test_the_add_trusts_the_search_that_just_failed(self):
        """known_absent=True — open_set_status already walked RES-AT&T."""
        ov, state = self._ov_missing_until_added()
        _run(ov, _Recorder())
        self.assertTrue(state["add_calls"][0]["known_absent"])

    def test_a_refusal_that_is_not_a_miss_is_left_alone(self):
        """Only "not found in OwnerVille" triggers an add. Anything else is a
        real refusal and must not be answered by creating the person."""
        ov = _fake_ov()
        adds = []
        ov.add_sales_rep = lambda page, name, **kw: adds.append(name)

        def _open(page, name, **kw):
            raise ov.Refused(f"{name}: 3 employees match — refusing to guess")

        ov.open_set_status = _open
        rec = _Recorder()
        _run(ov, rec)
        self.assertEqual([], adds, "an ambiguous match must not add anybody")
        self.assertTrue(rec.calls[0]["refused"], "it stays a refusal")

    def test_still_refuses_when_ownerville_will_not_offer_them(self):
        """OV does not offer a rep already on the campaign, so the add refuses
        — the duplicate-onboarding-email guard. It must surface, not be
        swallowed.

        The send tick can CREATE people now (2026-09-14), which could have
        turned this guard into a duplicate-human machine. It does not, because
        new_rep.create looks the person up BY EMAIL first and returns "exists"
        for anybody already in the directory — so the create is a no-op and the
        retried add refuses again, exactly as it should. What must never happen
        is the refusal disappearing.
        """
        from automations.digi_docs import run as _run_mod
        ov = _fake_ov()

        def _open(page, name, **kw):
            raise ov.Refused(f"{name}: not found in OwnerVille "
                             "(tried ['RES-AT&T'])")

        def _add(page, name, **kw):
            raise ov.Refused(f"{name}: not in the Add Sales Rep employee list")

        ov.open_set_status = _open
        ov.add_sales_rep = _add
        rec = _Recorder()
        # create() finds them already there and returns; the add still refuses.
        with mock.patch.object(_run_mod, "_create_missing",
                               lambda ov_, page, c: True):
            _run(ov, rec)
        self.assertTrue(rec.calls[0]["refused"],
                        "a rep OwnerVille will not offer must still refuse")


class FatalStillAlerts(_NoNetwork):
    def test_session_failure_reaches_slack(self):
        """A run that dies before it starts must still say so in the channel."""
        ov = _fake_ov(session_raises=RuntimeError("browser profile locked"))
        rec = _Recorder()
        rc = _run(ov, rec)

        self.assertEqual(len(rec.calls), 1,
                         "the run threw past the Slack post — the exact bug")
        call = rec.calls[0]
        self.assertIn("browser profile locked", call["fatal"])
        self.assertEqual(call["sent"], 0)
        self.assertEqual(rc, 1, "a run that stopped early is not a success")

    def test_fatal_names_the_error_type(self):
        ov = _fake_ov(session_raises=TimeoutError("ownerville never loaded"))
        rec = _Recorder()
        _run(ov, rec)
        self.assertTrue(rec.calls[0]["fatal"].startswith("TimeoutError:"))


class QuietWeekSaysNothing(_NoNetwork):
    def test_no_fatal_no_sends_no_refusals(self):
        """Everyone already had their documents. That is not news."""
        from automations.digi_docs import slack_post

        # The real function, so the guard itself is what's under test.
        self.assertFalse(slack_post.post(0, [], [], dry_run=True))

    def test_failures_alone_get_no_summary(self):
        """They were each posted by name as they happened, so a "*0* sent"
        line under them adds nothing."""
        import io
        import contextlib
        from automations.digi_docs import slack_post
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            slack_post.post(0, ["Jose Laureano: not in OwnerVille"], [],
                            dry_run=True)
        self.assertNotIn("new starts sent", buf.getvalue())

    def test_fatal_posts_even_with_zero_counts(self):
        from automations.digi_docs import slack_post
        with mock.patch.object(slack_post, "CHANNEL", "C_TEST"):
            # dry_run prints rather than sends; the point is that the guard
            # does NOT swallow it.
            self.assertFalse(slack_post.post(0, [], [], fatal="boom",
                                             dry_run=True))


class FaultsGoToTheFaultChannel(_NoNetwork):
    """An ERROR does not belong in an office channel (Megan 2026-09-02).

    On 2026-09-02 a crashed run posted "Digi Docs — could not send @Alisson
    Rodriguez @tiff @Aimee Garibay • the run was killed before it could report —
    exit 1, see output/logs/…" into #rafs-office-recruiting-11280, @-ing three
    people over a log file on a machine they do not have. Megan: "if something is
    an error it goes into the correct channel."

    Then the 09-02 fix overcorrected, and Megan sent the other half back
    (2026-09-07: "this posted in the wrong channel — it should be in the 11280
    channel"). It had moved EVERY alert to corrections, per-person ones
    included, so "Ly Quan Milligan: not in the Add Sales Rep employee list" went
    to a room that cannot act on it while the office that can never saw it.

    The split, pinned here, is about WHO ACTS — not about severity:
      · a RUN-LEVEL FAULT (killed, exit 1, machine down) -> corrections, where
        whoever fixes Lucy 3 triages and closes it. Nobody in the office can.
      · a PER-PERSON refusal -> the office channel, in today's thread, beside
        the summary that counts it. One name a human in 11280 has to handle.
    The end-of-run SUMMARY was always office-channel and stays there."""

    def test_the_two_channels_are_different(self):
        from automations.digi_docs import slack_post
        self.assertNotEqual(slack_post.ALERT_CHANNEL, slack_post.CHANNEL)
        # The corrections channel, the standing home for the day's failures.
        self.assertEqual(slack_post.ALERT_CHANNEL, "C0BK5PRG259")
        # #rafs-office-recruiting-11280, where the work lands.
        self.assertEqual(slack_post.CHANNEL, "C0AUAS88FGW")

    def test_a_run_level_fault_posts_to_the_alert_channel_only(self):
        from automations.digi_docs import slack_post
        sent = {}

        class _C:
            def chat_postMessage(self, channel, text):
                sent["channel"] = channel
                sent["text"] = text
                return {"ok": True}

        with mock.patch.object(slack_post, "_already_alerted",
                               return_value=False), \
             mock.patch.object(slack_post, "_mark_reported", lambda: None), \
             mock.patch("automations.shared.slack_metrics_post._client",
                        return_value=_C()):
            ok = slack_post.alert_failure("the run was killed — exit 1",
                                          fault=True, dry_run=False)
        self.assertTrue(ok)
        self.assertEqual(sent["channel"], slack_post.ALERT_CHANNEL)
        self.assertNotEqual(sent["channel"], slack_post.CHANNEL)
        self.assertNotIn("<@", sent["text"], "the office is not in that room")

    def test_a_per_person_refusal_goes_to_the_office_thread(self):
        """Megan 2026-09-07. The default is the office channel, threaded under
        the day's one header — not corrections, and not top-level."""
        from automations.digi_docs import slack_post
        sent = {}

        def _reply(body, thread_ts=None, channel_id=None):
            sent["channel"] = channel_id
            sent["thread_ts"] = thread_ts
            sent["text"] = body
            return True

        class _C:
            def chat_postMessage(self, channel, text):   # must NOT be used
                sent["top_level"] = channel
                return {"ok": True}

        with mock.patch.object(slack_post, "_already_alerted",
                               return_value=False), \
             mock.patch.object(slack_post, "_mark_reported", lambda: None), \
             mock.patch.object(slack_post, "_thread_ts", lambda _smp: "1.23"), \
             mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_text_only", _reply), \
             mock.patch("automations.shared.slack_metrics_post._client",
                        return_value=_C()):
            # A REAL per-person fault. It used to be the not-in-OwnerVille
            # line, until 2026-09-14 made those silent (Megan: "there should
            # be no reporting of who isn't in OV") — but the ROUTING this test
            # exists for is unchanged, so it now pins the same rule with a
            # refusal that still speaks: our own click-path timing out.
            ok = slack_post.alert_failure(
                "Ly Quan Milligan: TimeoutError: Locator.wait_for: Timeout "
                "20000ms exceeded.",
                dry_run=False)
        self.assertTrue(ok)
        self.assertEqual(sent["channel"], slack_post.CHANNEL)
        self.assertEqual(sent["thread_ts"], "1.23")      # threaded, not a flood
        self.assertNotIn("top_level", sent)

    def test_a_failure_to_add_still_speaks(self):
        """Megan 2026-09-14, twice, and the second is not a reversal of the
        first.

        Mid-afternoon: "there should be no reporting of who isn't in OV" —
        right at the time, because the run could not do anything about those
        people, so each name was a chore for the office and fifteen of them
        buried the channel.

        After the second sweep landed: "we still need to alert in slack if
        something fails to get added" — also right, about a different thing.
        The 10:30 pass now CREATES anybody missing, so a name that still
        reaches here has survived being created AND re-added. That is the
        automation failing, not paperwork, and it has to be said out loud.
        """
        from automations.digi_docs import slack_post
        posted = {}

        def _reply(text, *, thread_ts=None, channel_id=None, **kw):
            posted["text"] = text
            return True

        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_text_only", _reply), \
             mock.patch.object(slack_post, "_already_alerted",
                               return_value=False), \
             mock.patch.object(slack_post, "_mark_reported", lambda: None), \
             mock.patch.object(slack_post, "_thread_ts", lambda _s: "1.23"):
            ok = slack_post.alert_failure(
                "Billy Garvin: created in OwnerVille, but the campaign picker "
                "has not caught up yet (not in the Add Sales Rep employee "
                "list). The send tick will add them.", dry_run=False)
        self.assertTrue(ok, "a failure to add must not be swallowed")
        self.assertIn("Billy Garvin", posted.get("text", ""))

    def test_a_per_person_refusal_still_tags_but_not_on_the_headline(self):
        """The trio stays pinged (Megan 2026-08-26) — the tags just move off
        the headline.

        "*Digi Docs — could not send* @Alisson @tiff @Aimee" over a bullet
        naming a FOURTH person reads as three people who got nothing
        (2026-09-07). Under the line they read as who should pick it up."""
        from automations.digi_docs import slack_post
        sent = {}

        def _reply(body, thread_ts=None, channel_id=None):
            sent["text"] = body
            return True

        with mock.patch.object(slack_post, "_already_alerted",
                               return_value=False), \
             mock.patch.object(slack_post, "_mark_reported", lambda: None), \
             mock.patch.object(slack_post, "_thread_ts", lambda _smp: "1.23"), \
             mock.patch.object(slack_post, "_tags", lambda: "<@U1> <@U2>"), \
             mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_text_only", _reply):
            slack_post.alert_failure("Ly Quan Milligan: not in the list",
                                     dry_run=False)
        lines = sent["text"].splitlines()
        self.assertNotIn("<@U1>", lines[0])          # not on the headline
        self.assertIn("<@U1>", sent["text"])         # but still pinged
        self.assertIn("Ly Quan Milligan", sent["text"])
        # The name has to come BEFORE the tags, or the misread is unchanged.
        self.assertLess(sent["text"].index("Ly Quan Milligan"),
                        sent["text"].index("<@U1>"))

    def test_a_failed_alert_never_takes_down_the_run(self):
        """An alert that cannot post must not raise into the caller — the run it
        is reporting on is still trying to finish."""
        from automations.digi_docs import slack_post

        class _Boom:
            def chat_postMessage(self, channel, text):
                raise RuntimeError("slack down")

        def _boom_reply(body, thread_ts=None, channel_id=None):
            raise RuntimeError("slack down")

        # THE FAILURE HAS TO COME FROM THIS TEST, NOT FROM THE GUARD. Without
        # `fault`, alert_failure takes the per-person branch -- a threaded
        # post_reply_text_only -- so the _Boom client below was never called
        # and the thing actually raising was _NoNetwork's "a test reached the
        # REAL Slack sender" assertion. The test passed on that, which made it
        # print that line on every clean run: the one message that must never
        # appear unless something is genuinely unstubbed. _thread_ts is pinned
        # too, because resolving it for real reaches the sender as well.
        with mock.patch.object(slack_post, "_already_alerted",
                               return_value=False), \
             mock.patch.object(slack_post, "_thread_ts", lambda _smp: "1.23"), \
             mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_text_only", _boom_reply), \
             mock.patch("automations.shared.slack_metrics_post._client",
                        return_value=_Boom()):
            self.assertFalse(slack_post.alert_failure("boom", dry_run=False))
            # And the fault branch, which is the one _Boom speaks for.
            self.assertFalse(slack_post.alert_failure("boom", fault=True,
                                                      dry_run=False))


class AddPhaseNeverPosts(_NoNetwork):
    def test_add_only_is_not_a_send(self):
        """--add-only mails nobody, so it must not announce a send."""
        class AddArgs(_Args):
            add_only = True
            send_only = False

        ov = _fake_ov()
        rec = _Recorder()
        _run(ov, rec, AddArgs())
        self.assertEqual(rec.calls, [],
                         "the add phase posted to Slack off an empty result")



class StartTimeReading(unittest.TestCase):
    """The column is PLAIN TEXT with no meridiem — checked against the live
    8.24 tab, where even the unformatted read returns the string '1:00'. So
    these cases are the whole basis on which a contract lands at the right
    hour."""

    def _t(self, text):
        from automations.digi_docs import roster
        return roster.parse_start_time(text)

    def test_the_tab_as_it_actually_reads(self):
        import datetime as dt
        # Exactly the values sitting on D2D OBCL 8.24 today.
        self.assertEqual(self._t("1:00"), dt.time(13, 0))
        self.assertEqual(self._t("12:30"), dt.time(12, 30))
        self.assertEqual(self._t("1:30"), dt.time(13, 30))

    def test_a_morning_start_stays_morning(self):
        import datetime as dt
        self.assertEqual(self._t("8:00"), dt.time(8, 0))
        self.assertEqual(self._t("11:45"), dt.time(11, 45))

    def test_explicit_beats_the_rule(self):
        import datetime as dt
        self.assertEqual(self._t("9:30 am"), dt.time(9, 30))
        self.assertEqual(self._t("1:00 PM"), dt.time(13, 0))
        self.assertEqual(self._t("13:00"), dt.time(13, 0))
        self.assertEqual(self._t("12:00 am"), dt.time(0, 0))

    def test_unreadable_is_none_not_a_guess(self):
        for bad in ("", "   ", "noon", "TBD", "1:99", "25:00", "-"):
            self.assertIsNone(self._t(bad), f"{bad!r} should refuse, not guess")


class DueNowWindow(unittest.TestCase):
    def _cand(self, start):
        from automations.digi_docs import roster
        c = roster.Candidate(person=types.SimpleNamespace(
            name="Dana Reyes", row=7, skip_reason="", eligible=True))
        c.start_time = start
        return c

    def test_rafs_office_sends_forty_five_minutes_before(self):
        """Megan 2026-12-14: 45 min ahead "just for Raf" -- Alphalete's own
        office (no --office, what Lucy 3 runs) and his ECO key alike."""
        import datetime as dt
        from automations.digi_docs import roster
        self.assertEqual(roster.send_due_at(self._cand("1:00")), dt.time(12, 15))
        self.assertEqual(roster.send_due_at(self._cand("12:30")),
                         dt.time(11, 45))
        self.assertEqual(roster.send_due_at(self._cand("12:00"), "raf"),
                         dt.time(11, 15))

    def test_every_other_office_still_sends_thirty_minutes_before(self):
        import datetime as dt
        from automations.digi_docs import roster
        self.assertEqual(roster.send_due_at(self._cand("1:00"), "omar"),
                         dt.time(12, 30))
        self.assertEqual(roster.send_due_at(self._cand("12:30"), "omar"),
                         dt.time(12, 0))

    def test_not_yet_at_noon_due_by_quarter_past(self):
        import datetime as dt
        from automations.digi_docs import roster
        one_oclock = [self._cand("1:00")]
        due, not_yet, _ = roster.due_now(
            one_oclock, now=dt.datetime(2026, 8, 31, 12, 14))
        self.assertEqual((len(due), len(not_yet)), (0, 1))
        due, not_yet, _ = roster.due_now(
            one_oclock, now=dt.datetime(2026, 8, 31, 12, 15))
        self.assertEqual((len(due), len(not_yet)), (1, 0))

    def test_a_missed_slot_still_sends(self):
        """The machine being busy at 12:30 must not mean they never get sent."""
        import datetime as dt
        from automations.digi_docs import roster
        due, _, _ = roster.due_now([self._cand("1:00")],
                                   now=dt.datetime(2026, 8, 31, 14, 5))
        self.assertEqual(len(due), 1)

    def test_no_readable_time_is_held_back(self):
        import datetime as dt
        from automations.digi_docs import roster
        due, not_yet, no_time = roster.due_now(
            [self._cand("")], now=dt.datetime(2026, 8, 31, 23, 0))
        self.assertEqual((len(due), len(not_yet), len(no_time)), (0, 0, 1))


class TagsOnlyWhenSomeoneMustAct(_NoNetwork):
    """Alisson / Tiff / Aimee get @-tagged so a failure gets picked up fast
    (Megan 2026-08-26). The risk is the opposite one: tag them on every clean
    Monday and the mention stops meaning anything by the third week."""

    def _body(self, *a, **kw):
        import io
        import contextlib
        from automations.digi_docs import slack_post
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            slack_post.post(*a, dry_run=True, **kw)
        return buf.getvalue()

    def test_clean_run_tags_nobody(self):
        self.assertNotIn("<@", self._body(6, [], []))

    def test_a_refusal_tags_all_three_on_the_immediate_alert(self):
        """The tags belong on the message that fires the moment it fails —
        that is the one somebody has to act on. The end-of-run summary counts
        them instead, so nobody is pinged twice for one problem."""
        import io
        import contextlib
        from automations.digi_docs import config, slack_post
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            slack_post.alert_failure("Jose Laureano: not found in OwnerVille",
                                     dry_run=True)
        body = buf.getvalue()
        for name, uid in config.ESCALATE_ON_FAILURE:
            self.assertIn(f"<@{uid}>", body, f"{name} was not tagged")

    def test_the_summary_does_not_ping_them_again(self):
        body = self._body(5, ["Jose Laureano: not found in OwnerVille"], [])
        self.assertNotIn("<@", body)

    def test_a_stopped_run_tags_all_three(self):
        from automations.digi_docs import config
        body = self._body(0, [], [], fatal="RuntimeError: session did not open")
        for _name, uid in config.ESCALATE_ON_FAILURE:
            self.assertIn(f"<@{uid}>", body)

    def test_tagged_by_id_never_by_handle(self):
        """A display-name change turns an @handle into plain text."""
        from automations.digi_docs import config
        for name, uid in config.ESCALATE_ON_FAILURE:
            self.assertTrue(uid.startswith("U"), f"{name}: {uid!r} isn't a user id")


class FailuresAlertImmediately(_NoNetwork):
    """Megan 2026-08-26: "if anything fails it needs to alert right away."

    A send goes 30 minutes before that person starts, so a failure sitting in
    an end-of-run summary eats the window somebody has to fix it in."""

    def test_a_refusal_alerts_before_the_run_ends(self):
        import automations.digi_docs as _pkg
        from automations.digi_docs import run as R
        posted = []
        slack = types.ModuleType("automations.digi_docs.slack_post")
        slack.alert_failure = lambda line, dry_run=True: posted.append(line)
        refused = []
        # THE PACKAGE ATTRIBUTE, NOT JUST sys.modules -- see the module
        # docstring. Alone, the sys.modules patch held only while this test ran
        # by itself: it is alphabetically first in the class, so nothing had
        # imported slack_post yet and the import fell back to sys.modules. In
        # a full suite a neighbour imports it first, the attribute is bound to
        # the real module, and _refuse's `from automations.digi_docs import
        # slack_post` got the REAL alert_failure -- which reached the sender
        # that _NoNetwork guards, and the guard is the only reason we saw it.
        with mock.patch.dict(sys.modules,
                             {"automations.digi_docs.slack_post": slack}), \
             mock.patch.object(_pkg, "slack_post", slack, create=True):
            R._refuse(refused, "Jose Laureano: not found", dry=False)
        self.assertEqual(posted, ["Jose Laureano: not found"])
        self.assertEqual(refused, ["Jose Laureano: not found"])

    def test_an_alert_that_fails_does_not_take_the_run_down(self):
        import automations.digi_docs as _pkg
        from automations.digi_docs import run as R

        def boom(*a, **k):
            raise RuntimeError("slack is down")

        slack = types.ModuleType("automations.digi_docs.slack_post")
        slack.alert_failure = boom
        refused = []
        # Same two patches as above, and here the missing one hid the test
        # rather than failing it: with the real alert_failure in place nothing
        # raised "slack is down", so _refuse's except never ran and this
        # asserted only that a refusal gets recorded -- which it does either
        # way. A test that cannot fail is worse than one that does.
        with mock.patch.dict(sys.modules,
                             {"automations.digi_docs.slack_post": slack}), \
             mock.patch.object(_pkg, "slack_post", slack, create=True):
            R._refuse(refused, "Dana Reyes: no readable Start Time", dry=False)
        self.assertEqual(len(refused), 1, "the failure must still be recorded")

    def test_the_summary_never_mentions_them_again(self):
        """Each failure was posted by name above. Repeating it — even as a
        count — is a line that tells the reader nothing new."""
        import io
        import contextlib
        from automations.digi_docs import slack_post
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            slack_post.post(5, ["Jose Laureano: not found in OwnerVille"], [],
                            dry_run=True)
        body = buf.getvalue()
        self.assertNotIn("Needs doing by hand", body)
        self.assertNotIn("Jose Laureano", body)

    def test_the_marker_only_describes_this_run(self):
        import os
        from automations.digi_docs import slack_post
        slack_post._mark_reported()
        self.assertTrue(os.path.exists(slack_post.REPORTED_MARKER))
        slack_post.clear_reported()
        self.assertFalse(os.path.exists(slack_post.REPORTED_MARKER),
                         "a stale marker would silence the wrapper's "
                         "last-resort alert on the NEXT run")


class FiresOnTheChartDate(_NoNetwork):
    """Megan 2026-08-26: "we need to have it run on any date listed on one of
    the new start charts. Right now it just happens to be mondays."

    The charts on Raf's tab are dated for Mondays, so a weekday-pinned schedule
    looked right for as long as that held. It is the DATE ROW above a chart
    that decides."""

    def _cands(self, *dates):
        import datetime as dt
        from automations.digi_docs import roster
        out = []
        for i, d in enumerate(dates):
            c = roster.Candidate(person=types.SimpleNamespace(
                name=f"Person {i}", row=i + 3, skip_reason="", eligible=True))
            c.chart_date = d
            out.append(c)
        return out

    def test_only_todays_chart(self):
        import datetime as dt
        from automations.digi_docs import roster
        mon, wed = dt.date(2026, 8, 31), dt.date(2026, 9, 2)
        cands = self._cands(mon, wed, wed)
        self.assertEqual(len(roster.starting_today(cands, today=wed)), 2)
        self.assertEqual(len(roster.starting_today(cands, today=mon)), 1)

    def test_a_wednesday_chart_sends_on_wednesday(self):
        import datetime as dt
        from automations.digi_docs import roster
        wed = dt.date(2026, 9, 2)
        self.assertEqual(wed.weekday(), 2, "sanity: that is a Wednesday")
        self.assertEqual(len(roster.starting_today(self._cands(wed),
                                                   today=wed)), 1)

    def test_an_undated_chart_sends_nobody(self):
        """Could be any day. Sending on the wrong one is worse than not
        sending, which somebody notices."""
        import datetime as dt
        from automations.digi_docs import roster
        self.assertEqual(
            roster.starting_today(self._cands(None),
                                  today=dt.date(2026, 8, 31)), [])

    def test_the_date_comes_from_the_chart_not_the_tab_title(self):
        """A tab holds several charts and they can carry different dates —
        Monday's second chart is the late adds."""
        import datetime as dt
        from automations.digi_docs import roster
        from automations.shared import obcl_charts as oc
        values = [
            ["8/31/2026", "", "", ""],
            ["#", "Name", "Last Name", "Start Time"],
            ["1", "Ana", "Diaz", "1:00"],
            ["", "", "", ""],
            ["9/2/2026", "", "", ""],
            ["2", "Ben", "Cole", "1:00"],
        ]
        charts = oc.find_charts(values)
        got = [oc.chart_date(c, "D2D OBCL 8.31") for c in charts]
        self.assertEqual(got, [dt.date(2026, 8, 31), dt.date(2026, 9, 2)])


class NotLiveUntilMonday(_NoNetwork):
    """Megan 2026-08-26: "we can't take this live until next mon." A date in
    code rather than uninstalling the agents — an uninstalled agent needs
    somebody to remember Monday morning, and if they forget, nobody gets their
    documents and there is no signal at all."""

    def _on(self, day):
        import datetime as dt
        from unittest import mock as m
        from automations.digi_docs import run as R

        class FakeDate(dt.date):
            @classmethod
            def today(cls):
                return dt.date.fromisoformat(day)

        with m.patch.object(dt, "date", FakeDate):
            return R._not_live_yet()

    def test_blocked_before_the_date(self):
        self.assertIn("not live until", self._on("2026-08-26"))
        self.assertIn("not live until", self._on("2026-08-30"))

    def test_live_on_the_day_and_after(self):
        self.assertEqual(self._on("2026-08-31"), "")
        self.assertEqual(self._on("2026-09-07"), "")

    def test_a_blocked_live_run_becomes_a_dry_run_not_a_failure(self):
        """It must still read the tab and say who it WOULD send to. Failing
        instead would light the Hub card red every day until Monday, which
        teaches everyone to ignore it."""
        from automations.digi_docs import run as R
        ov = _fake_ov()
        rec = _Recorder()
        rc = _run(ov, rec)
        self.assertEqual(rc, 0)

    def test_removing_the_setting_goes_live(self):
        from unittest import mock as m
        from automations.digi_docs import config, run as R
        with m.patch.object(config, "GO_LIVE_ON", ""):
            self.assertEqual(R._not_live_yet(), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)


class EmployeeIdPickTest(unittest.TestCase):
    """When the name cannot separate two people, the id has to.

    2026-08-31: the directory held two Nathan Sanchez — different people,
    different emails, four weeks apart in start date — and the Add Sales Rep
    dropdown renders both as the identical string "Nathan Sanchez". The add
    refused, correctly, and the new start went un-added until a human said
    which record was his.

    The refusal is the safe half and must stay. This is the other half: a way
    to answer it. An id that matches nothing, or matches two, is still a
    refusal — never a quiet fall back to the ambiguous name, which is the one
    outcome that mails a contract to the wrong person.
    """

    def _picker(self, labels, values):
        class _Opt:
            def __init__(self, v): self._v = v
            def get_attribute(self, _): return self._v

        class _Opts:
            def __init__(self, labels, values):
                self._l, self._v = labels, values
            def all_inner_texts(self): return list(self._l)
            def nth(self, i): return _Opt(self._v[i])

        class _Picker:
            def __init__(self, labels, values):
                self._opts = _Opts(labels, values)
                self.picked = None
            def locator(self, _): return self._opts
            def select_option(self, **kw): self.picked = kw
        return _Picker(labels, values)

    def test_the_id_picks_the_right_twin(self):
        from automations.digi_docs import ownerville as ov
        p = self._picker(["Nathan Sanchez", "Nathan Sanchez"],
                         ["9401912", "9447431"])
        ov._select_person(p, "Nathan Sanchez", employee_id="9447431")
        self.assertEqual({"index": 1}, p.picked)

    def test_two_twins_and_no_id_is_still_a_refusal(self):
        from automations.digi_docs import ownerville as ov
        p = self._picker(["Nathan Sanchez", "Nathan Sanchez"],
                         ["9401912", "9447431"])
        with self.assertRaises(ov.Refused) as cm:
            ov._select_person(p, "Nathan Sanchez")
        # Asserting the BEHAVIOUR, not the sentence: two options rendering the
        # identical string is the one case the page can tell us nothing about,
        # so the refusal has to send the reader to --employee-id. The wording
        # changed 2026-09-14 when an EXACT single match stopped being treated
        # as an ambiguity (Juliet vs Julian shared the first four letters);
        # these twins are the case that still, correctly, refuses.
        self.assertIn("employee id", str(cm.exception))
        self.assertIsNone(p.picked)

    def test_an_exact_name_beats_a_first_four_letters_collision(self):
        """Megan 2026-09-14, holding up the dropdown: "1 is juliet 1 is
        julian". The rule matches the surname plus the first FOUR letters of
        the first name, and "juli" opens both — so a name spelled exactly right
        in the list was refused as an ambiguity, and somebody was asked for an
        employee id that was never needed."""
        from automations.digi_docs import ownerville as ov
        p = self._picker(["Julian Rodriguez", "Juliet Rodriguez"],
                         ["9401912", "9447431"])
        ov._select_person(p, "Juliet Rodriguez")
        self.assertEqual({"label": "Juliet Rodriguez"}, p.picked)

    def test_the_exact_match_still_normalises(self):
        """An accent or an apostrophe is spelling, not a different person."""
        from automations.digi_docs import ownerville as ov
        p = self._picker(["Abel Quinones", "Bo Diaz"], ["1", "2"])
        ov._select_person(p, "Abel Quiñones")
        self.assertEqual({"label": "Abel Quinones"}, p.picked)

    def test_an_id_that_matches_nothing_refuses_rather_than_falls_back(self):
        from automations.digi_docs import ownerville as ov
        p = self._picker(["Nathan Sanchez", "Nathan Sanchez"],
                         ["9401912", "9447431"])
        with self.assertRaises(ov.Refused) as cm:
            ov._select_person(p, "Nathan Sanchez", employee_id="1234567")
        self.assertIn("not in the Add Sales Rep list", str(cm.exception))
        self.assertIsNone(p.picked)

    def test_one_match_by_name_still_works_without_an_id(self):
        from automations.digi_docs import ownerville as ov
        p = self._picker(["Ana Lopez", "Bo Diaz"], ["1", "2"])
        ov._select_person(p, "Bo Diaz")
        self.assertEqual({"label": "Bo Diaz"}, p.picked)

    def test_a_one_letter_last_name_picks_nobody(self):
        """2026-12-22: "n" is inside most names, and this pick mails a
        contract. It has to refuse, not take the one name that has an n."""
        from automations.digi_docs import ownerville as ov
        p = self._picker(["Samson Hanley", "Bo Diaz"], ["1", "2"])
        with self.assertRaises(ov.Refused):
            ov._select_person(p, "Sam n")
        self.assertIsNone(p.picked)


class AttestationFailureIsNotAFailedSendTest(_NoNetwork):
    """generate_bundle IS the send. Anything after it failing is not.

    2026-08-31: the DRUG TEST section stopped expanding, tick_attestations
    timed out, and the generic handler reported twelve people as
    "Digi Docs — could not send". All twelve had their documents: the log shows
    twelve Generate Bundle clicks and the success banner passed each time. The
    cost of that mislabelling was nearly a re-run, and reading the channel it
    was impossible to tell delivery from bookkeeping.
    """

    def _run_one(self, tick_raises):
        from automations.digi_docs import run as _run

        class _OV:
            Refused = RuntimeError
            config = type("c", (), {"DOCS_NEEDED_STATE": "REQUIRED ACTION"})

            def open_set_status(self, page, name):
                return object(), name

            def docs_row_state(self, modal):
                return "REQUIRED ACTION"

            def open_docs_portal(self, page, modal):
                return type("T", (), {"close": lambda s: None})()

            def generate_bundle(self, tab, name, dry_run=True, **kw):
                return None

            def confirm_generated(self, tab, name):
                return True

            def tick_attestations(self, page, modal, dry_run=True):
                if tick_raises:
                    raise TimeoutError("Locator.wait_for: Timeout 15000ms exceeded.")
                return ["a box"]

        import contextlib
        import automations.digi_docs as _pkg
        done, refused = [], []
        person = type("C", (), {"name": "Bianca Mendez"})()
        # _refuse does `from automations.digi_docs import slack_post`. Letting
        # that resolve for real posts a live alert naming a real person off a
        # unit test — it did, on 2026-08-31, and the message had to be deleted
        # out of the channel. Stub BOTH the sys.modules entry and the package
        # attribute, because binding the real module on the package is also
        # what broke the sibling test's patch.
        stub = types.ModuleType("automations.digi_docs.slack_post")
        stub.alert_failure = lambda line, dry_run=True: None
        with mock.patch.dict(
                sys.modules, {"automations.digi_docs.slack_post": stub}), \
             mock.patch.object(_pkg, "slack_post", stub, create=True):
            _run._work(_OV(), page_ctx=contextlib.nullcontext(object()),
                       do_add=False, do_send=True, send=[person], add_list=[],
                       dry=False, added=[], done=done, refused=refused)
        return done, refused

    def test_a_sent_bundle_is_tinted_even_when_attestations_fail(self):
        """Megan 2026-08-31: "no cells are turned green for those the digi doc
        bundle sent to". The banner confirms the bundle generated and
        generating IS the send, so the cell must say sent. A blank cell reads
        as never-sent and sends somebody hunting for a bundle already gone."""
        done, refused = self._run_one(tick_raises=True)
        self.assertEqual(1, len(done))
        self.assertEqual("Bianca Mendez", done[0][0])
        self.assertEqual([], done[0][2], "no boxes were ticked")

    def test_the_alert_says_sent_and_that_no_re_send_is_needed(self):
        _, refused = self._run_one(tick_raises=True)
        self.assertEqual(1, len(refused))
        self.assertIn("bundle SENT", refused[0])
        self.assertIn("does NOT need a re-send", refused[0])

    def test_a_clean_run_is_unchanged(self):
        done, refused = self._run_one(tick_raises=False)
        self.assertEqual([], refused)
        self.assertEqual(["a box"], done[0][2])


class UnrecognisedDocsStateIsLoudTest(_NoNetwork):
    """PENDING made people invisible. Only "finished" may be silent.

    2026-08-31: the check was "REQUIRED ACTION or skip", so any other state
    meant no send, no retry and no alert — on every run, forever. A cohort sat
    in PENDING all morning while each run walked past them without a word, and
    the only reason anyone noticed was Megan opening OwnerVille by hand.

    COMPLETED is genuinely finished and stays quiet. Everything else is
    reported, because this code cannot tell whether PENDING means "packet out,
    awaiting signature" or "started and never delivered" — and a state it
    cannot interpret is the last thing that should pass silently.
    """

    def _send_one(self, state):
        import contextlib
        import automations.digi_docs as _pkg
        from automations.digi_docs import config as _cfg, run as _run

        class _OV:
            Refused = RuntimeError
            config = _cfg

            def open_set_status(self, page, name):
                return object(), name

            def docs_row_state(self, modal):
                return state

        stub = types.ModuleType("automations.digi_docs.slack_post")
        stub.alert_failure = lambda line, dry_run=True: None
        done, refused = [], []
        person = type("C", (), {"name": "Brittany Brandon"})()
        with mock.patch.dict(
                sys.modules, {"automations.digi_docs.slack_post": stub}), \
             mock.patch.object(_pkg, "slack_post", stub, create=True):
            _run._work(_OV(), page_ctx=contextlib.nullcontext(object()),
                       do_add=False, do_send=True, send=[person], add_list=[],
                       dry=False, added=[], done=done, refused=refused)
        return refused

    def test_pending_is_reported_but_never_re_sent(self):
        """PENDING is ambiguous, and the record proves it both ways.

        The 08-31 note asked for a falsification: "the tell would be somebody
        sitting in PENDING with no documents in OwnerVille." That arrived —
        Ashari Evans, Miguel Rodríguez Tapia, Jayla Callier, Lurabeth Cottle,
        all PENDING with nothing sent, all done by hand.

        But the opposite case is just as real: Ossaid Abusroor was generated at
        12:03 (success banner, 4 boxes) and read PENDING at 12:36. Generating
        LEAVES the row in PENDING.

        So the row cannot distinguish "packet out" from "never sent", and the
        tie goes to the irreversible side: never re-send. PENDING is reported
        instead, so nobody is invisible and nobody is mailed twice. The real
        discriminator would be whether a bundle exists in the portal."""
        from automations.digi_docs import config
        self.assertNotIn("PENDING", config.DOCS_DONE_STATES)
        self.assertNotIn("PENDING", config.DOCS_SENDABLE_STATES)
        self.assertEqual(1, len(self._send_one("PENDING")),
                         "PENDING must be reported, not silently skipped")

    def test_completed_stays_quiet(self):
        # noqa: kept alongside the PENDING case above
        self.assertEqual([], self._send_one("COMPLETED"))

    def test_an_unreadable_state_is_reported_too(self):
        refused = self._send_one("")
        self.assertEqual(1, len(refused))
        self.assertIn("unreadable", refused[0])

    def test_a_state_nobody_has_seen_before_is_reported(self):
        refused = self._send_one("ON HOLD")
        self.assertEqual(1, len(refused))
        self.assertIn("ON HOLD", refused[0])


class PendingAsksTheRowNotTheChipTest(_NoNetwork):
    """2026-10-05: five PENDING people sat in the corrections thread as "needs
    a person" because the chip cannot say whether a bundle went. The opened row
    can ("Digital doc not yet generated."), so PENDING is decided by that:

      row says not generated -> send
      row open, no such line -> a bundle exists: darker green, no alert
      row will not open      -> reported as before, never sent on a guess
    """

    def _send_one(self, gen):
        import contextlib
        import automations.digi_docs as _pkg
        from automations.digi_docs import config as _cfg, run as _run
        calls = {"generated": 0, "tints": []}

        class _OV:
            Refused = RuntimeError
            config = _cfg

            def open_set_status(self, page, name):
                return object(), name

            def docs_row_state(self, modal):
                return "PENDING"

            def docs_generated(self, modal, page):
                return gen, "ONBOARDING DOCUMENTS PENDING ..."

            def open_docs_portal(self, page, modal):
                return type("T", (), {"close": lambda s: None})()

            def generate_bundle(self, tab, name, dry_run=True, **kw):
                calls["generated"] += 1

            def confirm_generated(self, tab, name):
                return True

            def tick_attestations(self, page, modal, dry_run=True):
                return ["a box"]

        stub = types.ModuleType("automations.digi_docs.slack_post")
        stub.alert_failure = lambda line, dry_run=True: None
        done, refused = [], []
        person = type("C", (), {"name": "Dolores Salgado"})()
        with mock.patch.dict(
                sys.modules, {"automations.digi_docs.slack_post": stub}), \
             mock.patch.object(_pkg, "slack_post", stub, create=True), \
             mock.patch.object(_run, "_record_sent", lambda n: None), \
             mock.patch.object(_run, "_sent_today", lambda: set()), \
             mock.patch.object(_run, "_tint_now",
                               lambda ws, c, dry, color=None:
                               calls["tints"].append(color)):
            _run._work(_OV(), page_ctx=contextlib.nullcontext(object()),
                       do_add=False, do_send=True, send=[person], add_list=[],
                       dry=False, added=[], done=done, refused=refused)
        return calls, done, refused

    def test_not_generated_is_sent(self):
        calls, done, refused = self._send_one(False)
        self.assertEqual(1, calls["generated"])
        self.assertEqual(1, len(done))
        self.assertEqual([], refused)

    def test_an_existing_bundle_is_never_re_sent_and_not_alerted(self):
        from automations.digi_docs import mark
        calls, done, refused = self._send_one(True)
        self.assertEqual(0, calls["generated"])
        self.assertEqual([], done)
        self.assertEqual([], refused)
        self.assertEqual([mark.PENDING_GREEN], calls["tints"])

    def test_a_row_that_will_not_open_is_reported_not_sent(self):
        calls, done, refused = self._send_one(None)
        self.assertEqual(0, calls["generated"])
        self.assertEqual(1, len(refused))
        self.assertIn("PENDING", refused[0])


class FastAddOnlyTrustsAProvenRosterTest(_NoNetwork):
    """One roster read is the speed-up; PROVING it is the safety.

    2026-08-31, in order: the add ran a whole-site search per person (~2 min
    each, two runs died on their timeout partway); the first roster read fixed
    that by reading ONE page per campaign and reporting 29 real people as
    missing; and then Megan found that adding a rep MAILS them their onboarding
    email. So a partial read is not a cosmetic bug — "absent" being wrong is a
    duplicate welcome to a real person.

    Hence: trust the roster only when it proved complete, and otherwise fall
    all the way back to asking per person.
    """

    def _add(self, roster, complete):
        import contextlib
        import automations.digi_docs as _pkg
        from automations.digi_docs import ownerville as _real, run as _run

        class _OV:
            Refused = RuntimeError
            present = staticmethod(_real.present)

            def __init__(s):
                s.asked, s.known_absent_flags = [], []

            def snapshot(s, page, **kw):
                return roster, complete

            def add_sales_rep(s, page, name, *, dry_run=True, employee_id=None,
                              known_absent=False, **kw):
                s.asked.append(name)
                s.known_absent_flags.append(known_absent)
                return "added"

        ov = _OV()
        stub = types.ModuleType("automations.digi_docs.slack_post")
        stub.alert_failure = lambda line, dry_run=True: None
        people = [type("C", (), {"name": n})()
                  for n in ("Ana Lopez", "Bo Diaz")]
        with mock.patch.dict(
                sys.modules, {"automations.digi_docs.slack_post": stub}), \
             mock.patch.object(_pkg, "slack_post", stub, create=True):
            _run._work(ov, page_ctx=contextlib.nullcontext(object()),
                       do_add=True, do_send=False, send=[], add_list=people,
                       dry=False, added=[], done=[], refused=[])
        return ov

    def test_the_whole_list_read_is_not_even_attempted(self):
        """2026-09-21: View Progress is server-side, so a whole-list read
        can never prove itself (roster_probe). Even a roster that CLAIMS to be
        complete is not asked for -- every person goes through the
        per-person path that works, and nobody is assumed absent."""
        ov = self._add({"1 ana lopez rep"}, True)
        self.assertEqual(["Ana Lopez", "Bo Diaz"], ov.asked)
        self.assertFalse(any(ov.known_absent_flags))

    def test_an_incomplete_roster_is_not_trusted_at_all(self):
        """Even though Ana is in it — a read that could not prove itself must
        not decide who is absent, because absent means MAIL THEM."""
        ov = self._add({"1 ana lopez rep"}, False)
        self.assertEqual(["Ana Lopez", "Bo Diaz"], ov.asked)
        self.assertFalse(any(ov.known_absent_flags))

    def test_an_empty_roster_falls_back_rather_than_adding_everyone(self):
        ov = self._add(set(), True)
        self.assertEqual(["Ana Lopez", "Bo Diaz"], ov.asked)
        self.assertFalse(any(ov.known_absent_flags),
                         "empty means unread, never 'nobody is here'")


class PendingIsNeitherDoneNorSendable(_NoNetwork):
    """PENDING is ambiguous, so it is REPORTED and never re-sent.

    Two facts, both from 2026-09-07, and they point opposite ways:

      · Megan's four — Ashari Evans, Miguel Rodriguez Tapia, Jayla Callier,
        Lurabeth Cottle — sat in PENDING with NO documents. She sent them by
        hand: "All were NOT sent digital docs and should have been."
      · Ossaid Abusroor was generated at 12:03 (success banner, 4 boxes) and
        read "skipped - Onboarding Documents is PENDING" at 12:36.

    So generating LEAVES the row in PENDING, and the row cannot tell "packet
    out" from "never sent". Sending on PENDING would have re-generated for
    everyone already sent, every five minutes, every day - and generating IS
    the send.

    The resolution: not sendable (no duplicates) and not "done" either (nobody
    invisible). It lands in the reported branch and gets named in the summary
    for a human to settle."""

    def _ov_in_state(self, state):
        ov = _fake_ov()
        ov.open_set_status = lambda page, name, **k: (object(), name)
        ov.docs_row_state = lambda modal: state
        ov.open_docs_portal = lambda page, modal: object()
        ov.generate_bundle = lambda tab, name, dry_run=True, **kw: None
        ov.confirm_generated = lambda tab, name: True
        ov.tick_attestations = lambda page, modal, dry_run=True: ["BG"]
        ov.close_tab = lambda tab: None
        ov.config = types.SimpleNamespace(
            DOCS_NEEDED_STATE="REQUIRED ACTION",
            DOCS_DONE_STATES=("COMPLETED",),
            DOCS_SENDABLE_STATES=("REQUIRED ACTION",))
        return ov

    def test_pending_is_never_sent(self):
        """The duplicate-contract guard. This is the one that matters."""
        rec = _Recorder()
        _run(self._ov_in_state("PENDING"), rec)
        self.assertEqual(0, rec.calls[0]["sent"] if rec.calls else 0,
                         "PENDING must never generate a second bundle")

    def test_pending_is_still_reported(self):
        """Not sent, but never silent - that was the 08-31 harm."""
        rec = _Recorder()
        _run(self._ov_in_state("PENDING"), rec)
        self.assertTrue(any("PENDING" in r for r in rec.calls[0]["refused"]),
                        "a PENDING person must be named, not walked past")

    def test_required_action_still_sends(self):
        rec = _Recorder()
        _run(self._ov_in_state("REQUIRED ACTION"), rec)
        self.assertEqual(1, rec.calls[0]["sent"])

    def test_completed_stays_quiet(self):
        rec = _Recorder()
        _run(self._ov_in_state("COMPLETED"), rec)
        self.assertEqual([], rec.calls[0]["refused"] if rec.calls else [],
                         "a finished person owes nothing and says nothing")

    def test_the_config_agrees(self):
        from automations.digi_docs import config
        self.assertNotIn("PENDING", config.DOCS_DONE_STATES)
        self.assertNotIn("PENDING", config.DOCS_SENDABLE_STATES)


def _raise(msg):
    raise RuntimeError(msg)


class TheSecondSweepCreatesMissingPeople(unittest.TestCase):
    """Megan 2026-09-14: "that 11am needs a 2nd sweep to add the missing people
    and then they will get sent on time."

    On 9/14 fifteen of forty-eight new starts had no OwnerVille employee record
    at all, so the campaign picker could not offer them and the add pass simply
    refused. Nobody found out until each person's bundle came due, thirty
    minutes before they walked in. Creating the record is the step that was
    missing, and it belongs INSIDE the 11:00 pass — a separate job afterwards
    is a second thing that can fail to run, and the whole point is that the
    person exists before their own send comes round.
    """

    def _run_add(self, *, refusal, creates=True, dry=False,
                 create_raises=None):
        import contextlib
        import automations.digi_docs as _pkg
        from automations.digi_docs import run as _run

        calls = {"add": 0, "created": []}

        class _OV:
            Refused = RuntimeError
            config = types.SimpleNamespace(VIEW_PROGRESS_P=201)

            def snapshot(s, page, **kw):
                return set(), False          # never trusted → per-person path

            def present(s, roster, name):
                return False

            def add_sales_rep(s, page, name, **kw):
                calls["add"] += 1
                if calls["add"] == 1:
                    raise _OV.Refused(refusal)
                return "added"

        ov = _OV()
        stub = types.ModuleType("automations.digi_docs.slack_post")
        stub.alert_failure = lambda line, dry_run=True: None
        people = [type("C", (), {"name": "Billy Garvin",
                                 "person": object()})()]
        added, refused = [], []
        with mock.patch.dict(
                sys.modules, {"automations.digi_docs.slack_post": stub}), \
             mock.patch.object(_pkg, "slack_post", stub, create=True), \
             mock.patch.object(_run, "_create_missing",
                               lambda ov_, page, c: (
                                   calls["created"].append(c.name)
                                   or (_raise(create_raises) if create_raises
                                       else creates))):
            _run._work(ov, page_ctx=contextlib.nullcontext(object()),
                       do_add=True, do_send=False, send=[], add_list=people,
                       dry=dry, added=added, done=[], refused=refused)
        return calls, added, refused

    def test_a_person_with_no_record_is_created_then_added(self):
        calls, added, refused = self._run_add(
            refusal="Billy Garvin: not in the Add Sales Rep employee list "
                    "(saw 584 option(s); 0 share the surname 'garvin')")
        self.assertEqual(["Billy Garvin"], calls["created"])
        self.assertEqual(["Billy Garvin"], added,
                         "created, then added on the retry — not left refused")
        self.assertEqual([], refused)

    def test_any_other_refusal_is_not_a_reason_to_create_anybody(self):
        """Two people sharing a name, a dead session, a timeout — none of those
        mean the person is absent, and creating on one would make a duplicate
        human. Only the picker saying it has no such employee does."""
        calls, added, refused = self._run_add(
            refusal="Juliet Rodriguez: 2 employees are spelled EXACTLY this way")
        self.assertEqual([], calls["created"])
        self.assertEqual([], added)
        self.assertEqual(1, len(refused))

    def test_a_dry_run_creates_nobody(self):
        """Creating mails the person their account. --dry-run must never."""
        calls, added, refused = self._run_add(
            refusal="Billy Garvin: not in the Add Sales Rep employee list",
            dry=True)
        self.assertEqual([], calls["created"])

    def test_a_creation_that_fails_reports_the_creation_not_the_symptom(self):
        """Megan: "the not being in the add sales rep employee list shouldn't
        happen as you should add them." Once we act on that sentence it is the
        trigger, not the outcome — re-printing it describes a step we have
        since taken and sends somebody to add a person who may already exist.
        """
        calls, added, refused = self._run_add(
            refusal="Billy Garvin: not in the Add Sales Rep employee list",
            create_raises="Billy Garvin could not be created in OwnerVille — "
                          "the form would not accept them. Add them by hand "
                          "under Sales Reps → + Add Sales Rep.")
        self.assertEqual([], added)
        self.assertEqual(1, len(refused))
        self.assertNotIn("not in the Add Sales Rep", refused[0])
        self.assertIn("could not be created in OwnerVille", refused[0])
        self.assertIn("Add them by hand", refused[0],
                      "a failure has to say what the reader should do")


class TheAddPassSaysItOnce(unittest.TestCase):
    """Megan 2026-09-14: "it should alert #/# added to OV and will be send digi
    docs 30min prior to start time or something like that."

    The question anybody has at 10:30 is whether this morning's people are
    getting their documents. A count answers it in one glance; the names only
    matter for whoever did not make it. Per-person alerts on the way through
    would rebuild the flood this replaces — fifteen names, thirty-six posts,
    the same three people tagged on every one.
    """

    def test_a_clean_pass_still_posts_its_count(self):
        """Unlike most of this report, silence is NOT the clean outcome here.
        The count confirms the morning is handled — and that is what makes its
        absence meaningful: no post at 10:30 means the pass never ran."""
        from automations.digi_docs import slack_post
        posted = {}
        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_text_only",
                        lambda text, **kw: posted.setdefault("t", text)), \
             mock.patch.object(slack_post, "_thread_ts", lambda _s: "1.23"), \
             mock.patch.object(slack_post, "_mark_reported", lambda: None):
            ok = slack_post.post_add_summary(48, 48, [], dry_run=False)
        self.assertTrue(ok)
        self.assertIn("48/48", posted["t"])
        self.assertIn("45 minutes before", posted["t"])

    def test_nobody_is_tagged_when_nobody_needs_doing(self):
        from automations.digi_docs import slack_post
        posted = {}
        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_text_only",
                        lambda text, **kw: posted.setdefault("t", text)), \
             mock.patch.object(slack_post, "_thread_ts", lambda _s: "1.23"), \
             mock.patch.object(slack_post, "_mark_reported", lambda: None):
            slack_post.post_add_summary(48, 48, [], dry_run=False)
        self.assertNotIn("<@", posted["t"], "a clean pass pings nobody")

    def test_the_ones_who_failed_are_named_and_tagged(self):
        from automations.digi_docs import slack_post
        posted = {}
        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_text_only",
                        lambda text, **kw: posted.setdefault("t", text)), \
             mock.patch.object(slack_post, "_thread_ts", lambda _s: "1.23"), \
             mock.patch.object(slack_post, "_mark_reported", lambda: None):
            slack_post.post_add_summary(
                46, 48, ["Billy Garvin: not in the Add Sales Rep employee list"],
                dry_run=False)
        self.assertIn("46/48", posted["t"])
        self.assertIn("Billy Garvin", posted["t"])
        self.assertIn("<@", posted["t"])

    def test_a_dry_run_posts_nothing(self):
        from automations.digi_docs import slack_post
        posted = []
        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_text_only",
                        lambda *a, **k: posted.append(a)):
            self.assertFalse(slack_post.post_add_summary(1, 1, [],
                                                         dry_run=True))
        self.assertEqual([], posted)


class TheSymptomIsNeverTheReport(unittest.TestCase):
    """Megan 2026-09-14, reading the summary: "the not being in the add sales
    rep employee list shouldn't happen as you should add them."

    Exactly so. Once the pass creates missing people, that sentence stops being
    an outcome and becomes the TRIGGER. If a name still reaches the summary,
    the reader has to be told what went wrong with CREATING them — re-printing
    the thing that started it describes a step we have since taken, and sends
    somebody to add a person by hand who may already exist.
    """

    def _refused_line(self, *, create_raises=None, creates=True):
        import contextlib
        import automations.digi_docs as _pkg
        from automations.digi_docs import run as _run

        class _OV:
            Refused = RuntimeError
            config = types.SimpleNamespace(VIEW_PROGRESS_P=201)

            def snapshot(s, page, **kw):
                return set(), False

            def present(s, roster, name):
                return False

            def add_sales_rep(s, page, name, **kw):
                raise _OV.Refused(
                    f"{name}: not in the Add Sales Rep employee list "
                    f"(saw 584 option(s); 0 share the surname 'garvin')")

        def _create(ov_, page, c):
            if create_raises:
                raise RuntimeError(create_raises)
            return creates

        stub = types.ModuleType("automations.digi_docs.slack_post")
        stub.alert_failure = lambda line, dry_run=True: None
        stub.post_add_summary = lambda *a, **k: None
        people = [type("C", (), {"name": "Billy Garvin",
                                 "person": object()})()]
        refused = []
        with mock.patch.dict(
                sys.modules, {"automations.digi_docs.slack_post": stub}), \
             mock.patch.object(_pkg, "slack_post", stub, create=True), \
             mock.patch.object(_run, "_create_missing", _create):
            _run._work(_OV(), page_ctx=contextlib.nullcontext(object()),
                       do_add=True, do_send=False, send=[], add_list=people,
                       dry=False, added=[], done=[], refused=refused)
        return refused

    def test_a_creation_that_raised_says_what_raised(self):
        line = self._refused_line(
            create_raises="Billy Garvin has no email on the chart, so "
                          "OwnerVille cannot create them.")[0]
        self.assertNotIn("not in the Add Sales Rep employee list", line)
        self.assertIn("no email on the chart", line)
        # The reason already names them; saying it twice is how the first
        # version read "Billy Garvin: is not in OwnerVille and could not be
        # created — no email on the board".
        self.assertEqual(1, line.count("Billy Garvin"))
        self.assertIn("No documents have gone out", line)

    def test_a_creation_that_produced_nothing_says_that(self):
        line = self._refused_line(
            create_raises="Billy Garvin could not be created in OwnerVille — "
                          "the form returned no saved record. Add them by "
                          "hand under Sales Reps → + Add Sales Rep.")[0]
        self.assertNotIn("not in the Add Sales Rep employee list", line)
        self.assertIn("Add them by hand", line)
        self.assertIn("No documents have gone out", line)


class TheAlertSaysHowToRecover(unittest.TestCase):
    """Megan 2026-09-14: "it also needs to say in the alert, if these get
    manually added to the onboarding page before their start time then Lucy
    will still send them their bundles."

    It is the most useful sentence in the post and the least obvious. Every
    name above it looks like a dead end, and on 9/14 the office worked through
    the afternoon assuming each hand-add needed somebody to come back and
    re-run something. It never did: due_now counts anyone whose send moment has
    ARRIVED, so a person added at noon is picked up by the next tick.
    """

    def _text(self, failed):
        from automations.digi_docs import slack_post
        posted = {}
        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_text_only",
                        lambda text, **kw: posted.setdefault("t", text)), \
             mock.patch.object(slack_post, "_thread_ts", lambda _s: "1.23"), \
             mock.patch.object(slack_post, "_mark_reported", lambda: None):
            slack_post.post_add_summary(46, 48, failed, dry_run=False)
        return posted.get("t", "")

    def test_it_gives_the_admins_one_instruction(self):
        """Megan 2026-09-14, trimming it to the bone: "remove: automatically —
        nothing to re-run and nobody to tell. Nothing goes out after 4:00pm."

        The recovery is ONE sentence telling the admins what to do. The
        cutoff, the "nothing to re-run", the "nobody to tell" were all true,
        and none of them were the instruction — they were me explaining the
        machinery to people who only needed to know when to add somebody.
        """
        t = self._text(["Billy Garvin could not be created in OwnerVille."])
        self.assertIn("45 minutes before their start time", t)
        self.assertIn("Lucy sends their bundle", t)
        self.assertNotIn("re-run", t.lower())
        self.assertNotIn("4:00pm", t)

    def test_a_clean_pass_does_not_explain_a_recovery_nobody_needs(self):
        t = self._text([])
        self.assertNotIn("45 minutes before their start time", t)


class AnExplicitPhaseBeatsBoth(unittest.TestCase):
    """`lucy rerun digi_docs --add-only` must not send.

    2026-09-14. The Hub and the rerun action carry base_args `--both --live`,
    and mini_control APPENDS what you type rather than replacing it — so
    `--add-only` arrived as `--both --live --add-only` and `or args.both`
    switched the send phase back on. An add-only proof generated a real bundle
    for a no-show, and for this report that cannot be undone: generating a
    bundle IS the send.
    """

    def _phases(self, argv):
        from automations.digi_docs import run as _run
        seen = {}
        with mock.patch.object(_run, "_phases",
                               lambda ns: seen.setdefault("ns", ns)):
            _run.main(argv)
        ns = seen["ns"]
        return (ns.add_only or ns.both, ns.send_only or ns.both)

    def test_add_only_after_both_does_not_send(self):
        do_add, do_send = self._phases(["--both", "--add-only"])
        self.assertTrue(do_add)
        self.assertFalse(do_send, "--add-only must switch the send phase OFF")

    def test_send_only_after_both_does_not_add(self):
        do_add, do_send = self._phases(["--both", "--send-only"])
        self.assertFalse(do_add)
        self.assertTrue(do_send)

    def test_both_on_its_own_still_does_both(self):
        do_add, do_send = self._phases(["--both"])
        self.assertTrue(do_add)
        self.assertTrue(do_send)


class SentTodayIsNotReopened(_NoNetwork):
    """Megan 2026-09-21: every tick reopened everybody an earlier tick had
    already sent, read PENDING, and called it "NOT SENT". By 12:39 a tick had
    38 people to walk and the 1:00 starts were still waiting at 1:00. A
    confirmed send is recorded, and the next tick skips that person before
    opening OwnerVille."""

    def setUp(self):
        super().setUp()
        import tempfile
        from automations.digi_docs import run as R
        d = tempfile.mkdtemp()
        path = f"{d}/.digi-docs-sent"
        for pt in (mock.patch.object(R, "sent_ledger_path", lambda: path),
                   mock.patch.object(R, "_mark_quiet_day", lambda q: None),
                   mock.patch.object(R, "_mark_did_work", lambda d: None),
                   mock.patch.object(R.roster, "starting_today",
                                     lambda s, today=None: s),
                   mock.patch.object(R.roster, "due_now",
                                     lambda s, now=None, office_key="": (s, [], []))):
            pt.start()
            self.addCleanup(pt.stop)
        self.path = path

    def _ov(self, opens):
        ov = _fake_ov()

        def _open(page, name, **kw):
            opens.append(name)
            return object(), name

        ov.open_set_status = _open
        ov.docs_row_state = lambda modal: "REQUIRED ACTION"
        ov.open_docs_portal = lambda page, modal: object()
        ov.generate_bundle = lambda tab, name, dry_run=True, **kw: None
        ov.confirm_generated = lambda tab, name: True
        ov.tick_attestations = lambda page, modal, dry_run=True: ["BG"]
        return ov

    def _tick(self, opens, rec):
        args = _Args()
        args.due_now = True
        return _run(self._ov(opens), rec, args)

    def test_second_tick_skips_who_the_first_sent(self):
        opens, rec = [], _Recorder()
        self._tick(opens, rec)
        self.assertEqual(["Dana Reyes"], opens)
        self.assertEqual(1, rec.calls[0]["sent"])

        self._tick(opens, rec)
        self.assertEqual(["Dana Reyes"], opens,
                         "a person sent this morning must not be reopened")
        self.assertEqual([], rec.calls[-1]["refused"],
                         "and must not be reported as NOT SENT")

    def test_a_failed_generate_is_not_recorded(self):
        opens, rec = [], _Recorder()
        ov = self._ov(opens)
        ov.confirm_generated = lambda tab, name: False
        args = _Args()
        args.due_now = True
        _run(ov, rec, args)
        from automations.digi_docs import run as R
        self.assertEqual(set(), R._sent_today(),
                         "no success banner = not sent = next tick retries")

    def test_a_dry_run_records_nobody(self):
        opens, rec = [], _Recorder()
        args = _Args()
        args.due_now = True
        args.live = False
        _run(self._ov(opens), rec, args)
        from automations.digi_docs import run as R
        self.assertEqual(set(), R._sent_today())


class SpectrumGetsTheTelecomBundle(_NoNetwork):
    """Megan 2026-11-30: "for digi docs on charter (we do send them) it's all
    the same up to this point but for charter we choose telecom". A Spectrum
    rep is opened on Charter, read on its 4B COMPLIANCE row, sent the bundle
    with the Telecom grid, and gets Charter's Background Check box -- never the
    AT&T drug test / service boxes. An AT&T rep reads exactly as before."""

    def setUp(self):
        super().setUp()
        from automations.digi_docs import run as R
        self.calls = {"open": [], "row": [], "gen": [], "att": [], "bg": []}
        for pt in (mock.patch.object(R, "_mark_quiet_day", lambda q: None),
                   mock.patch.object(R, "_mark_did_work", lambda d: None),
                   mock.patch.object(R.roster, "starting_today",
                                     lambda s, today=None: s),
                   mock.patch.object(R.roster, "due_now",
                                     lambda s, now=None, office_key="":
                                     (list(s), [], [])),
                   mock.patch.object(R, "_charter_attest",
                                     lambda page, c, dry:
                                     self.calls["bg"].append(c.name)
                                     or ["Background Check (Charter)"])):
            pt.start()
            self.addCleanup(pt.stop)

    def _ov(self):
        ov = _fake_ov()
        calls = self.calls

        def _open(page, name, **kw):
            calls["open"].append(kw.get("campaign", ""))
            return object(), name

        def _state(modal, row=""):
            calls["row"].append(row)
            return "REQUIRED ACTION"

        ov.open_set_status = _open
        ov.docs_row_state = _state
        ov.open_docs_portal = lambda page, modal, row="": object()

        def _gen(tab, name, dry_run=True, settings=None, **kw):
            calls["gen"].append(settings)
            return "generated"
        ov.generate_bundle = _gen
        ov.confirm_generated = lambda tab, name: True

        def _att(page, modal, dry_run=True):
            calls["att"].append(1)
            return ["BG"]
        ov.tick_attestations = _att
        import dataclasses as _dc
        from automations.digi_docs import office_config as _oc
        ov.bundle_settings = lambda s: s or _oc.Bundle(
            office="raf", campaign="RES-AT&T", bundle_type="Base",
            bundle="Door to Door- General 1",
            commission=("AT&T Door to Door with Drug Free Workplace Policy",))
        return ov

    def _send(self, kind):
        from automations.digi_docs import run as R
        cand = _Cand("Sam Spec")
        cand.campaign_kind = kind
        args = _Args()
        args.due_now = True
        rec = _Recorder()
        with mock.patch.object(R, "_split_by_campaign",
                               lambda cands: (([cand], [], []) if kind == "att"
                                              else ([], [cand], []))):
            _run(self._ov(), rec, args)
        return rec

    def test_spectrum_is_sent_on_charter_with_telecom(self):
        from automations.digi_docs import config as C
        rec = self._send("spectrum")
        self.assertEqual([C.SPECTRUM_CAMPAIGN], self.calls["open"])
        self.assertEqual([C.SPECTRUM_DOCS_ROW], self.calls["row"])
        self.assertEqual(C.SPECTRUM_CAMPAIGN, self.calls["gen"][0].campaign)
        self.assertEqual(tuple(C.SPECTRUM_COMMISSION),
                         self.calls["gen"][0].commission)
        self.assertEqual(["Sam Spec"], self.calls["bg"])
        self.assertEqual([], self.calls["att"], "no AT&T drug test/service")
        self.assertEqual(1, rec.calls[0]["sent"])

    def test_att_reads_exactly_as_before(self):
        self._send("att")
        self.assertEqual([""], self.calls["open"])
        self.assertEqual([""], self.calls["row"])
        self.assertEqual([1], self.calls["att"])
        self.assertEqual([], self.calls["bg"])


class OneBadPageDoesNotEndTheAdd(_NoNetwork):
    """2026-09-28: a bare TimeoutError in the Add Sales Rep picker ended the
    10:30 pass on its first person. All 53 went unadded, so nobody had their
    onboarding email and every send tick had to add, create and send inside
    somebody's last half hour. The send loop has survived this since 8/25."""

    def _add(self, fail_on):
        import contextlib
        import automations.digi_docs as _pkg
        from automations.digi_docs import ownerville as _real, run as _run

        class _OV:
            Refused = RuntimeError
            present = staticmethod(_real.present)

            def __init__(s):
                s.asked = []

            def snapshot(s, page, **kw):
                return set(), False

            def add_sales_rep(s, page, name, **kw):
                s.asked.append(name)
                if name == fail_on:
                    raise TimeoutError(
                        "Locator.wait_for: Timeout 20000ms exceeded.")
                return "added"

        ov = _OV()
        stub = types.ModuleType("automations.digi_docs.slack_post")
        stub.alert_failure = lambda line, dry_run=True: None
        people = [type("C", (), {"name": n})()
                  for n in ("Ana Lopez", "Bo Diaz", "Cy Nguyen")]
        added, refused = [], []
        with mock.patch.dict(
                sys.modules, {"automations.digi_docs.slack_post": stub}), \
             mock.patch.object(_pkg, "slack_post", stub, create=True):
            _run._work(ov, page_ctx=contextlib.nullcontext(object()),
                       do_add=True, do_send=False, send=[], add_list=people,
                       dry=False, added=added, done=[], refused=refused)
        return ov, added, refused

    def test_the_rest_are_still_added(self):
        ov, added, refused = self._add("Ana Lopez")
        self.assertEqual(["Ana Lopez", "Bo Diaz", "Cy Nguyen", "Ana Lopez"],
                         ov.asked,
                         "the pass must go on to everybody else, and come "
                         "back to the one that blipped once the queue has "
                         "drained")
        self.assertEqual(["Bo Diaz", "Cy Nguyen"], added)

    def test_the_one_that_failed_is_named_with_its_reason(self):
        _ov, _added, refused = self._add("Bo Diaz")
        self.assertEqual(1, len(refused))
        self.assertIn("Bo Diaz", refused[0])
        self.assertIn("TimeoutError", refused[0])
        self.assertIn("send tick will try again", refused[0])


class ASlowPageGetsOneMoreTry(_NoNetwork):
    """2026-11-16: seven people were reported as failures on a single
    `Locator.wait_for: Timeout 20000ms` and every one of them went through on
    a second attempt minutes later, on the same session. The post read as 26
    people with no documents when 43 of the 52 already had theirs."""

    def _add(self, behaviour):
        import contextlib
        import automations.digi_docs as _pkg
        from automations.digi_docs import ownerville as _real, run as _run

        class _OV:
            class Refused(RuntimeError):
                pass
            present = staticmethod(_real.present)

            def __init__(s):
                s.asked = []
                s.known_absent = []

            def snapshot(s, page, **kw):
                return set(), False

            def add_sales_rep(s, page, name, **kw):
                s.asked.append(name)
                s.known_absent.append(kw.get("known_absent"))
                return behaviour(s, name)

        ov = _OV()
        stub = types.ModuleType("automations.digi_docs.slack_post")
        stub.alert_failure = lambda line, dry_run=True: None
        people = [type("C", (), {"name": n})()
                  for n in ("Ana Lopez", "Bo Diaz")]
        added, refused = [], []
        with mock.patch.dict(
                sys.modules, {"automations.digi_docs.slack_post": stub}), \
             mock.patch.object(_pkg, "slack_post", stub, create=True):
            _run._work(ov, page_ctx=contextlib.nullcontext(object()),
                       do_add=True, do_send=False, send=[], add_list=people,
                       dry=False, added=added, done=[], refused=refused)
        return ov, added, refused

    def test_a_timeout_that_clears_is_not_reported_as_a_failure(self):
        seen = []

        def behave(s, name):
            if name == "Ana Lopez" and name not in seen:
                seen.append(name)
                raise TimeoutError(
                    "Locator.wait_for: Timeout 20000ms exceeded.")
            return "added"

        ov, added, refused = self._add(behave)
        self.assertEqual([], refused,
                         "a blip that clears on the retry is not a failure")
        self.assertIn("Ana Lopez", added)

    def test_the_retry_re_checks_rather_than_trusting_a_roster(self):
        """known_absent skips the are-they-already-here lookup. Safe the
        first time; on a retry the attempt we are repeating may have timed
        out AFTER submitting, and a second add mails a second onboarding
        email that cannot be taken back."""
        def behave(s, name):
            if name == "Ana Lopez" and s.asked.count(name) == 1:
                raise TimeoutError(
                    "Locator.wait_for: Timeout 20000ms exceeded.")
            return "added"

        ov, _added, _refused = self._add(behave)
        self.assertEqual(3, len(ov.asked))
        self.assertFalse(ov.known_absent[-1],
                         "the retry must re-check, never assume absent")

    def test_it_retries_once_not_forever(self):
        def behave(s, name):
            if name == "Ana Lopez":
                raise TimeoutError(
                    "Locator.wait_for: Timeout 20000ms exceeded.")
            return "added"

        ov, _added, refused = self._add(behave)
        self.assertEqual(2, ov.asked.count("Ana Lopez"),
                         "one retry, then report it")
        self.assertEqual(1, len(refused))
        self.assertIn("Ana Lopez", refused[0])

    def test_a_refusal_is_a_decision_and_is_never_retried(self):
        """Refused means OwnerVille answered: not in the employee list, two
        people share the name. Re-running one buys nothing and risks doing an
        irreversible thing twice."""
        def behave(s, name):
            if name == "Ana Lopez":
                raise s.Refused("Ana Lopez: not in the employee list")
            return "added"

        ov, _added, refused = self._add(behave)
        self.assertEqual(1, ov.asked.count("Ana Lopez"))
        self.assertEqual(1, len(refused))


class ADeadSessionStopsTheRunEarly(_NoNetwork):
    """A session that dies UNDER a run fails every person from then on, in a
    row, because no page renders at all. Three of those is the signal.

    Deliberately NOT the 2026-11-16 Lucy 3 shape: that morning's failures
    interleave with successes (Seneca Meadows fails, Stephanie Perez, Jada
    Woods and Landen Murphy are added, Ailonnie Moore fails, Jazmyne Suess is
    added), because the cause was three processes contending for one
    machine's OwnerVille session, not a dead one. The retry answers that;
    this does not, and test_ordinary_slowness_does_not_trip_it pins that it
    stays quiet through it."""

    def _add(self, names, behaviour):
        import contextlib
        import automations.digi_docs as _pkg
        from automations.digi_docs import ownerville as _real, run as _run

        class _OV:
            class Refused(RuntimeError):
                pass
            present = staticmethod(_real.present)

            def __init__(s):
                s.asked = []

            def snapshot(s, page, **kw):
                return set(), False

            def add_sales_rep(s, page, name, **kw):
                s.asked.append(name)
                return behaviour(s, name)

        ov = _OV()
        stub = types.ModuleType("automations.digi_docs.slack_post")
        stub.alert_failure = lambda line, dry_run=True: None
        people = [type("C", (), {"name": n})() for n in names]
        added, refused = [], []
        with mock.patch.dict(
                sys.modules, {"automations.digi_docs.slack_post": stub}), \
             mock.patch.object(_pkg, "slack_post", stub, create=True):
            _run._work(ov, page_ctx=contextlib.nullcontext(object()),
                       do_add=True, do_send=False, send=[], add_list=people,
                       dry=False, added=added, done=[], refused=refused)
        return ov, added, refused

    def test_three_in_a_row_stops_instead_of_grinding(self):
        from automations.digi_docs import run as _run

        def always_timeout(s, name):
            raise TimeoutError("Locator.wait_for: Timeout 20000ms exceeded.")

        names = ["A", "B", "C", "D", "E", "F", "G", "H"]
        with self.assertRaises(_run.SessionLost):
            self._add(names, always_timeout)

    def test_it_stops_at_three_not_after_the_whole_cohort(self):
        from automations.digi_docs import run as _run

        def always_timeout(s, name):
            raise TimeoutError("Locator.wait_for: Timeout 20000ms exceeded.")

        names = ["A", "B", "C", "D", "E", "F", "G", "H"]
        try:
            self._add(names, always_timeout)
        except _run.SessionLost as e:
            self.assertIn("three people in a row", str(e))
            self.assertIn("next tick", str(e),
                          "the message has to say it heals itself")
        else:
            self.fail("expected SessionLost")

    def test_ordinary_slowness_does_not_trip_it(self):
        """One or two blips are what the retry is for — seven people cleared
        on a second attempt that morning. Only three IN A ROW is the session."""
        def every_other(s, name):
            if name in ("B", "D") and s.asked.count(name) == 1:
                raise TimeoutError(
                    "Locator.wait_for: Timeout 20000ms exceeded.")
            return "added"

        ov, added, refused = self._add(["A", "B", "C", "D", "E"], every_other)
        self.assertEqual([], refused)
        self.assertEqual(5, len(added))


class TheSessionIsCheckedBeforeTheBrowserOpens(_NoNetwork):
    """2026-11-16: the laptop opened a run against a stored session that was
    no longer good — `ownerville session dead — minting a new one` — and then
    could not fix it, because the re-mint refuses to start inside a report
    already driving a browser. Before the browser opens is the only place it
    CAN run.

    (Not the Lucy 3 morning — that was contention, see
    ADeadSessionStopsTheRunEarly.)"""

    def test_a_live_session_is_left_alone(self):
        from automations.digi_docs import run as _run
        with mock.patch.object(_run, "_ownerville_session_alive",
                               return_value=True), \
             mock.patch("subprocess.run") as sp:
            note = _run._ensure_ownerville_session(dry=False)
        self.assertEqual("", note)
        sp.assert_not_called()

    def test_a_dry_run_never_mints(self):
        from automations.digi_docs import run as _run
        with mock.patch.object(_run, "_ownerville_session_alive",
                               return_value=False), \
             mock.patch("subprocess.run") as sp:
            note = _run._ensure_ownerville_session(dry=True)
        self.assertEqual("", note)
        sp.assert_not_called()

    def test_a_login_form_reads_as_dead(self):
        from automations.digi_docs import run as _run
        page = '<form><input type="password" name="pw"></form>'
        with mock.patch("requests.get",
                        return_value=types.SimpleNamespace(text=page)), \
             mock.patch("pathlib.Path.exists", return_value=True), \
             mock.patch("pathlib.Path.read_text",
                        return_value='{"cookies": [{"name": "rqst", '
                                     '"value": "x", '
                                     '"domain": ".ownerville.com"}]}'):
            self.assertFalse(_run._ownerville_session_alive())

    def test_anything_unreadable_is_treated_as_alive(self):
        """A wrong 'dead' costs a 90s mint and swaps the machine's OwnerVille
        identity. A wrong 'alive' costs nothing we were not already paying."""
        from automations.digi_docs import run as _run
        with mock.patch("requests.get", side_effect=OSError("no route")), \
             mock.patch("pathlib.Path.exists", return_value=True), \
             mock.patch("pathlib.Path.read_text",
                        return_value='{"cookies": [{"name": "rqst", '
                                     '"value": "x", '
                                     '"domain": ".ownerville.com"}]}'):
            self.assertTrue(_run._ownerville_session_alive())


class TheBoardKeepsUpWithTheSending(_NoNetwork):
    """Megan 2026-09-28, mid-batch: "nothing is going green/sent on the OBCL
    yet?" — eighteen people were being worked and fifteen already had their
    documents. The tint was one write at the END of the run, so for twenty
    minutes the board said nobody had been sent."""

    def _send_one(self):
        import automations.digi_docs as pkg
        from automations.digi_docs import run as R

        calls = []
        mark = types.ModuleType("automations.digi_docs.mark")

        def _tint(ws, cands, dry_run=True, color=None):
            calls.append([c.name for c in cands])
            return len(cands)

        mark.tint = _tint
        slack = types.ModuleType("automations.digi_docs.slack_post")
        rec = _Recorder()
        slack.post = rec.post
        slack.clear_reported = lambda: None
        slack.alert_failure = lambda line, dry_run=True: None

        ov = _fake_ov()
        ov.open_set_status = lambda page, name, **k: (object(), name)
        ov.docs_row_state = lambda modal: "REQUIRED ACTION"
        ov.open_docs_portal = lambda page, modal: object()
        ov.generate_bundle = lambda tab, name, dry_run=True, **kw: None
        ov.confirm_generated = lambda tab, name: True
        ov.tick_attestations = lambda page, modal, dry_run=True: ["BG"]

        ws = types.SimpleNamespace(title="D2D OBCL 9.28", id=0)
        from automations.shared import run_manifest as _rm
        with mock.patch.object(_rm, "write_manifest", lambda *a, **k: None), \
            mock.patch("automations.day_orchestrator.hub_publish."
                       "write_failure_reason", lambda *a, **k: None), \
            mock.patch.dict(sys.modules, {
                "automations.digi_docs.ownerville": ov,
                "automations.digi_docs.mark": mark,
                "automations.digi_docs.slack_post": slack}), \
            mock.patch.object(pkg, "ownerville", ov, create=True), \
            mock.patch.object(pkg, "mark", mark, create=True), \
            mock.patch.object(pkg, "slack_post", slack, create=True), \
            mock.patch.object(R, "_open_tab", lambda tab="": (ws, [])), \
            mock.patch.object(R, "_flag_terminated", lambda people: None), \
            mock.patch.object(R.roster, "candidates", lambda v, t: [_Cand()]), \
            mock.patch.object(R.roster, "to_send", lambda c: [_Cand()]):
            R._phases(_Args())
        return calls

    def test_the_cell_is_tinted_as_the_bundle_goes(self):
        calls = self._send_one()
        self.assertTrue(calls, "nothing was tinted at all")
        self.assertEqual(["Dana Reyes"], calls[0],
                         "the first tint must be that person, mid-run")

    def test_the_end_of_run_tint_still_runs(self):
        """Belt and braces: a per-person tint that failed must not leave the
        board short, so the whole-run paint stays."""
        calls = self._send_one()
        self.assertGreaterEqual(len(calls), 2)
        self.assertIn("Dana Reyes", calls[-1])


class PendingGetsItsOwnGreen(_NoNetwork):
    """Megan 2026-09-28, on Patrick Eaddy: "if there's one pending then it
    should go a darker green". PENDING means OwnerVille already holds a bundle
    for them — a blank cell sends the office chasing documents that exist, and
    our own light green would claim a send we did not make."""

    def _run_with_state(self, state):
        import automations.digi_docs as pkg
        from automations.digi_docs import mark as real_mark, run as R

        calls = []
        mark = types.ModuleType("automations.digi_docs.mark")
        mark.tint = lambda ws, cands, dry_run=True, color=None: (
            calls.append((tuple(c.name for c in cands), color)) or len(cands))
        mark.PENDING_GREEN = real_mark.PENDING_GREEN
        slack = types.ModuleType("automations.digi_docs.slack_post")
        rec = _Recorder()
        slack.post = rec.post
        slack.clear_reported = lambda: None
        slack.alert_failure = lambda line, dry_run=True: None

        ov = _fake_ov()
        ov.open_set_status = lambda page, name, **k: (object(), name)
        ov.docs_row_state = lambda modal: state
        ov.open_docs_portal = lambda page, modal: object()
        ov.generate_bundle = lambda tab, name, dry_run=True, **kw: None
        ov.confirm_generated = lambda tab, name: True
        ov.tick_attestations = lambda page, modal, dry_run=True: ["BG"]

        ws = types.SimpleNamespace(title="D2D OBCL 9.28", id=0)
        from automations.shared import run_manifest as _rm
        with mock.patch.object(_rm, "write_manifest", lambda *a, **k: None), \
            mock.patch("automations.day_orchestrator.hub_publish."
                       "write_failure_reason", lambda *a, **k: None), \
            mock.patch.dict(sys.modules, {
                "automations.digi_docs.ownerville": ov,
                "automations.digi_docs.mark": mark,
                "automations.digi_docs.slack_post": slack}), \
            mock.patch.object(pkg, "ownerville", ov, create=True), \
            mock.patch.object(pkg, "mark", mark, create=True), \
            mock.patch.object(pkg, "slack_post", slack, create=True), \
            mock.patch.object(R, "_open_tab", lambda tab="": (ws, [])), \
            mock.patch.object(R, "_flag_terminated", lambda people: None), \
            mock.patch.object(R.roster, "candidates", lambda v, t: [_Cand()]), \
            mock.patch.object(R.roster, "to_send", lambda c: [_Cand()]):
            R._phases(_Args())
        return calls, rec

    def test_pending_is_tinted_the_darker_green(self):
        from automations.digi_docs import mark as real_mark
        calls, _rec = self._run_with_state("PENDING")
        self.assertIn((("Dana Reyes",), real_mark.PENDING_GREEN), calls)

    def test_our_own_send_is_not_repainted_darker(self):
        """A bundle WE generated reads PENDING too, until they sign. Its cell
        is already our green, and repainting it darker would say somebody else
        sent it."""
        from automations.digi_docs import run as R
        with mock.patch.object(R, "_sent_today", lambda: {"dana reyes"}):
            calls, _rec = self._run_with_state("PENDING")
        self.assertEqual([], [c for c in calls if c[1] is not None])

    def test_pending_is_still_reported_not_swallowed(self):
        _calls, rec = self._run_with_state("PENDING")
        self.assertTrue(rec.calls[0]["refused"],
                        "a colour is not a substitute for saying so")
        self.assertEqual(0, rec.calls[0]["sent"], "we did not send it")

    def test_completed_is_left_alone(self):
        calls, _rec = self._run_with_state("COMPLETED")
        self.assertEqual([], [c for c in calls if c[1] is not None],
                         "finished paperwork is nobody's to repaint")

    def test_our_own_send_keeps_the_ordinary_green(self):
        calls, _rec = self._run_with_state("REQUIRED ACTION")
        self.assertTrue(calls)
        self.assertTrue(all(color is None for _names, color in calls),
                        "a send of ours uses the default light green")


class AJustAddedRepGetsAMomentBeforeTheirPortal(_NoNetwork):
    """2026-09-28: Breija Smith and Ammi Rojas were added during the send pass
    and failed inside the portal seconds later — "no clickable 'Get Documents
    for Selected Bundle'" and a 20s timeout — then both sent on the next tick.
    Baker Al Mutlaq, 9/14, the same. A pause cannot double-send; retrying the
    generate could."""

    def test_it_waits_after_adding_before_opening_the_portal(self):
        import contextlib
        import automations.digi_docs as _pkg
        from automations.digi_docs import ownerville as _real, run as _run

        order = []

        class _Page:
            def wait_for_timeout(s, ms):
                order.append(("waited", ms))

        class _OV:
            Refused = RuntimeError
            present = staticmethod(_real.present)
            config = types.SimpleNamespace(DOCS_NEEDED_STATE="REQUIRED ACTION")

            def __init__(s):
                s.opens = 0

            def open_set_status(s, page, name, **kw):
                s.opens += 1
                if s.opens == 1:
                    raise s.Refused(f"{name}: not found in OwnerVille "
                                    "(tried ['RES-AT&T'])")
                order.append(("opened", name))
                return object(), name

            def add_sales_rep(s, page, name, **kw):
                order.append(("added", name))
                return "added"

            def docs_row_state(s, modal):
                return "REQUIRED ACTION"

            def open_docs_portal(s, page, modal):
                order.append(("portal", None))
                return object()

            def generate_bundle(s, tab, name, dry_run=True, **kw):
                return None

            def confirm_generated(s, tab, name):
                return True

            def tick_attestations(s, page, modal, dry_run=True):
                return ["BG"]

        ov = _OV()
        stub = types.ModuleType("automations.digi_docs.slack_post")
        stub.alert_failure = lambda line, dry_run=True: None
        person = type("C", (), {"name": "Breija Smith", "row": 3,
                                "digi_col": 12})()
        with mock.patch.dict(
                sys.modules, {"automations.digi_docs.slack_post": stub}), \
             mock.patch.object(_pkg, "slack_post", stub, create=True):
            _run._work(ov, page_ctx=contextlib.nullcontext(_Page()),
                       do_add=False, do_send=True, send=[person], add_list=[],
                       dry=False, added=[], done=[], refused=[])

        steps = [s[0] for s in order]
        self.assertEqual(["added", "waited", "opened", "portal"], steps)
        self.assertGreaterEqual(order[1][1], 5000,
                                "a token pause is not a settle")
class CleanPassClosesTheTicket(_NoNetwork):
    """Eve 2026-09-28: a timeout at 12:51 went through on the 13:15 tick, but
    the finding kept naming that person all day, because only a pass WITH
    refusals ever wrote a manifest. A live send pass that refused nobody now
    writes a clean one (which is what resolves the thread)."""

    def _write_back(self, *, send, refused, dry=False, do_send=True):
        import automations.digi_docs as _pkg
        from automations.digi_docs import run as R
        from automations.shared import run_manifest as _rm
        mark = types.ModuleType("automations.digi_docs.mark")
        mark.tint = lambda ws, cands, dry_run=True: 0
        slack = types.ModuleType("automations.digi_docs.slack_post")
        slack.post = lambda *a, **k: True
        calls = []
        ws = types.SimpleNamespace(title="D2D OBCL 9.28", id=0)
        with mock.patch.object(_rm, "write_manifest",
                               lambda *a, **k: calls.append(k)), \
            mock.patch("automations.day_orchestrator.hub_publish."
                       "write_failure_reason", lambda *a, **k: None), \
            mock.patch.object(R, "_mark_did_work", lambda *a: None), \
            mock.patch.dict(sys.modules, {
                "automations.digi_docs.mark": mark,
                "automations.digi_docs.slack_post": slack}), \
            mock.patch.object(_pkg, "mark", mark, create=True), \
            mock.patch.object(_pkg, "slack_post", slack, create=True):
            # BOTH attributes, for the reason in the module docstring.
            # _write_back does `from automations.digi_docs import mark,
            # slack_post`, so the sys.modules patch alone stopped applying the
            # moment any earlier test imported either one, and the REAL
            # slack_post.post ran here with dry_run=False. These fixtures
            # happen to post nothing (done=[] and no refusals is the "nobody
            # due says nothing" path), which is why it never failed -- it was
            # the fixtures, not the stub, keeping this off the channel.
            R._write_back(_Args(), ws, send, [], [], refused,
                          tinted_dry=dry, do_send=do_send, fatal="")
        return calls

    def test_clean_live_pass_writes_a_clean_manifest(self):
        calls = self._write_back(send=[_Cand()], refused=[])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["failed"], [])
        self.assertTrue(calls[0]["ok"])

    def test_refusals_still_open_the_finding(self):
        calls = self._write_back(send=[_Cand()], refused=["Dana Reyes: x"])
        self.assertEqual(calls[0]["failed"], ["Dana Reyes: x"])
        self.assertEqual(calls[0]["kind"], "blocked_person")

    def test_nobody_due_says_nothing(self):
        self.assertEqual(self._write_back(send=[], refused=[]), [])

    def test_dry_run_says_nothing(self):
        self.assertEqual(self._write_back(send=[_Cand()], refused=[],
                                          dry=True), [])

    def test_add_phase_says_nothing(self):
        self.assertEqual(self._write_back(send=[_Cand()], refused=[],
                                          do_send=False), [])
