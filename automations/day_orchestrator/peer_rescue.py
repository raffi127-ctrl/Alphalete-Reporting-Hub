"""Restart a frozen Lucy from another Lucy on the office network.

    lucy restart "Lucy 4"            restart its queue readers (from a healthy peer)
    lucy restart "Lucy 4" reboot     reboot the whole Mac
    lucy restart "Lucy 4" status     just look: login session, agents, top CPU
    lucy peer_keys_sync              (every Lucy) swap peer keys -- run once, and
                                     again after a new Lucy joins

WHY (2026-12-11). Lucy 4 stopped at 02:27 and stayed frozen until a person
restarted it at 09:42: its whole 4am batch missed. It was on the office network
the whole time with SSH open, but a box whose own queue is dead can only be
reached from OUTSIDE it, and neither Lucy 1 nor Lucy 3 had a key Lucy 4 would
accept ("Permission denied (publickey...)"). The laptop was off-site. Same shape
as 10/20 (Lucy 1), 11/12 (Lucy 3) and 11/21 (Lucy 2 + 4), each fixed only where a
key happened to exist.

HOW. Every Lucy has its own peer key (~/.ssh/lucy_peer), publishes the PUBLIC
half to the control workbook's 'Peer Keys' tab, and trusts every other Lucy's
public key -- but only to run deploy/peer_rescue_remote.sh, pinned with
`command=` + `restrict` + an office-network `from=`. A stolen peer key can check,
kick the queue, reboot, or (2026-12-23) replace a DEAD Google login with a working
one (google_login.py); it cannot open a shell, read a file or forward a port.

No machine DEPENDS on another (feedback_machines_never_depend_on_each_other):
this is a rescue path only, symmetric, and any one healthy Lucy can do it.
Nothing runs it automatically -- a person asks.
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import shlex
import socket
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
REMOTE_SCRIPT = "deploy/peer_rescue_remote.sh"
KEY = Path.home() / ".ssh" / "lucy_peer"
AUTHORIZED = Path.home() / ".ssh" / "authorized_keys"
#: Every authorized_keys line this module owns ends with this comment, so a
#: re-sync replaces exactly its own lines and never touches anyone else's key
#: (Megan's laptop key, Lucy 1 <-> Lucy 3's older keys).
MARK = "lucy-peer:"
VERBS = ("status", "kick", "reboot", "disk", "messages30", "oldpictures")
KEYS_TAB = "Peer Keys"
#: The Mac account each Lucy runs as (the repo lives in its ~/recruiting-report).
#: Not in fleet.py because nothing else needs it; a new Lucy adds a line here
#: (test_peer_rescue fails until it does).
SSH_USER = {"Lucy 1": "alphalete", "Lucy 2": "lucy2", "Lucy 3": "lucy3",
            "Lucy 4": "lucy4", "Lucy 5": "lucyreporting", "Lucy 6": "Lucy6"}
#: Office-network sources only. A peer key used from anywhere else is refused
#: by sshd before the script runs.
FROM = "192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,fe80::/10,127.0.0.1,::1"
#: The ONE verb a Lucy's own key may run on itself, and only from this Mac.
#: Messages keeps a copy of every picture Lucy texts (~1 GB a day on Lucy 4)
#: and the queue's background jobs can't read Messages' folder -- an SSH
#: login can. So once a week each Lucy logs into itself to delete its own
#: pictures older than 30 days (Megan, 2026-12-11: "Yes, weekly"). Itself,
#: not a neighbour: no Lucy's cleanup depends on another being up.
SELF_VERB = "oldpictures"
SELF_FROM = "127.0.0.1,::1"
#: Who to ask, in order, among the peers whose queue is answering. The rescuer
#: has to be on the SAME network as the frozen box, so the office minis come
#: first: Lucy 3 (least loaded in the mornings), Lucy 1, Lucy 4, then 5 and 6.
#: Lucy 2 is a MacBook and last.
PREFER = ("Lucy 3", "Lucy 1", "Lucy 4", "Lucy 5", "Lucy 6", "Lucy 2")
#: A peer whose queue finished a row this recently is alive enough to send it.
FRESH_MIN = 30

#: The pre-peer-key kick, kept for boxes that already trust each other's
#: DEFAULT key (Lucy 1 <-> Lucy 3 since October) but haven't pulled the script.
LEGACY_KICK = (
    "cd ~/recruiting-report 2>/dev/null && "
    "(git pull --ff-only -q && echo PULLED $(git log --oneline -1) "
    "|| echo 'PULL SKIPPED'); "
    "launchctl kickstart -k gui/$(id -u)/com.alphalete.mini-control; "
    "launchctl kickstart -k gui/$(id -u)/com.alphalete.mini-control-read "
    "2>/dev/null; "
    "launchctl kickstart -k gui/$(id -u)/com.alphalete.mini-control-text "
    "2>/dev/null; echo KICKED; launchctl list | grep mini-control; "
    "echo '--- top cpu/mem ---'; "
    "ps -Ao pid,%cpu,%mem,etime,comm -r | head -6; "
    "vm_stat | egrep 'free|Swap' ")


# --- names --------------------------------------------------------------------
def runners() -> Tuple[str, ...]:
    from automations.shared import fleet
    return tuple(fleet.RUNNERS)


def canon(name: str, roster: Iterable[str] = ()) -> Optional[str]:
    """'lucy4' / 'Lucy 4' / '4' -> 'Lucy 4' when it is on the roster."""
    roster = tuple(roster) or runners()
    m = re.search(r"(\d+)", str(name or ""))
    if not m:
        return None
    want = "Lucy %s" % m.group(1)
    return want if want in roster else None


def parse_request(text: str, roster: Iterable[str] = ()) -> Tuple[Optional[str], str]:
    """'"Lucy 4" reboot' -> ('Lucy 4', 'reboot'). The verb defaults to kick --
    the gentle one. Quotes the queue adds around args don't matter."""
    text = str(text or "")
    verb = next((v for v in VERBS if re.search(r"\b%s\b" % v, text, re.I)), "kick")
    return canon(text, roster), verb


def hosts_for(name: str) -> List[str]:
    """Bonjour names to try, from fleet.HOSTNAMES ('.local' added if missing)."""
    from automations.shared import fleet
    out = []
    for h in fleet.HOSTNAMES.get(name, ()):
        h = h.strip()
        if h and "." not in h:
            h += ".local"
        if h and h not in out:
            out.append(h)
    return out


def this_machine() -> Optional[str]:
    """Which Lucy THIS box is -- proven by its Bonjour name, not assumed.

    The .machine-profile marker defaults to 'Lucy 1' on a box without one, so it
    can't be trusted here: a key sync on Megan's laptop would otherwise install
    the peers' keys on her laptop. None = not a Lucy; refuse."""
    from automations.shared import fleet
    try:
        local = subprocess.run(["scutil", "--get", "LocalHostName"],
                               capture_output=True, text=True,
                               timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        local = ""
    names = {n.lower() for n in (local, local + ".local", socket.gethostname()) if n}
    for m, hosts in fleet.HOSTNAMES.items():
        for h in hosts:
            h = h.lower()
            if h in names or (h + ".local") in names:
                return m
    return None


# --- authorized_keys (pure) ---------------------------------------------------
def authorized_line(machine: str, pubkey: str, script: str, *,
                    only_verb: str = "") -> str:
    """One pinned authorized_keys line for `machine`'s peer key.

    only_verb: the line for this Lucy's OWN key -- from this Mac only, and the
    verb is fixed here, so whatever the caller asks for, that is what runs."""
    parts = (pubkey or "").split()
    if len(parts) < 2 or not parts[0].startswith(("ssh-", "ecdsa-")):
        raise ValueError("not an SSH public key: %r" % (pubkey or "")[:40])
    cmd = "/bin/bash %s" % shlex.quote(script)
    src, tag = FROM, machine.replace(" ", "")
    if only_verb:
        if only_verb not in VERBS:
            raise ValueError("not a verb: %r" % only_verb)
        cmd = "SSH_ORIGINAL_COMMAND=%s %s" % (only_verb, cmd)
        src, tag = SELF_FROM, tag + "-self"
    cmd = cmd.replace("\\", "\\\\").replace('"', '\\"')
    return 'restrict,from="%s",command="%s" %s %s %s%s' % (
        src, cmd, parts[0], parts[1], MARK, tag)


def merge_authorized(existing: str, lines: Iterable[str]) -> str:
    """`existing` minus every line we own, plus `lines` -- everything else kept
    byte for byte, in order."""
    kept = [l for l in (existing or "").splitlines() if not _ours(l)]
    out = kept + sorted(set(lines))
    return "\n".join(out) + "\n" if out else ""


def _ours(line: str) -> bool:
    toks = line.strip().split()
    return bool(toks) and toks[-1].startswith(MARK)


# --- picking who rescues ------------------------------------------------------
def pick_rescuer(target: str, last_seen: Dict[str, Optional[dt.datetime]],
                 now: Optional[dt.datetime] = None,
                 prefer: Iterable[str] = PREFER) -> Optional[str]:
    """The first of `prefer` whose queue finished a row in the last FRESH_MIN
    minutes; if none has, the first of `prefer` that isn't the target (a quiet
    queue is usually just idle). Never the target."""
    now = now or dt.datetime.now().astimezone()
    order = [m for m in prefer if m != target]
    order += sorted(m for m in last_seen if m != target and m not in order)
    for m in order:
        t = last_seen.get(m)
        if t is not None and (now - t).total_seconds() <= FRESH_MIN * 60:
            return m
    return order[0] if order else None


# --- running it ---------------------------------------------------------------
def _ssh(user: str, host: str, remote: str, *, peer_key: bool,
         timeout: int = 90, stdin: Optional[str] = None) -> Tuple[int, str]:
    cmd = ["ssh", "-4", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
           "-o", "StrictHostKeyChecking=accept-new"]
    if peer_key:
        cmd += ["-o", "IdentitiesOnly=yes", "-i", str(KEY)]
    cmd += ["%s@%s" % (user, host), remote]
    try:
        feed = {"input": stdin} if stdin is not None else {}
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **feed)
    except subprocess.TimeoutExpired:
        return 124, "ssh timed out after %ss" % timeout
    except Exception as e:  # noqa: BLE001
        return 255, "could not run ssh (%s)" % type(e).__name__
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def _done(verb: str, out: str) -> bool:
    return {"kick": "KICKED", "reboot": "REBOOTING", "status": "login session:",
            "disk": "DISK-DONE", "messages30": "MESSAGES30-DONE",
            "oldpictures": "OLDPICTURES-DONE"}[verb] in out


def rescue(target: str, verb: str = "kick") -> Tuple[bool, str]:
    """Run `verb` on `target` over SSH from this box. Peer key first; then this
    box's default key (where an older unrestricted key already works)."""
    if verb not in VERBS:
        return False, "verb must be one of %s" % ", ".join(VERBS)
    user = SSH_USER.get(target)
    hosts = hosts_for(target)
    if not user or not hosts:
        return False, "don't know how to reach %s (no user/host on file)" % target
    me = this_machine()
    if me == target:
        return False, "%s can't rescue itself -- ask from another Lucy" % target
    legacy = ("cd ~/recruiting-report 2>/dev/null && if [ -f %s ]; then "
              "SSH_ORIGINAL_COMMAND=%s /bin/bash %s; else %s; fi"
              % (REMOTE_SCRIPT, verb, REMOTE_SCRIPT,
                 LEGACY_KICK if verb == "kick" else "echo 'no rescue script there yet'"))
    tried = []
    for host in hosts:
        for how, remote, peer in (("peer key", verb, True),
                                  ("this box's own key", legacy, False)):
            if peer and not KEY.exists():
                continue
            rc, out = _ssh(user, host, remote, peer_key=peer,
                           timeout={"disk": 360, "oldpictures": 1500}.get(verb, 90))
            # The script answered = we got in. Its verdict stands either way:
            # trying the other key would only run the same thing twice.
            if (_done(verb, out) or "login session:" in out or "refused:" in out
                    or "MESSAGES30-FAILED" in out):
                return _done(verb, out), "%s (%s) via %s:\n%s" % (
                    target, host, how, out[-900:])
            tried.append("%s %s: %s" % (host, how, _why(rc, out)))
    return False, ("could not reach %s from %s.\n  %s\nIf it says Permission "
                   "denied: run `lucy peer_keys_sync` (every Lucy) and retry."
                   % (target, me or socket.gethostname(), "\n  ".join(tried)))


def google_login(target: str, verb: str, bundle: str = "") -> Tuple[bool, str]:
    """Check, or replace the dead ones of, `target`'s Google logins. Peer key
    only, and the bundle travels on stdin, never on a command line."""
    from automations.day_orchestrator import google_login as GL
    if verb not in (GL.INSTALL_VERB, GL.CHECK_VERB):
        return False, "not a google login verb"
    user, hosts = SSH_USER.get(target), hosts_for(target)
    if not user or not hosts:
        return False, "don't know how to reach %s (no user/host on file)" % target
    tried = []
    for host in hosts:
        rc, out = _ssh(user, host, verb, peer_key=True, timeout=180, stdin=bundle)
        if GL.DONE in out or GL.FAILED in out or "refused:" in out:
            return GL.DONE in out, "%s:\n%s" % (target, out[-900:])
        tried.append("%s: %s" % (host, _why(rc, out)))
    return False, "could not reach %s.\n  %s" % (target, "\n  ".join(tried))


def _why(rc: int, out: str) -> str:
    last = [l for l in (out or "").splitlines() if l.strip()][-1:] or ["no output"]
    return "rc=%s %s" % (rc, last[0][:160])


# --- key sync -----------------------------------------------------------------
def ensure_key(machine: str) -> str:
    """This box's peer key (made once), as its public line."""
    KEY.parent.mkdir(mode=0o700, exist_ok=True)
    if not KEY.exists():
        r = subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "",
                            "-C", MARK + machine.replace(" ", ""), "-f", str(KEY)],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError("ssh-keygen failed: %s" % (r.stderr or r.stdout)[:200])
    return KEY.with_name(KEY.name + ".pub").read_text().strip()


def _keys_ws():
    from automations.day_orchestrator.mini_control import _book
    sh, _ = _book()
    try:
        return sh.worksheet(KEYS_TAB)
    except Exception:  # noqa: BLE001 -- first sync anywhere makes the tab
        ws = sh.add_worksheet(title=KEYS_TAB, rows=20, cols=3)
        ws.update([["Machine", "Public key", "Updated"]], "A1",
                  value_input_option="RAW")
        return ws


def sync(dry_run: bool = False) -> Tuple[bool, str]:
    """Publish this Lucy's peer key and trust every other Lucy's."""
    me = this_machine()
    if not me:
        return False, ("not a Lucy (Bonjour name %s isn't in fleet.HOSTNAMES) -- "
                       "refusing to install peer keys here" % socket.gethostname())
    pub = ensure_key(me)
    ws = _keys_ws()
    rows = ws.get_all_values()
    stamp = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    mine = next((i for i, r in enumerate(rows[1:], start=2) if r and r[0] == me), None)
    if not dry_run:
        if mine is None:
            ws.append_row([me, pub, stamp], value_input_option="RAW")
        elif rows[mine - 1][1:2] != [pub]:
            ws.update([[me, pub, stamp]], "A%d" % mine, value_input_option="RAW")
    roster = runners()
    peers = {r[0]: r[1] for r in rows[1:]
             if len(r) > 1 and r[0] in roster and r[0] != me and r[1].strip()}
    script = str(REPO_ROOT / REMOTE_SCRIPT)
    lines, bad = [], []
    for m, k in sorted(peers.items()):
        try:
            lines.append(authorized_line(m, k, script))
        except ValueError:
            bad.append(m)
    try:
        lines.append(authorized_line(me, pub, script, only_verb=SELF_VERB))
    except ValueError:
        bad.append(me)
    old = AUTHORIZED.read_text() if AUTHORIZED.exists() else ""
    new = merge_authorized(old, lines)
    changed = new != old
    if changed and not dry_run:
        AUTHORIZED.parent.mkdir(mode=0o700, exist_ok=True)
        bak = AUTHORIZED.with_name("authorized_keys.before-lucy-peer")
        if old and not bak.exists():
            bak.write_text(old)
            os.chmod(bak, 0o600)
        AUTHORIZED.write_text(new)
        os.chmod(AUTHORIZED, 0o600)
    missing = [m for m in roster if m != me and m not in peers]
    facts = subprocess.run(["/bin/bash", str(REPO_ROOT / REMOTE_SCRIPT)],
                           env=dict(os.environ, SSH_ORIGINAL_COMMAND="status"),
                           capture_output=True, text=True, timeout=30).stdout
    keep = [l for l in facts.splitlines()
            if l.startswith(("auto-login", "reboot rights", "login session"))]
    msg = ["%s%s: key published; trusts %s%s%s" % (
        "(dry run) " if dry_run else "", me,
        ", ".join(sorted(peers)) or "nobody yet",
        "" if changed else " (no change)",
        "; waiting on %s to sync" % ", ".join(missing) if missing else "")]
    if bad:
        msg.append("unreadable key for: %s" % ", ".join(bad))
    msg += keep
    return True, "\n".join(msg)


def prune_own_pictures(timeout: int = 1500) -> Tuple[bool, str]:
    """Delete THIS Lucy's Messages pictures older than 30 days, by logging into
    itself with its own key (the self line sync() installs). stall_watch calls
    it once a week. Returns (worked, one line of what happened)."""
    if not KEY.exists():
        return False, "no peer key on this Mac (run `lucy peer_keys_sync`)"
    import getpass
    rc, out = _ssh(getpass.getuser(), "127.0.0.1", SELF_VERB, peer_key=True,
                   timeout=timeout)
    ok = "OLDPICTURES-DONE" in out
    said = [l.strip() for l in out.splitlines()
            if l.strip() and "OLDPICTURES-DONE" not in l]
    if not said:
        return ok, "no answer (ssh exit %d)" % rc
    return ok, " · ".join(said)[-400:]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--target", help="the Lucy to rescue, e.g. 'Lucy 4' or lucy4")
    ap.add_argument("--do", default="kick", choices=VERBS)
    ap.add_argument("--sync-keys", action="store_true",
                    help="publish this Lucy's peer key + trust the others'")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if a.sync_keys:
        ok, msg = sync(dry_run=a.dry_run)
    else:
        t = canon(a.target or "")
        if not t:
            print("--target must be one of %s" % ", ".join(runners()))
            return 2
        ok, msg = rescue(t, a.do)
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
