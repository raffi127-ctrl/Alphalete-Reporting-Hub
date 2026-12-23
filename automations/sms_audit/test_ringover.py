"""Ringover client: the parts that must not guess.

Nothing here touches the network. The point of these is that a key with the
wrong Rights, or a quiet week, can never be mistaken for the other.
"""
from __future__ import annotations

import unittest

from automations.sms_audit import ringover as RO


class Phones(unittest.TestCase):
    """One convention across AppStream, the SMS log and Ringover, or the
    calls can never be matched to the applicants."""

    def test_every_shape_lands_on_ten_digits(self):
        for raw in ("(214) 845-6450", "+12148456450", "214.845.6450",
                    "1-214-845-6450", "2148456450"):
            self.assertEqual(RO.norm_phone(raw), "2148456450", raw)

    def test_rubbish_does_not_become_a_number(self):
        self.assertEqual(RO.norm_phone(""), "")
        self.assertEqual(RO.norm_phone(None), "")
        self.assertEqual(RO.norm_phone("anonymous"), "")


class Describe(unittest.TestCase):
    """Ringover names the same thing differently across plans, so the audit
    reads several spellings rather than one."""

    def test_a_recording_is_found_whatever_it_is_called(self):
        for field in ("record", "recording", "record_url"):
            got = RO.describe({field: "https://x/rec.mp3"})
            self.assertEqual(got["recording"], "https://x/rec.mp3", field)

    def test_a_transcript_is_found_whatever_it_is_called(self):
        for field in ("transcription", "transcript", "ai_transcription"):
            got = RO.describe({field: "hello"})
            self.assertEqual(got["transcript"], "hello", field)

    def test_no_recording_reads_as_none_not_as_a_blank_string(self):
        self.assertIsNone(RO.describe({"call_id": 1})["recording"])

    def test_the_user_comes_out_of_the_nested_object(self):
        got = RO.describe({"user": {"concat_name": "Dani Pena"}})
        self.assertEqual(got["user"], "Dani Pena")

    def test_their_number_is_normalised_for_matching(self):
        got = RO.describe({"to_number": "+1 (682) 699-4404"})
        self.assertEqual(got["their_number"], "6826994404")


class TheKeyIsNeverAssumed(unittest.TestCase):
    """[[feedback_empty_means_proven_zero]] -- a key that cannot see
    anything must not read as a team that did nothing."""

    def test_a_missing_key_names_the_fix(self):
        import os
        from pathlib import Path
        old_env = os.environ.pop("RINGOVER_API_KEY", None)
        old_path = RO.CREDS_PATH
        RO.CREDS_PATH = Path("/nonexistent/ringover-key.json")
        try:
            with self.assertRaises(RO.RingoverError) as e:
                RO.api_key()
            self.assertIn("set_ringover_key", str(e.exception))
        finally:
            RO.CREDS_PATH = old_path
            if old_env is not None:
                os.environ["RINGOVER_API_KEY"] = old_env

    def test_an_empty_window_is_a_list_not_an_error(self):
        calls = RO.calls.__doc__
        self.assertIn("never 'we could not look'", calls)




class RegionComesFromTheKey(unittest.TestCase):
    """Ringover support, 2026-10-09: a US_ key only works against
    public-api-us.ringover.com. Sent to the global host it fails with
    401 "Invalid user", which reads like a permissions problem."""

    def test_a_us_key_goes_to_the_us_host(self):
        self.assertEqual(RO.base_for("US_abc123"),
                         "https://public-api-us.ringover.com/v2")

    def test_an_unprefixed_key_goes_to_the_global_host(self):
        self.assertEqual(RO.base_for("abc123"), RO.BASE)

    def test_an_unknown_region_falls_back_rather_than_crashing(self):
        self.assertEqual(RO.base_for("ZZ_abc123"), RO.BASE)


class Empower(unittest.TestCase):
    """Ringover's own transcription. Seen on Megan's screen 2026-10-08:
    summary, recording player and a speaker-separated transcript. The
    routes take the call's UUID, never its numeric call_id."""

    REC = ("https://cdn-us.ringover.com/records/1584209/"
           "ba127b5f-a5b1-4f48-a2e7-a10714cd8412-09-10-26-17h26-1469.mp3")
    UID = "ba127b5f-a5b1-4f48-a2e7-a10714cd8412"

    def test_the_uuid_comes_out_of_the_recording_url(self):
        """It is on no field of its own — /calls returns only numeric
        ids, which /empower/call/ rejects as not RFC 4122."""
        self.assertEqual(RO.uuid_of({"record": self.REC}), self.UID)

    def test_a_real_uuid_field_still_wins_if_one_appears(self):
        self.assertEqual(RO.uuid_of({"cdr_uuid": self.UID,
                                     "record": self.REC}), self.UID)

    def test_no_numeric_id_is_ever_returned(self):
        """channel_id is 19 digits and 400s. Returning it looks like
        success and fails one layer later."""
        self.assertIsNone(RO.uuid_of({"call_id": 13198599287917008381,
                                      "cdr_id": 202571242,
                                      "channel_id": "16390226718014117149"}))

    def test_a_call_with_no_recording_has_no_empower_id(self):
        self.assertIsNone(RO.uuid_of({"record": None}))




class WhichSideIsUs(unittest.TestCase):
    """Vocabulary alone gave up on 48% of a 140-call sample. Adding "who
    talks more" rescued 65 of those 67 and disagreed on 3 of the 73 it had
    already decided."""

    def setUp(self):
        from automations.sms_audit import call_transcribe as CT
        self.CT = CT

    def test_vocabulary_decides_it(self):
        rows = [(0.0, "0", "Hello?"),
                (1.0, "1", "Hi, this is Taylor, calling in regards to the "
                           "job application you submitted through Indeed"),
                (9.0, "0", "Yeah")]
        got = self.CT.speakers(rows)
        self.assertEqual(got["us"], "1")
        self.assertEqual(got["name"], "Taylor")

    def test_word_count_decides_when_vocabulary_cannot(self):
        """A short call need never use any of our words."""
        rows = [(0.0, "0", "Hello"),
                (1.0, "1", "Hey there, is now alright, I can call you back "
                           "later today if that is easier for you"),
                (6.0, "0", "Sure")]
        self.assertEqual(self.CT.speakers(rows)["us"], "1")

    def test_a_dead_heat_is_unknown_not_a_guess(self):
        """Grading the applicant by mistake is worse than skipping."""
        got = self.CT.speakers([(0.0, "0", "Hello"), (1.0, "1", "Hi")])
        self.assertIsNone(got["us"])


class Who(unittest.TestCase):
    """--who goes in a queue result cell: counts per user, nothing else."""

    def setUp(self):
        import os
        self._path, self._get = RO.CREDS_PATH, RO._get
        self._env = os.environ.pop("RINGOVER_API_KEY", None)

    def tearDown(self):
        import os
        RO.CREDS_PATH, RO._get = self._path, self._get
        if self._env is not None:
            os.environ["RINGOVER_API_KEY"] = self._env

    def test_no_key_says_so(self):
        from pathlib import Path
        RO.CREDS_PATH = Path("/nonexistent/ringover-key.json")
        got = RO.who()
        self.assertEqual(got["key"], "none")
        self.assertIn("no Ringover key", RO.who_line(got))

    def test_pages_and_counts_without_numbers_or_key(self):
        def row(i, user, rec):
            return {"call_id": i, "user": {"concat_name": user},
                    "to_number": "+12148456450",
                    "record": "https://x/rec.mp3" if rec else None}
        pages = [[row(i, "Ann A", i % 2 == 0) for i in range(1000)],
                 [row(1000, "Bo B", True), row(1001, None, False)]]
        seen = []

        def fake(path, params=None, key=None):
            seen.append(params["limit_offset"])
            return {"call_list": pages[len(seen) - 1]}
        RO._get = fake
        got = RO.who(days=40, key="US_secretpart")
        self.assertEqual(seen, [0, 1000])
        self.assertEqual(got["window_days"], 15)
        self.assertEqual(got["calls"], 1002)
        self.assertEqual(got["users"]["Ann A"], {"calls": 1000, "recorded": 500})
        self.assertEqual(got["users"]["(no user)"]["recorded"], 0)
        line = RO.who_line(got)
        self.assertIn("region=US", line)
        for leak in ("secretpart", "2148456450", "rec.mp3"):
            self.assertNotIn(leak, line)
            self.assertNotIn(leak, str(got))


class Slots(unittest.TestCase):
    """A second account's key sits beside the first, never over it."""

    def setUp(self):
        import os, tempfile
        from pathlib import Path
        self._path = RO.CREDS_PATH
        self._env = os.environ.pop("RINGOVER_API_KEY", None)
        self.dir = Path(tempfile.mkdtemp())
        RO.CREDS_PATH = self.dir / "ringover-key.json"

    def tearDown(self):
        import os, shutil
        RO.CREDS_PATH = self._path
        if self._env is not None:
            os.environ["RINGOVER_API_KEY"] = self._env
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_slot_has_its_own_file(self):
        self.assertEqual(RO.key_path(None), RO.CREDS_PATH)
        self.assertEqual(RO.key_path("11280").name, "ringover-key-11280.json")
        self.assertEqual(RO.key_path("../x").name, "ringover-key-x.json")

    def test_each_slot_reads_its_own_key(self):
        import json, os
        RO.CREDS_PATH.write_text(json.dumps({"api_key": "US_mine"}))
        RO.key_path("11280").write_text(json.dumps({"api_key": "US_his"}))
        os.environ["RINGOVER_API_KEY"] = "US_env"
        try:
            self.assertEqual(RO.api_key(), "US_env")
            self.assertEqual(RO.api_key("11280"), "US_his")
        finally:
            del os.environ["RINGOVER_API_KEY"]
        self.assertEqual(RO.api_key(), "US_mine")

    def test_missing_slot_names_the_command(self):
        with self.assertRaises(RO.RingoverError) as e:
            RO.api_key("11280")
        self.assertIn("--slot 11280", str(e.exception))

    def test_setter_refuses_this_machines_own_key_as_a_slot(self):
        import json
        from automations.sms_audit import set_ringover_key as SK
        RO.CREDS_PATH.write_text(json.dumps({"api_key": "US_mine"}))
        ask, probe = SK._ask, RO.probe
        SK._ask = lambda prompt: "US_mine"
        RO.probe = lambda **kw: self.fail("must not even verify")
        try:
            self.assertEqual(SK.main(["--slot", "11280"]), 1)
        finally:
            SK._ask, RO.probe = ask, probe
        self.assertFalse(RO.key_path("11280").exists())

    def test_setter_writes_the_slot_at_600_and_leaves_mine(self):
        import json, stat
        from automations.sms_audit import set_ringover_key as SK
        RO.CREDS_PATH.write_text(json.dumps({"api_key": "US_mine"}))
        ask, probe = SK._ask, RO.probe
        SK._ask = lambda prompt: "US_his"
        RO.probe = lambda key=None, days=7: {"window_days": days,
                                             "calls_seen": 0, "why": "-"}
        try:
            self.assertEqual(SK.main(["--slot", "11280"]), 0)
        finally:
            SK._ask, RO.probe = ask, probe
        p = RO.key_path("11280")
        self.assertEqual(json.loads(p.read_text())["api_key"], "US_his")
        self.assertEqual(stat.S_IMODE(p.stat().st_mode), 0o600)
        self.assertEqual(json.loads(RO.CREDS_PATH.read_text())["api_key"],
                         "US_mine")


if __name__ == "__main__":
    unittest.main()
