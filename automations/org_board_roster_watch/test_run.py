"""python -m unittest automations.org_board_roster_watch.test_run"""
import unittest
from unittest import mock

from automations.org_board_roster_watch import run as W


def R(*pairs):
    return {f"{t}|{n.lower()}": [t, n] for t, n in pairs}


OLD = R(("B2B", "Ann Lee"), ("Retail NL", "Ann Lee"), ("BOX", "Bo Diaz"))


class Watch(unittest.TestCase):
    def test_stops_at_first_captainship(self):
        rows = [{"owner": o, "table": t, "name": n} for o, t, n in (
            (W.ORG, "BOX", "Bo Diaz"), (W.ORG, "BOX", "Bo  Diaz"),
            ("Raf's Captainship Team", "Fiber", "Cy Fox"), (W.ORG, "B2B", "Ann Lee"))]
        with mock.patch.object(W.rr, "index_rep_rows", return_value=rows):
            self.assertEqual(W.roster([]), R(("BOX", "Bo Diaz")))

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
        self.assertEqual(removed["Ann Lee"], {"teams": ["Retail NL"], "whole": False})
        self.assertTrue(removed["Bo Diaz"]["whole"])
        msg = W.message(added, removed, "http://x")
        self.assertIn("• Ann Lee: Retail NL (still in another campaign)", msg)
        self.assertIn("• Bo Diaz: BOX\n", msg)


if __name__ == "__main__":
    unittest.main()
