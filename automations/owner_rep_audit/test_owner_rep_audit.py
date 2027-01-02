"""python -m unittest automations.owner_rep_audit.test_owner_rep_audit"""
import datetime as dt
import unittest

from automations.owner_rep_audit import config as C
from automations.owner_rep_audit import messages as M
from automations.owner_rep_audit import replies as R
from automations.owner_rep_audit import run
from automations.owner_rep_audit.roster import granted
from automations.owner_rep_audit.slack_ops import find_owner, find_rep, in_slack


class Parse(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(R.parse("3, 7 and 12", 10, False),
                         (R.SELECT, [3, 7], [12]))
        self.assertEqual(R.parse("#2", 5, False), (R.SELECT, [2], []))

    def test_remove_needs_a_selection(self):
        self.assertEqual(R.parse("REMOVE", 5, False)[0], R.UNCLEAR)
        self.assertEqual(R.parse("remove!", 5, True)[0], R.CONFIRM)

    def test_remove_with_numbers_is_a_new_selection(self):
        self.assertEqual(R.parse("remove 2", 5, True), (R.SELECT, [2], []))

    def test_none_and_chatter(self):
        self.assertEqual(R.parse("None", 5, False)[0], R.NONE)
        self.assertEqual(R.parse("all still active", 5, False)[0], R.NONE)
        for t in ("ok", "all good thanks", "let me check", "yes remove them"):
            self.assertEqual(R.parse(t, 5, True)[0], R.UNCLEAR, t)

    def test_only_out_of_range(self):
        self.assertEqual(R.parse("40", 5, False), (R.UNCLEAR, [], [40]))


class Flow(unittest.TestCase):
    def office(self):
        return {"owner": "Kash Rai", "office": "22177", "status": "sent",
                "selected": [], "reps": [{"name": "Ann Lee"},
                                         {"name": "Bo Diaz"}]}

    def test_select_then_remove(self):
        o, day = self.office(), dt.date(2026, 11, 2)
        st, text, picked = run.apply_reply(o, "2", day)
        self.assertEqual((st, picked), ("selected", []))
        self.assertIn("Bo Diaz", text)
        o["status"] = st
        st, text, picked = run.apply_reply(o, "REMOVE", day)
        self.assertEqual((st, picked, o["confirmed_on"]),
                         ("done", ["Bo Diaz"], "11/2"))

    def test_chatter_after_selection_keeps_selection(self):
        o = self.office()
        run.apply_reply(o, "1", dt.date(2026, 11, 2))
        o["status"] = "selected"
        st, text, picked = run.apply_reply(o, "ok", dt.date(2026, 11, 2))
        self.assertEqual((st, picked), ("selected", []))
        self.assertIn(C.CONFIRM_WORD, text)

    def test_calendar(self):
        self.assertEqual(run.due(None, dt.date(2026, 11, 1)), ["start", "summary"])
        self.assertEqual(run.due({}, dt.date(2026, 11, 2)), ["poll", "summary"])
        self.assertEqual(run.due({}, dt.date(2026, 11, 4)),
                         ["poll", "remind", "summary"])
        self.assertEqual(run.due({"reminded": True}, dt.date(2026, 11, 9)),
                         ["poll", "summary", "close"])
        self.assertEqual(run.due({"reminded": True, "closed": True},
                                 dt.date(2026, 11, 20)), ["poll", "summary"])


class Posts(unittest.TestCase):
    def test_evelyn_is_tagged_with_the_lists(self):
        text = M.pending_for_evelyn([
            {"owner": "Kash Rai", "office": "22177", "slack_id": "U1",
             "status": "sent", "reps": ["Ann Lee", "Bo Diaz"]},
            {"owner": "Jo Doe", "office": "1", "status": "no_slack",
             "reps": ["Cy"]}])
        self.assertIn(f"<@{C.EVELYN}>", text.splitlines()[0])
        self.assertIn("> 2. Bo Diaz", text)
        self.assertIn("no Slack account found", text)

    def test_close_goes_to_evelyn_by_dm_not_the_thread(self):
        class O:
            def __init__(s): s.dms, s.posts = [], []
            def dm(s, uid, text, label): s.dms.append(uid); return ("D1", "9")
            def channel(s, text, thread_ts=None): s.posts.append(text)
        st = {"thread_ts": "T1", "offices": {"1": {
            "owner": "Kash Rai", "office": "1", "status": "sent",
            "reps": [{"name": "Ann Lee"}]}}}
        o = O()
        run.close(st, o)
        self.assertEqual((o.dms, o.posts), ([C.EVELYN], []))
        self.assertEqual(st["pending_dm"], ["D1", "9"])
        self.assertTrue(st["closed"])

    def test_day4_heads_up_for_evelyn(self):
        text = M.heads_up_for_evelyn([
            {"owner": "Kash Rai", "office": "22177", "slack_id": "U1",
             "status": "sent"},
            {"owner": "Jo Doe", "office": "1", "status": "no_slack"}])
        self.assertIn("• *Kash Rai* (22177) <@U1> · no reply", text)
        self.assertIn("Lucy couldn't DM them", text)

    def test_remind_dms_evelyn_only_about_quiet_owners(self):
        sent = []

        class FakeOut:
            def dm(self, uid, text, label):
                sent.append((uid, text))

            def reply_dm(self, o, text):
                sent.append((o["owner"], text))

        st = {"offices": {
            "1": {"owner": "Quiet Owner", "office": "1", "status": "sent",
                  "slack_id": "U1", "dm_channel": "D1"},
            "2": {"owner": "Done Owner", "office": "2", "status": "done"},
            "3": {"owner": "No Slack", "office": "3", "status": "no_slack"}}}
        run.remind(st, FakeOut())
        to_eve = [t for uid, t in sent if uid == C.EVELYN]
        self.assertEqual(len(to_eve), 1)
        self.assertIn("Quiet Owner", to_eve[0])
        self.assertIn("No Slack", to_eve[0])
        self.assertNotIn("Done Owner", to_eve[0])
        self.assertTrue(st["reminded"])

    def test_live_waits_for_first_month(self):
        # Returns before touching Slack or the state file.
        self.assertEqual(run.main(["--live", "--date", "2026-10-31"]), 0)

    def test_summary(self):
        text = M.summary([
            {"owner": "A", "office": "1", "status": "done",
             "removed": ["X", "Y"], "confirmed_on": "11/3"},
            {"owner": "B", "office": "2", "status": "done", "removed": []},
            {"owner": "C", "office": "3", "status": "sent", "removed": []}])
        self.assertTrue(text.startswith(f"*{C.SUMMARY_HEAD}*"))
        self.assertIn("• Removed from AO: *2* people (1 office)", text)
        self.assertIn("• Answered, nobody left: *1*", text)
        self.assertIn("• No reply yet: *1*", text)
        self.assertIn("> X", text)
        self.assertIn("*✅ Nobody left (1)*\n> B (2)", text)
        self.assertIn("*⚠️ No reply yet (1)*\n> C (3)", text)

    def test_summary_tames_all_caps_owner(self):
        text = M.summary([{"owner": "ALANTE ATKINS", "office": "9",
                           "status": "sent", "removed": []},
                          {"owner": "Kiarri McBroom", "office": "8",
                           "status": "sent", "removed": []}])
        self.assertIn("> Alante Atkins (9)", text)
        self.assertIn("> Kiarri McBroom (8)", text)
        self.assertNotIn("OwnerVille", text)

    def test_monthly_title(self):
        self.assertEqual(M.thread_title(run.month_label(dt.date(2026, 10, 1))),
                         "AO Workspace: Terminations in other Offices - October 2026")


class Updates(unittest.TestCase):
    """More owners answer -> a new reply in the thread (Eve 11/2)."""

    class FakeOut:
        mode = "live"

        def __init__(self):
            self.posts, self.edits = [], []

        def channel(self, text, thread_ts=None):
            self.posts.append((text, thread_ts))
            return "ts-new"

        def edit(self, ts, text):
            self.edits.append(ts)

    def state(self):
        def office(oid, owner, status, removed=()):
            return {"office": oid, "owner": owner, "status": status,
                    "removed": list(removed), "confirmed_on": "11/3"}
        return {"thread_ts": "T1", "summary_ts": "S1", "offices": {
            "1": office("1", "Clean Start", "done"),
            "2": office("2", "Ann Owner", "sent"),
            "3": office("3", "Bo Owner", "sent"),
            "4": office("4", "No Access", "no_access")}}

    def test_first_summary_is_not_an_update(self):
        st, out = self.state(), self.FakeOut()
        st["announced"] = run._finished(st)
        st.pop("summary_ts")
        run.summary(st, out)
        self.assertEqual(len(out.posts), 1)
        self.assertTrue(out.posts[0][0].startswith(f"*{C.SUMMARY_HEAD}*"))

    class EditOut(FakeOut):
        def edit(self, ts, text):
            self.edits.append((ts, text))

    def test_new_answers_edit_the_post_flag_them_no_reply(self):
        st, out = self.state(), self.EditOut()
        st["announced"] = run._finished(st)
        st["counts"] = M.counts(run._summary_rows(st))
        st["offices"]["2"].update(status="done", removed=["Ann Rep"],
                                  confirmed_on="12/8")
        st["offices"]["3"].update(status="done", removed=[])
        run.summary(st, out, dt.date(2026, 12, 8))
        (ts, text), = out.edits
        self.assertEqual(ts, "S1")
        self.assertIn(f"{M.NEW} 🏢 *Ann Owner (2)*", text)
        self.assertIn(f"> {M.NEW} Bo Owner (3)", text)
        self.assertIn("> Clean Start (1)", text)          # old news: no ❗
        self.assertIn(f"• No reply yet: *0* {M.NEW}", text)
        self.assertTrue(text.endswith(f"_Last change: 12/8 ({M.NEW} = new)_"))
        self.assertEqual(out.posts, [])                    # no reply, no tag

    def test_quiet_day_keeps_last_changes_flags(self):
        st, out = self.state(), self.EditOut()
        st["announced"] = run._finished(st)
        st["counts"] = M.counts(run._summary_rows(st))
        st["offices"]["2"].update(status="done", removed=[])
        run.summary(st, out, dt.date(2026, 12, 8))
        out.edits.clear()
        run.summary(st, out, dt.date(2026, 12, 9))         # nobody new
        self.assertEqual(out.edits, [])                    # 12/8's ❗ stay
        self.assertEqual(out.posts, [])

    def test_next_change_moves_the_flags(self):
        st, out = self.state(), self.EditOut()
        st["announced"] = run._finished(st)
        st["counts"] = M.counts(run._summary_rows(st))
        st["offices"]["2"].update(status="done", removed=[])
        run.summary(st, out, dt.date(2026, 12, 8))
        st["offices"]["3"].update(status="done", removed=[])
        run.summary(st, out, dt.date(2026, 12, 10))
        text = out.edits[-1][1]
        self.assertIn("> Ann Owner (2)", text)             # old ❗ gone
        self.assertIn(f"> {M.NEW} Bo Owner (3)", text)     # new ❗ in
        self.assertIn("_Last change: 12/10", text)
        self.assertEqual(out.posts, [])

    def test_open_month_without_counts_and_no_news_is_left_alone(self):
        st, out = self.state(), self.EditOut()             # 12/8 state: no counts
        st["announced"] = run._finished(st)
        run.summary(st, out, dt.date(2026, 12, 9))
        self.assertEqual((out.edits, out.posts), ([], []))
        self.assertIn("counts", st)

    def test_refresh_summary_only_edits(self):
        from unittest import mock
        st, out = self.state(), self.FakeOut()
        st["offices"]["2"].update(status="done", removed=["Ann Rep"])
        saved = []
        with mock.patch.object(run, "load_state", return_value=st),                 mock.patch.object(run, "save_state",
                                  side_effect=lambda d, s: saved.append(s)):
            self.assertEqual(run.refresh_summary(dt.date(2026, 12, 1), out), 0)
        self.assertEqual(out.edits, ["S1"])
        self.assertEqual(out.posts, [])         # no update reply, no new post
        self.assertNotIn("announced", st)
        self.assertTrue(saved[0]["summary_text"].startswith(f"*{C.SUMMARY_HEAD}*"))

    def test_refresh_flags_the_latest_answer_day(self):
        st = self.state()
        st["offices"]["2"].update(status="done", removed=["Ann Rep"],
                                  confirmed_on="12/8")
        day, flagged = run.last_change(run._summary_rows(st), dt.date(2026, 12, 9))
        self.assertEqual((day, flagged), (dt.date(2026, 12, 8), {"2"}))
        text = M.summary(run._summary_rows(st), flagged=flagged, changed_on=day)
        self.assertIn(f"{M.NEW} 🏢 *Ann Owner (2)*", text)
        self.assertIn("> Clean Start (1)", text)           # 11/3: no ❗
        self.assertIn("_Last change: 12/8", text)

    def test_owners_who_only_picked_names_are_not_news(self):
        st, out = self.state(), self.EditOut()
        st["announced"] = run._finished(st)
        st["counts"] = M.counts(run._summary_rows(st))
        st["offices"]["2"]["status"] = "selected"
        run.summary(st, out, dt.date(2026, 12, 8))
        self.assertEqual((out.edits, out.posts), ([], []))

    def test_month_already_open_when_this_shipped(self):
        st, out = self.state(), self.EditOut()      # no "announced" in the file
        run.poll(st, type("Dry", (), {"mode": "dry"})(), dt.date(2026, 11, 3))
        self.assertEqual(st["announced"], ["1"])
        run.summary(st, out, dt.date(2026, 11, 3))
        self.assertEqual((out.edits, out.posts), ([], []))


class OldUpdates(unittest.TestCase):
    def test_only_lucys_update_replies(self):
        msgs = [{"ts": "T", "user": "L", "text": "AO Workspace: ..."},
                {"ts": "S", "user": "L", "text": "*Monthly owner check*"},
                {"ts": "1", "user": "L", "text": "Update: 1 more owner answered"},
                {"ts": "2", "user": "X", "text": "Update: from a person"},
                {"ts": "3", "user": "L", "text": "Still waiting on these owners"},
                {"ts": "4", "user": "L", "text": "Update: 2 more owners answered"},
                {"ts": "5", "user": "L", "text": f"<@{C.EVELYN}> - updates on 12/9 ❌"},
                {"ts": "6", "user": "X", "text": f"<@{C.EVELYN}> - updates on 12/9 ✅"}]
        self.assertEqual(run.extra_replies(msgs, "L", {"T", "S"}),
                         ["1", "3", "4", "5"])


class ProtectedStaff(unittest.TestCase):
    users = [{"id": "U1", "name": "Staff Person", "email": "s@x.com"},
             {"id": "U2", "name": "Gone Rep", "email": "g@x.com"}]

    def office(self):
        return {"owner": "A", "reps": [{"name": "Staff Person", "email": "s@x.com"},
                                       {"name": "Gone Rep", "email": "g@x.com"}],
                "log": []}

    def run_remove(self, protected, scim=None):
        from unittest import mock
        from automations.owner_rep_audit import slack_ops as S
        scim = scim or mock.Mock(return_value="ok")
        o, out = self.office(), mock.Mock(mode="live")
        with mock.patch("automations.ao_cleanup.slack_read.all_users",
                        return_value=self.users), \
                mock.patch.object(S, "protected_ids", protected), \
                mock.patch.object(S, "deactivate", scim):
            run.remove(o, ["Staff Person", "Gone Rep"], out)
        return o, scim

    def test_staff_stays_even_after_the_owner_confirms(self):
        from unittest import mock
        o, scim = self.run_remove(mock.Mock(return_value={"U1"}))
        scim.assert_called_once_with("U2")
        self.assertEqual((o["removed"], o["kept"]), (["Gone Rep"], ["Staff Person"]))

    def test_cant_read_channels_means_nobody_goes(self):
        from unittest import mock
        o, scim = self.run_remove(mock.Mock(side_effect=RuntimeError("no")))
        scim.assert_not_called()
        self.assertEqual(o["removed"], [])

    def test_failed_scim_is_not_reported_as_removed(self):
        from unittest import mock
        o, _ = self.run_remove(mock.Mock(return_value=set()),
                               mock.Mock(return_value="admin"))
        self.assertEqual(o["removed"], [])

    def test_channel_members_and_file_are_both_protected(self):
        from unittest import mock
        from automations.owner_rep_audit import slack_ops as S
        cli = mock.Mock()
        cli.conversations_list.return_value = {"channels": [
            {"id": "C1", "name": "kash-rai-office-recruiting-22177"},
            {"id": "C2", "name": "alphalete-sales"}]}
        cli.conversations_members.return_value = {"members": ["U9"]}
        from automations.owner_rep_audit import staff_sheet
        with mock.patch.object(staff_sheet, "read_people", return_value=[
                {"name": "New Recruiter", "slack": "New R", "email": "n@x.com"}]):
            ids = S.protected_ids(cli, users=[
                {"id": "U5", "name": "New R", "email": "n@x.com"}])
        self.assertIn("U5", ids)               # from Camila's Excel
        self.assertIn("U9", ids)
        self.assertIn("U07R68ZGHT6", ids)      # Perla, from the file
        self.assertEqual(cli.conversations_members.call_count, 1)

    def test_unreadable_excel_means_nobody_is_cleared(self):
        from unittest import mock
        from automations.owner_rep_audit import slack_ops as S, staff_sheet
        with mock.patch.object(staff_sheet, "read_people",
                               side_effect=staff_sheet.StaffSheetError("no tab")):
            with self.assertRaises(staff_sheet.StaffSheetError):
                S.protected_ids(mock.Mock(), users=[{"id": "U1", "name": "A"}])

    def test_staff_match_email_then_name(self):
        from automations.owner_rep_audit.staff_sheet import match
        users = [
            {"id": "U1", "name": "Agustina", "email": "agus@x.com"},
            {"id": "U2", "name": "Belen Vazquez", "email": "other@x.com"},
            {"id": "U3", "name": "Sofia Rodriguez", "email": ""},
            {"id": "U4", "name": "Sofia Rodriguez", "email": ""},
            {"id": "U6", "name": "Ghost", "email": "", "deleted": True},
            {"id": "U7", "name": "Guest", "email": "", "external": True}]
        ids, missing = match([
            {"name": "Agustina Gomez", "slack": "Agustina Gomez", "email": "agus@x.com"},
            {"name": "Belén Vazquez", "slack": "Belén Vazquez", "email": "typo@x.com"},
            {"name": "Sofia Rodriguez", "slack": "Sofia Rodriguez", "email": ""},
            {"name": "Ghost", "slack": "Ghost", "email": ""},
            {"name": "Guest", "slack": "Guest", "email": ""},
            {"name": "Pegged", "slack": "U0ABCDEFGHI", "email": ""}], users)
        self.assertEqual(ids, {"U1", "U2", "U3", "U4", "U0ABCDEFGHI"})
        self.assertEqual(missing, ["Ghost", "Guest"])

    def _workbook(self, tab, rows):
        import io
        import openpyxl
        wb = openpyxl.Workbook()
        wb.active.title = tab
        for r in rows:
            wb.active.append(r)
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_staff_parse_finds_columns_by_header(self):
        from automations.owner_rep_audit.staff_sheet import parse
        got = parse(self._workbook("mails", [
            ["email", "#", "Slack ID", "OWNER"],
            ["A@X.com", 1, "Ana C", "Ana Cricca"], [None, None, None, None]]))
        self.assertEqual(got, [{"name": "Ana Cricca", "slack": "Ana C",
                                "email": "a@x.com"}])

    def test_staff_excel_is_only_downloaded(self):
        from unittest import mock
        from automations.first_round_scorecards import drive_auth
        from automations.owner_rep_audit import staff_sheet
        book = self._workbook("mails", [["OWNER", "Slack ID", "email"],
                                        ["Ana", "Ana C", "a@x.com"]])
        http = mock.Mock()
        http.get.return_value = mock.Mock(status_code=200, content=book)
        with mock.patch.dict("sys.modules", {"requests": http}), \
                mock.patch.object(drive_auth, "load_credentials"):
            self.assertEqual(len(staff_sheet.read_people()), 1)
        self.assertEqual([c[0] for c in http.method_calls], ["get"])
        self.assertEqual(http.get.call_args.kwargs["params"], {"alt": "media"})

    def test_staff_sheet_source_has_no_way_to_write(self):
        import re
        from pathlib import Path
        from automations.owner_rep_audit import staff_sheet
        src = Path(staff_sheet.__file__).read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"requests\.(\w+)", src), ["get"])
        for banned in ("googleapiclient", "files()", "drive_auth import service",
                       ".save(", "open("):
            self.assertNotIn(banned, src)

    def test_staff_parse_refuses_a_broken_excel(self):
        from automations.owner_rep_audit.staff_sheet import StaffSheetError, parse
        heads = ["OWNER", "Slack ID", "email"]
        for bad in (self._workbook("other", [heads]),
                    self._workbook("mails", [["a", "b", "c"]]),
                    self._workbook("mails", [heads])):
            with self.assertRaises(StaffSheetError):
                parse(bad)

    def test_check_protected_does_nothing_else_even_with_live(self):
        # The scheduler entry's base_args carry --live, so a hand rerun of this
        # check always arrives with it.
        from unittest import mock
        from automations.owner_rep_audit import slack_ops as S
        with mock.patch("automations.ao_cleanup.slack_read.client"), \
                mock.patch("automations.ao_cleanup.slack_read.all_users",
                           return_value=[]), \
                mock.patch.object(S, "visible_channels", return_value=[]), \
                mock.patch.object(S, "protected_and_missing",
                                  return_value=(set(), [])), \
                mock.patch.object(S, "deactivate") as scim, \
                mock.patch.object(run, "Out") as out, \
                mock.patch.object(run, "save_state") as save, \
                mock.patch.object(run, "load_state") as load:
            self.assertEqual(run.main(["--live", "--check-protected"]), 0)
        for never in (scim, out, save, load):
            never.assert_not_called()

    def test_owner_is_told_who_stayed(self):
        self.assertIn("Staff Person", M.done(["Gone Rep"], ["Staff Person"]))
        self.assertIn("Nobody was removed", M.done([], ["Staff Person"]))


class OvStatus(unittest.TestCase):
    rows = [{"office": "1 A", "roster": "inactive", "name": "Ana Lopez", "email": "a@x.com"},
            {"office": "2 B", "roster": "active", "name": "Ana Lopez", "email": "new@x.com"},
            {"office": "1 A", "roster": "admin", "name": "Bo Diaz", "email": "b@x.com"}]

    def test_email_wins_and_name_is_only_the_fallback(self):
        from automations.owner_rep_audit.ov_status import match
        self.assertEqual(len(match({"name": "Ana Lopez", "email": "a@x.com"}, self.rows)), 1)
        self.assertEqual(len(match({"name": "Ana Lopez", "email": ""}, self.rows)), 2)

    def test_one_word_name_matches_nobody(self):
        from automations.owner_rep_audit.ov_status import match
        self.assertEqual(match({"name": "Ana", "email": ""}, self.rows), [])

    def test_a_working_row_beats_an_old_retired_one(self):
        from automations.owner_rep_audit.ov_status import verdict
        self.assertEqual(verdict(self.rows[:2]), "active")
        self.assertEqual(verdict(self.rows[:1]), "terminated")
        self.assertEqual(verdict([]), "not found")

    def test_no_email_is_saved_in_the_people_file(self):
        from automations.owner_rep_audit.ov_status import PEOPLE_FILE
        self.assertNotIn("@", PEOPLE_FILE.read_text(encoding="utf-8"))

    def test_flag_stops_before_anything_else_even_with_live(self):
        from unittest import mock
        from automations.owner_rep_audit import ov_status
        with mock.patch.object(ov_status, "main", return_value=0) as m, \
                mock.patch.object(run, "Out") as out, \
                mock.patch.object(run, "load_state") as load:
            self.assertEqual(run.main(["--live", "--ov-status"]), 0)
        m.assert_called_once_with()
        out.assert_not_called()
        load.assert_not_called()


class Matching(unittest.TestCase):
    users = [{"id": "U1", "name": "Kash Rai", "email": "k@x.com"},
             {"id": "U2", "name": "Ann Lee", "email": "ann@x.com"},
             {"id": "U3", "name": "Ann Lee", "email": "other@x.com"},
             {"id": "U4", "name": "Old Rep", "email": "", "deleted": True}]

    def test_owner_unique_name_only(self):
        self.assertEqual(find_owner("Kash Rai", self.users), "U1")
        self.assertIsNone(find_owner("Ann Lee", self.users))   # two of them

    def test_owner_from_the_slack_ids_file(self):
        users = [{"id": "U0BVCKR63CK", "name": "Jairo"},
                 {"id": "U04Q6T14M34", "name": "JAIRO RUIZ"},
                 {"id": "U0740MXJFFC", "name": "Haytham", "deleted": True}]
        # the file's account wins over a same-name look-alike
        self.assertEqual(find_owner("Jairo Ruiz", users), "U0BVCKR63CK")
        # a deactivated account on file is no account
        self.assertIsNone(find_owner("Haytham Nagi", users))

    def test_rep_by_email_then_name(self):
        self.assertEqual(find_rep({"name": "Ann Lee", "email": "ANN@x.com"},
                                  self.users)["id"], "U2")
        self.assertIsNone(find_rep({"name": "Ann Lee", "email": ""}, self.users))
        self.assertIsNone(find_rep({"name": "Old Rep", "email": ""}, self.users))

    def test_only_reps_still_in_slack_are_listed(self):
        reps = [{"name": "Ann Lee", "email": "ann@x.com"},    # in Slack
                {"name": "Gone Guy", "email": "gone@x.com"},  # not in Slack
                {"name": "Old Rep", "email": ""},             # deactivated
                {"name": "Kash Rai", "email": "k@x.com"}]     # the owner
        got = in_slack(reps, self.users, owner_id="U1")
        self.assertEqual([(r["name"], r["slack_id"]) for r in got],
                         [("Ann Lee", "U2")])

    def test_granted(self):
        self.assertTrue(granted("View"))
        self.assertFalse(granted("Send Request"))
        self.assertFalse(granted("Request Sent"))
        self.assertFalse(granted(""))


class AptelAccounts(unittest.TestCase):
    """Aptel's people can't be picked for removal, by email or by name."""

    def test_aptel_accounts_are_never_matched(self):
        users = [{"id": "U1", "name": "Ana Paz", "email": "ana@aptel.com"},
                 {"id": "U2", "name": "Bea Sol", "email": "bea@gmail.com",
                  "external": True},
                 {"id": "U3", "name": "Cruz Rey", "email": "cruz@gmail.com"}]
        self.assertIsNone(find_rep({"name": "Ana Paz", "email": "ana@aptel.com"}, users))
        self.assertIsNone(find_rep({"name": "Ana Paz", "email": ""}, users))
        self.assertIsNone(find_rep({"name": "Bea Sol", "email": "bea@gmail.com"}, users))
        self.assertEqual(find_rep({"name": "Cruz Rey", "email": ""}, users)["id"], "U3")


if __name__ == "__main__":
    unittest.main()


class Sellers(unittest.TestCase):
    """Reps with a sale in the last 30 days are never asked about (Eve 10/12)."""

    def _csv(self, rows):
        import tempfile
        from pathlib import Path
        d = Path(tempfile.mkdtemp())
        p = d / "recent.csv"
        hdr = ["Owner Name", "Rep", "sp.Order Date (copy)", "Install Date",
               "Activatoin Date (order log)"]
        p.write_text("\n".join("\t".join(r) for r in [hdr] + rows),
                     encoding="utf-16")
        return p

    def test_recent_sellers_by_sale_date(self):
        from automations.owner_rep_audit.sellers import recent_sellers
        p = self._csv([["Kash Rai", "Ann Lee", "10/5/2026", "", ""],
                       ["Kash Rai", "Old Timer", "8/1/2026", "", "10/2/2026"],
                       ["Kash Rai", "Total", "10/5/2026", "", ""]])
        got = recent_sellers(dt.date(2026, 10, 12), path=p, logfn=lambda *_: None)
        self.assertEqual(got, {"Ann Lee"})

    def test_missing_file_means_no_filter(self):
        from pathlib import Path
        from automations.owner_rep_audit.sellers import drop_sellers, recent_sellers
        got = recent_sellers(dt.date(2026, 10, 12), path=Path("nope.csv"),
                             logfn=lambda *_: None)
        self.assertIsNone(got)
        reps = [{"name": "Ann Lee", "email": ""}]
        self.assertEqual(drop_sellers(reps, got), reps)

    def test_drop_sellers_middle_name_and_handle(self):
        from automations.owner_rep_audit.sellers import drop_sellers
        reps = [{"name": "Justin G Carlos Avila", "email": ""},
                {"name": "Eli Rodriguez", "email": "elijah.rodriguez166@x.com"},
                {"name": "Still Asked", "email": "still@x.com"}]
        left = drop_sellers(reps, {"Justin Avila", "Elijah Rodriguez"})
        self.assertEqual([r["name"] for r in left], ["Still Asked"])


class ProtectedNeverListed(unittest.TestCase):
    """Eve 2026-11-30: protected staff must not even show up on the owner's
    list, not just be kept at removal time."""

    def test_protected_rep_is_not_on_the_owner_dm(self):
        import json, os, tempfile
        from unittest import mock
        import automations.ao_cleanup.slack_read as SR
        from automations.owner_rep_audit import sellers, slack_ops as S
        rows = [{"office": "22177", "owner": "Kash Rai", "access": "granted",
                 "reps": [{"name": "Staff Person", "email": "staff@x.com"},
                          {"name": "Real Rep", "email": "rep@x.com"}]}]
        users = [{"id": "U1", "name": "Kash Rai"},
                 {"id": "U2", "name": "Staff Person", "email": "staff@x.com"},
                 {"id": "U3", "name": "Real Rep", "email": "rep@x.com"}]
        fd, path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(rows, f)
        self.addCleanup(os.remove, path)
        out = mock.Mock(mode="live")
        out.dm.return_value = ("D1", "1.0")
        with mock.patch.object(SR, "all_users", return_value=users), \
                mock.patch.object(S, "find_owner", return_value="U1"), \
                mock.patch.object(S, "protected_and_missing",
                                  return_value=({"U2"}, [])), \
                mock.patch.object(sellers, "recent_sellers", return_value=None):
            st = run.start(dt.date(2026, 12, 1), out, rosters_json=path)
        self.assertEqual([r["name"] for r in st["offices"]["22177"]["reps"]],
                         ["Real Rep"])
        dm_text = out.dm.call_args_list[0][0][1]
        self.assertIn("Real Rep", dm_text)
        self.assertNotIn("Staff Person", dm_text)


class RetryNoSlack(unittest.TestCase):
    """Eve 12/4: owners the month's run couldn't find get their DM late, and
    nobody else is touched."""

    def test_only_no_slack_owners_are_retried(self):
        from unittest import mock
        import automations.ao_cleanup.slack_read as SR
        from automations.owner_rep_audit import sellers, slack_ops as S
        st = {"month": "December 2026", "mode": "live", "offices": {
            "21270": {"office": "21270", "owner": "Jairo Ruiz",
                      "status": "no_slack", "log": [],
                      "reps": [{"name": "Real Rep", "email": "rep@x.com"}]},
            "99999": {"office": "99999", "owner": "Nobody Known",
                      "status": "no_slack", "log": [], "reps": []},
            "22177": {"office": "22177", "owner": "Kash Rai",
                      "status": "sent", "log": [], "reps": []}}}
        users = [{"id": "U0BVCKR63CK", "name": "Jairo"},
                 {"id": "U3", "name": "Real Rep", "email": "rep@x.com"}]
        out = mock.Mock(mode="live")
        out.dm.return_value = ("D1", "1.0")
        with mock.patch.object(run, "load_state", return_value=st), \
                mock.patch.object(run, "save_state"), \
                mock.patch.object(run, "summary"), \
                mock.patch.object(SR, "all_users", return_value=users), \
                mock.patch.object(S, "protected_and_missing",
                                  return_value=(set(), [])), \
                mock.patch.object(sellers, "recent_sellers", return_value=None):
            self.assertEqual(run.retry_no_slack(dt.date(2026, 12, 4), out), 0)
        offs = st["offices"]
        self.assertEqual(offs["21270"]["status"], "sent")
        self.assertEqual(offs["21270"]["slack_id"], "U0BVCKR63CK")
        self.assertEqual(offs["99999"]["status"], "no_slack")
        self.assertEqual(offs["22177"]["status"], "sent")
        self.assertEqual(out.dm.call_count, 1)
        self.assertEqual(out.dm.call_args[0][0], "U0BVCKR63CK")
