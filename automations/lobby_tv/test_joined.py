"""The joined lobby videos: when they're used, what goes in them, and the sweep."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.lobby_tv import joined, run


def fake(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class Joined(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        p = mock.patch.object(run, "HOME", self.home)
        p.start()
        self.addCleanup(p.stop)
        for n in ("1 Smart.mp4", "1a Map.mp4", "2 Cancun.mp4"):
            fake(self.home / "videos" / n)

    def save(self, reel="videos", stamp="aaaa"):
        file = fake(self.home / "joined" / f"{reel} {stamp} 1.mp4")
        fake(self.home / "joined" / f"{reel}.json", json.dumps(
            {"from": joined.made_from(run.loose(reel)), "pieces": [],
             "parts": [{"file": file.name, "starts": [[0, "1 Smart"], [276.2, "1a Map"], [304, "2 Cancun"]]}]}))
        joined._list.cache_clear()
        return file

    def test_separate_files_play_until_there_is_a_joined_one(self):
        self.assertEqual(run.videos(), run.loose())
        self.assertEqual(run.videos("videos"), run.loose("videos"))
        self.assertEqual(run.videos("evening"), [])

    def test_a_matching_joined_video_plays_instead(self):
        file = self.save()
        self.assertEqual(run.videos(), [file])
        self.assertEqual(len(run.loose()), 3)

    def test_any_change_in_the_folder_goes_back_to_separate_files(self):
        self.save()
        fake(self.home / "videos" / "1a Map.mp4", "a new map")
        self.assertEqual(run.videos(), run.loose())
        self.save()
        fake(self.home / "videos" / "1b New.mp4")
        self.assertEqual(run.videos(), run.loose())
        self.save()
        (self.home / "videos" / "1b New.mp4").unlink()
        self.assertEqual(run.videos(), run.loose())

    def test_new_promotions_count_in_the_evening_too(self):
        (self.home / "evening").mkdir()
        try:
            os.symlink(Path("..") / "videos" / "1a Map.mp4", self.home / "evening" / "01 Map.mp4")
        except OSError:
            self.skipTest("no links on this computer")
        file = self.save("evening")
        self.assertEqual(run.videos("evening"), [file])
        fake(self.home / "videos" / "1a Map.mp4", "a new map")
        self.assertEqual(run.videos("evening"), run.loose("evening"))

    def test_a_missing_joined_file_is_never_played(self):
        self.save().unlink()
        self.assertEqual(run.videos(), run.loose())

    def test_it_loops_on_itself_and_follows_a_separate_file(self):
        file = self.save()
        lobby = run.Lobby(port=0)
        self.addCleanup(lobby.srv.shutdown)
        self.assertEqual(lobby._after(file), file)
        self.assertEqual(lobby._after(self.home / "videos" / "1a Map.mp4"), file)
        self.assertEqual(lobby._title(file), "Alphalete")

    def test_a_changed_folder_replaces_the_one_lined_up(self):
        file, sent = self.save(), []
        lobby = run.Lobby(port=0)
        self.addCleanup(lobby.srv.shutdown)
        lobby.screen = {"ip": "127.0.0.1"}
        with mock.patch.object(run.tv, "play"), mock.patch.object(
                run.tv, "line_up", side_effect=lambda t, url, title, size: sent.append(lobby._number(url))):
            lobby.play_next()
            lobby._on_screen()
            lobby._on_screen()
            self.assertEqual((lobby.files[lobby.up], len(sent)), (file, 1))
            fake(self.home / "videos" / "1a Map.mp4", "a new map")
            lobby._on_screen()
            self.assertEqual(lobby.files[lobby.up].name, "1 Smart.mp4")
            self.assertEqual(sent, [lobby.n + 1, lobby.n + 2])      # a new number, so nothing already loaded is reused
            lobby._on_screen()
            self.assertEqual(len(sent), 2)
            lobby._moved_on(lobby.up)
            self.assertEqual((lobby.files[lobby.n].name, lobby.up), ("1 Smart.mp4", lobby.n + 1))

    def test_the_log_still_says_which_video_is_on(self):
        file = self.save()
        self.assertEqual(joined.showing(file, "0:00:03"), "1 Smart")
        self.assertEqual(joined.showing(file, "0:04:40"), "1a Map")
        self.assertEqual(joined.showing(file, "0:10:00"), "2 Cancun")
        self.assertEqual(joined.showing(file, ""), file.stem)
        self.assertEqual(joined.showing(self.home / "videos" / "1a Map.mp4", "0:10:00"), "1a Map")

    def test_the_joiner_waits_for_the_folder_to_settle_then_runs_one_at_a_time(self):
        lobby = run.Lobby(port=0)
        self.addCleanup(lobby.srv.shutdown)
        with mock.patch.object(run.subprocess, "Popen") as popen:
            popen.return_value.poll.return_value = None
            lobby.join()
            popen.assert_not_called()                      # seen once; maybe still being copied
            lobby.join()
            popen.assert_not_called()
            lobby.join_at = 0
            lobby.join()
            self.assertEqual(popen.call_args[0][0][-2:], ["automations.lobby_tv.joined", "videos"])
            lobby.join()
            self.assertEqual(popen.call_count, 1)
            popen.return_value.poll.return_value = popen.return_value.returncode = 1
            lobby.join()                                   # it failed: not again right away
            self.assertEqual(popen.call_count, 1)
            self.assertGreater(lobby.join_at, time.time() + 600)

    def test_nothing_to_join_when_it_is_up_to_date(self):
        self.save()
        lobby = run.Lobby(port=0)
        self.addCleanup(lobby.srv.shutdown)
        with mock.patch.object(run.subprocess, "Popen") as popen:
            lobby.join()
            lobby.join_at = 0
            lobby.join()
            popen.assert_not_called()

    def test_long_folders_become_two_about_the_same_length(self):
        self.assertEqual(joined.parts([276, 28, 18, 68, 39, 58, 74, 669]), [list(range(8))])
        two = joined.parts([25.0] * 94)
        self.assertEqual([len(p) for p in two], [47, 47])
        self.assertEqual(sum(two, []), list(range(94)))

    def test_the_sweep_goes_from_one_picture_to_the_next(self):
        n = joined.W * joined.H
        a, b = bytes([60]) * n + bytes([128]) * (n // 2), bytes([200]) * n + bytes([128]) * (n // 2)
        start, mid, end = (joined.sweep(a, b, p) for p in (0, .5, 1))
        self.assertEqual({len(start), len(mid), len(end)}, {joined.FRAME})
        self.assertEqual((start, end), (a, b))
        middle = joined.H // 2 * joined.W
        self.assertEqual((mid[middle], mid[middle + joined.W - 1]), (200, 60))

    def test_slow_starts_and_fades_to_black(self):
        n = joined.W * joined.H
        grey = lambda v: bytes([v]) * n + bytes([128]) * (n // 2)
        fade = [grey(16 + v) for v in (0, 20, 40, 60, 60)]
        self.assertEqual(joined._slow_start(fade), 3)
        self.assertEqual(joined._slow_start([grey(27)] * 5), 0)
        self.assertEqual(joined._slow_start([grey(16)] * 5), 0)
        self.assertEqual(joined._no_fade(fade[::-1]), [grey(76)] * 5)
        self.assertEqual(joined._no_fade(fade), fade)
        self.assertEqual(joined._no_fade([grey(16)] * 5), [grey(16)] * 5)

    def test_the_next_ones_first_words_come_in_under_the_sweep(self):
        from array import array
        got = array("h", joined._over(array("h", [5] * 6).tobytes(), array("h", [1, 32767]).tobytes()))
        self.assertEqual(list(got), [5, 5, 5, 5, 6, 32767])

    def test_tidying_keeps_the_one_the_tv_may_be_playing(self):
        here = self.home / "joined"
        for s in ("old", "before", "new"):
            fake(here / f"videos {s} 1.mp4")
        fake(here / "evening x 1.mp4")
        (here / "pieces").mkdir()
        joined._tidy(here, "videos", {"videos before 1.mp4", "videos new 1.mp4"})
        self.assertEqual(sorted(p.name for p in here.glob("*.mp4")),
                         ["evening x 1.mp4", "videos before 1.mp4", "videos new 1.mp4"])


if __name__ == "__main__":
    unittest.main()
