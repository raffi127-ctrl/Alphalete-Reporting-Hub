"""Owners' rows highlighted on their own channel's trackers (Rafael 2026-11-12).

  python -m unittest automations.tableau_screenshots.test_highlight
"""
import contextlib
import io
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image, ImageDraw

# loaded here, not first inside _claude_says: its sys.modules patch would drop it
from automations.brand_audit import credentials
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


def _resp(text, stop="end_turn"):
    """One answer off the API; text=None = it was cut off before it wrote any."""
    blocks = [] if text is None else [mock.Mock(type="text", text=text)]
    return mock.Mock(stop_reason=stop, content=[mock.Mock(type="thinking")] + blocks)


@contextlib.contextmanager
def _claude_says(answers):
    """A stand-in SDK (the runner has the real one; a test box may not) that
    gives `answers` in order. Yields the list of requests sent."""
    asked, left = [], list(answers)

    class Fake:
        def __init__(self, **kw):
            self.messages = self

        @contextlib.contextmanager
        def stream(self, **kw):
            asked.append(kw)
            yield mock.Mock(get_final_message=lambda: left.pop(0))
    sdk = types.ModuleType("anthropic")
    sdk.Anthropic = Fake
    with mock.patch.dict(sys.modules, {"anthropic": sdk}), \
            mock.patch.object(credentials, "anthropic_api_key", return_value="k"):
        yield asked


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
        with _claude_says([_resp('{"found": []}')]) as asked:
            H._ask(Image.new("RGB", (10, 10), "white"), {"Carlos Hidalgo": ["Carlos Hidalgo"]},
                   73, 96, note="NOTE-X\n")
        self.assertEqual(len(asked), 1)
        text = asked[0]["messages"][0]["content"][1]["text"]
        self.assertIn("run from 73 to 96", text)
        self.assertIn("NOTE-X", text)
        self.assertEqual(asked[0]["model"], H.MODEL)


class CutOffAnswerTest(unittest.TestCase):
    """2026-12-17: one answer stopped in the middle of a name and every board
    after it, in 47 channels, went out plain."""

    WHOLE = '{"names": ["GEORGE DELGADO"]}'

    def _ask(self, *answers):
        out = io.StringIO()
        with _claude_says(answers) as asked, contextlib.redirect_stdout(out):
            got = H._claude(Image.new("RGB", (10, 10), "white"), "who?", H._STRIP_SCHEMA)
        return got, asked, out.getvalue()

    def test_a_cut_off_answer_is_asked_for_again(self):
        got, asked, said = self._ask(_resp('{"names": ["GEORGE DEL', "max_tokens"), _resp(self.WHOLE))
        self.assertEqual(got, {"names": ["GEORGE DELGADO"]})
        self.assertEqual(len(asked), 2)
        self.assertIn("max_tokens", said)

    def test_cut_off_before_any_text_is_not_an_empty_board(self):
        got, asked, _said = self._ask(_resp(None, "max_tokens"), _resp(self.WHOLE))
        self.assertEqual((got["names"], len(asked)), (["GEORGE DELGADO"], 2))
        with self.assertRaises(ValueError):
            self._ask(_resp(None), _resp(None))

    def test_twice_unusable_is_an_error_not_a_third_call(self):
        with self.assertRaises(ValueError):
            self._ask(_resp("{", "max_tokens"), _resp('{"names": ['))

    def test_there_is_room_to_think_and_answer(self):
        _got, asked, said = self._ask(_resp(self.WHOLE))
        self.assertGreaterEqual(asked[0]["max_tokens"], 16000)
        self.assertEqual(said, "")


class LetterCheckTest(unittest.TestCase):
    """Carlos 2026-12-01 pm ("Tomorrow make sure the correct one is posted"):
    the band-range check misses a table number that happens to fall INSIDE the
    slice. Every slice with answers is read again with red LETTER codes; a row
    only one pass named is cut out alone and painted only if it shows the name."""

    PEOPLE = {"Starr Rodenhurst": ["Starr Rodenhurst"]}

    def _locate(self, number, letter, row_check=None):
        """locate() on the 4-row test board with the number pass answering
        `number`, the letter pass `letter` (an Exception = it failed) and the
        cut-out row check answering row_check(band_index) -> True/False/None."""
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            bands = H.rows_of(Image.open(p))

            def claude(img, text, schema):
                if isinstance(letter, Exception):
                    raise letter
                return {"found": letter}

            def shows(im, band, spellings):
                return row_check(bands.index(band)) if row_check else None
            with mock.patch.object(H, "_ask", return_value=number), \
                    mock.patch.object(H, "_claude", side_effect=claude) as cl, \
                    mock.patch.object(H, "_strip_shows", side_effect=shows) as rc:
                got = H.locate(p, self.PEOPLE)
            return got, bands, cl, rc

    def test_codes_skip_letters_that_read_as_digits(self):
        self.assertEqual([H.band_code(n) for n in (1, 2, 23, 24, 25)],
                         ["A", "B", "Z", "AA", "AB"])
        codes = [H.band_code(n) for n in range(1, 600)]
        self.assertEqual(len(set(codes)), len(codes))
        self.assertFalse(any(ch in c for c in codes for ch in "IOQ"))

    def test_both_passes_agree_painted_with_no_row_check(self):
        number = [{"name": "Starr Rodenhurst", "band": 2, "text_read": "STARR RODENHURST"}]
        letter = [{"name": "STARR RODENHURST", "code": "B", "text_read": "STARR RODENHURST"}]
        got, bands, cl, rc = self._locate(number, letter)
        self.assertEqual(got, {"Starr Rodenhurst": [bands[1]]})
        rc.assert_not_called()
        self.assertIn("run from A to D", cl.call_args[0][1])

    def test_a_table_number_inside_the_slice_is_overruled(self):
        # The 12/1 misread, but on a slice where the Total IS a valid band:
        # the number pass says row 1, the letter pass row 2; only row 2 shows Starr.
        number = [{"name": "Starr Rodenhurst", "band": 1, "text_read": "STARR RODENHURST"}]
        letter = [{"name": "Starr Rodenhurst", "code": "B", "text_read": "STARR RODENHURST"}]
        got, bands, _, rc = self._locate(number, letter, row_check=lambda i: i == 1)
        self.assertEqual(got, {"Starr Rodenhurst": [bands[1]]})
        self.assertEqual(rc.call_count, 2)

    def test_letter_pass_silent_number_row_needs_the_row_check(self):
        number = [{"name": "Starr Rodenhurst", "band": 1, "text_read": "STARR RODENHURST"}]
        got, _, _, _ = self._locate(number, [], row_check=lambda i: False)
        self.assertEqual(got, {})
        got, bands, _, _ = self._locate(number, [], row_check=lambda i: True)
        self.assertEqual(got, {"Starr Rodenhurst": [bands[0]]})

    def test_a_row_that_could_not_be_checked_is_not_painted(self):
        number = [{"name": "Starr Rodenhurst", "band": 1, "text_read": "STARR RODENHURST"}]
        letter = [{"name": "Starr Rodenhurst", "code": "B", "text_read": "STARR RODENHURST"}]
        got, _, _, _ = self._locate(number, letter, row_check=lambda i: None)
        self.assertEqual(got, {})

    def test_one_log_line_per_board_says_the_check_ran(self):
        number = [{"name": "Starr Rodenhurst", "band": 2, "text_read": "STARR RODENHURST"}]
        letter = [{"name": "Starr Rodenhurst", "code": "B", "text_read": "STARR RODENHURST"}]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self._locate(number, letter)
        self.assertIn("b: letter check - 1 row(s) both reads agree on, 0 named by one "
                      "read only (0 painted after the row check)", buf.getvalue())

    def test_letter_pass_down_keeps_the_number_answers(self):
        number = [{"name": "Starr Rodenhurst", "band": 2, "text_read": "STARR RODENHURST"}]
        got, bands, _, rc = self._locate(number, RuntimeError("overloaded"))
        self.assertEqual(got, {"Starr Rodenhurst": [bands[1]]})
        rc.assert_not_called()

    def test_a_bug_in_the_check_never_turns_highlights_off(self):
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            bands = H.rows_of(Image.open(p))
            number = [{"name": "Starr Rodenhurst", "band": 2, "text_read": "STARR RODENHURST"}]
            with mock.patch.object(H, "_ask", return_value=number), \
                    mock.patch.object(H, "_letter_check", side_effect=KeyError("x")):
                got = H.locate(p, self.PEOPLE)
        self.assertEqual(got, {"Starr Rodenhurst": [bands[1]]})

    def test_a_code_outside_the_slice_or_a_wrong_name_is_ignored(self):
        number = [{"name": "Starr Rodenhurst", "band": 2, "text_read": "STARR RODENHURST"}]
        letter = [{"name": "Starr Rodenhurst", "code": "CK", "text_read": "STARR RODENHURST"},
                  {"name": "Starr Rodenhurst", "code": "B", "text_read": "TRANG CANAVAN"}]
        got, bands, _, rc = self._locate(number, letter, row_check=lambda i: i == 1)
        self.assertEqual(got, {"Starr Rodenhurst": [bands[1]]})
        self.assertEqual(rc.call_count, 1)        # only the number pass's row 2

    def test_the_letter_image_carries_letters(self):
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            im = Image.open(p)
            bands = H.rows_of(im)
            a = H.numbered(im, bands, 1)
            b = H.numbered(im, bands, 1, label=H.band_code)
            self.assertEqual(a.size, b.size)
            self.assertNotEqual(list(a.getdata()), list(b.getdata()))

    def test_a_wide_row_is_cut_into_legible_pieces(self):
        im = Image.new("RGB", (3400, 200), "white")
        out = H._strip(im, (100, 120, [(0, 3399)]))
        self.assertLessEqual(out.size[0], 2 * 1200)
        self.assertGreater(out.size[1], 3 * 2 * 20)   # >= 3 pieces, scaled 2x

    def test_row_check_accepts_the_name_with_its_city(self):
        with mock.patch.object(H, "_claude", return_value={"names": ["GEORGE DELGADO Fort Myers, FL"]}):
            self.assertTrue(H._strip_shows(Image.new("RGB", (50, 50)), (0, 20, [(0, 49)]),
                                           ["George Delgado"]))
        with mock.patch.object(H, "_claude", return_value={"names": ["NEW", "PORT"]}):
            self.assertFalse(H._strip_shows(Image.new("RGB", (50, 50)), (0, 20, [(0, 49)]),
                                            ["Carlos Hidalgo"]))


class ProbeTest(unittest.TestCase):
    """--probe-highlight never captures, posts or texts."""

    def test_probe_returns_before_anything_else_runs(self):
        from automations.tableau_screenshots import run as R
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            spec = {"id": "nds", "title": "x"}
            with mock.patch.object(R.pages_mod, "by_id", return_value=spec), \
                    mock.patch.object(R.cap, "_sanitize", return_value="b"), \
                    mock.patch.object(H.Highlighter, "png_for", return_value=p) as pf, \
                    mock.patch.object(R.sp, "reset_transport_budget") as reset:
                rc = R._main(["--probe-highlight", "nds", "--out-dir", d])
            self.assertEqual(rc, 0)
            pf.assert_called_once()
            self.assertEqual(pf.call_args[0][0], R.PROBE_CHANNEL)
            reset.assert_not_called()                  # returned before the run proper
        H.FORCE = False

    def test_the_painted_copy_goes_to_this_machines_own_workbook(self):
        from automations.recruiting_report import fill
        from automations.tableau_screenshots import run as R
        with tempfile.TemporaryDirectory() as d:
            p, painted = _board(Path(d) / "b.png"), _board(Path(d) / "b__hl.png")
            with mock.patch.object(R.pages_mod, "by_id", return_value={"id": "nds", "title": "x"}), \
                    mock.patch.object(R.cap, "_sanitize", return_value="b"), \
                    mock.patch.object(H.Highlighter, "png_for", return_value=painted), \
                    mock.patch.object(fill, "_client") as sheets, \
                    mock.patch("automations.shared.preview_tab.upload", return_value=3) as up:
                self.assertEqual(R._main(["--probe-highlight", "nds", "--out-dir", d]), 0)
            self.assertEqual((up.call_args[0][0], up.call_args[1]["tab"]), (painted, "HL Check nds"))
            sheets.assert_not_called()
            self.assertTrue(p.exists())
        H.FORCE = False

    def test_unknown_tracker_is_an_error(self):
        from automations.tableau_screenshots import run as R
        with mock.patch.object(R.pages_mod, "by_id", return_value=None):
            self.assertEqual(R._main(["--probe-highlight", "nope"]), 1)
        H.FORCE = False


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


    def test_the_owners_row_is_yellow_under_another_spelling_of_their_name(self):
        """2026-12-17: the Verizon scorecard prints 'Nicolas Murrugarra', the
        channel's owner is 'Nico Murrugarra' - found every day, never painted."""
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            bands = H.rows_of(Image.open(p))
            H.FORCE = True
            hl = H.Highlighter(rows=[])
            found = {"Nicolas Murrugarra": [bands[1]], "Jairo Ruiz": [bands[2]]}
            with mock.patch.object(H, "locate", return_value=found), \
                    mock.patch.object(H, "org_members", return_value=["Nicolas Murrugarra", "Jairo Ruiz"]), \
                    mock.patch.object(H, "spellings", side_effect=lambda o: [o]), \
                    mock.patch.object(H, "highlighted", return_value=Path("x")) as hi:
                hl.png_for("C07J46MQNUX", p)
            self.assertEqual(hi.call_args[0][2:], ([bands[1]], [bands[2]]))      # yellow, blue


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

    def test_one_person_under_two_spellings_is_painted_once(self):
        # 'Max Aden' and 'Maxamad Aden' (both on the Org Tree) found the same
        # row on 12/1 and it went a darker blue than every other row.
        H._ORG = list(self.ORG) + ["Max Aden", "Maxamad Aden"]
        with tempfile.TemporaryDirectory() as d:
            p = _board(Path(d) / "b.png")
            b = H.rows_of(Image.open(p))
            found = {"Starr Rodenhurst": [b[1]], "Max Aden": [b[3]],
                     "Maxamad Aden": [b[3]]}
            H.FORCE = True
            hl = H.Highlighter(rows=[{"key": "x", "owner": "Starr Rodenhurst",
                                      "channel_ids": ["CX"]}])
            with mock.patch.object(H, "org_channel_owners", return_value={}), \
                    mock.patch.object(H, "locate", return_value=found), \
                    mock.patch.object(H, "spellings", side_effect=lambda o: [o]), \
                    mock.patch.object(H, "highlighted", return_value=Path("x")) as hi:
                hl.png_for("CX", p)
            _png, _key, yellow, blue = hi.call_args[0]
        self.assertEqual(yellow, [b[1]])
        self.assertEqual(blue, [b[3]])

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

    def _run(self, fails, boards, channels, gap_s=30):
        """`channels` channels, `gap_s` apart, each posting `boards`. `fails(board,
        now)` = the error reading it raises at that second, or None.
        -> ({(channel, board): was it highlighted}, the boards asked about)."""
        H.FORCE = True
        asks, got, clock = [], {}, [1000.0]
        with tempfile.TemporaryDirectory() as d:
            paths = {b: _board(Path(d) / b) for b in boards}
            band = H.rows_of(Image.open(paths[boards[0]]))[1]

            def locate(png, people):
                asks.append(png.name)
                e = fails(png.name, clock[0] - 1000)
                if e:
                    raise e
                return {"Starr Rodenhurst": [band]}
            hl = H.Highlighter(rows=self.ROWS)
            with mock.patch.object(H, "locate", side_effect=locate), \
                    mock.patch.object(H.time, "monotonic", side_effect=lambda: clock[0]), \
                    mock.patch.object(H, "spellings", side_effect=lambda o: [o]), \
                    contextlib.redirect_stdout(io.StringIO()):
                for c in range(channels):
                    for b in boards:
                        got[(c, b)] = Path(hl.png_for("C1", paths[b])) != paths[b]
                    clock[0] += gap_s
        return got, asks

    def test_one_bad_board_never_touches_the_others(self):
        bad = ValueError("Unterminated string starting at: line 1 column 853")
        got, asks = self._run(lambda b, now: bad if b == "f.png" else None,
                              ["a.png", "b.png", "f.png", "g.png"], 5)
        self.assertEqual({b for (_c, b), hit in got.items() if not hit}, {"f.png"})
        self.assertEqual(asks, ["a.png", "b.png", "f.png", "g.png"])    # once each, whatever the channels

    def test_a_blip_costs_the_channels_posted_during_it(self):
        got, asks = self._run(lambda b, now: RuntimeError("no route to host") if now < 60 else None,
                              ["a.png", "b.png"], 8)
        self.assertEqual([all(got[(c, b)] for b in ("a.png", "b.png")) for c in range(8)],
                         [False] * 4 + [True] * 4)                      # asked again 120s on
        self.assertEqual(asks, ["a.png", "a.png", "b.png"])

    def test_claude_down_posts_plain_and_stops_asking(self):
        got, asks = self._run(lambda b, now: RuntimeError("no key"), ["%d.png" % i for i in range(9)], 48)
        self.assertFalse(any(got.values()))
        self.assertEqual(len(asks), H.DOWN_TRIES)

    def test_claude_going_down_keeps_the_boards_already_read(self):
        got, _asks = self._run(lambda b, now: None if b == "a.png" else RuntimeError("overloaded"),
                               ["a.png", "b.png", "c.png"], 20)
        self.assertTrue(all(got[(c, "a.png")] for c in range(20)))


if __name__ == "__main__":
    unittest.main()
