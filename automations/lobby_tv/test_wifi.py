"""Lucy 6 on the wrong Wi-Fi router for the lobby TV. Nothing here touches this computer's Wi-Fi."""
import datetime as dt
import unittest
from unittest import mock

from automations.lobby_tv import run, test_lobby_tv, tv, wifi

NOON = dt.datetime(2027, 1, 4, 12, 0, tzinfo=run.CENTRAL)
EVENING = NOON.replace(hour=18)
NIGHT = NOON.replace(hour=4)


class WrongRouter(unittest.TestCase):
    setUp, names = test_lobby_tv.LobbyTV.setUp, test_lobby_tv.LobbyTV.names

    def clock(self, start=1_800_000_000.0):
        self.t = start
        p = mock.patch("time.time", lambda: self.t)
        p.start()
        self.addCleanup(p.stop)

    def lose(self):
        """The TV can't be found, until the test is over or finds it again."""
        self.gone = True
        for name, real, nothing in (("find_all", tv.find_all, []), ("describe", tv.describe, None)):
            p = mock.patch.object(tv, name, lambda *a, real=real, nothing=nothing:
                                  nothing if self.gone else real(*a))
            p.start()
            self.addCleanup(p.stop)

    def minutes(self, n, when=NOON):
        for _ in range(int(n * 6)):
            self.job.look(when)
            self.t += 10

    def playing(self):
        self.clock()
        self.job.look(NOON)
        self.job.look(NOON)
        self.assertEqual(run._read("wifi.json"), {"router": "aa:aa"})

    def test_goes_back_and_the_show_starts_again(self):
        self.playing()
        shown = len(self.lobby_tv.played)
        self.lose()
        self.router = "bb:bb"
        self.minutes(2)
        self.assertEqual(self.cycled, [])                 # a short blip is left alone
        self.minutes(2)
        self.assertEqual(self.cycled, [1])
        self.gone = False
        self.router, self.lobby_tv.state = "aa:aa", "STOPPED"
        self.minutes(1)
        self.assertGreater(len(self.lobby_tv.played), shown)
        self.assertEqual(run._read("wifi.json"), {"router": "aa:aa"})

    def test_a_tv_that_is_just_off_never_touches_the_wifi(self):
        self.playing()
        self.lose()
        self.minutes(120)
        self.assertEqual(self.cycled, [])

    def test_waits_for_reports_to_finish(self):
        self.playing()
        self.lose()
        self.router, self.reports = "bb:bb", True
        self.minutes(30)
        self.assertEqual(self.cycled, [])
        self.reports = False
        self.minutes(1)
        self.assertEqual(self.cycled, [1])

    def test_never_at_night_but_yes_after_hours(self):
        self.playing()
        self.lose()
        self.router = "bb:bb"
        self.minutes(60, NIGHT)
        self.assertEqual(self.cycled, [])
        self.minutes(1, EVENING)
        self.assertEqual(self.cycled, [1])

    def test_tries_less_and_less_often(self):
        self.playing()
        self.lose()
        self.router = "bb:bb"
        self.minutes(8 * 60)
        self.assertLessEqual(len(self.cycled), 11)
        self.assertGreaterEqual(len(self.cycled), 8)

    def test_without_a_known_router_nothing_happens(self):
        self.clock()
        self.lose()
        self.router = "bb:bb"
        self.minutes(60)
        self.router = ""                                  # offline: wifi-selfheal's job
        run._write("wifi.json", {"router": "aa:aa"})
        self.minutes(60)
        self.assertEqual(self.cycled, [])

    def test_the_tv_moving_with_her_is_the_new_right_router(self):
        self.playing()
        self.router = "bb:bb"
        self.minutes(6)
        self.assertEqual(run._read("wifi.json"), {"router": "bb:bb"})
        self.assertEqual(self.cycled, [])


class Mac(unittest.TestCase):
    """What the Mac's own tools say, as Lucy 6 says it."""
    PORTS = "Hardware Port: Ethernet\nDevice: en0\n\nHardware Port: Wi-Fi\nDevice: en1\n"
    WAY = "   route to: default\n    gateway: 10.0.0.1\n  interface: en1\n"
    ARP = "? (10.0.0.1) at 2:aa:3:44:55:d on en1 ifscope [ethernet]\n"
    PS = ("COMMAND\n/x/Python -u -m automations.day_orchestrator.mini_control --loop --lane read\n"
          "/x/Python -u -m automations.shared.session_holder --interval 6\n"
          "/x/Python -W ignore -m automations.lobby_tv.run\n")

    def says(self, **out):
        calls = []

        def run_(*cmd, wait=15):
            calls.append(cmd)
            return out.get(cmd[0], "")
        for p in (mock.patch.object(wifi, "_run", run_), mock.patch.object(wifi.sys, "platform", "darwin"),
                  mock.patch.object(wifi.time, "sleep", lambda s: None)):
            p.start()
            self.addCleanup(p.stop)
        return calls

    def test_router(self):
        self.says(networksetup=self.PORTS, route=self.WAY, arp=self.ARP)
        self.assertEqual(wifi.router(), "02:aa:03:44:55:0d")

    def test_on_a_cable_or_offline_there_is_no_router(self):
        self.says(networksetup=self.PORTS, route=self.WAY.replace("en1", "en0"), arp=self.ARP)
        self.assertEqual(wifi.router(), "")
        self.says(networksetup=self.PORTS, route="", arp=self.ARP)
        self.assertEqual(wifi.router(), "")
        self.says(networksetup=self.PORTS, route=self.WAY, arp="? (10.0.0.1) at (incomplete) on en1\n")
        self.assertEqual(wifi.router(), "")

    def test_busy(self):
        self.says(ps=self.PS)
        self.assertFalse(wifi.busy())
        self.says(ps=self.PS + "/x/Python -m automations.digi_docs.run --send\n")
        self.assertTrue(wifi.busy())
        self.says(ps="")
        self.assertTrue(wifi.busy())

    def test_always_ends_with_the_wifi_on(self):
        calls = self.says(networksetup=self.PORTS)
        with mock.patch.object(wifi.time, "sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                wifi.off_and_on()
        self.assertEqual([c[-1] for c in calls if "-setairportpower" in c], ["off", "on"])

    def test_not_a_mac(self):
        calls = self.says(networksetup=self.PORTS)
        with mock.patch.object(wifi.sys, "platform", "win32"):
            self.assertEqual(wifi.router(), "")
            wifi.off_and_on()
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
