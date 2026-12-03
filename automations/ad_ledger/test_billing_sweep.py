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

    def test_what_lucy_reads_survives_the_trip(self):
        """billing_holds.octo_rows keeps a row only when its JSON has 'billing'."""
        s = self._s({"Peak Sales Strategies": {"status": "ok", "hits": [], "mail": {}}})
        body = json.loads(json.dumps({k: s.get(k) for k in ("office", "date", "at", "billing", "billing_mail")}))
        self.assertTrue(body["billing"])
        self.assertEqual(body["at"], "14:51")


class Swept(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.p = Path(self.dir.name) / "octo-lookup.json"
        patch = mock.patch.object(O, "_state_path", lambda: self.p)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.dir.cleanup)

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

    def test_every_slot_opens_after_its_sweep_and_inside_the_fresh_window(self):
        """Move a sweep and its slot has to move with it: a slot that opens
        before the sweep reads the billing itself (the accounts open twice)."""
        plist = (Path(__file__).resolve().parents[2] / "deploy" / "com.alphalete.carlos-ad-ledger.plist").read_text()
        import re
        sweeps = [(int(h), int(m)) for h, m in re.findall(
            r"<key>Hour</key><integer>(\d+)</integer><key>Minute</key><integer>(\d+)</integer>", plist)]
        self.assertEqual(sweeps, [(4, 0), (14, 30), (20, 0)])
        day = dt.datetime(2026, 12, 3)
        for name, start, until, _ in O.SLOTS:
            opens = day.replace(hour=start[0], minute=start[1])
            before = [day.replace(hour=h, minute=m) for h, m in sweeps if day.replace(hour=h, minute=m) < opens]
            self.assertTrue(before, name)
            sweep = max(before)
            self.assertGreaterEqual(opens - sweep, dt.timedelta(minutes=50), name)          # --max-min 50
            self.assertLessEqual(opens - sweep, dt.timedelta(hours=O.BILLING_FRESH_H), name)

    def test_4am_and_8pm_leave_the_slots_alone(self):
        for when in (dt.datetime(2026, 12, 3, 4, 28), dt.datetime(2026, 12, 3, 20, 25)):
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


if __name__ == "__main__":
    unittest.main()
