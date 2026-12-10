"""Tonight's 9 PM pull must never become tomorrow morning's answer.

Run:  PYTHONPATH=. python -m unittest \
          automations.knocks_intraday.test_no_morning_reuse

WHAT THIS GUARDS (Raf 2026-08-25): "the next morning it'll have to recollect the
data because extra knocks could come in after 9:00 CEN".

He is describing a real failure, not a preference. The 9 PM board covers the
CURRENT day. Tomorrow morning that same calendar date is "yesterday" — the day
the morning board reports. Both readers key their caches by DATE:

  · `knocks_request.service.cached_rows` looks in the `/knocks` cache, then in
    the captainship build's `daily_knocks_*` sidecar tree
  · the captainship manifest keys on (captain, target date)

So anything this module leaves behind under those names is indistinguishable
from a finished day's pull, and tomorrow's board would quietly serve numbers
that stopped counting at 9 PM. Nothing raises. The board just reads low, on the
one metric the whole thread exists to compare.

The protection is that this module writes ONLY under `output/knocks_intraday/`
and never calls `save_rows`. That is easy to undo by accident — "render into the
build's folder so the morning can reuse it" is a natural-sounding optimisation
and exactly the bug. Hence these tests.

No browser and no Slack: the pull and the renderer are stubbed, and `post` runs
in dry-run so an accidental real post is impossible even if the wiring breaks.
"""
from __future__ import annotations

import datetime as dt
import unittest
from pathlib import Path
from unittest import mock

from automations.knocks_intraday import roster, schedule, run as intraday
from automations.knocks_request import service

TODAY = dt.date(2026, 8, 25)


def rows_for(rep="Ana Diaz", knocks=10) -> list:
    return [{
        "ID": "101", "Rep": rep,
        "Total Leads Knocked": knocks, "Total Knocks": knocks,
        "Total Talk to": 2, "First Knock": "9:00 AM", "Last Knock": "8:45 PM",
        "Gaps": 1, "Total Gaps (min)": 30, "No answer": 1,
        "Talk To - Not Interested": 1, "Presentation – Not Interested": 1,
        "Come Back": 1, "Sale": 1, "Inaccessible": 0, "Do Not Knock": 0,
    }]


# The API is slot-aware now: build/post take a Slot and per-office local dates
# (Megan 2026-08-25, office-local times). These are the fixtures for that.
EOD = schedule.SLOTS_BY_KEY["eod"]
FIRST = schedule.SLOTS_BY_KEY["first"]


def cody_jobs(day=None):
    """[(office, its own local date)] — what build() now takes."""
    from automations.office_metrics.offices import OFFICES
    return [(OFFICES["cody"], day or TODAY)]


class NoMorningReuse(unittest.TestCase):
    """The point of the whole module: leave nothing tomorrow could pick up."""

    def setUp(self):
        self.wrote = []          # every path the renderer was asked to write

        # **_extra ON PURPOSE (2026-09-17). render_knocks_boards gained a
        # `teams` kwarg, which knocks_intraday passes — this stub did not accept
        # it, so every office died on TypeError inside build()'s per-office
        # try/except and the only symptom was "the renderer was never called".
        # A stub that mirrors a signature exactly turns any ADDED argument into
        # a failure that points at the wrong thing; absorbing extras keeps the
        # drift visible through _assert_no_office_errored below instead.
        def fake_render(day, *, rows, out_dir, title_suffix="", end=None,
                        date_text="", extra_totals=None, teams=None, **_extra):
            self.wrote.append(Path(out_dir))
            return ([Path(out_dir) / f"total_knocks_{day}.png"], "house")

        def fake_pull(jobs, verbose=True, profile_dir=None):
            return [(n, {d: rows_for() for d in days}, None) for n, days in jobs]

        for dotted, new in (
            ("automations.total_knocks.render.render_knocks_boards",
             fake_render),
            ("automations.rashad_metrics.knocks_pull.pull_offices_days",
             fake_pull),
        ):
            p = mock.patch(dotted, new)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(intraday, "central_today", lambda: TODAY)
        p.start()
        self.addCleanup(p.stop)

    def _assert_no_office_errored(self, recs):
        """build() swallows a per-office failure by design — one dark office must
        not cost the other ten their board. That is right in production and
        blinding in a test: the assert downstream just says the renderer never
        ran. Surface the real exception instead."""
        bad = [(r.get("label"), r.get("error")) for r in recs if r.get("error")]
        self.assertEqual(bad, [], "build() caught a per-office error: %s" % bad)

    def test_it_never_writes_into_the_captainship_sidecar_tree(self):
        """`service.cached_rows` globs that tree for `daily_knocks_*`. A PNG of
        ours landing there would be read tomorrow as a finished pull."""
        from automations.knocks_request.service import _build_render_dir
        build_tree = _build_render_dir().resolve()
        recs = intraday.build(EOD, cody_jobs(), logfn=lambda m: None)
        self._assert_no_office_errored(recs)
        self.assertTrue(self.wrote, "the renderer was never called")
        for path in self.wrote:
            self.assertNotIn(build_tree, path.resolve().parents,
                             f"{path} is inside the captainship build tree")
            self.assertNotIn("daily_knocks", path.name)

    def test_it_writes_under_its_own_output_dir(self):
        intraday.build(EOD, cody_jobs(), logfn=lambda m: None)
        for path in self.wrote:
            self.assertIn(intraday.OUT_DIR.resolve(), path.resolve().parents)

    def test_it_never_reaches_the_knocks_cache(self):
        """save_rows is the only writer of the /knocks cache. This module must
        not call it — not even for a finished day passed via --date."""
        with mock.patch.object(service, "save_rows") as never:
            intraday.build(EOD, cody_jobs(), logfn=lambda m: None)
            intraday.build(EOD, cody_jobs(dt.date(2026, 8, 20)),
                           logfn=lambda m: None)
        never.assert_not_called()

    def test_the_cache_would_refuse_todays_rows_anyway(self):
        """Belt and braces: even if something did try, `save_rows` stores only
        finished days — that guard is what keeps a partial day off disk."""
        with mock.patch.object(service, "central_today", lambda: TODAY), \
             mock.patch.object(service, "_cache_path") as path:
            service.save_rows("Cody Cannon", TODAY, rows_for())
        path.assert_not_called()


class NeverPostsBlank(unittest.TestCase):
    """Standing rule: an office with nothing to show gets no post at all."""

    def _results(self, **over):
        rec = {"office": "Cody Cannon", "key": "cody", "label": "Cody Cannon",
               "day": TODAY, "abbr": "CST",
               "channel_id": "C1", "channel_name": "#aeon-sales",
               "token_file": "", "png": None, "rows": [], "error": None}
        rec.update(over)
        return [rec]

    def test_no_rows_means_no_post(self):
        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_with_image") as never:
            code = intraday.post(self._results(), EOD, dry_run=False,
                                 logfn=lambda m: None)
        never.assert_not_called()
        self.assertEqual(code, 0)     # a quiet office is not a failed run

    def test_a_failed_office_does_not_post_either(self):
        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_with_image") as never:
            code = intraday.post(self._results(error=RuntimeError("boom")), EOD,
                                 dry_run=False, logfn=lambda m: None)
        never.assert_not_called()
        # ...and it FAILS the run. A raised office exiting 0 is what published a
        # green card over Hammad's missing 2026-08-29 board.
        self.assertEqual(code, 1)

    def test_a_raised_office_is_not_confused_with_an_empty_one(self):
        """The two never-post states must not collapse into one exit code: an
        empty office is a finished answer, a raised office is no answer. Both
        stay silent in Slack; only one turns the card red."""
        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_with_image"):
            empty = intraday.post(self._results(), EOD, dry_run=False,
                                  logfn=lambda m: None)
            raised = intraday.post(self._results(error=RuntimeError("boom")),
                                   EOD, dry_run=False, logfn=lambda m: None)
        self.assertEqual((empty, raised), (0, 1))

    def test_one_raised_office_still_lets_the_others_post(self):
        """A dark office must cost its own board and nothing else — the run goes
        red, but the healthy offices are still posted."""
        recs = (self._results(key="dark", error=RuntimeError("boom"))
                + self._results(key="ok", png=Path("/tmp/ok.png"),
                                rows=rows_for()))
        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_with_image") as sent:
            code = intraday.post(recs, EOD, dry_run=False,
                                 logfn=lambda m: None)
        self.assertEqual(sent.call_count, 1)   # the healthy office went
        self.assertEqual(code, 1)              # and the run still reports red

    def test_dry_run_never_touches_slack(self):
        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_with_image") as never:
            intraday.post(self._results(png=Path("/tmp/x.png"),
                                        rows=rows_for()),
                          EOD, dry_run=True, logfn=lambda m: None)
        never.assert_not_called()

    def test_one_channel_failing_does_not_stop_the_others(self):
        recs = (self._results(key="a", png=Path("/tmp/a.png"), rows=rows_for())
                + self._results(key="b", png=Path("/tmp/b.png"),
                                rows=rows_for()))
        calls = []

        def flaky(path, **kw):
            calls.append(path)
            if len(calls) == 1:
                raise RuntimeError("slack said no")
            return {}

        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_with_image", flaky):
            code = intraday.post(recs, EOD, dry_run=False,
                                 logfn=lambda m: None)
        self.assertEqual(len(calls), 2)      # the second office still went
        self.assertEqual(code, 1)            # and the run reports the failure


class CrossWorkspacePostsWithItsOwnToken(unittest.TestCase):
    """Trang's channel is in the FRESH SUCCESS workspace, not AO. Posting her
    board on Lucy's token would either fail or land a channel id that means
    something else entirely over there — the wrong-recipient failure."""

    def _rec(self, **over):
        rec = {"office": "Trang Le Nguyen Canavan", "key": "trang",
               "label": "trang canavan", "channel_id": "C9",
               "day": TODAY, "abbr": "CST",
               "channel_name": "#freshsuccess-all-leaders", "header_label": "",
               "token_file": "fs-bot-token.txt", "png": Path("/tmp/t.png"),
               "rows": rows_for(), "error": None}
        rec.update(over)
        return rec

    def test_a_missing_token_fails_loudly_rather_than_posting_as_lucy(self):
        """Both halves matter, and they pull in opposite directions.

        It must NOT post with Lucy's token — against a FRESH SUCCESS channel id
        that could land the board in a different org, which is worse than no
        board. But it must also NOT exit clean: this asserted code == 0 as a
        "structural skip" until 2026-08-25, and that is what let a missing token
        publish SUCCESS and green the card while Trang got nothing (Megan: "it
        should fail loudly"). Non-zero here is what turns the card red and fires
        publish_done's corrections-channel alert."""
        lines = []
        with mock.patch.object(intraday, "token_path",
                               lambda r: Path("/nope/absent-token.txt")), \
             mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_with_image") as never:
            code = intraday.post([self._rec()], EOD, dry_run=False,
                                 logfn=lines.append)
        never.assert_not_called()          # never Lucy's token
        self.assertEqual(code, 1)          # and never a clean exit
        self.assertIn("❌", "\n".join(lines))

    def test_the_offices_own_token_is_used_and_then_restored(self):
        import os
        seen = {}
        tok = Path(__file__).with_name("_fake_token.txt")
        tok.write_text("xoxb-fresh-success\n", encoding="utf-8")
        self.addCleanup(tok.unlink)
        os.environ["SLACK_USER_TOKEN"] = "xoxp-lucy"
        self.addCleanup(os.environ.pop, "SLACK_USER_TOKEN", None)

        def capture(path, **kw):
            seen["token"] = os.environ.get("SLACK_USER_TOKEN")
            return {}

        with mock.patch.object(intraday, "token_path", lambda r: tok), \
             mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_with_image", capture):
            intraday.post([self._rec()], EOD, dry_run=False,
                          logfn=lambda m: None)
        self.assertEqual(seen["token"], "xoxb-fresh-success")
        # Lucy's token is back the moment that office is done, or the NEXT
        # office would post into the wrong workspace.
        self.assertEqual(os.environ["SLACK_USER_TOKEN"], "xoxp-lucy")

    def test_an_ao_office_leaves_the_default_token_alone(self):
        import os
        seen = {}
        os.environ["SLACK_USER_TOKEN"] = "xoxp-lucy"
        self.addCleanup(os.environ.pop, "SLACK_USER_TOKEN", None)

        def capture(path, **kw):
            seen["token"] = os.environ.get("SLACK_USER_TOKEN")
            return {}

        with mock.patch("automations.shared.slack_metrics_post"
                        ".post_reply_with_image", capture):
            intraday.post([self._rec(token_file="", key="cody")], EOD,
                          dry_run=False, logfn=lambda m: None)
        self.assertEqual(seen["token"], "xoxp-lucy")


class TheCaptionSaysItIsPartial(unittest.TestCase):
    """A screenshot of a 9 PM board outlives the message under it, so the
    board still carries the time it was taken — just the stamp, though."""

    def test_todays_board_carries_the_time_it_was_taken(self):
        cap = intraday._caption("Cody Cannon", TODAY, EOD, "CST")
        self.assertIn("As of 9:00 PM CST", cap)

    def test_each_slot_stamps_its_own_time(self):
        """Three boards a day land in the same channel; the stamp is what tells
        a 2 PM board from a 9 PM one."""
        first = intraday._caption("Cody Cannon", TODAY, FIRST, "CST")
        money = intraday._caption("Cody Cannon", TODAY,
                                  schedule.SLOTS_BY_KEY["money"], "CST")
        self.assertIn("As of 2:00 PM CST", first)
        self.assertIn("First Knocks", first)
        self.assertIn("As of 5:15 PM CST", money)
        self.assertIn("Money Lap", money)

    def test_an_eastern_office_is_stamped_in_its_own_zone(self):
        """A Michigan office reading '9:00 PM CST' would be looking at a board
        stamped an hour off its own evening."""
        cap = intraday._caption("Hammad Haque", TODAY, EOD, "EST")
        self.assertIn("As of 9:00 PM EST", cap)
        self.assertNotIn("CST", cap)

    def test_the_zone_abbreviation_follows_the_office(self):
        from automations.office_metrics.offices import OFFICES
        self.assertEqual(intraday.zone_abbr(OFFICES["cody"]), "CST")
        self.assertEqual(intraday.zone_abbr(OFFICES["hammad"]), "EST")
        self.assertEqual(intraday.zone_abbr(OFFICES["aya"]), "EST")

    def test_the_header_carries_the_first_name_and_a_short_date(self):
        # The full ICD name says what the channel already says (Megan
        # 2026-08-25); the date is 8/25, not 'August 25, 2026'.
        cap = intraday._caption("Cody Cannon", TODAY, EOD, "CST")
        self.assertIn("Cody — 8/25", cap)
        self.assertNotIn("Cannon", cap)
        self.assertNotIn("August", cap)

    def test_a_shared_channel_still_tells_the_two_offices_apart(self):
        """Hammad and Salik both post into #elite-prime-sales. With no name at
        all their boards would be indistinguishable sitting side by side."""
        a = intraday._caption("Hammad Haque", TODAY, EOD, "EST")
        b = intraday._caption("Salik Mallick", TODAY, EOD, "EST")
        self.assertIn("Hammad", a)
        self.assertIn("Salik", b)
        self.assertNotEqual(a, b)

    def test_first_name_handles_a_one_word_or_empty_owner(self):
        self.assertEqual(intraday.first_name("Cher"), "Cher")
        self.assertEqual(intraday.first_name(""), "")
        self.assertEqual(intraday.first_name("  "), "")
        # An office with no name resolvable still gets a clean header.
        self.assertIn("Total Knocks — End of Day — 8/25",
                      intraday._caption("", TODAY, EOD, "CST"))

    def test_the_short_date_has_no_leading_zeros(self):
        self.assertEqual(intraday._date_text(dt.date(2026, 8, 5)), "8/5")
        self.assertEqual(intraday._date_text(dt.date(2026, 12, 25)), "12/25")

    def test_it_does_not_explain_the_morning_re_pull(self):
        # Megan 2026-08-25: the stamp stays, the explanation goes — how the
        # morning re-pulls is plumbing, not nightly reading for the channel.
        cap = intraday._caption("Cody Cannon", TODAY, EOD, "CST")
        for phrase in ("re-pulls", "read higher", "still knock", "tomorrow"):
            self.assertNotIn(phrase, cap)
        # Abbreviation, not the word.
        self.assertNotIn("Central", cap)

    def test_a_backfilled_day_still_says_when_it_was_taken(self):
        """The stamp used to mean 'this day is not finished'; with three slots
        it also means WHICH board this is, so it rides every one — including a
        --date backfill of a day that is over."""
        cap = intraday._caption("Cody Cannon", dt.date(2026, 8, 20), EOD, "CST")
        self.assertIn("As of 9:00 PM CST", cap)
        self.assertIn("8/20", cap)


class TheRoster(unittest.TestCase):

    def test_blocks_are_explained_not_silent(self):
        # An office left out has to say why, in the run log, every night.
        # This used to also assert isaiah WAS blocked. He was unblocked
        # 2026-08-25 (the gaps-only render bug it rested on had been fixed), and
        # pinning a specific key here is what would make the NEXT stale block
        # look like passing behaviour. Assert the invariant, not the roster.
        for key in roster.BLOCKED:
            self.assertTrue(roster.BLOCKED[key].strip(),
                            f"{key} is blocked with no reason given")
        self.assertEqual(len(roster.blocked_lines()),
                         len([k for k in roster.BLOCKED if k in roster.OFFICES]),
                         "every real blocked office must reach the run log")

    def test_blocked_offices_are_in_no_slot(self):
        for slot_key in ("first", "money", "eod"):
            keys = {o.key for o in roster.enrolled(slot_key)}
            self.assertFalse(keys & set(roster.BLOCKED), slot_key)

    def test_the_afternoon_slots_are_joseph_and_vincent(self):
        """Megan 2026-08-25: Cody's channel only; Eve 2026-10-20 added Joseph.
        Cody moved to Lucy ECO on 2026-11-09 (his own Mac posts every 30 min),
        so he is BLOCKED here. Megan 2026-12-10 added Vincent Dodson (no Lucy
        ECO yet), so the 2 PM / 5:15 PM boards go to Joseph and Vincent."""
        for slot_key in ("first", "money"):
            self.assertEqual([o.key for o in roster.enrolled(slot_key)],
                             ["joseph", "vincent"], slot_key)
        self.assertIn("cody", roster.BLOCKED)

    def test_nine_pm_goes_to_every_office(self):
        """Raf 2026-08-25: the 9 PM board is for every office — Megan settled
        it as each office's OWN 9 PM.

        "Every office" is the office table MINUS anything blocked, PLUS Raf, who
        is deliberately not in that table (his local office never migrated off
        the older daily_metrics module, and adding him to OFFICES would enrol him
        in every report built on it). Asserting the table alone is what let him
        stay invisible here — Megan 2026-08-25: "Raf isn't on that roster?".

        MINUS offices with no Slack channel (2026-09-15): Joseph Logan has no
        Slack account, so his board had nowhere to land and failed the 9/14
        run. See roster._has_channel.

        MINUS the two anti-DOUBLE-POST rules, both added after this test was
        first written — which is exactly why it went red, naming four offices
        that are excluded on purpose:

          * HOURLY offices (Megan 2026-09-16) — their 9 PM hourly tick IS their
            eod board, so riding this slot too posts twice;
          * offices whose OWN channel already receives a dispositions board
            (roster._drop_enrolled) — the room, not the office, is what would
            get two boards. #alphalete-lvl1-chat got both four minutes apart on
            9/3 before this existed.

        The second assert is the one that matters going forward: it fails if an
        office ever drops off the 9 PM slot for a THIRD reason nobody wrote
        down, which is the failure this test exists to catch."""
        from automations.office_metrics.offices import OFFICES
        no_channel = {k for k, o in OFFICES.items()
                      if not (o.channel_id or "").strip()}
        taken = roster.disposition_channels()
        already_served = {k for k, o in OFFICES.items()
                          if (o.channel_id or "").strip() in taken}
        # Onboarded offices that left "knocks" off their form (roster.
        # _wants_knocks, 2026-09-29 — Jairo, Samuel): not owed a board.
        opted_out = {k for k, extra in roster.ONBOARDED_EXTRA.items()
                     if k in OFFICES
                     and "knocks" not in (extra.get("enrolled_reports") or [])}
        eligible = set(OFFICES) - set(roster.BLOCKED) - no_channel - opted_out
        excused = set(roster.HOURLY) | already_served

        self.assertEqual({o.key for o in roster.enrolled("eod")},
                         (eligible - excused) | {"raf"})

        self.assertEqual(
            eligible - {o.key for o in roster.enrolled("eod")}, excused & eligible,
            "an office fell off the 9 PM slot for a reason this test does not "
            "know about — every office is owed that board unless it is HOURLY "
            "or its channel already gets a dispositions board")

        # Neither rule may quietly become a no-op and pass by emptiness.
        self.assertTrue(roster.HOURLY, "the HOURLY rule matches nothing")
        self.assertTrue(already_served, "the dispositions-dedupe rule matches nothing")

    def test_an_unknown_slot_is_quiet_not_fatal(self):
        self.assertEqual(roster.enrolled("brunch"), [])

    def test_the_roster_names_only_real_offices(self):
        self.assertEqual(roster.unknown_keys(), [])

    def test_every_enrolled_office_has_somewhere_to_post(self):
        for o in roster.everyone():
            self.assertTrue(o.channel_id, f"{o.key} has no channel_id")
            self.assertTrue(o.knocks_office, f"{o.key} has no knocks_office")
            self.assertTrue(o.timezone, f"{o.key} has no timezone")


if __name__ == "__main__":
    unittest.main()
