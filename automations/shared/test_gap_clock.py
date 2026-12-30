import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from automations.shared import gap_clock as G

NOW = dt.datetime(2026, 12, 29, 17, 0)


def ago(m):
    return NOW - dt.timedelta(minutes=m)


class GapClockTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = mock.patch.object(G, "STORE", Path(d.name))
        p.start()
        self.addCleanup(p.stop)

    def test_a_sale_restarts_and_never_lengthens(self):
        G.record("raf", ["JEVON WILEY"], ago(4))
        s = G.sale_minutes(["raf"], NOW)
        self.assertEqual(G.restarted("Jevon T. Wiley", 147, s), 4)
        self.assertEqual(G.restarted("Jevon Wiley", 2, s), 2)
        self.assertEqual(G.restarted("Mason Odonnell", 40, s), 40)

    def test_minutes_run_again_after_the_sale(self):
        G.record("raf", ["Jevon Wiley"], ago(25))
        got = G.restart_gaps([{"name": "Jevon Wiley", G.GAP_FIELD: 147},
                              {"name": "Zoria Johnson", G.GAP_FIELD: 33}],
                             G.sale_minutes(["raf"], NOW), 15)
        self.assertEqual([g[G.GAP_FIELD] for g in got], [25, 33])

    def test_a_fresh_seller_is_off_the_list(self):
        G.record("raf", ["Jevon Wiley"], ago(4))
        self.assertEqual(G.restart_gaps([{"name": "Jevon Wiley", G.GAP_FIELD: 147}],
                                        G.sale_minutes(["raf"], NOW), 15), [])

    def test_latest_sale_wins_rooms_and_days_stay_apart(self):
        G.record("a", ["Jo Diaz"], ago(60))
        G.record("a", ["Jo Diaz"], ago(10))
        G.record("b", ["Al Reed"], ago(5))
        self.assertEqual(G.sale_minutes(["a"], NOW), {"jo diaz": 10})
        self.assertEqual(G.sale_minutes(["a"], NOW + dt.timedelta(days=1)), {})

    def test_unreadable_store_changes_nothing(self):
        (G.STORE / "raf.json").write_text("{oops")
        self.assertEqual(G.sale_minutes(["raf"], NOW), {})

    def test_gp_tag_and_one_word_names(self):
        s = {"anairt triana": 6, "isadora puga": 9}
        self.assertEqual(G.restarted("Anairt Triana GP", 50, s), 6)
        self.assertEqual(G.restarted("Isadora GP", 50, s), 9)
        self.assertEqual(G.restarted("Isadora GP", 50, dict(s, **{"isadora lee": 1})), 50)

    def test_running_totals_first_look_stamps_nothing(self):
        self.assertEqual(G.note_totals("nds:carlos", {"a b": 2}, None, NOW), [])
        self.assertEqual(G.note_totals("nds:carlos", {"a b": 3, "c d": 1}, {"a b": 3}, ago(3)), ["c d"])
        self.assertEqual(G.sale_minutes(["nds:carlos"], NOW), {"c d": 3})

    def test_icd_text_and_call_out_use_it(self):
        from automations.icd_alerts import gap_callouts as C, knocks_post as K
        rows = [{"Rep": "Jevon Wiley", "Last Knock": "2:33 PM"},
                {"Rep": "Zoria Johnson", "Last Knock": "4:20 PM"}]
        with mock.patch.object(G, "sale_minutes", return_value={"jevon wiley": 4}):
            text = K._gaps_text(SimpleNamespace(key="x"), rows, NOW, remember=False)
        self.assertNotIn("Jevon", text)
        self.assertIn("Zoria Johnson - 40 min", text)
        picked = C.pick(rows, {}, {}, NOW, {"jevon wiley": 4})
        self.assertEqual([p["name"] for p in picked], ["Zoria Johnson"])


if __name__ == "__main__":
    unittest.main()
