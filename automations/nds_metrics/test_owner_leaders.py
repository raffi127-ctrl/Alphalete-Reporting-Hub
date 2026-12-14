"""Other owners' Team Leaderboards (Carlos 2026-12-14: "Are you able to include
Jairo, Coltens and khalils 'team leader board'?"). Made-up owners and reps.

  python -m unittest automations.nds_metrics.test_owner_leaders
"""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.nds_metrics import owner_leaders as OL

MON = dt.date(2026, 12, 14)
HDR = ["Owner & Office", "Rep", "sp.Order Date (copy)", "Ported From", "spe.TN Type", "Package",
       "sp.SPM Number", "DTR Status", "Product Type (Broken Out)", "Device Description",
       "Wireless Installment Plan", "IF/OOF", "Auto Bill Pay"]


def _line(owner, rep, od, spm, tn="port", prod="Wireless", device="iPhone 18 - 256GB - Black"):
    return [owner, rep, od, "T-MOBILE" if tn == "port" else "", tn, "AT&T Extra 2.0", spm, "Shipped",
            prod, device, "Next36", "OOF", "N"]


EXPORT = [HDR,
          _line("ALPHA OWNER [alpha inc]", "Ann One", "12/8/2026", "S1"),
          _line("ALPHA OWNER [alpha inc]", "Ann One", "12/8/2026", "S1"),
          _line("ALPHA OWNER [alpha inc]", "Bo Two", "12/12/2026", "S2", device="BYOD"),
          _line("ALPHA OWNER [alpha inc]", "Bo Two", "12/1/2026", "S0"),            # the week before
          _line("BETA OWNER [beta llc]", "Cy Three", "12/9/2026", "S3"),
          _line("GAMMA OWNER [gamma]", "Di Four", "12/9/2026", "S4")]


class Read(unittest.TestCase):
    def test_each_owner_counted_like_carlos_page_and_a_missing_one_named(self):
        with mock.patch("automations.office_metrics.nds_orderlog._read_csv", return_value=EXPORT), \
                mock.patch("automations.nds_metrics.double_tier.days", lambda seed, log=print: set()):
            monday, asof, owners, missing = OL.read(["Alpha Owner", "Beta Owner", "Nobody Here"], MON,
                                                    log=lambda *_a: None, nds_path=Path("x.csv"))
        self.assertEqual((monday, asof), (dt.date(2026, 12, 7), dt.date(2026, 12, 13)))
        self.assertEqual([o["label"] for o in owners], ["Alpha Owner", "Beta Owner"])
        self.assertEqual(missing, ["Nobody Here"])
        alpha = {r["rep"]: r for r in owners[0]["reps"]}
        self.assertEqual((alpha["Ann One"]["customers"], alpha["Ann One"]["lines"]), (1, 2))
        self.assertEqual((alpha["Bo Two"]["customers"], alpha["Bo Two"]["lines"]), (1, 1))
        self.assertTrue(all(r["revenue"] > 0 for r in alpha.values()))
        self.assertEqual([r["rep"] for r in owners[1]["reps"]], ["Cy Three"])   # never another owner's reps


class Payload(unittest.TestCase):
    def test_round_trip(self):
        owners = [{"label": "Alpha Owner", "reps": [{"rep": "Ann One", "customers": 5, "lines": 9,
                                                     "revenue": 1234.567}]}]
        p = OL.to_payload(owners, dt.date(2026, 12, 7), dt.date(2026, 12, 13), MON, missing=["X"])
        json.dumps(p)
        back, monday, asof, day = OL.from_payload(p)
        self.assertEqual((monday, asof, day), (dt.date(2026, 12, 7), dt.date(2026, 12, 13), MON))
        self.assertEqual(back[0]["reps"][0], {"rep": "Ann One", "customers": 5, "lines": 9, "revenue": 1234.57})

    def test_lucy1_hands_the_numbers_to_lucy2(self):
        with mock.patch("automations.nds_metrics.owner_churn._this_machine", return_value="Lucy 1"), \
                mock.patch("automations.day_orchestrator.mini_control.enqueue") as enq:
            OL.hand_off({"bundle": "morning", "day": MON.isoformat(), "none": "x"}, log=lambda *_a: None)
        (action, args), kw = enq.call_args
        self.assertEqual(action, "rerun")
        self.assertTrue(args.startswith("nds_metrics_probe --owner-leaders-deliver b64:"))
        self.assertEqual(kw["machine"], "Lucy 2")


class Deliver(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        p = mock.patch("automations.text_bundles.config.ROOT", self.tmp / "bundles")
        p.start()
        self.addCleanup(p.stop)
        owners = [{"label": "Alpha Owner", "reps": [{"rep": "Ann One", "customers": 5, "lines": 9, "revenue": 900.0}]},
                  {"label": "Beta Owner", "reps": [{"rep": "Cy Three", "customers": 1, "lines": 1, "revenue": 213.0}]}]
        self.payload = dict(OL.to_payload(owners, dt.date(2026, 12, 7), dt.date(2026, 12, 13), MON),
                            bundle="morning")
        self.pngs = []
        for i in range(2):
            f = self.tmp / ("p%d.png" % i)
            from PIL import Image
            Image.new("RGB", (40, 30), "white").save(f)
            self.pngs.append(f)

    def test_a_page_per_owner_into_the_bundle(self):
        from automations.text_bundles import store as BS
        with mock.patch.object(OL, "draw", return_value=self.pngs):
            self.assertEqual(OL.deliver(self.payload, log=lambda *_a: None), 0)
        got = BS.parts("morning", MON)["owner_leaders"]
        self.assertEqual(got["text"].split("\n"), ["Team Leaderboard — Alpha Owner", "Team Leaderboard — Beta Owner"])
        self.assertEqual(len(got["images"]), 2)
        from automations.text_bundles import run as TR
        heads = [p[0] for p in TR.assemble("morning", MON)[0]]
        self.assertEqual(heads, ["Team Leaderboard — Alpha Owner", "Team Leaderboard — Beta Owner"])

    def test_none_dry_and_preview_never_drop(self):
        from automations.text_bundles import store as BS
        with mock.patch.object(OL, "draw", return_value=self.pngs), \
                mock.patch("automations.shared.preview_tab.upload") as up:
            OL.deliver(dict(self.payload, dry=True), log=lambda *_a: None)
            OL.deliver(dict(self.payload, preview=True), log=lambda *_a: None)
        self.assertNotIn("owner_leaders", BS.parts("morning", MON))
        self.assertTrue(str(up.call_args[0][0]).endswith(" preview.pdf"))
        OL.deliver({"bundle": "morning", "day": MON.isoformat(), "none": "export down"}, log=lambda *_a: None)
        self.assertTrue(BS.is_none("morning", OL.BUNDLE_PART, MON))       # the PDF stops waiting for it

    def test_a_failed_read_tells_the_bundle(self):
        with mock.patch.object(OL, "read", side_effect=RuntimeError("tableau down")), \
                mock.patch.object(OL, "hand_off") as ho:
            with self.assertRaises(RuntimeError):
                OL.run(["Alpha Owner"], today=MON, log=lambda *_a: None, bundle="morning")
        self.assertIn("tableau down", ho.call_args[0][0]["none"])


class Wiring(unittest.TestCase):
    def test_probe_routes_both_flags(self):
        from automations.nds_metrics import probe
        with mock.patch.object(OL, "deliver_entry", return_value=0) as de, \
                mock.patch.object(OL, "entry", return_value=0) as en:
            probe._entry(["--owner-leaders-deliver", "b64:xx"])
            probe._entry(["--owner-leaders", "Alpha Owner", "--bundle", "morning"])
        de.assert_called_once()
        en.assert_called_once()

    def test_scheduled_on_lucy1_for_the_three_owners_and_a_page_each(self):
        from automations.day_orchestrator import registry
        from automations.text_bundles import config as C
        cfg = registry.load_config()
        r = cfg.reports["owner_leaders_pdf"] if hasattr(cfg, "reports") else None
        raw = json.loads(Path(registry.__file__).with_name("schedule_config.json").read_text())["reports"]
        e = raw["owner_leaders_pdf"]
        self.assertEqual(e["machine"], "Lucy 1")
        self.assertEqual(e["base_args"][:2], ["--owner-leaders", "Khalil Mansour;Colten Wright;Jairo Ruiz"])
        self.assertTrue(e["on_scheduler"])
        self.assertIsNotNone(r)
        ids = [p[0] for p in C.BUNDLES["morning"]["parts"]]
        self.assertEqual(ids.index("owner_leaders"), ids.index("team_leaderboard") + 1)
        self.assertIn(("morning", "owner_leaders"), C.PAGE_PER_IMAGE)


if __name__ == "__main__":
    unittest.main()
