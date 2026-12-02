import unittest

from automations.icd_alerts import offices as O


class BareIdCodeRowTest(unittest.TestCase):
    """Aiden 2026-12-01: his sheet approval was cleared by a reinstall, the
    poster fell back to his code row ("C0CES186PGC",) and crashed on .name
    every tick -- no sales posted from 13:02 PT."""

    def test_code_row_bare_id_comes_back_as_channel(self):
        office = O.OFFICES["aiden"]._replace(channels=("C0CES186PGC",))
        targets, held = O.destinations(office, None)
        self.assertFalse(held)
        self.assertEqual([t.id for t in targets], ["C0CES186PGC"])
        self.assertEqual(", ".join(t.name for t in targets), "C0CES186PGC")

    def test_every_code_row_resolves_to_channels(self):
        for key, office in O.OFFICES.items():
            targets, _ = O.destinations(office, None)
            for t in targets:
                self.assertIsInstance(t, O.Channel, key)

    def test_approved_channels_pass_through(self):
        ch = O.Channel("C1", "#room")
        targets, held = O.destinations(O.OFFICES["aiden"], [ch])
        self.assertEqual(targets, [ch])
        self.assertFalse(held)


if __name__ == "__main__":
    unittest.main()
