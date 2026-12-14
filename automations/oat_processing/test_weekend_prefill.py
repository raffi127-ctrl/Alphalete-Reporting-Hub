"""Weekend prefill (Carlos 2026-12-13): in the quiet window the walk reads the
numbers of applicants with none on file and saves them for the next push. It
sends, removes and texts nobody.

Run:  PYTHONPATH=. python -m unittest automations.oat_processing.test_weekend_prefill
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.oat_processing import run as R
from automations.oat_processing import octo_lookup as O
from automations.oat_processing import phone_lookups as PL
from automations.oat_processing.classify import Applicant, Action, Decision
from automations.icd_alerts import resume_push as P

SAT = dt.datetime(2026, 12, 12, 11, 0)     # Saturday, inside the quiet window
MON = dt.datetime(2026, 12, 14, 11, 0)


def _a(phone=""):
    return Applicant(first_name="Pat", last_name="Sample", phone=phone,
                     account="hr@kineticmarketingpartners.com")


class Mode(unittest.TestCase):
    def test_carlos_office_reads_on_the_weekend(self):
        self.assertEqual(P.weekend_mode(True, "11580", SAT)[:2], (False, True))

    def test_other_offices_still_skip(self):
        self.assertIsNone(P.weekend_mode(True, "11280", SAT)[1])

    def test_weekdays_unchanged(self):
        self.assertEqual(P.weekend_mode(True, "11580", MON)[:2], (True, False))


class Walk(unittest.TestCase):
    def test_only_no_number_people_are_worked(self):
        with mock.patch.object(R.config, "PREFILL_ONLY", True):
            self.assertEqual(R._prefill_pass(Decision(Action.SEND_AI, "x"), _a("8175550142")), "prefill_skip")
            self.assertEqual(R._prefill_pass(Decision(Action.REMOVE_DUPLICATE, "x"), _a()), "prefill_skip")
            self.assertEqual(R._prefill_pass(Decision(Action.FLAG_NO_PHONE, "x"), _a()), "")
        self.assertEqual(R._prefill_pass(Decision(Action.SEND_AI, "x"), _a()), "")

    def _flag(self, prefill=True, hit=None):
        d = tempfile.mkdtemp(); csvp = Path(d) / "phone-lookups.csv"
        sent, filled = [], []

        class RD:
            def phone_from_attachment(self, _p):
                return None, "no attachment on the panel"
        with mock.patch.object(R.config, "PREFILL_ONLY", prefill), \
             mock.patch.object(R.config, "AUTOMATE_PHONE_LOOKUP", True), \
             mock.patch.object(R, "_looked_up_number", lambda a: hit), \
             mock.patch.object(R, "_load_nophone_checked", lambda: set()), \
             mock.patch.object(R, "_blocked_due", lambda k: True), \
             mock.patch.object(R, "_cf_walled", lambda: False), \
             mock.patch.object(R, "_time_for_a_resume_read", lambda: True), \
             mock.patch.object(R, "_rd_mod", lambda: RD()), \
             mock.patch.object(R, "lookup_resume_phone", lambda p, **k: ("(817) 555-0142", "from resume")), \
             mock.patch.object(R, "_fill_contact", lambda p, ph: filled.append(ph) or True), \
             mock.patch.object(R, "_fill_phone_field", lambda p, ph: filled.append(ph) or True), \
             mock.patch.object(R, "_fill_email_field", lambda p, e: filled.append(e) or True), \
             mock.patch.object(R, "_send_with_number", lambda *x, **k: sent.append(1) or "sent"), \
             mock.patch.object(R, "_pl_mark", lambda *x: None), \
             mock.patch.object(R, "_LAST_RESUME_EMAIL", "pat.sample@example.com"), \
             mock.patch.object(PL, "_csv_path", lambda: csvp), \
             mock.patch.object(R, "_log", lambda *x: None):
            out = R.flag_no_phone(object(), _a(), live=True)
        return out, sent, filled, O.read_csv(csvp)

    def test_weekend_saves_the_number_and_sends_nobody(self):
        out, sent, filled, rows = self._flag()
        self.assertEqual(out, "prefilled")
        self.assertEqual((sent, filled), ([], []))
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["name"], r["source"], r["account_email"], r["email"]),
                         ("Pat Sample", "resume-prefill", "kineticmarketingpartners.com",
                          "pat.sample@example.com"))
        self.assertEqual(PL.digits10(r["phone"]), "8175550142")

    def test_weekend_skips_people_it_already_has(self):
        out, sent, filled, _ = self._flag(hit={"phone": "8175550142", "email": ""})
        self.assertEqual((out, sent, filled), ("prefill_have", [], []))

    def test_push_day_types_the_saved_number_and_email(self):
        out, sent, filled, _ = self._flag(prefill=False,
                                          hit={"phone": "8175550142", "email": "pat.sample@example.com"})
        self.assertEqual(out, "sent")
        self.assertEqual(filled, ["8175550142", "pat.sample@example.com"])

    def test_saved_row_is_read_back_with_its_email(self):
        d = tempfile.mkdtemp(); p = Path(d) / "l.csv"
        O.write_csv(p, O.merge_rows([], [{"name": "Pat Sample", "phone": "8175550142",
                                          "account": "x@kineticmarketingpartners.com",
                                          "source": "resume-prefill", "email": "pat@example.com"}]))
        row = PL.rows_from_csv(p)[0]
        self.assertEqual((row["phone"], row["email"], row["account"]),
                         ("8175550142", "pat@example.com", "kineticmarketingpartners.com"))


if __name__ == "__main__":
    unittest.main()


class MidWalkReload(unittest.TestCase):
    def test_numbers_written_during_a_walk_are_seen(self):
        import os, time as _t
        d = tempfile.mkdtemp(); p = Path(d) / "phone-lookups.csv"
        O.write_csv(p, O.merge_rows([], [{"name": "Pat Sample", "phone": "8175550142",
                                          "account": "x@kineticmarketingpartners.com"}]))
        with mock.patch.object(PL, "_csv_path", lambda: p), \
             mock.patch.object(PL, "_enrollment", lambda: {}), \
             mock.patch.object(PL, "_LOADED", None), \
             mock.patch.object(PL, "_log", lambda *x: None):
            self.assertEqual(len(PL.load("11580")), 1)
            rows = O.read_csv(p)
            O.write_csv(p, O.merge_rows(rows, [{"name": "Lee Other", "phone": "2145550199",
                                                "account": "x@peaksalesstrategiestx.com"}]))
            os.utime(p, (_t.time() + 5, _t.time() + 5))
            self.assertEqual(len(PL.load("11580")), 2)
            self.assertIsNotNone(PL.find("Lee Other", "y@peaksalesstrategiestx.com", "11580"))
