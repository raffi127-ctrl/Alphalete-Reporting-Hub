"""Two OwnerVille profiles with one name stop the search; they never send it
to another campaign.

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.headshots.test_twin_profiles

WHY (2026-11-30, Jone Williams). RES-AT&T held her twice (9597161 and
9596747). _rep_row rightly refused to pick one, but find_rep read that refusal
as "not on this campaign", walked on (the 11/17 widening), found ONE "Jone
Williams" on Charter Communications D2D - SCI and uploaded her photo there.
Slack said "uploaded ✅", her AT&T profile still showed no photo, and the OBCL
sweep un-ticked her Headshot Photo box an hour later.
"""
from __future__ import annotations

import re
import unittest
from unittest import mock

from automations.headshots import ov_upload as U


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def count(self):
        return len(self._rows)

    @property
    def first(self):
        return self._rows[0]

    def all_inner_texts(self):
        return list(self._rows)

    def filter(self, has_text=None):
        pat = has_text if isinstance(has_text, re.Pattern) else re.compile(
            re.escape(str(has_text)), re.I)
        return _Rows([r for r in self._rows if pat.search(r)])


class _Page:
    def __init__(self, rows):
        self._rows = rows

    def locator(self, _sel):
        return _Rows(self._rows)


TWINS = ["Jone Williams (9596747) Edit Action",
         "Jone Williams (9597161) Edit Action",
         "Mercedes Jones (9576389) Edit Action"]
CHARTER = ["Jone Williams (9588001) Edit Action"]


class RepRowNotesTheTwins(unittest.TestCase):

    def test_twins_are_written_down_with_their_ids(self):
        why = {}
        self.assertIsNone(U._rep_row(_Page(TWINS), "Jone Williams", why=why))
        self.assertEqual(why["ambiguous"], ["9596747", "9597161"])

    def test_an_id_picks_one_twin(self):
        row = U._rep_row(_Page(TWINS), "Jone Williams", employee_id="9597161")
        self.assertIn("9597161", row)

    def test_an_id_is_required_even_of_a_lone_row(self):
        """The Charter row is the ONLY Jone Williams there -- and the wrong
        one. A named id must match, however few rows share the name."""
        self.assertIsNone(U._rep_row(_Page(CHARTER), "Jone Williams",
                                     employee_id="9597161"))

    def test_a_lone_row_without_an_id_still_matches(self):
        self.assertIsNotNone(U._rep_row(_Page(CHARTER), "Jone Williams"))


class _Select:
    def __init__(self, labels):
        self.labels = labels
        self.picked = []

    def locator(self, _):
        sel = self

        class _Opts:
            def all_inner_texts(self_inner):
                return sel.labels
        return _Opts()

    def select_option(self, label=None):
        self.picked.append(label)


class TheWalkStopsAtTwins(unittest.TestCase):
    DROPDOWN = ["RES-AT&T", "Charter Communications D2D - SCI"]

    def _walk(self, tables, employee_id=None):
        """find_rep over fake campaigns: `tables` maps campaign -> rows."""
        sel = _Select(self.DROPDOWN)

        def answered(page, name, probe, before, timeout_ms=0, *,
                     employee_id=None, why=None):
            rows = tables.get(sel.picked[-1], [])
            return U._rep_row(_Page(rows), name, employee_id=employee_id,
                              why=why)

        why = {}
        page = mock.MagicMock()
        with mock.patch.object(U, "_lucy_rqst", return_value="x"), \
                mock.patch.object(U, "_campaign_select", return_value=sel), \
                mock.patch.object(U, "_wait_loaded"), \
                mock.patch.object(U, "_show_all"), \
                mock.patch.object(U, "_wait_table_ready"), \
                mock.patch.object(U, "_search_box"), \
                mock.patch.object(U, "_table_state", return_value={}), \
                mock.patch.object(U, "_search_probes",
                                  return_value=["Williams"]), \
                mock.patch.object(U, "_fuzzy_row", return_value=(None, None)), \
                mock.patch.object(U, "_wait_search_answered",
                                  side_effect=answered):
            row, campaign, _ = U.find_rep(
                page, "Jone Williams", verbose=False, campaigns=["RES-AT&T"],
                then_rest=True, employee_id=employee_id, why=why)
        return row, campaign, why, sel.picked

    def test_twins_on_the_offices_campaign_stop_the_walk(self):
        row, _, why, picked = self._walk(
            {"RES-AT&T": TWINS, "Charter Communications D2D - SCI": CHARTER})
        self.assertIsNone(row, "the Charter Jone Williams is not the one "
                               "whose AT&T profile needs the photo")
        self.assertEqual(picked, ["RES-AT&T"])
        self.assertEqual(why["campaign"], "RES-AT&T")
        self.assertEqual(why["ambiguous"], ["9596747", "9597161"])

    def test_an_id_finds_the_right_twin(self):
        row, campaign, _, _ = self._walk(
            {"RES-AT&T": TWINS, "Charter Communications D2D - SCI": CHARTER},
            employee_id="9597161")
        self.assertIn("9597161", row)
        self.assertEqual(campaign, "RES-AT&T")

    def test_a_plain_miss_still_walks_on(self):
        """The 11/17 widening (James Turnage on Charter) is unchanged: a
        person who simply is not on RES-AT&T is still found elsewhere."""
        row, campaign, why, _ = self._walk(
            {"RES-AT&T": ["Mercedes Jones (9576389) Edit Action"],
             "Charter Communications D2D - SCI": CHARTER})
        self.assertIn("9588001", row)
        self.assertEqual(campaign, "Charter Communications D2D - SCI")
        self.assertNotIn("ambiguous", why)


class UploadSaysAmbiguous(unittest.TestCase):

    def test_upload_on_page_reports_ambiguous_not_not_found(self):
        def fake_find(page, name, **k):
            k["why"].update(ambiguous=["9596747", "9597161"],
                            campaign="RES-AT&T")
            return None, ["RES-AT&T"], None
        with mock.patch.object(U, "find_rep", side_effect=fake_find):
            res = U.upload_on_page(mock.MagicMock(), "Jone Williams", None,
                                   dry_run=False)
        self.assertEqual(res["status"], "ambiguous")
        self.assertEqual(res["ids"], ["9596747", "9597161"])

    def test_the_thread_says_not_uploaded(self):
        from automations.headshots import eco
        line = eco.status_line({"status": "ambiguous"})
        self.assertIn("not uploaded", line)
        self.assertIn("by hand", line)


if __name__ == "__main__":
    unittest.main()
