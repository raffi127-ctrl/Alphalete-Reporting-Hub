"""12/15 audit: Tre's thread switched to "• Name - notes. Job Title: X" lines,
and Algemar's 1st-rounds thread went up titled "EOD - 12/15 - SE7EN SUMMIT"."""
import unittest

from automations.ad_photo_threads import collect, config

TRE_REPLY = ("9 am\n\n\u2022 Pat Example - Grocery shopper. ASAP. Job Title: "
             "AT&amp;T Sales Associate:white_check_mark: (3:star:)\n"
             "\u2022 Sam Sample - :x:Not a good fit . *Job Title:* Entry-Level Sales Associate")


class _Cl:
    def conversations_history(self, channel, oldest, limit=200, cursor=None, latest=None):
        return {"messages": [{"ts": "1797359796.709419", "text": "*First Rounds 12/15*"}]}


class TreLabeledLines(unittest.TestCase):
    def setUp(self):
        config.use(config.office("tre"))
        self._replies = collect._replies
        collect._replies = lambda cl, ts, ch=None: [{"ts": "1797360018.380069", "text": TRE_REPLY}]
        collect._SLACK_ROWS.clear()

    def tearDown(self):
        collect._replies = self._replies
        collect._SLACK_ROWS.clear()

    def test_read_with_multi_only(self):
        rows = collect.slack_rows(_Cl(), multi_only=True)
        got = {r[config.COL_NAME]: (r[config.COL_TITLE], r[config.COL_QUALIFY]) for r in rows}
        self.assertEqual(got["Pat Example"], ("AT&T Sales Associate", "Qualify"))
        self.assertEqual(got["Sam Sample"][1], "Disqualify")

    def test_other_multi_only_office_unchanged(self):
        config.use(config.office("jacob"))
        collect._SLACK_ROWS.clear()
        self.assertEqual(collect.slack_rows(_Cl(), multi_only=True), [])


class AlgemarEodTitle(unittest.TestCase):
    def test_titles(self):
        rx = config.office("algemar")["sources"][0]["thread_re"]
        for t in ("*EOD - 12/15 - SE7EN SUMMIT ACQUISITIONS*",
                  "*SE7EN SUMMIT ACQUISITIONS - December 14th - 1st Rounds*"):
            self.assertTrue(rx.search(t), t)
        for t in (":clipboard: *1st Round Scorecards \u2014 Algemar Kennel's office*",
                  "Lucy Processed Resumes for Tuesday Dec 15th - 0"):
            self.assertFalse(rx.search(t), t)

    def test_earliest_post_wins(self):
        rx = config.office("algemar")["sources"][0]["thread_re"]

        class Cl:
            def conversations_history(self, channel, oldest, latest, limit=200):
                return {"messages": [
                    {"ts": "1797371847.1", "text": "*EOD - 12/15 - SE7EN SUMMIT ACQUISITIONS*"},
                    {"ts": "1797345580.462269", "text": "*EOD - 12/15 - SE7EN SUMMIT ACQUISITIONS*"}]}
        import datetime as dt
        config.use(config.office("algemar"))
        got = collect.find_thread(Cl(), rx, dt.date(2026, 12, 15))
        self.assertEqual(got["ts"], "1797345580.462269")

    def test_eod_recap_never_beats_the_mornings_thread(self):
        """12/17: the recap has the date in mm/dd, the real thread spells it."""
        rx = config.office("algemar")["sources"][0]["thread_re"]

        class Cl:
            def conversations_history(self, channel, oldest, latest, limit=200):
                return {"messages": [
                    {"ts": "1797544939.410609", "text": "*EOD - 12/17 - SE7EN SUMMIT ACQUISITIONS*"},
                    {"ts": "1797517036.243449",
                     "text": "*SE7EN SUMMIT ACQUISITIONS - December 17th - 1st Rounds*"}]}
        import datetime as dt
        config.use(config.office("algemar"))
        got = collect.find_thread(Cl(), rx, dt.date(2026, 12, 17))
        self.assertEqual(got["ts"], "1797517036.243449")


if __name__ == "__main__":
    unittest.main()
