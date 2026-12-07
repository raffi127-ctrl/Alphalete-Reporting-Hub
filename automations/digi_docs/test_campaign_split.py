"""The OBCL's Campaign cell decides who is added where, and who gets a bundle.

Megan 2026-11-30: "before sending out digi docs, we need to check the OBCL to
make sure they get added under the correct campaign" / "charter doesn't get
digi docs".

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.digi_docs.test_campaign_split
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import types
import unittest

from automations.digi_docs import config, roster, run
from automations.digi_docs.office_config import Bundle

HEADER = ["#", "2ND Round Interviewer", "Start Time", "Name", "Last Name",
          "Classroom", "Campaign", "Contact Added", "Email", "Phone",
          "Location", "Final Status", "BG Status", "Digi Docs",
          "Onboarding Quizzes", "Blue Ink", "Headshot Photo"]


def _row(n, first, last, campaign):
    r = [""] * len(HEADER)
    r[0], r[2], r[3], r[4], r[6] = str(n), "10:00", first, last, campaign
    r[8] = f"{first.lower()}@example.com"
    r[10], r[11], r[12], r[13] = "Frisco", "Showed Up To CR", "Passed", "FALSE"
    return r


def _tab(rows, with_campaign=True):
    hdr = list(HEADER)
    if not with_campaign:
        hdr[6] = "Spare"
    return [["11/30/2026"], hdr] + rows


class CampaignKind(unittest.TestCase):
    def test_cells(self):
        k = config.campaign_kind
        self.assertEqual(k("AT&T"), "att")
        self.assertEqual(k(" at&t "), "att")
        self.assertEqual(k("Spectrum"), "spectrum")
        self.assertEqual(k("Charter"), "spectrum")
        self.assertEqual(k(""), "blank")
        self.assertEqual(k("Water"), "other")

    def test_no_column_is_att_as_before(self):
        self.assertEqual(config.campaign_kind("", has_column=False), "att")


class RosterReadsCampaign(unittest.TestCase):
    def test_each_person_carries_their_cell(self):
        vals = _tab([_row(1, "Ann", "Att", "AT&T"),
                     _row(2, "Sam", "Spec", "Spectrum"),
                     _row(3, "Bea", "Blank", "")])
        cands = {c.name: c for c in roster.candidates(
            vals, "D2D OBCL 11.30", today=dt.date(2026, 11, 30))}
        self.assertEqual(cands["Ann Att"].campaign_kind, "att")
        self.assertEqual(cands["Sam Spec"].campaign_kind, "spectrum")
        self.assertEqual(cands["Bea Blank"].campaign_kind, "blank")

    def test_tab_without_the_column_is_all_att(self):
        vals = _tab([_row(1, "Bea", "Blank", "")], with_campaign=False)
        c = roster.candidates(vals, "D2D OBCL 11.30",
                              today=dt.date(2026, 11, 30))[0]
        self.assertEqual(c.campaign_col, 0)
        self.assertEqual(c.campaign_kind, "att")


class Split(unittest.TestCase):
    def _c(self, kind):
        return types.SimpleNamespace(name=kind, campaign_kind=kind)

    def test_three_buckets(self):
        att, spec, held = run._split_by_campaign(
            [self._c("att"), self._c("spectrum"), self._c("blank"),
             self._c("other")])
        self.assertEqual([c.name for c in att], ["att"])
        self.assertEqual([c.name for c in spec], ["spectrum"])
        self.assertEqual([c.name for c in held], ["blank", "other"])

    def test_spectrum_is_added_under_charter_and_att_is_untouched(self):
        house = Bundle(office="raf", campaign="RES-AT&T", bundle_type="B",
                       bundle="X", commission=("c",))
        ov = types.SimpleNamespace(bundle_settings=lambda s: s or house)
        spec = run._settings_for(ov, self._c("spectrum"), house)
        self.assertEqual(spec.campaign, config.SPECTRUM_CAMPAIGN)
        # Same bundle type and bundle; the Telecom grid instead of AT&T's
        # (Megan 2026-11-30: "for charter we choose telecom").
        self.assertEqual(spec.commission, ("Telecom D2D- Commission Grid",))
        self.assertEqual(dataclasses.replace(spec, campaign="RES-AT&T",
                                             commission=("c",)), house)
        self.assertIs(run._settings_for(ov, self._c("att"), house), house)



class CharterBgAfterAdd(unittest.TestCase):
    """The Background Check box goes on the moment a Spectrum rep is added."""

    def _c(self, kind):
        import types
        return types.SimpleNamespace(name="Ann A", campaign_kind=kind)

    def _go(self, kind, *, dry=False, outcome=("started", "Ann A: ok"),
            verify=("verified", "Ann A: Phone, Email now COMPLETED")):
        from unittest import mock
        from automations.digi_docs import run as R
        from automations.obcl_ov_sweep import owner_submit
        refused = []
        with mock.patch.object(owner_submit, "start_bg_check",
                               return_value=outcome) as sb, \
             mock.patch.object(owner_submit, "verify_contact",
                               return_value=verify) as vc, \
             mock.patch.object(R, "_refuse",
                               side_effect=lambda r, line, dry, **k:
                               r.append(line)):
            R._start_charter_bg(object(), self._c(kind), refused, dry)
        self.vc = vc
        return sb, refused

    def test_spectrum_add_verifies_phone_and_email_too(self):
        """Megan 2026-12-07: phone + email verify go in with the add."""
        from automations.digi_docs import config as C
        _sb, refused = self._go("spectrum")
        self.vc.assert_called_once()
        self.assertEqual(C.SPECTRUM_CAMPAIGN, self.vc.call_args.kwargs["campaign"])
        self.assertEqual([], refused)

    def test_a_verify_that_wont_tick_is_named_not_fatal(self):
        _sb, refused = self._go("spectrum",
                                verify=("refused", "Ann A: no Verified box"))
        self.assertEqual(1, len(refused))
        self.assertIn("Phone/Email Verify", refused[0])

    def test_att_never_verifies(self):
        self._go("att")
        self.assertFalse(self.vc.called)

    def test_spectrum_add_ticks_it_on_charter(self):
        from automations.digi_docs import config as C
        sb, refused = self._go("spectrum")
        sb.assert_called_once()
        self.assertEqual(C.SPECTRUM_CAMPAIGN, sb.call_args.kwargs["campaign"])
        self.assertEqual([], refused)

    def test_att_and_dry_runs_touch_nothing(self):
        self.assertFalse(self._go("att")[0].called)
        self.assertFalse(self._go("spectrum", dry=True)[0].called)

    def test_a_box_that_wont_tick_is_named_not_fatal(self):
        _sb, refused = self._go("spectrum",
                                outcome=("refused", "Ann A: would not tick"))
        self.assertEqual(1, len(refused))
        self.assertIn("Background Check", refused[0])


class CharterAttestAfterBundle(unittest.TestCase):
    """After a Charter bundle: BG box + Phone/Email Verify, and what's owed is named."""

    def _go(self, bg=("started", "Ann A: ok"),
            verify=("verified", "Ann A: now COMPLETED")):
        import types
        from unittest import mock
        from automations.digi_docs import run as R
        from automations.obcl_ov_sweep import owner_submit
        c = types.SimpleNamespace(name="Ann A", campaign_kind="spectrum")
        with mock.patch.object(owner_submit, "start_bg_check", return_value=bg), \
             mock.patch.object(owner_submit, "verify_contact", return_value=verify):
            return R._charter_attest(object(), c, False)

    def test_all_three_ticked(self):
        from automations.digi_docs import run as R
        got = self._go()
        self.assertIn("Background Check (Charter)", got)
        for v in R.VERIFY_TICKED:
            self.assertIn(v, got)

    def test_already_verified_counts_as_ticked(self):
        from automations.digi_docs import run as R
        got = self._go(verify=("already", "Ann A: already verified"))
        self.assertTrue(set(R.VERIFY_TICKED) <= set(got))

    def test_verify_refused_raises_naming_only_what_is_owed(self):
        with self.assertRaises(RuntimeError) as cm:
            self._go(verify=("refused", "Ann A: no Verified box"))
        self.assertEqual(["Phone Verify", "Email Verify"], cm.exception.missed)
        self.assertEqual(["Background Check (Charter)"], cm.exception.ticked)

    def test_bg_refused_still_reports_verify_ticked(self):
        with self.assertRaises(RuntimeError) as cm:
            self._go(bg=("refused", "Ann A: would not tick"))
        self.assertEqual(["Background Check (Charter)"], cm.exception.missed)
        self.assertIn("Phone Verify", cm.exception.ticked)


if __name__ == "__main__":
    unittest.main()
