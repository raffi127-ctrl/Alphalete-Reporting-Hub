import datetime as dt
import unittest

from automations.rc_contact_sync import checkin as K

H = ["Rep", "Line", "Line Status", "Customer", "Wireless Order #", "DSI #",
     "Activation Date", "Being worked on"]
TODAY = dt.date(2026, 11, 21)


def row(cust, status, act, wo="W1", rep="Rep One", line="1", bwo=""):
    return [rep, line, status, cust, wo, "D" + wo, act, bwo]


class PickTargets(unittest.TestCase):
    def pick(self, rows, state=None):
        return {t["customer"]: t for t in K.pick_targets(H, rows, state or {}, today=TODAY)}

    def test_window_is_14_to_30_days(self):
        got = self.pick([row("Pat Example", "Active", "11/07/2026", "W1"),     # 14 days
                         row("Sam Sample", "Active", "10/22/2026", "W2"),      # 30 days
                         row("Too New", "Active", "11/08/2026", "W3"),         # 13 days
                         row("Too Old", "Active", "10/21/2026", "W4")])        # 31 days
        self.assertEqual(set(got), {"Pat Example", "Sam Sample"})

    def test_first_activation_counts_across_orders(self):
        got = self.pick([row("Pat Example", "Active", "10/01/2026", "W1"),
                         row("Pat Example", "Active", "11/05/2026", "W2")])
        self.assertEqual(got, {})

    def test_needs_an_active_line_and_not_not_saveable(self):
        got = self.pick([row("Gone Example", "Disconnected", "11/01/2026"),
                         row("Lost Example", "Active", "11/01/2026", bwo="Not saveable"),
                         row("Ok Example", "Active", "11/01/2026", line="1"),
                         row("Ok Example", "Disconnected", "11/01/2026", line="2")])
        self.assertEqual(set(got), {"Ok Example"})

    def test_sent_once(self):
        got = self.pick([row("Pat Example", "Active", "11/01/2026")], {"pat example": {}})
        self.assertEqual(got, {})


class RecentKind(unittest.TestCase):
    def test_window_is_0_to_13_days(self):
        rows = [row("Pat Example", "Active", "11/21/2026", "W1"),     # today
                row("Sam Sample", "Active", "11/08/2026", "W2"),      # 13 days
                row("Two Weeks", "Active", "11/07/2026", "W3")]       # 14 -> checkin
        got = {t["customer"] for t in K.pick_targets(H, rows, {}, today=TODAY, kind="recent")}
        self.assertEqual(got, {"Pat Example", "Sam Sample"})

    def test_text(self):
        self.assertEqual(K.text_for("pat example", "recent"),
                         "Hey Pat, this is Taylor with AT&T. I saw you recently activated your AT&T lines. "
                         "If you need anything let me know \U0001F642")
        self.assertTrue(K.text_for("Maria Example", "recent").startswith("Hola Maria, soy Taylor de AT&T. Vi que"))


class Texts(unittest.TestCase):
    def test_english_and_spanish(self):
        self.assertEqual(K.text_for("PAT EXAMPLE"),
                         "Hey Pat, this is Taylor with AT&T. Just checking in if everything "
                         "is okay or if you need anything?")
        self.assertTrue(K.text_for("Jose Example").startswith("Hola Jose, soy Taylor de AT&T."))


class MainNumber(unittest.TestCase):
    def test_feed_then_exact_book_name_never_a_line_contact(self):
        t = {"customer": "Pat Example", "orders": [("W9", "D9")]}
        feed = [{"wireless_order": "W9", "order_id": "D9", "phone": "214-555-0101"}]
        self.assertEqual(K.main_number(t, feed, []), "2145550101")
        book = [{"firstName": "Pat Example - Line 2", "mobilePhone": "+12145550199"},
                {"firstName": "Pat", "lastName": "Example", "mobilePhone": "+12145550144"}]
        self.assertEqual(K.main_number(t, [], book), "2145550144")
        self.assertEqual(K.main_number(t, [], book[:1]), "")

class TaylorIntro(unittest.TestCase):
    """Carlos 2026-11-27: every automatic text says 'this is Taylor with AT&T'."""

    def test_every_template_says_it(self):
        from automations.rc_contact_sync import delivered as D, wrapup as W
        texts = {"delivered": D.TEXT, "wrapup": W.TEMPLATE}
        texts.update({"%s.en" % k: v["en"] for k, v in K.KINDS.items()})
        for name, t in texts.items():
            self.assertIn(K.INTRO_EN.lower(), t.lower(), name)
        es = {"delivered": D.TEXT_ES, "wrapup": W.TEMPLATE_ES}
        es.update({"%s.es" % k: v["es"] for k, v in K.KINDS.items()})
        for name, t in es.items():
            self.assertIn(K.INTRO_ES.lower(), t.lower(), name)

    def test_inbox_still_recognises_the_templates(self):
        from automations.rc_contact_sync import delivered as D, inbox
        for t in (D.TEXT, D.TEXT_ES, K.text_for("Pat Example", "help_activate"),
                  K.text_for("Pat Example", "active7")):
            self.assertNotEqual(inbox.template_of(t), "typed by a person (not a template)", t)

class InConversation(unittest.TestCase):
    """Carlos 11/27: no canned check-in to someone already talking with Taylor."""
    T = dt.date(2026, 11, 27)

    def _in(self, num, day):
        return {"direction": "Inbound", "from": {"phoneNumber": num},
                "creationTime": "%sT15:00:00Z" % day}

    def test_recent_text_skips(self):
        self.assertIn("still open", K.in_conversation(["2145550101"], [self._in("+12145550101", "2026-11-24")], self.T))

    def test_many_texts_skip(self):
        msgs = [self._in("+12145550101", "2026-11-0%d" % d) for d in range(1, 6)]
        self.assertIn("already in a conversation", K.in_conversation(["2145550101"], msgs, self.T))

    def test_a_line_number_counts_too(self):
        self.assertTrue(K.in_conversation(["2145550101", "2145550102"],
                                          [self._in("+12145550102", "2026-11-25")], self.T))

    def test_quiet_customer_is_texted(self):
        msgs = [self._in("+12145550101", "2026-11-10"),
                {"direction": "Outbound", "to": [{"phoneNumber": "+12145550101"}],
                 "creationTime": "2026-11-26T15:00:00Z"},
                self._in("+12145559999", "2026-11-26")]
        self.assertEqual(K.in_conversation(["2145550101"], msgs, self.T), "")


if __name__ == "__main__":
    unittest.main()


class RepliesReport(unittest.TestCase):
    ME = {"phoneNumber": "+19453372199"}

    def msg(self, d, t, frm, to, body):
        return {"direction": d, "creationTime": "2026-11-21T%s:00Z" % t,
                "from": {"phoneNumber": frm}, "to": [{"phoneNumber": x} for x in to], "subject": body}

    def report(self, msgs, calls=()):
        from automations.rc_contact_sync import inbox as I
        names = {"2145550101": "Pat Example", "2145550102": "Pat Example - Line 2",
                 "2145550201": "Sam Sample"}
        return I.replies_report(msgs, list(calls), names, "2026-11-21 12:05", "2026-11-21 13:00")

    def call(self, hhmm, num, inbound=False):
        import datetime as dt
        h, m = map(int, hhmm.split(":"))
        return {"when": dt.datetime(2026, 11, 21, h, m), "inbound": inbound,
                "from": "9453372199", "to": num, "result": "Call connected", "seconds": 151}

    def test_a_call_after_the_text_counts_as_answered(self):
        T = "+19453372199"
        out = self.report([self.msg("Inbound", "19:10", "+12145550102", [T], "my bill is wrong")],
                          [self.call(self.local_hhmm("19:20"), "2145550101")])
        self.assertEqual(len(out), 1)
        self.assertIn("Pat Example", out[0])
        self.assertIn("ANSWERED: we made a call", out[0])

    def test_text_back_and_waiting(self):
        T = "+19453372199"
        out = self.report([
            self.msg("Inbound", "17:00", "+12145550201", [T], "too early"),           # 11:00 CST
            self.msg("Inbound", "19:10", "+12145550101", [T], "thanks"),
            self.msg("Outbound", "19:15", T, ["+12145550101"], "you're welcome"),
            self.msg("Inbound", "19:30", "+12145550201", [T], "need help"),
        ])
        self.assertEqual(len(out), 2)
        self.assertIn("texted back", out[0])
        self.assertIn("Sam Sample", out[1])
        self.assertIn("WAITING ON US", out[1])
        self.assertIn('"need help"', out[1])
        self.assertNotIn("too early", out[1])

    @staticmethod
    def local_hhmm(utc_hhmm):
        import datetime as dt
        h, m = map(int, utc_hhmm.split(":"))
        return dt.datetime(2026, 11, 21, h, m, tzinfo=dt.timezone.utc).astimezone().strftime("%H:%M")




H2 = ["Rep", "Line", "Line Status", "Customer", "Wireless Order #", "DSI #", "Activation Date",
      "Delivered", "Shipping Status", "Taylor's Notes", "Notes", "Being worked on"]
T27 = dt.date(2026, 11, 27)


def row2(cust, status, act="", deliv="", ship="", taylor="", notes="", bwo="", wo="W1", line="1"):
    return ["Rep One", line, status, cust, wo, "D" + wo, act, deliv, ship, taylor, notes, bwo]


class Nov27Kinds(unittest.TestCase):
    def pick(self, rows, kind, held=False):
        return {t["customer"]: t for t in K.pick_targets(H2, rows, {}, today=T27, kind=kind,
                                                          with_held=held)}

    def test_help_activate_delivered_over_7_days_nothing_active(self):
        got = self.pick([row2("Pat Example", "Delivered", deliv="11/19/2026"),     # 8 days
                         row2("Too Soon", "Delivered", deliv="11/20/2026", wo="W2"),  # 7 days
                         row2("Tracked Example", "Shipped", ship="Delivered Nov 18 (as of 11/26)", wo="W3"),
                         row2("Has Active", "Delivered", deliv="11/01/2026", wo="W4"),
                         row2("Has Active", "Active", act="11/02/2026", wo="W4", line="2"),
                         row2("All Gone", "Disconnected", deliv="11/01/2026", wo="W5"),
                         row2("Not Shipped", "Pending", wo="W6")], "help_activate")
        self.assertEqual(set(got), {"Pat Example", "Tracked Example"})
        self.assertEqual(got["Tracked Example"]["days"], 9)

    def test_active_7_and_21(self):
        rows = [row2("Week Example", "Active", act="11/20/2026"),              # 7
                row2("Six Days", "Active", act="11/21/2026", wo="W2"),         # 6
                row2("Three Weeks", "Active", act="11/06/2026", wo="W3"),      # 21
                row2("Twenty Days", "Active", act="11/07/2026", wo="W4")]      # 20
        self.assertEqual(set(self.pick(rows, "active7")), {"Week Example", "Twenty Days"})
        self.assertEqual(set(self.pick(rows, "active21")), {"Three Weeks"})

    def test_do_not_text_note_holds_the_customer(self):
        rows = [row2("Pat Example", "Active", act="11/20/2026", notes="DO NOT TEXT -- wants to cancel"),
                row2("Sam Sample", "Active", act="11/20/2026", wo="W2", taylor="don't text him, angry"),
                row2("Ok Example", "Active", act="11/20/2026", wo="W3", notes="called 11/21"),
                row2("Waiting Example", "Active", act="11/20/2026", wo="W4",
                     notes="HOLD TEXTS -- unanswered question")]
        self.assertEqual(set(self.pick(rows, "active7")), {"Ok Example"})
        held = self.pick(rows, "active7", held=True)
        self.assertIn("do not text", held["Pat Example"]["held"])

    def test_texts(self):
        self.assertEqual(K.text_for("Pat Example", "help_activate"),
                         "Hey there, this is Taylor with AT&T. Do you need any help activating?")
        self.assertTrue(K.text_for("Pat Example", "active21").startswith("Hey there, this is Taylor with AT&T, just checking in."))


class LanguageNote(unittest.TestCase):
    def test_note_beats_the_name_guess(self):
        self.assertEqual(K.lang_from_notes(["x | TEXTS IN ENGLISH -- asked twice"]), "en")
        self.assertEqual(K.text_for("Pat Gonzalez", "help_activate", "en"),
                         "Hey there, this is Taylor with AT&T. Do you need any help activating?")
        self.assertEqual(K.lang_from_notes(["called 11/21"]), "")


class Active1Kind(unittest.TestCase):
    """Carlos 2026-12-21: the day-after-activation check-in (rc_activated_text)."""
    T = dt.date(2026, 12, 22)

    def pick(self, rows, held=False):
        return {t["customer"]: t for t in K.pick_targets(H, rows, {}, today=self.T, kind="active1",
                                                         with_held=held)}

    def test_window_is_day_1_to_3(self):
        got = self.pick([row("Today Example", "Active", "12/22/2026", "W1"),   # day 0: not yet
                         row("Pat Example", "Active", "12/21/2026", "W2"),     # day 1
                         row("Sam Sample", "Active", "12/19/2026", "W3"),      # day 3 (Sunday gap)
                         row("Old Example", "Active", "12/18/2026", "W4")])    # day 4: backlog
        self.assertEqual(set(got), {"Pat Example", "Sam Sample"})

    def test_a_dead_line_holds_them(self):
        got = self.pick([row("Pat Example", "Active", "12/21/2026", line="1"),
                         row("Pat Example", "Cancelled", "", line="2")], held=True)
        self.assertIn("Cancelled", got["Pat Example"]["held"])

    def test_texts(self):
        self.assertEqual(K.text_for("PAT EXAMPLE", "active1", "en"),
                         "Hey Pat, this is Taylor with AT&T. I see that your phones were recently activated. "
                         "Just want to check in and see if everything's all right.")
        self.assertTrue(K.text_for("Jose Ejemplo", "active1", "es").startswith("Hola Jose, soy Taylor de AT&T."))

    def test_inbox_knows_it_as_a_template(self):
        from automations.rc_contact_sync import inbox
        for lang in ("en", "es"):
            self.assertIn("rc_activated_text", inbox.template_of(K.text_for("Pat Example", "active1", lang)))

    def test_typed_recently(self):
        def out(day, body):
            return {"direction": "Outbound", "to": [{"phoneNumber": "+12145550101"}],
                    "creationTime": "%sT15:00:00Z" % day, "subject": body, "messageStatus": "Delivered"}
        typed = out("2026-12-21", "Your SIM is on the way, call me if anything")
        canned = out("2026-12-21", K.text_for("Pat Example", "active7", "en"))
        old = out("2026-12-18", "Your SIM is on the way")
        self.assertTrue(K.typed_recently(["2145550101"], [typed], self.T))
        self.assertEqual(K.typed_recently(["2145550101"], [canned, old], self.T), "")


if __name__ == "__main__":
    unittest.main()
