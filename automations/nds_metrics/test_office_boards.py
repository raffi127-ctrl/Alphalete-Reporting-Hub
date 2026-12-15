"""office_boards: the NDS Metrics activation + churn boards for another NDS office (Carlos 2026-12-15: "i want another
office to use similar reports to these"). Made-up people, no Chrome, no Tableau, no Slack.

  python -m unittest automations.nds_metrics.test_office_boards
"""
import csv
import datetime as dt
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.b2b_metrics import rep_boards as RB
from automations.nds_churn import comp
from automations.nds_metrics import office_boards as OB

DAY = dt.date(2026, 12, 15)                    # a Tuesday
HDR = ["Owner & Office", "Rep", "Customer Name", "sp.Order Date (copy)", "DTR Status", "spe.Status",
       "Product Type (Broken Out)", "sp.SPM Number", "spe.Name", "spe.dtr Posted Date", "Status Date", "spe.TN Type",
       "Device Description", "spe.Account BAN", "IF/OOF", "Measure Names"]
NORTH = "NORA NORTH\r [north sales, inc.]"
SOUTH = "SAM SOUTH TX\r [south sales, inc.]"
NEW_PHONE, OWN_PHONE = "iPhone 18 Pro - 256GB - Black", "BYOD"


def line(n, owner, rep, sold, dtr, spe="", posted="", gone="", device=NEW_PHONE, prod="WIRELESS", customer="PAT P"):
    """One phone line, twice: the export has a row per measure."""
    return [[owner, rep, customer, sold, dtr, spe or dtr, prod, "SPM%d" % n, "SPE%d" % n, posted, gone or posted, "Port",
             device, "BAN%d" % n, "OOF", m] for m in ("Sales (All)", "Unit Count")]


def rows():
    out = [HDR]
    out += line(1, NORTH, "Ana A", "12/1/2026", "Posted", posted="12/3/2026")
    out += line(2, NORTH, "Ana A", "12/1/2026", "Disconnected", posted="12/3/2026", gone="12/13/2026", customer="LEE L")
    out += line(3, NORTH, "Ben B", "12/9/2026", "Shipped")
    out += line(4, NORTH, "Ben B", "12/9/2026", "Confirmed", spe="Active")          # live in SaraPlus, not posted yet
    out += line(5, NORTH, "Ben B", "12/2/2026", "Posted", posted="12/4/2026", device=OWN_PHONE)
    out += line(6, NORTH, "Ben B", "12/2/2026", "Canceled")
    out += line(7, SOUTH, "Cat C", "12/2/2026", "Posted", posted="12/4/2026")
    return out


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.csv = self.dir / "export.csv"
        with open(self.csv, "w", newline="") as f:
            csv.writer(f).writerows(rows())
        self.said = []

        def shot(page, out, width=0):              # what would have gone to Chrome
            Path(out).write_bytes(b"png")
            Path(out).with_suffix(".html").write_text(page, encoding="utf-8")
            return Path(out)
        p = mock.patch.object(RB, "_capture_board", side_effect=shot)
        p.start()
        self.addCleanup(p.stop)

    def log(self, m):
        self.said.append(str(m))

    def page(self, name):
        return (self.dir / (name + ".html")).read_text(encoding="utf-8")

    def make(self, owner="Nora North", **kw):
        return OB.build(owner, DAY, self.dir, path=self.csv, log=self.log, **kw)


class Boards(Case):
    def test_one_office_all_its_reps_nobody_elses(self):
        made, bad = self.make()
        self.assertEqual(bad, [])
        self.assertEqual([p.name for p in made],
                         ["activation_by_rep.png", "activation_by_week.png", "customer_churn.png", "churn_by_rep.png"])
        for name in ("activation_by_rep", "customer_churn", "churn_by_rep"):
            self.assertIn("NORA NORTH", self.page(name))
            self.assertNotIn("Cat C", self.page(name))
            self.assertNotIn("Carlos", self.page(name))

    def test_activation_counts_a_line_saraplus_shows_active(self):
        self.make()
        page = self.page("activation_by_rep")
        self.assertIn("(4/6)", page)                  # posted 3 (one later disconnected) + the Active one, of 6 sold
        self.assertIn("(2/4)", page)                  # Ben B

    def test_churn_goes_by_activation_date_and_splits_byod(self):
        self.make()
        page = self.page("churn_by_rep")
        self.assertIn("(1/2)", page)                  # Non-BYOD: Ana's two posted lines, one gone
        self.assertIn("(0/1)", page)                  # BYOD: Ben's
        churn = self.page("customer_churn")
        self.assertIn("NON-BYOD — 1 of 2 disconnected = 50.00%", churn)
        self.assertIn("LEE L", churn)
        self.assertIn('class="new"', churn)           # gone two days ago: rose

    def test_an_owner_who_is_not_there_names_who_is(self):
        with self.assertRaises(RuntimeError) as e:
            self.make("Wes West")
        self.assertIn("NORA NORTH; SAM SOUTH TX", str(e.exception))

    def test_the_owners_tables(self):
        made, bad = self.make(owners=["Nora North", "Sam South"])
        self.assertEqual(bad, [])
        self.assertEqual([p.name for p in made][-2:], ["owners_activation.png", "owners_churn.png"])
        page = self.page("owners_churn")
        self.assertIn("Sam South", page)
        self.assertIn("(1/3)", page)                  # Nora, Non-BYOD + BYOD

    def test_one_bad_board_never_costs_the_rest(self):
        with mock.patch.object(OB, "churn_by_rep", side_effect=ValueError("boom")):
            made, bad = self.make()
        self.assertEqual(len(made), 3)
        self.assertEqual(len(bad), 1)
        self.assertIn("boom", bad[0])


class Tiers(Case):
    """The payout charts are dollars off ONE office's Churn Notice."""

    def test_left_out_when_the_notice_is_not_known(self):
        self.make(owners=["Nora North"])
        self.assertNotIn("$", self.page("customer_churn"))
        self.assertNotIn("$", self.page("owners_churn"))

    def test_the_offices_own_and_carloss_comes_back(self):
        before = dict(comp.NOTICE)
        self.make(owners=["Nora North"], tiers=("2-2", "1-1"))
        for name in ("customer_churn", "owners_churn"):
            self.assertIn("paid at 90-day Tier 2", self.page(name))
            self.assertIn("paid at 90-day Tier 1", self.page(name))
            self.assertIn("now", self.page(name))
        self.assertEqual(comp.NOTICE, before)

    def test_reading_the_flag(self):
        self.assertEqual(OB.parse_tiers("3-3, 4-3"), ("3-3", "4-3"))
        self.assertIsNone(OB.parse_tiers(None))
        for wrong in ("3-3", "3,4", "5-1,3-3"):
            with self.assertRaises(ValueError):
                OB.parse_tiers(wrong)


class Check(Case):
    def test_asks_the_view_about_this_office(self):
        from automations.nds_churn import run as NR
        was = (NR.VIEW_OWNER, NR.OUT_DIR)

        def view(today, log=print, fresh=False):
            self.assertEqual(NR.VIEW_OWNER, "Nora North")
            return {"disc": 1, "base": self.base, "reps": 2, "detail": {}}
        with mock.patch.object(NR, "view_counts", side_effect=view):
            self.base = 3
            self.assertEqual(self.make(with_check=True)[1], [])
            self.base = 30
            self.assertIn("don't post it", self.make(with_check=True)[1][0])
        self.assertEqual((NR.VIEW_OWNER, NR.OUT_DIR), was)


class SaraPlus(Case):
    SOH = ["User Name", "Order ID", "Order Date", "Wireless Status", "Wireless Active Date", "Wireless Line Count"]

    def files(self, day=DAY):
        with open(self.dir / ("nds_soh_%s.csv" % DAY), "w", newline="") as f:
            csv.writer(f).writerows([self.SOH,
                                     ["Ana A", "DSI1", "12/8/2026", "Active", "12/10/2026", "2"],
                                     ["Ben B", "DSI2", "11/3/2026", "Shipped", "", "1"]])
        tr = lambda cells: "<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in cells)      # noqa: E731
        order = ["", "PAT P", "214-555-0100", "DSI1", "12/08/2026", "99-1", "BAN1", "2", "Ana A", "1D2D", "NORA NORTH",
                 "NORTH SALES", "Dealer", "D1", "Approved", "x"]
        heads = ["", "Customer Name", "Contact Phone", "Order Number", "Order Date", "Wireless Order Number",
                 "Wireless Account Number", "Lines", "Salesperson", "ICD Company ID", "ICD Owner", "Employer",
                 "Dealer Name", "Dealer Code", "Order Status", "Submitted"]
        line_heads = ["", "Line", "Line Type", "Device Type", "Line Number", "Phone", "Plan", "Line Status",
                      "Est. Shipping Range", "Ship Date", "Delieverd Date", "Port Status"]
        phones = [["1", "port", "Phone", "iPhone 18", "2145550101", "Unlimited", "Active", "", "", "", ""],
                  ["2", "port", "Phone", "iPhone 18", "2145550102", "Unlimited", "Shipped", "", "", "", ""]]
        page = "<table>%s</table>" % "".join(tr(r) for r in [heads, order, line_heads] + phones)
        (self.dir / ("nds_wireless_%s.html" % day)).write_text(page + "<!-- %s -->" % (" " * 2000))

    def board(self):
        return OB.activation_by_week_sara(self.dir, "Nora North", DAY, self.dir, log=self.log)

    def test_counts_by_line_and_keeps_the_whole_office(self):
        self.files()
        with mock.patch("automations.sp_order_log.wireless_lines.load_state", return_value={}):
            self.assertEqual(self.board().name, "activation_by_week_sara.png")
        page = self.page("activation_by_week_sara")
        self.assertIn("(1/2)", page)                  # Ana: one of her two lines is live
        self.assertIn("Ben B", page)                  # six weeks back, still on it
        self.assertIn("Office Total", page)

    def test_yesterdays_grid_is_not_todays(self):
        self.files(day=DAY - dt.timedelta(days=1))
        with mock.patch("automations.sp_order_log.wireless_lines.load_state", return_value={}):
            with self.assertRaises(RuntimeError) as e:
                self.board()
        self.assertIn("no Wireless Dashboard file", str(e.exception))

    def test_both_pulls_have_to_reach_six_whole_weeks(self):
        for day in (DAY + dt.timedelta(days=n) for n in range(7)):
            oldest = day - dt.timedelta(days=day.weekday() + 7 * 6)        # a week with no sale yet pushes one more in
            self.assertGreaterEqual(OB.SARA_DAYS, (day - oldest).days)


class EcoComputer(Case):
    def test_uses_the_login_saved_there_and_never_says_it(self):
        from automations.icd_alerts import config as EC
        saved = self.dir / "ownerville-creds.json"
        saved.write_text(json.dumps({"username": "nora", "password": "pw-nobody-sees"}))
        with mock.patch.object(EC, "OV_CREDS_PATH", saved), mock.patch.dict(os.environ, {}, clear=False):
            for k in ("OWNERVILLE_USERNAME", "OWNERVILLE_PASSWORD"):
                os.environ.pop(k, None)
            OB.use_eco_login(log=self.log)
            self.assertEqual(os.environ["OWNERVILLE_USERNAME"], "nora")
        self.assertNotIn("pw-nobody-sees", " ".join(self.said))


if __name__ == "__main__":
    unittest.main()
