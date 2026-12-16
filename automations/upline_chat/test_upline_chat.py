"""python -m unittest automations.upline_chat.test_upline_chat

Pure rules only -- nothing here reads a Sheet, opens Messages or sends.
"""
from __future__ import annotations

import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from automations.upline_chat import config as C
from automations.upline_chat import people as P
from automations.upline_chat import run as R

UPLINES = {"Raf": "+19370000001", "Bas": "+18170000002", "JD": "+12100000003",
           "Al": "+18170000004", "Alisson": "+14320000005",
           "Tiffani": "+14690000006"}


def _p(name, tue="Here", trainer="", row=1, mon="CR"):
    return SimpleNamespace(name=name, row=row, tab="Sales Board WE 12.6",
                           trainer=trainer, roll={0: mon, 1: tue})


def _plan(people, obcl=None, leaders=None, contacts=None):
    from automations.apex_new_starts import obcl as AO
    book = {}
    for name, num in (obcl or {}).items():
        f, l = AO.split_name(name)
        book.setdefault(AO._key(f, l), set()).add(num)
    tb = P.TrainerBook(leaders=leaders or {}, contacts=contacts or {})
    return P.plan(people, UPLINES, book, tb)


class Names(unittest.TestCase):
    def test_nickname_wins(self):
        self.assertEqual(P.chat_first("Katelin  (Katie) Harvey"), "Katie")
        self.assertEqual(P.chat_first("Donnell (Donney) Allen"), "Donney")

    def test_tags_are_not_nicknames(self):
        self.assertEqual(P.nickname("Khalil Lofton (NC) (Wk 2)"), "")
        self.assertEqual(P.strip_parens("Khalil Lofton (NC) (Wk 2)"),
                         "Khalil Lofton")

    def test_raf_format(self):
        self.assertEqual(P.chat_names(["Macie Smith"]),
                         {"Macie Smith": "Macie Upline Chat"})

    def test_same_first_name_gets_last_initial(self):
        out = P.chat_names(["Daniel Frie", "Daniel Tubman", "Sean Portman"])
        self.assertEqual(out["Daniel Frie"], "Daniel F Upline Chat")
        self.assertEqual(out["Daniel Tubman"], "Daniel T Upline Chat")
        self.assertEqual(out["Sean Portman"], "Sean Upline Chat")

    def test_trainer_who_is_an_upline(self):
        self.assertEqual(P.upline_for("Bas"), "Bas")
        self.assertEqual(P.upline_for("AL"), "Al")
        self.assertIsNone(P.upline_for("Jay Turnage (Wk 2)"))


class WhoGetsAChat(unittest.TestCase):
    def test_tuesday_marks(self):
        # "Here" = Here / Hwk1C (green) and Late (yellow) -- Megan 2026-12-05.
        people = [_p("A One", "Here"), _p("B Two", "Hwk1C"), _p("C Three", "Late"),
                  _p("D Four", "Off"), _p("E Five", "O-NA"), _p("F Six", ""),
                  _p("G Seven", "CR")]
        obcl = {n.name: "+1469555000%d" % i for i, n in enumerate(people)}
        out = {c.name: c.skip for c in _plan(people, obcl)}
        self.assertEqual(out["A One"], "")
        self.assertEqual(out["B Two"], "")
        self.assertEqual(out["C Three"], "")
        self.assertIn("Off", out["D Four"])
        self.assertIn("O-NA", out["E Five"])
        self.assertEqual(out["F Six"], "Tuesday is blank")
        self.assertIn("CR", out["G Seven"])

    def test_terminated_monday_gets_nothing(self):
        out = _plan([_p("A One", "Here", mon="T")], {"A One": "+14695550000"})
        self.assertEqual(out[0].skip, "terminated")

    def test_no_number_no_chat(self):
        out = _plan([_p("Zyon Wells")], {})
        self.assertIn("not on this week's OBCL", out[0].skip)

    def test_two_numbers_no_chat(self):
        from automations.apex_new_starts import obcl as AO
        book = {AO._key("A", "One"): {"+14695550000", "+14695550001"}}
        out = P.plan([_p("A One")], UPLINES, book, P.TrainerBook())
        self.assertIn("two different numbers", out[0].skip)


class Trainers(unittest.TestCase):
    def test_sure_trainer_is_added(self):
        c = _plan([_p("A One", trainer="Jay Turnage (Wk 2)")],
                  {"A One": "+14695550000"},
                  contacts={"Jay Turnage": "+12670000000"})[0]
        self.assertEqual(c.trainer_status, "added")
        self.assertIn("+12670000000", c.recipients)
        self.assertEqual(len(c.recipients), 8)    # 6 uplines + new start + trainer
        self.assertEqual(c.notes(), [])

    def test_disagreeing_sources_means_unsure(self):
        from automations.new_start_followup import roster as roster_mod
        c = _plan([_p("A One", trainer="Jay Turnage")],
                  {"A One": "+14695550000"},
                  leaders={roster_mod._norm("Jay Turnage"): {"+12670000001"}},
                  contacts={"Jay Turnage": "+12670000000"})[0]
        self.assertEqual(c.trainer_status, "unsure")
        self.assertEqual(len(c.recipients), 7)
        self.assertIn("Your leader, Jay Turnage, isn't in this chat yet", c.notes()[0])

    def test_unknown_trainer_is_named_in_chat(self):
        c = _plan([_p("A One", trainer="Milagors Colon")],
                  {"A One": "+14695550000"})[0]
        self.assertEqual(c.trainer_status, "unsure")
        self.assertIn("Milagors Colon", R.welcome(c))

    def test_blank_trainer(self):
        c = _plan([_p("A One")], {"A One": "+14695550000"})[0]
        self.assertEqual(c.trainer_status, "blank")
        self.assertEqual(c.notes(), [C.TRAINER_BLANK])

    def test_upline_trainer_not_added_twice(self):
        c = _plan([_p("A One", trainer="Bas")], {"A One": "+14695550000"})[0]
        self.assertEqual(c.trainer_status, "upline")
        self.assertEqual(len(c.recipients), 7)

    def test_one_word_name_never_from_contacts(self):
        # 'Pranish' alone is too thin to call a Contacts match sure.
        with mock.patch("automations.new_start_followup.contacts_google."
                        "numbers_for", return_value={}) as nf, \
             mock.patch("automations.new_start_followup.roster.load",
                        side_effect=RuntimeError("no roster in test")):
            P.trainer_book(["Pranish", "Jay Turnage (Wk 2)"], log=lambda *_: None)
        asked = nf.call_args[0][0]
        self.assertNotIn("Pranish", asked)
        self.assertIn("Jay Turnage", asked)


class Welcome(unittest.TestCase):
    def test_one_line_when_trainer_added(self):
        c = _plan([_p("Macie Smith", trainer="Jay Turnage")],
                  {"Macie Smith": "+14695550000"},
                  contacts={"Jay Turnage": "+12670000000"})[0]
        self.assertEqual(R.welcome(c),
                         "Welcome to the team, Macie! 🎉 This is your upline chat. "
                         "Everyone in here is here to personally help you, so "
                         "reach out anytime!")
        self.assertEqual(c.chat_name, "Macie Upline Chat")

    def test_blank_trainer_asks_support_team(self):
        c = _plan([_p("Macie Smith")], {"Macie Smith": "+14695550000"})[0]
        self.assertTrue(R.welcome(c).endswith(
            "\nYour leader isn't in this chat yet. Support team, can you "
            "please add them? 🙂"))


class RightChatGuard(unittest.TestCase):
    """Nothing is renamed or left unless the open chat's members are exactly
    this chat's (Lucy 1 steps through ~160 chats, most of them other groups)."""

    HANDLES = ["+14695550000", "+12145550001", "+12145550002"]

    def _els(self, descs):
        return [{"id": "AvatarView-GroupParticipant-AddToContactsButton",
                 "desc": d, "role": "AXButton"} for d in descs]

    def test_exact_members_match(self):
        from automations.upline_chat import chat as CH
        els = self._els(["+1 (469) 555-0000", "(214) 555-0001", "+1 (214) 555-0002"])
        self.assertEqual(CH.wrong_chat_reason(els, self.HANDLES, "+14695550000"), "")

    def test_missing_new_start(self):
        from automations.upline_chat import chat as CH
        els = self._els(["(214) 555-0001", "(214) 555-0002", "(214) 555-0003"])
        self.assertIn("new start", CH.wrong_chat_reason(els, self.HANDLES, "+14695550000"))

    def test_extra_person(self):
        from automations.upline_chat import chat as CH
        els = self._els(["(469) 555-0000", "(214) 555-0001", "(214) 555-0002",
                         "(214) 555-0009"])
        self.assertTrue(CH.wrong_chat_reason(els, self.HANDLES, "+14695550000"))

    def test_new_start_shown_by_contact_name(self):
        # Jacqueline 12/9: in Lucy 1's Contacts, so the panel shows her NAME.
        from automations.upline_chat import chat as CH
        els = self._els(["Jacqueline Alvizo", "(214) 555-0001", "(214) 555-0002"])
        self.assertEqual(CH.wrong_chat_reason(els, self.HANDLES, ["+14695550000"],
                                              first="Jacqueline"), "")
        self.assertTrue(CH.wrong_chat_reason(els, self.HANDLES, ["+14695550000"],
                                             first="Macie"))

    def test_uplines_shown_by_contact_name(self):
        # Lucy 1, 12/9: two uplines are in her Contacts -> names, not numbers.
        from automations.upline_chat import chat as CH
        els = self._els(["(469) 555-0000", "Raf", "Bas"])
        self.assertEqual(CH.wrong_chat_reason(els, self.HANDLES, ["+14695550000"]), "")

    def test_names_must_add_up(self):
        from automations.upline_chat import chat as CH
        els = self._els(["(469) 555-0000", "Raf", "(214) 555-0001", "(214) 555-0001"])
        self.assertTrue(CH.wrong_chat_reason(els, self.HANDLES + ["+12145550003"],
                                             ["+14695550000"]))

    def test_stray_number_same_count(self):
        from automations.upline_chat import chat as CH
        els = self._els(["(469) 555-0000", "(214) 555-0001", "(214) 555-0009"])
        self.assertIn("doesn't", CH.wrong_chat_reason(els, self.HANDLES, "+14695550000"))


class TuesdayRunNamesAfterMaking(unittest.TestCase):
    """2026-12-09: the old per-chat System Events rename can't see Messages'
    details panel on macOS 26. A live run makes every chat, THEN runs the one
    finish_pending pass -- and never the old name_and_leave."""

    def test_make_then_one_finish_pass(self):
        from automations.upline_chat import chat as CH
        from automations.new_start_followup import pair_chat
        c = _plan([_p("Macie Smith")], {"Macie Smith": "+14695550000"})[0]
        c.tuesday = "Here"
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(C, "STATE_PATH", Path(d) / "s.json"), \
             mock.patch.object(R, "on_lucy_1", return_value=True), \
             mock.patch.object(R, "build", return_value=(
                 "WE", dt.date(2026, 12, 7), UPLINES, [c])), \
             mock.patch.object(R.time, "sleep"), \
             mock.patch.object(pair_chat, "list_chats", return_value=[]), \
             mock.patch.object(pair_chat, "find_shortcut", return_value="x"), \
             mock.patch.object(CH, "open_group") as og, \
             mock.patch.object(CH, "wait_for_chat", return_value={"id": "x"}), \
             mock.patch.object(CH, "name_and_leave") as old_way, \
             mock.patch.object(CH, "finish_pending", side_effect=lambda **kw: (
                 kw["on_done"]("Macie Smith", {"renamed": True, "left": True,
                                               "note": "", "found": True}),
                 {"Macie Smith": {"renamed": True, "left": True, "note": "",
                                  "found": True}})[1]) as fin:
            self.assertEqual(R.main(["--live"]), 0)
            state = json.loads((Path(d) / "s.json").read_text())
        og.assert_called_once()
        fin.assert_called_once()
        old_way.assert_not_called()
        self.assertTrue(state["2026-12-07"]["Macie Smith"]["named"])

    def test_skip_chat_marks_one(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(C, "STATE_PATH", Path(d) / "s.json"), \
             mock.patch.object(R, "on_lucy_1", return_value=True):
            (Path(d) / "s.json").write_text(json.dumps({"2026-12-07": {
                "Jacqueline Alvizo Morales": {"chat_id": "a"},
                "Jacqueline Grijalva": {"chat_id": "b"}}}))
            self.assertEqual(R.main(["--skip-chat", "Jacqueline"]), 1)   # two match
            self.assertEqual(R.main(["--skip-chat", "Alvizo"]), 0)
            st = json.loads((Path(d) / "s.json").read_text())["2026-12-07"]
        self.assertTrue(st["Jacqueline Alvizo Morales"]["skip"])
        self.assertNotIn("skip", st["Jacqueline Grijalva"])

    def test_a_miss_never_unnames(self):
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(C, "STATE_PATH", Path(d) / "s.json"):
            (Path(d) / "s.json").write_text(json.dumps(
                {"2026-12-07": {"A": {"named": True, "left": False}}}))
            R._record_finish("A", {"renamed": False, "left": False, "found": False,
                                   "note": "not found"})
            st = json.loads((Path(d) / "s.json").read_text())["2026-12-07"]["A"]
        self.assertTrue(st["named"])
        self.assertEqual(st["note"], "not found")


class Uplines(unittest.TestCase):
    def test_missing_upline_stops_the_run(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "u.json"
            path.write_text(json.dumps({k: v for k, v in UPLINES.items()
                                        if k != "Alisson"}))
            with self.assertRaises(P.MissingUplines) as cm:
                P.load_upline_phones(path)
            self.assertIn("Alisson", str(cm.exception))

    def test_all_six(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "u.json"
            path.write_text(json.dumps(UPLINES))
            self.assertEqual(len(P.load_upline_phones(path)), 6)


class BlockedClicks(unittest.TestCase):
    """Lucy 1, 2026-12-05: the first System Events call hung on a permission
    box. One block must not cost a wait per chat, and must not stop chats."""

    def _chat(self):
        return _plan([_p("Macie Smith", trainer="Jay Turnage")],
                     {"Macie Smith": "+14695550000"},
                     contacts={"Jay Turnage": "+12670000000"})[0]

    def test_block_is_reported_and_chat_still_made(self):
        from automations.upline_chat import chat as CH
        with mock.patch.object(CH, "open_group"), \
             mock.patch.object(CH, "wait_for_chat", return_value={"id": "x"}), \
             mock.patch.object(CH, "name_and_leave",
                               side_effect=CH.NoAccessibility("box on screen")):
            out = R._make_one(self._chat(), None, leave=True)
        self.assertEqual(out["chat_id"], "x")
        self.assertNotIn("error", out)
        self.assertIn("box on screen", out["ui_blocked"])

    def test_after_a_block_no_more_clicks(self):
        from automations.upline_chat import chat as CH
        with mock.patch.object(CH, "open_group") as og, \
             mock.patch.object(CH, "wait_for_chat", return_value={"id": "y"}), \
             mock.patch.object(CH, "name_and_leave") as nl:
            out = R._make_one(self._chat(), None, leave=True, ui_ok=False)
        og.assert_called_once()
        nl.assert_not_called()
        self.assertFalse(out["named"])

    def test_hang_counts_as_blocked(self):
        import subprocess
        from automations.upline_chat import chat as CH
        with mock.patch.object(CH.platform, "system", return_value="Darwin"), \
             mock.patch.object(CH.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("osascript", 45)):
            with self.assertRaises(CH.NoAccessibility):
                CH._run("x", [])


class NeverFromAPersonsMac(unittest.TestCase):
    """Megan 2026-12-05: 'don't send any messages from this machine - it's my
    personal number'."""

    def test_live_refuses_off_lucy_1(self):
        with mock.patch.object(R, "on_lucy_1", return_value=False), \
             mock.patch.object(R, "build") as b:
            self.assertEqual(R.main(["--live"]), 2)
            b.assert_not_called()

    def test_probe_refuses_off_lucy_1(self):
        with mock.patch.object(R, "on_lucy_1", return_value=False):
            self.assertEqual(R.main(["--probe-ui"]), 2)

    def test_dry_run_beats_live(self):
        with mock.patch.object(R, "on_lucy_1", return_value=False), \
             mock.patch.object(R, "build", side_effect=SystemExit("stop")):
            with self.assertRaises(SystemExit):
                R.main(["--live", "--dry-run"])   # got past the guard = rehearsal


if __name__ == "__main__":
    unittest.main()


class WednesdayLeaders(unittest.TestCase):
    """Raf 2026-12-11: name the trainer, their upline and the team leader,
    off the mind map's own tree."""

    def _tree(self):
        from automations.sales_board_mind_map import run as MM
        from automations.upline_chat import leaders as L
        reps = [
            MM.Rep("Lakeaih Gregory", "5th wk+", "Se7en Sins", "level 2",
                   "Algemar Kennel"),
            MM.Rep("Jay Turnage", "5th wk+", "Se7en Sins", "level 1",
                   "Lakeaih Gregory"),
            MM.Rep("Zed Quill", "5th wk+", "Se7en Sins", "entry level",
                   "Jay Turnage"),
            MM.Rep("Ann Lone", "5th wk+", "Alphaletes", "level 1", "Raf & JD"),
            MM.Rep("Bo Lone", "5th wk+", "Alphaletes", "entry level", "Ann Lone"),
            MM.Rep("Cy Two", "5th wk+", "Alphaletes", "level 1", "Raf & JD"),
            MM.Rep("Di Two", "5th wk+", "Alphaletes", "entry level", "Cy Two"),
        ]
        roots = MM.build_tree(reps, logfn=lambda *_: None)
        return L.MapTree(roots, MM.plan_teams(roots, list(reps)))

    def test_trainer_upline_and_team_leader(self):
        ld = self._tree().leaders_for("Jay Turnage")
        self.assertEqual(ld.lines(), ["Trainer: Jay Turnage",
                                      "Upline: Lakeaih Gregory",
                                      "Team leader: Algemar Kennel (Se7en Sins)"])

    def test_upline_who_is_the_leader_shows_once(self):
        ld = self._tree().leaders_for("Lakeaih")
        self.assertEqual(ld.lines(), ["Trainer: Lakeaih Gregory",
                                      "Team leader: Algemar Kennel (Se7en Sins)"])

    def test_trainer_is_the_team_leader(self):
        ld = self._tree().leaders_for("AL")
        self.assertEqual(ld.lines(), ["Trainer: Algemar Kennel",
                                      "Team: Se7en Sins"])

    def test_team_with_no_roof_names_only_the_team(self):
        ld = self._tree().leaders_for("Ann Lone")
        self.assertEqual(ld.lines(), ["Trainer: Ann Lone", "Team: Alphaletes"])

    def test_office_trainer_and_unknown_and_blank(self):
        t = self._tree()
        self.assertEqual(t.leaders_for("Raf & JD").lines(), ["Trainer: Raf & JD"])
        unk = t.leaders_for("Nobody Here")
        self.assertEqual(unk.lines(), ["Trainer: Nobody Here"])
        self.assertTrue(unk.why)
        self.assertTrue(t.leaders_for("").empty)

    def test_message(self):
        from automations.upline_chat import leaders as L
        msg = L.message("Macie", self._tree().leaders_for("Jay Turnage"))
        self.assertTrue(msg.startswith("Macie, meet your leaders!"))
        self.assertIn("Upline: Lakeaih Gregory", msg)


class WednesdayRun(unittest.TestCase):
    def test_posted_once_then_only_leaves(self):
        from automations.upline_chat import leaders as L
        tree = mock.Mock()
        tree.leaders_for.return_value = L.Leaders(trainer="Jay Turnage")
        people = [_p("Macie Smith", trainer="Jay Turnage"),
                  _p("Nia Post", trainer="Jay Turnage")]
        for p in people:
            p.terminated = False
        done = {"Macie Smith": {"chat_id": "a", "leaders_sent": "x", "left": True},
                "Nia Post": {"chat_id": "b", "leaders_sent": "x", "left": False}}
        with mock.patch("automations.apex_new_starts.board.load",
                        return_value=("Sales Board WE 12.13", people)), \
             mock.patch("automations.apex_new_starts.board.tab_monday",
                        return_value=dt.date(2026, 12, 7)), \
             mock.patch("automations.upline_chat.leaders.load_tree",
                        return_value=("t", tree)), \
             mock.patch.object(P, "trainer_book", return_value=P.TrainerBook()):
            plan = R.wednesday_plan(dt.date(2026, 12, 9), done, log=lambda *_: None)
        self.assertNotIn("Macie Smith", plan)
        self.assertEqual(plan["Nia Post"]["msg"], "")
        self.assertIn("just leaves", plan["Nia Post"]["why"])

    def test_no_trainer_keeps_lucy_in(self):
        from automations.upline_chat import leaders as L
        tree = mock.Mock()
        tree.leaders_for.return_value = L.Leaders(why="no trainer in the New Starts box yet")
        p = _p("Macie Smith")
        p.terminated = False
        with mock.patch("automations.apex_new_starts.board.load",
                        return_value=("Sales Board WE 12.13", [p])), \
             mock.patch("automations.apex_new_starts.board.tab_monday",
                        return_value=dt.date(2026, 12, 7)), \
             mock.patch("automations.upline_chat.leaders.load_tree",
                        return_value=("t", tree)):
            plan = R.wednesday_plan(dt.date(2026, 12, 9),
                                    {"Macie Smith": {"chat_id": "a"}},
                                    log=lambda *_: None)
        self.assertTrue(plan["Macie Smith"]["why"].startswith("STAY"))
        self.assertEqual(plan["Macie Smith"]["msg"], "")


class WednesdayAdd(unittest.TestCase):
    """Eve 12/11 ("prendelo"): a failed add never holds the leaders up."""

    def _run(self, add_result, handles):
        from automations.upline_chat import chat as CH
        plan = {"Macie Smith": {"first": "Macie", "trainer": "Jay Turnage",
                                "msg": "Macie, meet your leaders!",
                                "add": [["Jay Turnage", "+14695551111"]],
                                "why": "",
                                "leaders": None}}
        acted = {}

        def fake_finish(**kw):
            acted["why"] = kw["act"]("Macie Smith",
                                     {"chat_id": "x", "handles": handles})
            return {"Macie Smith": {"renamed": True, "left": True, "acted": True,
                                    "note": "", "found": True}}
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(C, "STATE_PATH", Path(d) / "s.json"), \
             mock.patch.object(C, "ADD_TRAINER", True), \
             mock.patch.object(R, "on_lucy_1", return_value=True), \
             mock.patch.object(R, "wednesday_plan", return_value=plan), \
             mock.patch.object(R.time, "sleep"), \
             mock.patch.object(CH, "add_member_open_chat",
                               return_value=add_result) as add, \
             mock.patch.object(CH, "_details_open"), \
             mock.patch.object(CH, "send") as send, \
             mock.patch.object(CH, "finish_pending", side_effect=fake_finish):
            rc = R.main(["--wednesday", "--live"])
        return rc, acted["why"], add, send

    def test_added(self):
        rc, why, add, send = self._run("", ["+14695550000"])
        self.assertEqual((rc, why), (0, ""))
        add.assert_called_once()
        self.assertNotIn("Support team", send.call_args[0][1])

    def test_failed_add_still_posts_with_the_ask(self):
        rc, why, add, send = self._run("no Add Member button", ["+14695550000"])
        self.assertEqual(why, "")                 # Lucy still leaves
        self.assertIn("Support team", send.call_args[0][1])
        self.assertIn("Jay Turnage", send.call_args[0][1])

    def test_already_in_chat_not_added(self):
        rc, why, add, send = self._run("", ["+14695551111"])
        add.assert_not_called()
        self.assertNotIn("Support team", send.call_args[0][1])


class WednesdayWhoGoesIn(unittest.TestCase):
    """Raf 12/11: "Getting the trainer added is good" -- only the trainer."""

    def _plan(self, ld, trainer="Travis", leaders=None):
        p = _p("Jola Otubu", trainer=trainer)
        p.terminated = False
        tree = mock.Mock()
        tree.leaders_for.return_value = ld
        with mock.patch("automations.apex_new_starts.board.load",
                        return_value=("Sales Board WE 12.13", [p])), \
             mock.patch("automations.apex_new_starts.board.tab_monday",
                        return_value=dt.date(2026, 12, 7)), \
             mock.patch("automations.upline_chat.leaders.load_tree",
                        return_value=("t", tree)), \
             mock.patch.object(P, "trainer_book", return_value=P.TrainerBook(
                 leaders=leaders or {})):
            return R.wednesday_plan(dt.date(2026, 12, 9),
                                    {"Jola Otubu": {"chat_id": "a"}},
                                    log=lambda *_: None)["Jola Otubu"]

    def test_only_the_trainer_goes_in(self):
        from automations.upline_chat import leaders as L
        ld = L.Leaders(trainer="Travis Smith", upline="Zoria Johnson",
                       team_leader="Jay Turnage", team="Alphaletes")
        it = self._plan(ld, leaders={"travis smith": {"+14695550001"},
                                     "zoria johnson": {"+14695550002"}})
        self.assertEqual(it["add"], [["Travis Smith", "+14695550001"]])
        self.assertIn("Zoria Johnson", it["msg"])   # still named, not added

    def test_office_uplines_never_added_again(self):
        from automations.upline_chat import leaders as L
        ld = L.Leaders(trainer="Mohammad Samandary",
                       team_leader="Basil Elhassan", team="Hashiras")
        it = self._plan(ld, trainer="Mohammad")
        self.assertEqual([w for w, _ in it["add"]], ["Mohammad Samandary"])

    def test_ask_names_everyone_missing(self):
        self.assertTrue(R._with_ask("hi", ["Zoria Johnson", "Jay Turnage"])
                        .endswith("add Zoria Johnson and Jay Turnage to this chat? 🙂"))
        self.assertEqual(R._with_ask("hi", []), "hi")


class WriteDumpTakesWalkRows(unittest.TestCase):
    """12/16 Lucy 1: ax.walk() rows have no 'i'/'name' -> KeyError 'i' in
    write_dump stopped every chat whose trainer add missed."""

    def test_walk_rows_dump_without_error(self):
        from automations.upline_chat import chat as CH
        rows = [{"role": "AXButton", "sub": "", "title": "Add Member", "desc": "",
                 "value": "a\tb", "id": "x", "help": "", "el": object(), "depth": 2}]
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(CH, "DUMP_DIR", Path(d)):
            path = CH.write_dump(rows, "no-add")
            text = path.read_text(encoding="utf-8")
        self.assertEqual(text, "1\t1\tAXButton\tAdd Member\t\ta b\tx")


def _pure_find(els, role="", ident="", label="", exact=False):
    # ax.find's own logic; the real ax module loads macOS frameworks.
    lab = label.lower()
    out = []
    for d in els:
        if role and d["role"] != role:
            continue
        if ident and ident not in d["id"]:
            continue
        texts = [d["title"].strip().lower(), d["desc"].strip().lower()]
        if lab and ((exact and lab not in texts)
                    or (not exact and not any(lab in x for x in texts))):
            continue
        out.append(d)
    return out


class PanelAddButton(unittest.TestCase):
    """12/16 Lucy 1: the panel's button reads 'Add'; the message bar's
    attachments button reads 'add' too and must never be the one pressed."""

    def setUp(self):
        import sys
        fake = SimpleNamespace(find=_pure_find)
        p = mock.patch.dict(sys.modules, {"automations.upline_chat.ax": fake})
        p.start()
        self.addCleanup(p.stop)
        import automations.upline_chat as pkg
        q = mock.patch.object(pkg, "ax", fake, create=True)
        q.start()
        self.addCleanup(q.stop)

    def _el(self, role, desc="", ident=""):
        return {"role": role, "title": "", "desc": desc, "id": ident,
                "value": "", "sub": "", "help": "", "el": object()}

    def test_picks_the_add_under_the_members(self):
        from automations.upline_chat import chat as CH
        bar = self._el("AXButton", "add")
        panel = self._el("AXButton", "Add")
        els = [bar, self._el("AXTextField", "Message"),
               self._el("AXButton", "+1 (210) 555-0100", "AvatarView-GroupParticipant-1"),
               self._el("AXButton", "+1 (432) 555-0101", "AvatarView-GroupParticipant-2"),
               panel, self._el("AXCheckBox", "Hide Alerts"),
               self._el("AXButton", "Leave this Conversation")]
        self.assertIs(CH._panel_add_btn(els), panel)

    def test_no_members_or_no_leave_presses_nothing(self):
        from automations.upline_chat import chat as CH
        els = [self._el("AXButton", "add"), self._el("AXButton", "Add")]
        self.assertIsNone(CH._panel_add_btn(els))
