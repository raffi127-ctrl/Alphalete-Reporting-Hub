"""The lobby TV job against a pretend Samsung: plays, loops, stops, and never touches
the other TV of the same model. Sends nothing outside this computer."""
import datetime as dt
import json
import plistlib
import re
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from xml.sax.saxutils import escape, unescape

from automations.lobby_tv import run, server, tv, wifi

REPO = Path(__file__).resolve().parents[2]


class PretendTV:
    """Answers like the real one and really fetches the video it's told to play."""

    def __init__(self, uid, name, lines_up=True):
        self.uid, self.lines_up, self.asking, self.grumbles = uid, lines_up, False, False
        self.stuck, self.at = False, ""
        self.state, self.url, self.next = "NO_MEDIA_PRESENT", "", ""
        self.asked, self.played, self.pieces = [], [], []
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _out(self, text, code=200):
                b = text.encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                self._out(f"<root><device><friendlyName>{escape(name)}</friendlyName>"
                          f"<modelName>UN50CU7000FXZA</modelName><UDN>{uid}</UDN><serviceList>"
                          "<service><serviceType>urn:schemas-upnp-org:service:RenderingControl:1"
                          "</serviceType><controlURL>/wrong</controlURL></service><service>"
                          f"<serviceType>{tv.AVT}</serviceType><controlURL>/avt</controlURL>"
                          "</service></serviceList></device></root>")

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"])).decode()
                act = self.headers["SOAPACTION"].strip('"').split("#")[1]
                me.asked.append(act)
                arg = lambda k: unescape(re.search(rf"<{k}>(.*?)</{k}>", body, re.S).group(1))
                out = ""
                if me.stuck and act in ("SetAVTransportURI", "Play", "Stop"):
                    return self._out("<errorCode>716</errorCode><errorDescription>Resource not "
                                     "found</errorDescription>", 500)
                if act == "SetAVTransportURI":
                    me.url, me.state, me.next = arg("CurrentURI"), "STOPPED", ""
                    me.card = arg("CurrentURIMetaData")
                elif act == "SetNextAVTransportURI":
                    if not me.lines_up:
                        return self._out("no", 500)
                    me.next = arg("NextURI")
                elif act == "Play":
                    me.start()
                    if me.grumbles:             # the real one does this mid-video
                        return self._out("no", 500)
                elif act == "Stop":
                    me.state = "STOPPED"
                elif act == "GetTransportInfo":
                    out = f"<CurrentTransportState>{me.state}</CurrentTransportState>"
                elif act == "GetPositionInfo":
                    out = f"<TrackURI>{escape(me.url)}</TrackURI><RelTime>{me.at}</RelTime>"
                self._out(f"<s:Envelope><s:Body><u:{act}Response>{out}</u:{act}Response>"
                          "</s:Body></s:Envelope>")

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.page = f"http://127.0.0.1:{self.srv.server_address[1]}/dmr"

    def start(self):
        self.played.append(self.url)
        if self.asking:                 # "Allow?" is on the screen
            self.state = "TRANSITIONING"
            return
        self.state = "PLAYING"
        r = urllib.request.Request(self.url, headers={"Range": "bytes=2-5"})
        with urllib.request.urlopen(r, timeout=5) as got:
            self.pieces.append((got.status, got.headers["Content-Range"], got.read()))

    def finish(self):
        if self.next:
            self.url, self.next = self.next, ""
            self.start()
        else:
            self.state = "STOPPED"


class LobbyTV(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / "videos").mkdir()
        (self.home / "videos" / "1 cancun.mp4").write_bytes(b"0123456789")
        (self.home / "videos" / "2 other & more.mp4").write_bytes(b"abcdefghij")
        self.lobby_tv, self.office = PretendTV("uuid:lobby", "Lobby"), PretendTV("uuid:office", "Office 2")
        self.power = {"PowerState": "on"}
        self.keys, self.woken, self.holds = [], [], []
        self.router, self.reports, self.cycled = "aa:aa", False, []
        for p in (mock.patch.object(wifi, "router", lambda: self.router),
                  mock.patch.object(wifi, "busy", lambda: self.reports),
                  mock.patch.object(wifi, "off_and_on", lambda: self.cycled.append(1)),
                  mock.patch.object(run, "HOME", self.home),
                  mock.patch.object(tv, "search", lambda *a: [self.office.page, self.lobby_tv.page]),
                  mock.patch.object(tv, "info", lambda ip: self.power),
                  mock.patch.object(tv, "wake", self.woken.append),
                  mock.patch.object(tv, "remote", lambda ip, tok="", key="", wait=0, hold=0:
                                    (self.keys.append(key), self.holds.append(hold)) and "T")):
            p.start()
            self.addCleanup(p.stop)
        run._write("tv.json", {"id": "uuid:lobby", "name": "Lobby", "mac": "aa:bb:cc:dd:ee:ff", "token": "T"})
        self.job = run.Lobby(port=0)
        self.addCleanup(self.job.srv.server_close)
        self.addCleanup(self.job.srv.shutdown)

    def names(self):
        return [self.job.files[int(re.search(r"/play/(\d+)", u).group(1))].name if
                int(re.search(r"/play/(\d+)", u).group(1)) in self.job.files else "?" for u in self.lobby_tv.played]

    def test_plays_both_and_loops_with_no_gap(self):
        order = []
        self.job.keep_playing()
        order.append(self.names()[-1])
        for _ in range(4):
            self.job.keep_playing()                      # lines the next one up
            self.assertTrue(self.lobby_tv.next)
            self.lobby_tv.finish()
            self.assertEqual(self.lobby_tv.state, "PLAYING")
            self.job.keep_playing()
            order.append(self.names()[-1])
        self.assertEqual([o[0] for o in order], ["1", "2", "1", "2", "1"])
        self.assertEqual(self.lobby_tv.asked.count("SetAVTransportURI"), 1)
        self.assertEqual(self.lobby_tv.pieces[0], (206, "bytes 2-5/10", b"2345"))
        self.assertIn("video/mp4", self.lobby_tv.card)

    def test_still_loops_when_the_tv_wont_line_up(self):
        self.lobby_tv.lines_up = False
        for want in ("1", "2", "1"):
            self.job.keep_playing()
            self.assertEqual(self.names()[-1][0], want)
            self.job.keep_playing()
            self.lobby_tv.finish()

    def test_waits_for_allow_on_the_same_video(self):
        self.lobby_tv.asking = True
        for _ in range(3):
            self.job.keep_playing()
            self.job.keep_playing()
            self.assertNotIn("SetNextAVTransportURI", self.lobby_tv.asked)
            self.lobby_tv.state = "STOPPED"               # nobody answered
        self.lobby_tv.asking = False
        self.job.keep_playing()
        self.assertEqual({n[0] for n in self.names()}, {"1"})
        self.job.keep_playing()
        self.lobby_tv.finish()
        self.job.keep_playing()
        self.assertEqual(self.names()[-1][0], "2")

    def test_one_bad_file_does_not_hold_up_the_rest(self):
        self.lobby_tv.asking = True
        for _ in range(7):
            self.job.keep_playing()
            self.lobby_tv.state = "STOPPED"
        self.assertEqual(self.names()[-1][0], "2")

    def test_same_model_tv_is_never_touched(self):
        for _ in range(3):
            self.job.keep_playing()
            self.lobby_tv.finish()
        self.job.finish()
        self.assertEqual(self.office.asked, [])

    def test_no_tv_chosen_does_nothing(self):
        (self.home / "tv.json").unlink()
        self.job.keep_playing()
        self.job.finish()
        self.assertEqual(self.lobby_tv.asked + self.office.asked, [])

    def looks(self, seconds, step=5):
        """What the job does over `seconds`, as loop() does it, on a clock that runs ahead."""
        with mock.patch.object(run.time, "time", side_effect=lambda: self.clock):
            for _ in range(0, seconds, step):
                try:
                    self.job.keep_playing()
                except tv.Refused as e:
                    self.why = str(e)
                    self.job.unstick()
                self.clock += step

    def test_a_stuck_tv_is_restarted_once_and_plays_again(self):
        self.clock, self.lobby_tv.stuck = 1_000_000.0, True
        self.looks(40)
        self.assertEqual(self.why, "SetAVTransportURI: 716 Resource not found")
        self.assertEqual(self.keys, [])                  # a short hiccup presses nothing
        self.looks(30)
        self.assertEqual(self.keys, ["KEY_EXIT"])
        self.looks(1200)
        self.assertEqual(self.keys.count("KEY_POWER"), 1)       # not over and over
        self.assertGreaterEqual(self.holds[self.keys.index("KEY_POWER")], 5)
        self.lobby_tv.stuck = False
        self.looks(15)
        self.assertEqual(self.lobby_tv.state, "PLAYING")
        self.assertEqual(self.job.refused_since, 0)

    def test_no_restart_while_its_power_is_unknown(self):
        self.clock, self.lobby_tv.stuck, self.power = 1_000_000.0, True, {}
        self.looks(600)
        self.assertNotIn("KEY_POWER", self.keys)

    def test_a_frozen_picture_gets_the_next_video(self):
        self.clock, self.lobby_tv.at = 1_000_000.0, "0:00:07"
        self.looks(50)
        self.assertEqual(self.names(), ["1 cancun.mp4"])
        self.looks(30)
        self.assertEqual(self.names(), ["1 cancun.mp4", "2 other & more.mp4"])

    def test_a_long_video_that_moves_is_not_frozen(self):
        self.clock = 1_000_000.0
        for i in range(30):
            self.lobby_tv.at = f"0:{i:02d}:00"
            self.looks(30)
        self.assertEqual(self.names(), ["1 cancun.mp4"])

    def test_someone_elses_video_is_left_alone(self):
        self.lobby_tv.url, self.lobby_tv.state = "http://phone/clip.mp4", "PLAYING"
        self.job.keep_playing()
        self.job.finish()
        self.assertFalse({"SetAVTransportURI", "Stop", "Play"} & set(self.lobby_tv.asked))
        self.assertEqual(self.keys, [])

    def test_stopped_by_hand_waits_a_minute(self):
        self.job.keep_playing()
        self.lobby_tv.state = "NO_MEDIA_PRESENT"
        self.job.keep_playing()
        self.job.keep_playing()
        self.assertEqual(len(self.lobby_tv.played), 1)
        self.job.quiet_until = time.time() - 1
        self.job.keep_playing()
        self.assertEqual(len(self.lobby_tv.played), 2)

    def test_off_tv_is_woken_not_played_to(self):
        self.power = {"PowerState": "standby"}
        self.job.keep_playing()
        self.job.keep_playing()
        self.assertEqual(self.woken, ["aa:bb:cc:dd:ee:ff"])     # once a minute, not every look
        self.assertEqual(self.lobby_tv.played, [])

    def test_end_of_day_stops_but_leaves_the_tv_on(self):
        self.job.keep_playing()
        self.job.finish()
        self.assertEqual(self.lobby_tv.state, "STOPPED")
        self.assertEqual(self.keys, [])

    def at(self, *a):
        self.job.press_at = 0.0
        self.job.keep_on(dt.datetime(*a, tzinfo=run.CENTRAL))

    def black(self):
        (self.home / "black.mp4").write_bytes(b"0000000000")

    def test_black_when_the_videos_end_and_videos_again_in_the_morning(self):
        self.black()
        self.job.keep_playing()
        self.job.keep_playing()                              # the next video is lined up
        self.at(2026, 12, 30, 16, 0)
        self.assertEqual(self.names()[-1], "black.mp4")
        for h in (17, 22, 23):                               # and it stays black, on a loop
            self.at(2026, 12, 30, h, 0)
            self.lobby_tv.finish()
            self.at(2026, 12, 30, h, 1)
            self.assertEqual((self.lobby_tv.state, self.names()[-1]), ("PLAYING", "black.mp4"))
        self.job.keep_playing()
        self.assertEqual(self.names()[-1], "1 cancun.mp4")
        self.job.keep_playing()
        self.lobby_tv.finish()
        self.job.keep_playing()
        self.assertEqual(self.names()[-1][0], "2")
        self.assertEqual((self.keys, self.woken, self.office.asked), ([], [], []))

    def test_changes_over_even_as_the_tv_moves_to_the_next_one(self):
        self.black()
        self.job.keep_playing()
        self.job.keep_playing()
        self.lobby_tv.finish()                               # moved on by itself, not noticed yet
        self.at(2026, 12, 30, 16, 0)
        self.assertEqual(self.names()[-1], "black.mp4")
        self.at(2026, 12, 30, 16, 1)
        self.lobby_tv.finish()
        self.job.keep_playing()
        self.assertEqual(self.names()[-1], "1 cancun.mp4")

    def test_remote_wins_until_eleven(self):
        self.black()
        self.at(2026, 12, 30, 16, 0)
        self.lobby_tv.state = "NO_MEDIA_PRESENT"             # someone pressed Home
        self.at(2026, 12, 30, 16, 5)
        self.at(2026, 12, 30, 22, 59)
        self.assertEqual(len(self.lobby_tv.played), 1)
        self.at(2026, 12, 30, 23, 0)
        self.assertEqual(len(self.lobby_tv.played), 2)
        self.lobby_tv.state = "NO_MEDIA_PRESENT"
        self.at(2026, 12, 31, 3, 0)                          # still the same night
        self.assertEqual(len(self.lobby_tv.played), 2)

    def test_remote_wins_even_if_the_tv_grumbled_at_the_change(self):
        self.black()
        self.job.keep_playing()
        self.lobby_tv.grumbles = True
        with self.assertRaises(OSError):
            self.at(2026, 12, 30, 16, 0)
        self.at(2026, 12, 30, 16, 1)
        self.assertEqual((self.lobby_tv.state, self.names()[-1]), ("PLAYING", "black.mp4"))
        self.lobby_tv.state, before = "NO_MEDIA_PRESENT", len(self.lobby_tv.played)
        self.at(2026, 12, 30, 18, 0)
        self.assertEqual(len(self.lobby_tv.played), before)

    def test_someone_casting_at_four_is_left_alone(self):
        self.black()
        self.lobby_tv.url, self.lobby_tv.state = "http://phone/clip.mp4", "PLAYING"
        self.at(2026, 12, 30, 16, 0)
        self.assertEqual(self.lobby_tv.played, [])
        self.at(2026, 12, 30, 23, 0)
        self.assertEqual(self.names(), ["black.mp4"])

    def evening(self, *names):
        self.black()
        (self.home / "evening").mkdir(exist_ok=True)
        for n in names:
            (self.home / "evening" / n).write_bytes(b"clipclipcl")

    def test_evening_clips_loop_from_four_then_black_at_eleven(self):
        self.evening("a.mp4", "b.mp4")
        self.job.keep_playing()
        order = []
        for m in range(3):
            self.at(2026, 12, 30, 16, m)
            self.at(2026, 12, 30, 16, m)
            order.append(self.names()[-1])
            self.lobby_tv.finish()
        self.assertEqual(order, ["a.mp4", "b.mp4", "a.mp4"])
        self.at(2026, 12, 30, 22, 59)
        self.assertEqual(self.names()[-1], "b.mp4")
        self.at(2026, 12, 30, 23, 0)
        self.assertEqual(self.names()[-1], "black.mp4")
        self.job.keep_playing()
        self.assertEqual(self.names()[-1], "1 cancun.mp4")

    def test_evening_links_follow_the_daytime_promotions(self):
        self.evening("a.mp4")
        day = self.home / "videos" / "1b Promotions.mp4"
        day.write_bytes(b"promotions")
        link = self.home / "evening" / "b Promotions.mp4"
        try:
            link.symlink_to(day)
        except OSError:
            self.skipTest("this computer doesn't allow links")
        self.assertEqual([v.name for v in run.videos("evening")], ["a.mp4", "b Promotions.mp4"])
        day.unlink()                                         # a week with no promotions
        self.assertEqual([v.name for v in run.videos("evening")], ["a.mp4"])

    def test_no_evening_clips_on_sunday_or_when_switched_off(self):
        self.evening("a.mp4")
        self.at(2027, 1, 3, 18, 0)
        self.assertEqual(self.names()[-1], "black.mp4")
        self.job.keep_on(dt.datetime(2026, 12, 30, 18, 0, tzinfo=run.CENTRAL), clips=False)
        self.assertEqual(set(self.names()), {"black.mp4"})

    def test_remote_wins_over_the_evening_clips(self):
        self.evening("a.mp4")
        self.at(2026, 12, 30, 16, 0)
        self.lobby_tv.state = "NO_MEDIA_PRESENT"
        for h in (17, 20, 22):
            self.at(2026, 12, 30, h, 0)
        self.assertEqual(self.names(), ["a.mp4"])
        self.at(2026, 12, 30, 23, 0)
        self.assertEqual(self.names()[-1], "black.mp4")

    def test_clips_added_in_the_evening_start_by_themselves(self):
        self.black()
        self.at(2026, 12, 30, 17, 0)
        self.evening("a.mp4")
        self.at(2026, 12, 30, 17, 1)
        self.assertEqual(self.names()[-1], "a.mp4")

    def test_one_bad_clip_does_not_hold_up_the_evening(self):
        self.evening("a.mp4", "b.mp4")
        self.lobby_tv.asking = True
        for _ in range(7):
            self.at(2026, 12, 30, 18, 0)
            self.lobby_tv.state = "STOPPED"
        self.assertEqual(self.names()[-1], "b.mp4")

    def test_turned_back_on_day_night_and_sunday_then_black(self):
        self.black()
        for day in ((2026, 12, 30, 18, 0), (2026, 12, 31, 2, 0), (2027, 1, 3, 12, 0)):
            with self.subTest(day=day):
                self.power["PowerState"] = "on"
                self.at(*day)
                self.woken.clear(), self.keys.clear()
                self.power["PowerState"], self.lobby_tv.state = "standby", "NO_MEDIA_PRESENT"
                self.at(*day)
                self.assertEqual((len(self.woken), self.keys), (1, []))
                self.at(*day)                                # the wake-up call didn't do it
                self.assertEqual((len(self.woken), self.keys), (1, ["KEY_POWER"]))
                self.power["PowerState"], before = "on", len(self.lobby_tv.played)
                self.at(*day)
                self.assertEqual((len(self.lobby_tv.played), self.names()[-1]), (before + 1, "black.mp4"))

    def test_one_missed_answer_is_not_off(self):
        self.power.clear()
        self.at(2026, 12, 30, 23, 0)
        self.at(2026, 12, 30, 23, 0)
        self.assertEqual(self.woken, [])
        self.at(2026, 12, 30, 23, 1)
        self.assertEqual((len(self.woken), self.keys), (1, []))   # never the button blind

    def test_never_turned_off(self):
        self.black()
        for h in range(24):
            self.at(2026, 12, 30, h, 30)
        self.assertEqual(self.keys, [])

    def test_restart_at_night_puts_its_own_black_back(self):
        self.black()
        self.at(2026, 12, 30, 23, 0)
        self.job.n, self.job.reel = self.job.n + 100, "videos"
        self.job.files.clear()
        self.at(2026, 12, 30, 23, 1)
        self.assertEqual(len(self.lobby_tv.played), 2)

    def test_without_a_black_picture_the_videos_still_stop(self):
        self.job.keep_playing()
        self.at(2026, 12, 30, 16, 0)
        self.assertEqual((self.lobby_tv.state, self.keys), ("STOPPED", []))

    def test_gives_up_on_black_the_tv_wont_show(self):
        self.black()
        self.lobby_tv.asking = True
        for _ in range(12):
            self.at(2026, 12, 30, 23, 0)
            self.lobby_tv.state = "STOPPED"
        self.assertEqual(len(self.lobby_tv.played), 6)

    def test_restart_midday_takes_over_its_own_video(self):
        self.job.keep_playing()
        self.job.srv.shutdown()
        self.job.srv.server_close()
        port = self.job.port
        self.job = run.Lobby(port=port)
        self.job.n += 100
        self.job.keep_playing()
        self.assertEqual(len(self.lobby_tv.played), 2)

    def test_swapped_file_joins_without_a_restart(self):
        self.job.keep_playing()
        (self.home / "videos" / "2 other & more.mp4").unlink()
        (self.home / "videos" / "3 new.mp4").write_bytes(b"newnewnewn")
        self.job.keep_playing()
        self.lobby_tv.finish()
        self.job.keep_playing()
        self.assertEqual(self.names()[-1], "3 new.mp4")

    def test_only_the_tv_gets_the_videos(self):
        self.job.keep_playing()
        url = self.lobby_tv.url
        with mock.patch.dict(self.job.screen, {"ip": "192.0.2.9"}):
            with self.assertRaises(urllib.error.HTTPError) as e:
                urllib.request.urlopen(url, timeout=5)
        self.assertEqual(e.exception.code, 403)
        e.exception.close()

    def test_hours(self):
        at = lambda *a: dt.datetime(*a, tzinfo=run.CENTRAL)
        for when, want in ((at(2026, 12, 30, 7, 59), False), (at(2026, 12, 30, 8, 0), True),
                           (at(2026, 12, 30, 15, 59), True), (at(2026, 12, 30, 16, 0), False),
                           (at(2027, 1, 2, 10, 0), True), (at(2027, 1, 2, 16, 0), False),
                           (at(2027, 1, 3, 10, 0), False)):
            self.assertEqual(run.wanted(when, {}), want, when)
        today = {"mode": "off", "day": "2026-12-30"}
        self.assertFalse(run.wanted(at(2026, 12, 30, 10, 0), today))
        self.assertTrue(run.wanted(at(2026, 12, 31, 10, 0), today))          # off is for that day only
        self.assertTrue(run.wanted(at(2026, 12, 30, 18, 0), {"mode": "on", "day": "2026-12-30"}))

    def test_on_until_a_time_today(self):
        at = lambda *a: dt.datetime(*a, tzinfo=run.CENTRAL)
        c = {"mode": "on", "day": "2026-12-29", "until": "17:00"}
        for when, want in ((at(2026, 12, 29, 16, 59), True), (at(2026, 12, 29, 17, 0), False),
                           (at(2026, 12, 30, 16, 30), False), (at(2026, 12, 30, 9, 0), True)):
            self.assertEqual(run.wanted(when, c), want, when)

    def test_pairing_needs_exactly_one_match(self):
        with mock.patch("builtins.print"):
            self.assertEqual(run.pair("nobody"), 1)
            self.assertEqual(run._read("tv.json")["id"], "uuid:lobby")
            self.assertEqual(run.pair("office 2"), 0)
        self.assertEqual(run._read("tv.json")["id"], "uuid:office")

    def test_job_file_and_its_install_entry(self):
        pl = plistlib.loads((REPO / "deploy" / "com.alphalete.lobby-tv.plist").read_bytes())
        self.assertTrue(pl["KeepAlive"])
        self.assertTrue((REPO / "deploy" / "lobby_tv.sh").exists())
        jobs = json.loads((REPO / "automations/day_orchestrator/schedule_config.json").read_text(encoding="utf-8"))
        mine = {k: v for k, v in jobs["reports"].items() if "lobby_tv" in k}
        self.assertEqual(set(mine), {"install_lobby_tv_lucy6", "lobby_tv_on", "lobby_tv_off", "lobby_tv_auto", "lobby_tv_status",
                                     "lobby_tv_promotions", "lobby_tv_roll", "lobby_tv_day", "install_lobby_tv_promotions_lucy6"})
        for job in mine.values():
            self.assertEqual((job["machine"], job["cadence"]), ("Lucy 6", {"weekdays": []}))
        self.assertEqual(mine["install_lobby_tv_lucy6"]["base_args"], ["lobby-tv"])
        self.assertEqual(mine["install_lobby_tv_promotions_lucy6"]["base_args"], ["lobby-tv-promotions"])

    def test_found_at_its_saved_address_when_the_search_misses(self):
        run._write("tv.json", dict(run._read("tv.json"), url=self.lobby_tv.page))
        with mock.patch.object(tv, "search", lambda *a: []):
            self.job.keep_playing()
        self.assertEqual(self.lobby_tv.state, "PLAYING")

    def test_another_tv_at_the_saved_address_is_not_used(self):
        run._write("tv.json", dict(run._read("tv.json"), url=self.office.page))
        self.job.keep_playing()
        self.assertEqual(self.office.asked, [])
        self.assertEqual(self.lobby_tv.state, "PLAYING")
        self.assertEqual(run._read("tv.json")["url"], self.lobby_tv.page)

    def test_renamed_tv_is_still_the_same_tv(self):
        """A rename changes the TV's id. Its Wi-Fi hardware address finds it, by search or
        at the saved address, and the other TV is still never touched."""
        facts = lambda ip: {"PowerState": "on", "wifiMac": "AA:BB:CC:DD:EE:FF"}
        for url in (None, self.lobby_tv.page):
            with self.subTest(url=url):
                self.job.screen, self.lobby_tv.asked = None, []
                run._write("tv.json", {"id": "uuid:old", "name": "Office 3", "mac": "aa:bb:cc:dd:ee:ff",
                                       "token": "T", "url": url or "http://127.0.0.1:1/gone"})
                with mock.patch.object(tv, "info", facts), \
                        mock.patch.object(tv, "find_all", lambda: [tv.describe(self.lobby_tv.page)]):
                    self.assertIsNotNone(self.job.find())
                saved = run._read("tv.json")
                self.assertEqual((saved["id"], saved["name"], saved["token"]), ("uuid:lobby", "Lobby", "T"))

    def test_a_different_hardware_address_is_not_our_tv(self):
        run._write("tv.json", {"id": "uuid:old", "mac": "aa:bb:cc:dd:ee:ff"})
        with mock.patch.object(tv, "info", lambda ip: {"PowerState": "on", "wifiMac": "11:22:33:44:55:66"}):
            self.assertIsNone(self.job.find())
        self.assertEqual(run._read("tv.json")["id"], "uuid:old")

    def test_a_new_roll_waits_until_the_old_one_is_off_the_screen(self):
        self.evening("a.mp4", "b.mp4")
        self.at(2026, 12, 30, 16, 0)
        self.at(2026, 12, 30, 16, 0)
        new = self.home / "evening_next"
        new.mkdir()
        (new / "c.mp4").write_bytes(b"new")
        with mock.patch("builtins.print"):
            self.job.change_roll()
            self.assertEqual([v.name for v in run.videos("evening")], ["a.mp4", "b.mp4"])
            self.at(2026, 12, 30, 23, 0)
            self.job.change_roll()
        self.assertEqual([v.name for v in run.videos("evening")], ["c.mp4"])
        self.assertFalse(new.exists())
        self.at(2026, 12, 31, 16, 0)
        self.assertEqual(self.names()[-1], "c.mp4")

    def test_on_and_off_from_anywhere(self):
        with mock.patch("builtins.print"):
            self.assertEqual(run.main(["--set", "off"]), 0)
        self.assertFalse(run.wanted(dt.datetime.now(run.CENTRAL), run._read("choice.json")))

    def test_the_switches_are_not_the_file_the_player_runs(self):
        """A Lucy refuses a second copy of a running file: 12/31, all four were refused."""
        jobs = json.loads((REPO / "automations/day_orchestrator/schedule_config.json").read_text(encoding="utf-8"))
        jobs = jobs.get("reports", jobs)
        for name in ("off", "on", "auto", "status"):
            self.assertEqual(jobs[f"lobby_tv_{name}"]["command"], ["automations.lobby_tv.switch"])


if __name__ == "__main__":
    unittest.main()
