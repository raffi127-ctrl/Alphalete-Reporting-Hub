"""A blank Campaign is filed in corrections only once its deadline has passed.

The office already got one heads-up naming these people (test_campaign_heads_up).

    python -m unittest automations.digi_docs.test_campaign_not_filed_early
"""
import argparse
import contextlib
import datetime as dt
import io
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

from automations.digi_docs import mark, slack_post
from automations.digi_docs import run as R
from automations.shared import run_manifest as RM

CT = ZoneInfo("America/Chicago")
BLANK = ("Ann Lee: no Campaign picked on the OBCL — not added to OwnerVille "
         "and no Digi Docs until it says AT&T or Spectrum")
ODD = "Bo Diaz: Campaign says 'Fiber' on the OBCL — not added to OwnerVille"
REAL = "Cy Poe: RETIRED in OwnerVille"


def _at(h, m):
    return dt.datetime(2026, 12, 28, h, m, tzinfo=CT)


class WhatIsFiled(unittest.TestCase):
    def test_before_the_add_only_the_real_problem(self):
        self.assertEqual(
            R._for_corrections([BLANK, ODD, REAL], "", _at(6, 4)), [REAL])

    def test_from_the_add_on_everything(self):
        for when in (_at(10, 30), _at(13, 0)):
            self.assertEqual(
                R._for_corrections([BLANK, ODD, REAL], "", when),
                [BLANK, ODD, REAL])

    def test_an_office_with_no_add_pass_files_at_once(self):
        self.assertEqual(R._for_corrections([BLANK], "omar", _at(6, 4)),
                         [BLANK])


class TheManifest(unittest.TestCase):
    def _run(self, refused, filed):
        wrote = []
        who = argparse.Namespace(name="Cy Poe")
        args = argparse.Namespace(office="", due_now=True, only=None)
        with mock.patch.object(R, "_for_corrections", lambda *a, **k: filed), \
             mock.patch.object(R, "_mark_did_work", lambda *a: None), \
             mock.patch.object(mark, "tint", lambda *a, **k: 0), \
             mock.patch.object(slack_post, "post", lambda *a, **k: None), \
             mock.patch.object(RM, "write_manifest",
                               lambda rid, **k: wrote.append(k)), \
             mock.patch("automations.day_orchestrator.hub_publish."
                        "write_failure_reason", lambda *a, **k: None), \
             contextlib.redirect_stdout(io.StringIO()):
            R._write_back(args, None, [who], [], [], refused,
                          tinted_dry=False, do_send=True, fatal="")
        return wrote

    def test_only_blank_campaigns_files_nothing_and_closes_nothing(self):
        self.assertEqual(self._run([BLANK], []), [])

    def test_a_real_refusal_is_filed(self):
        wrote = self._run([BLANK, REAL], [REAL])
        self.assertEqual([w["failed"] for w in wrote], [[REAL]])
        self.assertFalse(wrote[0]["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
