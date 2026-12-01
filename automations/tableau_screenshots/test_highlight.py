"""Owners' rows highlighted on their own channel's trackers (Rafael 2026-11-12).

  python -m unittest automations.tableau_screenshots.test_highlight
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

from automations.tableau_screenshots import highlight as H

H._ORG = []          # no Org Tree read from tests; OrgBlueTest sets its own

NAMES = ["CHAN PARK", "STARR RODENHURST", "TRANG CANAVAN", "SAHIL MULTANI"]


def _board(path: Path) -> Path:
    """A tiny Tableau-like table: grey rules, dark borders, one name per row."""
    im = Image.new("RGB", (500, 20 + 16 * len(NAMES)), "white")
    d = ImageDraw.Draw(im)
    for i, n in enumerate(NAMES):
        y = 10 + 16 * i
        d.text((14, y + 2), n, fill="black")
        d.text((300, y + 2), str(10 * (i + 1)), fill="black")
        d.line([(10, y + 15), (480, y + 15)], fill=(200, 200, 200))
    d.line([(10, 10), (10, 10 + 16 * len(NAMES))], fill=(60, 60, 60))
    d.line([(250, 10), (250, 10 + 16 * len(NAMES))], fill=(60, 60, 60))
    im.save(path)
    return path


class RowsTest(unittest.TestCase):
    def test_one_band_per_row_and_paint_turns_it_yellow(self):
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            bands = H.rows_of(Image.open(p))
            self.assertEqual(len(bands), len(NAMES))
            out = H.highlighted(p, "starr", [bands[1]])
            top, bot, segs = bands[1]
            r, g, b = Image.open(out).convert("RGB").getpixel(
                (segs[0][0] + 2, (top + bot) // 2))
            self.assertGreater(r, 200)
            self.assertLess(b, 120)          # yellow, not white
            # the row above is untouched
            self.assertEqual(Image.open(out).convert("RGB").getpixel(
                (segs[0][0] + 2, bands[0][0] + 1)), (255, 255, 255))


class MatchTest(unittest.TestCase):
    def test_exact_truncated_and_wrong(self):
        self.assertTrue(H._matches("STARR RODENHURST", ["Starr Rodenhurst"]))
        self.assertTrue(H._matches("CHRISTOPHER HU", ["Christopher Hurst"]))
        self.assertFalse(H._matches("STEVEN SYKES", ["Starr Rodenhurst"]))
        self.assertFalse(H._matches("STA", ["Starr Rodenhurst"]))
        self.assertTrue(H._matches("GEORGE DELGADO [Fort Myers, FL]",
                                   ["George Delgado"]))

    def test_a_wrong_answer_from_claude_is_dropped(self):
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            fake = [{"name": "Starr Rodenhurst", "band": 3,
                     "text_read": "TRANG CANAVAN"}]
            with mock.patch.object(H, "_ask", return_value=fake):
                self.assertEqual(H.locate(p, {"Starr Rodenhurst":
                                              ["Starr Rodenhurst"]}), {})


class AnswerShapeTest(unittest.TestCase):
    def test_all_caps_name_in_answer_still_counts(self):
        # The model echoes 'STARR RODENHURST' for the key 'Starr Rodenhurst'.
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            fake = [{"name": "STARR RODENHURST", "band": 2,
                     "text_read": "STARR RODENHURST"}]
            with mock.patch.object(H, "_ask", return_value=fake):
                got = H.locate(p, {"Starr Rodenhurst": ["Starr Rodenhurst"]})
            self.assertEqual(list(got), ["Starr Rodenhurst"])

    def test_cut_off_name_in_answer_maps_to_the_one_person_it_fits(self):
        # B2B board prints 'CARLOS HIDAL..'; Claude echoes that as the name.
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            fake = [{"name": "STARR RODENH..", "band": 2,
                     "text_read": "STARR RODENH.."}]
            with mock.patch.object(H, "_ask", return_value=fake):
                got = H.locate(p, {"Starr Rodenhurst": ["Starr Rodenhurst"],
                                   "Sahil Multani": ["Sahil Multani"]})
            self.assertEqual(list(got), ["Starr Rodenhurst"])

    def test_tall_board_is_sliced_without_cutting_a_row(self):
        im = Image.new("RGB", (400, 3000), "white")
        bands = [(y, y + 20, [(0, 399)]) for y in range(0, 2980, 30)]
        t = H.tiles(im, bands)
        self.assertGreater(len(t), 1)
        self.assertEqual([b for _, _, s, e in t for b in range(s, e)],
                         list(range(len(bands))))
        for y0, y1, s, e in t:
            self.assertLessEqual(y1 - y0, 1000 + 30)


class BandRangeTest(unittest.TestCase):
    """Carlos 2026-12-01 ("Our name wasn't highlighted in any of the
    trackers"): on the NDS Tracker's last slice (bands 73-96) Claude gave the
    orange Total beside each name as the band (Carlos 14, George Delgado 9),
    so the paint landed on rows at the TOP of the board."""

    def test_a_number_from_inside_the_table_is_asked_again(self):
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")            # 4 bands; row 2 prints '20'
            first = [{"name": "Starr Rodenhurst", "band": 20, "text_read": "STARR RODENHURST"}]
            second = [{"name": "Starr Rodenhurst", "band": 2, "text_read": "STARR RODENHURST"}]
            with mock.patch.object(H, "_ask", side_effect=[first, second]) as ask:
                got = H.locate(p, {"Starr Rodenhurst": ["Starr Rodenhurst"]})
            bands = H.rows_of(Image.open(p))
            self.assertEqual(got, {"Starr Rodenhurst": [bands[1]]})
            self.assertEqual(ask.call_count, 2)
            self.assertIn("Starr Rodenhurst 20", ask.call_args_list[1][1]["note"])

    def test_still_outside_the_slice_means_no_paint(self):
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            wrong = [{"name": "Starr Rodenhurst", "band": 20, "text_read": "STARR RODENHURST"}]
            with mock.patch.object(H, "_ask", side_effect=[wrong, wrong]):
                self.assertEqual(H.locate(p, {"Starr Rodenhurst": ["Starr Rodenhurst"]}), {})

    def test_good_answers_need_no_second_call(self):
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            good = [{"name": "Starr Rodenhurst", "band": 2, "text_read": "STARR RODENHURST"}]
            with mock.patch.object(H, "_ask", return_value=good) as ask:
                H.locate(p, {"Starr Rodenhurst": ["Starr Rodenhurst"]})
            self.assertEqual(ask.call_count, 1)

    def test_the_last_slice_keeps_its_good_rows_and_fixes_the_bad(self):
        first = [{"name": "Jose Velasquez", "band": 71, "text_read": "JOSE VELASQUEZ"},   # wrong slice
                 {"name": "Carlos Hidalgo", "band": 14, "text_read": "CARLOS HIDALGO"},
                 {"name": "George Delgado", "band": 85, "text_read": "GEORGE DELGADO"}]
        again = [{"name": "Carlos Hidalgo", "band": 76, "text_read": "CARLOS HIDALGO"},
                 {"name": "George Delgado", "band": 9, "text_read": "GEORGE DELGADO"},
                 {"name": "Jose Velasquez", "band": 30, "text_read": "JOSE VELASQUEZ"}]
        with mock.patch.object(H, "_ask", side_effect=[first, again]):
            got = H._ask_slice(None, {}, 73, 96)
        self.assertEqual(sorted((f["name"], f["band"]) for f in got),
                         [("Carlos Hidalgo", 76), ("George Delgado", 85)])

    def test_the_prompt_names_the_slice_band_numbers(self):
        sent = {}

        class Fake:
            def __init__(self, **kw):
                self.messages = self

            def create(self, **kw):
                sent.update(kw)
                return mock.Mock(content=[mock.Mock(type="text", text='{"found": []}')])
        import sys
        import types
        fake_sdk = types.ModuleType("anthropic")
        fake_sdk.Anthropic = Fake          # the runner has the SDK; a test box may not
        with mock.patch.dict(sys.modules, {"anthropic": fake_sdk}), \
             mock.patch("automations.brand_audit.credentials.anthropic_api_key", return_value="k"):
            H._ask(Image.new("RGB", (10, 10), "white"), {"Carlos Hidalgo": ["Carlos Hidalgo"]},
                   73, 96, note="NOTE-X\n")
        text = sent["messages"][0]["content"][1]["text"]
        self.assertIn("run from 73 to 96", text)
        self.assertIn("NOTE-X", text)
        self.assertEqual(sent["model"], H.MODEL)


class TwoOwnerChannelTest(unittest.TestCase):
    def tearDown(self):
        H.FORCE = False

    def test_top_leaders_paints_raf_and_colten(self):
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            bands = H.rows_of(Image.open(p))
            H.FORCE = True
            hl = H.Highlighter(rows=[])
            found = {"Rafael Hidalgo": [bands[0]], "Colten Wright": [bands[2]]}
            with mock.patch.object(H, "locate", return_value=found), \
                    mock.patch.object(H, "spellings", side_effect=lambda o: [o]), \
                    mock.patch.object(H, "highlighted", return_value=Path("x")) as hi:
                hl.png_for("C067TTGFEFR", p)
            self.assertEqual(hi.call_args[0][2], [bands[0], bands[2]])


class OrgBlueTest(unittest.TestCase):
    """Raf/Megan 11/15: owner yellow + the rest of OUR org blue; an owner
    outside the org keeps only their own yellow row."""
    ORG = ["Rafael Hidalgo", "Starr Rodenhurst", "Trang Canavan"]

    def setUp(self):
        H._ORG = list(self.ORG)

    def tearDown(self):
        H._ORG = []
        H.FORCE = False

    def _run(self, channel_owner):
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            b = H.rows_of(Image.open(p))
            found = {"Starr Rodenhurst": [b[1]], "Trang Canavan": [b[2]],
                     "Sahil Multani": [b[3]]}
            H.FORCE = True
            hl = H.Highlighter(rows=[{"key": "x", "owner": channel_owner,
                                      "channel_ids": ["CX"]}])
            with mock.patch.object(H, "org_channel_owners", return_value={}), \
                    mock.patch.object(H, "locate", return_value=found), \
                    mock.patch.object(H, "spellings", side_effect=lambda o: [o]), \
                    mock.patch.object(H, "highlighted", return_value=Path("x")) as hi:
                hl.png_for("CX", p)
            _png, _key, yellow, blue = hi.call_args[0]
            return yellow, blue, b

    def test_org_owner_gets_rest_of_org_blue(self):
        yellow, blue, b = self._run("Starr Rodenhurst")
        self.assertEqual(yellow, [b[1]])
        self.assertEqual(blue, [b[2]])          # Trang; Sahil is not org

    def test_owner_outside_org_gets_only_yellow(self):
        yellow, blue, b = self._run("Sahil Multani")
        self.assertEqual(yellow, [b[3]])
        self.assertEqual(blue, [])

    def test_loose_name_match(self):
        with mock.patch.object(H, "spellings", side_effect=lambda o: [o]):
            self.assertTrue(H.same_person("Nico Murrugarra", "Nicolas Murrugarra"))
            self.assertTrue(H.same_person("Haytham", "Haytham Nagi"))
            self.assertTrue(H.same_person("Salik Mallick", "Salik Malick"))
            self.assertFalse(H.same_person("Jairo Ruiz", "Lizette Ruiz-Conejo"))
            self.assertFalse(H.same_person("Joseph Logan", "Joseph Delgado"))


class WhoTest(unittest.TestCase):
    def tearDown(self):
        H.FORCE = False

    def test_switched_off_means_plain_everywhere(self):
        H.FORCE = False
        with mock.patch.object(H, "LIVE", False),                 mock.patch.object(H, "locate") as loc:
            hl = H.Highlighter(rows=self.ROWS)
            self.assertEqual(hl.png_for("C1", "x.png"), "x.png")
            loc.assert_not_called()

    ROWS = [
        {"key": "starr", "owner": "Starr Rodenhurst", "channel_ids": ["C1"]},
        {"key": "nii", "owner": "Nii Tagoe", "channel_ids": ["C2"]},
        {"key": "joseph", "owner": "Joseph Logan", "emails": ["x@y.z"]},
    ]

    def test_every_owner_slack_channel(self):
        self.assertEqual(H.channel_owners(self.ROWS, orgs={}),
                         {"C1": "Starr Rodenhurst", "C2": "Nii Tagoe"})

    def test_single_owner_org_channels_get_their_owner(self):
        # Megan 11/13: Raf's trackers go to the Alphalete org channels.
        from automations.tableau_screenshots.slack_post import ORG_CHANNELS
        got = H.channel_owners(self.ROWS)
        for c in ORG_CHANNELS["alphalete"]:
            if c != "C067TTGFEFR":
                self.assertEqual(got[c], "Rafael Hidalgo")
        # top-leaders = the whole RC/NC path, from the RCs and NCs report
        from automations.override_bulletin.rcs_ncs_data import LEADERS
        self.assertEqual(got["C067TTGFEFR"], tuple(l["name"] for l in LEADERS))
        self.assertIn("Salik Mallick", got["C067TTGFEFR"])
        self.assertEqual(got["C07J46MQNUX"], ("Carlos Hidalgo", "Nico Murrugarra"))
        for c in ORG_CHANNELS["domin8"]:
            self.assertEqual(got[c], "Atef Choudhury")
        H.FORCE = True
        self.assertEqual(H.Highlighter(rows=self.ROWS).owner_for_org("alphalete"),
                         "Rafael Hidalgo")

    def test_email_owner_found_by_org(self):
        H.FORCE = True
        hl = H.Highlighter(rows=self.ROWS)
        self.assertEqual(hl.owner_for_org("joseph"), "Joseph Logan")

    def test_one_word_owner_matches_full_name(self):
        self.assertTrue(H._matches("HAYTHAM NAGI", ["Haytham"]))

    def test_shared_channel_gets_the_plain_png(self):
        H.FORCE = True
        hl = H.Highlighter(rows=self.ROWS)
        with mock.patch.object(H, "locate") as loc:
            self.assertEqual(hl.png_for("C_ALPHALETE", "x.png"), "x.png")
            loc.assert_not_called()

    def test_owner_channel_gets_its_own_row(self):
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            band = H.rows_of(Image.open(p))[1]
            H.FORCE = True
            hl = H.Highlighter(rows=self.ROWS)
            with mock.patch.object(H, "locate",
                                   return_value={"Starr Rodenhurst": [band]}), \
                    mock.patch.object(H, "spellings", side_effect=lambda o: [o]):
                out = hl.png_for("C1", p, {"id": "att_country"})
            self.assertNotEqual(Path(out), p)
            self.assertTrue(Path(out).exists())
            self.assertEqual(hl.owner_for_org("starr"), "Starr Rodenhurst")
            self.assertEqual(hl.owner_for_org("nope"), "")

    def test_claude_failure_posts_plain_and_switches_off(self):
        H.FORCE = True
        hl = H.Highlighter(rows=self.ROWS)
        with mock.patch.object(H, "locate", side_effect=RuntimeError("no key")), \
                mock.patch.object(H, "spellings", side_effect=lambda o: [o]):
            self.assertEqual(hl.png_for("C1", "a.png"), "a.png")
        with mock.patch.object(H, "locate") as loc:
            self.assertEqual(hl.png_for("C1", "b.png"), "b.png")
            loc.assert_not_called()


if __name__ == "__main__":
    unittest.main()
