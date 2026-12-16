"""python -m unittest automations.vantura_offboard.test_vantura_offboard

Every name here is made up."""
import datetime as dt
import unittest

from automations.vantura_offboard import roll as RL
from automations.vantura_offboard import run as RN

HDR = ["Week Ending", "Status", "Leadership", "Campaign", "Roll Call", "2nd Rounder",
       "Trainer", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Date Gone",
       "Days Lasted", "Reason Lost"]


def roll(*rows):
    """rows: (week, status, campaign, name, date_gone)."""
    out = [["", "", "", "", "", "", "", "View wk ▶", "12.13"], HDR]
    for wk, st, camp, name, gone in rows:
        r = [wk, st, "", camp, name, "", ""] + [""] * 6 + [gone, "", ""]
        out.append(r)
    return out


def board(*reps):
    """reps: (name, day cells Mon..Sun)."""
    rows = [[" ", "", "Board"], ["WE", "12.13"], [""], ["#", "REP"]]
    for name, days in reps:
        rows.append(["", name, "", ""] + list(days) + ["NDS", "Some Trainer", "3rd Wk"])
    rows.append(["", "AT&T NDS", "40", "30", "9", "9", "9", "9", "9", "9", "0", "NDS", "", ""])
    rows.append(["", "Last Week", "", "", "9", "9", "9", "9", "9", "9", "0"])
    rows.append(["", "Roll Call", "", "", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Date Gone", "Total Sales", "Trainer"])
    rows.append(["", "Last Weeks Quitter", "", "", "", "Here", "", "", "", "", "12/9/2026", "0 orders", "Some Trainer"])
    return rows


D = dt.date


class Candidates(unittest.TestCase):
    def test_terminated_is_gone(self):
        g, skipped, _ = RL.candidates(roll(("12.6", "Terminated", "NDS", "Lena Quiroz", "12/3/2026")), {})
        self.assertEqual([(x.name, x.gone) for x in g], [("Lena Quiroz", D(2026, 12, 3))])
        self.assertEqual(skipped, [])

    def test_rehire_keeps_them(self):
        g, skipped, _ = RL.candidates(roll(
            ("8.23", "Terminated", "NDS", "Omar Vale", "8/20/2026"),
            ("12.13", "Active", "NDS", "Omar Vale", "")), {})
        self.assertEqual(g, [])
        self.assertIn("still around", skipped[0][1])

    def test_second_spelling_active_keeps_them(self):
        g, _, _ = RL.candidates(roll(
            ("11.8", "Terminated", "Verizon", "Tomas Reyna Ii", ""),
            ("11.8", "Active", "Verizon", "Tomas Ivo Reyna", "")), {})
        self.assertEqual(g, [])

    def test_on_board_without_t_keeps_them(self):
        g, _, _ = RL.candidates(roll(("11.29", "Terminated", "NDS", "Iris Pando", "11/30/2026")),
                                {"NDS Sales Board": board(("Iris Pando", ["2", "", "1", "", "", "", ""]))})
        self.assertEqual(g, [])

    def test_on_board_with_t_is_gone(self):
        g, _, _ = RL.candidates(roll(("12.6", "Terminated", "NDS", "Iris Pando", "12/9/2026")),
                                {"NDS Sales Board": board(("Iris Pando", ["", "T", "T", "T", "T", "T", "T"]))})
        self.assertEqual([x.name for x in g], ["Iris Pando"])

    def test_t_in_the_week_counts_as_terminated(self):
        r = roll(("12.13", "Active", "NDS", "Iris Pando", ""))
        r[2][9] = "T"                                   # Wed column (H=Mon)
        g, _, here = RL.candidates(r, {})
        self.assertEqual([x.name for x in g], ["Iris Pando"])
        self.assertNotIn("Iris Pando", here)

    def test_one_word_name_is_skipped(self):
        g, skipped, _ = RL.candidates(roll(("6.7", "Terminated", "Base", "Rolo", "8/23/2026")), {})
        self.assertEqual(g, [])
        self.assertIn("one name", skipped[0][1])

    def test_new_start_block_under_the_board_protects_nobody(self):
        g, _, _ = RL.candidates(roll(("12.6", "Terminated", "NDS", "Last Weeks Quitter", "12/9/2026")),
                                {"NDS Sales Board": board(("Iris Pando", [""] * 7))})
        self.assertEqual([x.name for x in g], ["Last Weeks Quitter"])

    def test_one_word_board_label_protects_nobody(self):
        g, _, _ = RL.candidates(roll(("11.1", "Terminated", "NDS", "Noel Arce", "11/2/2026")),
                                {"NDS Sales Board": board(("Noel", [""] * 7))})
        self.assertEqual([x.name for x in g], ["Noel Arce"])

    def test_duplicate_rows_merge_latest_date_fuller_name(self):
        g, _, _ = RL.candidates(roll(
            ("11.1", "Terminated", "NDS", "Zia Morel", "11/2/2026"),
            ("11.8", "Terminated", "NDS", "Zia Paz Morel", "11/4/2026")), {})
        self.assertEqual([(x.name, x.gone) for x in g], [("Zia Paz Morel", D(2026, 11, 4))])

    def test_since_drops_older_and_undated(self):
        g, _, _ = RL.candidates(roll(
            ("10.4", "Terminated", "NDS", "Ana Bel", "10/1/2026"),
            ("3.1", "Terminated", "B2B", "Cy Dorn", ""),
            ("12.6", "Terminated", "NDS", "Eve Fox", "12/2/2026")), {}, since=D(2026, 11, 1))
        self.assertEqual([x.name for x in g], ["Eve Fox"])

    def test_alias_of_someone_here_is_here(self):
        g, _, _ = RL.candidates(roll(
            ("11.1", "Terminated", "NDS", "Bea Lune", "11/2/2026"),
            ("12.13", "Active", "NDS", "Beatriz Solano", "")), {},
            aliases=[("Beatriz Solano", "Bea Lune")])
        self.assertEqual(g, [])

    def test_newest_first_undated_last(self):
        g, _, _ = RL.candidates(roll(
            ("3.1", "Terminated", "B2B", "Cy Dorn", ""),
            ("10.4", "Terminated", "NDS", "Ana Bel", "10/1/2026"),
            ("12.6", "Terminated", "NDS", "Eve Fox", "12/2/2026")), {})
        self.assertEqual([x.name for x in g], ["Eve Fox", "Ana Bel", "Cy Dorn"])


def rep(name, roster="active", email="x@y.com", start="", pk="1"):
    return {"pk": pk, "name": name, "email": email, "start": start, "retired": "", "roster": roster}


class PickOwnerVille(unittest.TestCase):
    def test_one_live_match(self):
        st, rec, email = RN.pick_ov("Lena Quiroz", D(2026, 12, 3), [rep("Lena Quiroz", email="LQ@x.com")], [])
        self.assertEqual((st, rec["name"], email), ("ok", "Lena Quiroz", "lq@x.com"))

    def test_two_live_matches_is_for_a_person(self):
        st, rec, _ = RN.pick_ov("Lena Quiroz", None, [rep("Lena Quiroz"), rep("Lena Quiroz", pk="2")], [])
        self.assertIsNone(rec)
        self.assertIn("2 live", st)

    def test_admin_list_is_for_a_person(self):
        st, rec, _ = RN.pick_ov("Lena Quiroz", None, [rep("Lena Quiroz", roster="admin")], [])
        self.assertIsNone(rec)
        self.assertIn("admin", st)

    def test_only_retired_is_already_and_keeps_the_email(self):
        st, rec, email = RN.pick_ov("Lena Quiroz", None, [rep("Lena Quiroz", roster="inactive", email="lq@x.com")], [])
        self.assertEqual((st, rec, email), ("already", None, "lq@x.com"))

    def test_not_found(self):
        st, rec, _ = RN.pick_ov("Lena Quiroz", None, [rep("Omar Vale")], [])
        self.assertEqual((st, rec), (RN.NOT_FOUND, None))

    def test_a_suffix_in_ownerville_is_still_them(self):
        reps = [rep("Cole Vane Ii", email="cv@x.com"), rep("Cole Vance", pk="2"), rep("Nicole Vane", pk="3")]
        st, rec, email = RN.pick_ov("Cole Ray Vane", D(2026, 12, 14), reps, [])
        self.assertEqual((st, rec["pk"], email), ("ok", "1", "cv@x.com"))

    def test_the_looser_match_leaves_old_leavers_alone(self):
        reps = [rep("Cole Vane Ii", email="cv@x.com")]
        for gone in (D(2026, 8, 10), None):
            self.assertEqual(RN.pick_ov("Cole Ray Vane", gone, reps, [])[0], RN.NOT_FOUND)

    def test_the_retire_goes_by_the_records_own_name(self):
        from automations.terminated_reps.ov_retire import retire_one
        reps = [rep("Cole Vane Ii", email="cv@x.com"), rep("Cole Vance", pk="2")]
        self.assertEqual(retire_one(None, "", "Cole Vane Ii", reps, apply=False, note="")[0], "ok")

    def test_started_after_they_left_is_someone_else(self):
        st, rec, _ = RN.pick_ov("Lena Quiroz", D(2026, 6, 1), [rep("Lena Quiroz", start="11/30/2026")], [])
        self.assertIsNone(rec)
        self.assertIn("after they left", st)

    def test_record_that_looks_like_someone_here_is_left_alone(self):
        st, rec, _ = RN.pick_ov("Jo Ramos", None, [rep("Jo Luis Ramos")], ["Jo Luis Ramos"])
        self.assertIsNone(rec)
        self.assertIn("still around", st)

    def test_placeholder_email_never_reaches_slack(self):
        _, _, email = RN.pick_ov("Lena Quiroz", None, [rep("Lena Quiroz", email="noemail@gmail.com")], [])
        self.assertEqual(email, "")


class Cli:
    def __init__(self, chans=()):
        self.chans = [{"name": c} for c in chans]

    def users_conversations(self, **kw):
        return {"channels": self.chans}


def users(**member):
    m = {"id": "U1", "profile": {"email": "lq@x.com", "real_name": "Lena Quiroz"}}
    m.update(member)
    return {"lq@x.com": [m]}


class PickSlack(unittest.TestCase):
    def test_found_by_email(self):
        st, acct = RN.pick_slack("lq@x.com", Cli(), users())
        self.assertEqual((st, acct["id"]), ("ok", "U1"))

    def test_own_office_channel_is_fine(self):
        st, _ = RN.pick_slack("lq@x.com", Cli(["carlos-office-recruiting-11580"]), users())
        self.assertEqual(st, "ok")

    def test_other_office_channel_means_moved(self):
        st, acct = RN.pick_slack("lq@x.com", Cli(["some-office-recruiting-22177"]), users())
        self.assertIsNone(acct)
        self.assertIn("moved office", st)

    def test_already_and_none_and_no_email(self):
        self.assertEqual(RN.pick_slack("lq@x.com", Cli(), users(deleted=True))[0], "already")
        self.assertEqual(RN.pick_slack("zz@x.com", Cli(), users())[0], "none")
        self.assertIn("no email", RN.pick_slack("", Cli(), users())[0])

    def test_admin_is_for_a_person(self):
        st, acct = RN.pick_slack("lq@x.com", Cli(), users(is_admin=True))
        self.assertIsNone(acct)
        self.assertIn("admin", st)

    def test_account_named_someone_else_is_left_alone(self):
        u = users(profile={"email": "lq@x.com", "real_name": "Office Hiring Desk"})
        st, acct = RN.pick_slack("lq@x.com", Cli(), u, names=("Lena Quiroz",))
        self.assertIsNone(acct)
        self.assertIn("not them", st)

    def test_nicknames_usernames_and_first_names_pass(self):
        for real, person in (("Robb Polanco", "Robert Polanco"), ("juanitah2004", "Juanita Hernandez"),
                             ("Allison", "Allison Mojica Cruz"), ("Darita", "Daris Cabreja"),
                             ("Tony Rodriguez", "Anthony Rodriguez"), ("A", "Anavay Bueno")):
            self.assertTrue(RN.resembles([person], [real]), (real, person))

    def test_clearly_different_name_is_caught(self):
        self.assertFalse(RN.resembles(["Azul Rivera"], ["Angeles Hernandez"]))
        self.assertFalse(RN.resembles(["Lena Quiroz"], ["Office Hiring Desk"]))

    def test_shorter_slack_name_still_counts(self):
        u = users(profile={"email": "lq@x.com", "real_name": "Lena Quiroz"})
        st, _ = RN.pick_slack("lq@x.com", Cli(), u, names=("Lena Maria Quiroz Paz",))
        self.assertEqual(st, "ok")


class SharedTargets(unittest.TestCase):
    def test_one_record_or_account_two_people_touches_neither(self):
        g1 = RL.Gone("Mia Soto", "NDS", None, "", 3)
        g2 = RL.Gone("Mia Ana Soto", "NDS", None, "", 4)
        rec, acct = {"pk": "9", "name": "Mia Soto"}, {"id": "U9", "name": "Mia Soto"}
        decided = [(g1, RN.Outcome("Mia Soto", "", ""), rec, acct),
                   (g2, RN.Outcome("Mia Ana Soto", "", ""), rec, acct)]
        RN.shared_dedupe(decided)
        self.assertTrue(all(r is None and a is None for _, _, r, a in decided))
        self.assertIn("matched 2 people", decided[0][1].ov)
        self.assertIn("matched 2 people", decided[1][1].slack)


class Decide(unittest.TestCase):
    def test_moved_office_stops_the_retire_too(self):
        g = RL.Gone("Lena Quiroz", "NDS", D(2026, 12, 3), "12.6", 3)
        o, rec, acct = RN.decide(g, [rep("Lena Quiroz", email="lq@x.com")], [],
                                 Cli(["some-office-recruiting-22177"]), users())
        self.assertIsNone(rec)
        self.assertIsNone(acct)
        self.assertIn("moved office", o.ov)

    def test_clean_case_would_do_both(self):
        g = RL.Gone("Lena Quiroz", "NDS", D(2026, 12, 3), "12.6", 3)
        o, rec, acct = RN.decide(g, [rep("Lena Quiroz", email="lq@x.com")], [], Cli(), users())
        self.assertEqual((o.ov, o.slack), ("would retire", "would deactivate"))
        self.assertIsNotNone(rec)
        self.assertIsNotNone(acct)

    def test_already_retired_still_gets_slack(self):
        g = RL.Gone("Lena Quiroz", "NDS", D(2026, 12, 3), "12.6", 3)
        o, rec, acct = RN.decide(g, [rep("Lena Quiroz", roster="inactive", email="lq@x.com")], [], Cli(), users())
        self.assertEqual((o.ov, o.slack), ("already", "would deactivate"))
        self.assertIsNone(rec)
        self.assertIsNotNone(acct)


class LoginsInUse(unittest.TestCase):
    def test_login_owner_keeps_ownerville_but_loses_slack(self):
        g = RL.Gone("Lena Quiroz", "NDS", D(2026, 11, 25), "11.29", 3)
        o, rec, acct = RN.decide(g, [rep("Lena Quiroz", email="lq@x.com")], [], Cli(), users(),
                                 logins=["Lena Quiroz"])
        self.assertEqual(o.ov, RN.OV_KEPT)
        self.assertIsNone(rec)
        self.assertEqual(o.slack, "would deactivate")
        self.assertIsNotNone(acct)

    def test_login_owners_read_from_payroll_transfers(self):
        vals = [["Customer", "Sale Date", "From Rep", "To Rep", "Note"],
                ["", "", "Lena Quiroz", "Omar Vale", "Omar sold under Lena's login"],
                ["", "", "Nico Paul Arce", "Nico Arce", "spelling fix"],
                ["", "", "Lena Quiroz", "Cy Dorn", ""]]
        self.assertEqual(RL.login_owners(vals), ["Lena Quiroz"])


class SlackByListedId(unittest.TestCase):
    """The order-log list's Slack ID, for when OwnerVille can't lead to the account."""
    G = RL.Gone("Lena Quiroz", "NDS", D(2026, 12, 14), "12.6", 3)
    TWO = [rep("Lena Quiroz", email="old@x.com", start="08/01/2026"),
           rep("Lena quiroz", pk="2", email="new@x.com", start="10-13-2026")]

    class Cli(Cli):
        def __init__(self, member=None, chans=()):
            super().__init__(chans)
            self.member, self.asked = member, []

        def users_info(self, user):
            self.asked.append(user)
            return {"user": self.member}

    @staticmethod
    def member(**kw):
        return {"id": "U7", "profile": {"real_name": "Lena Quiroz", "email": "lq@y.com"}, **kw}

    def go(self, cli, reps, users_by_email=None, ids=None, **kw):
        return RN.decide(self.G, reps, [], cli, users_by_email if users_by_email is not None else {},
                         slack_ids={"Lena Quiroz": "U7"} if ids is None else ids, **kw)

    def test_two_records_still_loses_slack(self):
        o, rec, acct = self.go(self.Cli(self.member()), self.TWO)
        self.assertEqual((o.slack, acct["id"], rec), ("would deactivate", "U7", None))
        self.assertEqual(o.ov, "2 live people named like this in OwnerVille (started 08/01 and 10/13)")

    def test_two_records_and_a_login_in_use_is_kept_quietly(self):
        o, rec, acct = self.go(self.Cli(self.member()), self.TWO, logins=["Lena Quiroz"])
        self.assertEqual((o.ov, rec), (RN.OV_KEPT, None))
        self.assertIsNotNone(acct)
        self.assertTrue(RN.settled(o.ov))

    def test_email_with_no_account_falls_back_to_the_list(self):
        o, rec, acct = self.go(self.Cli(self.member()), [rep("Lena Quiroz", email="other@x.com")])
        self.assertEqual((o.ov, o.slack, acct["id"]), ("would retire", "would deactivate", "U7"))

    def test_the_email_wins_when_it_finds_the_account(self):
        cli = self.Cli(self.member())
        _, _, acct = self.go(cli, [rep("Lena Quiroz", email="lq@x.com")], users())
        self.assertEqual((acct["id"], cli.asked), ("U1", []))

    def test_already_off_by_email_never_asks_the_list(self):
        cli = self.Cli(self.member())
        o, _, acct = self.go(cli, [rep("Lena Quiroz", email="lq@x.com")], users(deleted=True))
        self.assertEqual((o.slack, acct, cli.asked), ("already", None, []))

    def test_already_off_is_already(self):
        o, _, acct = self.go(self.Cli(self.member(deleted=True)), self.TWO)
        self.assertEqual((o.slack, acct), ("already", None))

    def test_same_checks_as_by_email(self):
        for member, chans, why in (
                (self.member(is_admin=True), (), "admin"),
                (self.member(profile={"real_name": "Office Hiring Desk"}), (), "not them"),
                (self.member(), ["some-office-recruiting-22177"], "moved office"),
                (self.member(), ["domin8-nds-sales"], "Atef's office")):
            o, _, acct = self.go(self.Cli(member, chans), self.TWO)
            self.assertIsNone(acct)
            self.assertIn(why, o.slack)

    def test_not_on_the_list_is_unchanged(self):
        cli = self.Cli(self.member())
        o, _, acct = self.go(cli, self.TWO, ids={"Omar Vale": "U7"})
        self.assertEqual((o.slack, acct, cli.asked), (RN.NO_EMAIL, None, []))

    def test_read_slack_ids(self):
        rows = [["Key", "Slack ID", "Name"], ["ALL", "UBOSS0001", "Boss One"],
                ["lena_quiroz", "U0AAAAAA1", "Lena Quiroz"], ["omar_vale", "not yet", "Omar Vale"],
                ["cy", "U0AAAAAA2", "Cy"], ["eve_fox", "U0AAAAAA3", "Eve Fox"],
                ["eve_fox2", "U0AAAAAA4", "Eve Fox"], ["", "", ""]]

        class GC:
            def open_by_key(self, key):
                return self

            def worksheet(self, title):
                return self

            def get_all_values(self):
                return rows

        self.assertEqual(RN.read_slack_ids(GC()), {"Lena Quiroz": "U0AAAAAA1"})


class KeepAndAtef(unittest.TestCase):
    G = RL.Gone("Lena Quiroz", "NDS", D(2026, 11, 25), "11.29", 3)

    def test_keep_on_slack_still_retires(self):
        o, rec, acct = RN.decide(self.G, [rep("Lena Quiroz", email="lq@x.com")], [], Cli(), users(),
                                 keep={"Lena Quiroz": (False, True)})
        self.assertEqual((o.ov, o.slack), ("would retire", RN.KEEP_SLACK))
        self.assertIsNotNone(rec)
        self.assertIsNone(acct)

    def test_keep_everywhere_touches_nothing(self):
        o, rec, acct = RN.decide(self.G, [rep("Lena Quiroz", email="lq@x.com")], [], Cli(), users(),
                                 keep={"Lena Quiroz": (True, True)})
        self.assertEqual((o.ov, o.slack, rec, acct), (RN.KEEP_OV, RN.KEEP_SLACK, None, None))
        self.assertTrue(RN.settled(o.ov) and RN.settled(o.slack))

    def test_atef_lookalike_is_left_alone_everywhere(self):
        o, rec, acct = RN.decide(self.G, [rep("Lena Quiroz", email="lq@x.com")], [], Cli(), users(),
                                 atef={"LENA M QUIROZ": D(2026, 12, 10)})
        self.assertEqual(o.atef, "LENA M QUIROZ")
        self.assertIsNone(rec)
        self.assertIsNone(acct)
        self.assertIn("Atef", o.ov)
        self.assertIn("Atef", o.slack)
        self.assertFalse(RN.settled(o.ov))

    def test_similar_needs_two_close_words(self):
        self.assertTrue(RN.similar("Maria Gonzales", "Maria Gonzalez"))
        self.assertTrue(RN.similar("Jose Ramos", "JOSE LUIS RAMOS"))
        self.assertFalse(RN.similar("Jose Ramos", "Jose Rodriguez"))
        self.assertFalse(RN.similar("Lena Quiroz", "Omar Vale"))

    def test_atef_sales_channel_means_moved(self):
        o, rec, acct = RN.decide(self.G, [rep("Lena Quiroz", email="lq@x.com")], [],
                                 Cli(["domin8-nds-sales"]), users())
        self.assertIsNone(rec)
        self.assertIsNone(acct)
        self.assertIn("Atef's office", o.slack)

    def test_gp_sales_membership_is_noted(self):
        o, _, acct = RN.decide(self.G, [rep("Lena Quiroz", email="lq@x.com")], [],
                               Cli(["alphalete-gp-sales"]), users())
        self.assertTrue(o.gp_sales)
        self.assertIsNotNone(acct)

    def test_read_keep(self):
        class WS:
            def get_all_values(self):
                return [["Name", "Keep in OwnerVille", "Keep on Slack", "Why"],
                        ["Lena Quiroz", "", "Yes", ""], ["Omar Vale", "yes", "yes", ""]]

        class Book:
            def worksheet(self, title):
                return WS()

        class GC:
            def open_by_key(self, key):
                return Book()

        self.assertEqual(RN.read_keep(GC()), {"Lena Quiroz": (False, True), "Omar Vale": (True, True)})


class Flags(unittest.TestCase):
    def test_dry_run_beats_live(self):
        from unittest import mock
        with mock.patch.object(RN, "run", return_value=[]) as m:
            RN.main(["--live", "--dry-run", "--report"])
        self.assertFalse(m.call_args.kwargs["live"])
        self.assertTrue(m.call_args.kwargs["do_report"])


class OfficeCheck(unittest.TestCase):
    def test_carlos_office_passes_raf_office_fails(self):
        board = ["Nia Bello", "Omar Vale", "Lena Quiroz", "Cy Dorn", "Eve Fox"]
        carlos = [rep(n) for n in board[:4]] + [rep("Someone Else")]
        raf = [rep("Raf Rep One"), rep("Raf Rep Two"), rep("Omar Vale")]
        self.assertTrue(RN.office_check(carlos, board)[0])
        self.assertFalse(RN.office_check(raf, board)[0])

    def test_retired_records_dont_count(self):
        board = ["Nia Bello", "Omar Vale", "Lena Quiroz"]
        self.assertFalse(RN.office_check([rep(n, roster="inactive") for n in board], board)[0])


class Report(unittest.TestCase):
    def test_done_flags_and_unfound(self):
        done = [RN.Outcome("Lena Quiroz", "NDS", "2026-12-03", ov="done", slack="done")]
        flags = [RN.Outcome("Omar Vale", "NDS", "", ov="2 live people named like this in OwnerVille", slack="no email in OwnerVille to find their Slack"),
                 RN.Outcome("Cy Dorn", "B2B", "", ov=RN.NOT_FOUND, slack="no email in OwnerVille to find their Slack")]
        t = RN.report_text(D(2026, 12, 14), done, flags)
        self.assertIn("Lena Quiroz, left 12/03: OwnerVille retired + Slack off", t)
        self.assertIn("Omar Vale: OwnerVille: 2 live", t)
        self.assertIn("1 not found in OwnerVille by name", t)
        self.assertNotIn("• Cy Dorn", t)

    def test_long_flag_lists_are_cut(self):
        flags = [RN.Outcome(f"Person {chr(65 + i)} Test", "NDS", "", ov="2 live", slack="none") for i in range(20)]
        t = RN.report_text(D(2026, 12, 14), [], flags)
        self.assertIn("…and 5 more", t)

    def test_channel_post_short_header_names_in_thread(self):
        done = [RN.Outcome("Lena Quiroz", "NDS", "2026-12-03", ov="done", slack="done"),
                RN.Outcome("Omar Vale", "NDS", "", ov="already", slack="done")]
        flags = [RN.Outcome("Cy Dorn", "B2B", "", ov="2 live people named like this in OwnerVille", slack="none"),
                 RN.Outcome("Eve Fox", "NDS", "", ov=RN.NOT_FOUND, slack="no email in OwnerVille to find their Slack")]
        head, replies = RN.post_text(D(2026, 12, 14), done, flags, ["U1", "U2", "U3", "U4"])
        self.assertIn("<@U1> <@U2> <@U3> <@U4>", head)
        self.assertIn("Removed 2 people", head)
        self.assertIn("1 retired in OwnerVille, 2 taken off Slack", head)
        self.assertNotIn("Lena", head)
        body = "\n".join(replies)
        self.assertIn("• Lena Quiroz (left 12/3): OwnerVille + Slack", body)
        self.assertIn("• Omar Vale: Slack", body)
        self.assertIn("• Cy Dorn: OwnerVille: 2 live", body)
        self.assertIn("1 more not found in OwnerVille", body)
        self.assertNotIn("Eve Fox", body)

    def test_long_lists_split_into_several_replies(self):
        done = [RN.Outcome(f"Person Number{i} Example", "NDS", "2026-11-02", ov="done", slack="done")
                for i in range(400)]
        head, replies = RN.post_text(D(2026, 12, 14), done, [], ["U1"])
        self.assertGreater(len(replies), 1)
        self.assertTrue(all(len(r) <= RN.CHUNK for r in replies))
        self.assertEqual(sum(r.count("• ") for r in replies), 400)

    def test_finished(self):
        self.assertTrue(RN.Outcome("a b", "", "", ov="already", slack="none").finished)
        self.assertFalse(RN.Outcome("a b", "", "", ov="would retire", slack="none").finished)


if __name__ == "__main__":
    unittest.main()
