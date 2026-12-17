"""The ledger sweep doing the Octo run's billing check in the same opening
(Carlos 2026-12-01: "lets do once at 4am, once at 12pm, and then 7pm";
2026-12-02: "lets move the 12pm to 230pm and the 7pm to 8pm"). Run:
.venv/bin/python -m unittest automations.ad_ledger.test_billing_sweep"""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.ad_ledger import run as R
from automations.oat_processing import octo_lookup as O

NOW = dt.datetime(2026, 12, 3, 14, 51)


class Summary(unittest.TestCase):
    def _s(self, bill):
        with mock.patch.object(O, "_release", lambda: "test"):
            return R.billing_summary("11580", bill, 21.4, NOW)

    def test_same_words_as_the_octo_run(self):
        hit = "Action required for your AT&T job | Payment declined | Update billing"
        s = self._s({
            "Peak Sales Strategies": {"status": "ok", "hits": [], "mail": {"signed_in": True, "paid": "2026-11-21 14:20", "rows": 4}},
            "Iron Sales Group": {"status": "problem", "hits": [hit], "mail": {"signed_in": False}},
            "W Edge": {"status": "walled", "hits": [], "error": ""},
            "Magma Inc Marketing": {"status": "error", "hits": [], "error": "TimeoutError: page"},
            "Raw Sales Group Marketing": {"status": "in use on another computer"},
            "Hawk Specialized Marketing": {"status": "could not start (Update is available)"},
        })
        self.assertEqual(s["billing"]["Peak Sales Strategies"], "ok")
        self.assertEqual(s["billing"]["Iron Sales Group"], "PROBLEM: " + O._short_hit(hit))
        self.assertEqual(s["billing_problems"], [["Iron Sales Group", hit]])
        self.assertEqual(s["billing"]["W Edge"], "walled")
        self.assertEqual(s["billing"]["Magma Inc Marketing"], "error (TimeoutError: page)")
        self.assertEqual(s["billing"]["Raw Sales Group Marketing"], "in use on another computer")
        self.assertEqual(s["accounts"]["Raw Sales Group Marketing"], "in use on another computer")
        self.assertEqual(s["accounts"]["Peak Sales Strategies"], "billing only")
        self.assertEqual(s["billing_mail"]["Peak Sales Strategies"], {"signed_in": True, "paid": "2026-11-21 14:20"})
        self.assertEqual(s["billing_mail"]["Iron Sales Group"], {"signed_in": False})
        self.assertEqual(s["checked"], 2)
        self.assertEqual(s["result"], "0 found, 0 not; billing: 2 account(s) read, 1 alert(s)")
        self.assertEqual((s["at"], s["date"], s["office"]), ("14:51", "2026-12-03", "11580"))
        self.assertEqual((s["ran"]["by"], s["ran"]["billing"], s["ran"]["lookups"]), ("ad_ledger", True, False))

    def test_a_signed_out_account_is_not_a_clean_one(self):
        """2026-12-06: 16 accounts on Indeed's sign-in page were all filed 'ok'."""
        s = self._s({
            "Magma Inc Marketing": {"status": "ok", "hits": [], "mail": {"signed_in": False}},
            "Peak Sales Strategies": {"status": "signed out", "hits": [], "error": "",
                                      "mail": {"signed_in": True, "paid": "2026-12-05 14:22"}},
        })
        self.assertEqual(s["billing"]["Peak Sales Strategies"], "signed out")
        self.assertEqual(s["billing_problems"], [])
        self.assertEqual(s["checked"], 1)
        self.assertEqual(s["result"], "0 found, 0 not; billing: 1 account(s) read, 0 alert(s)")
        self.assertEqual(s["billing_mail"]["Peak Sales Strategies"]["paid"], "2026-12-05 14:22")   # the mail still counts

    def test_what_lucy_reads_survives_the_trip(self):
        """billing_holds.octo_rows keeps a row only when its JSON has 'billing'."""
        s = self._s({"Peak Sales Strategies": {"status": "ok", "hits": [], "mail": {}}})
        body = json.loads(json.dumps({k: s.get(k) for k in ("office", "date", "at", "billing", "billing_mail")}))
        self.assertTrue(body["billing"])
        self.assertEqual(body["at"], "14:51")


class Whole(unittest.TestCase):
    def _s(self, ok, elsewhere=0, failed=0, signed_out=0):
        bill = {"ok %d" % i: "ok" for i in range(ok)}
        bill.update({"away %d" % i: "in use on another computer" for i in range(elsewhere)})
        bill.update({"out %d" % i: "signed out" for i in range(signed_out)})
        bill.update({"bad %d" % i: "could not start (Failed to get proxy data)" for i in range(failed)})
        return {"billing": bill, "checked": ok}

    def test_accounts_open_on_another_computer_are_not_misses(self):
        """2026-12-03 4am: 13 read, 4 open elsewhere -- the 5am slot must stay shut."""
        self.assertTrue(R.whole_sweep(self._s(13, elsewhere=4), 17))
        self.assertTrue(R.whole_sweep(self._s(10, elsewhere=4, failed=3), 17))

    def test_signed_out_accounts_are_not_misses_the_slot_could_make_good(self):
        """2026-12-06 4am: 1 read, 16 signed out -- opening them again at 5am reads nothing new."""
        self.assertTrue(R.whole_sweep(self._s(1, signed_out=16), 17))
        self.assertTrue(R.whole_sweep(self._s(14, signed_out=3), 17))
        self.assertFalse(R.whole_sweep(self._s(9, signed_out=4, failed=4), 17))
        self.assertFalse(R.whole_sweep(self._s(0, signed_out=17), 17))     # nothing read is never a check

    def test_real_failures_still_leave_the_slot_on(self):
        self.assertTrue(R.whole_sweep(self._s(14, failed=3), 17))
        self.assertFalse(R.whole_sweep(self._s(13, failed=4), 17))
        self.assertFalse(R.whole_sweep(self._s(9, elsewhere=4, failed=4), 17))
        self.assertFalse(R.whole_sweep(self._s(0, elsewhere=17), 17))      # nothing read is never a check
        self.assertFalse(R.whole_sweep({"billing": {}, "checked": 0}, 17))


class Swept(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.p = Path(self.dir.name) / "octo-lookup.json"
        patch = mock.patch.object(O, "_state_path", lambda: self.p)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.dir.cleanup)
        # whatever time this test runs at (test_night_prefill.OffHisScreen has the stop)
        over = mock.patch.object(O, "morning_over", return_value=False)
        over.start()
        self.addCleanup(over.stop)
        # the slots themselves, for an office that still uses them (SweepOnly has Carlos's)
        so = mock.patch.object(O, "SWEEP_ONLY_OFFICES", set())
        so.start()
        self.addCleanup(so.stop)

    def test_fresh_then_stale(self):
        self.assertFalse(O.billing_swept_recently(NOW))
        O.mark_billing_swept(NOW)
        self.assertTrue(O.billing_swept_recently(NOW + dt.timedelta(minutes=39)))      # the 3:30pm slot
        self.assertFalse(O.billing_swept_recently(NOW + dt.timedelta(hours=3, minutes=1)))
        self.assertFalse(O.billing_swept_recently(NOW - dt.timedelta(minutes=5)))       # a clock gone backwards

    def test_the_afternoon_sweep_marks_its_slot_done(self):
        O.mark_billing_swept(NOW)
        self.assertEqual(O._state().get("last_day_pm"), "2026-12-03")
        self.assertNotIn("last_day_am", O._state())

    def test_the_sweep_runs_at_4am_and_9pm(self):
        """Carlos 2026-12-17. The Octo run's slots are off for his office
        (test_night_prefill.SweepOnly); the 5am one would still fit a 4am sweep."""
        plist = (Path(__file__).resolve().parents[2] / "deploy" / "com.alphalete.carlos-ad-ledger.plist").read_text()
        import re
        sweeps = [(int(h), int(m)) for h, m in re.findall(
            r"<key>Hour</key><integer>(\d+)</integer><key>Minute</key><integer>(\d+)</integer>", plist)]
        self.assertEqual(sweeps, [(4, 0), (21, 0)])
        day = dt.datetime(2026, 12, 3)
        for name, start, until, _ in O.SLOTS[:1]:
            opens = day.replace(hour=start[0], minute=start[1])
            before = [day.replace(hour=h, minute=m) for h, m in sweeps if day.replace(hour=h, minute=m) < opens]
            self.assertTrue(before, name)
            sweep = max(before)
            self.assertGreaterEqual(opens - sweep, dt.timedelta(minutes=50), name)          # --max-min 50
            self.assertLessEqual(opens - sweep, dt.timedelta(hours=O.BILLING_FRESH_H), name)

    def test_4am_and_9pm_leave_the_slots_alone(self):
        for when in (dt.datetime(2026, 12, 3, 4, 28), dt.datetime(2026, 12, 3, 21, 25)):
            self.p.write_text("{}")
            O.mark_billing_swept(when)
            self.assertEqual(sorted(O._state()), ["billing_swept_at"])

    def _kick(self, slot, swept):
        started = []
        with mock.patch.object(O, "enabled", lambda: ["11580"]), \
                mock.patch.object(O, "due", lambda now=None: slot), \
                mock.patch.object(O, "billing_swept_recently", lambda now=None: swept), \
                mock.patch.object(O, "_app_dir", lambda: Path(self.dir.name)), \
                mock.patch.object(O, "_log_path", lambda: Path(self.dir.name) / "octo.log"), \
                mock.patch.object(O.subprocess, "Popen", lambda argv, **kw: started.append(argv)):
            got = O.maybe_kick(log=lambda *_: None)
        return got, started

    def test_5am_after_a_4am_sweep_keeps_the_lookups_and_drops_the_billing(self):
        got, started = self._kick("am", True)
        self.assertTrue(got)
        self.assertIn("--no-billing", started[0])
        self.assertNotIn("--billing-only", started[0])

    def test_the_afternoon_slot_after_its_sweep_opens_nothing(self):
        got, started = self._kick("pm", True)
        self.assertEqual((got, started), (False, []))
        self.assertEqual(O._state().get("last_day_pm"), dt.date.today().isoformat())

    def test_no_sweep_means_the_slots_work_as_before(self):
        got, started = self._kick("am", False)
        self.assertTrue(got)
        self.assertNotIn("--no-billing", started[0])
        got, started = self._kick("pm", False)
        self.assertTrue(got)
        self.assertIn("--billing-only", started[0])


class Lookups(unittest.TestCase):
    """Carlos 2026-12-02: look the no-number people up on the accounts each
    sweep opens anyway, at whatever times the sweep runs."""
    PROFS = [{"title": "Raw Sales Group Marketing", "uuid": "a"},
             {"title": "Haus Specialized Marketing", "uuid": "b"},
             {"title": "Market Minds", "uuid": "c"}]

    def _pf(self, account, office_id=None, profs=None):
        return {"rawsalesgroupmarketing.com": self.PROFS[0],
                "hausspecializedmarketing.com": self.PROFS[1]}.get(account)

    def test_people_go_under_the_account_they_applied_through(self):
        items = [{"name": "Omar Verdu", "account": "rawsalesgroupmarketing.com", "domain": "rawsalesgroupmarketing.com"},
                 {"name": "Christian Ibarra", "account": "hausspecializedmarketing.com", "domain": "hausspecializedmarketing.com"},
                 {"name": "Nobody Known", "account": "elsewhere.com", "domain": "elsewhere.com"}]
        with mock.patch.object(O, "wanted", lambda oid, today=None, out=None: (list(items), {"snapshot": "x", "listed": 3, "skipped_recent": 0})), \
                mock.patch.object(O, "profiles", lambda oid: self.PROFS), \
                mock.patch.object(O, "profile_for", self._pf):
            info, by = R.plan_lookups("11580", self.PROFS[1:], NOW.date())   # Raw Sales not in this sweep
        self.assertEqual(list(by), ["Haus Specialized Marketing"])
        self.assertEqual(by["Haus Specialized Marketing"][0]["name"], "Christian Ibarra")
        self.assertEqual([r["name"] for r in info["no_profile"]], ["Nobody Known"])

    def test_found_numbers_reach_the_walks_file_and_the_tally(self):
        look = {"Haus Specialized Marketing": [
                    {"name": "Christian Ibarra", "domain": "hausspecializedmarketing.com", "status": "found", "phone": "2145550100"},
                    {"name": "Ana Ruiz", "domain": "hausspecializedmarketing.com", "status": "not_in_account", "phone": ""}],
                "Raw Sales Group Marketing": [
                    {"name": "Omar Verdu", "domain": "rawsalesgroupmarketing.com", "status": "account in use"}]}
        with tempfile.TemporaryDirectory() as d:
            csvp = Path(d) / "phone-lookups.csv"
            with mock.patch.object(O, "csv_path", lambda: csvp):
                self.assertIsNone(R.save_lookups(look, NOW.date(), write=False))
                self.assertFalse(csvp.exists())
                self.assertEqual(R.save_lookups(look, NOW.date(), write=True), 1)
                rows = O.read_csv(csvp)
        self.assertEqual((rows[0]["name"], rows[0]["phone"], rows[0]["office_id"]), ("Christian Ibarra", "2145550100", "11580"))
        with mock.patch.object(O, "_release", lambda: "test"):
            s = R.billing_summary("11580", {"Haus Specialized Marketing": {"status": "ok", "hits": []}}, 3.0, NOW,
                                  {"info": {"snapshot": "oat-flagged-2026-12-02-11580.json", "listed": 3, "skipped_recent": 0},
                                   "results": look, "csv_rows": 1})
        self.assertEqual(s["found"], [["Christian Ibarra", "hausspecializedmarketing.com"]])
        self.assertIn(["Omar Verdu", "rawsalesgroupmarketing.com", "account in use"], s["missing"])
        self.assertEqual(s["accounts"]["Haus Specialized Marketing"], "1 of 2 found")
        self.assertTrue(s["ran"]["lookups"])
        self.assertEqual(s["result"], "1 found, 2 not; billing: 1 account(s) read, 0 alert(s)")
        self.assertEqual(s["billing"]["Haus Specialized Marketing"], "ok")

    def test_the_walks_folder_not_the_sweeps_own_clone(self):
        with tempfile.TemporaryDirectory() as d:
            app = Path(d) / "app"
            with mock.patch("automations.icd_alerts.boot_schedule.INSTALLED_ROOT", app):
                self.assertEqual(R.walk_out_dir(), O._out_dir())       # no installed agent: own tree
                (app / "output").mkdir(parents=True)
                self.assertEqual(R.walk_out_dir(), app / "output")
                (app / "output" / "oat-flagged-2026-12-02-11580.json").write_text(json.dumps(
                    {"date": "2026-12-02", "nophone": [{"name": "Ashley Henriquez", "account": "hr@revoltconsultingmarketing.com"}]}))
                items, info = O.wanted("11580", NOW.date(), out=app / "output")
        self.assertEqual([i["name"] for i in items], ["Ashley Henriquez"])
        self.assertEqual(info["snapshot"], "oat-flagged-2026-12-02-11580.json")

    def test_the_lookup_on_a_held_context_is_the_same_lookup(self):
        import inspect
        self.assertIn("lookup_names_on(browser.contexts[0]", inspect.getsource(O.lookup_names))
        self.assertIn("O.lookup_names_on(browser.contexts[0]", inspect.getsource(R.one_account))


if __name__ == "__main__":
    unittest.main()
