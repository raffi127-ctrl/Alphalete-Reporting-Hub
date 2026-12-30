"""The Tuesday promotions screen. No sheet, no browser, no TV: rows in, files out."""
import plistlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.lobby_tv import draw, promotions as p, run
from automations.lobby_tv.screens import geo

REPO = Path(__file__).resolve().parents[2]
HEAD = ["Rep", "Trainer", "Owner", "Recognition", "Notes for Extra Recognition"]


# Made-up people and offices: this repo is public.
OFFICES = [["Samuel Rivers", "Tyler", "TX"], ["Ada Al-Brook", "Miami", "FL"], ["Jordan Field Stone", "Houston", "TX"],
           ["Nicolas Marlowe", "Tampa", "FL"], ["Ryan McDoe", "Plano", "TX"], ["Pat Lake", "Plano", "TX"], ["Kim Lake", "Miami", "FL"]]


def rows(*lines, head=HEAD):
    return p.rows_from([["Alphalete Recognition"], [], head, *lines], OFFICES, {})


class ReadingTheSheet(unittest.TestCase):
    def test_a_row_as_owners_type_it(self):
        self.assertEqual(rows(["JANE EXAMPLE ", "MICAH MCSAMPLE", "SAM RIVERS", "LVL 2 leader"]), [
            {"name": "Jane Example", "title": "Level 2 Leader", "big": True,
             "office": "Samuel Rivers\u2019s office, Tyler, TX", "trainer": "Micah McSample"}])

    def test_columns_are_found_by_name(self):
        head = ["Owner", "Notes for Extra Recognition", "Recognition", "Rep", "Trainer"]
        r = rows(["Ada", "", "LVL 1 Leader", "Jane Example", "john sample"], head=head)[0]
        self.assertEqual((r["name"], r["office"], r["trainer"]),
                         ("Jane Example", "Ada Al-Brook\u2019s office, Miami, FL", "John Sample"))

    def test_highest_level_first_and_doubles_once(self):
        r = rows(["Ann Lee", "", "Pat lake ", "LVL 1 Leader"], ["Bo Diaz", "", "Pat Lake", "LVL 2 Leader"],
                 ["Cy Fox", "", "Pat Lake", "Market Manager"], ["ann lee", "", "Pat Lake", "LVL 1 leader"])
        self.assertEqual([(x["name"], x["title"], x["big"]) for x in r],
                         [("Cy Fox", "Market Manager", True), ("Bo Diaz", "Level 2 Leader", True), ("Ann Lee", "Level 1 Leader", False)])

    def test_shoutouts_and_empty_rows_are_not_promotions(self):
        self.assertEqual(rows(["Ann Lee", "Bo Diaz", "Ada", "", "3 int sales first day solo"], [], ["", "", "", "LVL 1 Leader"]), [])

    def test_no_headers_is_an_error_not_an_empty_week(self):
        with self.assertRaises(RuntimeError):
            p.rows_from([["Alphalete Recognition"], []], OFFICES, {})

    def test_owner_spellings(self):
        for typed, real in {"Samule Rivers": "Samuel Rivers", "Nico Marlowe": "Nicolas Marlowe", "Nicholas marlowe": "Nicolas Marlowe",
                            "Jordan Stone": "Jordan Field Stone", "RYAN MCDOE": "Ryan McDoe"}.items():
            self.assertEqual((p.find_office(typed, OFFICES, {}) or [None])[0], real, typed)
        for typed in ("Lake", "Somebody New", ""):     # could be two people, or nobody
            self.assertIsNone(p.find_office(typed, OFFICES, {}), typed)
        self.assertEqual(p.find_office("Buddy Lake", OFFICES, {"Pat Lake": ["Buddy Lake"]})[0], "Pat Lake")

    def test_unknown_owner_shows_without_a_city(self):
        self.assertEqual(rows(["Ann Lee", "", "somebody new", "LVL 1 Leader"])[0]["office"], "Somebody New\u2019s office")

    def test_names(self):
        for typed, want in {"Joe Sample Jr .": "Joe Sample Jr.", 'D"Ann Lee': "D\u2019Ann Lee", "Joe Sample-Lee": "Joe Sample-Lee",
                            "Ana De Leon": "Ana De Leon", "AB": "AB", "JOSÉ LEE": "José Lee", "Ana Díaz-García ": "Ana Díaz-García"}.items():
            self.assertEqual(p.nice_name(typed), want)


class OnTheTV(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        self.home = Path(d.name)
        self.tv = self.home / "videos" / p.VIDEO
        self.tv.parent.mkdir(); self.tv.write_bytes(b"last week")
        self.hub = []
        for m in (mock.patch.object(run, "HOME", self.home),
                  mock.patch("automations.day_orchestrator.hub_publish.publish_running", lambda *a, **k: "row"),
                  mock.patch("automations.day_orchestrator.hub_publish.write_failure_reason", lambda *a: None),
                  mock.patch("automations.day_orchestrator.hub_publish.publish_done", lambda i, n, status, row: self.hub.append(status)),
                  mock.patch.object(draw, "video", self.draw)):
            m.start(); self.addCleanup(m.stop)
        self.breaks = False

    def draw(self, name, out, r=()):
        if self.breaks:
            raise RuntimeError("no browser")
        out.parent.mkdir(exist_ok=True); out.write_bytes(b"new"); return 18.0

    def go(self, r, *args):
        week = mock.patch.object(p, "read_week", side_effect=r) if isinstance(r, Exception) else mock.patch.object(p, "read_week", return_value=r)
        with week, mock.patch("builtins.print"), mock.patch("traceback.print_exc"):
            return p.main(["--week", "1.3.27", *args])

    ONE = [{"name": "Ann Lee", "title": "Level 1 Leader", "big": False, "office": "x", "trainer": ""}]

    def test_new_week_goes_up_once(self):
        self.assertEqual(self.go(self.ONE, "--if-needed"), 0)
        self.assertEqual((self.tv.read_bytes(), self.hub), (b"new", ["success"]))
        self.assertEqual(self.go(RuntimeError("must not even look"), "--if-needed"), 0)
        self.assertEqual(self.hub, ["success"])

    def test_nobody_entered_takes_it_off_and_later_passes_look_again(self):
        self.assertEqual(self.go([], "--if-needed"), 0)
        self.assertEqual((self.tv.exists(), self.hub), (False, ["skipped"]))
        self.go(self.ONE, "--if-needed")
        self.assertEqual((self.tv.read_bytes(), self.hub), (b"new", ["skipped", "success"]))

    def test_a_failure_never_leaves_last_week_up(self):
        for why in ("sheet", "drawing"):
            self.tv.write_bytes(b"last week"); self.breaks = why == "drawing"
            self.assertEqual(self.go(RuntimeError("sheet down") if why == "sheet" else self.ONE), 1)
            self.assertFalse(self.tv.exists(), why)
        self.assertEqual(self.hub, ["failed", "failed"])

    def test_a_failed_redo_keeps_this_weeks(self):
        self.go(self.ONE); self.breaks = True
        self.assertEqual(self.go(self.ONE), 1)
        self.assertEqual(self.tv.read_bytes(), b"new")

    def test_dry_run_leaves_the_tv_and_the_hub_alone(self):
        self.go(self.ONE, "--dry-run")
        self.assertEqual((self.tv.read_bytes(), self.hub, (self.home / "promotions.json").exists()), (b"last week", [], False))


class Setup(unittest.TestCase):
    def test_every_city_has_a_label_on_the_map(self):
        js = (draw.ART / "map.js").read_text(encoding="utf-8")
        for city in geo.CITY:
            self.assertIn(city, js)

    def test_nobodys_name_goes_to_github(self):
        self.assertFalse((draw.ART / "offices.json").exists())

    def test_songs_and_their_credit(self):
        for name in draw.SONG:
            self.assertTrue((draw.ART / f"{name}.m4a").is_file())
            self.assertIn("credit(t,G.song)", (draw.ART / f"{name}.js").read_text(encoding="utf-8"))

    def test_timer_is_tuesday_before_the_videos_start(self):
        d = plistlib.loads((REPO / "deploy/com.alphalete.lobby-tv-promotions.plist").read_bytes())
        self.assertEqual([(t["Weekday"], t["Hour"], t["Minute"]) for t in d["StartCalendarInterval"]], [(2, 6, 45), (2, 7, 15), (2, 7, 45)])
        self.assertTrue((REPO / "deploy/lobby_tv_promotions.sh").stat().st_mode & 0o111)


if __name__ == "__main__":
    unittest.main()
