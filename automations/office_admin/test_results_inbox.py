"""The other offices' Sterling results inbox: each email downloaded once.

2026-12-22: every hourly bg_check_sync run re-downloaded 45 days of this inbox
one message at a time and was ended at its 45-minute cap (0 of 14 finished).

    python -m unittest automations.office_admin.test_results_inbox
"""
from __future__ import annotations

import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from automations.bg_check_sync import email_source as ES
from automations.bg_check_sync.test_email_cache import FakeIMAP
from automations.icd_alerts import code_answer as CA
from automations.office_admin import roster_publish as RP


def _classify(sender, subject, body, date="", source_id=""):
    return types.SimpleNamespace(source_id=source_id)


class ResultsInbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pw = Path(tmp.name) / "pw"
        pw.write_text("abcd efgh", encoding="utf-8")
        for p in (mock.patch.object(ES, "CACHE_DIR", Path(tmp.name)),
                  mock.patch.object(ES.parse, "classify", side_effect=_classify),
                  mock.patch.object(CA, "RESULTS_APP_PW", pw),
                  mock.patch.object(RP, "_results_office_map", return_value={
                      "office1@gmail.com": "ana", "office2@gmail.com": "bo"})):
            p.start()
            self.addCleanup(p.stop)

    def _run(self, imap):
        with mock.patch.object(ES, "_connect", return_value=imap) as c:
            out = RP.results_inbox_events()
        self.assertEqual(c.call_args[0], (CA.RESULTS_INBOX, "abcdefgh"))
        return {k: [e.source_id for e in v] for k, v in out.items()}

    def test_routed_by_forwarding_address_and_strangers_dropped(self):
        self.assertEqual(self._run(FakeIMAP([1, 2, 3])), {"ana": ["1"], "bo": ["2"]})

    def test_second_run_downloads_only_new_mail_same_answer(self):
        first = self._run(FakeIMAP([1, 2, 3]))
        imap = FakeIMAP([1, 2, 3, 4])
        self.assertEqual(self._run(imap), first)
        self.assertEqual(imap.fetched, [[4]])

    def test_a_run_cut_short_keeps_what_it_read(self):
        class Dies(FakeIMAP):
            def uid(self, cmd, *a):
                if cmd == "FETCH" and self.fetched:
                    raise KeyboardInterrupt
                return super().uid(cmd, *a)
        with self.assertRaises(KeyboardInterrupt):
            self._run(Dies(range(1, 81)))
        imap = FakeIMAP(range(1, 81))
        self._run(imap)
        self.assertEqual(imap.fetched, [list(range(51, 81))])

    def test_mail_saved_without_the_forwarder_is_read_again_once(self):
        # icd_onboarding.bg_status saved this inbox before "xff"/"to" existed.
        first = self._run(FakeIMAP([1, 2, 3]))
        msgs = ES._load_cache("7", CA.RESULTS_INBOX)
        for f in msgs.values():
            f.pop("xff"), f.pop("to")
        ES._save_cache("7", msgs, CA.RESULTS_INBOX)
        imap = FakeIMAP([1, 2, 3])
        self.assertEqual(self._run(imap), first)
        self.assertEqual(imap.fetched, [[1, 2, 3]])
        again = FakeIMAP([1, 2, 3])
        self._run(again)
        self.assertEqual(again.fetched, [])

    def test_does_not_share_rafs_cache_file(self):
        self.assertNotEqual(ES._cache_path(), ES._cache_path(CA.RESULTS_INBOX))


if __name__ == "__main__":
    unittest.main()
