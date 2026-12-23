"""The knock boards of a B2B office without a Lucy ECO computer. No network."""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.b2b_metrics import knocks_thread as KT, offices
from automations.rashad_metrics import knocks_pull as KP
from automations.total_knocks import pull as TP

WED = dt.date(2026, 12, 23)


def _row(rep, n):
    row = {c: 2 for c in KP._B2B_ATT_COLUMNS_V3}
    row.update({TP.COL_ID: "1", TP.COL_REP: rep, TP.COL_TOTAL_KNOCKS: n,
                TP.COL_TOTAL_LEADS_KNOCKED: n, TP.COL_TOTAL_TALK_TO: 5,
                TP.COL_FIRST_KNOCK: "10:05 AM", TP.COL_LAST_KNOCK: "5:40 PM",
                TP.COL_TOTAL_GAPS: "35"})
    return row


class KnocksThread(unittest.TestCase):
    def setUp(self):
        self.o = offices.get("darius")
        self.dir = Path(tempfile.mkdtemp())
        p = mock.patch.object(KT, "_add_consumer", lambda o, d, rows: rows)
        p.start()
        self.addCleanup(p.stop)

    def _build(self, today, by_day):
        with mock.patch("automations.knocks_running_week.week.days_for",
                        return_value={self.o.owner: by_day}):
            return KT.build(self.o, today, self.dir)

    def test_midweek_is_yesterday_plus_the_week_so_far(self):
        got = self._build(WED, {dt.date(2026, 12, 21): [_row("Test One", 40)],
                                dt.date(2026, 12, 22): [_row("Test Two", 30)]})
        self.assertEqual(["day", "week"], [p[0] for p in got])
        self.assertIn("Dec 22", got[0][1])
        self.assertIn("(week so far)", got[1][1])
        self.assertTrue(all(f.exists() for p in got for f in p[2]))

    def test_nobody_knocked_posts_nothing(self):
        self.assertEqual([], self._build(WED, {dt.date(2026, 12, 21): [],
                                               dt.date(2026, 12, 22): []}))

    def test_a_day_that_could_not_be_read_is_a_failure(self):
        with self.assertRaises(RuntimeError):
            self._build(WED, {dt.date(2026, 12, 21): [_row("Test One", 40)]})

    def test_a_retry_sends_only_what_did_not_go_out(self):
        state = self.dir / "posted.json"
        state.write_text(json.dumps(["day"]), encoding="utf-8")
        png = self.dir / "x.png"
        client = mock.Mock()
        smp = "automations.shared.slack_metrics_post."
        with mock.patch(smp + "ensure_named_thread",
                        return_value={"thread_ts": "1"}), \
                mock.patch(smp + "_client", return_value=client):
            KT.post(self.o, WED, [("day", "a", [png]), ("week", "b", [png])],
                    state)
        self.assertEqual(1, client.files_upload_v2.call_count)

    def test_never_posts_without_a_channel(self):
        if not self.o.channel_id.startswith("U"):
            self.skipTest("he has his channel")
        self.assertEqual(1, KT.run("darius", WED, live=True))

    def test_he_is_read_under_the_b2b_campaign(self):
        self.assertEqual("2", KP.campaign_for_office("Darius Sessions"))


if __name__ == "__main__":
    unittest.main()
