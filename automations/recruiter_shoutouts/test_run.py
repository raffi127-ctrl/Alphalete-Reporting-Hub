import datetime as dt
import unittest
from unittest import mock
from pathlib import Path

from automations.recruiter_shoutouts import run as r


def row(who, day, q, st="", name="Ann Lee"):
    return {"office": "X", "date": day, "who": who, "name": name, "qualify": q, "star": st}


class ShoutoutsTest(unittest.TestCase):
    D = dt.date(2026, 12, 1)

    def setUp(self):
        # never read the real team list (a private Sheet / this Mac's cache) in tests
        from unittest import mock
        p = mock.patch.object(r, "load_team", return_value=[])
        p.start()
        self.addCleanup(p.stop)

    def test_send_windows_are_central_time(self):
        wed = dt.datetime(2026, 12, 2)
        at = lambda h, m: r.scheduled_mode(wed.replace(hour=h, minute=m))
        self.assertIsNone(at(7, 45))
        self.assertEqual(at(7, 50), "morning")             # Eve 12/4: was 8:15
        self.assertEqual(at(8, 15), "morning")
        self.assertIsNone(at(12, 0))
        self.assertEqual(at(17, 0), "evening")
        self.assertEqual(at(11, 15), "morning")
        self.assertEqual(at(11, 20), "wellness")
        self.assertEqual(at(11, 45), "wellness")
        self.assertIsNone(at(12, 20))                       # 12/2: before the icebreakers start
        self.assertEqual(r.scheduled_mode(dt.datetime(2026, 12, 4, 12, 20)), "icebreaker")
        self.assertIsNone(r.scheduled_mode(dt.datetime(2026, 12, 4, 15, 30)))   # moved to 12:20 (Eve 12/3)
        # a different line every workday; every line once per round; no repeat across rounds
        days = [dt.date(2026, 12, 7) + dt.timedelta(days=i) for i in range(400)]
        days = [d for d in days if d.weekday() < 5]
        got = [r.wellness_line(d) for d in days]
        n = len(r.WELLNESS_LINES)
        for a_, b_ in zip(got, got[1:]):
            self.assertNotEqual(a_, b_)
        start = next(i for i, d in enumerate(days) if r.workday_number(d) % n == 0)
        for k in range(start, len(got) - n, n):
            self.assertEqual(sorted(got[k:k + n]), sorted(r.WELLNESS_LINES))
        import re as _re
        for line in r.WELLNESS_LINES:
            self.assertTrue(_re.search(r.MARK["wellness"], line, _re.I), line)
        self.assertIsNone(at(20, 0))
        self.assertIsNone(r.scheduled_mode(dt.datetime(2026, 12, 5, 17, 0)))   # Saturday

    def test_stars_only_required_on_qualified_rows(self):
        rows = [row("A", "12/1/2026", "Qualify", "4 Star"),
                row("A", "12/1/2026", "Disqualify"),           # no stars: fine
                row("B", "12/1/2026", "Qualify")]              # qualified, no stars
        people, _ = r.by_person_day(rows)
        self.assertEqual(people["a"][self.D].missing, 0)
        self.assertEqual(people["b"][self.D].missing, 1)
        self.assertIsNotNone(r.sheet_reminder({"rows": rows}, self.D))

    def test_green_is_60_and_up_and_grouped_by_percent(self):
        rows = []
        for who, q in (("A", 9), ("B", 9), ("C", 6)):
            rows += [row(who, "12/1/2026", "Qualify", "3 Star")] * q
            rows += [row(who, "12/1/2026", "Disqualify")] * (10 - q)
        people, names = r.by_person_day(rows)
        self.assertTrue(r.is_green(people["c"][self.D]))          # 60%
        g = r.group_by_pct([(k, people[k][self.D]) for k in ("a", "b")], names)
        self.assertEqual(g, [("90%", ["A", "B"])])

    def test_sheet_line_never_names_anyone(self):
        rows = [row("A", "12/1/2026", "Qualify", "3 Star")] * 5 + \
               [row("B", "12/1/2026", "Qualify")] * 5
        self.assertNotIn("ARS", "\n".join(r.build({"rows": rows}, self.D)))   # not in the 5 PM post (Megan 12/3)
        line = r.sheet_reminder({"rows": rows}, self.D)       # its own message
        self.assertIsNotNone(line)
        self.assertNotIn("A", line.replace("ARS", "").replace("PM CT", ""))

    def test_live_five_stars_one_message_and_wrapup_line(self):
        rows = [row("Val", "12/1/2026", "Qualify", "5 Star", "A B"),
                row("Val", "12/1/2026", "Qualify", "5 Star", "C D"),
                row("Mavi", "12/1/2026", "Qualify", "5 Star", "E F")]
        keys = r.five_star_keys(rows, self.D)
        self.assertEqual(len(keys), 3)
        msg = r.live_message(keys, self.D)
        self.assertEqual(len(msg.splitlines()), 2)      # one line per recruiter
        self.assertNotIn("ravioles", msg)               # only when asked for
        # Eve 12/4: Val (2) and Mavi (1), different counts -> plain lines, ONE closer
        busy = r.live_message(keys, self.D, ravioles=True).splitlines()
        self.assertEqual(sum("ravioles" in l for l in busy), 1)
        self.assertIn("ravioles", busy[-1])
        for l in busy:
            self.assertTrue(any(x in l for x in ("sumó", "sumaron")), l)   # no LIVE_LINES muletilla
        self.assertNotIn("ravioles", r.live_message({"k": "Val"}, self.D, ravioles=True))  # alone: never
        self.assertIn("Val", msg)
        self.assertNotIn("A B", msg)                    # candidate names never posted

    def test_solo_five_star_line_rotates_through_the_day(self):
        # Megan 12/4: every solo 5-star post said "worth every 'can you hear me?'"
        lines = [r.live_message({"k": "Ana"}, self.D, start=n) for n in range(len(r.LIVE_LINES))]
        self.assertEqual(len(set(lines)), len(lines))
        self.assertEqual(sum("can you hear me" in l for l in lines), 1)

    def test_race_asks_say_first_and_kinds_share_one_count(self):
        for ask in r.RACE_ASKS:                       # Megan 12/4: "place your bets" alone wasn't clear
            self.assertTrue("first" in ask.lower() or "primero" in ask.lower(), ask)
        D = dt.date(2026, 12, 4)
        g = lambda n: f"{n}"
        racers = {5: [("a", "Amy"), ("b", "Bea")]}
        bonus, bkeys, _ = r.races("bwk", racers, {}, set(), D, g, g)
        qual, _, _ = r.races("q", racers, {}, set(), D, g, g, offset=r._nraces(bkeys))
        self.assertNotEqual(bonus[0].split(" — ")[-1], qual[0].split(" — ")[-1])

    def test_live_five_stars_same_count_share_one_line_and_one_closer(self):
        keys = {"1": "Naiara", "2": "Agustina", "3": "Candela", "4": "Rafaela"}
        msg = r.live_message(keys, self.D, ravioles=r.RAVIOLES).splitlines()
        self.assertEqual(len(msg), 1)
        self.assertTrue(msg[0].startswith("⭐ *Agustina*, *Candela*, *Naiara* y *Rafaela* sumaron un 5-star candidate! "))
        self.assertIn(r._words(r.RAVIOLES), r._words(msg[0]))      # what run_live checks
        self.assertEqual(r.join_names(["Eva", "Isabella"]), "*Eva* e *Isabella*")

    def test_live_milestones_busy_pass_plain_lines_one_closer(self):
        new = {f"q|{w.lower()}|5": ("q", w, 5) for w in ("Gabriela M", "Miroslava", "Nicole Paz")}
        new["q|camila|15"] = ("q", "Camila G", 15)
        new["q|camilo|15"] = ("q", "Camilo", 15)
        new["q|naiara|20"] = ("q", "Naiara", 20)
        msg = r.milestone_message(new, self.D, {}, avoid=r.BUSY_CLOSERS[0]).splitlines()
        self.assertEqual(msg[:3], ["🏆 *Naiara*: 20 qualified today",
                                   "*Camila G* y *Camilo*: 15 qualified today ⚡",
                                   "👏 *Gabriela M*, *Miroslava* y *Nicole Paz*: 5 qualified today"])
        self.assertIn(msg[3], [r.tidy(c, True) for c in r.BUSY_CLOSERS] + [r.tidy(c) for c in r.BUSY_CLOSERS])
        self.assertNotIn(msg[3], (r.tidy(r.BUSY_CLOSERS[0]), r.tidy(r.BUSY_CLOSERS[0], True)))      # 5-star closer never repeated
        self.assertEqual(len(msg), 4)
        new["team|250"] = ("team", "", 250)                  # team line closes instead
        msg = r.milestone_message(new, self.D, {}).splitlines()
        self.assertEqual(len(msg), 4)
        self.assertIn("250", msg[3])
        self.assertFalse(any("team" in c.lower() for c in r.BUSY_CLOSERS))

    def test_one_emoji_per_line_alternating_start_end(self):
        self.assertEqual(r.tidy("🔥 *Amy*: *10 qualified* today and counting — ¡imparable!"),
                         "*Amy*: 10 qualified today and counting — ¡imparable! 🔥")
        self.assertEqual(r.tidy("🔥 *Amy*: *10 qualified* today", lead=True),
                         "🔥 *Amy*: 10 qualified today")
        self.assertEqual(r.tidy("*Amy*: 10 qualified today 💪", lead=True), "💪 *Amy*: 10 qualified today")
        self.assertEqual(r.tidy("⭐ *Ana* just interviewed a 5-star candidate! 👀", lead=True),
                         "⭐ *Ana* just interviewed a 5-star candidate!")
        self.assertEqual(r.tidy("🎉 *TEAM:* 250 qualified candidates today — ¡qué equipo!"),
                         "Team: 250 qualified candidates today — ¡qué equipo! 🎉")

    def test_live_milestones_two_groups_keep_their_muletillas(self):
        new = {"a": ("q", "Camila G", 15), "b": ("q", "Camilo", 15), "c": ("q", "Naiara", 20)}
        msg = r.milestone_message(new, self.D, {}).splitlines()
        self.assertEqual(len(msg), 2)
        self.assertIn("*Camila G* y *Camilo*: 15 qualified today — ", msg[1])

    def test_top3_is_showed_up_retention_on_the_2nd_round_date(self):
        def r2(who, showed):
            x = row(who, "11/30/2026", "Qualify", "3 Star")
            x.update(booked="Booked", date2="12/1/2026", showed=showed)
            return x
        rows = [r2("A", "Showed")] * 3 + [r2("B", "Showed")] * 2 + [r2("B", "No Show")]
        msgs = r.build({"rows": rows}, self.D)
        top = [m for m in msgs if m.startswith("🏆")][0]
        self.assertIn("showed up retention", top)
        self.assertIn("🥇 *A* 100% · 🥈 *B* 67%", top)          # one line (Megan 12/3)

    def test_owner_never_in_the_5pm_rankings(self):
        """Eve 12/21: "Owner" showed in Best week on 12/18. The office owner
        never shows in a ranking."""
        def r2(who, showed):
            x = row(who, "11/30/2026", "Qualify", "3 Star")
            x.update(booked="Booked", date2="12/1/2026", showed=showed)
            return x
        rows = [r2("Owner", "Showed")] * 4 + [r2("A", "Showed")] * 2 + [r2("A", "No Show")]
        msg = r.build({"rows": rows}, self.D)[0]
        self.assertNotIn("Owner", msg)
        self.assertIn("🥇 *A* 67%", msg)
        reply = r.names_reply({"rows": rows}, dt.date(2026, 11, 30)) or ""
        self.assertNotIn("Owner", reply)

    def test_top3_tags_known_recruiters(self):
        """Camila 12/16: the 5 PM post @-tags who has a Slack id; the rest stay bold."""
        def r2(who, showed):
            x = row(who, "11/30/2026", "Qualify", "3 Star")
            x.update(booked="Booked", date2="12/1/2026", showed=showed)
            return x
        rows = [r2("Mariana", "Showed")] * 3 + [r2("Nobody Known", "Showed")] * 3
        top = r.build({"rows": rows}, self.D)[0]
        self.assertIn("<@U0BJBRGFGA3> 100%", top)
        self.assertIn("*Nobody Known* 100%", top)
        self.assertNotIn("<@", r.build({"rows": rows}, self.D, sample=True)[0])
        ids = r.load_slack_ids()
        self.assertEqual(ids[r._key("Lucía")], ids[r._key("Lucia")])   # accents ignored

    def test_evening_is_short_no_name_lists(self):
        rows = []
        for who in ("Ana", "Bea", "Cy"):
            rows += [row(who, "12/1/2026", "Qualify", "3 Star")] * 7
            rows += [row(who, "12/1/2026", "Disqualify")] * 3
        msgs = r.build({"rows": rows}, self.D)
        lines = [l for m in msgs for l in m.splitlines()]
        self.assertFalse([l for l in lines if l.startswith("🟢") or l.startswith("🙅")])
        line = [l for l in lines if l.startswith("✅")][0]
        self.assertIn("*21* qualified", line)
        self.assertNotIn("Ana", "\n".join(lines))
        reply = r.names_reply({"rows": rows}, self.D)          # the names go in the thread
        self.assertIn("*70%*: Ana, Bea, Cy", reply[0])

    def test_evening_is_one_compact_block(self):
        """Megan 12/3: 'bulky'. One message, no sign-off line, no emoji per stat."""
        def r2(who, showed):
            x = row(who, "11/30/2026", "Qualify", "3 Star")
            x.update(booked="Booked", date2="12/1/2026", showed=showed)
            return x
        rows = [r2("A", "Showed")] * 3 + [r2("B", "Showed")] * 3
        for who in ("Ana", "Bea"):
            rows += [row(who, "12/1/2026", "Qualify", "5 Star")] * 7
            rows += [row(who, "12/1/2026", "Disqualify")] * 3
        msgs = r.build({"rows": rows}, self.D)
        self.assertEqual(len(msgs), 1)                       # one block, no dividers
        lines = msgs[0].splitlines()
        self.assertEqual(len(lines), 3)                      # title, Top 3 on one line, team total
        self.assertFalse(set(lines) & set(r.CLOSERS))        # no everyday sign-off line
        self.assertNotIn("thread", msgs[0].lower())          # no "Names in the thread" pointer
        self.assertIn("in the green", r.names_reply({"rows": rows}, self.D)[0].lower())  # names still in the reply

    # ---- bonus levels (Megan 12/3) ------------------------------------
    def _r2(self, who, d2, showed, first="10/1/2026"):
        x = row(who, first, "Qualify", "3 Star")
        x.update(booked="Booked", date2=d2, showed=showed)
        return x

    def test_bonus_week_counts_like_the_sheet_but_not_todays_pending(self):
        # Wed 12/2: Mon 6 showed of 8, today 2 showed + 1 no show + 3 not yet typed
        rows = ([self._r2("Ana", "11/30/2026", "Showed")] * 6 + [self._r2("Ana", "11/30/2026", "")] * 2
                + [self._r2("Ana", "12/2/2026", "Showed")] * 2 + [self._r2("Ana", "12/2/2026", "No Show")]
                + [self._r2("Ana", "12/2/2026", "")] * 3)
        people, _ = r.by_person_day(rows)
        self.assertEqual(r.week_showed(people["ana"], dt.date(2026, 12, 2)), (8, 11))   # Mon blanks count, today's don't
        self.assertEqual(r.bonus_tier(65, 100), 65)
        self.assertEqual(r.bonus_tier(64, 100), None)
        self.assertEqual(r.bonus_tier(85, 100), 85)
        self.assertEqual(r.bonus_tier(8, 11), 65)            # 73%

    def test_bonus_skips_trainees_and_thin_weeks(self):
        D = dt.date(2026, 12, 2)
        rows = ([self._r2("Vet", "11/30/2026", "Showed")] * 10
                + [self._r2("New", "11/30/2026", "Showed", first="11/20/2026")] * 10   # month 0-1: training
                + [self._r2("Thin", "11/30/2026", "Showed")] * 4)                       # < 10 counted
        st = r.bonus_status(rows, D)
        self.assertEqual(set(st), {"vet"})
        self.assertEqual(st["vet"][3], 85)

    def test_bonus_message_groups_and_close_is_one_show(self):
        D = dt.date(2026, 12, 2)
        # 14 of 19 = 73.7%: in 65, one more show = 15/20 = 75% -> close to 75
        rows = [self._r2("Ana", "11/30/2026", "Showed")] * 14 + [self._r2("Ana", "11/30/2026", "No Show")] * 5
        rows += [self._r2("Bea", "11/30/2026", "Showed")] * 9 + [self._r2("Bea", "11/30/2026", "No Show")] * 1
        rows += [self._r2("Cy", "11/30/2026", "Showed")] * 9 + [self._r2("Cy", "11/30/2026", "No Show")] * 1
        keys = r.bonus_keys(rows, D)
        msg = r.bonus_message(keys, D).splitlines()
        self.assertIn(" *Bea* y *Cy*: 85% of your candidates showed up to their 2nd round this week — bonus range! ", msg[0])
        self.assertIn(" *Ana*: 65% of your candidates showed up to their 2nd round this week — bonus range!", msg[1])
        self.assertIn(" *Ana*: 1 more candidate showing up to their 2nd round puts you at 75% this week — bonus range", msg[2])
        self.assertTrue(all(l.split(" ")[0] in r.MONEY for l in msg))      # money emojis on money (Megan 12/3)
        self.assertNotIn("$", "\n".join(msg))                  # never a dollar amount
        self.assertFalse([l for l in msg if "zone" in l or "earned" in l])   # midweek = on track only
        # Ana was on track for 75 earlier, slipped: the nudge still goes out, never "dropped"
        close = {k: v for k, v in keys.items() if k.startswith("close|")}
        nudge = r.bonus_message(close, D)
        self.assertIn("*Ana*: 1 more candidate showing up to their 2nd round puts you at 75%", nudge)
        self.assertNotIn("drop", nudge.lower())

    def test_top_level_gets_a_joke_others_dont(self):
        D = dt.date(2026, 12, 2)
        new = {"a": ("zone", "ana", "Ana", 85), "z": ("zone", "zoe", "Zoe", 85),
               "b": ("zone", "pia", "Pia", 70), "c": ("zone", "bea", "Bea", 65)}
        lines = r.bonus_message(new, D).splitlines()
        jokes = [l for l in lines if any(j in l for j in r.BIG_BONUS_JOKES)]
        cheers = [l for l in lines if any(c in l for c in r.TOP_CHEERS)]
        self.assertEqual(len(jokes), 1)                     # Ana + Zoe together at 85%: a joke
        self.assertIn("*Zoe*", jokes[0])
        self.assertEqual(len(cheers), 1)                    # Pia alone at Profits' 70%: encouragement, no joke (Eve 12/4)
        self.assertIn("*Pia*", cheers[0])
        self.assertTrue(all("Keep it up through the end of the week" in l for l in lines))   # never reads as guaranteed

    def test_one_joke_per_post(self):
        # two groups at the top (85% and Profits' 70%) in the same pass: one joke, the other a cheer
        new = {"a": ("zone", "ana", "Ana", 85), "z": ("zone", "zoe", "Zoe", 85),
               "b": ("zone", "pia", "Pia", 70), "c": ("zone", "lu", "Lu", 70)}
        lines = r.bonus_message(new, dt.date(2026, 12, 2)).splitlines()
        self.assertEqual(len([l for l in lines if any(j in l for j in r.BIG_BONUS_JOKES)]), 1)
        self.assertEqual(len([l for l in lines if any(c in l for c in r.TOP_CHEERS)]), 1)

    def test_bonus_live_first_pass_of_the_week_posts_nothing(self):
        import tempfile
        from pathlib import Path as P
        from unittest import mock
        now = dt.datetime(2026, 12, 2, 10, 0)
        rows = [self._r2("Ana", "11/30/2026", "Showed")] * 14 + [self._r2("Ana", "11/30/2026", "No Show")] * 5
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(r, "STATE", P(tmp)), \
                mock.patch("automations.shared.slack_metrics_post._client") as cl:
            (P(tmp) / "five-stars-2026-12-02.json").write_text("[]", encoding="utf-8")
            r.run_live("C", now, {"rows": rows})
            cl.return_value.chat_postMessage.assert_not_called()          # seeded, not dumped
            rows += [self._r2("Ana", "11/30/2026", "Showed")] * 2         # 16/21 = 76%
            r.run_live("C", now.replace(minute=15), {"rows": rows})
            text = cl.return_value.chat_postMessage.call_args.kwargs["text"]
            self.assertIn("*Ana*: 75% of your candidates showed up to their 2nd round this week", text)
            cl.reset_mock()
            r.run_live("C", now.replace(minute=30), {"rows": rows})
            cl.return_value.chat_postMessage.assert_not_called()          # once a week

    def test_bonus_uses_camilas_team_list(self):
        """Agency picks the levels (Profits/SSO 60/65/70), one FULL month from the
        start date ends training, offboarded people are out, 'Owner' is never a recruiter."""
        D = dt.date(2026, 12, 3)
        team = [{"name": "Pia Lopez", "agency": "SSO", "start": dt.date(2026, 5, 1), "active": True},
                {"name": "Ana Torres", "agency": "Digital Executive", "start": dt.date(2026, 5, 1), "active": True},
                {"name": "Bela Vaz", "agency": "Digital Executive", "start": dt.date(2026, 11, 3), "active": True},
                {"name": "Cora Diaz", "agency": "Digital Executive", "start": dt.date(2026, 11, 4), "active": True},
                {"name": "Eva Ruiz", "agency": "Profits", "start": dt.date(2026, 1, 1), "active": False}]
        rows = []
        for who in ("Pia", "Ana", "Bela", "Cora", "Eva", "Owner"):   # 7 of 10 = 70% each, all first seen 11/30
            rows += [self._r2(who, "11/30/2026", "Showed", first="11/30/2026")] * 7
            rows += [self._r2(who, "11/30/2026", "No Show", first="11/30/2026")] * 3
        st = r.bonus_status(rows, D, team=team)
        self.assertEqual(set(st), {"pia", "ana", "bela"})          # Cora: 11/4 -> not 1 full month; Eva offboarded
        rows += [self._r2("Zed", "11/30/2026", "Showed", first="9/1/2026")] * 10
        self.assertNotIn("zed", r.bonus_status(rows, D, team=team))   # not on Camila's list: no bonus call-outs
        self.assertEqual((st["pia"][3], st["ana"][3]), (70, 65))    # same 70%: top Profits/SSO level vs 65 on the other scale
        self.assertEqual(r.bonus_tier(6, 10, r.PROFITS_TIERS), 60)
        self.assertIsNone(r.bonus_tier(59, 100, r.PROFITS_TIERS))
        self.assertEqual(r.full_months(dt.date(2026, 10, 6), D), 1)
        self.assertEqual(r.full_months(dt.date(2026, 11, 3), D), 1)
        self.assertEqual(r.full_months(dt.date(2026, 11, 4), D), 0)

    def test_match_team_short_names_to_full_names(self):
        team = [{"name": n, "agency": "Digital Executive", "start": None, "active": True} for n in (
            "Camila Geraci", "Camila Plos", "Carolina Plos", "Daniela Colorado", "Francesa Oderda Subrini",
            "Gabriela Muñoz Toro", "Gabriela Sosa", "Luciana García Cayetano", "Ludmila Abril",
            "Ludmila Alvarellos", "Mavi Ferrero", "Agustina Gómez")]
        names = {r._key(n): n for n in ("Camila P", "Camila G", "Carolina P", "Daniela C.", "Daniela", ".Daniela",
                                        "Francesca", "Gabriela MT", "Gabriela So.", "Ludmila Abril", "Ludmila",
                                        "Mavi", "Agustina", "Zoe")}
        got = {names[k]: p["name"] for k, p in r.match_team(names, team).items()}
        self.assertEqual(got["Camila P"], "Camila Plos")
        self.assertEqual(got["Camila G"], "Camila Geraci")
        self.assertEqual(got["Carolina P"], "Carolina Plos")
        self.assertEqual(got["Daniela C."], "Daniela Colorado")
        self.assertNotIn("Daniela", got)                 # a bare first name a specific one already claims
        self.assertNotIn(".Daniela", got)
        self.assertEqual(got["Francesca"], "Francesa Oderda Subrini")   # typo on the list
        self.assertEqual(got["Gabriela MT"], "Gabriela Muñoz Toro")
        self.assertEqual(got["Gabriela So."], "Gabriela Sosa")
        self.assertEqual(got["Ludmila Abril"], "Ludmila Abril")
        self.assertEqual(got["Ludmila"], "Ludmila Alvarellos")   # two Ludmilas: the AppStream name list settles it
        self.assertEqual(got["Mavi"], "Mavi Ferrero")
        self.assertEqual(got["Agustina"], "Agustina Gómez")
        self.assertNotIn("Zoe", got)
        team2 = team + [{"name": n, "agency": "Profits", "start": None, "active": True}
                        for n in ("Jess Seinfeld", "Evangelina Roca")]
        names2 = {r._key(n): n for n in ("Jessica", "Eva", "Gabriela M", "Gabriela MT")}
        got2 = {names2[k]: p["name"] for k, p in r.match_team(names2, team2).items()}
        self.assertEqual(got2, {"Jessica": "Jess Seinfeld", "Eva": "Evangelina Roca",
                                "Gabriela M": "Gabriela Muñoz Toro", "Gabriela MT": "Gabriela Muñoz Toro"})

    def test_read_team_rows_from_the_trackers_excel(self):
        vals = [["Interviewers · 2 activas · 1 offboarded · 12/03/2026"], [],
                ["Nombre completo", "Agencia", "Start date", "Antigüedad", "Estado"],
                ["Bela Vaz", "Digital Executive", "11/03/2026", "1 mes", "Activa"],
                ["Eva Ruiz", "Profits", "01/01/2026", "11 meses", "Offboarded 11/20/2026"]]
        team = r.read_team_rows(vals)
        self.assertEqual([(p["name"], p["start"], p["active"]) for p in team],
                         [("Bela Vaz", dt.date(2026, 11, 3), True), ("Eva Ruiz", dt.date(2026, 1, 1), False)])

    def test_monday_morning_has_last_weeks_earned_bonuses_from_the_whole_week(self):
        M = dt.date(2026, 12, 7)
        # Wed: Ana 9 of 10 (on track for 85) ... then Saturday's no-shows pull her to 75
        rows = [self._r2("Ana", "12/2/2026", "Showed")] * 9 + [self._r2("Ana", "12/2/2026", "No Show")]
        rows += [self._r2("Ana", "12/5/2026", "No Show")] * 2              # Sat: 9/12 = 75%
        rows += [self._r2("Bea", "12/1/2026", "Showed")] * 7 + [self._r2("Bea", "12/1/2026", "")] * 3   # blanks count once the week is over
        self.assertEqual(r.last_week_bonus_line(rows, M), "💰 *Last week's bonuses (2nd round show-ups):*\n💵 *75%:* Ana\n💵 *65%:* Bea")
        self.assertIsNone(r.last_week_bonus_line([], M))
        # the Friday 5 PM post no longer carries a bonus line
        fri = rows + [row("Ana", "12/4/2026", "Qualify")] * 5
        self.assertNotIn("bonus", r.build({"rows": fri}, dt.date(2026, 12, 4))[0].lower())

    # ---- races (Megan 12/3: "ask who's gonna win") -------------------------
    def test_race_called_once_then_the_winner_replaces_the_milestone(self):
        import tempfile, json as js
        from pathlib import Path as P
        from unittest import mock
        D, now = dt.date(2026, 12, 1), dt.datetime(2026, 12, 1, 10, 0)
        rows = [row("Amy", "12/1/2026", "Qualify")] * 9 + [row("Leny", "12/1/2026", "Qualify")] * 9
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(r, "STATE", P(tmp)), \
                mock.patch.object(r, "MESSI_NEXT", P(tmp) / "messi-next"), \
                mock.patch("automations.shared.slack_metrics_post._client") as cl:
            seed = sorted(set(r.milestone_keys(rows, D)) | {r.MS_ON, r.MS3_ON})
            (P(tmp) / "five-stars-2026-12-01.json").write_text(js.dumps(seed), encoding="utf-8")
            r.run_live("C", now, {"rows": rows})
            text = cl.return_value.chat_postMessage.call_args.kwargs["text"]
            self.assertIn("🏁 *Amy* y *Leny* are both 1 away from 10 qualified today — ", text)
            cl.reset_mock()
            r.run_live("C", now.replace(minute=15), {"rows": rows})       # same race: not again
            cl.return_value.chat_postMessage.assert_not_called()
            rows = rows + [row("Amy", "12/1/2026", "Qualify")]            # Amy gets to 10 first
            r.run_live("C", now.replace(minute=30), {"rows": rows})
            text = cl.return_value.chat_postMessage.call_args.kwargs["text"]
            wins = [l.format(who="Amy", goal="10 qualified") for l in r.WIN_LINES]
            self.assertTrue(any(f"🏆 {w}" in text for w in wins))
            self.assertTrue(any(f"*Leny*, {n}" in text for n in r._keep_going("tomorrow")))   # the one who didn't win
            self.assertNotIn("*Amy*: 10 qualified", text)                  # winner line replaces it
            cl.reset_mock()
            rows = rows + [row("Leny", "12/1/2026", "Qualify")]           # Leny's 10 = a normal milestone
            r.run_live("C", now.replace(minute=45), {"rows": rows})
            text = cl.return_value.chat_postMessage.call_args.kwargs["text"]
            self.assertFalse([w for w in r.WIN_LINES if w.format(who="Leny", goal="10 qualified") in text])
            self.assertIn("Leny", text)

    def test_race_pools_have_15_and_roll_without_repeats(self):
        D = dt.date(2026, 12, 1)
        for pool in (r.WIN_LINES, r.RACE_ASKS, r.TIE_LINES, r._keep_going("tomorrow"), r._keep_going("next week")):
            self.assertEqual(len(pool), 15)
            self.assertEqual(len({r.wellness_line(D, pool, seed="t", k=i) for i in range(15)}), 15)   # a round = all 15, no repeat
        self.assertFalse([l for l in r.WIN_LINES + r.TIE_LINES if "ganadora" in l.lower()])
        self.assertIn("the week isn't over yet 👀", r._keep_going("next week"))

    def test_race_helper_tie_and_single_racer(self):
        D = dt.date(2026, 12, 1)
        g = lambda n: f"{n} qualified"
        lines, keys, _ = r.races("q", {10: [("a", "Amy")]}, {}, set(), D, g, g)
        self.assertEqual(lines, [])                                        # one person is not a race
        lines, keys, _ = r.races("q", {10: [("a", "Amy"), ("b", "Bea"), ("c", "Cy")]}, {}, set(), D, g, g)
        self.assertIn("are all 1 away from 10 qualified", lines[0])
        lines, more, won = r.races("q", {}, {10: [("a", "Amy"), ("b", "Bea")]}, keys, D, g, g)
        self.assertTrue(any(x.format(names="*Amy* y *Bea*", goal="10 qualified", n=2) in lines[0]
                            for x in r.TIE_LINES))
        self.assertEqual(won, {(10, "a"), (10, "b")})
        self.assertEqual(r.races("q", {}, {10: [("c", "Cy")]}, keys | more, D, g, g)[0], [])   # race already won

    def test_bonus_race_merges_the_close_lines(self):
        D = dt.date(2026, 12, 2)
        rows = []
        for who in ("Ana", "Bea"):          # 12 of 19 = 63%: one show from 65 (13/20)
            rows += [self._r2(who, "11/30/2026", "Showed")] * 12 + [self._r2(who, "11/30/2026", "No Show")] * 7
        st = r.bonus_status(rows, D)
        racers = {65: [(k, v[0]) for k, v in st.items() if v[4] == 65]}
        lines, keys, _ = r.races("bwk", racers, {}, set(), D, lambda t: f"the {t}% bonus mark this week",
                                 lambda t: f"the {t}% mark", away="1 show away from")
        self.assertIn("🏁 *Ana* y *Bea* are both 1 show away from the 65% bonus mark this week", lines[0])
        money = r.races("bwk", racers, {}, set(), D, lambda t: f"the {t}% bonus mark this week",
                        lambda t: f"the {t}% mark", away="1 show away from", call_emoji="💸")[0][0]
        self.assertTrue(money.startswith("💸 *Ana* y *Bea*"))

    def test_live_milestones_only_counts_once_each(self):
        rows = [row("Val", "12/1/2026", "Qualify")] * 11 + [row("Mavi", "12/1/2026", "Qualify")] * 5
        marks = r.milestone_keys(rows, self.D)
        self.assertEqual(set(marks), {"q|val|10"})
        msg = r.milestone_message(marks, self.D)
        self.assertEqual(len(msg.splitlines()), 1)         # Val jumped 0 -> 10: only "10"
        self.assertIn("10 qualified", msg)
        self.assertNotIn("Mavi", msg)                      # 5: no milestone (Camila 12/4)
        seen = set(marks)                                  # next pass: nothing new
        rows += [row("Val", "12/1/2026", "Qualify")]
        new = {k: v for k, v in r.milestone_keys(rows, self.D).items() if k not in seen}
        self.assertIsNone(r.milestone_message(new, self.D))

    def test_team_milestone(self):
        rows = [row(f"R{i}", "12/1/2026", "Qualify") for i in range(260)]
        marks = r.milestone_keys(rows, self.D)
        self.assertIn("team|250", marks)
        self.assertNotIn("team|100", marks)                     # every 250, not 100
        self.assertIn("250", r.milestone_message({"team|250": marks["team|250"]}, self.D))
        rows += [row(f"S{i}", "12/1/2026", "Qualify") for i in range(600)]
        marks = r.milestone_keys(rows, self.D)
        self.assertNotIn("team|750", marks)                     # Eve: 750 is too much
        msg = r.milestone_message({"team|500": marks["team|500"]}, self.D)
        self.assertTrue("más" in msg or "never satisfied" in msg)

    def test_busy_post_plain_lines_one_muletilla_max_four(self):
        # Eve 12/4: the 13:01 post had a muletilla per topic (5) and ran 6 lines
        new = {"1": "Mariana", "2": "Rafaela"}
        new_m = {"q|camilo|10": ("q", "Camilo", 10), "q|gaby|10": ("q", "Gabriela Sa", 10)}
        new_b = {"z": ("zone", "mavi", "Mavi", 65), "c": ("close", "sara", "Sara", 65)}
        races_ = ["🏆 *Rafaela* got to 10 qualified first", "🏁 *Agustina* y *Lucía*: 1 away from 10 qualified today"]
        msg = r.plain_post(new, new_m, new_b, races_, self.D, "See? That's just the way we roll! 😎")
        lines = msg.splitlines()
        self.assertLessEqual(len(lines), r.MAX_LIVE_LINES)
        self.assertEqual(sum("way we roll" in l for l in lines), 1)
        self.assertIn("way we roll", lines[-1])
        self.assertNotIn("1 away", msg)                       # nudges go first when it's long
        for l in lines[:-1]:
            self.assertNotIn("¡", l)
        self.assertFalse(r.big_news(new_m, {"c": ("close", "sara", "Sara", 65)}))
        self.assertTrue(r.big_news(new_m, new_b))             # entering a bonus range
        self.assertTrue(r.big_news({"q|a|20": ("q", "Ana", 20)}, {}))
        self.assertTrue(r.big_news({"team|250": ("team", "", 250)}, {}))

    def test_live_window(self):
        # Eve 12/21: every post 1 h apart -> 8:50 9:50 13:20 14:20 15:20
        wed = dt.datetime(2027, 1, 13)            # outside the holiday season
        on = {(8, 50), (9, 50), (13, 20), (14, 20), (15, 20)}
        for h in range(7, 18):
            for m in (0, 15, 20, 30, 40, 45, 50):
                self.assertEqual(r.live_window(wed.replace(hour=h, minute=m)), (h, m) in on, (h, m))
        self.assertTrue(r.live_window(wed.replace(hour=13, minute=24)))   # late fire still counts
        self.assertFalse(r.live_window(dt.datetime(2027, 1, 16, 13, 20)))  # Saturday

    def test_live_skips_slot_near_holiday_post(self):
        D = dt.date(2026, 12, 22)
        hh, hm = r.holiday_slot(D)
        hol = hh * 60 + hm
        for h, m in r.LIVE_SLOTS:
            near = abs(h * 60 + m - hol) < 60
            self.assertEqual(r.live_window(dt.datetime(2026, 12, 22, h, m)), not near, (h, m))

    def test_messi_only_when_the_team_beats_every_earlier_day(self):
        rows = ([row(f"A{i}", "11/10/2026", "Qualify") for i in range(4)]
                + [row(f"Z{i}", "9/8/2026", "Qualify") for i in range(9)]   # > 6 weeks ago: ignored
                + [row("B", "12/1/2026", "Qualify") for _ in range(4)]
                + [row("C", "12/1/2026", "Disqualify")])
        self.assertIsNone(r.team_record(rows, self.D))            # 4 = ties 4: no
        rows.append(row("C", "12/1/2026", "Qualify"))
        today, prev, day = r.team_record(rows, self.D)
        self.assertEqual((today, prev, day), (5, 4, dt.date(2026, 11, 10)))
        text, blocks, photo = r.messi_message(today, prev, day, self.D)
        self.assertIn("5 qualified", text)
        self.assertIn("11/10", text)
        self.assertTrue(blocks or photo)

    def test_messi_image_alternates_and_the_photo_ships_in_the_repo(self):
        seen = set()
        for i in range(len(r.MESSI_GIFS)):
            _, blocks, photo = r.messi_message(5, 4, self.D, self.D + dt.timedelta(days=i))
            seen.add(photo or blocks[1]["image_url"])
        self.assertEqual(len(seen), len(r.MESSI_GIFS))
        for url, _ in r.MESSI_GIFS:
            if not url.startswith("http"):
                self.assertTrue(Path(url).exists(), url)

    def test_record_image_counter_walks_the_list(self):
        import tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp,                 mock.patch.object(r, "STATE", Path(tmp)),                 mock.patch.object(r, "MESSI_NEXT", Path(tmp) / "messi-next"):
            got = []
            for _ in range(len(r.MESSI_GIFS) + 1):
                i = r.next_image_index(); got.append(i); r.bump_image_index(i)
        self.assertEqual(got, list(range(len(r.MESSI_GIFS))) + [0])
        self.assertTrue(any("moria" in u for u, _ in r.MESSI_GIFS))
        for i, (u, _) in enumerate(r.MESSI_GIFS):
            text = r.messi_message(5, 4, self.D, self.D, idx=i)[0]
            if "ricardo-fort" in u:
                self.assertNotIn("🐐", text)
                self.assertIn("El jurado dice... ¡Excelente CHICOS!", text)
            elif "tricolor" in u:                      # Eve 12/4: no goat, no flag
                self.assertNotIn("🐐", text)
                self.assertIn("¡Esto se celebra bailando!", text)
            elif "susana-moria" in u:
                self.assertNotIn("🐐", text)
                self.assertIn("mi amoooooor", text)
            elif "moria" in u:
                self.assertNotIn("🐐", text)
                self.assertIn("mirá mamita", text)
            else:
                self.assertIn("🐐", text)

    def test_record_window(self):
        at = lambda h, m: r.record_window(dt.datetime(2026, 12, 2, h, m))
        self.assertTrue(at(9, 0))
        self.assertTrue(at(19, 30))
        self.assertFalse(at(20, 0))
        self.assertFalse(at(9, 15))

    def test_comeback_needs_slow_noon_and_extraordinary_close(self):
        D = dt.date(2026, 12, 2)                                    # Wednesday
        rows = ([row(f"P{i}", "11/25/2026", "Qualify") for i in range(10)]   # usual day = 10
                + [row(f"T{i}", "12/2/2026", "Qualify") for i in range(12)])  # today 12 = +20%
        noons = [8] * 8                                             # usual noon = 8
        at5 = dt.datetime(2026, 12, 2, 17, 0)
        self.assertEqual(r.comeback(rows, D, at5, {"12:00": 5}, noons), (5, 12))
        self.assertIsNone(r.comeback(rows, D, at5, {"12:00": 7}, noons))      # noon not slow
        self.assertIsNone(r.comeback(rows, D, at5, {"12:00": 5}, noons[:7]))  # too little history
        self.assertIsNone(r.comeback(rows[:-1], D, at5, {"12:00": 5}, noons)) # 11 = good, not extraordinary
        line = r.comeback_line(5, 11)
        self.assertIn("remontada", line)
        self.assertIn("*11*", line)

    def test_go_live_day_does_not_dump_milestones(self):
        import json, tempfile
        from pathlib import Path as P
        from unittest import mock
        rows = [row("Val", "12/3/2026", "Qualify")] * 12
        with tempfile.TemporaryDirectory() as tmp,                 mock.patch.object(r, "STATE", P(tmp)),                 mock.patch.object(r, "RAVIOLES_DONE", P(tmp) / "rv"),                 mock.patch.object(r, "PUCHERO_DONE", P(tmp) / "pu"),                 mock.patch("automations.shared.slack_metrics_post._client") as cl:
            (P(tmp) / "five-stars-2026-12-03.json").write_text("[]", encoding="utf-8")  # old-style file
            now = dt.datetime(2026, 12, 3, 13, 0)
            r.run_live("C", now, {"rows": rows})
            cl.return_value.chat_postMessage.assert_not_called()
            rows += [row("Val", "12/3/2026", "Qualify")] * 3                       # Val reaches 15
            r.run_live("C", now.replace(hour=13, minute=30), {"rows": rows})
            self.assertIn("15 qualified", cl.return_value.chat_postMessage.call_args.kwargs["text"])
            # one topic only -> no divider; 5 stars + milestones -> a divider between them
            blocks = cl.return_value.chat_postMessage.call_args.kwargs["blocks"]
            self.assertEqual([b["type"] for b in blocks], ["section", "divider"])
            five = dict(row("Val", "12/3/2026", "Qualify"), star="5 Star")
            rows += [five] + [row("Val", "12/3/2026", "Qualify")] * 4             # 5-star + Val reaches 20
            r.run_live("C", now.replace(hour=14), {"rows": rows})
            kw = cl.return_value.chat_postMessage.call_args.kwargs
            # Eve 12/4: 2 news -> ONE plain block, one muletilla; 20 qualified -> tagged
            self.assertEqual([b["type"] for b in kw["blocks"]], ["section", "divider"])
            self.assertTrue(kw["text"].startswith("<!channel>"))
            self.assertIn("20 qualified today", kw["text"])
            self.assertNotIn("5-star", kw["text"])          # Camila 12/10: no 5 stars live
            # the 5-star row was recorded as seen: turning it back on never dumps it
            seen = json.loads((P(tmp) / "five-stars-2026-12-03.json").read_text(encoding="utf-8"))
            self.assertTrue(set(r.five_star_keys(rows, now.date())) <= set(seen))

    def test_qual_lines_never_repeat_in_a_day_and_spread_over_the_week(self):
        import collections
        used = {}
        mon = dt.date(2026, 11, 30)
        for d in range(5):
            D = mon + dt.timedelta(days=d)
            got = [r.qual_line(w, n, D, i, used) for i, (w, n) in
                   enumerate((w, n) for n in (5, 10) for w in ("Ana", "Bea", "Cami", "Dora", "Eli", "Fede"))]
            lines = used["days"][D.isoformat()]
            self.assertEqual(len(lines), len(set(lines)))          # 12 posts, 12 different lines
        c = collections.Counter(used["counts"].values())
        self.assertLessEqual(max(used["counts"].values()) - min(used["counts"].values()), 1)
        self.assertEqual(len(used["counts"]), len(r.QUAL_LINES))  # every line used

    def test_slay_emoji(self):
        self.assertEqual(r.slay_emoji("Gonzalo"), "🤠")
        self.assertEqual(r.slay_emoji("Camilo"), "🤠")
        self.assertEqual(r.slay_emoji("Camila G"), "💅")

    def test_icebreakers_alternate_and_never_repeat_early(self):
        days = [dt.date(2026, 12, 7) + dt.timedelta(days=i) for i in range(60)]
        days = [d for d in days if d.weekday() < 5 and not r.is_xmas(d)] or []
        days = [dt.date(2027, 2, 1) + dt.timedelta(days=i) for i in range(42)]
        days = [d for d in days if d.weekday() < 5]
        posts = [r.icebreaker(d) for d in days]
        kinds = ["poll" if e else "photo" if "de la semana" in t else "q" for t, e in posts]
        self.assertTrue(all(a != b for a, b in zip(kinds, kinds[1:])))   # never twice in a row
        self.assertEqual([d.weekday() for d, k in zip(days, kinds) if k == "photo"],
                         [2] * (len(days) // 5))                            # Megan 12/3: photo once a week, Wednesdays
        for pool, seed in ((r.ICE_QUESTIONS, "ice-q"), (r.ICE_POLLS, "ice-p")):
            n = len(pool)
            for rnd in range(3):                                          # each round: every item once
                got = [r.wellness_line(None, pool, seed=seed, k=rnd * n + i) for i in range(n)]
                self.assertEqual(len({str(g) for g in got}), n)
        self.assertTrue(all(len(e) == 3 for _, e in posts if e))

    def test_polls_never_repeat_before_the_whole_list(self):           # Eve 12/10: band poll came back
        days = [dt.date(2026, 12, 10) + dt.timedelta(days=i) for i in range(400)]
        polls = [r.icebreaker(d)[0].split("\n")[0] for d in days if d.weekday() < 5
                 and (d.month, d.day) not in r.DAYS_OFF and r.icebreaker(d)[1]
                 and (d.month, d.day) not in r.ICE_DATED_POLLS]
        n = len(r.ICE_POLLS)
        self.assertEqual(len(set(polls[:n])), n)
        self.assertNotIn("banda", r.icebreaker(dt.date(2026, 12, 10))[0])
        self.assertIn("Navidad", r.icebreaker(dt.date(2026, 12, 21))[0])
        self.assertTrue(all("Navidad" not in p for p in polls))

    def test_three_recruiters_not_mejor_que_2_son_3_when_not_due(self):
        with mock.patch.object(r, "third_due", return_value=False):   # Eve 12/7: not every time
            msg = r.live_message({"1": "Ana", "2": "Bea", "3": "Cami"}, self.D, ravioles=r.RAVIOLES)
        self.assertNotIn("Mejor que 2 son 3", msg)
        self.assertNotIn("¡Qué increíble!", r.PUCHERO)                 # one phrase, not two glued

    @mock.patch.object(r, "third_due", return_value=True)
    def test_three_recruiters_in_one_post_close_with_mejor_que_2_son_3(self, _):
        msg = r.live_message({"1": "Ana", "2": "Bea", "3": "Cami", "4": "Cami"}, self.D,
                             ravioles=r.RAVIOLES).splitlines()
        self.assertEqual(sum("Mejor que 2 son 3" in l for l in msg), 1)
        self.assertIn("Mejor que 2 son 3", msg[-1])
        self.assertNotIn("ravioles", " ".join(msg))
        two = r.live_message({"1": "Ana", "2": "Bea"}, self.D, ravioles=r.RAVIOLES)
        self.assertNotIn("Mejor que 2 son 3", two)

    def test_third_five_star_gets_the_line(self):
        self.assertIn("Mejor que 2 son 3", r.live_message({"k": "Ana"}, self.D, third={"Ana"}))
        self.assertNotIn("Mejor que 2 son 3", r.live_message({"k": "Ana"}, self.D))

    def test_no_three_qualified_milestone_and_no_dump_the_day_it_starts(self):
        # Eve 12/4: the 3-qualified step is gone
        self.assertEqual(r.milestone_keys([row("Ana", "12/1/2026", "Qualify")] * 4, self.D), {})
        import tempfile, json
        from pathlib import Path as P
        from unittest import mock
        rows = [row("Val", "12/3/2026", "Qualify")] * 4
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(r, "STATE", P(tmp)),                 mock.patch("automations.shared.slack_metrics_post._client") as cl:
            (P(tmp) / "five-stars-2026-12-03.json").write_text(json.dumps(["_milestones"]), encoding="utf-8")
            r.run_live("C", dt.datetime(2026, 12, 3, 15, 0), {"rows": rows})
            cl.return_value.chat_postMessage.assert_not_called()      # Val's 3 was already reached

    def test_three_qualified_posts_nothing(self):
        import tempfile, json
        from pathlib import Path as P
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(r, "STATE", P(tmp)),                 mock.patch.object(r, "THIRD_DONE", P(tmp) / "third-last"),                 mock.patch("automations.shared.slack_metrics_post._client") as cl:
            def day(D, who):
                ds = f"{D.month}/{D.day}/{D.year}"
                (P(tmp) / f"five-stars-{D.isoformat()}.json").write_text(
                    json.dumps(["_milestones", "_milestones3"]), encoding="utf-8")
                rows = [row(w, ds, "Qualify") for w in who for _ in range(3)]
                cl.reset_mock()
                r.run_live("C", dt.datetime(D.year, D.month, D.day, 10, 0), {"rows": rows})
                return [c.kwargs["text"] for c in cl.return_value.chat_postMessage.call_args_list]
            # Eve 12/4: 3 qualified is no milestone any more -- nothing posts
            self.assertEqual(day(dt.date(2026, 12, 7), ["Ana", "Bea"]), [])



class MixedQuoteTest(unittest.TestCase):
    def test_argentine_every_few_passes(self):
        from automations.recruiter_shoutouts import run as r
        day = [r.mixed_quote(s) for s in range(30)]          # ~a day of 20-min passes
        regions = [r.region_of(next(k for k, q in r.EXTRA_QUOTES if q == x)) for x in day]
        self.assertEqual(regions.count("ar"), 10)
        self.assertLessEqual(regions.count("ca"), 5)
        for i in range(len(regions) - 2):                    # never 3 passes without AR... at most 2 gaps
            self.assertIn("ar", regions[i:i + 3] + regions[i + 3:i + 4])
        self.assertEqual(len(set(day)), len(day))           # no repeats in a day

    def test_every_quote_has_a_known_key(self):
        from automations.recruiter_shoutouts import run as r
        keys = {k for k, _ in r.EXTRA_QUOTES}
        for s in (r.AR_KEYS, r.CO_KEYS, r.CA_KEYS):
            self.assertLessEqual(s, keys)

if __name__ == "__main__":
    unittest.main()


class MorningVariantsTest(unittest.TestCase):
    def test_every_morning_is_caught_by_already_posted(self):
        import datetime as _dt
        import re as _re
        from automations.recruiter_shoutouts import run as r
        pat = _re.compile(r.MARK["morning"], _re.I)
        for line in r.MORNING_ALL_IN_ONE + r.FRIDAY_MORNING:
            self.assertTrue(pat.search(line), line)
        for i in range(30):
            d = _dt.date(2026, 12, 1) + _dt.timedelta(days=i)
            if d.weekday() < 5:
                self.assertTrue(pat.search(r.morning_message(d)), d)
        self.assertIn(r.morning_message(_dt.date(2026, 12, 4)), r.FRIDAY_MORNING)


class PhotoOfTheWeekTest(unittest.TestCase):
    def test_holiday_wednesdays_get_the_festive_photo_arbolito_first(self):
        import datetime as _dt
        from automations.recruiter_shoutouts import run as r
        weds = [_dt.date(2026, 12, 9), _dt.date(2026, 12, 16), _dt.date(2026, 12, 23), _dt.date(2026, 12, 30)]
        got = [r.photo_of_the_week(d) for d in weds]
        self.assertTrue(got[0][1].startswith("Is the arbolito up yet?"))
        self.assertEqual(got[:3], r.XMAS_PHOTOS[:3])
        self.assertEqual(got[3], r.NY_PHOTOS[0])
        after = [r.photo_of_the_week(_dt.date(2027, 1, 6) + _dt.timedelta(weeks=i)) for i in range(len(r.ICE_PHOTOS))]
        self.assertEqual(after, r.ICE_PHOTOS)              # pets, coffee, lunch, plants first, every one before a repeat
        asks = [r.icebreaker(_dt.date(2027, 1, 6) + _dt.timedelta(weeks=i))[0] for i in range(len(r.ICE_PHOTOS))]
        self.assertTrue(any("*Pregunta de la semana:* Any weekend plans?" in a for a in asks))
        self.assertTrue(any("Favorite song right now? Lucy needs to add it to her playlist" in a for a in asks))
        self.assertTrue(any("Favorite book?" in a for a in asks))
        self.assertFalse([l for l in r.HOLIDAY_XMAS + r.HOLIDAY_NY if "show us" in l.lower()])   # once a week only


class HolidayPostTest(unittest.TestCase):
    """Megan 12/3: one little Lucy post a workday, 12/4 - 1/2, afternoon, no @channel."""

    def test_schedule_window_and_slot(self):
        import datetime as _dt
        from automations.recruiter_shoutouts import run as r
        d = _dt.date(2026, 12, 9)
        h, m = r.holiday_slot(d)
        self.assertTrue((13, 30) <= (h, m) <= (16, 30))
        at = _dt.datetime(2026, 12, 9, h, m)
        self.assertEqual(r.scheduled_mode(at), "holiday")
        self.assertIsNone(r.scheduled_mode(at - _dt.timedelta(minutes=15)) if (h, m) > (13, 30) else None)
        self.assertEqual(r.scheduled_mode(_dt.datetime(2026, 12, 9, 17, 0)), "evening")
        self.assertIsNone(r.scheduled_mode(_dt.datetime(2026, 12, 3, 16, 45)))      # before the season
        self.assertIsNone(r.scheduled_mode(_dt.datetime(2027, 1, 4, 16, 45)))       # after it
        self.assertGreater(len({r.holiday_slot(d + _dt.timedelta(days=i)) for i in range(10)}), 3)   # varies by day

    def test_no_repeats_all_season_only_old_carols_no_channel_tag(self):
        import datetime as _dt
        import re as _re
        from automations.recruiter_shoutouts import run as r
        days = [r.HOLIDAY_FROM + _dt.timedelta(days=i) for i in range((r.HOLIDAY_TO - r.HOLIDAY_FROM).days + 1)]
        days = [d for d in days if d.weekday() < 5 and (d.month, d.day) not in r.DAYS_OFF]
        xmas = [r.holiday_line(d) for d in days if d <= _dt.date(2026, 12, 24)]
        ny = [r.holiday_line(d) for d in days if d >= _dt.date(2026, 12, 26)]
        self.assertEqual(len(xmas), len(set(xmas)))
        self.assertEqual(len(ny), len(set(ny)))
        self.assertTrue(all(l in r.HOLIDAY_XMAS for l in xmas))
        self.assertFalse([l for l in ny if "{" in l])                                      # year filled in
        self.assertIn("2027", " ".join(l.format(year=r.HOLIDAY_TO.year) for l in r.HOLIDAY_NY))
        pat = _re.compile(r.MARK["holiday"], _re.I)
        for line in r.HOLIDAY_XMAS + [l.format(year=2027) for l in r.HOLIDAY_NY]:
            self.assertNotIn("<!channel>", line)
            for modern in ("feliz navidad", "rudolph", "all i want", "santa claus is coming", "last christmas"):
                self.assertNotIn(modern, line.lower())   # only public-domain carols get sung
            slack = _re.sub(r"[^\w\s¡¿?!.,:;'\"°()…-]", ":emoji:", line)   # Slack gives emoji back as :codes:
            self.assertTrue(pat.search(slack), line)


class ChristmasTest(unittest.TestCase):
    def test_christmas_lines_only_dec_8_to_25_and_keep_the_rules(self):
        import datetime as _dt
        import re as _re
        from automations.recruiter_shoutouts import run as r
        self.assertFalse(r.is_xmas(_dt.date(2026, 12, 6)))
        self.assertTrue(r.is_xmas(_dt.date(2026, 12, 7)))
        self.assertTrue(r.is_xmas(_dt.date(2026, 12, 25)))
        self.assertFalse(r.is_xmas(_dt.date(2026, 12, 26)))
        days = [_dt.date(2026, 12, 7) + _dt.timedelta(days=i) for i in range(18)]
        got = {r.pick(r.CLOSERS, d) for d in days}
        self.assertTrue(got & set(r.XMAS_CLOSERS) and got & set(r.CLOSERS))   # mixed
        self.assertEqual(r.morning_message(_dt.date(2026, 12, 28)), r.AFTER_XMAS_MORNING[0])
        self.assertEqual(r.morning_message(_dt.date(2026, 12, 29)), r.AFTER_XMAS_MORNING[1])
        self.assertIsNone(r.after_xmas_index(_dt.date(2026, 12, 30)))
        self.assertIn(r.pick(r.CLOSERS, _dt.date(2027, 1, 5)), r.CLOSERS)
        self.assertIn((12, 25), r.DAYS_OFF)
        self.assertIn("holiday weekend", r.morning_message(_dt.date(2026, 12, 24)))
        self.assertIn("long weekend", r.morning_message(_dt.date(2026, 12, 31)))
        mk = _re.compile(r.MARK["morning"], _re.I)
        for line in r.HOLIDAY_EVE.values():
            self.assertTrue(mk.search(line), line)
        for fri in (_dt.date(2026, 12, 11), _dt.date(2026, 12, 18)):
            self.assertIn(r.morning_message(fri), r.XMAS_FRIDAY + r.FRIDAY_MORNING)
        self.assertIn(r.pick(r.SHEET_REMINDERS, _dt.date(2026, 12, 10)), r.XMAS_SHEET + r.SHEET_REMINDERS)
        rec = _re.compile(r.MARK["recording"], _re.I)
        for line in r.XMAS_RECORDING:
            self.assertTrue(rec.search(line), line)
        for d in (26, 31):
            self.assertTrue(r.is_newyear(_dt.date(2026, 12, d)))
        self.assertTrue(r.is_newyear(_dt.date(2027, 1, 1)))
        self.assertFalse(r.is_newyear(_dt.date(2027, 1, 4)))
        self.assertIn(r.pick(r.CLOSERS, _dt.date(2026, 12, 30)), r.NY_CLOSERS + r.CLOSERS)
        # greeting: midnight Argentina = 9 PM CT on 12/31; Jan 1 itself is off
        self.assertTrue(r.new_year_window(_dt.datetime(2027, 1, 1, 0, 0)))
        self.assertFalse(r.new_year_window(_dt.datetime(2026, 12, 31, 23, 45)))
        self.assertFalse(r.new_year_window(_dt.datetime(2027, 1, 1, 9, 0)))
        self.assertIn((1, 1), r.DAYS_OFF)
        self.assertEqual(r.greeting_for(_dt.datetime(2026, 12, 25, 0, 15))[0], "xmas")
        self.assertIsNone(r.greeting_for(_dt.datetime(2026, 12, 24, 23, 45)))
        self.assertIsNone(r.greeting_for(_dt.datetime(2026, 12, 25, 10, 0)))
        self.assertTrue(_re.search(r.MARK["xmas"], r.XMAS_GREETING))
        self.assertTrue(_re.search(r.MARK["newyear"], r.NEW_YEAR_GREETING))
        self.assertIn(r.pick(r.CLOSERS, _dt.date(2027, 1, 4)),
                      r.CLOSERS + r.SEASONS["new_year_week"]["closers"])
        self.assertNotIn(r.pick(r.CLOSERS, _dt.date(2027, 1, 4)), r.NY_CLOSERS)
        self.assertIn("{year}", r.NEW_YEAR_GREETING)
        self.assertIn("10X PBNS", r.NEW_YEAR_GREETING)        # Megan 12/30, verbatim
        mark = _re.compile(r.MARK["morning"], _re.I)
        for line in r.NY_RECORDING + r.NY_ALL_IN_ONE + r.NY_FRIDAY + r.XMAS_ALL_IN_ONE + r.XMAS_FRIDAY + r.XMAS_WEEKEND_FRIDAY:
            self.assertTrue(mark.search(line), line)
        for line in r.NY_RECORDING:
            self.assertTrue(rec.search(line), line)
        for line in r.NY_LIVE:
            self.assertTrue("a 5-star candidate" in line and "{who}" in line, line)
        for line in r.NY_QUAL:
            self.assertTrue("{who}" in line and "{n}" in line, line)
        for line in r.XMAS_LIVE:
            self.assertIn("a 5-star candidate", line)
            self.assertIn("{who}", line)
        for line in r.XMAS_QUAL:
            self.assertTrue("{who}" in line and "{n}" in line, line)


class SeasonsTest(unittest.TestCase):
    """Megan 2026-12-30: the recruiters get the sales rooms' seasons, adapted."""

    def test_the_dates_are_the_sales_rooms_dates(self):
        import datetime as _dt
        want = {(2026, 12, 31): None, (2027, 1, 1): None, (2027, 1, 4): "new_year_week",
                (2027, 1, 7): "new_year_week", (2027, 1, 8): "january", (2027, 1, 29): "january",
                (2027, 2, 1): "valentines", (2027, 2, 12): "valentines", (2027, 2, 15): None,
                (2027, 3, 1): "st_patricks", (2027, 3, 17): "st_patricks", (2027, 3, 18): None,
                (2027, 3, 24): None, (2027, 3, 25): "easter", (2027, 3, 26): "easter",
                (2027, 3, 29): None, (2027, 4, 1): "april_fools", (2027, 4, 2): None,
                (2027, 5, 5): "cinco_de_mayo", (2027, 5, 6): None, (2027, 7, 1): None}
        for ymd, name in want.items():
            self.assertEqual(r.season_name(_dt.date(*ymd)), name, ymd)

    def test_every_line_keeps_the_rules_the_posting_code_needs(self):
        import re as _re
        morning = _re.compile(r.MARK["morning"], _re.I)
        rec = _re.compile(r.MARK["recording"], _re.I)
        for name, pools in r.SEASONS.items():
            self.assertFalse(set(pools) - set(r.SEASON_KEYS.values()), name)
            for line in pools.get("recording", []):
                self.assertTrue(rec.search(line), line)
            for line in pools.get("all_in_one", []) + pools.get("friday", []):
                self.assertTrue(morning.search(line), line)
            for line in pools.get("live", []):
                self.assertTrue("a 5-star candidate" in line and "{who}" in line, line)
            for line in pools.get("qual", []):
                self.assertTrue("{who}" in line and "{n}" in line, line)
            for kind, lines in pools.items():
                for line in lines:
                    low = line.lower()
                    for no in ("champagne", "brind", "salud", "🥂", "🍾", "🍺", "beer", "door", "sale", "knock"):
                        self.assertNotIn(no, low, line)        # no drinks; they don't sell
                    if kind not in ("live", "qual"):
                        self.assertNotIn("{", line, line)

    def test_megans_cut_stays_cut(self):
        every = [l for pools in r.SEASONS.values() for lines in pools.values() for l in lines]
        self.assertEqual(len(every), 69)                # the 69 she kept on 12/30
        self.assertFalse([l for l in every if "same cracks" in l.lower()])

    def test_nothing_megan_has_not_read_posts(self):
        import datetime as _dt
        from unittest import mock
        with mock.patch.object(r, "SEASONS_APPROVED", False):
            for ymd in ((2027, 1, 4), (2027, 2, 3), (2027, 3, 17), (2027, 5, 5)):
                self.assertEqual(r.season_pool(r.MORNING, _dt.date(*ymd)), r.MORNING)

    def test_they_mix_in_and_stop_when_the_season_does(self):
        import datetime as _dt
        from unittest import mock
        on = mock.patch.object(r, "SEASONS_APPROVED", True)
        on.start(); self.addCleanup(on.stop)
        feb = r.season_pool(r.MORNING, _dt.date(2027, 2, 3))
        self.assertEqual(feb, r.MORNING + r.SEASONS["valentines"]["morning"])
        self.assertEqual(r.season_pool(r.MORNING, _dt.date(2027, 2, 16)), r.MORNING)
        self.assertEqual(r.season_pool(r.LIVE_LINES, _dt.date(2027, 5, 5)),
                         r.LIVE_LINES + r.SEASONS["cinco_de_mayo"]["live"])
        # Christmas and New Year's week keep their own, untouched
        self.assertEqual(r.season_pool(r.MORNING, _dt.date(2026, 12, 30)), r.MORNING + r.NY_MORNING)
        # a pool with no seasonal twin is left alone
        self.assertEqual(r.season_pool(r.WELLNESS_LINES, _dt.date(2027, 2, 3)), r.WELLNESS_LINES)


class QuoteWeeklyTest(unittest.TestCase):
    def test_each_quote_once_a_week(self):
        import datetime as _dt
        import tempfile
        from pathlib import Path
        from unittest import mock
        from automations.recruiter_shoutouts import run as r
        with tempfile.TemporaryDirectory() as t:
            rav, puc = Path(t) / "r", Path(t) / "p"
            with mock.patch.object(r, "RAVIOLES_DONE", rav), mock.patch.object(r, "PUCHERO_DONE", puc):
                D = _dt.date(2026, 12, 3)
                self.assertEqual(r.next_quote(D)[1], r.RAVIOLES)
                rav.write_text(r._week_key(D), encoding="utf-8")
                self.assertEqual(r.next_quote(D)[1], r.PUCHERO)
                puc.write_text(r._week_key(D), encoding="utf-8")
                self.assertIsNone(r.next_quote(D))
                self.assertEqual(r.next_quote(D + _dt.timedelta(days=7))[1], r.RAVIOLES)


class HondurasTest(unittest.TestCase):
    """Eve 12/7: one HN/SV line for sure on a forced day; "¡Eso, catracha!"
    only for Carmen / Estefanny, max once a week, a coin flip per post."""

    def test_forced_day_once(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t, mock.patch.object(r, "STATE", Path(t)):
            D = dt.date(2026, 12, 7)
            q = r.hn_sv_quote(D)
            self.assertIn(q, [x for k, x in r.EXTRA_QUOTES if k in r.HN_SV_KEYS])
            self.assertIsNone(r.hn_sv_quote(D + dt.timedelta(days=1)))
            (Path(t) / r.HN_SV_DONE).write_text(D.isoformat(), encoding="utf-8")
            self.assertIsNone(r.hn_sv_quote(D))

    def test_catracha_only_them_weekly_and_not_always(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t, mock.patch.object(r, "STATE", Path(t)):
            D = dt.date(2026, 12, 7)
            line = "⭐ *Carmen* just found a 5-star candidate 🙌"
            self.assertEqual(r.catracha_line(line, D, 0.1),
                             "⭐ *Carmen* just found a 5-star candidate! ¡Eso, catracha! 🙌")
            self.assertIsNone(r.catracha_line(line, D, 0.9))                 # coin flip
            self.assertIsNone(r.catracha_line("⭐ *Perla* x 🙌", D, 0.1))   # not them
            self.assertIn("catrachas", r.catracha_line("⭐ *Carmen* y *Estefanny* sumaron!", D, 0.1))
            # Eve 12/8: one phrase per message -- catracha REPLACES the line's own
            self.assertEqual(r.catracha_line("🤝 ¡Eso, alera! *Carmen* just found a 5-star candidate ⭐", D, 0.1),
                             "🤝 ¡Eso, catracha! *Carmen* just found a 5-star candidate ⭐")
            self.assertIsNone(r.catracha_line(line, D, 0.1, post=line + "\n🙌 ¡Se pasaron!"))
            (Path(t) / r.CATRACHA_DONE).write_text(r._week_key(D), encoding="utf-8")
            self.assertIsNone(r.catracha_line(line, D, 0.1))                 # once a week
            self.assertIsNotNone(r.catracha_line(line, D + dt.timedelta(days=7), 0.1))

    def test_closer_one_emoji_at_the_end(self):
        self.assertEqual(r.add_closer("*Perla* is at 10 qualified today", "😎 ¡Qué chivo! Va pues, sigan así"),
                         "*Perla* is at 10 qualified today! ¡Qué chivo! Va pues, sigan así 😎")
        self.assertEqual(r.add_closer("⭐ *Perla* found one 🙌", "💃 ¡Que suene la punta!"),
                         "⭐ *Perla* found one! ¡Que suene la punta! 🙌")

    def test_wellness_picks_longest_unused_from_channel(self):
        """Eve 12/11: no break line comes back until every other one went out,
        even after lines get added (reads the channel, not the date)."""
        n = len(r.WELLNESS_LINES)
        history, got = [], []
        D = dt.date(2026, 12, 14)
        for i in range(3 * n):
            line = r.pick_wellness(D + dt.timedelta(days=i), history)
            got.append(line)
            history.insert(0, r._wellness_words(f"<!channel> :droplet: {line}"))
        for k in range(0, 3 * n, n):
            self.assertEqual(sorted(got[k:k + n]), sorted(r.WELLNESS_LINES))
        for a_, b_ in zip(got, got[1:]):
            self.assertNotEqual(a_, b_)
        # a line posted yesterday (Slack shortcodes, tag) is recognized and skipped
        y = [r._wellness_words("<!channel> :no_mobile_phones: Zoom fatigue is real: take a break, "
                               "cámara off 5 minutos, estiren y tomen agua :droplet:")]
        for i in range(30):
            self.assertNotIn("Zoom fatigue", r.pick_wellness(D + dt.timedelta(days=i), y))
        # unreadable channel -> date rotation still works
        self.assertIn(r.pick_wellness(D, None), r.WELLNESS_LINES)
