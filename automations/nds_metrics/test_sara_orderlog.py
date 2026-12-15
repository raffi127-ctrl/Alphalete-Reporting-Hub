"""The SaraPlus stand-in for a day Tableau is down (sara_orderlog). No network; made-up people.

  python -m unittest automations.nds_metrics.test_sara_orderlog
"""
import csv
import datetime as dt
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.nds_metrics import run as R
from automations.nds_metrics import sara_fill
from automations.nds_metrics import sara_orderlog as SO

D = dt.date
TODAY = D(2026, 12, 15)
HEADER = ["Owner & Office", "Rep", "rep.Rep Number", "sp.Order Date (copy)", "Customer Name", "sp.SPM Number",
          "Product Type (Broken Out)", "spe.Name", "spe.TN", "spe.TN Type", "spe.Wireless Type", "Device Description",
          "Wireless Installment Plan", "Package", "DTR Status", "spe.Status", "DTR Active Date", "spe.dtr Posted Date",
          "Status Date", "IF/OOF", "Auto Bill Pay", "cl.DD Date", "Rep Tier Bonus Status", "Measure Names", "Measure Values"]
OWNER = "CARLOS HIDALGO TX [office]"


def row(order, tn, dtr="Confirmed", spe="Shipped", sold="12/10/2026", line="", act="", prod="WIRELESS", owner=OWNER, dd=""):
    one = [owner, "Ana Maria Lopez", "111", sold, "Pat Doe", order, prod, line or "SPE-%s-%s" % (order, tn), tn, "Port",
           "Phone", "iPhone 18 - 256GB - Black", "Pending", "AT&T Premium 2.0", dtr, spe, act, act, "", "IF", "", dd, "",
           "Unit Count", "1"]
    return [one, one[:-2] + ["Sales (All) (1)", "1"]]


def feed(order, tn, status, sold="12/10/2026", idx="1", rep="Ana Maria Lopez", device="iPhone 18 - 256GB - Black",
         plan="AT&T Extra 2.0", kind="Port"):
    return {"order_id": order, "customer": "Pat Doe", "order_date": sold, "salesperson": rep, "order_status": "",
            "line_idx": idx, "line_type": kind, "device_type": "Smartphone", "tn": tn, "device": device, "plan": plan,
            "line_status": status, "ship_date": "", "delivered": "", "port_status": ""}


class Rebuild(unittest.TestCase):
    def make(self, rows, lines, act=None, dead=None, **kw):
        header, out, c = SO.rebuild(HEADER, [r for pair in rows for r in pair], lines, act or {}, dead or {}, **kw)
        self.assertEqual(header, HEADER + [sara_fill.SOURCE_COL])
        self.assertTrue(all(len(r) == len(header) for r in out))
        unit = [r for r in out if r[HEADER.index("Measure Names")] == "Unit Count"]
        self.assertEqual(len(out), 2 * len(unit))
        return [dict(zip(header, r)) for r in unit], c

    def test_active_on_saraplus_is_posted_on_its_day(self):
        got, c = self.make([row("DSI1", "2145550101")], [feed("DSI1", "2145550101", "Active")], act={0: D(2026, 12, 13)})
        self.assertEqual((got[0]["DTR Status"], got[0]["DTR Active Date"], got[0]["spe.Status"]), ("Posted", "12/13/2026", "Active"))
        self.assertEqual((c["activated"], got[0]["Active Source"]), (1, "SaraPlus"))

    def test_att_posting_stands(self):
        got, _c = self.make([row("DSI1", "2145550101", "Posted", "Active", act="12/11/26")],
                            [feed("DSI1", "2145550101", "Active")], act={0: D(2026, 12, 13)})
        self.assertEqual((got[0]["DTR Active Date"], got[0]["Active Source"]), ("12/11/26", ""))

    def test_disconnected_after_posting(self):
        got, c = self.make([row("DSI1", "2145550101", "Posted", "Active", act="11/20/26")],
                           [feed("DSI1", "2145550101", "Disconnected")], dead={0: D(2026, 12, 12)})
        self.assertEqual((got[0]["DTR Status"], got[0]["Status Date"], got[0]["DTR Active Date"]),
                         ("Disconnected", "12/12/2026", "11/20/26"))
        self.assertEqual(c["disconnected"], 1)

    def test_cancelled_before_posting_and_dead_stays_dead(self):
        got, c = self.make([row("DSI1", "2145550101"), row("DSI2", "2145550102", "Canceled", "Cancelled")],
                           [feed("DSI1", "2145550101", "Cancelled"), feed("DSI2", "2145550102", "Active")],
                           act={1: D(2026, 12, 13)}, dead={0: D(2026, 12, 13)})
        self.assertEqual([g["DTR Status"] for g in got], ["Canceled", "Canceled"])
        self.assertEqual((c["canceled"], c["activated"]), (1, 0))

    def test_a_line_sold_since_is_added_once_per_measure(self):
        got, c = self.make([row("DSI1", "2145550101", sold="12/13/2026")],
                           [feed("DSI1", "2145550101", "Shipped", sold="12/13/2026"),
                            feed("DSI9", "2145550109", "Port Approved", sold="12/14/2026", rep="ANA LOPEZ"),
                            feed("DSI9", "", "", sold="12/14/2026", idx="2", device="BYOD", plan="AT&T Value 2.0")],
                           footprint=lambda login, day: "IF" if day == D(2026, 12, 14) else "OOF")
        new = [g for g in got if g["sp.SPM Number"] == "DSI9"]
        self.assertEqual((len(got), len(new), c["sold since"]), (3, 2, 2))
        self.assertEqual({g["Rep"] for g in new}, {"Ana Maria Lopez"})            # the export's spelling
        self.assertEqual({(g["IF/OOF"], g["sp.Order Date (copy)"], g["rep.Rep Number"]) for g in new}, {("IF", "12/14/2026", "111")})
        self.assertEqual(sorted(g["Device Description"] for g in new), ["BYOD", "iPhone 18 - 256GB - Black"])
        self.assertEqual(len({g["spe.Name"] for g in new}), 2)                    # each its own line

    def test_older_orders_tableau_never_had_stay_out(self):
        got, c = self.make([row("DSI1", "2145550101", sold="12/13/2026")],
                           [feed("DSI1", "2145550101", "Shipped", sold="12/13/2026"), feed("DSI5", "2145550105", "Shipped", sold="12/08/2026")])
        self.assertEqual((len(got), c["older, never on Tableau's log (left out)"]), (1, 1))

    def test_numbers(self):
        # an SPM order SaraPlus files under its own id; a number not given yet when Tableau pulled
        rows = row("SPM7", "2145550107") + row("DSI2", "")
        sh = SO._Sheet(HEADER)
        hit, new = SO.pair(sh, rows, [feed("DSI70", "2145550107", "Active"), feed("DSI2", "2145550102", "Shipped")])
        self.assertEqual((hit, new), ({0: 0, 1: 0, 2: 1, 3: 1}, []))
        # the same number on a newer order is another sale, never the old row's status
        rows = row("DSI1", "2145550101", "Canceled", "Cancelled")
        hit, new = SO.pair(sh, rows, [feed("DSI1", "2145550199", "Cancelled"), feed("DSI8", "2145550101", "Active")])
        self.assertEqual((hit, new), ({0: 0, 1: 0}, [1]))

    def test_other_owners_are_left_out(self):
        got, _c = self.make([row("DSI1", "2145550101"), row("DSI4", "2145550104", owner="SOMEONE ELSE")], [feed("DSI1", "2145550101", "Shipped")])
        self.assertEqual([g["sp.SPM Number"] for g in got], ["DSI1"])

    def test_internet_air_comes_off_the_order_history(self):
        air = [{"order_id": "DSI6", "rep": "Ana Lopez", "order_date": "12/14/2026", "customer": "Sam Poe", "status": "Scheduled",
                "installed": None, "canceled": None, "abp": "Y"},
               {"order_id": "DSI3", "rep": "Ana Lopez", "order_date": "12/09/2026", "customer": "Lee Roe", "status": "Active",
                "installed": D(2026, 12, 12), "canceled": None, "abp": "Y"}]
        got, c = self.make([row("DSI1", "2145550101", sold="12/13/2026"), row("DSI3", "", "Confirmed", "Scheduled", prod="AIR")],
                           [feed("DSI1", "2145550101", "Shipped", sold="12/13/2026")], air=air)
        by = {g["sp.SPM Number"]: g for g in got}
        self.assertEqual((by["DSI3"]["DTR Status"], by["DSI3"]["DTR Active Date"]), ("Posted", "12/12/2026"))
        self.assertEqual((by["DSI6"]["Product Type (Broken Out)"], by["DSI6"]["Auto Bill Pay"]), ("AIR", "Y"))
        self.assertEqual((c["Air sold since"], c["Air activated"]), (1, 1))


class LateOrders(unittest.TestCase):
    """Tableau's own export can stop short of the night before (12/15/2026: 5 of Monday's 6 orders)."""
    MON = "12/14/2026"

    def late(self, rows, lines, act=None):
        said = []
        got = SO.late_orders(HEADER, [r for pair in rows for r in pair], lines, act or {}, {}, TODAY, log=said.append)
        self.assertTrue(all(len(r) == len(HEADER) + 1 and r[-1] == SO.LATE for r in got))
        return [dict(zip(HEADER, r)) for r in got if r[HEADER.index("Measure Names")] == "Unit Count"], " ".join(said)

    def test_the_order_is_added_and_the_ones_tableau_has_are_not(self):
        got, said = self.late([row("DSI1", "2145550101", sold=self.MON)],
                              [feed("DSI1", "2145550101", "Active", sold=self.MON),
                               feed("DSI2", "2145550102", "Active", sold=self.MON, device="BYOD"),
                               feed("DSI2", "", "", sold=self.MON, idx="2", device="BYOD")], act={1: D(2026, 12, 14)})
        self.assertEqual([g["sp.SPM Number"] for g in got], ["DSI2", "DSI2"])
        self.assertEqual(sorted(g["DTR Status"] for g in got), ["", "Posted"])
        self.assertIn("does not have order DSI2 yet: 2 line(s)", said)

    def test_nothing_to_add_on_a_normal_morning(self):
        got, said = self.late([row("DSI1", "2145550101", sold=self.MON)], [feed("DSI1", "2145550101", "Shipped", sold=self.MON)])
        self.assertEqual((got, said), ([], ""))

    def test_an_afternoon_export_with_todays_sales_still_gets_mondays(self):
        got, _said = self.late([row("DSI1", "2145550101", sold=self.MON), row("DSI7", "2145550107", sold="12/15/2026")],
                               [feed("DSI1", "2145550101", "Shipped", sold=self.MON), feed("DSI2", "2145550102", "Shipped", sold=self.MON)])
        self.assertEqual([g["sp.SPM Number"] for g in got], ["DSI2"])

    def test_an_older_order_tableau_never_had_stays_out(self):
        got, _said = self.late([row("DSI1", "2145550101", sold=self.MON)], [feed("DSI2", "2145550102", "Shipped", sold="12/11/2026")])
        self.assertEqual(got, [])

    def test_one_that_may_be_there_under_another_id_is_left_alone(self):
        # SPM orders: Tableau's id is not SaraPlus's, and no number is on it yet to tell them apart
        same = [row("SPM9", "", sold=self.MON)]
        got, said = self.late(same, [feed("DSI2", "2145550102", "Shipped", sold=self.MON)])
        self.assertEqual(got, [])
        self.assertIn("may be on Tableau under another id", said)
        got, _said = self.late(same, [feed("DSI2", "2145550102", "Shipped", sold=self.MON), feed("DSI2", "2145550103", "Shipped", sold=self.MON, idx="2")])
        self.assertEqual(len(got), 2)                     # two lines there, one here: not the same sale

    def test_a_normal_morning_reads_nothing_else(self):
        from automations.nds_metrics import wireless_pull as WP
        rows = row("DSI1", "2145550101", sold=self.MON)
        lines = [feed("DSI1", "2145550101", "Shipped", sold=self.MON), feed("DSI0", "2145550100", "Active", sold="12/02/2026"),
                 feed("DSI8", "2145550108", "Shipped", sold="12/15/2026")]                 # an old one, and today's
        with mock.patch.object(WP, "cached", return_value=Path("x")), mock.patch.object(SO, "feed", return_value=lines), \
                mock.patch.object(SO, "ledger") as ledger, mock.patch.object(SO, "footprints") as prints:
            self.assertEqual(SO.late_for(HEADER, rows, TODAY, log=lambda *_a: None), [])
            ledger.assert_not_called()
            prints.assert_not_called()
            ledger.return_value, prints.return_value = ({}, {}), (lambda login, day: "IF")
            lines.append(feed("DSI2", "2145550102", "Shipped", sold=self.MON))
            got = SO.late_for(HEADER, rows, TODAY, log=lambda *_a: None)
            self.assertEqual({r[HEADER.index("sp.SPM Number")] for r in got}, {"DSI2"})

    def test_the_days_file_gets_them_and_the_raw_copy_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / ("nds_orderlog_%s.csv" % TODAY)
            with open(p, "w", newline="") as f:
                csv.writer(f).writerows([HEADER] + row("DSI1", "2145550101", sold=self.MON))
            extra = [["x"] * len(HEADER) + [SO.LATE]]
            with mock.patch.object(SO, "late_for", return_value=extra):
                n = sara_fill.fill_file(p, TODAY, log=lambda *_a: None, sara={("DSI1", "2145550101"): D(2026, 12, 14)}, disc_days={})
            self.assertEqual(n, 1)
            h, rows = SO._read(p)
            self.assertEqual((h, len(rows)), (HEADER, 2))                      # read back as Tableau sent it
            self.assertIn(SO.LATE, p.read_text())
            self.assertNotIn(SO.LATE, sara_fill.raw_path(p).read_text())


class Days(unittest.TestCase):
    def test_activation_never_before_the_sale(self):
        lines = [feed("DSI1", "2145550101", "Active", sold="12/14/2026"), feed("DSI2", "2145550102", "Active", sold="12/14/2026"),
                 feed("DSI3", "2145550103", "Cancelled", sold="12/01/2026")]
        state = {"2145550101": {"order_id": "DSI1", "first_active": "2026-12-15", "src": "live"},
                 "2145550102": {"order_id": "DSI0", "first_active": "2026-11-02", "src": "order"},
                 "2145550103": {"order_id": "DSI3", "first_dead": "2026-12-15"}}
        with mock.patch("automations.nds_metrics.line_revenue.replay", return_value=(state, TODAY, lines)), \
                mock.patch("automations.nds_metrics.line_revenue.cached_feeds", return_value=[]), \
                mock.patch.object(SO, "soh", return_value=({}, [])):
            act, dead = SO.ledger(TODAY, lines, log=lambda *_a: None)
        self.assertEqual(act, {0: D(2026, 12, 14)})           # the lag ran past the sale day; the old order's day is not this line's
        self.assertEqual(dead, {2: D(2026, 12, 13)})


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for mod in (SO, R):
            p = mock.patch.object(mod, "OUT_DIR", self.tmp)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(os.environ.pop, SO.ENV, None)

    def test_base_is_the_newest_real_export(self):
        for name in ("nds_orderlog_2026-12-12.csv", "nds_orderlog_2026-12-13.csv", "nds_raw_orderlog_2026-12-13.csv",
                     "nds_orderlog_2026-12-14.csv"):
            (self.tmp / name).write_text("x" * 6000)
        SO.mark_path(D(2026, 12, 14)).write_text("{}")                       # that day was a stand-in itself
        self.assertEqual(SO.base_export(TODAY), (D(2026, 12, 13), self.tmp / "nds_raw_orderlog_2026-12-13.csv"))

    def test_only_a_from_sara_run_reads_the_stand_in(self):
        SO.day_path(TODAY).write_text("Rep,a,b,c,d,e,f\n" + "x" * 600)
        SO.mark_path(TODAY).write_text("{}")
        os.environ[SO.ENV] = "1"
        self.assertEqual(R.pull(TODAY, log=lambda *_a: None), SO.day_path(TODAY))
        del os.environ[SO.ENV]
        with mock.patch("automations.shared.tableau_patchright.tableau_session", side_effect=RuntimeError("down")), \
                self.assertRaises(RuntimeError):
            R.pull(TODAY, log=lambda *_a: None)
        self.assertTrue(SO.day_path(TODAY).exists() and SO.is_standin(TODAY))     # still there for the next from-sara run

    def test_build_never_writes_over_tableau(self):
        SO.day_path(TODAY).write_text("real")
        with self.assertRaises(RuntimeError):
            SO.build(TODAY, log=lambda *_a: None)


class Words(unittest.TestCase):
    def tearDown(self):
        os.environ.pop(SO.ENV, None)

    def test_pictures_and_captions_name_the_source(self):
        text = "x (Tableau's order log). Order log pulled 12/15 6:10am."
        self.assertEqual(SO.words(text), text)
        self.assertEqual(R.source_for("activation_by_team"), "Tableau")
        os.environ[SO.ENV] = "1"
        self.assertEqual(SO.words(text), "x (SaraPlus, Tableau is down). SaraPlus pulled 12/15 6:10am.")
        self.assertEqual(R.source_for("activation_by_team"), "Sara (Tableau is down)")
        self.assertEqual(R.source_for("revenue_board"), "Sara (Tableau is down)")
        self.assertEqual(R.source_for("activation_by_week"), "Sara")
        self.assertIsNone(R.source_for("team_tree"))


class OfficeChurnTable(unittest.TestCase):
    """His own Wireless Churn row: the NDS CHURN box's counts by Tableau's buckets, on a SaraPlus morning only."""

    def tearDown(self):
        os.environ.pop(SO.ENV, None)

    def test_counts_and_title(self):
        from automations.nds_metrics import owner_churn as OC
        rows = (row("DSI1", "2145550101", "Posted", "Active", act="12/01/26") + row("DSI2", "2145550102", "Disconnected", "Disconnected", act="12/02/26")
                + row("DSI3", "2145550103", "Posted", "Active", act="10/30/26") + row("DSI4", "2145550104", "Shipped", "Shipped"))
        unit = [r for r in rows if r[-2] == "Unit Count"]
        got = {}
        with mock.patch("automations.b2b_metrics.rep_boards._capture_board", side_effect=lambda html, out, width: got.update(html=html) or out):
            OC.office_picture(HEADER, unit, TODAY, Path("x.png"), log=got.setdefault("log", []).append)
        self.assertIn("WIRELESS CHURN — OUR OFFICE — DECEMBER 15, 2026 (SARAPLUS)", got["html"])
        self.assertIn("NON-BYOD off the order log: 0-30 Day 1/2  30 Day 0/1  60 Day 0/0  90 Day 0/0", got["log"][0])
        self.assertNotIn("OWNERS", got["html"])

    def test_only_on_a_saraplus_morning(self):
        self.assertNotIn("office_churn", [s[0] for s in R.thread_sections()])
        os.environ[SO.ENV] = "1"
        self.assertIn("office_churn", [s[0] for s in R.thread_sections()])


class Thread(unittest.TestCase):
    """The SaraPlus thread says what it is; Tableau's copies post again under it, nothing deleted."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.client = mock.Mock()
        self.client.chat_postMessage.return_value = {"ts": "1.1"}
        self.texts = []
        for p in (mock.patch.object(R, "OUT_DIR", self.tmp), mock.patch.object(R, "POST_GAP_SECONDS", 0),
                  mock.patch("automations.shared.slack_metrics_post._client", return_value=self.client),
                  mock.patch("automations.shared.slack_metrics_post.pin_message"),
                  mock.patch.object(R, "_text_section", side_effect=lambda sid, *a, **k: self.texts.append(sid) or True),
                  mock.patch("automations.text_bundles.store.reopen", return_value="reopened")):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(os.environ.pop, SO.ENV, None)
        self.pics = {s: self.tmp / (s + ".png") for s in ("day_board", "revenue_board", "activation_by_team", "top_reps")}
        for p in self.pics.values():
            p.write_text("x")

    def posted(self):
        return [c.kwargs["initial_comment"] for c in self.client.files_upload_v2.call_args_list]

    def test_sara_then_tableau(self):
        os.environ[SO.ENV] = "1"
        first = {k: v for k, v in self.pics.items() if k != "top_reps"}
        R.post_thread(first, TODAY, log=lambda *_a: None)
        intro = self.client.chat_postMessage.call_args_list[1].kwargs["text"]
        self.assertIn("Tableau is down this morning", intro)
        self.assertIn("NDS Top 50 Reps", intro.split("Waiting on Tableau")[1])
        self.assertNotIn("NDS Rep Tiered Ranking", intro.split("Waiting on Tableau")[0])
        self.assertIn("Source: Sara (Tableau is down)", self.posted()[1])
        state = json.loads(R._state_path(TODAY).read_text())
        self.assertEqual(sorted(state["from_sara"]), ["activation_by_team", "revenue_board"])
        self.assertEqual(sorted(self.texts), ["activation_by_team", "revenue_board"])

        del os.environ[SO.ENV]
        self.client.files_upload_v2.reset_mock()
        self.texts.clear()
        R.post_thread(self.pics, TODAY, log=lambda *_a: None)
        self.assertEqual([p.split("*")[1] for p in self.posted()],
                         ["NDS Revenue Board", "NDS Activation Rate by Week Ending — by Team", "NDS Top 50 Reps"])
        self.assertIn("Tableau is back", self.client.chat_postMessage.call_args_list[-1].kwargs["text"])
        self.assertEqual(sorted(self.texts), ["activation_by_team", "revenue_board"])
        self.client.chat_delete.assert_not_called()

        self.client.files_upload_v2.reset_mock()                # and only once
        R.post_thread(self.pics, TODAY, log=lambda *_a: None)
        self.assertEqual(self.posted(), [])

        # a board put right again later the same day: one line says why, then the board
        said = self.client.chat_postMessage.call_count
        R.post_thread({"revenue_board": self.pics["revenue_board"]}, TODAY, log=lambda *_a: None, force=True, say="It was missing an order.")
        self.assertEqual(self.client.chat_postMessage.call_count, said + 1)
        self.assertEqual(self.client.chat_postMessage.call_args.kwargs["text"], "*It was missing an order.*")
        self.assertEqual([p.split("*")[1] for p in self.posted()], ["NDS Revenue Board"])
        R.post_thread({}, TODAY, log=lambda *_a: None, say="Nothing to show.")        # nothing built, nothing said
        self.assertEqual(self.client.chat_postMessage.call_count, said + 1)


if __name__ == "__main__":
    unittest.main()
