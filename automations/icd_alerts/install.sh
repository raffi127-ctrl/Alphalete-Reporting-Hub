#!/bin/bash
# Install the Lucy Ecosystem on this computer. ONE LINE, pasted into Terminal:
#
#   curl -fsSL https://raw.githubusercontent.com/raffi127-ctrl/Alphalete-Reporting-Hub/main/automations/icd_alerts/install.sh | bash -s -- KASH-XXXXX-XXXXX-XXXXX
#
# WHY THIS REPLACED THE ZIP. Two offices were enrolled by zip on 2026-09-12 and
# nearly every round of back-and-forth traced to the FILE, not the software:
#
#   * macOS blocks an unsigned .command, and the right-click bypass is gone on
#     current macOS -- it reads as "nothing happened"
#   * the unzipped folder looked like "a bunch of files" with no obvious
#     installer among them
#   * one office ran ANOTHER office's package, because the instruction carried
#     the wrong name
#   * their download was twenty minutes older than the instructions being
#     given, so the paths did not match
#
# Nothing is downloaded here, so nothing is quarantined; there is no folder to
# find; the office is in the line itself; and the code is always current, so
# instructions cannot go stale. The update command has exactly this shape and
# worked first time, which is what settled it.
#
# THE KEY IS THE IDENTITY. It starts with the office name, so one argument
# carries both who this is and the authority to hand numbers in.
set -u

RAW="https://raw.githubusercontent.com/raffi127-ctrl/Alphalete-Reporting-Hub/main"
BUST="$(date +%s)"
KEY="${1:-}"

if [ -z "$KEY" ]; then
  echo "This command needs your office's code on the end, like:"
  echo "  ... | bash -s -- KASH-XXXXX-XXXXX-XXXXX"
  echo ""
  echo "Ask the reporting team for yours."
  exit 1
fi

# KASH-8ABCD-EFGHJ-KLMNP -> kash, and RYAN-ATT-8ABCD-EFGHJ-KLMNP -> ryan-att.
#
# EVERYTHING EXCEPT THE LAST THREE GROUPS. The office is the prefix and the
# key is always exactly three groups after it -- taking only the FIRST group
# worked until an office ran two campaigns, and then `ryan-att` installed as
# `ryan` and overwrote the campaign that was already there. Caught before
# either of them enrolled (2026-09-15).
OFFICE="$(printf '%s' "$KEY" | rev | cut -d- -f4- | rev | tr '[:upper:]' '[:lower:]')"

echo ""
echo "Setting up Lucy ECOsystem for: $OFFICE"
echo ""

PY=""
for c in python3 /usr/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3,8) else 1)' >/dev/null 2>&1; then
    PY="$c"; break
  fi
done
if [ -z "$PY" ]; then
  echo "This Mac needs Apple's free developer tools first."
  echo "A box will appear now — click Install, wait for it to finish, then"
  echo "paste this same command again."
  xcode-select --install 2>/dev/null
  exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
cd "$WORK" || exit 1

echo "Fetching the program..."
LIST="$(curl -fsSL "$RAW/automations/icd_alerts/agent_files.txt?t=$BUST")" || {
  echo "Could not reach the update server. Nothing was changed."; exit 1; }

# ONE SLOW FILE MUST NOT COST THE WHOLE INSTALL (Dana Iverson, 2026-12-09:
# four of ~180 downloads timed out on her office wifi and the run ended with
# "Nothing was changed"). Each file gets four tries before it counts as missing.
# --max-time: a stalled download gives up in 45s instead of hanging the window.
FETCH_TRIES=4
fetch() {
  mkdir -p "$(dirname "$2")"
  try=1
  while [ "$try" -le "$FETCH_TRIES" ]; do
    curl -fsSL --connect-timeout 15 --max-time 45 "$RAW/$1?t=$BUST" -o "$2" 2>/dev/null && return 0
    try=$((try + 1))
    sleep 2
  done
  echo "  could not fetch $1"
  return 1
}

fail=0
while IFS= read -r f; do
  case "$f" in ''|'#'*) continue ;; esac
  fetch "$f" "$f" || fail=1
done <<< "$LIST"
fetch "automations/icd_alerts/dist/setup.py" "setup.py" || fail=1

fetch "automations/icd_alerts/offices_public.json" "offices.json" || fail=1
[ "$fail" -eq 0 ] || { echo ""; echo "Some files did not download. Nothing was changed — try again on a normal wifi network."; exit 1; }

# install.json is what the old zip carried. Built here from the PUBLIC office
# config plus the key from the command line, so the only secret ever in play
# is the one the reporting team sent to this one office.
"$PY" - "$OFFICE" "$KEY" <<'PYEOF' || exit 1
import json, ssl, sys, urllib.parse, urllib.request
office_key, relay_key = sys.argv[1], sys.argv[2]
pub = json.load(open("offices.json"))
rec = (pub.get("offices") or {}).get(office_key)
roster_rec = rec
# ALWAYS ASK THE RELAY FOR THE SIGN-UP, even for an office already on the
# roster (Megan 2026-11-08: Nico "filled out this form and then the installer
# also asked him the same questions" -- his code was on the roster, so the
# sign-up was never read and every pop-up came back). The roster supplies the
# office; the sign-up supplies the owner's answers.
rec = None
if True:
    # AN OFFICE THAT SIGNED ITSELF UP is not in this file and cannot be: it is
    # written on GitHub and needs a push, while the sign-up form runs on
    # Streamlit's servers where there is no repo. So ask the relay, which is
    # where their sign-up actually landed. Public half only -- no key comes
    # back, and we already hold ours.
    try:
        ctx = ssl.create_default_context()
        try:
            import certifi
            ctx = ssl.create_default_context(cafile=certifi.where())
        except Exception:
            pass
        url = pub["relay_url"] + "?" + urllib.parse.urlencode({"office": office_key})
        def _cert_failure(e):
            # urlopen wraps it: URLError(reason=SSLCertVerificationError) --
            # Nico's iMac 2026-11-07 printed exactly that and skipped this
            # fallback, because only the bare error was caught.
            r = getattr(e, "reason", e)
            return isinstance(e, ssl.SSLError) or isinstance(r, ssl.SSLError) or \
                "CERTIFICATE_VERIFY_FAILED" in str(e)
        try:
            try:
                with urllib.request.urlopen(url, timeout=30, context=ctx) as r:
                    out = json.loads(r.read().decode("utf-8"))
            except Exception as e:
                if not _cert_failure(e):
                    raise
                raise ssl.SSLCertVerificationError(str(e))
        except ssl.SSLCertVerificationError:
            # A python.org Python has NO certificate bundle until "Install
            # Certificates.command" is run (Nigel's Mac Studio, 2026-11-06:
            # two 'office I do not recognise' for a lookup that worked on
            # every other machine). curl trusts the Mac's own keychain, so
            # the same lookup through curl stays verified and just works.
            import subprocess
            out = json.loads(subprocess.run(
                ["curl", "-fsSL", "--max-time", "40", url],
                capture_output=True, text=True, check=True).stdout)
        rec = out.get("office") if out.get("ok") else None
        if not rec and not roster_rec:
            print("\nThe reporting team's sign-up list answered: %s"
                  % str(out.get("error") or out)[:200])
    except Exception as e:
        if not roster_rec:
            print("\nCould not reach the reporting team's sign-up list (%s: %s)."
                  % (type(e).__name__, str(e)[:160]))
        rec = None
if roster_rec:
    # Roster first, the sign-up's answers on top of it.
    rec = dict(roster_rec, **(rec or {}))
if not rec:
    print("\nThat code is for an office I do not recognise (%r)." % office_key)
    print("Check it with the reporting team — nothing has been changed.")
    raise SystemExit(1)
rec = dict(rec)
rec["relay_url"] = pub["relay_url"]
rec["relay_key"] = relay_key
json.dump(rec, open("install.json", "w"), indent=2)
print("This is %s's copy (%s)." % (rec["owner"], office_key))
PYEOF

echo ""
exec "$PY" setup.py
