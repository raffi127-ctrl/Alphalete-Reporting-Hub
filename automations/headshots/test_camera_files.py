"""An iPhone RAW photo is a photo.

    python -m unittest automations.headshots.test_camera_files
"""
import unittest

from automations.headshots.run import _image_files


class CameraFiles(unittest.TestCase):
    """2026-12-07: Zakire Williams' photo came in as "IMG_2337.raw"
    (application/octet-stream, an Apple ProRAW DNG) and was skipped."""

    def files(self, *fs):
        return _image_files({"files": list(fs)})

    def test_prores_raw_counts(self):
        f = {"name": "IMG_2337.raw", "mimetype": "application/octet-stream",
             "filetype": "binary"}
        self.assertEqual(self.files(f), [f])

    def test_dng_and_heic_count(self):
        for f in ({"name": "IMG_1.DNG", "mimetype": "application/octet-stream"},
                  {"name": "x", "mimetype": "", "filetype": "heic"}):
            self.assertEqual(self.files(f), [f])

    def test_jpeg_still_counts(self):
        f = {"name": "IMG_2336.jpg", "mimetype": "image/jpeg"}
        self.assertEqual(self.files(f), [f])

    def test_a_pdf_or_video_does_not(self):
        self.assertEqual(self.files({"name": "doc.pdf", "mimetype": "application/pdf"},
                                    {"name": "clip.mov", "mimetype": "video/quicktime"}), [])


if __name__ == "__main__":
    unittest.main()
