"""python -m unittest automations.personality.test_front_desk"""
import random
import unittest
from unittest import mock

import gspread

from automations.personality import bot, email_results as ER
from automations.personality import front_desk as FD


class FrontDesk(unittest.TestCase):
    def setUp(self):
        self.data, self.cfg = FD.load()

    def best(self, sign):
        return {i: max(bot.TYPES, key=lambda t: sign * sum(
            FD._points(r[t], tr) for tr in self.cfg["traits"].values()))
            for i, r in enumerate(self.data["rows"], 1)}

    def test_good_picks_strong_bad_picks_low(self):
        good, bad = (FD.fit(self.data, self.cfg, self.best(s)) for s in (1, -1))
        self.assertGreater(good, 95)
        self.assertLess(bad, 5)

    def test_random_tapping_is_not_strong(self):
        rng = random.Random(1)
        got = [FD.fit(self.data, self.cfg, {
            i: rng.choice(bot.TYPES) for i in range(1, 41)})
            for _ in range(2000)]
        self.assertTrue(40 < sum(got) / len(got) < 50, sum(got) / len(got))
        self.assertLess(sum(g >= FD.FIT_BANDS[1] for g in got) / len(got), .06)

    def test_misspelled_trait_word_is_refused(self):
        cfg = FD.load_config()
        cfg["traits"]["calm"]["plus"].append("Calmm")
        with mock.patch.object(FD, "load_config", return_value=cfg):
            with self.assertRaisesRegex(ValueError, "Calmm"):
                FD.load()

    def test_applicants_are_never_asked_if_depressed(self):
        words = [" ".join(FD.shown(r, t, self.cfg)).lower()
                 for r in self.data["rows"] for t in bot.TYPES]
        self.assertFalse([w for w in words if "depress" in w])

    def test_everything_else_is_the_original_test(self):
        self.assertEqual(list(self.cfg["swap"]), ["Depressed"])
        self.assertEqual(self.data, bot.load())

    def test_row_matches_header(self):
        row = FD.sheet_row(self.data, self.cfg, "A", "a@b.co", "2145550100", "0123" * 10)
        self.assertEqual(len(row), len(FD.header(self.cfg)))

    def test_save_builds_tab_then_appends_raw(self):
        head = FD.header(self.cfg)
        ws = mock.Mock(id=7)
        ws.row_values.return_value = head
        sh = mock.Mock()
        sh.worksheet.side_effect = gspread.WorksheetNotFound
        sh.add_worksheet.return_value = ws
        gc = mock.Mock()
        gc.open_by_key.return_value = sh
        FD.save(gc, ["x"], self.cfg)
        sh.batch_update.assert_called_once()
        self.assertEqual(ws.append_row.call_args[1]["value_input_option"],
                         "RAW")

    def test_changed_header_is_refused(self):
        gc = mock.Mock()
        ws = gc.open_by_key.return_value.worksheet.return_value
        ws.row_values.return_value = ["Something else"]
        with self.assertRaises(RuntimeError):
            FD.save(gc, ["x"], self.cfg)
        ws.append_row.assert_not_called()


class Email(unittest.TestCase):
    def setUp(self):
        self.data, self.cfg = FD.load()
        self.head = FD.header(self.cfg)
        self.row = [str(c) for c in FD.sheet_row(
            self.data, self.cfg, "<b>Jo</b>", "a@b.co", "2145550100",
            "0123" * 10)]

    def ws(self, *rows):
        ws = mock.Mock()
        ws.get_all_values.return_value = [self.head] + list(rows)
        return ws

    def test_mails_only_unsent_and_stamps(self):
        done = self.row[:-1] + ["2027-01-01"]
        ws, send = self.ws(done, self.row), mock.Mock()
        self.assertEqual(ER.run(ws, self.cfg, send, ["x@y.co"]), 1)
        self.assertEqual(send.call_args[1]["to"], ["x@y.co"])
        self.assertEqual(ws.update_cell.call_args[0][:2], (3, len(self.head)))
        self.assertNotIn("<b>Jo", send.call_args[0][1])
        self.assertIn("2145550100", send.call_args[0][1])

    def test_primary_and_secondary_match_the_slack_scoring(self):
        picks = "2" * 18 + "3" * 12 + "0" * 6 + "1" * 4
        row = FD.sheet_row(self.data, self.cfg, "Jo", "a@b.co", "1", picks)
        for body in ER.build(dict(zip(self.head, row)), self.cfg)[1:]:
            self.assertIn("Primary: Perfect Melancholy (18)", body)
            self.assertIn("Secondary: Peaceful Phlegmatic (12)", body)

    def test_failed_send_is_loud_and_unstamped(self):
        ws = self.ws(self.row)
        with self.assertRaises(RuntimeError):
            ER.run(ws, self.cfg, mock.Mock(side_effect=OSError("x")),
                   ["x@y.co"])
        ws.update_cell.assert_not_called()

    def test_no_recipients_is_an_error(self):
        sh = mock.Mock()
        sh.worksheet.return_value.col_values.return_value = ["Results Go To"]
        with self.assertRaises(RuntimeError):
            ER.recipients(sh)

    def test_dry_run_never_stamps(self):
        ws = self.ws(self.row)
        ER.run(ws, self.cfg, mock.Mock(), ["x@y.co"], dry_run=True)
        ws.update_cell.assert_not_called()


if __name__ == "__main__":
    unittest.main()
