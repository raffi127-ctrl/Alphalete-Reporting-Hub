"""A blank Tableau Package must never print as 'nan' (JD, 2026-12-11:
activated internets showed 'NEW INT - nan' on the ATT Order Log)."""
import unittest

import numpy as np

from automations.uploaded.order_log import _display_package, _NO_PACKAGE


class PackageNanTest(unittest.TestCase):
    def test_blank_new_internet_says_missing(self):
        for blank in (np.nan, None, "", "Null", "nan"):
            out = _display_package("New Internet", blank)
            self.assertNotIn("nan", out.lower().replace(_NO_PACKAGE, ""))
            self.assertEqual(out, f"NEW INT {_NO_PACKAGE}")

    def test_blank_upgrade_internet(self):
        self.assertEqual(_display_package("Upgrade Internet", np.nan),
                         f"UPG INT {_NO_PACKAGE}")

    def test_blank_other_product_stays_blank(self):
        self.assertEqual(_display_package("Wireless", np.nan), "")

    def test_real_package_unchanged(self):
        self.assertEqual(_display_package("New Internet",
                                          "Internet 1000 (Fiber 1 GIG)"),
                         "NEW INT 1 GIG")


if __name__ == "__main__":
    unittest.main()
