"""A number printed twice must not be stitched into a third one (2026-12-17)."""
import unittest

from automations.oat_processing import phone_lookups as PL
from automations.oat_processing import resume_download as RD
from automations.oat_processing import run as R

TWICE = "Plano, TX 75093\n4695550198\n\n\n4695550198\nname@example.com"


def _viewer(text):
    return next((m.group(0).strip() for m in R._PHONE_RE.finditer(text)
                 if R._real_phone(m.group(0))), None)


class PhoneEdges(unittest.TestCase):
    def test_printed_twice(self):
        self.assertEqual(PL.digits10(_viewer(TWICE)), "4695550198")
        self.assertEqual(PL.digits10(RD.phone_from_text(TWICE)), "4695550198")

    def test_stitched_number_is_refused(self):
        self.assertIsNone(PL.digits10("198\n\n\n4695550"))
        self.assertFalse(R._fill_phone_field(None, "198\n4695550"))

    def test_everyday_forms_still_read(self):
        for t in ("(469) 555-0198", "469.555.0198", "+1 469 555 0198",
                  "+14695550198", "1-469-555-0198", "469-\n555-\n0198",
                  "Phone:4695550198|Dallas"):
            self.assertEqual(PL.digits10(_viewer(t)), "4695550198", t)
            self.assertEqual(PL.digits10(RD.phone_from_text(t)), "4695550198", t)


if __name__ == "__main__":
    unittest.main()
