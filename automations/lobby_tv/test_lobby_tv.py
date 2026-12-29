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

from automations.lobby_tv import run, server, tv

REPO = Path(__file__).resolve().parents[2]


class PretendTV:
    """Answers like the real one and really fetches the video it's told to play."""

    def __init__(self, uid, name, lines_up=True):
        self.uid, self.lines_up, self.asking = uid, lines_up, False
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
                if act == "SetAVTransportURI":
                    me.url, me.state, me.next = arg("CurrentURI"), "STOPPED", ""
                    me.card = arg("CurrentURIMetaData")
                elif act == "SetNextAVTransportURI":
                    if not me.lines_up:
                        return self._out("no", 500)
                    me.next = arg("NextURI")
                elif act == "Play":
                    me.start()
                elif act == "Stop":
                    me.state = "STOPPED"
                elif act == "GetTransportInfo":
                    out = f"<CurrentTransportState>{me.state}</CurrentTransportState>"
                elif act == "GetPositionInfo":
                    out = f"<TrackURI>{escape(me.url)}</TrackURI>"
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
        self.keys, self.woken = [], []
        for p in (mock.patch.object(run, "HOME", self.home),
                  mock.patch.object(tv, "search", lambda *a: [self.office.page, self.lobby_tv.page]),
                  mock.patch.object(tv, "info", lambda ip: self.power),
                  mock.patch.object(tv, "wake", self.woken.append),
                  mock.patch.object(tv, "remote", lambda ip, tok="", key="", wait=0: self.keys.append(key) or "T")):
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
        self.job.power(dt.datetime(2026, 12, *a, tzinfo=run.CENTRAL))

    def test_off_at_ten_once(self):
        self.at(30, 21, 59)
        self.assertEqual(self.keys, [])
        self.at(30, 22, 0)
        self.assertEqual(self.keys, ["KEY_POWER"])
        self.job.press_at = time.time() + 60                 # still says "on" while shutting down
        self.job.power(dt.datetime(2026, 12, 30, 22, 0, 20, tzinfo=run.CENTRAL))
        self.assertEqual(self.keys, ["KEY_POWER"])
        self.power["PowerState"] = "standby"
        self.at(30, 22, 1)
        self.power["PowerState"] = "on"                      # someone turned it back on
        self.at(30, 22, 30)
        self.assertEqual(self.keys, ["KEY_POWER"])

    def test_off_at_ten_leaves_a_tv_thats_already_off(self):
        self.power["PowerState"] = "standby"
        self.at(30, 22, 0)
        self.assertEqual((self.keys, self.woken), ([], []))

    def test_one_missed_answer_at_ten_is_not_off(self):
        self.power.clear()
        self.at(30, 22, 0)
        self.power["PowerState"] = "on"
        self.at(30, 22, 1)
        self.assertEqual(self.keys, ["KEY_POWER"])

    def test_on_at_seven_on_playing_days(self):
        self.power["PowerState"] = "standby"
        self.at(30, 6, 59)
        self.assertEqual(self.woken, [])
        self.at(30, 7, 0)
        self.assertEqual((len(self.woken), self.keys), (1, []))
        self.at(30, 7, 1)                                    # the wake-up call didn't do it
        self.assertEqual((len(self.woken), self.keys), (1, ["KEY_POWER"]))
        self.power["PowerState"] = "on"
        self.at(30, 7, 2)
        self.power["PowerState"] = "standby"                 # someone turned it off again
        self.at(30, 7, 30)
        self.assertEqual((len(self.woken), self.keys), (1, ["KEY_POWER"]))

    def test_on_at_seven_on_saturday(self):
        self.power["PowerState"] = "standby"
        self.job.power(dt.datetime(2027, 1, 2, 7, 0, tzinfo=run.CENTRAL))
        self.assertEqual(len(self.woken), 1)

    def test_sunday_stays_off(self):
        self.power["PowerState"] = "standby"
        self.job.power(dt.datetime(2027, 1, 3, 7, 0, tzinfo=run.CENTRAL))
        self.assertEqual((self.keys, self.woken), ([], []))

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
        self.assertEqual(set(mine), {"install_lobby_tv_lucy6", "lobby_tv_on", "lobby_tv_off", "lobby_tv_auto", "lobby_tv_status"})
        for job in mine.values():
            self.assertEqual((job["machine"], job["cadence"]), ("Lucy 6", {"weekdays": []}))
        self.assertEqual(mine["install_lobby_tv_lucy6"]["base_args"], ["lobby-tv"])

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

    def test_on_and_off_from_anywhere(self):
        with mock.patch("builtins.print"):
            self.assertEqual(run.main(["--set", "off"]), 0)
        self.assertFalse(run.wanted(dt.datetime.now(run.CENTRAL), run._read("choice.json")))


if __name__ == "__main__":
    unittest.main()
