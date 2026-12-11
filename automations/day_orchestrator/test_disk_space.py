"""disk_report reads du output right and points at where the space SITS.

    python -m unittest automations.day_orchestrator.test_disk_space
"""
import unittest

from automations.day_orchestrator import disk_space as D
from automations.day_orchestrator import mini_control as M

G = 1024 * 1024  # 1 GB in du's KB


def du(rows):
    return "\n".join(f"{kb}\t{path}" for path, kb in rows)


class ParseDu(unittest.TestCase):
    def test_reads_kb_lines_and_skips_noise(self):
        text = du([("/Users/l/a", 5), ("/Users/l", 9)]) + \
            "\ndu: /Users/l/x: Permission denied\n"
        self.assertEqual(D.parse_du(text),
                         {"/Users/l/a": 5 * 1024, "/Users/l": 9 * 1024})


    def test_data_volume_paths_read_as_plain_paths(self):
        text = du([("/System/Volumes/Data/Users/l/a", 5),
                   ("/System/Volumes/Data", 9)])
        self.assertEqual(D.parse_du(text), {"/Users/l/a": 5 * 1024, "/": 9 * 1024})


class Unreadable(unittest.TestCase):
    def test_lists_only_the_outermost_denied_folders(self):
        err = "\n".join([
            "du: /System/Volumes/Data/Users/other: Permission denied",
            "du: /System/Volumes/Data/Users/other/Library: Permission denied",
            "du: /System/Volumes/Data/Users/l/Library/Mail: Operation not permitted",
            "du: something else entirely",
        ])
        self.assertEqual(D.parse_unreadable(err),
                         ["/Users/l/Library/Mail", "/Users/other"])


class HotSpots(unittest.TestCase):
    def test_names_the_deep_folder_not_its_parents(self):
        sizes = D.parse_du(du([
            ("/Users/l/Library/Caches/ms-playwright", 140 * G),
            ("/Users/l/Library/Caches", 142 * G),
            ("/Users/l/Library", 150 * G),
            ("/Users/l", 160 * G),
        ]))
        spots = [p for p, _ in D.hot_spots(sizes)]
        self.assertEqual(spots[0], "/Users/l/Library/Caches/ms-playwright")
        self.assertNotIn("/Users/l/Library", spots)
        self.assertNotIn("/Users/l", spots)

    def test_a_folder_full_of_its_own_files_counts(self):
        # output/ is 30 GB but no single sub-folder of 2 GB+ explains it.
        sizes = D.parse_du(du([
            ("/Users/l/repo/output/a", 1 * G),
            ("/Users/l/repo/output", 30 * G),
            ("/Users/l/repo", 31 * G),
        ]))
        self.assertEqual(D.hot_spots(sizes)[0][0], "/Users/l/repo/output")

    def test_small_folders_are_never_hot(self):
        sizes = D.parse_du(du([("/Users/l/tiny", 1024)]))
        self.assertEqual(D.hot_spots(sizes), [])


class Wiring(unittest.TestCase):
    def test_disk_report_is_a_read_lane_action(self):
        self.assertIn("disk_report", M.READONLY_ACTIONS)
        self.assertIs(M.ACTIONS["disk_report"], M._action_disk_report)


if __name__ == "__main__":
    unittest.main()
