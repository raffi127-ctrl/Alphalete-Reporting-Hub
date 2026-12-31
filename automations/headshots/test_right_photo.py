"""The uploader proves the photo on the profile is the one it sent -- Jeny
Madrid Pineda, 2026-12-02: Jonathan Gomez's headshot sat on her OwnerVille
profile while the thread said hers was uploaded.

Run:  PYTHONPATH=. .venv/bin/python -m unittest automations.headshots.test_right_photo
"""
from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.headshots import ov_upload as U


class _Modal:
    def __init__(self, text):
        self.text = text

    def inner_text(self):
        return self.text


class OwnWindow(unittest.TestCase):
    def test_title_must_name_the_rep(self):
        U._require_own_window(_Modal("Jeny Madrid Pineda - Set Status\n4B ..."),
                              "Jeny Madrid Pineda", timeout_s=0.2)
        with self.assertRaises(U.OVUploadError):
            U._require_own_window(_Modal("Jonathan Gomez - Set Status"),
                                  "Jeny Madrid Pineda", timeout_s=0.2)


class ApostropheNames(unittest.TestCase):
    """12/28: a name with an apostrophe was refused its own window."""
    WHO = "Lu'Ana Example"

    def _check(self, title):
        U._require_own_window(_Modal(title + " - Set Status\n4B"), self.WHO,
                              timeout_s=0.2)

    def test_every_way_of_writing_it_is_the_same_person(self):
        for title in ("Lu'Ana Example", "Lu\u2019Ana Example", "Lu\\'Ana Example",
                      "Lu&#39;Ana Example", "LuAna Example", "Lu Ana Example"):
            with self.subTest(title):
                self._check(title)

    def test_anyone_else_is_still_refused(self):
        for title in ("Ana Example", "Lu", "Lu'Ana Example Diaz",
                      "Mary Lu'Anna Example", "Lu'Ana Exampel", ""):
            with self.subTest(title), self.assertRaises(U.OVUploadError):
                self._check(title)

    def test_the_refusal_says_what_the_title_read(self):
        with self.assertRaises(U.OVUploadError) as e:
            self._check("Lu")
        self.assertIn("window reads 'Lu'", str(e.exception)[:120])


class ShorterNameTyped(unittest.TestCase):
    """12/28: "Alan Avila" found Alan Avila De La Cruz, then his own window
    was refused, so the photo was left for somebody to upload by hand."""

    def _who(self, typed, cell):
        row = mock.MagicMock()
        row.evaluate.return_value = [cell]
        return U._full_name(row, typed)

    def test_his_own_window_is_accepted(self):
        for typed, ov in (("Alan Avila", "Alan Avila De La Cruz"),
                          ("Jonathan Sandall", "Jonathan Sandall-Ramos")):
            who = self._who(typed, ov + " (9615393) Edit Action")
            self.assertEqual(who, ov)
            U._require_own_window(_Modal(ov + " - Set Status"), who,
                                  timeout_s=0.2)

    def test_a_stranger_never_becomes_the_name(self):
        for typed, ov in (("Ana Cruz", "Diana Cruz"), ("Ana Cruz", "Ana Cruzado"),
                          ("Ana Cruz", "Maria Ana Cruz"), ("Cruz", "Ana Cruz")):
            self.assertEqual(self._who(typed, ov), typed)
        with self.assertRaises(U.OVUploadError):
            U._require_own_window(_Modal("Ana Cruzado - Set Status"),
                                  self._who("Ana Cruz", "Ana Cruzado"),
                                  timeout_s=0.2)

    def test_an_unreadable_row_changes_nothing(self):
        row = mock.MagicMock()
        row.evaluate.side_effect = RuntimeError("gone")
        self.assertEqual(U._full_name(row, "Alan Avila"), "Alan Avila")

    def test_the_upload_uses_it(self):
        row = mock.MagicMock()
        row.evaluate.return_value = ["Alan Avila De La Cruz"]
        with mock.patch.object(U, "find_rep",
                               return_value=(row, "RES-AT&T", "Alan Avila")), \
                mock.patch.object(U, "_photo_pill", return_value="uploaded"):
            res = U.upload_on_page(mock.MagicMock(), "Alan Avila", None,
                                   dry_run=False)
        self.assertEqual(res["matched_as"], "Alan Avila De La Cruz")


class TypoWithTheMenuInTheCell(unittest.TestCase):
    """12/28: "Myrthala" was not found though OwnerVille showed one row."""
    MENU = (" (9627394) Edit Action Roadmap - Remove Sales Rep Roadmap - "
            "Resend Welcome Email Ownerville Account - Retire Sales Rep")

    def _find(self, typed, *cells):
        page = mock.MagicMock()
        page.evaluate.return_value = [c + self.MENU for c in cells]
        return U._fuzzy_row(page, typed, verbose=False)[1]

    def test_the_real_row_is_found(self):
        self.assertEqual(self._find("Myrthala Hernandez", "Francisco Hernandez",
                                    "Myrathal Hernandez"), "Myrathal Hernandez")

    def test_earlier_typos_still_are(self):
        for typed, ov in (("Creigton Johnson", "Creighton Johnson"),
                          ("Thomas Crenshawe", "Thomas Crenshaw"),
                          ("Raymond Carriere", "Raymond Joseph Carriere Jr"),
                          ("Jesus Jay Ortiz", "Jesus Ortiz"),
                          ("Crenshaw Thomas", "Thomas Crenshaw")):
            self.assertEqual(self._find(typed, ov), ov)

    def test_a_different_person_is_not(self):
        for typed, ov in (("Ana Cruz", "Diana Cruz"), ("Maria Lopez", "Mario Lopez"),
                          ("Ana Gonzalez", "Ana Griffin"),
                          ("Myrthala Hernandez", "Francisco Hernandez")):
            self.assertIsNone(self._find(typed, ov))


class NameCellJunk(unittest.TestCase):
    """12/14, Creighton Johnson: the matched name carried his id and the
    action menu, and the window check refused his own window."""
    CELL = ("Creighton Johnson (9615393) Edit Action Roadmap - Remove Sales "
            "Rep Roadmap - Resend Welcome Email Ownerville Account - Retire "
            "Sales Rep")

    def test_bare_name(self):
        self.assertEqual(U._bare_name(self.CELL), "Creighton Johnson")
        self.assertEqual(U._bare_name("Jeny Madrid Pineda"), "Jeny Madrid Pineda")
        self.assertEqual(U._bare_name("Ana Diaz Edit"), "Ana Diaz")

    def test_window_check_accepts_his_window(self):
        U._require_own_window(_Modal("Creighton Johnson - Set Status\n4B"),
                              self.CELL, timeout_s=0.2)
        with self.assertRaises(U.OVUploadError):
            U._require_own_window(_Modal("Jonathan Gomez - Set Status"),
                                  self.CELL, timeout_s=0.2)


class OneRepRunSaysIfDelivered(unittest.TestCase):
    """12/14: every on-demand retry sat open as "nothing can confirm it
    delivered" -- it now records whether the photo is on the profile."""

    def _main(self, status, *extra):
        with mock.patch.object(U, "upload", return_value={"status": status, "name": "Ana Diaz"}), \
                mock.patch("automations.shared.run_manifest.write_manifest") as wm:
            rc = U.main(["--name", "Ana Diaz", "--file", "/x.png", *extra])
        return rc, wm

    def test_uploaded_is_recorded_as_delivered(self):
        rc, wm = self._main("uploaded")
        self.assertEqual(rc, 0)
        self.assertTrue(wm.call_args.kwargs["ok"])

    def test_a_miss_is_recorded_as_failed(self):
        rc, wm = self._main("not_found")
        self.assertEqual(rc, 1)
        self.assertEqual(wm.call_args.kwargs["failed"], ["Ana Diaz"])

    def test_a_dry_run_records_nothing(self):
        _rc, wm = self._main("dry_run_found", "--dry-run")
        wm.assert_not_called()


class StaleRow(unittest.TestCase):
    def test_uploaded_before_sending_is_seen(self):
        row = mock.MagicMock()
        up = row.get_by_text.return_value
        up.count.return_value = 1
        up.nth.return_value.is_visible.return_value = True
        self.assertTrue(U._row_says_uploaded(row))
        up.nth.return_value.is_visible.return_value = False
        self.assertFalse(U._row_says_uploaded(row))


class ReadBack(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.photo = Path(self.tmp.name) / "Jeny Madrid - Headshot.png"
        self.photo.write_bytes(b"jeny's headshot")
        self.page = mock.MagicMock()
        modal = self.page.locator.return_value.filter.return_value.first
        modal.inner_text.return_value = "Jeny Madrid Pineda - Set Status"
        row = modal.locator.return_value.filter.return_value.first
        row.is_visible.return_value = True
        row.get_by_text.return_value.first.evaluate.return_value = "https://x/doc"
        mock.patch.object(U, "_click_any").start()
        self.addCleanup(mock.patch.stopall)

    def test_same_bytes_match(self):
        self.page.evaluate.return_value = hashlib.sha256(
            b"jeny's headshot").hexdigest()
        self.assertTrue(U.photo_matches(self.page, mock.MagicMock(),
                                        "Jeny Madrid Pineda", self.photo))

    def test_someone_elses_photo_does_not(self):
        self.page.evaluate.return_value = hashlib.sha256(
            b"jonathan's headshot").hexdigest()
        self.assertFalse(U.photo_matches(self.page, mock.MagicMock(),
                                         "Jeny Madrid Pineda", self.photo))


class ThreadNote(unittest.TestCase):
    def test_wrong_photo_is_said_and_not_ticked(self):
        from automations.headshots import config as C, run as R
        with mock.patch.object(C, "OV_UPLOAD_ENABLED", True), \
             mock.patch("automations.headshots.ov_upload.upload",
                        return_value={"status": "wrong_photo", "name": "Jeny"}), \
             mock.patch.object(R, "_tick_obcl") as tick, \
             mock.patch("time.sleep"):
            note = R._ov_upload_note("Jeny Madrid", Path("x.png"), {})
        self.assertIn("NOT this headshot", note)
        tick.assert_not_called()

if __name__ == "__main__":
    unittest.main()
