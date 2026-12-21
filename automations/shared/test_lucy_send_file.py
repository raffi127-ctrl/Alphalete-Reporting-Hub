import os
import unittest

from automations.shared import lucy_send_file as L


class RoundTrip(unittest.TestCase):
    def test_bytes_survive_the_tab(self):
        data = os.urandom(L.CHUNK)  # base64 is longer, so this spans several cells
        rows = L.to_rows("report.pdf", "hi there", data)
        self.assertGreater(len(rows), 2)
        self.assertTrue(all(len(r[0]) <= L.CHUNK for r in rows[1:]))
        self.assertEqual(L.from_rows(rows), ("report.pdf", "hi there", data))

    def test_empty_tab_stops(self):
        with self.assertRaises(SystemExit):
            L.from_rows([])
        with self.assertRaises(SystemExit):
            L.from_rows([["report.pdf", ""]])


if __name__ == "__main__":
    unittest.main()
