"""Pure-logic tests for charter_uploads. Nothing here opens a browser, calls
Claude, reads a Sheet or sends anything.

    python -m unittest automations.charter_uploads.test_charter_uploads
"""
from __future__ import annotations

import datetime as dt
import unittest
import unittest.mock
from types import SimpleNamespace as P

from automations.charter_uploads import id_mail, id_vision, names, obcl
from automations.charter_uploads import sterling_reports as SR


class NameFits(unittest.TestCase):
    def test_two_surname_card_one_surname_obcl(self):
        # Enriqueta Antuna on the OBCL, "ANTUNA HERNANDEZ" on her permit (12/7).
        self.assertTrue(names.name_fits("Enriqueta", "Antuna",
                                        "ENRIQUETA J", "ANTUNA HERNANDEZ"))

    def test_hyphenated_surname(self):
        self.assertTrue(names.name_fits("Kassidy", "Sebestyen-Eaves",
                                        "KASSIDY MARIE ELIZABETH",
                                        "SEBESTYEN-EAVES"))

    def test_suffix_ignored(self):
        self.assertTrue(names.name_fits("Juan", "Nieves", "JUAN JOSE JR",
                                        "NIEVES"))

    def test_same_surname_other_first_name_refused(self):
        self.assertFalse(names.name_fits("Caden", "Gibson", "TIMOTHY",
                                         "GIBSON"))

    def test_two_people_fit_means_nobody(self):
        people = [P(first="Ana", last="Smith"), P(first="Ana", last="Smith")]
        self.assertIsNone(names.match("ANA", "SMITH", people))


class Crop(unittest.TestCase):
    LICENSE = {"x0": 16, "y0": 3, "x1": 1000, "y1": 501}
    SS_CARD = {"x0": 7, "y0": 510, "x1": 993, "y1": 1000}

    def test_margin_stops_short_of_the_card_below(self):
        # Page 1 of 12/7: license on top, SS card 1% below it.
        _x0, _y0, _x1, y1 = id_vision.padded(self.LICENSE, [self.SS_CARD])
        self.assertLessEqual(y1, 0.510)

    def test_inset_pulls_the_shared_edge_inside_the_card(self):
        _x0, _y0, _x1, y1 = id_vision.padded(self.LICENSE, [self.SS_CARD],
                                             inset=0.015)
        self.assertLess(y1, 0.501)

    def test_no_neighbour_gets_the_full_margin(self):
        _x0, _y0, _x1, y1 = id_vision.padded(self.LICENSE, [])
        self.assertAlmostEqual(y1, 0.501 + 0.035)


class IdMail(unittest.TestCase):
    DAY = dt.date(2026, 12, 7)

    def test_todays_batch(self):
        self.assertTrue(id_mail.is_batch("IDS 12-7-26 .pdf", self.DAY))

    def test_an_old_cohorts_single_id_is_not_the_batch(self):
        self.assertFalse(id_mail.is_batch("GAGE ID 12-2-26 12.22.pdf",
                                          self.DAY))

    def test_needs_a_link_today_and_an_id_subject(self):
        when = dt.datetime(2026, 12, 7, 14, 15)
        body = "see https://link.camscanner.com/9pnR2xGCOv thanks"
        self.assertEqual(id_mail.is_id_mail("IDS 12-7-26 .pdf", when,
                                            self.DAY, body),
                         "https://link.camscanner.com/9pnR2xGCOv")
        self.assertEqual(id_mail.is_id_mail("Lunch order", when, self.DAY,
                                            body), "")
        self.assertEqual(id_mail.is_id_mail("IDS", when - dt.timedelta(days=1),
                                            self.DAY, body), "")


class PickOrder(unittest.TestCase):
    def row(self, **kw):
        base = {"id": "1", "candidate": "Zabka, Airyana Rakel",
                "status": "Archived Order", "result": "Pass",
                "package": "Sterling - Elite", "created": "2026-10-28"}
        base.update(kw)
        return base

    def test_passed_order_wins_over_its_invite(self):
        rows = [self.row(), self.row(id="2", status="Archived Invite",
                                     result="")]
        got, why = SR.pick_order(rows, "Airyana", "Zabka")
        self.assertEqual((got["id"], why), ("1", ""))

    def test_review_is_not_downloaded(self):
        got, why = SR.pick_order([self.row(result="Consider",
                                           status="Completed")],
                                 "Airyana", "Zabka")
        self.assertIsNone(got)
        self.assertIn("Consider", why)

    def test_drug_screen_is_never_the_background_check(self):
        got, _ = SR.pick_order([self.row(package="Drug Screen - 4 Panel",
                                         result="Pass")], "Airyana", "Zabka")
        self.assertIsNone(got)

    def test_someone_else_with_the_surname_is_ignored(self):
        got, why = SR.pick_order([self.row(candidate="Zabka, Maria")],
                                 "Airyana", "Zabka")
        self.assertIsNone(got)
        self.assertIn("no Sterling order", why)


class SearchWaits(unittest.TestCase):
    class Page:
        """Header only on the first two reads, then the data row."""
        def __init__(self, reads):
            self.reads, self.n = reads, 0

        def locator(self, _sel):
            box = unittest.mock.MagicMock()
            return unittest.mock.MagicMock(first=box)

        def get_by_text(self, _pat):
            return unittest.mock.MagicMock()

        def wait_for_timeout(self, _ms):
            pass

        def evaluate(self, _js):
            self.n += 1
            return self.reads[min(self.n, len(self.reads)) - 1]

    HEADER = {"id": "ID", "candidateName": "Candidate Name"}
    ROW = {"id": "1884706580", "candidateName": "Lee, Caitlyn Marie",
           "status": "Archived Order", "result": "Pass",
           "package": "Sterling - Elite", "createdDate": "2026-11-20"}

    def test_header_only_is_not_the_answer(self):
        # Raf's box 12/7: the header loaded first and read as "no order".
        pg = self.Page([[self.HEADER], [self.HEADER], [self.HEADER, self.ROW]])
        rows = SR.search(pg, "Caitlyn Lee", first="Caitlyn", last="Lee")
        self.assertEqual([r["id"] for r in rows], ["1884706580"])

    def test_someone_else_keeps_it_waiting_then_gives_up(self):
        other = dict(self.ROW, candidateName="Wood, Carlos")
        pg = self.Page([[self.HEADER, other]])
        rows = SR.search(pg, "Caitlyn Lee", first="Caitlyn", last="Lee")
        self.assertEqual(pg.n, 20)
        got, why = SR.pick_order(rows, "Caitlyn", "Lee")
        self.assertIsNone(got)


class ObclMerge(unittest.TestCase):
    def test_two_copies_merge(self):
        hdr = ["#", "Start Time", "Name", "Last Name", "Campaign", "Email",
               "Final Status", "BG Status", "ID Uploaded",
               "BG Report Uploaded"]
        values = [
            ["12/7/2026"], hdr,
            ["1", "1:00", "Kassidy ", "Sebestyen-Eaves", "Spectrum",
             "k@x.com", "Showed Up To CR", "", "FALSE", "FALSE"],
            [], ["12/7/2026"], hdr,
            ["2", "12:30", "Kassidy", "Sebestyen-Eaves", "Spectrum",
             "k@x.com", "", "Review", "TRUE", "FALSE"],
            ["3", "12:30", "Jo", "Att", "AT&T", "j@x.com", "Showed Up To CR",
             "Passed", "FALSE", "FALSE"],
        ]
        got = obcl.showed(values)
        self.assertEqual([p.name for p in got], ["Kassidy Sebestyen-Eaves"])
        self.assertEqual(got[0].bg_status, "Review")
        self.assertTrue(got[0].id_done)


class EveryCopy(unittest.TestCase):
    def test_both_charts_get_the_box(self):
        # Kassidy 12/7: in the 12:30 chart AND the 1:00 showed chart; only the
        # top copy was greened and Megan reads the bottom one.
        from automations.headshots import sheet_log
        hdr = ["#", "Start Time", "Name", "Last Name", "Campaign",
               "ID Uploaded"]
        values = [
            ["12/7/2026"], hdr,
            ["1", "12:30", "Kassidy", "Sebestyen-Eaves", "Spectrum", "TRUE"],
            ["2", "12:30", "Jo", "Att", "AT&T", "FALSE"],
            [], ["12/7/2026"], hdr,
            ["3", "1:00", "Kassidy ", "Sebestyen-Eaves", "Spectrum", "FALSE"],
        ]
        self.assertEqual(
            sheet_log.same_person_cells(values, "Kassidy Sebestyen-Eaves",
                                        col_label="ID Uploaded"),
            [(3, 6), (8, 6)])


class GreenRule(unittest.TestCase):
    HDR = ["#", "Name", "Last Name", "Campaign", "Contact Added",
           "BG Status", "ID Uploaded", "BG Report Uploaded", "UID Request"]

    def values(self):
        rows = [["12/7/2026"], self.HDR]
        for i in range(4):
            rows.append([str(i), f"A{i}", f"B{i}", "Spectrum", "FALSE",
                         "Passed", "TRUE" if i % 2 else "FALSE", "FALSE",
                         "RQ" if i == 1 else "FALSE"])
        return rows

    def test_checkbox_columns_by_content(self):
        from automations.shared import obcl_green as G
        # Contact Added, ID Uploaded, BG Report Uploaded; UID Request holds
        # "RQ" text, so it is not a checkbox column.
        self.assertEqual(G.checkbox_columns(self.values()), [5, 7, 8])
        self.assertEqual(G.runs([5, 7, 8]), [(5, 5), (7, 8)])

    def test_rule_is_relative_to_its_own_first_column(self):
        from automations.shared import obcl_green as G
        r = G.rule_for(9, 20, 33, 400)
        self.assertEqual(r["booleanRule"]["condition"]["values"][0]
                         ["userEnteredValue"], "=T1=TRUE")
        self.assertEqual(G._is_ours(r), (20, 33))


class PrivacyRow(unittest.TestCase):
    # Row text read off OwnerVille 12/7.
    def test_signed_reads_uploaded(self):
        from automations.charter_uploads import privacy as PV
        self.assertEqual(PV.classify(
            "8 Privacy Notice PDF, Doc or Image Yes Uploaded Remove"), "signed")

    def test_waiting_is_not_signed(self):
        # "signature" must not read as "signed".
        from automations.charter_uploads import privacy as PV
        self.assertEqual(PV.classify(
            "8 Privacy Notice PDF, Doc or Image Yes Waiting for signature"),
            "waiting")
        self.assertEqual(PV.classify("8 Privacy Notice PDF, Doc or Image Yes"),
                         "unknown")


if __name__ == "__main__":
    unittest.main()
