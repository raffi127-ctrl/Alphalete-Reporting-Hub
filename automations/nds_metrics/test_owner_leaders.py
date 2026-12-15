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


def on_monday(test):
    """store.drop files a part under the CLOCK's day; these tests live on MON (they passed only on 12/14/2026)."""
    from automations.text_bundles import store as BS
    real = BS.drop
    p = mock.patch.object(BS, "drop", lambda *a, **k: real(*a, **{"now": dt.datetime(2026, 12, 14, 6, 0), **k}))
    p.start()
    test.addCleanup(p.stop)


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
        on_monday(self)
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



# ------------------------------------------------- the NDS Metrics thread ----
# Carlos 2026-12-14: "this team leads board can you also send on the nds
# metrics thread now for last week and then every morning".

from automations.nds_metrics import run as R                     # noqa: E402
from automations.nds_metrics.test_tracker_copy import FakeClient  # noqa: E402

TS = "500.1"


def _png(path):
    from PIL import Image
    Image.new("RGB", (40, 30), "white").save(path)
    return path


class ThreadBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for target in (mock.patch.object(R, "OUT_DIR", self.tmp),
                       mock.patch("automations.text_bundles.config.ROOT", self.tmp / "bundles"),
                       mock.patch.object(R.time, "sleep", lambda s: None)):
            target.start()
            self.addCleanup(target.stop)
        self.pngs = [_png(self.tmp / ("owner_leaderboard_%s_2026-12-14.png" % n)) for n in ("alpha", "beta")]
        self.client = FakeClient(history=[{"ts": TS, "text": R.thread_header(MON)}],
                                 replies={TS: [{"ts": TS, "text": R.thread_header(MON)}]})

    def open_thread(self, posted=()):
        R._state_path(MON).write_text(json.dumps({"ts": TS, "posted": list(posted)}))

    def state(self):
        return json.loads(R._state_path(MON).read_text())

    def drawn(self):
        OL.save_manifest(MON, self.pngs, ["Team Leaderboard — Alpha", "Team Leaderboard — Beta"])


class CopyToThread(ThreadBase):
    def test_no_thread_yet_then_not_drawn_yet(self):
        self.drawn()
        self.assertEqual(OL.copy_to_thread(MON, client=self.client), "no-thread")
        self.open_thread()
        OL.manifest_path(MON).unlink()
        self.assertEqual(OL.copy_to_thread(MON, client=self.client), "not-yet")
        self.assertEqual(self.client.uploads, [])

    def test_one_reply_a_picture_per_owner_then_already(self):
        self.open_thread(["team_leaderboard"])
        self.drawn()
        self.assertEqual(OL.copy_to_thread(MON, client=self.client), "posted")
        (up,) = self.client.uploads
        self.assertEqual((up["channel"], up["thread_ts"]), (R.CHANNEL[1], TS))
        self.assertEqual(up["initial_comment"], "\U0001F3C6 *Owners — Team Leaderboards*")
        self.assertEqual([f["filename"] for f in up["file_uploads"]],
                         ["owner_leaderboard_alpha_2026-12-14.png", "owner_leaderboard_beta_2026-12-14.png"])
        self.assertIn(OL.SID, self.state()["posted"])
        self.assertEqual(OL.copy_to_thread(MON, client=self.client), "already")
        self.assertEqual(len(self.client.uploads), 1)

    def test_the_thread_itself_is_the_truth(self):
        # another process posted them (its state copy was overwritten): a
        # reply with their file names counts, even with an empty caption
        self.open_thread()
        self.drawn()
        self.client.replies[TS].append({"ts": "501.0", "text": "",
                                        "files": [{"name": "owner_leaderboard_alpha_2026-12-14.png"}]})
        self.assertEqual(OL.copy_to_thread(MON, client=self.client), "already")
        self.assertEqual(self.client.uploads, [])
        self.assertIn(OL.SID, self.state()["posted"])

    def test_his_own_leaderboard_is_not_theirs(self):
        self.open_thread()
        self.drawn()
        self.client.replies[TS].append({"ts": "501.0", "text": "\U0001F3C6 *NDS Team Leaderboard*",
                                        "files": [{"name": "nds_team_leaderboard.png"}]})
        self.assertEqual(OL.copy_to_thread(MON, client=self.client), "posted")

    def test_dry_run_and_force(self):
        self.open_thread()
        self.drawn()
        self.assertEqual(OL.copy_to_thread(MON, client=self.client, dry_run=True), "would-post")
        self.assertEqual(self.client.uploads, [])
        self.assertEqual(OL.copy_to_thread(MON, client=self.client), "posted")
        self.assertEqual(OL.copy_to_thread(MON, client=self.client, force=True), "posted")
        self.assertEqual(len(self.client.uploads), 2)

    def test_yesterdays_pages_are_never_posted(self):
        self.open_thread()
        OL.save_manifest(dt.date(2026, 12, 13), self.pngs, ["x", "y"])
        OL.manifest_path(dt.date(2026, 12, 13)).rename(OL.manifest_path(MON))
        self.assertEqual(OL.copy_to_thread(MON, client=self.client), "not-yet")


class DeliverToThread(ThreadBase):
    def setUp(self):
        super().setUp()
        on_monday(self)
        owners = [{"label": "Alpha", "reps": [{"rep": "Ann One", "customers": 5, "lines": 9, "revenue": 900.0}]},
                  {"label": "Beta", "reps": [{"rep": "Cy Three", "customers": 1, "lines": 1, "revenue": 213.0}]}]
        self.payload = dict(OL.to_payload(owners, dt.date(2026, 12, 7), dt.date(2026, 12, 13), MON),
                            bundle="morning")
        p = mock.patch("automations.shared.slack_metrics_post._client", return_value=self.client)
        p.start()
        self.addCleanup(p.stop)

    def _deliver(self, **extra):
        with mock.patch.object(OL, "draw", return_value=self.pngs):
            return OL.deliver(dict(self.payload, **extra), log=lambda *_a: None)

    def test_early_morning_pdf_page_and_the_thread_posts_them_later(self):
        from automations.text_bundles import store as BS
        self.assertEqual(self._deliver(), 0)                        # ~6am: no thread yet
        self.assertIn("owner_leaders", BS.parts("morning", MON))
        self.assertEqual(self.client.uploads, [])
        self.assertEqual(OL.todays_pictures(MON), self.pngs)
        self.open_thread()                                          # ~7:30 the thread, at its slot
        with mock.patch("automations.shared.slack_metrics_post.pin_message", lambda *a, **k: None), \
                mock.patch.object(R, "_text_section", lambda *a, **k: True):
            R.post_thread({"team_leaderboard": str(self.tmp / "nds_team_leaderboard.png"),
                           "pct_on_board": str(self.tmp / "pct.png")}, MON, log=lambda *a: None,
                          slot={"owner_leaders"})
        names = [[f["filename"] for f in u["file_uploads"]] for u in self.client.uploads]
        self.assertEqual(names, [["nds_team_leaderboard.png"],
                                 ["owner_leaderboard_alpha_2026-12-14.png",
                                  "owner_leaderboard_beta_2026-12-14.png"],
                                 ["pct.png"]])

    def test_late_pages_post_themselves(self):
        from automations.text_bundles import store as BS
        self.open_thread(["revenue_board"])
        self.assertEqual(self._deliver(), 0)
        self.assertIn("owner_leaders", BS.parts("morning", MON))
        self.assertEqual(len(self.client.uploads), 1)

    def test_thread_only_never_touches_the_pdf(self):
        from automations.text_bundles import store as BS
        self.assertEqual(self._deliver(thread_only=True), 1)        # no thread to post in
        self.open_thread()
        self.assertEqual(self._deliver(thread_only=True), 0)
        self.assertEqual(len(self.client.uploads), 1)
        self.assertNotIn("owner_leaders", BS.parts("morning", MON))
        self._deliver(thread_only=True, none="export down", owners=[])
        self.assertFalse(BS.is_none("morning", OL.BUNDLE_PART, MON))

    def test_a_thread_failure_never_undoes_the_pdf_page(self):
        from automations.text_bundles import store as BS
        self.open_thread()
        with mock.patch.object(OL, "copy_to_thread", side_effect=RuntimeError("slack down")):
            self.assertEqual(self._deliver(), 0)
            self.assertEqual(self._deliver(thread_only=True), 1)
        self.assertIn("owner_leaders", BS.parts("morning", MON))

    def test_dry_and_preview_never_post(self):
        self.open_thread()
        with mock.patch("automations.shared.preview_tab.upload"):
            self._deliver(dry=True)
            self._deliver(preview=True)
        self.assertEqual(self.client.uploads, [])
        self.assertEqual(OL.todays_pictures(MON), [])


class ThreadOnlyRun(unittest.TestCase):
    def test_flag_and_payload(self):
        with mock.patch.object(OL, "read", return_value=(dt.date(2026, 12, 7), dt.date(2026, 12, 13),
                                                         [{"label": "Alpha", "reps": []}], [])), \
                mock.patch.object(OL, "hand_off") as ho:
            OL.entry(["--owner-leaders", "Alpha Owner", "--thread-only"])
        self.assertTrue(ho.call_args[0][0]["thread_only"])

    def test_a_failed_read_never_tells_the_bundle(self):
        with mock.patch.object(OL, "read", side_effect=RuntimeError("tableau down")), \
                mock.patch.object(OL, "hand_off") as ho:
            with self.assertRaises(RuntimeError):
                OL.run(["Alpha Owner"], today=MON, log=lambda *_a: None, thread_only=True)
        ho.assert_not_called()


class Section(unittest.TestCase):
    def test_at_its_slot_after_his_own(self):
        self.assertIn(OL.SID, R.AT_POST_TIME)
        self.assertEqual(R.AT_POST_TIME_COPIER[OL.SID], "owner_leaders")
        self.assertEqual(set(R.AT_POST_TIME_COPIER), R.AT_POST_TIME)
        titles = {s[0]: s[2] for s in R.SECTIONS}
        self.assertEqual(titles[OL.SID], OL.PART_TITLE)
        self.assertNotIn(OL.SID, R.TEXT_SECTIONS)       # the PDF gets it from Lucy 1's hand-off

    def test_only_builds_todays_pictures(self):
        with mock.patch.object(OL, "todays_pictures", return_value=[Path("/x/a.png")]):
            self.assertEqual(R.build_owner_leaders(None, None, MON), [Path("/x/a.png")])
        with mock.patch.object(OL, "todays_pictures", return_value=[]):
            with self.assertRaises(RuntimeError):
                R.build_owner_leaders(None, None, MON)


if __name__ == "__main__":
    unittest.main()
