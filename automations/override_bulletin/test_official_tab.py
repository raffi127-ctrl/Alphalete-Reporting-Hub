import unittest

from automations.override_bulletin import fill as F


class WB:
    def get_worksheet_by_id(self, i):
        return ("id", i)

    def worksheet(self, t):
        return ("title", t)


class OfficialTab(unittest.TestCase):
    """Eve 2026-12-25: the bot's tab became the official one and was renamed."""

    def test_opened_by_id_under_either_name(self):
        for t in (None, "Org Overrides Ongoing Report", "Copy of Org Overrides Ongoing Report"):
            self.assertEqual(F.open_tab(WB(), t), ("id", F.BOT_TAB_ID))
        self.assertEqual(F.open_tab(WB(), "Other"), ("title", "Other"))

    def test_the_backup_is_never_written(self):
        class Old:
            title = F.OLD_HAND_TAB

            def row_values(self, n):
                return ["", "12.20.26"]
        self.assertNotEqual(F.OLD_HAND_TAB, F.BOT_TAB)
        with self.assertRaises(RuntimeError):
            F.write_week(Old(), {2: 1.0}, {}, week_label="12.20.26", dry_run=False)


if __name__ == "__main__":
    unittest.main()
