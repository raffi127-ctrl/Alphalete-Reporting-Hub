"""A blank picture must not be reused by the retries (nii, 2026-12-30)."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.office_metrics import metrics_shot as ms


class BlankCache(unittest.TestCase):
    def _run(self, blank, env=None):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(ms, "SHOT_CACHE", Path(d)), \
                mock.patch.object(ms, "_looks_blank", return_value=blank), \
                mock.patch.dict(os.environ, env or {}):
            os.environ.pop("PAUSE_WHEN_NO_SALES", None) if not env else None
            png = ms._cache_dir() / "nii_tagoe.png"
            png.parent.mkdir(parents=True)
            png.write_bytes(b"x")
            code = ms.main(["--owner", "Nii Tagoe", "--dry-run"])
            return code, png.exists()

    def test_blank_is_dropped(self):
        self.assertEqual(self._run(True), (1, False))

    def test_good_picture_stays(self):
        self.assertEqual(self._run(False), (0, True))

    def test_paused_office_keeps_its_answer(self):
        self.assertEqual(self._run(True, {"PAUSE_WHEN_NO_SALES": "1"}), (0, True))


if __name__ == "__main__":
    unittest.main()
