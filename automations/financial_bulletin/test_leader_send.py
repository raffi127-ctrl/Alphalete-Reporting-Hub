"""python -m unittest automations.financial_bulletin.test_leader_send"""
import argparse
import datetime as dt
import unittest
from unittest import mock

from automations.financial_bulletin import leader_send as L
from automations.financial_bulletin import run as FB

NODES = [
    {"name": "Rafael Hidalgo", "parent": None},
    {"name": "Carlos Hidalgo", "parent": 0},
    {"name": "Cody Cannon", "parent": 1},
    {"name": "MJ Malhas", "parent": 1},
    {"name": "Cody Cannon", "parent": 0},
    {"name": "Salik Malick", "parent": 0},
    {"name": "Hammad Haque", "parent": 5},
    {"name": "Jacob Dover", "parent": 6},
    {"name": "Kash Rai", "parent": 0},
]
OWNERS = ["Cody Cannon", "Boaktear Chowdhury (Akib/MJ)", "Salik Mallick", "Hammad Haque",
          "Jacob Dover", "Kash Rai", "Carissa Ng", "Raf Hidalgo"]


class Line(unittest.TestCase):
    def line(self, head):
        with mock.patch("automations.override_bulletin.rcs_ncs_data._parse_tree",
                        return_value=NODES):
            return FB.line_of(OWNERS, [], head)

    def test_whole_line_and_nobody_else(self):
        self.assertEqual(self.line("Salik Malick"),
                         ["Salik Mallick", "Hammad Haque", "Jacob Dover"])

    def test_on_the_tree_twice_and_joint_tab(self):
        self.assertEqual(self.line("Carlos Hidalgo"),
                         ["Cody Cannon", "Boaktear Chowdhury (Akib/MJ)"])

    def test_unknown_leader_is_an_error_not_an_empty_mail(self):
        with self.assertRaises(RuntimeError):
            self.line("Nobody Here")


class Sending(unittest.TestCase):
    def test_not_live_never_reaches_a_leader(self):
        with mock.patch.object(L, "LIVE", False), \
                mock.patch.object(L.FB, "read_owners") as read, \
                mock.patch.object(L.SE, "send") as send:
            L.weekly_pass()
            self.assertEqual(L.main(["--send"]), 1)
        read.assert_not_called()
        send.assert_not_called()

    def one(self, to, leader=2):
        d = dt.date(2026, 12, 27)
        owners = {o: {"Total Funds Available": {d: 1.0}} for o in OWNERS}
        a = argparse.Namespace(send=True, to=to, force=True, only=None)
        with mock.patch("automations.override_bulletin.rcs_ncs_data._parse_tree",
                        return_value=NODES), \
                mock.patch.object(L, "_book_id", return_value="x"), \
                mock.patch.object(L.FB, "write") as write, \
                mock.patch.object(L.rfill, "open_by_key"), \
                mock.patch.object(L.rfill, "_client"), \
                mock.patch.object(L.rfill, "_retry"), \
                mock.patch.object(L.E, "capture", return_value=[]), \
                mock.patch.object(L, "_state_path") as state, \
                mock.patch.object(L.SE, "send") as send:
            L._one(L.LEADERS[leader], owners, [d], [], a)
        return send.call_args[0][0], write.call_args[0][0], state.return_value

    def test_old_emailed_books_are_held(self):
        d = dt.date(2026, 12, 13)
        a = argparse.Namespace(send=True, to=None, force=False, only=None)
        with mock.patch.object(L.emailed_books, "read_owners", return_value={
                "Starr Rodenhurst": {"Total Funds Available": {d: 1.0}}}), \
                mock.patch.object(L.ES, "today_central", return_value=dt.date(2026, 12, 31)), \
                mock.patch.object(L, "_state_path") as state, \
                mock.patch.object(L.E, "_warn") as warn, \
                mock.patch.object(L.SE, "send") as send:
            state.return_value.exists.return_value = False
            L._one(L.LEADERS[3], {}, [], [], a)
        send.assert_not_called()
        warn.assert_called_once()

    def test_sample_header_names_only_the_sample_address(self):
        msg, _rows, state = self.one("me@x")
        self.assertEqual(msg["To"], "me@x")
        state.write_text.assert_not_called()

    def test_only_carlos_copies_maud_and_never_on_a_sample(self):
        self.assertEqual([x.key for x in L.LEADERS if x.cc], ["carlos"])
        self.assertEqual(self.one(None, 1)[0]["Cc"], "maudmiller4@gmail.com")
        self.assertIsNone(self.one("me@x", 1)[0]["Cc"])

    def test_leader_mail_holds_only_their_org(self):
        msg, rows, state = self.one(None)
        self.assertEqual(msg["To"], "salikmallick6@gmail.com")
        text = str(rows)
        self.assertIn("Jacob Dover", text)
        self.assertNotIn("Kash Rai", text)
        self.assertNotIn("Cody Cannon", text)
        state.write_text.assert_called_once()


if __name__ == "__main__":
    unittest.main()
