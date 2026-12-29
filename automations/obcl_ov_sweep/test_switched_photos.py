"""The headshot follows a rep whose Campaign changed -- Brennan Creech,
2026-12-28: photo on RES-AT&T, rep moved to Spectrum, Owner Submit stuck.

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.obcl_ov_sweep.test_switched_photos
"""
from __future__ import annotations

import datetime as dt
import types
import unittest
from pathlib import Path
from unittest import mock

from automations.headshots import ov_upload
from automations.obcl_ov_sweep import config, ov_table, run

HEADS = ["ID", "UPLOAD DOCUMENTS"]


def _pill(color, label):
    return (f'<div class="label label-{color} label-document"> '
            f'<i class="fa fa-check"></i> {label} </div>')


def _reps(color, name="Brennan Creech"):
    return {name: [{"text": "1", "html": ""},
                   {"text": "Photo Government ID",
                    "html": _pill(color, "Photo")
                    + _pill("success", "Government ID")
                    + _pill("default", "Proof of SSN")}]}


def _p(**kw):
    base = dict(name="Brennan Creech", row=8, charter=True,
                cols={"Headshot Photo": 19}, ticked={"Headshot Photo": True},
                final_status="Showed Up To CR")
    base.update(kw)
    return types.SimpleNamespace(**base)


def _photo(days=1):
    day = dt.date.today() - dt.timedelta(days=days)
    return Path("output/headshots") / day.isoformat() / "x - Headshot.png"


class SwitchedPhotos(unittest.TestCase):
    def setUp(self):
        run.PHOTO_MISSING.clear()
        self.addCleanup(run.PHOTO_MISSING.clear)

    def _go(self, reps, photo=None, res=None, live=True, people=None):
        with mock.patch.object(ov_upload, "archived_headshot",
                               return_value=photo), \
             mock.patch.object(ov_upload, "upload_on_page",
                               return_value=res) as up:
            sent = run._switched_photos(object(), people or [_p()], HEADS,
                                        reps, campaign=config.CHARTER_CAMPAIGN,
                                        live=live)
        return sent, up

    def test_missing_photo_goes_to_the_programme_they_are_on(self):
        sent, up = self._go(_reps("danger"), _photo(),
                            {"status": "uploaded", "verified": True})
        self.assertEqual(["Brennan Creech"], sent)
        self.assertEqual([config.CHARTER_CAMPAIGN],
                         up.call_args.kwargs["campaigns"])
        self.assertEqual([], run.PHOTO_MISSING)

    def test_green_photo_is_left_alone(self):
        sent, up = self._go(_reps("success"), _photo())
        self.assertEqual([], sent)
        up.assert_not_called()

    def test_unread_cell_is_no_opinion(self):
        _s, up = self._go({"Brennan Creech": [{"text": "", "html": ""}] * 2},
                          _photo())
        up.assert_not_called()
        self.assertEqual([], run.PHOTO_MISSING)

    def test_dry_run_uploads_and_unticks_nothing(self):
        _s, up = self._go(_reps("danger"), _photo(), live=False)
        up.assert_not_called()
        self.assertEqual([], run.PHOTO_MISSING)

    def test_no_photo_or_an_old_one_is_reported(self):
        for photo in (None, _photo(run.PHOTO_MAX_AGE_DAYS + 1)):
            run.PHOTO_MISSING.clear()
            _s, up = self._go(_reps("danger"), photo)
            up.assert_not_called()
            self.assertEqual(1, len(run.PHOTO_MISSING))

    def test_unverified_or_wrong_photo_is_not_done(self):
        for res in ({"status": "uploaded", "verified": False},
                    {"status": "wrong_photo"}, {"status": "ambiguous"}):
            run.PHOTO_MISSING.clear()
            sent, _up = self._go(_reps("danger"), _photo(), res)
            self.assertEqual([], sent)
            self.assertEqual(1, len(run.PHOTO_MISSING))


class PhotoUnticks(unittest.TestCase):
    def _go(self, person, live=True):
        ws = mock.Mock(title="D2D OBCL 12.28")
        with mock.patch.object(run, "PHOTO_MISSING", [(person, "x")]), \
             mock.patch.object(run.sweep, "people", return_value=[person]), \
             mock.patch.object(Path, "write_text"):
            run._photo_unticks(ws, [person], live)
        return ws

    def test_clears_only_the_headshot_box(self):
        ws = self._go(_p())
        self.assertEqual([{"range": "S8", "values": [["FALSE"]]}],
                         ws.batch_update.call_args.args[0])

    def test_dry_att_and_gone_rows_are_untouched(self):
        self._go(_p(), live=False).batch_update.assert_not_called()
        self._go(_p(charter=False)).batch_update.assert_not_called()
        self._go(_p(final_status="Quit")).batch_update.assert_not_called()


class RedDocuments(unittest.TestCase):
    def test_names_the_red_pill_only(self):
        self.assertEqual(["Photo"], ov_table.red_documents(
            HEADS, _reps("danger")["Brennan Creech"]))


if __name__ == "__main__":
    unittest.main()
