import datetime as dt
import unittest
from types import SimpleNamespace
from unittest import mock

from automations.ad_photo_threads import unthreaded
from automations.ad_photo_threads.collect import Candidate


def cand(name, title, ad=None):
    return Candidate(name=name, title_raw=title, interviewer="", qualify="",
                     stars="", source="", ad=ad)


class LineTests(unittest.TestCase):
    """Eve 10/29: interviews with no ad go to one pinned thread, not @channel."""
    D = dt.date(2026, 10, 19)

    def test_blank_and_unlisted_say_why(self):
        self.assertIn("Jamar Gray (10/19): no Ad Title",
                      unthreaded.line(self.D, cand("Jamar Gray", ""), True))
        self.assertIn("new ad", unthreaded.line(self.D, cand("Ana", "AT&T Denton"), True))
        self.assertIn("misspelled", unthreaded.line(self.D, cand("Ana", "Sales ???"), False))

    def test_placeholders_count_as_blank(self):
        self.assertIn("no Ad Title", unthreaded.line(self.D, cand("Ana", "N/A"), True))

    def test_placeholder_name_is_not_a_person(self):
        build = lambda d, cl=None, cache=None: SimpleNamespace(  # noqa: E731
            candidates=[cand("N/A", "")])
        self.assertEqual(unthreaded.find(dt.date(2026, 10, 21), build=build), [])


class CheckTests(unittest.TestCase):
    DAY = dt.date(2026, 10, 21)
    MISS = dt.date(2026, 10, 19)

    def run_check(self, state, people, cl, **kw):
        reps = {d: SimpleNamespace(candidates=people if d == self.MISS
                                   else [cand("Ok", "x", ad="k")])
                for d in (self.DAY - dt.timedelta(days=n) for n in range(1, 8))}
        build = lambda d, cl=None, cache=None: reps[d]   # noqa: E731
        with mock.patch.object(unthreaded.post, "_load_state", lambda: state),                 mock.patch.object(unthreaded.post, "_save_state", lambda s: None),                 mock.patch.object(unthreaded.post, "_thread_alive", lambda *a: True):
            return unthreaded.check(self.DAY, "C1", title_only=True, cl=cl, build=build, **kw)

    def client(self):
        cl = mock.Mock()
        n = iter(range(100, 200))
        cl.chat_postMessage.side_effect = lambda **k: {"ts": f"{next(n)}.0"}
        return cl

    def test_one_pinned_thread_no_channel_tag(self):
        state, cl = {}, self.client()
        first = self.run_check(state, [cand("Jamar Gray", "")], cl)
        again = self.run_check(state, [cand("Jamar Gray", ""), cand("Bo", "")], cl)
        self.assertTrue(first["posted"] and again["posted"])
        calls = cl.chat_postMessage.call_args_list
        self.assertEqual(len(calls), 3)              # header + one reply per evening
        self.assertNotIn("thread_ts", calls[0].kwargs)
        self.assertEqual(calls[1].kwargs["thread_ts"], "100.0")
        self.assertEqual(calls[2].kwargs["thread_ts"], "100.0")
        self.assertNotIn("Jamar", calls[2].kwargs["text"])
        self.assertTrue(all("<!channel>" not in c.kwargs["text"] for c in calls))
        cl.pins_add.assert_called_once_with(channel="C1", timestamp="100.0")
        self.assertIn("<@U088E2KJEV8>", calls[1].kwargs["text"])   # Eve
        self.assertNotIn("<@U07FWSYP3NV>", calls[1].kwargs["text"])   # Camila (Eve 11/17)
        self.assertNotIn("<@U07R68ZGHT6>", calls[1].kwargs["text"])   # Perla (Eve 11/17)

    def test_waits_while_appstream_still_looking(self):
        k = "2026-10-19|jamar gray"
        state = {"C1": {"appstream_ads": {k: ""}, "appstream_ads_tries": {k: ["a"]}}}
        cl = self.client()
        got = self.run_check(state, [cand("Jamar Gray", "")], cl, lookup_on=True)
        self.assertEqual((got["waiting"], got["posted"]), (1, False))
        cl.chat_postMessage.assert_not_called()
        state["C1"]["appstream_ads_tries"][k].append("b")
        got = self.run_check(state, [cand("Jamar Gray", "")], cl, lookup_on=True)
        self.assertTrue(got["posted"])

    def test_typed_title_waits_for_the_lookup(self):
        got = self.run_check({}, [cand("Ana", "Unknown ad")], self.client(), lookup_on=True)
        self.assertFalse(got["posted"])
        self.assertEqual(got["waiting"], 1)

    def test_list_office_typed_title_goes_in_right_away(self):
        from automations.ad_photo_threads import config
        with mock.patch.object(config, "TITLE_ONLY", {"x": ["y"]}):
            got = self.run_check({}, [cand("Ana", "Unknown ad")], self.client(), lookup_on=True)
        self.assertTrue(got["posted"])

    def test_placed_later_comes_off_the_list(self):
        state, cl = {}, self.client()
        self.run_check(state, [cand("Jamar Gray", ""), cand("Bo", "")], cl)
        got = self.run_check(state, [cand("Bo", "")], cl)
        self.assertEqual(got["placed"], 1)
        text = cl.chat_update.call_args.kwargs["text"]
        self.assertNotIn("Jamar", text)
        self.assertNotIn("~", text)
        self.assertIn("Bo", text)

    def test_reply_with_nobody_left_is_deleted(self):
        state, cl = {}, self.client()
        self.run_check(state, [cand("Jamar Gray", "")], cl)
        self.run_check(state, [], cl)
        cl.chat_update.assert_not_called()
        cl.chat_delete.assert_called_once_with(channel="C1", ts="101.0")

    def test_failed_edit_stays_open_for_next_evening(self):
        state, cl = {}, self.client()
        self.run_check(state, [cand("Jamar Gray", ""), cand("Bo", "")], cl)
        cl.chat_update.side_effect = RuntimeError("slack down")
        self.run_check(state, [cand("Bo", "")], cl)
        rows = state["C1"]["unplaced"]["replies"]["101.0"]
        self.assertFalse(rows[0][1].startswith("~"))

    def test_dry_run_posts_nothing(self):
        cl = self.client()
        got = self.run_check({}, [cand("Jamar Gray", "")], cl, apply=False)
        self.assertIn("Jamar Gray", got["text"])
        cl.chat_postMessage.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class OrphanTests(unittest.TestCase):
    """Eve 11/4: cross everything first; the alert only after."""
    TODAY = dt.date(2026, 11, 4)         # Wednesday; 10/28 is a closed week
    OLD = dt.date(2026, 10, 28)

    def state(self):
        rows = [[f"{self.OLD.isoformat()}|lux t", "• Lux T (10/28): x", self.OLD.isoformat()],
                [f"{self.OLD.isoformat()}|jo h", "• Jo H (10/28): x", self.OLD.isoformat()],
                [f"{self.OLD.isoformat()}|no one", "• No One (10/28): x", self.OLD.isoformat()]]
        return {"C1": {"unplaced": {"ts": "1.0", "said": [r[0] for r in rows],
                                    "replies": {"2.0": rows}}}}

    def run_place(self, state, apply):
        lux, jo, nobody = cand("Lux T", "-", ad="sales"), cand("Jo H", ""), cand("No One", "")
        jo.already = "2026-10-27|team member"
        rep = SimpleNamespace(candidates=[lux, jo, nobody])
        cl = mock.Mock()
        from automations.ad_photo_threads import weekly
        add = mock.Mock(return_value={"Lux T": "added to 'sales' (1 photo(s))"})
        with mock.patch.object(unthreaded.post, "_load_state", lambda: state), \
                mock.patch.object(unthreaded.post, "_save_state", lambda s: None), \
                mock.patch.object(weekly, "is_weekly", lambda c: True), \
                mock.patch.object(weekly, "add_to_week", add):
            got = unthreaded.place_found(self.TODAY, "C1", apply=apply, cl=cl,
                                         build=lambda d, cl=None, cache=None: rep)
        return got, cl, add

    def test_only_found_ones_get_crossed_out(self):
        state = self.state()
        got, cl, add = self.run_place(state, True)
        add.assert_called_once()
        rows = state["C1"]["unplaced"]["replies"]["2.0"]
        self.assertTrue(rows[0][1].startswith("~"))     # posted in its thread
        self.assertTrue(rows[1][1].startswith("~"))     # already on an ad
        self.assertFalse(rows[2][1].startswith("~"))    # still nobody knows
        self.assertIn("stays open", got["2026-10-28 no one"])
        cl.chat_update.assert_called_once()
        text = cl.chat_update.call_args.kwargs["text"]
        self.assertNotIn("Lux T", text)
        self.assertIn("No One", text)

    def test_without_apply_nothing_changes(self):
        state = self.state()
        _, cl, _ = self.run_place(state, False)
        cl.chat_update.assert_not_called()
        self.assertFalse(state["C1"]["unplaced"]["replies"]["2.0"][0][1].startswith("~"))

    def test_retag_says_open_names_again_to_the_channel(self):
        from automations.ad_photo_threads import config
        state = self.state()
        state["C1"]["unplaced"]["replies"]["2.0"][0][1] = "~• Lux T (10/28): x~ ✅ placed"
        cl = mock.Mock()
        cl.chat_postMessage.return_value = {"ts": "9.0"}
        with mock.patch.object(unthreaded.post, "_load_state", lambda: state), \
                mock.patch.object(unthreaded.post, "_save_state", lambda s: None), \
                mock.patch.object(config, "NO_AD_TAG_CHANNEL", {"C1"}):
            self.assertEqual(len(unthreaded.retag(self.TODAY, "C1", cl=cl)), 2)
            cl.chat_postMessage.assert_not_called()
            unthreaded.retag(self.TODAY, "C1", apply=True, cl=cl)
        kw = cl.chat_postMessage.call_args.kwargs
        self.assertEqual(kw["thread_ts"], "1.0")
        self.assertIn("<!channel>", kw["text"])
        self.assertNotIn("<@", kw["text"])
        self.assertNotIn("Lux", kw["text"])
        self.assertEqual(list(state["C1"]["unplaced"]["replies"]), ["9.0"])
        cl.chat_delete.assert_called_once_with(channel="C1", ts="2.0")

    def test_other_channels_keep_their_tags(self):
        text = unthreaded.reply_text(self.TODAY, ["x"], "C1")
        self.assertIn("<@U088E2KJEV8>", text)                # Eve only (11/17)
        self.assertNotIn("<@U07FWSYP3NV>", text)
        self.assertNotIn("<@U07R68ZGHT6>", text)
        self.assertNotIn("<!channel>", text)

    def test_an_answered_name_may_open_its_thread(self):
        from automations.ad_photo_threads import config, weekly
        state = self.state()
        rep = SimpleNamespace(candidates=[cand("No One", "", ad="handshake x")])
        add = mock.Mock(return_value={})
        with mock.patch.object(unthreaded.post, "_load_state", lambda: state), \
                mock.patch.object(weekly, "is_weekly", lambda c: True), \
                mock.patch.object(weekly, "add_to_week", add), \
                mock.patch.object(config, "NO_AD_ANSWERS", {"2026-10-28|no one": "Handshake X"}):
            unthreaded.place_found(self.TODAY, "C1", cl=mock.Mock(),
                                   build=lambda d, cl=None, cache=None: rep)
        self.assertEqual(add.call_args.kwargs["open_for"], {"no one"})

    def test_kash_typo_ad_is_one_ad(self):
        from automations.ad_photo_threads import config
        book = unthreaded.collect.TitleBook(
            ["Entry Level Business Managemer"] + ["Entry Level Assistant Manager ? Fort Worth TX"] * 5,
            aliases=config._ALIASES["kash"])
        for t in ("Entry Level Business Managemer", "Entry Level Buisness Managemer"):
            self.assertEqual(book.resolve(t), "entry level business manager")
        self.assertEqual(book.display("entry level business manager"), "Entry Level Business Manager")

    def test_tidy_cleans_what_was_crossed_out_before(self):
        state = self.state()
        state["C1"]["unplaced"]["replies"]["2.0"][0][1] = "~• Lux T (10/28): x~ ✅ placed"
        state["C1"]["unplaced"]["replies"]["3.0"] = [
            ["2026-10-29|ann", "~• Ann (10/29): x~ ✅ placed", "2026-10-30"]]
        cl = mock.Mock()
        with mock.patch.object(unthreaded.post, "_load_state", lambda: state):
            listed = unthreaded.tidy("C1", cl=cl)
            cl.chat_update.assert_not_called()
            unthreaded.tidy("C1", apply=True, cl=cl)
        self.assertEqual(set(listed), {"2.0", "3.0"})
        self.assertEqual(cl.chat_update.call_count, 2)     # pinned header + reply 2.0
        self.assertNotIn("Lux T", cl.chat_update.call_args.kwargs["text"])
        cl.chat_delete.assert_called_once_with(channel="C1", ts="3.0")

    def test_only_leaves_the_names_asked_about(self):
        state = {"C1": {"unplaced": {"ts": "1.0", "said": ["2026-01-07|ann"], "replies": {
            "2.0": [["2026-01-07|ann", "• Ann (1/7): x", "2026-01-10"]]}}}}
        cl, saved = mock.Mock(), []
        with mock.patch.object(unthreaded.post, "_load_state", lambda: state), \
                mock.patch.object(unthreaded.post, "_save_state", saved.append):
            text = unthreaded.only("C1", "2.0", ["2026-01-09|bob"], apply=True, cl=cl)
        self.assertIn("• Bob (1/9): no Ad Title", text)
        self.assertNotIn("Ann", text)
        cl.chat_update.assert_called_once_with(channel="C1", ts="2.0", text=text)
        self.assertIn("2026-01-09|bob", saved[0]["C1"]["unplaced"]["said"])

    def test_typed_title_waits_for_the_lookup_too(self):
        self.assertTrue(unthreaded.still_trying(self.OLD, cand("Ana B", "Sales ???"), {}, True))

    def test_already_placed_row_is_no_orphan(self):
        c = cand("Jo H", "")
        c.already = "2026-10-27|team member"
        build = lambda d, cl=None, cache=None: SimpleNamespace(candidates=[c])  # noqa: E731
        self.assertEqual(unthreaded.find(self.TODAY, build=build), [])


class SamePersonTests(unittest.TestCase):
    def test_other_spelling_nearby_with_an_ad(self):
        from automations.ad_photo_threads import collect, config
        rows = [{config.COL_NAME: "Jodens Hyacinthe", config.COL_DATE: "10/27/2026", config.COL_TITLE: "Team"},
                {config.COL_NAME: "Jodens Hyacinthie", config.COL_DATE: "10/28/2026", config.COL_TITLE: ""}]
        book = SimpleNamespace(resolve=lambda t: "team" if t else None)
        c = cand("Jodens Hyacinthie", "")
        self.assertEqual(collect.same_person_row(c, dt.date(2026, 10, 28), {"t": rows}, book),
                         "2026-10-27|team")
        self.assertEqual(collect.same_person_row(c, dt.date(2026, 12, 28), {"t": rows}, book), "")


class CallListTests(unittest.TestCase):
    """Eve 10/24: a blank Ad Title is looked up on the Call List before the
    channel is asked -- only when it's one ad the office already runs."""
    D = dt.date(2026, 10, 22)

    def setUp(self):
        from automations.ad_photo_threads.titles import TitleBook
        self.book = TitleBook(["AT&T Sales Agent, McKinney, TX"] * 3
                              + ["AT&T Team Member, Frisco, TX"] * 3)

    def ad(self, seen, name="Carlo Palacio", oids=("22583",)):
        from automations.ad_photo_threads import collect
        return collect.call_list_ad(cand(name, ""), self.D, set(oids), self.book, seen=seen)

    def test_one_running_ad_fills_it(self):
        seen = {("22583", "carlo palacio"): [(dt.date(2026, 10, 20), "AT&T Sales Agent, McKinney, TX")]}
        self.assertEqual(self.ad(seen), self.book.resolve("AT&T Sales Agent, McKinney, TX"))

    def test_two_ads_stay_asked(self):
        seen = {("22583", "carlo palacio"): [(dt.date(2026, 10, 20), "AT&T Sales Agent, McKinney, TX"),
                                             (dt.date(2026, 10, 21), "AT&T Team Member, Frisco, TX")]}
        self.assertIsNone(self.ad(seen))

    def test_an_ad_with_no_thread_is_not_started(self):
        seen = {("22583", "carlo palacio"): [(dt.date(2026, 10, 20), "Verizon Retail Associate, Plano, TX")]}
        self.assertIsNone(self.ad(seen))

    def test_other_office_or_too_old_or_later_does_not_count(self):
        ad = "AT&T Sales Agent, McKinney, TX"
        self.assertIsNone(self.ad({("11280", "carlo palacio"): [(dt.date(2026, 10, 20), ad)]}))
        self.assertIsNone(self.ad({("22583", "carlo palacio"): [(dt.date(2026, 7, 1), ad)]}))
        self.assertIsNone(self.ad({("22583", "carlo palacio"): [(dt.date(2026, 10, 23), ad)]}))

    def test_placeholders_are_blank(self):
        from automations.ad_photo_threads import collect
        self.assertTrue(all(collect.blank_title(s) for s in ["", " ", "-", "N/A", "none"]))
        self.assertFalse(collect.blank_title("AT&T Sales Agent"))
        self.assertTrue(collect.blank_title("-----"))


class SweepOldNotesTests(unittest.TestCase):
    """Eve 10/30: the old @channel notes come down; their people get placed."""
    DAY = dt.date(2026, 10, 30)

    def test_landed_placed_rest_threaded_notes_deleted(self):
        d = dt.date(2026, 10, 27)
        people = [cand("Ana Ruiz", "AT&T Agent", ad="k"), cand("Bo Lee", "")]
        build = lambda day, cl=None, cache=None: SimpleNamespace(  # noqa: E731
            candidates=people if day == d else [])
        state = {"C1": {"unthreaded_said": ["2026-10-27|ana ruiz", "2026-10-27|bo lee",
                                            "2026-10-01|old one"]}}
        cl = mock.Mock()
        cl.auth_test.return_value = {"user_id": "ULUCY"}
        cl.conversations_history.return_value = {"messages": [
            {"ts": "1793100000.1", "user": "ULUCY", "text": "<!channel> 2 1st rounds didn't land on any ad thread:"},
            {"ts": "1793100000.2", "user": "UEVE", "text": "how can we fix this? didn't land on any ad thread"},
            {"ts": "1793100000.3", "user": "ULUCY", "text": "something else"}]}
        n = iter(range(100, 200))
        cl.chat_postMessage.side_effect = lambda **k: {"ts": f"{next(n)}.0"}
        added = {}
        with mock.patch.object(unthreaded.post, "_load_state", lambda: state), \
                mock.patch.object(unthreaded.post, "_save_state", lambda s: None), \
                mock.patch.object(unthreaded.post, "_pin", lambda *a: None), \
                mock.patch.object(unthreaded.post, "add_photos",
                                  lambda rep, ch, names, cl=None: added.update(
                                      {x: "added 1 photo(s)" for x in names}) or
                                  {x: "added 1 photo(s)" for x in names}), \
                mock.patch("automations.ad_photo_threads.weekly.is_weekly", lambda ch: False):
            dry = unthreaded.sweep_old(self.DAY, "C1", title_only=False,
                                       since=dt.date(2026, 10, 14), cl=cl, build=build)
            self.assertEqual(dry["landed"], ["2026-10-27|ana ruiz"])
            self.assertEqual(dry["no_ad"], ["2026-10-27 Bo Lee"])
            cl.chat_delete.assert_not_called()
            cl.chat_postMessage.assert_not_called()
            got = unthreaded.sweep_old(self.DAY, "C1", title_only=False, apply=True,
                                       since=dt.date(2026, 10, 14), cl=cl, build=build)
        self.assertEqual(added, {"Ana Ruiz": "added 1 photo(s)"})
        self.assertEqual(got["deleted"], 1)
        cl.chat_delete.assert_called_once_with(channel="C1", ts="1793100000.1")
        reply = cl.chat_postMessage.call_args_list[-1].kwargs["text"]
        self.assertIn("Bo Lee (10/27)", reply)
        for u in unthreaded.TAG_USERS:
            self.assertIn(f"<@{u}>", reply)
        self.assertNotIn("<!channel>", reply)
