"""Pretend people. Nothing real is opened."""
import unittest

from carlos_sterling import roadmap as R
from carlos_sterling import status


class Roadmap(unittest.TestCase):
    def test_names(self):
        self.assertTrue(R.fits("Jane Marie Doe", "Jane Doe"))
        self.assertFalse(R.fits("Jane Doe", "John Doe"))
        self.assertFalse(R.fits("Jane Doe", "Jane Roe"))

    def test_cells(self):
        self.assertEqual(R.squeeze({"text": "", "html": ""}), "")
        self.assertEqual(R.squeeze({"text": "12/21/26 11:00 AM", "html": "<i class='fa fa-check'>"}), "g||12/21/26")
        self.assertEqual(R.squeeze({"text": "Photo", "html": "<div class='label label-danger'>"}), "r|Photo|")
        self.assertEqual(R.squeeze({"text": "Pending", "html": "<div class='label label-warning'>"}), "-|Pending|")

    def test_only_who_was_asked_and_never_their_contact_block(self):
        c = lambda t: {"text": t, "html": ""}
        out = R.answer(["Jane Doe"], {"X": (["Name", "Service"], [
            ("Jane Doe", [c("Jane 555-0100"), c("Yes")]), ("Al Roe", [c("Al"), c("Yes")])])})
        self.assertEqual(out["X"], {"steps": ["Service"], "on_it": 2, "people": {"Jane Doe": {"Jane Doe": ["-|Yes|"]}}})
        self.assertNotIn("555", str(out)); self.assertNotIn("Roe", str(out))

    def test_reached_through_the_same_job(self):
        self.assertEqual(status.run_job({"what": "roadmap"})["error"], "nobody in the job")


if __name__ == "__main__":
    unittest.main()
