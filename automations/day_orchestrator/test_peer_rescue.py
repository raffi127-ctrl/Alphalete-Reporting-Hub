"""Peer rescue -- one Lucy restarting another over the office network.

    python -m unittest automations.day_orchestrator.test_peer_rescue

No network, no SSH, no Sheet. Pins the parts that would hurt if they drifted:
  * a peer key can only ever run deploy/peer_rescue_remote.sh (the
    authorized_keys line is pinned, restricted, and sshd-valid);
  * a key re-sync touches ONLY its own lines -- Megan's laptop key and the old
    Lucy 1 <-> Lucy 3 keys survive byte for byte;
  * the remote script refuses anything but status / kick / reboot;
  * the rescuer is never the frozen box itself;
  * the rescue rides the READ lane, so it isn't stuck behind the rescuer's own
    reports (Lucy 1 was hours deep the morning Lucy 4 froze, 2026-12-11).
"""
from __future__ import annotations

import datetime as dt
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from automations.day_orchestrator import peer_rescue as PR

ROSTER = ("Lucy 1", "Lucy 2", "Lucy 3", "Lucy 4")
PUB = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIGl0c2Fub3RyZWFsa2V5Zm9ydGVzdGluZ29ubHkx lucy-peer:Lucy3"
SCRIPT = "/Users/lucy4/recruiting-report/deploy/peer_rescue_remote.sh"
REMOTE = Path(PR.REPO_ROOT) / PR.REMOTE_SCRIPT


class EveryLucyCanBeReached(unittest.TestCase):
    """2026-12-23: Lucy 5 and 6 lost their Google login a day after they joined
    and no other Lucy could help -- they had never been added here."""

    def test_each_runner_has_a_mac_account_a_host_and_a_turn(self):
        for m in PR.runners():
            self.assertTrue(PR.SSH_USER.get(m), m)
            self.assertTrue(PR.hosts_for(m), m)
            self.assertIn(m, PR.PREFER)


class Names(unittest.TestCase):
    def test_canon(self):
        for raw in ("Lucy 4", "lucy4", "LUCY-4", "'Lucy 4'", "4"):
            self.assertEqual(PR.canon(raw, ROSTER), "Lucy 4", raw)
        self.assertIsNone(PR.canon("Lucy 9", ROSTER))
        self.assertIsNone(PR.canon("nobody", ROSTER))

    def test_parse_request_defaults_to_the_gentle_verb(self):
        self.assertEqual(PR.parse_request("'Lucy 4'", ROSTER), ("Lucy 4", "kick"))
        self.assertEqual(PR.parse_request("'Lucy 4' reboot", ROSTER), ("Lucy 4", "reboot"))
        self.assertEqual(PR.parse_request("Lucy 2 STATUS", ROSTER), ("Lucy 2", "status"))
        # 'rebooted' is not the verb 'reboot' -- whole words only.
        self.assertEqual(PR.parse_request("Lucy 3 rebooted", ROSTER), ("Lucy 3", "kick"))


class AuthorizedKeys(unittest.TestCase):
    def test_line_is_pinned_and_restricted(self):
        line = PR.authorized_line("Lucy 3", PUB, SCRIPT)
        self.assertTrue(line.startswith('restrict,from="'), line)
        self.assertIn('command="/bin/bash %s"' % SCRIPT, line)
        self.assertTrue(line.endswith(" lucy-peer:Lucy3"), line)
        self.assertNotIn("192.168.0.0/16,10", line.split("command=")[1])

    def test_line_is_valid_for_sshd(self):
        """ssh-keygen parses authorized_keys options the same way sshd does.
        A real throwaway key, so the key blob itself is valid too."""
        with tempfile.TemporaryDirectory() as d:
            k = Path(d) / "k"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "",
                            "-f", str(k)], check=True, capture_output=True)
            line = PR.authorized_line("Lucy 3", (Path(d) / "k.pub").read_text(),
                                      SCRIPT)
            p = Path(d) / "authorized_keys"
            p.write_text(line + "\n")
            r = subprocess.run(["ssh-keygen", "-l", "-f", str(p)],
                               capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ED25519", r.stdout)

    def test_self_line_runs_one_verb_from_this_mac_only(self):
        line = PR.authorized_line("Lucy 4", PUB, SCRIPT, only_verb="oldpictures")
        self.assertTrue(line.startswith('restrict,from="127.0.0.1,::1",'), line)
        self.assertIn('command="SSH_ORIGINAL_COMMAND=oldpictures /bin/bash %s"'
                      % SCRIPT, line)
        self.assertTrue(line.endswith(" lucy-peer:Lucy4-self"), line)
        self.assertTrue(PR._ours(line))        # a re-sync replaces it too
        with self.assertRaises(ValueError):
            PR.authorized_line("Lucy 4", PUB, SCRIPT, only_verb="rm -rf")

    def test_self_line_is_valid_for_sshd(self):
        with tempfile.TemporaryDirectory() as d:
            k = Path(d) / "k"
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "",
                            "-f", str(k)], check=True, capture_output=True)
            line = PR.authorized_line("Lucy 4", (Path(d) / "k.pub").read_text(),
                                      SCRIPT, only_verb="oldpictures")
            p = Path(d) / "authorized_keys"
            p.write_text(line + "\n")
            r = subprocess.run(["ssh-keygen", "-l", "-f", str(p)],
                               capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_refuses_a_non_key(self):
        for bad in ("", "hello world", "-----BEGIN OPENSSH PRIVATE KEY-----"):
            with self.assertRaises(ValueError):
                PR.authorized_line("Lucy 3", bad, SCRIPT)

    def test_merge_keeps_everyone_elses_keys(self):
        megan = "ssh-ed25519 AAAAmegan megan@laptop"
        old_l1 = "ssh-rsa AAAAold alphalete@Alphaletes-Mac-mini.local"
        stale = 'restrict,command="x" ssh-ed25519 AAAAstale lucy-peer:Lucy2'
        existing = "\n".join([megan, stale, old_l1]) + "\n"
        new_line = PR.authorized_line("Lucy 3", PUB, SCRIPT)
        out = PR.merge_authorized(existing, [new_line])
        lines = out.splitlines()
        self.assertEqual(lines[:2], [megan, old_l1])     # untouched, in order
        self.assertNotIn(stale, lines)                    # our old line replaced
        self.assertEqual(lines[2:], [new_line])
        self.assertEqual(PR.merge_authorized(out, [new_line]), out)  # idempotent

    def test_merge_with_no_peers_removes_only_ours(self):
        megan = "ssh-ed25519 AAAAmegan megan@laptop"
        ours = 'restrict ssh-ed25519 AAAAx lucy-peer:Lucy1'
        self.assertEqual(PR.merge_authorized(megan + "\n" + ours + "\n", []),
                         megan + "\n")
        self.assertEqual(PR.merge_authorized("", []), "")


class PickRescuer(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 11, 9, 0).astimezone()

    def ago(self, minutes):
        return self.NOW - dt.timedelta(minutes=minutes)

    def test_never_the_target(self):
        for target in ROSTER:
            seen = {m: self.ago(1) for m in ROSTER}
            self.assertNotEqual(PR.pick_rescuer(target, seen, now=self.NOW), target)

    def test_first_preferred_peer_that_is_answering(self):
        seen = {"Lucy 1": self.ago(2), "Lucy 2": self.ago(1), "Lucy 3": self.ago(300)}
        # Lucy 3 is preferred but its queue hasn't answered in 5h; Lucy 1 has.
        self.assertEqual(PR.pick_rescuer("Lucy 4", seen, now=self.NOW), "Lucy 1")

    def test_quiet_fleet_falls_back_to_preference(self):
        seen = {"Lucy 1": None, "Lucy 2": None, "Lucy 3": None}
        self.assertEqual(PR.pick_rescuer("Lucy 4", seen, now=self.NOW), "Lucy 3")
        self.assertEqual(PR.pick_rescuer("Lucy 3", {"Lucy 1": None}, now=self.NOW),
                         "Lucy 1")


class RemoteScript(unittest.TestCase):
    def run_verb(self, verb):
        env = dict(os.environ, SSH_ORIGINAL_COMMAND=verb)
        return subprocess.run(["/bin/bash", str(REMOTE)], env=env,
                              capture_output=True, text=True, timeout=60)

    def test_refuses_anything_else(self):
        for cmd in ("bash", "rm -rf ~", "cat ~/.ssh/id_ed25519", "kickstart"):
            r = self.run_verb(cmd)
            self.assertEqual(r.returncode, 2, cmd)
            self.assertIn("refused", r.stdout)

    def test_status_is_read_only_and_says_what_rescue_needs(self):
        r = self.run_verb("status")
        self.assertEqual(r.returncode, 0, r.stderr)
        for want in ("login session:", "auto-login:", "reboot rights:",
                     "mini-control:"):
            self.assertIn(want, r.stdout)

    def test_reboot_refuses_without_auto_login(self):
        """Only runs where it CAN'T reboot: auto-login off here. Anywhere else
        the reboot verb would be real, so it is skipped, never run."""
        al = subprocess.run(["defaults", "read",
                             "/Library/Preferences/com.apple.loginwindow",
                             "autoLoginUser"], capture_output=True, text=True)
        if al.stdout.strip():
            self.skipTest("auto-login is on here; the reboot verb would be real")
        r = self.run_verb("reboot")
        self.assertEqual(r.returncode, 3, r.stdout)
        self.assertIn("CAN'T REBOOT SAFELY", r.stdout)
        self.assertNotIn("REBOOTING", r.stdout)

    def test_disk_is_read_only_and_answers(self):
        r = self.run_verb("disk")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("free:", r.stdout)
        self.assertIn("DISK-DONE", r.stdout)

    def test_messages30_is_a_known_verb(self):
        # Parsed only -- never RUN here: it would change this Mac's own
        # Messages setting.
        self.assertEqual(PR.parse_request('"Lucy 4" messages30', ROSTER),
                         ("Lucy 4", "messages30"))
        self.assertIn("messages30)", REMOTE.read_text())

    def test_oldpictures_deletes_only_old_pictures(self):
        # Runs against a FAKE home, never this Mac's own Messages.
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as home:
            att = Path(home) / "Library" / "Messages" / "Attachments"
            (att / "aa" / "old").mkdir(parents=True)
            (att / "bb" / "new").mkdir(parents=True)
            old = att / "aa" / "old" / "board.png"
            new = att / "bb" / "new" / "board.png"
            db = Path(home) / "Library" / "Messages" / "chat.db"
            for f in (old, new, db):
                f.write_bytes(b"x" * 10)
            # Back-dating mtime past the birth time moves the birth time too.
            subprocess.run(["touch", "-t", "202601010000", str(old), str(db)],
                           check=True)
            env = dict(os.environ, HOME=home, SSH_ORIGINAL_COMMAND="oldpictures")
            r = subprocess.run(["/bin/bash", str(REMOTE)], env=env,
                               capture_output=True, text=True, timeout=120)
            self.assertIn("removed 1 Messages pictures", r.stdout)
            self.assertIn("OLDPICTURES-DONE", r.stdout)
            self.assertFalse(old.exists())
            self.assertFalse((att / "aa").exists())     # emptied folders go
            self.assertTrue(new.exists())               # recent picture stays
            self.assertTrue(db.exists())                # never the texts
        self.assertEqual(PR.parse_request('"Lucy 4" oldpictures', ROSTER),
                         ("Lucy 4", "oldpictures"))

    def test_bash_syntax(self):
        r = subprocess.run(["/bin/bash", "-n", str(REMOTE)],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


class Lanes(unittest.TestCase):
    def test_registered_and_routed(self):
        from automations.day_orchestrator import mini_control as mc
        self.assertIn("peer_rescue", mc.ACTIONS)
        self.assertIn("peer_keys_sync", mc.ACTIONS)
        # The rescue must not wait behind the rescuer's own reports.
        self.assertTrue(mc._lane_owns("peer_rescue", mc.LANE_READ))
        self.assertFalse(mc._lane_owns("peer_rescue", mc.LANE_MAIN))
        # A laptop on older code queues a plain `restart` row; it must run.
        self.assertIs(mc.ACTIONS["restart"], mc.ACTIONS["peer_rescue"])
        self.assertTrue(mc._lane_owns("restart", mc.LANE_READ))
        # Key sync is plumbing: it runs on a day the report cap is spent.
        self.assertIn("peer_keys_sync", mc.PLUMBING_ACTIONS)


class RestartCommand(unittest.TestCase):
    """`lucy restart "Lucy 4"` queues the rescue on a PEER, never on Lucy 4."""

    def setUp(self):
        from automations.day_orchestrator import mini_control as mc
        self.mc = mc
        self.queued = []
        self._enq, self._last = mc.enqueue, mc._last_answer
        mc.enqueue = lambda action, args="", **k: self.queued.append(
            (action, args, k.get("machine")))
        now = dt.datetime.now().astimezone()
        mc._last_answer = lambda m: now if m == "Lucy 1" else None

    def tearDown(self):
        self.mc.enqueue, self.mc._last_answer = self._enq, self._last

    def test_goes_to_an_answering_peer(self):
        self.assertEqual(self.mc.main(["--enqueue", "restart", "Lucy 4"]), 0)
        self.assertEqual(self.queued, [("peer_rescue", "'Lucy 4' kick", "Lucy 1")])

    def test_reboot_and_hand_picked_rescuer(self):
        self.mc.main(["--machine", "Lucy 3", "--enqueue", "restart", "lucy4", "reboot"])
        self.assertEqual(self.queued, [("peer_rescue", "'Lucy 4' reboot", "Lucy 3")])

    def test_cannot_rescue_itself_or_nobody(self):
        self.assertEqual(self.mc.main(["--machine", "Lucy 4", "--enqueue",
                                       "restart", "Lucy 4"]), 2)
        self.assertEqual(self.mc.main(["--enqueue", "restart", "Lucy 9"]), 2)
        self.assertEqual(self.queued, [])


class RescueFlow(unittest.TestCase):
    """Which key is tried, and when it stops -- with ssh faked out."""

    def setUp(self):
        self.saved = (PR._ssh, PR.this_machine, PR.KEY)
        self.calls = []
        PR.this_machine = lambda: "Lucy 3"
        PR.KEY = Path(__file__)          # "exists"

    def tearDown(self):
        PR._ssh, PR.this_machine, PR.KEY = self.saved

    def fake(self, answers):
        def _ssh(user, host, remote, *, peer_key, timeout=90):
            self.calls.append((host, peer_key))
            return answers.pop(0)
        PR._ssh = _ssh

    def test_peer_key_kick(self):
        self.fake([(0, "restarted: mini-control\nKICKED\nlogin session: yes")])
        ok, msg = PR.rescue("Lucy 4", "kick")
        self.assertTrue(ok, msg)
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.calls[0][1])           # the peer key, first try

    def test_a_refusal_is_final_not_retried_with_the_other_key(self):
        self.fake([(3, "login session: yes\nCAN'T REBOOT: no passwordless sudo")])
        ok, msg = PR.rescue("Lucy 4", "reboot")
        self.assertFalse(ok)
        self.assertIn("CAN'T REBOOT", msg)
        self.assertEqual(len(self.calls), 1)

    def test_denied_peer_key_falls_back_then_reports_both(self):
        self.fake([(255, "Permission denied (publickey)."),
                   (255, "Permission denied (publickey).")] * 3)
        ok, msg = PR.rescue("Lucy 4", "kick")
        self.assertFalse(ok)
        self.assertIn("peer_keys_sync", msg)
        self.assertEqual([p for _, p in self.calls][:2], [True, False])

    def test_cannot_rescue_itself(self):
        PR.this_machine = lambda: "Lucy 4"
        ok, msg = PR.rescue("Lucy 4", "kick")
        self.assertFalse(ok)
        self.assertIn("itself", msg)


class Refusals(unittest.TestCase):
    def test_unknown_verb(self):
        ok, msg = PR.rescue("Lucy 4", "shell")
        self.assertFalse(ok)
        self.assertIn("verb", msg)


if __name__ == "__main__":
    unittest.main()
