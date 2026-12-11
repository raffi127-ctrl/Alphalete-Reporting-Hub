"""python -m unittest automations.new_owner_contacts.test_run"""
import datetime as dt
import unittest

from automations.new_owner_contacts import run as R


class SubjectTest(unittest.TestCase):
    def test_nds_onboarding(self):
        got = R.parse_subject("AT&T NDS | Important Campaign Info (ICD Owner: "
                              "Isaiah Kellum, ICD Company: Showtime Solutions, Inc.)")
        self.assertEqual(got, {"campaign": "AT&T NDS", "program": "NDS",
                               "owner": "Isaiah Kellum",
                               "company": "Showtime Solutions, Inc."})

    def test_fiber_and_ticket_prefix(self):
        got = R.parse_subject("[0CC-1] AT&T Fiber | Important Campaign Info "
                              "(ICD Owner: Jane Doe, ICD Company: Doe LLC)")
        self.assertEqual(got["program"], "Fiber")
        self.assertEqual(got["owner"], "Jane Doe")

    def test_replies_are_not_onboardings(self):
        self.assertIsNone(R.parse_subject(
            "RE: AT&T NDS | Important Campaign Info (ICD Owner: A B, ICD Company: C)"))
        self.assertIsNone(R.parse_subject("Residential Rep Counts WE 10/17"))


class ParticipantsTest(unittest.TestCase):
    # Shape of Nelrose's weekly "RES ATT Participants October 12-16, 2026".
    HTML = ('<table><tr><td><span>DATE:&nbsp; October 12-16, 2026</span></td>'
            '<td>Market</td><td>ICD OWNER</td><td>ICD COMPANY</td><td>EMAIL</td>'
            '<td>NUMBER</td></tr>'
            '<tr><td><span>RES-ATT:&nbsp;</span></td><td>Southfield, MI</td>'
            '<td>\r\nOmar Mohamad</td><td>Kalkan Marketing, Inc.</td>'
            '<td>OOmohamad98@gmail.com</td><td>313-502-9415</td></tr>'
            '<tr><td>&nbsp;</td><td>Portland, OR</td><td>Alex Roberts</td>'
            '<td>Precision Solutions, Inc.</td><td>robertsalexc14@gmail.com</td>'
            '<td>2405736635</td></tr></table>'
            '<table><tr><td>Nelros Lizada | Compliance Support</td></tr></table>')

    def test_rows(self):
        rows = R.parse_participants(self.HTML)
        self.assertEqual([r["owner"] for r in rows], ["Omar Mohamad", "Alex Roberts"])
        self.assertEqual(rows[0]["email"], "oomohamad98@gmail.com")
        self.assertEqual(rows[0]["phone"], "(313) 502-9415")
        self.assertEqual(rows[1]["phone"], "(240) 573-6635")
        self.assertEqual(rows[1]["company"], "Precision Solutions, Inc.")

    def test_no_table(self):
        self.assertEqual(R.parse_participants("<p>0</p>"), [])


class PhoneTest(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(R.clean_phone("5551234567.0"), "(555) 123-4567")
        self.assertEqual(R.clean_phone("+1 555-123-4567"), "(555) 123-4567")
        self.assertEqual(R.clean_phone(""), "")
        self.assertEqual(R.clean_phone("ext 12"), "ext 12")


class OrgTest(unittest.TestCase):
    def test_new_owners_membership(self):
        from types import SimpleNamespace as Row
        rows = [Row(name="Omar Mohamad", status="Waiting"),
                Row(name="Hasan Salame", status=""),
                Row(name="Carl Foss", status="Skip")]
        tree = R.new_owner_names(rows)
        self.assertTrue(R.in_org("OMAR  MOHAMAD", tree))
        self.assertTrue(R.in_org("Hasan Salame", tree))
        self.assertFalse(R.in_org("Carl Foss", tree))       # Eve's Skip
        self.assertFalse(R.in_org("Isaiah Kellum", tree))

    def test_tab_rows_watched_without_mail(self):
        from types import SimpleNamespace as Row
        rows = [Row(name="Hasan  Salame", campaign="ATT Fiber Team", status="Waiting"),
                Row(name="Jevon Wiley", campaign="ATT NDS Team", status=""),
                Row(name="Nicolas Murrugarra", campaign="B2B", status="Waiting"),
                Row(name="Andrew Meraz", campaign="Retail JE", status="Waiting"),
                Row(name="Carl Foss", campaign="ATT NDS Team", status="Skip")]
        self.assertEqual(R.tab_watch_rows(rows),
                         [("Hasan Salame", "Fiber"), ("Jevon Wiley", "NDS")])


class OrdersTest(unittest.TestCase):
    def test_fiber_owner_name(self):
        text = ("Office Name (Consolidated)\tOwner Name\tRep\tsp.Order Date (copy)\n"
                "X\tJane Doe\tR1\t10/21/2026\n"
                "X\tJane Doe\tR2\t10/19/2026\n"
                "X\tTotal\t\t\n")
        self.assertEqual(R.first_orders(text), {"jane doe": dt.date(2026, 10, 19)})

    def test_nds_owner_and_office(self):
        text = ('Owner & Office ,Rep,Order Date\n'
                '"JANE DOE\n[Tampa, FL]",R1,2026-10-20\n')
        got = R.first_orders(text, ("Owner & Office", "Owner Name"), owner_prefix=True)
        self.assertEqual(got, {"jane doe": dt.date(2026, 10, 20)})

    def test_nds_alphabetical_header_reads_the_real_order_date(self):
        # The real NDS .csv lists headers A-Z: 'Order date to Install Date
        # Days' (a day count) comes BEFORE 'sp.Order Date (copy)'. Reading the
        # day count gave every NDS first sale TODAY's date.
        text = ('Customer Name,Order date to Install Date Days,Owner & Office,'
                'Rep,sp.Order Date (copy)\n'
                'C1,5,"JANE DOE\n[Tampa, FL]",R1,11/02/2026\n'
                'C2,9,"JANE DOE\n[Tampa, FL]",R2,11/05/2026\n')
        got = R.first_orders(text, ("Owner & Office", "Owner Name"), owner_prefix=True)
        self.assertEqual(got, {"jane doe": dt.date(2026, 11, 2)})

    def test_no_owner_column_raises(self):
        with self.assertRaises(ValueError):
            R.first_orders("Rep\tOrder Date\nA\t10/1/2026\n")


class ContactsPlanTest(unittest.TestCase):
    def test_create_phone_and_leave_alone(self):
        index = {"has@x.com": {"resourceName": "people/1", "etag": "e", "phones": []},
                 "full@x.com": {"resourceName": "people/2", "etag": "e",
                                "phones": ["(999) 000-0000"]}}
        people = [{"name": "New", "email": "new@x.com", "phone": ""},
                  {"name": "Has", "email": "has@x.com", "phone": "(555) 123-4567"},
                  {"name": "Full", "email": "full@x.com", "phone": "(555) 123-4567"},
                  {"name": "New again", "email": "NEW@x.com", "phone": ""}]
        create, phone = R.plan_contacts(index, people)
        self.assertEqual([p["email"] for p in create], ["new@x.com"])
        self.assertEqual([p["resourceName"] for p in phone], ["people/1"])


class MessageTest(unittest.TestCase):
    def test_text(self):
        w = {"name": "Shaylee Miller", "program": "Fiber",
             "phone": "(555) 123-4567", "company": "SM LLC"}
        txt = R.message(w, dt.date(2026, 10, 24))
        self.assertIn("*Shaylee Miller* got a sale in their codes for the first "
                      "time (Fiber, 10/24)", txt)
        self.assertIn("(555) 123-4567", txt)


class ShotTest(unittest.TestCase):
    def test_circle_crop_is_small_and_ringed(self):
        import tempfile
        from pathlib import Path
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (900, 600), "white")
        d = ImageDraw.Draw(im)
        for y in range(25, 600, 25):
            d.line([(5, y), (890, y)], fill=(200, 200, 200))
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "board.png"
            im.save(src)
            out = R.circle_crop(src, (300, 325, [(5, 890)]), Path(tmp) / "c.png")
            cut = Image.open(out).convert("RGB")
            self.assertLess(cut.size[1], 600 // 2)          # a cut, not the board
            reds = sum(1 for p in cut.getdata() if p[0] > 200 and p[1] < 50)
            self.assertGreater(reds, 100)                     # the ring is drawn

    def test_no_thread_means_text_only(self):
        from unittest import mock
        from automations.tableau_screenshots import slack_post as sp
        with mock.patch.object(sp, "find_today_threads", return_value=[]):
            self.assertIsNone(R.tracker_shot(object(), "Hasan Salame", "Fiber"))

    def test_any_failure_means_text_only(self):
        from unittest import mock
        from automations.tableau_screenshots import slack_post as sp
        with mock.patch.object(sp, "find_today_threads", side_effect=RuntimeError("x")):
            self.assertIsNone(R.tracker_shot(object(), "Hasan Salame", "Fiber"))


class FirstSaleForTest(unittest.TestCase):
    """Nelrose's subject said NDS for owners who sell fiber (Kareem, Jaden
    11/2026): the first sale is looked up in BOTH order logs."""
    D = dt.date

    def test_found_in_the_other_log(self):
        w = {"name": "Jaden Prevost", "program": "NDS"}
        firsts = {"Fiber": {"jaden prevost": self.D(2026, 11, 24)}, "NDS": {}}
        self.assertEqual(R.first_sale_for(w, firsts),
                         (self.D(2026, 11, 24), "Fiber"))

    def test_earliest_across_logs(self):
        w = {"name": "Kareem Abdul Sultan", "program": "NDS"}
        firsts = {"Fiber": {"kareem abdul sultan": self.D(2026, 11, 26)},
                  "NDS": {"kareem abdul sultan": self.D(2026, 11, 25)}}
        self.assertEqual(R.first_sale_for(w, firsts),
                         (self.D(2026, 11, 25), "NDS"))

    def test_no_sale_keeps_mail_program(self):
        w = {"name": "A B", "program": "Fiber"}
        self.assertEqual(R.first_sale_for(w, {"Fiber": {}, "NDS": {}}),
                         (None, "Fiber"))


class UnwatchedSellersTest(unittest.TestCase):
    D = dt.date

    def test_only_new_and_unwatched(self):
        firsts = {"Fiber": {"jaden prevost": self.D(2026, 11, 24),
                            "old timer": self.D(2026, 11, 20),
                            "hasan salame": self.D(2026, 11, 23)},
                  "NDS": {"jaden prevost": self.D(2026, 11, 25)}}
        watch = {"k": {"name": "Hasan Salame"}}
        got = R.unwatched_first_sellers(firsts, {"old timer"}, watch)
        self.assertEqual(got, [("Jaden Prevost", "Fiber", self.D(2026, 11, 24))])


class PassAlertsTest(unittest.TestCase):
    """Eve 2026-12-04: a copy of every Raf DM to her, and a warning when
    anything stops one."""
    D = dt.date

    def _run(self, state, firsts, send_ok=(True, True)):
        from unittest import mock
        saved, sent, warned = {}, [], []

        def fake_send(text, **kw):
            sent.append((text, kw))
            return send_ok

        def fake_alert(text):
            warned.append(text)
            return True
        with mock.patch.multiple(
                R, fetch_onboardings=mock.DEFAULT, roster_owners=mock.DEFAULT,
                upsert_contacts=mock.DEFAULT, read_new_owners=mock.DEFAULT,
                pull_first_orders=mock.DEFAULT, load_state=mock.DEFAULT,
                save_state=mock.DEFAULT, send=fake_send, alert_eve=fake_alert):
            R.fetch_onboardings.return_value = []
            R.roster_owners.return_value = ([], "")
            R.read_new_owners.return_value = []
            R.pull_first_orders.return_value = firsts
            R.load_state.return_value = state
            R.save_state.side_effect = lambda s: saved.update(s)
            with mock.patch("automations.focus_office_att.aliases.load_aliases",
                            return_value=None):
                rc = R.run(apply=True)
        return rc, saved, sent, warned

    def _state(self, **extra):
        w = {"name": "New Owner", "email": "", "company": "", "program": "Fiber",
             "seeded": False, "late": False}
        return {"watch": {"k": w}, "pending_org": {}, **extra}

    def test_raf_dm_carries_a_copy_to_eve(self):
        rc, saved, sent, warned = self._run(
            self._state(sellers=[]), {"Fiber": {"new owner": dt.date.today()}, "NDS": {}})
        self.assertEqual(rc, 0)
        self.assertEqual(len(sent), 1)
        self.assertTrue(sent[0][1]["eve_copy"])
        w = saved["watch"]["k"]
        self.assertEqual(w["dm"], w["dm_eve"])
        self.assertEqual(warned, [])

    def test_failed_raf_dm_warns_eve_and_retries(self):
        rc, saved, sent, warned = self._run(
            self._state(sellers=[]), {"Fiber": {"new owner": dt.date.today()}, "NDS": {}},
            send_ok=(False, False))
        self.assertEqual(rc, 1)
        self.assertNotIn("first_sale", saved["watch"]["k"])
        self.assertEqual(len(warned), 1)
        self.assertIn("could NOT send Raf", warned[0])

    def test_failed_copy_goes_out_late(self):
        rc, saved, sent, warned = self._run(
            self._state(sellers=[]), {"Fiber": {"new owner": dt.date.today()}, "NDS": {}},
            send_ok=(True, False))
        self.assertEqual(rc, 0)
        self.assertTrue(warned and warned[0].startswith("Late copy"))
        self.assertIn("dm_eve", saved["watch"]["k"])

    def test_first_pass_seeds_sellers_without_warnings(self):
        rc, saved, sent, warned = self._run(
            self._state(), {"Fiber": {"old timer": self.D(2026, 11, 1)}, "NDS": {}})
        self.assertEqual(warned, [])
        self.assertIn("old timer", saved["sellers"])

    def test_unwatched_stale_seller_warns_eve_once(self):
        old = dt.date.today() - dt.timedelta(days=R.FRESH_DAYS + 3)
        firsts = {"Fiber": {"old timer": self.D(2026, 11, 1),
                            "jaden prevost": old}, "NDS": {}}
        rc, saved, sent, warned = self._run(self._state(sellers=["old timer"]), firsts)
        self.assertEqual(len(warned), 1)
        self.assertIn("Jaden Prevost", warned[0])
        self.assertIn("NO first-sale DM", warned[0])
        self.assertEqual(sent, [])                       # stale: Raf is not DM'd
        rc, saved2, sent, warned = self._run(
            self._state(sellers=saved["sellers"]), firsts)
        self.assertEqual(warned, [])                     # once, not every day

    def test_unwatched_fresh_seller_dms_raf_once(self):
        # Eve 2026-12-11: an owner already on Box makes a first Fiber sale.
        firsts = {"Fiber": {"old timer": self.D(2026, 11, 1),
                            "ryan mcspadden": dt.date.today()}, "NDS": {}}
        rc, saved, sent, warned = self._run(self._state(sellers=["old timer"]), firsts)
        self.assertEqual(rc, 0)
        self.assertEqual(warned, [])
        self.assertEqual(len(sent), 1)
        text, kw = sent[0]
        self.assertIn("Ryan Mcspadden", text)
        self.assertIn("Fiber", text)
        self.assertTrue(kw["eve_copy"])
        self.assertEqual(kw["eve_note"], R.UNWATCHED_NOTE)
        self.assertIn("ryan mcspadden", saved["sellers"])
        rc, _, sent, warned = self._run(self._state(sellers=saved["sellers"]), firsts)
        self.assertEqual((sent, warned), ([], []))       # once, not every day

    def test_unwatched_fresh_seller_dm_fails_retries(self):
        firsts = {"Fiber": {"ryan mcspadden": dt.date.today()}, "NDS": {}}
        rc, saved, sent, warned = self._run(
            self._state(sellers=["x"]), firsts, send_ok=(False, False))
        self.assertEqual(rc, 1)
        self.assertIn("could NOT send Raf", warned[0])
        self.assertNotIn("ryan mcspadden", saved["sellers"])   # tries again

    def test_crash_warns_eve_and_still_fails(self):
        from unittest import mock
        warned = []
        with mock.patch.object(R, "run", side_effect=ValueError("order log empty")), \
             mock.patch.object(R, "alert_eve", side_effect=lambda t: warned.append(t)):
            with self.assertRaises(ValueError):
                R.main(["--apply"])
        self.assertEqual(len(warned), 1)
        self.assertIn("crashed", warned[0])

    def test_watchdog(self):
        from unittest import mock
        from automations.day_orchestrator import hub_publish
        warned = []
        with mock.patch.object(R, "alert_eve", side_effect=lambda t: warned.append(t) or True):
            with mock.patch.object(hub_publish, "ran_ok_today", return_value=True):
                self.assertEqual(R.main(["--watchdog"]), 0)
            self.assertEqual(warned, [])
            with mock.patch.object(hub_publish, "ran_ok_today", return_value=False):
                self.assertEqual(R.main(["--watchdog"]), 0)
            self.assertEqual(len(warned), 1)
            self.assertIn("NOT run", warned[0])


if __name__ == "__main__":
    unittest.main()
