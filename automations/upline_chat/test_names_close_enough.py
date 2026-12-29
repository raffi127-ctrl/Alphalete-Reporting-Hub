"""A chat whose name is only a little off still gets its leaders on Wednesday.

Run:  python -m unittest automations.upline_chat.test_names_close_enough
"""
from __future__ import annotations

import unittest
from unittest import mock

import automations.upline_chat as pkg
from automations.upline_chat import chat as CH


class NameTest(unittest.TestCase):

    def test_curly_apostrophe_is_the_same_name(self):
        self.assertTrue(CH.same_name("D\u2019Ana Upline Chat", "D'Ana Upline Chat"))

    def test_different_or_missing_name_is_not(self):
        self.assertFalse(CH.same_name("Ana Upline Chat", "D'Ana Upline Chat"))
        self.assertFalse(CH.same_name("", "D'Ana Upline Chat"))

    def test_usable(self):
        self.assertTrue(CH.usable_name("Ana Upline Chat"))
        for bad in ("", "Upline Chat", " Upline Chat", "Zakire U"):
            self.assertFalse(CH.usable_name(bad), bad)


class FinishTest(unittest.TestCase):
    """finish_pending over a one-chat list, every click faked."""

    def _run(self, now_called, act=None, leave=True):
        chat = {"name": "Dana Test", "chat_id": "c1",
                "chat_name": "Dana Upline Chat", "handles": ["+12145550001"],
                "others": ["+12145550001"]}
        fakes = dict(
            pending_chats=lambda: [chat], _ensure_window=lambda: (0, 0),
            _details_open=lambda: None, _select_first_row=lambda: "",
            _to_top=lambda *a: None, _steps=lambda *a: None,
            _signature=lambda els: ((now_called,),), _still_in=lambda els: True,
            wrong_chat_reason=lambda *a, **k: "",
            chat_name=lambda cid: now_called,
            rename_open_chat=lambda *a: "pressed Done but Messages calls it X",
            leave_open_chat=mock.Mock(return_value=""))
        with mock.patch.multiple(CH, **fakes), \
                mock.patch.object(pkg, "ax", mock.Mock(), create=True), \
                mock.patch.object(CH.time, "sleep"):
            out = CH.finish_pending(leave=leave, act=act, log=lambda *_: None)
            return out["Dana Test"], CH.leave_open_chat

    def test_wednesday_posts_and_leaves_when_the_name_is_close(self):
        act = mock.Mock(return_value="")
        res, left = self._run("Ana Upline Chat", act)
        act.assert_called_once()
        left.assert_called_once()
        self.assertTrue(res["left"])
        self.assertFalse(res["renamed"])

    def test_wednesday_stays_when_the_post_fails(self):
        res, left = self._run("Ana Upline Chat", mock.Mock(return_value="STAY: x"))
        left.assert_not_called()
        self.assertEqual("STAY: x", res["note"])

    def test_wednesday_does_nothing_in_an_unnamed_chat(self):
        act = mock.Mock(return_value="")
        res, left = self._run("", act)
        act.assert_not_called()
        left.assert_not_called()
        self.assertIn("pressed Done", res["note"])

    def test_tuesday_still_reports_a_name_that_is_off(self):
        res, left = self._run("Ana Upline Chat", None, leave=False)
        left.assert_not_called()
        self.assertFalse(res["renamed"])
        self.assertIn("pressed Done", res["note"])


if __name__ == "__main__":
    unittest.main()
