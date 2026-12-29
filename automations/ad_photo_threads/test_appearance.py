"""Interviewer appearance check (Megan 2026-12-01). No Slack, no API."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.ad_photo_threads import appearance, config, post
from automations.ad_photo_threads.collect import Candidate, DayReport

D = dt.date(2026, 11, 30)
OFFICE = {"key": "t", "owner": "Test Office", "live_channel": "C_T"}


def cand(name, interviewer, file_id=None):
    c = Candidate(name=name, title_raw="", interviewer=interviewer,
                  qualify="", stars="", source="")
    if file_id:
        c.images = [{"id": file_id}]
    return c


def rep(*cands):
    r = DayReport(day=D, book=None)
    r.candidates = list(cands)
    return r


class FakeSlack:
    def __init__(self):
        self.opened, self.posts, self.uploads, self.pins = [], [], [], []

    def conversations_open(self, users):
        self.opened.append(users)
        return {"channel": {"id": "G_DM"}}

    def chat_postMessage(self, **kw):
        self.posts.append(kw)
        return {"ts": f"TS{len(self.posts)}"}

    def files_upload_v2(self, **kw):
        self.uploads.append(kw)

    def pins_add(self, channel, timestamp):
        self.pins.append(("+", timestamp))

    def pins_remove(self, channel, timestamp):
        self.pins.append(("-", timestamp))


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp()
        p = mock.patch.object(post, "STATE_PATH", Path(d) / "state.json")
        p.start()
        self.addCleanup(p.stop)
        u = mock.patch.object(config, "use", lambda o: None)
        u.start()
        self.addCleanup(u.stop)

    def go(self, r, results, to="live", day=D):
        cl = FakeSlack()
        calls = []

        def check(data, who, fid):
            calls.append(who)
            return results[who]
        got = appearance.run(OFFICE, day, to=to, cl=cl, rep=r, check=check,
                             download=lambda f: (b"img", "png"))
        return got, cl, calls


BAD = {"found": True, "label_seen": "iPhone",
       "problems": [("Background", "unmade bed behind her")], "tile": b"PNG"}
OK = {"found": True, "label_seen": "Candela Ruiz", "problems": [], "tile": b"PNG"}
LOST = {"found": False, "label_seen": "", "problems": [], "tile": b""}


class ShotTests(unittest.TestCase):
    def test_one_shot_per_interviewer_spelling_folded(self):
        r = rep(cand("A", "Candela", "F1"), cand("B", "candela ", "F2"),
                cand("C", "Perla", None), cand("D", "Perla", "F3"), cand("E", "", "F4"))
        got = appearance.first_shots(r)
        self.assertEqual({k: v["id"] for k, v in got.items()},
                         {"Candela": "F1", "Perla": "F3"})

    def test_rules_drop_our_notes(self):
        self.assertNotIn("the rules below are theirs", appearance.rules())
        self.assertIn("official virtual backgrounds", appearance.rules())


class ChristmasBackgroundTests(unittest.TestCase):
    """Approved Christmas backgrounds count as official only in December."""

    def kinds(self, day):
        return [k for k, *_ in appearance.refs(day)]

    def test_december_backgrounds_only_in_december(self):
        self.assertGreaterEqual(self.kinds(dt.date(2026, 12, 15)).count("december"), 9)
        self.assertNotIn("december", self.kinds(dt.date(2027, 1, 2)))
        self.assertNotIn("december", self.kinds(dt.date(2026, 11, 30)))

    def test_regular_official_backgrounds_all_year(self):
        for d in (dt.date(2026, 12, 15), dt.date(2027, 1, 2)):
            self.assertGreaterEqual(self.kinds(d).count("official"), 8)


class GlobeTests(unittest.TestCase):
    def test_globe_read_as_hat_is_dropped(self):
        self.assertTrue(appearance._globe_as_hat(
            "Hair", "Head covered by a blue and white striped hat or headwrap hiding the hair"))
        self.assertFalse(appearance._globe_as_hat("Hair", "Wearing a black beanie"))
        self.assertFalse(appearance._globe_as_hat("Lighting", "blue light on the face"))


class NameTests(unittest.TestCase):
    def test_real_name_is_never_a_name_problem(self):
        for label in ("Ludmila | Alphalete Marketing | HR", "Isabella HR", "EVA HR",
                      "Valentina | Alphalete Marketing", "Hiring manager",
                      "Hiring Manager"):
            self.assertTrue(appearance._name_is_fine("Name on Zoom", label), label)

    def test_generic_tiles_stay_flagged(self):
        for label in ("ARS ZOOM 5", "Christian's iPhone", "HR",
                      "+1 (214) 555-0101", ""):
            self.assertFalse(appearance._name_is_fine("Name on Zoom", label), label)

    def test_someone_elses_tile_is_a_candidate(self):
        for label, who in (("Juan Gutierrez", "Angela"), ("Madison K", "Angela")):
            self.assertFalse(appearance._tile_is_theirs(label, who), label)
        for label, who in (("Angela HR", "Angela"),
                           ("Ludmila | Alphalete Marketing | HR", "Ludmilla"),
                           ("Hiring manager", "Alejandra"), ("ARS ZOOM 5", "Eugenia"),
                           ("", "Ana"), ("Sofía", "Sofia")):
            self.assertTrue(appearance._tile_is_theirs(label, who), label)

    def test_company_name_ars_number_and_hr_nickname_are_theirs(self):
        # 12/29: these five were skipped, and three offices went unchecked.
        for label, who in (("EVA HR", "Evangelina Roca"), ("ARS 24", "Rafaela Ali"),
                           ("Peak Management, Inc.", "Sofia Schilder"),
                           ("VANGUARD MANAGEMENT", "Amy Bustillo"),
                           ("Alphalete Marketing | HR", "Ana")):
            self.assertTrue(appearance._tile_is_theirs(label, who), label)
        for label, who in (("Samuel Acay", "Sharon Moran"),     # the owner
                           ("Jose Velasquez", "Ana"), ("Eva", "Evangelina Roca"),
                           ("Ana HR", "Evangelina Roca"), ("Arsenio", "Rafaela Ali"),
                           ("John | Peak Management", "Sofia Schilder")):
            self.assertFalse(appearance._tile_is_theirs(label, who), label)
        self.assertFalse(appearance._name_is_fine("Name on Zoom", "ARS 24"))
        self.assertTrue(appearance._name_is_fine("Name on Zoom", "VANGUARD MANAGEMENT"))

    def test_owner_is_not_a_person_to_check(self):
        r = rep(cand("A", "Owner", "F1"), cand("B", "Ana", "F2"))
        self.assertEqual(list(appearance.first_shots(r)), ["Ana"])
        self.assertEqual(list(appearance.new_shots(r, set())), ["Ana"])

    def test_office_owner_by_name_is_not_checked(self):
        # Eve 12/8: Drew Tepper interviewed in his own office and got flagged.
        r = rep(cand("A", "Drew Tepper", "F1"), cand("B", "drew", "F2"),
                cand("C", "Andrea", "F3"))
        self.assertEqual(list(appearance.first_shots(r, "Drew Tepper")), ["Andrea"])
        self.assertEqual(list(appearance.new_shots(r, set(), "Drew Tepper")), ["Andrea"])


class RunTests(Base):
    def test_one_day_block_in_the_office_thread_with_all_tiles(self):
        r = rep(cand("A", "Candela", "F1"), cand("B", "Perla", "F2"), cand("C", "Ana", "F3"))
        bad2 = dict(BAD, tile=b"t2")
        got, cl, _ = self.go(r, {"Candela": BAD, "Perla": bad2, "Ana": OK})
        self.assertEqual(got["warned"], 2)
        self.assertEqual(cl.opened, [])                       # no DM
        self.assertEqual(len(cl.posts), 2)                    # week thread + day header
        head = cl.posts[1]
        self.assertEqual((head["channel"], head["thread_ts"]), (config.APPEARANCE_CHANNEL, "TS1"))
        self.assertIn("MONDAY 11/30", head["text"])
        self.assertIn("2 interviewers to talk to about their professional look", head["text"])
        self.assertEqual(len(cl.uploads), 2)                  # one interviewer per message
        self.assertEqual([[f["filename"] for f in u["file_uploads"]] for u in cl.uploads],
                         [["Candela.png"], ["Perla.png"]])
        self.assertTrue(all(u["thread_ts"] == "TS1" for u in cl.uploads))
        self.assertIn("*1. Candela*", cl.uploads[0]["initial_comment"])
        self.assertIn("*2. Perla*", cl.uploads[1]["initial_comment"])
        text = "\n".join([head["text"]] + [u["initial_comment"] for u in cl.uploads])
        self.assertNotIn("<@", text)
        self.assertIn("unmade bed", text)
        self.assertIn("Zoom name: :white_check_mark:", text)   # Background only: name ok
        self.assertNotIn("iPhone", text)
        self.assertNotIn("Ana", text)                         # only the alerts
        self.assertNotIn("appearance", text)

    def _go_failing(self, results, fail_on, r):
        """upload number `fail_on` (1-based) times out, like Jairo 12/21."""
        cl = FakeSlack()
        cl.deleted, cl.updated = [], []
        cl.chat_delete = lambda channel, ts: cl.deleted.append(ts)
        cl.chat_update = lambda channel, ts, text: cl.updated.append((ts, text))
        n = [0]

        def up(c, **kw):
            n[0] += 1
            if n[0] == fail_on:
                raise TimeoutError("The read operation timed out")
            cl.uploads.append(kw)
        with mock.patch.object(post, "upload_with_retry", up):
            with self.assertRaises(TimeoutError):
                appearance.run(OFFICE, D, to="live", cl=cl, rep=r,
                               check=lambda d, w, f: results[w],
                               download=lambda f: (b"img", "png"))
        return cl

    def test_failed_warning_takes_its_empty_header_away(self):
        cl = self._go_failing({"Skyler": BAD}, 1, rep(cand("A", "Skyler", "F1")))
        self.assertEqual(cl.deleted, ["TS2"])               # the day header, not the week thread
        self.assertEqual(post._load_state().get("_appearance_listed", {}), {})
        self.assertEqual(post._load_state().get("_appearance_posted", []), [])

    def test_failed_second_warning_fixes_the_header_count(self):
        r = rep(cand("A", "Ana", "F1"), cand("B", "Bea", "F2"))
        cl = self._go_failing({"Ana": BAD, "Bea": BAD}, 2, r)
        self.assertEqual(cl.deleted, [])
        self.assertEqual(len(cl.updated), 1)
        self.assertEqual(cl.updated[0][0], "TS2")
        self.assertIn("1 interviewer to talk to", cl.updated[0][1])
        self.assertEqual(list(post._load_state()["_appearance_listed"].values()), [1])

    def test_wrong_zoom_name_gets_a_cross_and_the_name(self):
        bad = {"found": True, "label_seen": "ARS ZOOM 5", "tile": b"PNG",
               "problems": [("Name on Zoom", "no own name")]}
        got, cl, _ = self.go(rep(cand("A", "Eugenia", "F1")), {"Eugenia": bad})
        self.assertIn('Zoom name: :x: _"ARS ZOOM 5"_', cl.uploads[0]["initial_comment"])

    def test_cleared_by_hand_is_never_posted(self):
        with mock.patch.object(config, "APPEARANCE_CLEARED", {"t|2026-11-30|ludmila"}):
            got, cl, _ = self.go(rep(cand("A", "Ludmila", "F1")), {"Ludmila": BAD})
        self.assertEqual((got["warned"], cl.uploads), (0, []))

    def test_three_interviewers_one_message_each(self):
        r = rep(cand("A", "Ana", "F1"), cand("B", "Bea", "F2"), cand("C", "Cata", "F3"))
        got, cl, _ = self.go(r, {"Ana": BAD, "Bea": BAD, "Cata": BAD})
        self.assertEqual([len(u["file_uploads"]) for u in cl.uploads], [1, 1, 1])
        self.assertIn("*3. Cata*", cl.uploads[2]["initial_comment"])
        self.assertNotIn("MONDAY", cl.uploads[0]["initial_comment"])

    def test_same_week_thread_second_check_new_week_new_thread(self):
        r = rep(cand("A", "Candela", "F1"))
        self.go(r, {"Candela": BAD}, to="test")
        got, cl, _ = self.go(r, {"Candela": BAD}, to="test", day=D + dt.timedelta(days=1))
        self.assertEqual(len(cl.posts), 1)                            # same week thread:
        self.assertNotIn("WE ", cl.posts[0]["text"])                  # only the day header
        self.assertIn("TUESDAY 12/1", cl.posts[0]["text"])
        self.assertNotIn("update", cl.posts[0]["text"])
        r.candidates.append(cand("B", "Ana", "F2"))
        got, cl, _ = self.go(r, {"Candela": BAD, "Ana": BAD}, to="test", day=D + dt.timedelta(days=1))
        txt = cl.uploads[0]["initial_comment"]                        # 2nd check that day:
        self.assertEqual(cl.posts, [])
        self.assertNotIn("TUESDAY", txt)                              # no header again,
        self.assertNotIn("update", txt)                               # no "update 2",
        self.assertTrue(txt.startswith("*2. Ana*"))                   # numbering goes on
        got, cl, _ = self.go(r, {"Candela": BAD, "Ana": BAD}, to="test", day=D + dt.timedelta(days=7))
        self.assertNotIn("thread_ts", cl.posts[0])                    # new week's thread
        self.assertIn("WE 12.13", cl.posts[0]["text"])
        self.assertEqual(cl.pins, [("-", "TS1"), ("+", "TS1")])       # FakeSlack ts restarts per run

    def test_all_ok_or_not_found_sends_nothing(self):
        r = rep(cand("A", "Candela", "F1"), cand("B", "Perla", "F2"))
        got, cl, _ = self.go(r, {"Candela": OK, "Perla": LOST})
        self.assertEqual((got["ok"], got["not_found"], got["warned"]), (1, 1, 0))
        self.assertEqual(cl.opened + cl.posts + cl.uploads, [])

    def test_same_day_only_a_new_problem_is_posted_again(self):
        r = rep(cand("A", "Candela", "F1"), cand("B", "Candela", "F2"))
        self.go(r, {"Candela": BAD})                           # background
        got, cl, calls = self.go(r, {"Candela": BAD})          # same day, same problem
        self.assertEqual((got["quiet"], got["warned"], cl.uploads), (1, 0, []))
        skin = dict(BAD, problems=[("Skin coverage", "thin straps"),
                                   ("Virtual background", "kitchen")])
        r.candidates.append(cand("C", "Candela", "F3"))
        got, cl, _ = self.go(r, {"Candela": skin})             # new problem that day
        self.assertEqual(got["warned"], 1)
        txt = cl.uploads[0]["initial_comment"]
        self.assertIn("thin straps", txt)
        self.assertNotIn("kitchen", txt)                       # background already said
        got, _, _ = self.go(r, {"Candela": BAD}, day=D + dt.timedelta(days=1))
        self.assertEqual(got["warned"], 1)                     # next day: posted again

    def test_same_rule_with_another_name_is_the_same_problem(self):
        self.assertEqual(appearance._rule("Not too much skin"), appearance._rule("Skin coverage"))
        self.assertEqual(appearance._rule("Background"), appearance._rule("Virtual background"))
        self.assertEqual(appearance._rule("Name on Zoom"), "name")
        self.assertNotEqual(appearance._rule("Hair"), appearance._rule("Lighting"))

    def test_new_uploads_get_checked_on_the_next_tick(self):
        r = rep(cand("A", "Candela", "F1"))
        got, _, calls = self.go(r, {"Candela": OK})
        self.assertEqual(calls, ["Candela"])
        got, _, calls = self.go(r, {"Candela": OK})            # nothing new
        self.assertEqual((calls, got["interviewers"]), ([], 0))
        r.candidates.append(cand("B", "Candela", "F2"))        # new screenshot
        got, cl, calls = self.go(r, {"Candela": BAD})
        self.assertEqual((calls, got["warned"]), (["Candela"], 1))

    def test_one_failed_shot_does_not_lose_the_others(self):
        r = rep(cand("A", "Candela", "F1"), cand("B", "Sofia", "F2"), cand("C", "Mavi", "F3"))
        cl, tried = FakeSlack(), []

        def check(data, who, fid):
            tried.append(who)
            if who == "Sofia":
                raise RuntimeError("model stopped: max_tokens")
            return BAD
        go = lambda chk: appearance.run(OFFICE, D, to="live", cl=cl, rep=r, check=chk,
                                        download=lambda f: (b"img", "png"))
        got = go(check)
        self.assertEqual(tried, ["Candela", "Sofia", "Mavi"])
        self.assertEqual((got["warned"], len(cl.uploads)), (2, 2))
        self.assertEqual([w for w, _ in got["failed"]], ["Sofia"])
        again = []
        go(lambda data, who, fid: again.append(who) or OK)    # next slot: only hers
        self.assertEqual(again, ["Sofia"])

    def test_all_shots_checks_every_one_and_posts_each_person_once(self):
        r = rep(cand("A", "Candela", "F1"), cand("B", "candela ", "F2"), cand("C", "Candela", "F3"))
        by_id = {"F1": OK, "F2": BAD,
                 "F3": dict(BAD, problems=BAD["problems"] + [("Lighting", "too dark")])}
        cl = FakeSlack()
        got = appearance.run(OFFICE, D, to="test", cl=cl, rep=r, all_shots=True,
                             check=lambda data, who, fid: by_id[fid],
                             download=lambda f: (b"img", "png"))
        self.assertEqual((got["checked"], got["warned"], len(cl.uploads)), (3, 1, 1))
        text = cl.uploads[0]["initial_comment"]
        self.assertEqual((text.count("Background"), text.count("Lighting")), (1, 1))

    def test_same_interviewer_never_twice_the_same_day_test_runs_included(self):
        r = rep(cand("A", "Valentina", "F1"))
        self.go(r, {"Valentina": BAD}, to="test")
        got, cl, _ = self.go(r, {"Valentina": BAD}, to="test")
        self.assertEqual((got["warned"], cl.uploads), (0, []))
        got, _, _ = self.go(r, {"Valentina": BAD}, to="live")
        self.assertEqual(got["warned"], 0)
        got, _, _ = self.go(r, {"Valentina": BAD}, to="test", day=D + dt.timedelta(days=1))
        self.assertEqual(got["warned"], 1)                    # another day: posted again

    def test_redo_day_deletes_only_lucys_posts_of_that_day_and_reposts(self):
        r = rep(cand("A", "Valentina", "F1"))
        self.go(r, {"Valentina": BAD}, to="test")                 # Monday 11/30 posted
        cl = FakeSlack()
        cl.auth_test = lambda: {"user_id": "LUCY"}
        msgs = [{"ts": "TS1", "user": "LUCY", "text": "opener"},
                {"ts": "a", "user": "LUCY", "text": ":calendar: *Monday 11/30*"},
                {"ts": "b", "user": "LUCY", "text": "Heads up: ... (Test Office, 11/30)*"},
                {"ts": "c", "user": "LUCY", "text": ":calendar: *MONDAY 11/30*"},
                {"ts": "d", "user": "LUCY", "text": ":calendar: *TUESDAY 12/1*"},
                {"ts": "e", "user": "UCAMILA", "text": "ok, Monday 11/30 talked to her"}]
        cl.conversations_replies = lambda **kw: {"messages": msgs}
        deleted = []
        cl.chat_delete = lambda channel, ts: deleted.append(ts)
        self.assertEqual(appearance.redo_day(OFFICE, D, cl=cl), 3)
        self.assertEqual(deleted, ["a", "b", "c"])
        got, _, _ = self.go(r, {"Valentina": BAD}, to="test")    # posts again
        self.assertEqual(got["warned"], 1)

    def test_test_run_and_preview_set_no_lock(self):
        r = rep(cand("A", "Candela", "F1"))
        got, cl, _ = self.go(r, {"Candela": BAD}, to="preview")
        self.assertEqual(len(cl.opened), 1)                   # --dm: a DM only
        self.assertNotIn("thread_ts", cl.uploads[0])
        got, _, _ = self.go(r, {"Candela": BAD}, to="live")
        self.assertEqual(got["warned"], 1)

    def test_dry_run_posts_nothing(self):
        got, cl, _ = self.go(rep(cand("A", "Candela", "F1")), {"Candela": BAD}, to=None)
        self.assertEqual(cl.opened + cl.uploads, [])


CAMILA, NOBODY = "U07FWSYP3NV", "U_INTERVIEWER"


class SweepTests(Base):
    """Eve 12/8: a ✅ from Perla/Camila/Eve/Megan/Raf takes the warning out."""

    def thread(self, msgs):
        state = post._load_state()
        state["_appearance_threads"] = {"t|2026-11-30": "TS1"}
        post._save_state(state)
        cl = FakeSlack()
        cl.auth_test = lambda: {"user_id": "LUCY"}
        cl.conversations_replies = lambda **kw: {"messages": msgs}
        cl.deleted, cl.updated = [], []
        cl.chat_delete = lambda channel, ts: cl.deleted.append(ts)
        cl.chat_update = lambda channel, ts, text: cl.updated.append((ts, text))
        return cl

    def msgs(self, rx_b=None, rx_c=None):
        ok = lambda u: [{"name": "white_check_mark", "users": [u]}]
        return [{"ts": "TS1", "user": "LUCY", "text": "opener", "reactions": ok(CAMILA)},
                {"ts": "h", "user": "LUCY", "text": appearance.block(D, [1, 2], [])},
                {"ts": "b", "user": "LUCY", "reactions": ok(rx_b) if rx_b else None,
                 "text": "*1. Valentina R*  ·  _11/30_  ·  Zoom name: :white_check_mark:"},
                {"ts": "c", "user": "LUCY", "reactions": ok(rx_c) if rx_c else None,
                 "text": "*2. Violeta*  ·  _11/30_  ·  Zoom name: :white_check_mark:"},
                {"ts": "d", "user": CAMILA, "text": "*1. Valentina R*  ·  _11/30_ fine",
                 "reactions": ok(CAMILA)}]

    def test_check_from_an_approver_deletes_it_and_fixes_the_count(self):
        cl = self.thread(self.msgs(rx_b=CAMILA))
        got = appearance.sweep_ok(cl=cl, today=D)
        self.assertEqual(got, ["t|2026-11-30|valentina r"])
        self.assertEqual(cl.deleted, ["b"])                       # not Camila's own msg
        self.assertEqual(len(cl.updated), 1)
        self.assertEqual(cl.updated[0][0], "h")
        self.assertIn(":warning: 1 interviewer to talk to", cl.updated[0][1])
        self.assertIn("MONDAY 11/30", cl.updated[0][1])

    def test_last_one_cleared_takes_the_header_too(self):
        cl = self.thread(self.msgs(rx_b=CAMILA, rx_c="U088E2KJEV8"))
        appearance.sweep_ok(cl=cl, today=D)
        self.assertEqual(sorted(cl.deleted), ["b", "c", "h"])
        self.assertEqual(cl.updated, [])

    def test_check_from_someone_else_does_nothing(self):
        cl = self.thread(self.msgs(rx_b=NOBODY))
        self.assertEqual(appearance.sweep_ok(cl=cl, today=D), [])
        self.assertEqual((cl.deleted, cl.updated), ([], []))

    def test_cleared_one_is_never_posted_again_that_day(self):
        cl = self.thread(self.msgs(rx_b=CAMILA))
        appearance.sweep_ok(cl=cl, today=D)
        r = rep(cand("A", "Valentina R", "F1"))
        got, cl2, _ = self.go(r, {"Valentina R": BAD}, to="test")
        self.assertEqual((got["warned"], cl2.uploads), (0, []))
        got, _, _ = self.go(r, {"Valentina R": BAD}, to="test", day=D + dt.timedelta(days=1))
        self.assertEqual(got["warned"], 1)                        # another day: posted

    def test_check_clears_only_that_problem_a_new_one_later_is_posted(self):
        msgs = self.msgs(rx_b=CAMILA)
        msgs[2]["text"] += "\n> *Not too much skin:* thin straps"
        cl = self.thread(msgs)
        appearance.sweep_ok(cl=cl, today=D)
        r = rep(cand("A", "Valentina R", "F1"))
        skin = dict(BAD, problems=[("Skin coverage", "straps")])
        got, cl2, _ = self.go(r, {"Valentina R": skin}, to="live")
        self.assertEqual((got["warned"], cl2.uploads), (0, []))   # same thing: no
        got, cl2, _ = self.go(r, {"Valentina R": BAD}, to="test")
        self.assertEqual(got["warned"], 1)                        # background: yes
        self.assertIn("unmade bed", cl2.uploads[0]["initial_comment"])

    def test_old_two_person_message_keeps_each_ones_problems(self):
        t = ("*1. Ana*  ·  _11/30_  ·  Zoom name: :x: _\"ARS ZOOM 5\"_\n> *Lighting:* dark\n\n"
             "*2. Bea*  ·  _11/30_  ·  Zoom name: :white_check_mark:\n> *Hair:* messy")
        got = appearance._items_with_rules(t)
        self.assertEqual(got, [("Ana", 11, 30, {"lighting", "name"}),
                               ("Bea", 11, 30, {"hair"})])

    def test_one_unreadable_thread_does_not_stop_the_others(self):
        # 12/9: one bad thread in state made every tick's sweep die, so
        # Eve+Camila's ✅ on Valentina/Rafaela (rafael) never cleared.
        cl = self.thread(self.msgs(rx_b=CAMILA))
        state = post._load_state()
        state["_appearance_threads"] = {"a|2026-11-30": "GONE", "t|2026-11-30": "TS1"}
        post._save_state(state)
        good = cl.conversations_replies

        def replies(**kw):
            if kw["ts"] == "GONE":
                raise RuntimeError("thread_not_found")
            return good(**kw)
        cl.conversations_replies = replies
        self.assertEqual(appearance.sweep_ok(cl=cl, today=D), ["t|2026-11-30|valentina r"])
        self.assertEqual(cl.deleted, ["b"])
        self.assertIn("a|2026-11-30", post._load_state()["_appearance_threads"])  # not "gone"

    def test_deleted_thread_is_forgotten(self):
        cl = self.thread(self.msgs())
        state = post._load_state()
        state["_appearance_threads"]["a|2026-11-30"] = "GONE"
        post._save_state(state)
        good = cl.conversations_replies

        class Gone(Exception):
            response = type("R", (), {"data": {"ok": False, "error": "thread_not_found"}})()

        def replies(**kw):
            if kw["ts"] == "GONE":
                raise Gone()
            return good(**kw)
        cl.conversations_replies = replies
        appearance.sweep_ok(cl=cl, today=D)
        self.assertEqual(post._load_state()["_appearance_threads"], {"t|2026-11-30": "TS1"})

    def test_empty_thread_is_deleted_and_forgotten(self):
        # Eve 12/16: last ✅ cleared and nobody else wrote in it = thread goes.
        msgs = self.msgs(rx_b=CAMILA, rx_c=CAMILA)[:-1]          # no Camila reply
        cl = self.thread(msgs)
        appearance.sweep_ok(cl=cl, today=D)
        self.assertEqual(sorted(cl.deleted), ["TS1", "b", "c", "h"])
        self.assertEqual(post._load_state()["_appearance_threads"], {})

    def test_thread_with_someones_reply_stays(self):
        cl = self.thread(self.msgs(rx_b=CAMILA, rx_c=CAMILA))
        appearance.sweep_ok(cl=cl, today=D)
        self.assertNotIn("TS1", cl.deleted)
        self.assertIn("t|2026-11-30", post._load_state()["_appearance_threads"])

    def test_already_empty_thread_that_had_warnings_goes(self):
        cl = self.thread([{"ts": "TS1", "user": "LUCY", "text": "opener"}])
        state = post._load_state()
        state["_appearance_listed"] = {"TS1|2026-11-30": 1}
        post._save_state(state)
        appearance.sweep_ok(cl=cl, today=D)
        self.assertEqual(cl.deleted, ["TS1"])

    def test_brand_new_empty_thread_is_left_alone(self):
        cl = self.thread([{"ts": "TS1", "user": "LUCY", "text": "opener"}])
        appearance.sweep_ok(cl=cl, today=D)
        self.assertEqual(cl.deleted, [])

    def test_old_threads_are_left_alone(self):
        cl = self.thread(self.msgs(rx_b=CAMILA))
        self.assertEqual(appearance.sweep_ok(cl=cl, today=D + dt.timedelta(days=21)), [])


class UnpinTests(Base):
    """Eve 12/9: WE 12.6 stayed pinned for offices with no warning this week."""

    def test_past_weeks_unpinned_once_this_week_kept(self):
        state = post._load_state()
        state["_appearance_threads"] = {"frank|2026-11-30": "F1", "rafael|2026-11-30": "R1",
                                        "rafael|2026-12-07": "R2"}
        post._save_state(state)
        cl = FakeSlack()
        got = appearance.unpin_old_weeks(cl=cl, today=dt.date(2026, 12, 9))
        self.assertEqual(sorted(got), ["frank|2026-11-30", "rafael|2026-11-30"])
        self.assertEqual(sorted(cl.pins), [("-", "F1"), ("-", "R1")])
        cl2 = FakeSlack()
        self.assertEqual(appearance.unpin_old_weeks(cl=cl2, today=dt.date(2026, 12, 9)), [])
        self.assertEqual(cl2.pins, [])                            # once only

    def test_failed_unpin_is_tried_again(self):
        state = post._load_state()
        state["_appearance_threads"] = {"frank|2026-11-30": "F1"}
        post._save_state(state)
        cl = FakeSlack()
        cl.pins_remove = mock.Mock(side_effect=RuntimeError("ratelimited"))
        self.assertEqual(appearance.unpin_old_weeks(cl=cl, today=dt.date(2026, 12, 9)), [])
        self.assertEqual(appearance.unpin_old_weeks(cl=FakeSlack(), today=dt.date(2026, 12, 9)),
                         ["frank|2026-11-30"])


class DueTests(Base):
    def test_off_for_other_offices_costs_nothing(self):
        with mock.patch.object(appearance, "run") as run:
            self.assertIsNone(appearance.if_due(OFFICE, dt.datetime(2026, 11, 30, 20, 0)))
            run.assert_not_called()
        self.assertTrue(config.appearance_on("rafael"))

    def test_1015_and_1415_central_on_weekdays_when_on(self):
        with mock.patch.object(config, "APPEARANCE_OFFICES", {"t"}),                 mock.patch.object(appearance, "run", return_value={}) as run:
            for h, m in ((9, 0), (10, 0), (10, 15), (10, 30), (13, 0), (14, 30), (16, 0)):
                appearance.if_due(OFFICE, dt.datetime(2026, 11, 30, h, m))
            appearance.if_due(OFFICE, dt.datetime(2026, 11, 29, 14, 30))   # Sunday
            self.assertEqual(run.call_count, 2)                           # 10:15, 14:30
            self.assertEqual(run.call_args[1]["to"], "live")


class ReadRetryTests(Base):
    """Rafael 12/28: a Slack timeout while reading cost him the afternoon."""

    def ticks(self, build, *times):
        out = []
        with mock.patch.object(config, "APPEARANCE_OFFICES", {"t"}), \
                mock.patch.object(appearance.collect, "_client", FakeSlack), \
                mock.patch.object(appearance.collect, "build", side_effect=build) as b:
            for h, m in times:
                try:
                    out.append(appearance.if_due(OFFICE, dt.datetime(2026, 11, 30, h, m)))
                except appearance.ReadFailed as e:
                    out.append(str(e))
        return out, b

    def test_timeout_is_read_again_on_the_next_tick_then_done(self):
        out, b = self.ticks([TimeoutError("The read operation timed out"), rep()],
                            (14, 15), (14, 30), (14, 45))
        self.assertIsNone(out[0])                      # no alert yet
        self.assertEqual(out[1]["failed"], [])         # second try went through
        self.assertIsNone(out[2])                      # slot done, not run again
        self.assertEqual(b.call_count, 2)

    def test_alerts_once_after_the_retries_and_the_next_slot_still_runs(self):
        boom = TimeoutError("The read operation timed out")
        out, b = self.ticks([boom] * 3 + [rep()],
                            (10, 15), (10, 30), (10, 45), (11, 0), (14, 15))
        self.assertEqual(out[:2], [None, None])
        self.assertIn("timed out", out[2])
        self.assertIsNone(out[3])
        self.assertEqual(out[4]["failed"], [])
        self.assertEqual(b.call_count, 4)

    def test_a_failure_while_posting_does_not_give_the_slot_back(self):
        with mock.patch.object(config, "APPEARANCE_OFFICES", {"t"}), \
                mock.patch.object(appearance, "run", side_effect=TimeoutError("x")) as run:
            with self.assertRaises(TimeoutError):
                appearance.if_due(OFFICE, dt.datetime(2026, 11, 30, 14, 15))
            self.assertIsNone(appearance.if_due(OFFICE, dt.datetime(2026, 11, 30, 14, 30)))
            self.assertEqual(run.call_count, 1)


class ReminderTests(Base):
    def test_once_each_weekday_from_1030_to_1pm_central(self):
        got = [appearance.reminder_due(dt.datetime(2026, 11, 30, h, m))
               for h, m in ((10, 15), (10, 30), (10, 45), (14, 0))]
        self.assertEqual(got, [False, True, False, False])
        self.assertTrue(appearance.reminder_due(dt.datetime(2026, 12, 1, 10, 45)))
        self.assertFalse(appearance.reminder_due(dt.datetime(2026, 12, 2, 13, 0)))
        self.assertFalse(appearance.reminder_due(dt.datetime(2026, 11, 29, 10, 30)))  # Sunday


class OfficialRoomTest(unittest.TestCase):
    def test_white_wall_with_plant_is_the_att_room(self):
        from automations.ad_photo_threads import appearance as a
        self.assertTrue(a._official_room_as_other(
            "Background", "Plain white wall with a plant, no AT&T logo or other "
                          "official background elements visible"))
        self.assertFalse(a._official_room_as_other(
            "Background", "Real bedroom with a bed and closet"))


class MirroredLogoTest(unittest.TestCase):
    def test_mirrored_official_logo_is_not_flagged(self):
        from automations.ad_photo_threads import appearance as a
        self.assertTrue(a._mirrored_logo(
            "Background", "wall shows an unfamiliar logo (not AT&T/Verizon/Box/"
                          "Highline), a generic branded room"))
        self.assertFalse(a._mirrored_logo(
            "Background", "Real bedroom with a bed and closet"))


    def test_always_mirrored_interviewer(self):
        a = appearance
        vno = ("Background", "wall shows a 'vno' logo with red checkmark, not matching "
               "any official AT&T/Verizon/Box Energy/Highline background")   # 12/22
        for who in ("Nicole Garcia", "nicole", "Nicole Paz"):
            self.assertTrue(a._mirrored_person_logo(who, *vno), who)
        for who in ("Garcia", "Nicole Lopez", "Valentina", ""):
            self.assertFalse(a._mirrored_person_logo(who, *vno), who)
        for why in ("Real bedroom with a bed, not an official logo wall",
                    "generic loft office, no official logo"):
            self.assertFalse(a._mirrored_person_logo("Nicole Garcia", "Background", why))
        self.assertFalse(a._mirrored_person_logo("Nicole Garcia", "Lighting", "dim face"))


class TickAlert(unittest.TestCase):
    def test_screenshots_but_no_rows_anywhere_alerts(self):
        ran = {"rafael": {"rows": 0, "shots": 53}, "nii": {"rows": 0, "shots": 9}}
        msg = appearance.tick_alert(ran, [])
        self.assertIn("0 interviewers in all 2 offices", msg)
        self.assertIn("62", msg)

    def test_normal_day_and_quiet_day_say_nothing(self):
        self.assertEqual(appearance.tick_alert({"rafael": {"rows": 20, "shots": 25}}, []), "")
        self.assertEqual(appearance.tick_alert({"rafael": {"rows": 0, "shots": 0}}, []), "")
        self.assertEqual(appearance.tick_alert({}, []), "")

    def test_office_error_alerts(self):
        msg = appearance.tick_alert({"rafael": {"rows": 5, "shots": 5}},
                                    [("george", "SlackApiError: channel_not_found")])
        self.assertIn("george: SlackApiError", msg)

    def test_one_failed_screenshot_alerts(self):
        msg = appearance.tick_alert({"george": {"rows": 5, "shots": 5,
                                                "failed": [("Sofia", "RuntimeError: x")]}}, [])
        self.assertIn("george, Sofia: RuntimeError: x", msg)


class Exempt(unittest.TestCase):
    def test_emilia_lighting_only(self):
        self.assertEqual(appearance._exempt("Emilia Serrano"), {"lighting"})
        self.assertEqual(appearance._exempt("emilia"), {"lighting"})
        self.assertEqual(appearance._exempt("Emilia Gomez"), set())
        self.assertEqual(appearance._exempt("Valentina"), set())
        self.assertEqual(appearance._exempt(""), set())
        self.assertEqual(appearance._rule("Lighting: face has an unnatural greenish tint"), "lighting")


if __name__ == "__main__":
    unittest.main()
