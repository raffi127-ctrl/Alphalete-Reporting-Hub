"""Put a fresh Google login on a Lucy whose own queue died with the old one.

WHY (2026-12-23). The shared reporting account's access was cut and every Lucy
that signs in to Sheets with it went dark at once: the queue IS a Google Sheet,
so none of them could be handed a new login through it. Only Lucy 1 (a different
Sheets account) still answered, and the laptop was off-site.

    lucy --machine "Lucy 1" google_login pubkey          Lucy 1's public lock
    lucy --machine "Lucy 1" google_login check "Lucy 3"  which logins work there
    lucy --machine "Lucy 1" google_login send "Lucy 3" <locked bundle>
    python -m automations.day_orchestrator.google_login --lock lucy1.pem
                                 (laptop) lock this machine's logins for Lucy 1

Megan approved the wider peer key on 2026-12-23. What keeps it narrow:
  * the bundle is locked to the passing Lucy's own key on the laptop, so what
    sits in the control Sheet (and its version history) is unreadable;
  * a peer can only INSTALL the four files in FILES -- never read one back;
  * a login that still works is never replaced (so Lucy 1 keeps its own Sheets
    account), and a new one that doesn't work is never installed;
  * the old file is kept beside it as <name>.dead-<time>.
Never prints a token.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Dict, Tuple

CONFIG = Path.home() / ".config" / "recruiting-report"
#: The only files this may ever write: Sheets, Contacts, Drive, Gmail drafts.
FILES = ("oauth-token.json", "contacts-token.json", "drive-token.json",
         "gmail-token.json")
#: 2048 bits: its public half (451 characters) has to fit in a queue result,
#: which is clipped around 500 -- 3072 came back cut short (2026-12-23).
RSA = Path.home() / ".ssh" / "google_login_rsa2048.pem"
OPENSSL = "/usr/bin/openssl"
TOKEN_URL = "https://oauth2.googleapis.com/token"
INSTALL_VERB = "google-login"
CHECK_VERB = "google-login-check"
DONE = "GOOGLE-LOGIN-DONE"
FAILED = "GOOGLE-LOGIN-FAILED"


# --- is a login alive ----------------------------------------------------------
def works(tok: Dict) -> bool:
    """Ask Google. True/False only for Google's own yes / 'revoked'; anything
    else (no network, a 500) raises, so a blip never reads as a dead login."""
    import requests
    r = requests.post(TOKEN_URL, timeout=20, data={
        "client_id": tok.get("client_id"), "client_secret": tok.get("client_secret"),
        "refresh_token": tok.get("refresh_token"), "grant_type": "refresh_token"})
    if r.status_code == 200:
        return True
    try:
        err = r.json().get("error")
    except ValueError:
        err = ""
    if err == "invalid_grant":
        return False
    raise RuntimeError("Google answered %s %s" % (r.status_code, err or ""))


def _state(path: Path, alive: Callable[[Dict], bool]) -> str:
    if not path.exists():
        return "missing"
    try:
        tok = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return "dead"
    if not isinstance(tok, dict) or not tok.get("refresh_token"):
        return "dead"
    return "works" if alive(tok) else "dead"


def check(config: Path = CONFIG, alive: Callable[[Dict], bool] = works) -> str:
    out = []
    for name in FILES:
        try:
            out.append("%s: %s" % (name, _state(config / name, alive)))
        except Exception as e:  # noqa: BLE001
            out.append("%s: couldn't ask Google (%s)" % (name, type(e).__name__))
    return "\n".join(out)


def install(bundle: Dict, config: Path = CONFIG,
            alive: Callable[[Dict], bool] = works) -> Tuple[bool, str]:
    """Write each login that is dead or missing here. Never a working one."""
    if not isinstance(bundle, dict) or not bundle:
        return False, "empty bundle"
    if set(bundle) - set(FILES):
        return False, "refused: not a login file this may write"
    ok, out = True, []
    stamp = dt.datetime.now().strftime("%Y%m%d%H%M%S")
    for name in FILES:
        if name not in bundle:
            continue
        path, tok = config / name, bundle[name]
        try:
            if _state(path, alive) == "works":
                out.append("%s: already works, left alone" % name)
                continue
            if not (isinstance(tok, dict) and tok.get("refresh_token") and alive(tok)):
                ok = False
                out.append("%s: the new one doesn't work, not installed" % name)
                continue
            config.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(name + ".new")
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(tok, f)
            if path.exists():
                os.replace(str(path), str(path) + ".dead-" + stamp)
            os.replace(str(tmp), str(path))
            out.append("%s: replaced, works" % name)
        except Exception as e:  # noqa: BLE001
            ok = False
            out.append("%s: failed (%s)" % (name, type(e).__name__))
    return ok, "\n".join(out)


# --- the lock ------------------------------------------------------------------
def _openssl(*args: str, data: bytes = b"") -> bytes:
    r = subprocess.run([OPENSSL] + list(args), input=data, capture_output=True,
                       timeout=60)
    if r.returncode != 0:
        raise RuntimeError("openssl %s failed" % args[0])
    return r.stdout


def _write_private(path: Path, data: bytes) -> None:
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def pubkey(key: Path = RSA) -> str:
    """This box's public lock (its private half is made once, never leaves)."""
    if not key.exists():
        key.parent.mkdir(mode=0o700, exist_ok=True)
        _write_private(key, _openssl("genrsa", "2048"))
    return _openssl("rsa", "-in", str(key), "-pubout").decode("ascii")


def lock(bundle: Dict, public_pem: str) -> str:
    secret = base64.b64encode(os.urandom(32))
    with tempfile.TemporaryDirectory() as d:
        pub, pw = Path(d) / "p.pem", Path(d) / "k"
        pub.write_text(public_pem)
        _write_private(pw, secret)
        k = _openssl("pkeyutl", "-encrypt", "-pubin", "-inkey", str(pub),
                     "-pkeyopt", "rsa_padding_mode:oaep", data=secret)
        body = _openssl("enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-pass",
                        "file:" + str(pw), data=json.dumps(bundle).encode("utf-8"))
    return "%s.%s" % (base64.urlsafe_b64encode(k).decode("ascii"),
                      base64.urlsafe_b64encode(body).decode("ascii"))


def unlock(blob: str, key: Path = RSA) -> Dict:
    k, body = (base64.urlsafe_b64decode(p) for p in blob.strip().split("."))
    secret = _openssl("pkeyutl", "-decrypt", "-inkey", str(key),
                      "-pkeyopt", "rsa_padding_mode:oaep", data=k)
    with tempfile.TemporaryDirectory() as d:
        pw = Path(d) / "k"
        _write_private(pw, secret)
        return json.loads(_openssl("enc", "-d", "-aes-256-cbc", "-pbkdf2", "-pass",
                                   "file:" + str(pw), data=body))


# --- the queue action ------------------------------------------------------------
def action(args: str) -> Tuple[bool, str]:
    from automations.day_orchestrator import peer_rescue as PR
    try:
        words = shlex.split(args or "")
    except ValueError:
        words = []
    usage = 'usage: google_login pubkey | check "Lucy N" | send "Lucy N" <bundle>'
    if words[:1] == ["pubkey"]:
        return True, pubkey()
    if len(words) < 2 or words[0] not in ("check", "send"):
        return False, usage
    target = PR.canon(words[1])
    if not target:
        return False, usage
    here = PR.this_machine() == target
    if words[0] == "check":
        return (True, check()) if here else PR.google_login(target, CHECK_VERB)
    if len(words) != 3:
        return False, usage
    try:
        bundle = unlock(words[2])
    except Exception as e:  # noqa: BLE001
        return False, ("couldn't unlock the bundle (%s) -- lock it for THIS Lucy"
                       % type(e).__name__)
    if here:
        return install(bundle)
    return PR.google_login(target, INSTALL_VERB, json.dumps(bundle))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--install-stdin", action="store_true",
                   help="(run by deploy/peer_rescue_remote.sh)")
    g.add_argument("--check", action="store_true")
    g.add_argument("--lock", metavar="PEM",
                   help="lock this machine's logins for that key")
    a = ap.parse_args(argv)
    if a.check:
        print(check())
        print(DONE)
        return 0
    if a.lock:
        bundle = {n: json.loads((CONFIG / n).read_text(encoding="utf-8"))
                  for n in FILES if (CONFIG / n).exists()}
        print(lock(bundle, Path(a.lock).read_text()))
        return 0
    try:
        ok, msg = install(json.loads(sys.stdin.read(200000)))
    except ValueError:
        ok, msg = False, "that wasn't a login bundle"
    print(msg)
    print(DONE if ok else FAILED)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
