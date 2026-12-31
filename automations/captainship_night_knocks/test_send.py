"""The three things that must hold on a weekend nobody is watching:

  1. the sample can only reach Raf and Eve,
  2. every wave after the first lands INSIDE the first one's thread,
  3. a harvested zone is usable but never pretends to be confirmed.

Plus the failure notice's window, which is the only part of this build whose
whole job is to fire when everything else did not.
"""
from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from automations.captainship_night_knocks import ingest, mail, schedule as S
from automations.captainship_night_knocks import state as ST, zones as Z

CT = ZoneInfo("America/Chicago")


class Recipients(unittest.TestCase):
    def test_sample_pins_the_two_addresses(self):
        got = mail.assert_allowed(mail.SAMPLE_RECIPIENTS, sample=True)
        self.assertEqual(got, list(mail.SAMPLE_RECIPIENTS))

    def test_sample_refuses_anybody_else(self):
        with self.assertRaises(mail.RecipientError):
            mail.assert_allowed(["rashad@example.com"], sample=True)

    def test_sample_refuses_even_one_extra_on_the_list(self):
        with self.assertRaises(mail.RecipientError):
            mail.assert_allowed(list(mail.SAMPLE_RECIPIENTS)
                                + ["someone@else.com"], sample=True)

    def test_case_and_space_do_not_get_past_the_allowlist(self):
        got = mail.assert_allowed(["  RAFFI127@gmail.com ",
                                   "Eve@AlphaleteMarketing.com"], sample=True)
        self.assertEqual(got, list(mail.SAMPLE_RECIPIENTS))

    def test_live_send_with_no_recipients_raises(self):
        with self.assertRaises(mail.RecipientError):
            mail.assert_allowed([], sample=False)


class Threading(unittest.TestCase):
    def test_first_wave_opens_the_thread(self):
        t = mail.Thread(subject="Daily Knocks — Raf's Captainship — Sat 9/12")
        self.assertEqual(t.headers_for_next(), {})
        self.assertEqual(t.subject_for_next(), t.subject)

    def test_later_waves_reply_to_the_FIRST_message(self):
        t = mail.Thread(subject="S")
        t.remember("<one@x>")
        t.remember("<two@x>")
        h = t.headers_for_next()
        # In-Reply-To stays the first id: a wave that failed cannot orphan the
        # waves after it.
        self.assertEqual(h["In-Reply-To"], "<one@x>")
        self.assertIn("<two@x>", h["References"])
        self.assertTrue(t.subject_for_next().startswith("Re: "))

    def test_subject_never_drifts_between_waves(self):
        subj = mail.subject_for("Raf's Captainship", dt.date(2026, 9, 12),
                                sample=True)
        t = mail.Thread(subject=subj)
        t.remember("<one@x>")
        self.assertEqual(t.subject_for_next(), "Re: " + subj)

    def test_subject_is_date_first_exactly_as_raf_wrote_it(self):
        self.assertEqual(
            mail.subject_for("Raf's Captainship", dt.date(2026, 9, 12),
                             sample=True),
            "Sat 9/12 - Daily Knocks - Raf's Captainship")

    def test_thread_survives_a_round_trip_through_state(self):
        t = mail.Thread(subject="S")
        t.remember("<one@x>")
        back = mail.Thread.from_json(json.loads(json.dumps(t.to_json())), "S")
        self.assertEqual(back.message_id, "<one@x>")
        self.assertEqual(back.headers_for_next()["In-Reply-To"], "<one@x>")


class HarvestedZones(unittest.TestCase):
    def setUp(self):
        self._saved = dict(Z._HARVESTED)

    def tearDown(self):
        Z._HARVESTED = self._saved

    def test_confirmed_table_always_wins(self):
        icd = next(iter(Z.ICD_TIMEZONES))
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "h.json"
            p.write_text(json.dumps({"zones": {icd: "America/Los_Angeles"}}),
                         encoding="utf-8")
            Z.enable_harvested(p)
        self.assertEqual(Z.zone_for(icd), Z.ICD_TIMEZONES[icd])
        self.assertEqual(Z.provenance(icd), "confirmed")

    def test_harvested_places_an_icd_the_table_never_heard_of(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "h.json"
            p.write_text(json.dumps({"zones": {"Brand New": "America/Denver"}}),
                         encoding="utf-8")
            n = Z.enable_harvested(p)
        self.assertEqual(n, 1)
        self.assertEqual(Z.zone_for("brand  new"), "America/Denver")
        self.assertEqual(Z.provenance("Brand New"), "harvested")

    def test_a_missing_file_leaves_the_module_exactly_as_it_was(self):
        self.assertEqual(Z.enable_harvested(Path("no/such/file.json")), 0)
        self.assertIsNone(Z.zone_for("Nobody At All"))

    def test_a_junk_zone_is_not_loaded(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "h.json"
            p.write_text(json.dumps({"zones": {"X": "Mars/Olympus"}}),
                         encoding="utf-8")
            self.assertEqual(Z.enable_harvested(p), 0)


class Ingest(unittest.TestCase):
    def test_split_state_without_a_known_city_stays_out(self):
        recs = {"A": {"city": "Crestview", "state": "FL"},
                "B": {"city": "Dallas", "state": "TX"}}
        res = ingest.reduce_records(recs)
        self.assertNotIn("A", res)
        self.assertEqual(res["B"]["zone"], "America/Chicago")
        self.assertIn("A", ingest.unresolved(recs, res))

    def test_a_zone_survives_a_later_harvest_that_could_not_reread_it(self):
        prev = ingest.merge({}, {"A": {"zone": "America/Chicago", "city": "Dallas",
                                       "state": "TX", "confidence": "city",
                                       "note": ""}}, {})
        after = ingest.merge(prev, {}, {"A": "timeout"})
        self.assertEqual(after["zones"]["A"], "America/Chicago")
        self.assertIn("A", after["unresolved"])

    def test_first_seen_is_not_rewritten_by_a_later_harvest(self):
        one = ingest.merge({}, {"A": {"zone": "America/Chicago", "city": "Dallas",
                                      "state": "TX", "confidence": "city",
                                      "note": ""}}, {})
        two = ingest.merge(one, {"A": {"zone": "America/Chicago", "city": "Dallas",
                                       "state": "TX", "confidence": "city",
                                       "note": ""}}, {})
        self.assertEqual(one["detail"]["A"]["first_seen"],
                         two["detail"]["A"]["first_seen"])


class NoticeWindow(unittest.TestCase):
    def _at(self, y, m, d, hh, mm):
        return dt.datetime(y, m, d, hh, mm, tzinfo=CT).astimezone(dt.timezone.utc)

    def test_fires_after_midnight_about_the_night_that_just_ended(self):
        from automations.captainship_night_knocks import run as R
        # Sunday 00:45 CT reports on SATURDAY's knocking night.
        self.assertEqual(R.notice_due(self._at(2026, 9, 13, 0, 45)),
                         dt.date(2026, 9, 12))

    def test_quiet_at_every_other_hour(self):
        from automations.captainship_night_knocks import run as R
        for hh, mm in ((21, 0), (23, 59), (2, 0), (12, 0)):
            self.assertIsNone(R.notice_due(self._at(2026, 9, 13, hh, mm)))

    def test_no_notice_for_a_sunday_night_nobody_knocked(self):
        from automations.captainship_night_knocks import run as R
        # Monday 00:45 CT would report on Sunday — which is not a knocking day.
        self.assertIsNone(R.notice_due(self._at(2026, 9, 14, 0, 45)))
        self.assertNotIn(6, S.WORKING_WEEKDAYS)


class QuietTicks(unittest.TestCase):
    """The 5-minute agent wakes ~288 times a night. The ticks with nothing owed
    must not read the Sheet — that quota has killed a captainship section
    before (2026-08-23)."""

    def _at(self, hh, mm=0):
        return dt.datetime(2026, 9, 12, hh, mm,
                           tzinfo=CT).astimezone(dt.timezone.utc)

    def test_afternoon_is_outside_every_window(self):
        from automations.captainship_night_knocks import run as R
        for hh in (9, 12, 15, 17, 19):
            self.assertFalse(R.any_zone_in_window(self._at(hh)),
                             "%d:00 CT should be a quiet tick" % hh)

    def test_the_wave_hours_are_inside_one(self):
        from automations.captainship_night_knocks import run as R
        for hh in (20, 21, 23):        # Eastern / Central / Pacific 9 PM local
            self.assertTrue(R.any_zone_in_window(self._at(hh)))

    def test_a_quiet_tick_never_reaches_the_roster(self):
        from automations.captainship_night_knocks import run as R
        called = []
        real, R.rosters_for = R.rosters_for, lambda *a, **k: called.append(1) or {}
        try:
            n = R.tick(self._at(15), send=False, sample=False,
                       captain_keys=["rafael"], logfn=lambda *a, **k: None)
        finally:
            R.rosters_for = real
        self.assertEqual((n, called), (0, []))


class OfficeFailuresReachTheNotice(unittest.TestCase):
    """Eve 2026-09-14: one office's board failing must still reach Raf and Eve,
    even though the captainship's email went out without it."""

    def _night(self):
        data = ST.load(dt.date(1999, 1, 1))   # no such file: a fresh night
        data = ST.record_sent(data, "chan:America/Chicago:1999-01-01", "<m@x>",
                              "chan", {"subject": "S", "message_id": "<m@x>",
                                       "references": ["<m@x>"]})
        return ST.record_failure(data, captain_key="chan", label="Central",
                                 reason="Coel Reif — board unavailable "
                                        "(KnocksPullFailed)", kind="office")

    def test_an_office_failure_is_not_a_wave_failure(self):
        data = self._night()
        self.assertEqual(len(ST.office_failures(data)), 1)
        self.assertEqual(ST.wave_failures(data), [])

    def test_subject_says_the_email_went_but_a_board_is_missing(self):
        from automations.captainship_night_knocks import run as R
        self.assertEqual(R.notice_status(self._night(), expected=1),
                         "sent, 1 office board missing")

    def test_body_names_the_office_to_fix(self):
        from automations.captainship_night_knocks import run as R
        html = R.notice_html(dt.date(1999, 1, 1), self._night(), {},
                             sample=False)
        self.assertIn("need fixing", html)
        self.assertIn("Coel Reif", html)


class RetriesOutliveTheGrace(unittest.TestCase):
    """12/08: 13 Eastern offices failed try 1/3, the 60-min grace closed before
    the next tick, and nobody heard: no retry, no alert, no notice line."""

    NIGHT = dt.date(1999, 1, 5)

    def _data(self):
        data = ST.load(self.NIGHT)
        data["board_tries"] = {ST.office_marker("Sam Park", self.NIGHT): 1,
                               ST.office_marker("Coel Reif", self.NIGHT): 3}
        return data

    def test_a_board_mid_retry_is_stranded_one_out_of_tries_is_not(self):
        from automations.captainship_night_knocks import run as R
        rosters = {"chan": ["Sam Park", "Coel Reif", "Carissa Ng"]}
        self.assertEqual(R.stranded_offices(self._data(), self.NIGHT, rosters),
                         ["Sam Park"])

    def test_a_mailed_office_is_not_stranded(self):
        from automations.captainship_night_knocks import run as R
        data = ST.record_office_sent(self._data(), "Sam Park", self.NIGHT,
                                     "<m>", "chan", ["x@y"])
        self.assertEqual(R.stranded_offices(data, self.NIGHT,
                                            {"chan": ["Sam Park"]}), [])

    def test_notice_names_the_stranded_office(self):
        from automations.captainship_night_knocks import run as R
        html = R.notice_html(self.NIGHT, self._data(), {"chan": ["Sam Park"]},
                             sample=False)
        self.assertIn("Sam Park", html)
        self.assertIn("retries cut short", html)

    def test_eastern_wave_still_due_for_retries_after_the_grace(self):
        from automations.captainship_night_knocks import schedule as S
        # Tue 12/8 9:15 PM Central = 10:15 PM Eastern: 75 min past the wave.
        now = dt.datetime(2026, 12, 8, 21, 15,
                          tzinfo=CT).astimezone(dt.timezone.utc)
        rosters = {"sahil": ["Sahil Multani"]}
        self.assertEqual([d.label for d in S.due(now, rosters)
                          if d.label == "Eastern"], [])
        self.assertEqual([d.label for d in S.due(
            now, rosters, grace=S.RETRY_GRACE_MIN)], ["Eastern"])


class ClosedOffices(unittest.TestCase):
    def test_a_closed_office_leaves_the_roster_even_if_the_board_lists_it(self):
        from automations.captainship_night_knocks import run as R
        self.assertEqual(R._drop_closed({"sahil": ["Andre  Burton", "Sahil Multani"]}),
                         {"sahil": ["Sahil Multani"]})

    def test_a_paused_office_is_left_out_too(self):
        from automations.captainship_night_knocks import run as R
        self.assertEqual(R._drop_closed({"pat": ["Francisco Castillo", "Eric Zech"]}),
                         {"pat": ["Eric Zech"]})

    def test_an_office_off_the_morning_knocks_is_off_this_mail_too(self):
        from automations.captainship_drafts import config as CC
        from automations.captainship_night_knocks import run as R
        board = {"colten": ["Karrington  Moody", "Jose Velasquez"]}
        with mock.patch.object(CC, "DROP_KNOCK_OWNERS", ("Karrington Moody",)):
            self.assertEqual(R._drop_closed(board),
                             {"colten": ["Jose Velasquez"]})
        with mock.patch.object(CC, "DROP_KNOCK_OWNERS", ()):
            self.assertEqual(R._drop_closed(board), board)


class ImmediateAlert(unittest.TestCase):
    """Eve 2026-09-14: a wave's problem is mailed when the wave finishes, not
    at 00:45 — and the 00:45 notice does not repeat it."""

    def _due(self):
        return S.Due(captain_key="chan", label="Central",
                     zones=("America/Chicago",), icds=("Coel Reif",),
                     local_date=dt.date(1999, 1, 1),
                     fire_local=dt.datetime(1999, 1, 1, 21, 0, tzinfo=CT))

    def _data(self):
        data = ST.load(dt.date(1999, 1, 1))
        data = ST.record_sent(data, "chan:America/Chicago:1999-01-01", "<m@x>",
                              "chan", {"subject": "S", "message_id": "<m@x>",
                                       "references": ["<m@x>"]})
        return ST.record_failure(data, captain_key="chan", label="Central",
                                 reason="Coel Reif — board unavailable",
                                 kind="office")

    def test_alert_goes_to_eve_only_and_stamps_the_failure(self):
        from automations.captainship_night_knocks import run as R
        got = []
        real, mail.send_plain = mail.send_plain, \
            lambda s, h, to, logfn=None: got.append((s, h, to)) or "<a@x>"
        try:
            data = R.alert_now(self._due(), self._data(), 1, send=True,
                               logfn=lambda *a, **k: None)
        finally:
            mail.send_plain = real
        self.assertEqual(len(got), 1)
        subject, body, to = got[0]
        self.assertIn("Central wave - 1 office board missing", subject)
        self.assertIn("Coel Reif", body)
        # Eve only (Eve 2026-09-15) — Raf no longer gets failure alerts.
        self.assertEqual(to, ["eve@alphaletemarketing.com"])
        self.assertTrue(ST.failures(data)[0].get("alerted"))

    def test_a_failed_alert_leaves_it_for_the_notice(self):
        from automations.captainship_night_knocks import run as R

        def boom(*a, **k):
            raise OSError("smtp down")
        real, mail.send_plain = mail.send_plain, boom
        try:
            data = R.alert_now(self._due(), self._data(), 1, send=True,
                               logfn=lambda *a, **k: None)
        finally:
            mail.send_plain = real
        self.assertFalse(ST.failures(data)[0].get("alerted"))

    def test_notice_stays_quiet_when_everything_was_already_alerted(self):
        from automations.captainship_night_knocks import run as R
        with tempfile.TemporaryDirectory() as d:
            saved_dir, ST.DIR = ST.DIR, Path(d)
            real_r, R.rosters_for = R.rosters_for, lambda *a, **k: {}
            real_s, mail.send_plain = mail.send_plain, \
                lambda *a, **k: self.fail("notice should not send")
            try:
                data = self._data()
                data["failures"][0]["alerted"] = "1999-01-02T02:00:00+00:00"
                ST.save(dt.date(1999, 1, 1), data)
                n = R.notice(dt.datetime.now(dt.timezone.utc), send=True,
                             sample=False, captain_keys=["chan"],
                             force_night=dt.date(1999, 1, 1),
                             logfn=lambda *a, **k: None)
            finally:
                ST.DIR, R.rosters_for, mail.send_plain = saved_dir, real_r, real_s
        self.assertEqual(n, 0)


class SoloOffices(unittest.TestCase):
    """Rafael 2026-10-24: Aaron Nimako gets his own night board with no
    captainship — he is on no roster, so the tick has to add him itself."""

    def test_added_to_the_board_rosters(self):
        from automations.captainship_night_knocks import run as R
        got = R._with_solo({"rafael": ["Kash Rai"]})
        self.assertEqual(got["rafael"], ["Kash Rai"])
        self.assertEqual(got[R.SOLO_KEY], list(R.SOLO_OFFICES))

    def test_not_listed_twice_once_a_captainship_has_him(self):
        from automations.captainship_night_knocks import run as R
        name = R.SOLO_OFFICES[0]
        got = R._with_solo({"chan": [name.upper()]})
        self.assertNotIn(name, got.get(R.SOLO_KEY, []))

    def test_every_solo_office_has_an_owner_address(self):
        from automations.captainship_night_knocks import owners as O
        from automations.captainship_night_knocks import run as R
        for name in R.SOLO_OFFICES:
            self.assertTrue(O.owner_email(name), name)

    def test_every_solo_office_has_a_zone(self):
        from automations.captainship_night_knocks import run as R
        from automations.captainship_night_knocks import zones as Z
        for name in R.SOLO_OFFICES:
            self.assertIn(name, Z.ICD_TIMEZONES)

    def test_no_captainship_in_the_alert_name(self):
        from automations.captainship_night_knocks import run as R
        self.assertNotIn("Solo", R.captain_display(R.SOLO_KEY))


class OfficeRecipients(unittest.TestCase):
    """Raf 2026-09-15: each office's night mail goes only to that office's
    owner. Eve's copy came off 2026-11-19 (replies reach alphaletereporting).
    Nobody else, and no captainship distro."""

    # Old spellings kept in zones.py for offices the board now names
    # differently (Kash Patel = Kash Rai, …) plus Isaiah Thomas — none of them
    # is a name the roster hands the tick today.
    LEGACY = {"Aya Mohamed", "Cyrus Ghaznavi", "Hammad Ahmed", "Kash Patel",
              "Salik Ahmed", "Haytham Ali", "Trang Nguyen", "Isaiah Thomas",
              "Nii Armah"}

    def test_every_scheduled_office_has_an_owner_address(self):
        from automations.captainship_night_knocks import owners as O
        missing = sorted(i for i in Z.ICD_TIMEZONES
                         if i not in self.LEGACY and not O.owner_email(i))
        self.assertEqual(missing, [], "an office with a zone but no owner "
                                      "email is never mailed — add it to "
                                      "owners.OWNER_EMAILS")

    def test_owner_only(self):
        from automations.captainship_night_knocks import run as R
        self.assertEqual(R.office_recipients("Kash Rai", "Kash Rai",
                                             sample=False),
                         ["Palace.kash@gmail.com"])

    def test_canonical_name_is_the_fallback(self):
        from automations.captainship_night_knocks import owners as O
        self.assertEqual(O.owner_email("Nobody On File", "kash  rai"),
                         "Palace.kash@gmail.com")

    def test_no_address_means_nobody_not_a_distro(self):
        from automations.captainship_night_knocks import run as R
        self.assertEqual(R.office_recipients("Nobody On File", "Nobody",
                                             sample=False), [])

    def test_sample_stays_pinned(self):
        from automations.captainship_night_knocks import run as R
        self.assertEqual(R.office_recipients("Kash Rai", "Kash Rai",
                                             sample=True),
                         list(mail.SAMPLE_RECIPIENTS))


class OneMailPerOffice(unittest.TestCase):
    """A tick at 9:02 PM Central with three Central offices: two owners get
    their OWN board and nothing else, the one with no address gets nothing and
    is alerted, and a second tick sends nobody twice."""

    NOW = dt.datetime(2026, 9, 15, 21, 2, tzinfo=CT).astimezone(dt.timezone.utc)

    def _run(self, d, capture, sent, alerts, smtp_fails=None):
        from automations.captainship_night_knocks import run as R
        saved = (ST.DIR, R.rosters_for, R.capture, R._busy, mail.send,
                 mail.send_plain)
        ST.DIR = Path(d)
        R.rosters_for = lambda *a, **k: {
            "rafael": ["Kash Rai", "Cyrus Wade", "Nobody On File"]}
        R.capture = capture
        R._busy = lambda: None

        def fake_send(msg, to, logfn=None):
            if smtp_fails and "Kash" in msg["Subject"]:
                raise smtp_fails.pop()
            sent.append((msg["Subject"], list(to), msg))
            return "<%d@x>" % len(sent)

        mail.send = fake_send
        mail.send_plain = lambda s, h, to, logfn=None: (
            alerts.append((s, h, list(to))) or "<alert@x>")
        real_zone = Z.zone_for
        Z.zone_for = lambda n: "America/Chicago"
        try:
            return R.tick(self.NOW, send=True, sample=False,
                          captain_keys=["rafael"], logfn=lambda *a, **k: None)
        finally:
            (ST.DIR, R.rosters_for, R.capture, R._busy, mail.send,
             mail.send_plain) = saved
            Z.zone_for = real_zone

    def test_each_owner_gets_only_their_own_office(self):
        calls = []

        def capture(due, logfn=None):
            calls.append(tuple(due.icds))
            return [(i, i, None, None) for i in due.icds]

        sent, alerts = [], []
        with tempfile.TemporaryDirectory() as d:
            n = self._run(d, capture, sent, alerts)
            self.assertEqual(n, 2)
            by_subject = {s: to for s, to, _ in sent}
            self.assertEqual(by_subject["Tue 9/15 - Daily Knocks - Kash Rai"],
                             ["Palace.kash@gmail.com"])
            self.assertEqual(by_subject["Tue 9/15 - Daily Knocks - Cyrus Wade"],
                             ["cywadeambient@gmail.com"])
            for subject, _to, msg in sent:
                other = ("Cyrus Wade" if "Kash" in subject else "Kash Rai")
                html = msg.get_body(("html",)).get_content()
                self.assertNotIn(other, html)
                self.assertNotIn("In-Reply-To", msg)
            # The office with no address: mailed to nobody, alerted now.
            self.assertEqual(len(alerts), 1)
            self.assertIn("Nobody On File", alerts[0][1])
            self.assertEqual(alerts[0][2], ["eve@alphaletemarketing.com"])

            # Second tick in the same window: the wave is done, nobody twice.
            sent2, alerts2 = [], []
            self.assertEqual(self._run(d, capture, sent2, alerts2), 0)
            self.assertEqual((sent2, alerts2), ([], []))
            self.assertEqual(len(calls), 1)

    def test_a_tick_that_died_halfway_resends_nobody(self):
        night = dt.date(2026, 9, 15)
        calls = []

        def capture(due, logfn=None):
            calls.append(tuple(due.icds))
            return [(i, i, None, None) for i in due.icds]

        sent, alerts = [], []
        with tempfile.TemporaryDirectory() as d:
            saved, ST.DIR = ST.DIR, Path(d)
            try:
                data = ST.record_office_sent(ST.load(night), "Kash Rai", night,
                                             "<k@x>", "rafael", ["x@y"])
                ST.save(night, data)
            finally:
                ST.DIR = saved
            self._run(d, capture, sent, alerts)
        self.assertEqual(calls, [("Cyrus Wade", "Nobody On File")])
        self.assertEqual([s for s, _, _ in sent],
                         ["Tue 9/15 - Daily Knocks - Cyrus Wade"])

    def test_a_broken_board_goes_to_nobody(self):
        def capture(due, logfn=None):
            out = [("Kash Rai", "Kash Rai", None,
                    "Kash Rai — board unavailable (KnocksPullFailed)"),
                   ("Cyrus Wade", "Cyrus Wade", None, None)]
            return [o for o in out if o[0] in due.icds]

        from automations.captainship_night_knocks import run as R
        sent, alerts = [], []
        with tempfile.TemporaryDirectory() as d:
            for _ in range(R.BOARD_TRIES):
                self._run(d, capture, sent, alerts)
        self.assertEqual([s for s, _, _ in sent],
                         ["Tue 9/15 - Daily Knocks - Cyrus Wade"])
        self.assertEqual(len(alerts), 1)      # only the LAST try alerts Eve
        self.assertIn("board unavailable", alerts[0][1])

    def test_a_stalled_board_is_retried_next_tick(self):
        """11/18: ownerville stalled on Coel Reif's board and he got nothing.
        Now the next tick tries again; once it draws he gets his mail and Eve
        gets no alert."""
        calls = []

        def capture(due, logfn=None):
            calls.append(tuple(due.icds))
            if len(calls) == 1:
                return [("Kash Rai", "Kash Rai", None,
                         "Kash Rai — board unavailable (RuntimeError)"),
                        ("Cyrus Wade", "Cyrus Wade", None, None)]
            return [(i, i, None, None) for i in due.icds]

        sent, alerts = [], []
        with tempfile.TemporaryDirectory() as d:
            self._run(d, capture, sent, alerts)
            self._run(d, capture, sent, alerts)
        self.assertEqual(calls[1], ("Kash Rai", "Nobody On File"))
        self.assertEqual(sorted(s for s, _, _ in sent),
                         ["Tue 9/15 - Daily Knocks - Cyrus Wade",
                          "Tue 9/15 - Daily Knocks - Kash Rai"])
        self.assertTrue(all("board unavailable" not in h
                            for _, h, _ in alerts))

    def test_a_dead_login_is_retried_after_the_grace(self):
        """12/28: the login failed for a whole wave and the grace closed
        before the next tick. The wave is still owed, and goes out."""
        calls, sent, alerts = [], [], []

        def capture(due, logfn=None):
            calls.append(tuple(due.icds))
            if len(calls) == 1:
                raise RuntimeError("ownerville session expired")
            return [(i, i, None, None) for i in due.icds]

        first = self.NOW
        try:
            with tempfile.TemporaryDirectory() as d:
                self._run(d, capture, sent, alerts)
                self.assertEqual(sent, [])
                self.NOW = first + dt.timedelta(minutes=75)
                self._run(d, capture, sent, alerts)
        finally:
            self.NOW = first
        self.assertEqual(len(calls), 2)
        self.assertEqual(sorted(s for s, _, _ in sent),
                         ["Tue 9/15 - Daily Knocks - Cyrus Wade",
                          "Tue 9/15 - Daily Knocks - Kash Rai"])

    def _login_ticks(self, fails, minutes):
        """One tick per entry in `minutes`; the first `fails` captures die.
        Returns (mails sent, alerts, the night's state, stranded offices)."""
        from automations.captainship_night_knocks import run as R
        calls, sent, alerts, first = [], [], [], self.NOW
        night = dt.date(2026, 9, 15)

        def capture(due, logfn=None):
            calls.append(1)
            if len(calls) <= fails:
                raise RuntimeError("ownerville session expired")
            return [(i, i, None, None) for i in due.icds
                    if i != "Nobody On File"]

        try:
            with tempfile.TemporaryDirectory() as d:
                for m in minutes:
                    self.NOW = first + dt.timedelta(minutes=m)
                    self._run(d, capture, sent, alerts)
                saved, ST.DIR = ST.DIR, Path(d)
                try:
                    data = ST.load(night)
                finally:
                    ST.DIR = saved
        finally:
            self.NOW = first
        stranded = R.stranded_offices(
            data, night, {"rafael": ["Kash Rai", "Cyrus Wade"]})
        return sent, alerts, data, stranded

    def test_a_dead_login_that_recovers_alerts_nobody(self):
        """12/30: Jess's and Khalil's Eastern waves went out on the retry."""
        sent, alerts, data, _ = self._login_ticks(1, [0, 5])
        self.assertEqual((len(sent), alerts), (2, []))
        self.assertEqual(ST.wave_failures(data), [])

    def test_a_dead_login_alerts_once_on_the_third_try(self):
        sent, alerts, _, _ = self._login_ticks(9, [0, 5])
        self.assertEqual((sent, alerts), ([], []))
        sent, alerts, _, _ = self._login_ticks(9, [0, 5, 10, 15, 20])
        self.assertEqual((sent, len(alerts)), ([], 1))
        self.assertIn("NOT sent", alerts[0][0])

    def test_a_dead_login_cut_short_still_reaches_the_notice(self):
        _, alerts, _, stranded = self._login_ticks(9, [0])
        self.assertEqual((alerts, stranded), ([], ["Kash Rai", "Cyrus Wade"]))

    def _smtp_ticks(self, fails, minutes):
        """One tick per entry in `minutes`; Kash's send fails `fails` times."""
        def capture(due, logfn=None):
            return [(i, i, None, None) for i in due.icds
                    if i != "Nobody On File"]

        sent, alerts, first = [], [], self.NOW
        smtp = [TimeoutError(60, "Operation timed out") for _ in range(fails)]
        try:
            with tempfile.TemporaryDirectory() as d:
                for m in minutes:
                    self.NOW = first + dt.timedelta(minutes=m)
                    self._run(d, capture, sent, alerts, smtp)
        finally:
            self.NOW = first
        kash = [s for s, _, _ in sent if "Kash" in s]
        return kash, alerts

    def test_a_send_that_works_on_retry_alerts_nobody(self):
        """12/29: Ozzy Centeno's first send timed out, the retry went out."""
        kash, alerts = self._smtp_ticks(1, [0, 5, 10])
        self.assertEqual((len(kash), alerts), (1, []))

    def test_a_send_that_keeps_failing_alerts_once_and_keeps_trying(self):
        kash, alerts = self._smtp_ticks(5, [0, 5, 10, 15, 20])
        self.assertEqual((kash, len(alerts)), ([], 1))
        self.assertIn("email not sent", alerts[0][1])
        kash, alerts = self._smtp_ticks(5, [0, 5, 10, 15, 20, 25, 30])
        self.assertEqual((len(kash), len(alerts)), (1, 1))

    def test_a_failed_send_is_retried_after_the_grace(self):
        kash, alerts = self._smtp_ticks(1, [0, 75])
        self.assertEqual((len(kash), alerts), (1, []))

    def _other_run_mails_kash_meanwhile(self, result):
        """Run one tick whose capture waits while another run mails Kash."""
        night = dt.date(2026, 9, 15)

        def capture(due, logfn=None):
            ST.save(night, ST.record_office_sent(
                ST.load(night), "Kash Rai", night, "<other@x>", "rafael",
                ["Palace.kash@gmail.com"]))
            return result(due)

        sent, alerts = [], []
        with tempfile.TemporaryDirectory() as d:
            self._run(d, capture, sent, alerts)
            saved, ST.DIR = ST.DIR, Path(d)
            try:
                data = ST.load(night)
            finally:
                ST.DIR = saved
        self.assertTrue(ST.office_sent(data, "Kash Rai", night))
        return sent, alerts, data

    def test_mail_sent_by_another_run_meanwhile_is_not_repeated(self):
        sent, _, _ = self._other_run_mails_kash_meanwhile(
            lambda due: [(i, i, None, None) for i in due.icds])
        self.assertEqual([s for s, _, _ in sent],
                         ["Tue 9/15 - Daily Knocks - Cyrus Wade"])

    def test_mail_sent_by_another_run_is_never_reported_missing(self):
        """12/28: five owners had their mail and the notice said they didn't."""
        _, _, data = self._other_run_mails_kash_meanwhile(
            lambda due: [(i, i, None, "%s \u2014 board unavailable (X)" % i)
                         for i in due.icds])
        self.assertNotIn("kash rai:2026-09-15", data.get("board_tries") or {})

    def test_a_failed_capture_keeps_what_another_run_sent(self):
        def boom(due):
            raise RuntimeError("ownerville session expired")
        self._other_run_mails_kash_meanwhile(boom)

    def test_resend_mails_only_the_failed_offices_once(self):
        from automations.captainship_night_knocks import run as R
        night = dt.date(2026, 9, 15)
        calls, sent = [], []

        def capture(due, logfn=None):
            calls.append(tuple(due.icds))
            return [(i, i, None, None) for i in due.icds]

        quiet = lambda *a, **k: None  # noqa: E731
        with tempfile.TemporaryDirectory() as d:
            saved = (ST.DIR, R.rosters_for, R.capture, mail.send)
            real_zone = Z.zone_for
            ST.DIR = Path(d)
            R.rosters_for = lambda *a, **k: {"rafael": ["Kash Rai",
                                                        "Cyrus Wade"]}
            R.capture = capture
            mail.send = lambda msg, to, logfn=None: (
                sent.append(msg["Subject"]) or "<%d@x>" % len(sent))
            Z.zone_for = lambda n: "America/Chicago"
            try:
                ST.save(night, ST.record_failure(
                    ST.load(night), captain_key="rafael", label="Central",
                    reason="Kash Rai — board unavailable (RuntimeError)",
                    kind="office"))
                n = R.resend(night, [], send=True, sample=False,
                             captain_keys=["rafael"], logfn=quiet)
                n2 = R.resend(night, [], send=True, sample=False,
                              captain_keys=["rafael"], logfn=quiet)
            finally:
                (ST.DIR, R.rosters_for, R.capture, mail.send) = saved
                Z.zone_for = real_zone
        self.assertEqual((n, n2), (1, 0))
        self.assertEqual(calls, [("Kash Rai",)])
        self.assertEqual(sent, ["Tue 9/15 - Daily Knocks - Kash Rai"])


class StateFile(unittest.TestCase):
    def test_markers_and_threads_round_trip(self):
        night = dt.date(2026, 9, 12)
        with tempfile.TemporaryDirectory() as d:
            saved, ST.DIR = ST.DIR, Path(d)
            try:
                data = ST.load(night)
                data = ST.record_sent(data, "rafael:America/New_York:2026-09-12",
                                      "<one@x>", "rafael",
                                      {"subject": "S", "message_id": "<one@x>",
                                       "references": ["<one@x>"]})
                ST.save(night, data)
                back = ST.load(night)
                self.assertIn("rafael:America/New_York:2026-09-12",
                              ST.markers(back))
                self.assertEqual(ST.thread_for(back, "rafael")["message_id"],
                                 "<one@x>")
                self.assertFalse(ST.notice_sent(back))
            finally:
                ST.DIR = saved

    def test_a_sent_wave_is_never_sent_twice(self):
        roster = {"rafael": ["Rashad Reed"]}          # confirmed Central
        now = dt.datetime(2026, 9, 12, 21, 2, tzinfo=CT).astimezone(dt.timezone.utc)
        first = S.due(now, roster)
        self.assertEqual(len(first), 1)
        again = S.due(now, roster, done={first[0].marker})
        self.assertEqual(again, [])


class HarvestOwnership(unittest.TestCase):
    """The agent owns the address harvest, so the weekend does not depend on a
    terminal staying open on Eve's laptop."""

    def _at(self, hh, mm=0, day=11):
        return dt.datetime(2026, 9, day, hh, mm,
                           tzinfo=CT).astimezone(dt.timezone.utc)

    def test_stands_down_once_somebody_is_actually_placed(self):
        from automations.captainship_night_knocks import run as R
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "zones.json"
            f.write_text(json.dumps({"zones": {"Rashad Reed": "America/Chicago"}}),
                         encoding="utf-8")
            saved, Z.HARVESTED_JSON = Z.HARVESTED_JSON, f
            try:
                self.assertTrue(R.harvest_landed())
                self.assertFalse(R.maybe_harvest(self._at(22, 5), run_it=False,
                                                 logfn=lambda *a, **k: None))
            finally:
                Z.HARVESTED_JSON = saved

    def test_a_harvest_that_placed_NOBODY_does_not_count_as_done(self):
        """The 2026-09-11 failure: a complete addresses file in which every
        office had failed. Keyed on the file's existence, the retry would have
        stood down for ever on the strength of it."""
        from automations.captainship_night_knocks import run as R
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "zones.json"
            f.write_text(json.dumps({"zones": {}, "unresolved": {"A": "no address"}}),
                         encoding="utf-8")
            saved, Z.HARVESTED_JSON = Z.HARVESTED_JSON, f
            try:
                self.assertFalse(R.harvest_landed())
            finally:
                Z.HARVESTED_JSON = saved

    def test_the_saturday_morning_window_exists(self):
        """Without it the only retry after a Friday-night failure landed at 10
        PM Saturday — hours after the waves it feeds."""
        from automations.captainship_night_knocks import run as R
        sat_morning = dt.datetime(2026, 9, 12, 10, 0, tzinfo=CT)
        thu_morning = dt.datetime(2026, 9, 10, 10, 0, tzinfo=CT)
        self.assertTrue(R.in_harvest_window(sat_morning))
        self.assertFalse(R.in_harvest_window(thu_morning))
        self.assertTrue(R.in_harvest_window(
            dt.datetime(2026, 9, 10, 22, 30, tzinfo=CT)))

    def test_only_after_ten_pm_central(self):
        from automations.captainship_night_knocks import run as R
        from automations.captainship_night_knocks import ingest as I
        with tempfile.TemporaryDirectory() as d:
            saved, I.IN_JSON = I.IN_JSON, Path(d) / "missing.json"
            said = []
            try:
                # 9 PM: the intraday boards are still running on this machine.
                self.assertFalse(R.maybe_harvest(self._at(21, 0), run_it=False,
                                                 logfn=said.append))
                self.assertEqual(said, [])
                # 10 PM: owed, and it says so.
                self.assertFalse(R.maybe_harvest(self._at(22, 5), run_it=False,
                                                 logfn=said.append))
                self.assertTrue(any("harvest owed" in s for s in said), said)
                # Midnight: the 4 AM wave is too close.
                said.clear()
                self.assertFalse(R.maybe_harvest(self._at(0, 30), run_it=False,
                                                 logfn=said.append))
                self.assertEqual(said, [])
            finally:
                I.IN_JSON = saved


if __name__ == "__main__":
    unittest.main()
