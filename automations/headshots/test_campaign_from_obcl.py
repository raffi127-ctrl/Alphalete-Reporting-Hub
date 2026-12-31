"""A headshot goes to the rep's own campaign, read off the OBCL first
(Megan 2026-11-30, Stephanie Romero: "we need to read the campaign before
uploading the headshot").

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.headshots.test_campaign_from_obcl
"""
from __future__ import annotations

import contextlib
import unittest
from unittest import mock

from automations.headshots import ov_upload as ou
from automations.obcl_ov_sweep import config as swc

HEAD = ["#", "2ND Round Interviewer", "Start Time", "Name", "Last Name",
        "Classroom", "Campaign", "Email", "Final Status", "Digi Docs",
        "Headshot Photo", "Owner Submit"]


def _row(first, last, campaign):
    return ["1", "", "1:00", first, last, "X", campaign, "a@b.c",
            "Showed Up To CR", "FALSE", "FALSE", "FALSE"]


TAB = [["11/30/2026"], HEAD,
       _row("Stephanie", "Romero", "Spectrum"),
       _row("Amar", "Ali", "AT&T"),
       _row("Bea", "Blank", ""),
       _row("Twin", "Name", "Spectrum"), _row("Twin", "Name", "AT&T")]


def _with_tab(fn):
    ou._OBCL_CACHE.clear()
    with mock.patch("automations.obcl_ov_sweep.run._open_tab_alphalete",
                    return_value=(None, TAB)):
        return fn()


class ObclCampaign(unittest.TestCase):
    def test_spectrum_goes_to_charter(self):
        self.assertEqual([swc.CHARTER_CAMPAIGN],
                         _with_tab(lambda: ou._obcl_campaign("Stephanie Romero")))

    def test_att_and_blank_go_to_res_att(self):
        self.assertEqual(["RES-AT&T"], _with_tab(lambda: ou._obcl_campaign("Amar Ali")))
        self.assertEqual(["RES-AT&T"], _with_tab(lambda: ou._obcl_campaign("Bea Blank")))

    def test_a_name_written_another_way(self):
        tab = TAB + [_row("Myrathal", "Hernandez", "Spectrum"),
                     _row("Alan", "Avila De La Cruz", "Spectrum"),
                     _row("Kim", "Lee Park", "AT&T"), _row("Kim", "Lee Cho", "AT&T")]
        ou._OBCL_CACHE.clear()
        with mock.patch("automations.obcl_ov_sweep.run._open_tab_alphalete",
                        return_value=(None, tab)):
            for typed in ("Myrthala Hernandez", "Alan Avila"):
                self.assertEqual([swc.CHARTER_CAMPAIGN], ou._obcl_campaign(typed))
            self.assertIsNone(ou._obcl_campaign("Kim Lee"))
        ou._OBCL_CACHE.clear()

    def test_unknown_or_disagreeing_rows_leave_the_old_way(self):
        self.assertIsNone(_with_tab(lambda: ou._obcl_campaign("Nobody Here")))
        self.assertIsNone(_with_tab(lambda: ou._obcl_campaign("Twin Name")))

    def test_an_unreadable_sheet_never_breaks_the_upload(self):
        with mock.patch("automations.obcl_ov_sweep.run._open_tab_alphalete",
                        side_effect=RuntimeError("quota")):
            self.assertIsNone(ou._obcl_campaign("Stephanie Romero"))


class UploadIsPinned(unittest.TestCase):
    def test_spectrum_search_never_falls_through_to_att(self):
        seen = {}

        def fake_find(page, name, **kw):
            seen.update(kw)
            return None, kw["campaigns"], None

        @contextlib.contextmanager
        def fake_session(**kw):
            yield object()

        with mock.patch.object(ou, "find_rep", side_effect=fake_find), \
                mock.patch("automations.shared.tableau_patchright."
                           "ownerville_session", fake_session), \
                mock.patch("automations.obcl_ov_sweep.run._open_tab_alphalete",
                           return_value=(None, TAB)):
            res = ou.upload("Stephanie Romero", None, dry_run=True,
                            verbose=False)
        self.assertEqual("not_found", res["status"])
        self.assertEqual([swc.CHARTER_CAMPAIGN], seen["campaigns"])
        self.assertFalse(seen["then_rest"])


class OneObclReadPerBatch(unittest.TestCase):
    """12/14: every photo re-opened the OBCL while Sheets was refusing calls."""

    def test_a_batch_reads_the_obcl_once(self):
        ou._OBCL_CACHE.clear()
        with mock.patch("automations.obcl_ov_sweep.run._open_tab_alphalete",
                        return_value=(None, TAB)) as op:
            ou._obcl_campaign("Stephanie Romero")
            ou._obcl_campaign("Amar Ali")
            ou._obcl_campaign("Bea Blank")
        self.assertEqual(op.call_count, 1)

    def test_an_old_copy_is_read_again(self):
        ou._OBCL_CACHE.clear()
        with mock.patch("automations.obcl_ov_sweep.run._open_tab_alphalete",
                        return_value=(None, TAB)) as op, \
                mock.patch("time.monotonic", side_effect=[0, 10,
                                                          10 + ou.OBCL_REREAD_SECONDS + 1,
                                                          10 + ou.OBCL_REREAD_SECONDS + 1]):
            ou._obcl_campaign("Amar Ali")
            ou._obcl_campaign("Amar Ali")
            ou._obcl_campaign("Amar Ali")
        self.assertEqual(op.call_count, 2)


if __name__ == "__main__":
    unittest.main()
