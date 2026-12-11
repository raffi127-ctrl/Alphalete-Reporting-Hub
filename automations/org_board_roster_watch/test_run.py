"""python -m unittest automations.org_board_roster_watch.test_run"""
import unittest

from automations.org_board_roster_watch import run as W


def R(*pairs):
    return {f"{t}|{n.lower()}": [t, n] for t, n in pairs}


OLD = R(("B2B", "Ann Lee"), ("Raf's captainship", "Ann Lee"), ("BOX", "Bo Diaz"))


class Watch(unittest.TestCase):
    def test_team_names_fold(self):
        for o in ("EVELIZ'S CAPTAIN TEAM", "EVELIZ CAPTAINSHIP", "Eveliz's Captainship Team"):
            self.assertEqual(W.team_name(o, "x"), "Eveliz's captainship")
        self.assertEqual(W.team_name("ALPHALETE ORG", "BOX"), "BOX")
        self.assertEqual(W.team_name("TRANG'S ORG", "x"), "Trang's Org")

    def settle(self, now, reads):
        it = iter(reads)
        return W.settled(now, OLD, lambda: next(it), sleep=lambda _s: None)

    def test_no_change_reads_once(self):
        self.assertEqual(self.settle(OLD, []), OLD)

    def test_change_needs_two_matching_reads(self):
        half = {**OLD, **R(("BOX", "Cy Fox"))}
        done = {**half, **R(("B2B", "Cy Fox"))}
        self.assertEqual(self.settle(half, [done, done]), done)
        self.assertEqual(self.settle(half, [OLD]), OLD)      # put back

    def test_board_that_never_settles_fails(self):
        with self.assertRaises(RuntimeError):
            self.settle(R(("BOX", "x")), [R(("BOX", f"p{i}")) for i in range(W.TRIES)])

    def test_diff_and_message(self):
        new = R(("B2B", "Ann Lee"), ("BOX", "Cy Fox"))
        added, removed = W.diff(OLD, new)
        self.assertEqual(added, {"Cy Fox": {"teams": ["BOX"], "whole": True}})
        self.assertEqual(removed["Ann Lee"], {"teams": ["Raf's captainship"], "whole": False})
        self.assertTrue(removed["Bo Diaz"]["whole"])
        msg = W.message(added, removed, "http://x")
        self.assertIn("• Ann Lee: Raf's captainship (still on the board elsewhere)", msg)
        self.assertIn("• Bo Diaz: BOX\n", msg)


if __name__ == "__main__":
    unittest.main()
