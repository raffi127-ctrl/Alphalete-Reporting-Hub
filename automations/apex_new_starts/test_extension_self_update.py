"""Lucy Onboarding updates itself -- nobody pulls, nobody clicks reload.

Megan, 2026-12-10: "we need to make it where any updates automatically go on
without the user having to update". Two halves:

  * auto_update_mac.sh -- a quiet `git pull` every 5 minutes (LaunchAgent);
  * background.js      -- compares the files on disk with the ones it loaded
                          and reloads itself onto new ones, never while the
                          icon or an Apex tab is open.

Opens no browser and starts nothing real: `launchctl` is a stub on PATH.

    python -m pytest automations/apex_new_starts/test_extension_self_update.py
"""
from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

EXT = Path(__file__).resolve().parents[2] / "extension" / "apex-new-starts"
SCRIPT = EXT / "auto_update_mac.sh"
LABEL = "com.alphalete.lucy-onboarding-update"


def _own_files():
    src = (EXT / "background.js").read_text(encoding="utf-8")
    block = re.search(r"const OWN_FILES = \[(.*?)\];", src, re.S).group(1)
    return set(re.findall(r"'([^']+)'", block))


def test_every_file_the_extension_runs_is_watched():
    # A file left off the list could change and the reload never happen.
    on_disk = {p.name for p in EXT.iterdir()
               if p.is_file() and p.suffix in (".js", ".html", ".css")}
    on_disk.add("manifest.json")
    assert _own_files() == on_disk


def test_the_manifest_can_set_the_5_minute_check():
    m = json.loads((EXT / "manifest.json").read_text(encoding="utf-8"))
    assert "alarms" in m["permissions"]


def test_it_never_reloads_under_someones_hands():
    src = (EXT / "background.js").read_text(encoding="utf-8")
    body = src[src.index("async function selfUpdate"):]
    body = body[:body.index("\n}\n")]
    reload_at = body.index("chrome.runtime.reload()")
    assert body.index("getContexts") < reload_at        # the icon is open
    assert body.index("apexOpen()") < reload_at         # Apex is open
    # The icon's own check holds back for Apex too, and only once in 2 min.
    pop = (EXT / "popup.js").read_text(encoding="utf-8")
    fn = pop[pop.index("async function newerCodeWaiting"):]
    fn = fn[:fn.index("\n  }\n")]
    assert fn.index("if (apex) return false") < fn.index("chrome.runtime.reload()")
    assert "selfReloadAt" in fn


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture
def mac(tmp_path):
    if sys.platform != "darwin" or not shutil.which("plutil"):
        pytest.skip("the auto-update half is the Mac's LaunchAgent")
    home = tmp_path / "home"
    home.mkdir()
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    calls = tmp_path / "launchctl.calls"
    (bin_ / "launchctl").write_text('#!/bin/sh\necho "$@" >> "%s"\n' % calls)
    (bin_ / "launchctl").chmod(0o755)
    env = {**os.environ, "HOME": str(home),
           "PATH": "%s:%s" % (bin_, os.environ.get("PATH", ""))}
    return tmp_path, home, env, calls


def _repo(root: Path, full_hub: bool) -> Path:
    """A clone shaped like the real one: the extension folder, and -- for a
    full Hub copy -- an automations/ folder beside it."""
    origin = root / "origin"
    (origin / "extension" / "apex-new-starts").mkdir(parents=True)
    shutil.copy(SCRIPT, origin / "extension" / "apex-new-starts" / SCRIPT.name)
    (origin / "extension" / "apex-new-starts" / "popup.js").write_text("v1")
    if full_hub:
        (origin / "automations").mkdir()
        (origin / "automations" / "x.py").write_text("")
    _git("init", "-q", "-b", "main", cwd=origin)
    _git("add", "-A", cwd=origin)
    _git("commit", "-q", "-m", "v1", cwd=origin)
    clone = root / "clone"
    _git("clone", "-q", str(origin), str(clone), cwd=root)
    return clone


def test_a_lucy_machines_hub_copy_is_left_alone(mac):
    # A computer that runs Lucy's scheduled reports has its own updates; a
    # pull mid-run there would land in the middle of a report.
    tmp, home, env, calls = mac
    agents = home / "Library/LaunchAgents"
    agents.mkdir(parents=True)
    (agents / "com.alphalete.day-orchestrator.plist").write_text("<plist/>")
    clone = _repo(tmp, full_hub=True)
    out = subprocess.run(["sh", str(clone / "extension/apex-new-starts" / SCRIPT.name)],
                         env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "runs Lucy's scheduled reports" in out.stdout
    assert not (agents / (LABEL + ".plist")).exists()
    assert not calls.exists()


def test_the_office_imacs_hub_copy_updates_itself_too(mac):
    # 2026-12-10: the office iMac (the `interviews` account) loads the
    # extension out of a full ~/recruiting-report. The first version skipped
    # every full Hub copy, so nothing would ever have updated it.
    tmp, home, env, calls = mac
    clone = _repo(tmp, full_hub=True)
    s = str(clone / "extension/apex-new-starts" / SCRIPT.name)
    for _ in range(2):      # its OWN agent never counts as a Lucy machine's
        out = subprocess.run(["sh", s], env=env, capture_output=True, text=True)
        assert out.returncode == 0, out.stderr
        assert "updates itself" in out.stdout
    job = plistlib.loads((home / "Library/LaunchAgents" / (LABEL + ".plist")).read_bytes())
    assert Path(job["ProgramArguments"][4]).resolve() == clone.resolve()
    assert "bootstrap" in calls.read_text()


def test_the_lucy_onboarding_copy_pulls_itself_every_5_minutes(mac):
    tmp, home, env, calls = mac
    clone = _repo(tmp, full_hub=False)
    out = subprocess.run(["sh", str(clone / "extension/apex-new-starts" / SCRIPT.name)],
                         env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    plist = home / "Library/LaunchAgents" / (LABEL + ".plist")
    lint = subprocess.run(["plutil", "-lint", str(plist)], capture_output=True, text=True)
    assert lint.returncode == 0, lint.stdout
    job = plistlib.loads(plist.read_bytes())
    assert job["Label"] == LABEL
    assert job["StartInterval"] == 300 and job["RunAtLoad"] is True
    args = job["ProgramArguments"]
    assert "--ff-only" in args[2]
    assert os.path.isabs(args[3]) and args[3].endswith("git")   # no PATH under launchd
    assert Path(args[4]).resolve() == clone.resolve()
    assert "bootstrap" in calls.read_text()

    # And the job's own command really brings a new commit down.
    origin = tmp / "origin"
    (origin / "extension/apex-new-starts/popup.js").write_text("v2")
    _git("commit", "-q", "-am", "v2", cwd=origin)
    ran = subprocess.run(args, env=env, capture_output=True, text=True)
    assert ran.returncode == 0
    assert (clone / "extension/apex-new-starts/popup.js").read_text() == "v2"
    assert Path(args[5]).read_text() == ""      # last run's log: empty = fine


def test_running_it_again_replaces_itself(mac):
    tmp, home, env, calls = mac
    clone = _repo(tmp, full_hub=False)
    s = str(clone / "extension/apex-new-starts" / SCRIPT.name)
    for _ in range(2):
        assert subprocess.run(["sh", s], env=env, capture_output=True).returncode == 0
    log = calls.read_text().splitlines()
    assert [l.split()[0] for l in log] == ["bootout", "bootstrap", "bootout", "bootstrap"]
