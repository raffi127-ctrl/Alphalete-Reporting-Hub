"""A week whose Credico was typed in by hand carries no 'not available' note.

    python -m unittest automations.override_bulletin.test_credico_by_hand
"""
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

from automations.override_bulletin import dd_data as D


def _failing_credico():
    mod = types.ModuleType("automations.credico.report")
    def pull(*a, **k):
        raise RuntimeError("no Credico workbook")
    mod.pull = pull
    return mod


class CredicoByHand(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"11.29.26": "Rafael +$12,940.83"}, f)
        self.addCleanup(os.remove, self.path)

    def _fold(self, week):
        problems, blocking = [], []
        with mock.patch.dict(sys.modules,
                             {"automations.credico.report": _failing_credico()}), \
             mock.patch.object(D, "CREDICO_BY_HAND", self.path), \
             mock.patch.object(D.credico_loaded_by_hand, "__defaults__", (self.path,)):
            info = D._fold_credico("auto", week, {}, {}, problems, blocking)
        return info, problems

    def test_hand_loaded_week_has_no_note(self):
        info, problems = self._fold("11.29.26")
        self.assertFalse(info.get("pending"))
        self.assertEqual(problems, [])

    def test_other_week_still_flags_pending(self):
        info, problems = self._fold("12.6.26")
        self.assertTrue(info.get("pending"))
        self.assertEqual(len(problems), 1)

    def test_real_file_lists_11_29(self):
        self.assertIn("Rafael", D.credico_loaded_by_hand("11.29.26"))


if __name__ == "__main__":
    unittest.main()
