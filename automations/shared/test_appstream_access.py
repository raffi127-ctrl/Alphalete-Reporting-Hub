"""An office AppStream took away: one alert, and never another owner's numbers.

    python -m unittest automations.shared.test_appstream_access
"""
from __future__ import annotations

import contextlib
import datetime as dt
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.funnel_board import run as funnel
from automations.indeed_source_report import fetch, run as indeed
from automations.shared import appstream_access as A

REFUSED = "This Office is not assigned to you!"
D1, D2 = dt.date(2026, 12, 29), dt.date(2026, 12, 30)


class _Page:
    url = "https://applicantstream.com/index.cfm?p=104"

    def __init__(self, *bodies):
        self.bodies, self.gotos = list(bodies), 0

    def goto(self, *a, **k):
        self.gotos += 1

    def _body(self):
        return self.bodies[min(self.gotos, len(self.bodies)) - 1]

    def inner_text(self, _sel):
        return self._body()

    def evaluate(self, js):
        if "Office ID" in js:
            return "22358" if "Office ID: 22358" in self._body() else None
        return self._body()

    def wait_for_load_state(self, *a, **k):
        pass

    wait_for_timeout = wait_for_load_state


class _State(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(A, "STATE_PATH", Path(tmp.name) / "lost.json")
        p.start()
        self.addCleanup(p.stop)


class OneAlertPerLoss(_State):
    def test_new_all_day_then_quiet(self):
        self.assertEqual(A.lost("22358", today=D1), "")
        self.assertEqual(A.lost("22358", today=D1), "")     # next report, same day
        self.assertEqual(A.lost("22358", today=D2), "2026-12-29")

    def test_back_then_lost_again_alerts_again(self):
        A.lost("21658", today=D1)
        A.opened("21658")
        self.assertEqual(A.lost("21658", today=D2), "")

    def test_dry_run_notes_nothing(self):
        A.lost("22358", today=D1, dry_run=True)
        self.assertEqual(A.lost("22358", today=D2), "")

    def test_many_at_once_is_our_login(self):
        self.assertTrue(A.too_many(15, 15))
        self.assertTrue(A.too_many(4, 16))
        self.assertFalse(A.too_many(1, 1))
        self.assertFalse(A.too_many(3, 30))


class TheSwitchReadsTheAnswer(_State):
    def test_refused_raises(self):
        with self.assertRaises(fetch.OfficeNotAssigned):
            fetch.select_office(_Page(REFUSED), "T", "22358")
        with self.assertRaises(funnel.OfficeLost), \
                contextlib.redirect_stdout(io.StringIO()):
            funnel.switch(_Page(REFUSED), "22358", "", "T")

    def test_a_blip_is_asked_twice(self):
        page = _Page(REFUSED, "Office ID: 22358")
        fetch.select_office(page, "T", "22358")
        self.assertEqual(page.gotos, 2)

    def test_funnel_slow_page_is_not_a_loss(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(funnel.switch(_Page("loading"), "22358", "", "T"))


class IndeedNeverWritesAnotherOwner(_State):
    """main() end to end with AppStream and the sheet faked."""
    TARGETS = [("1", "Jamis Garay"), ("2", "Jackie LeRoy"), ("3", "Noah Dubale")]

    def go(self, select=None, owner=None):
        cur, sent = {}, []
        names = dict(self.TARGETS)

        def sel(_page, _tok, oid, **k):
            if select:
                select(oid)
            cur["oid"] = oid

        def rep(*a, **k):
            return "<table>", (owner or {}).get(cur["oid"], names[cur["oid"]]), 1

        ads = mock.Mock(return_value=([], []))
        out = io.StringIO()
        with mock.patch.multiple(indeed, OFFICES=self.TARGETS,
                                 owner_expect=lambda: names,
                                 push_boards=mock.Mock(),
                                 _publish_outcome=lambda *a, **k: sent.append(a)), \
                mock.patch.multiple(indeed.fetch, token=lambda p: "T",
                                    select_office=sel, source_report=rep), \
                mock.patch.object(indeed.parse, "ads_for_month", ads), \
                mock.patch.multiple(indeed.sheet, session=mock.DEFAULT,
                                    probe_write=mock.DEFAULT,
                                    get_values=lambda *a, **k: [],
                                    put_values=mock.DEFAULT,
                                    clear=mock.DEFAULT, create=True), \
                mock.patch("automations.shared.tableau_patchright."
                           "appstream_direct_session",
                           lambda **k: contextlib.nullcontext(_Page("ok"))), \
                contextlib.redirect_stdout(out):
            rc = indeed.main([])
        return rc, sent[-1], out.getvalue()

    def refuse(self, oid):
        if oid == "2":
            raise fetch.OfficeNotAssigned("not assigned")

    def test_lost_office_alerts_once_then_runs_clean(self):
        rc, sent, out = self.go(self.refuse)
        self.assertEqual((rc, sent[0]), (2, "partial"))
        self.assertNotIn("OK   Jackie", out)
        A._save({"2": "2026-01-01"})
        rc, sent, out = self.go(self.refuse)
        self.assertEqual((rc, sent[0]), (0, "success"))
        self.assertIn("GONE Jackie LeRoy", out)

    def test_wrong_owner_is_refused_and_always_alerts(self):
        for _ in range(2):
            rc, sent, out = self.go(owner={"2": "Jamis Garay"})
            self.assertEqual((rc, sent[0]), (2, "partial"))
            self.assertNotIn("OK   Jackie", out)


if __name__ == "__main__":
    unittest.main()
