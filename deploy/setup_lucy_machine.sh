#!/bin/bash
#
# One-shot setup for a NEW Lucy machine (Mac mini runner).
# Does everything a fresh box needs in one run:
#   • system prep: Chicago timezone, never sleep, SSH + Screen Sharing on
#   • the team installer (Homebrew, GitHub sign-in, repo → ~/recruiting-report,
#     Python env, wolf Dock icon)
#   • machine identity (.machine-profile) + the mini_control poller agent
#
# Usage (from Slack, on the new machine's Terminal — quote-free on purpose so
# Slack's smart-quotes can't corrupt it):
#   curl -fsSL https://raw.githubusercontent.com/raffi127-ctrl/Alphalete-Reporting-Hub/main/deploy/setup_lucy_machine.sh -o /tmp/setup_lucy.sh && bash /tmp/setup_lucy.sh Lucy 4
#
# The machine name is everything after the script name ("Lucy 4" above).
# Asks for the Mac password once (sudo) and a GitHub browser sign-in.
#
# Auto-login is deliberately NOT scripted: doing it non-interactively means
# writing the user's password to disk (/etc/kcpassword). It stays a one-click
# manual step, listed at the end.
#
# macOS sometimes refuses systemsetup changes unless Terminal has Full Disk
# Access — every system tweak below is attempted, verified, and anything that
# didn't stick is printed as a manual checklist at the end instead of failing
# the whole run.

set -u

# NO DEFAULT. This used to fall back to "Lucy 3", so a paste that lost its
# arguments (Slack line-wrapping is the usual way) would silently provision a
# brand-new box under an EXISTING machine's name — two runners answering to one
# identity, one .machine-profile marker each, and every per-machine gate
# believing whichever wrote last. Refuse instead (Megan 2026-09-17).
NAME="${*:-}"
if [ -z "$NAME" ]; then
    echo "Usage: bash setup_lucy.sh Lucy 4     (the machine name is required)"
    exit 1
fi
MANUAL=()

bold() { printf "\n\033[1m%s\033[0m\n" "$1"; }

bold "Setting up '$NAME' — you'll be asked for this Mac's password once."
sudo -v || { echo "Need the Mac password to continue."; exit 1; }

# ----- Timezone + clock FIRST: launchd caches the TZ, and a skewed clock is
# a classic cause of "not currently available from the Software Update server"
bold "[1/7] Timezone → America/Chicago + network time"
sudo systemsetup -settimezone America/Chicago >/dev/null 2>&1 || true
if [ "$(sudo systemsetup -gettimezone 2>/dev/null)" != "Time Zone: America/Chicago" ]; then
    MANUAL+=("System Settings → General → Date & Time → set time zone to Chicago")
fi
sudo systemsetup -setusingnetworktime on >/dev/null 2>&1 || true
sudo sntp -sS time.apple.com >/dev/null 2>&1 || true

# ----- Apple Command Line Tools. The GUI popup route (xcode-select --install)
# flaked on Lucy 3's first setup ("not currently available from the Software
# Update server"), so fetch through softwareupdate directly: the on-demand
# marker file makes the CLT package appear in the catalog listing.
if ! xcode-select -p >/dev/null 2>&1; then
    bold "[2/7] Installing Apple's Command Line Tools (5-15 min — grab a coffee)"
    sudo touch /tmp/.com.apple.dt.CommandLineTools.installondemand.in-progress
    CLT_LABEL="$(softwareupdate -l 2>/dev/null \
        | awk -F'Label: ' '/Label: Command Line Tools/{print $2}' | tail -1)"
    if [ -n "$CLT_LABEL" ]; then
        echo "Found: $CLT_LABEL"
        sudo softwareupdate -i "$CLT_LABEL" --verbose || true
    fi
    sudo rm -f /tmp/.com.apple.dt.CommandLineTools.installondemand.in-progress
    # A finished install sometimes still needs the pointer set
    if ! xcode-select -p >/dev/null 2>&1 \
            && [ -d /Library/Developer/CommandLineTools ]; then
        sudo xcode-select --switch /Library/Developer/CommandLineTools || true
    fi
    if ! xcode-select -p >/dev/null 2>&1; then
        bold "❌ Apple's servers would not hand over the Command Line Tools."
        echo "Two things to try, then re-run this same setup command:"
        echo "  1. System Settings → General → Software Update — install any"
        echo "     pending macOS update, reboot, re-run this."
        echo "  2. If that changes nothing: developer.apple.com/download/all"
        echo "     (free Apple ID sign-in) → download 'Command Line Tools for"
        echo "     Xcode' for this macOS version → install the .dmg → re-run."
        read -p "Press Enter to close."
        exit 1
    fi
else
    bold "[2/7] Apple's Command Line Tools already installed ✓"
fi

# ----- Never sleep (pmset works everywhere sudo does). disablesleep 1 is
# the hard switch — timers alone left Lucy 3 with 'sleep NOT prevented'
# on the diag (2026-08-21).
bold "[3/7] Disabling sleep"
if ! sudo pmset -a sleep 0 displaysleep 0 disksleep 0 womp 1 disablesleep 1; then
    MANUAL+=("System Settings → Energy → turn off 'Put hard disks to sleep' / set sleep to Never")
fi

# ----- Come back by itself after a power cut. A runner nobody is sitting at
# is only useful if a blip doesn't end its week.
bold "[3b] Restart automatically after a power failure"
sudo pmset -a autorestart 1 >/dev/null 2>&1 \
    || MANUAL+=("System Settings → Energy → 'Start up automatically after a power failure'")

# ----- EXACTLY like the running Lucys (Megan 2026-12-16: "set up EXACTLY like
# the others"). Everything below was read off Lucy 3 and Lucy 4 over SSH that
# day and was set nowhere in this script, so a new box only matched them where
# macOS defaults happened to agree.
#
# The rest of their power settings. Its own line: a key this Mac doesn't know
# must not undo the sleep line above.
bold "[3c] The rest of the power settings, as on Lucy 3 and 4"
sudo pmset -a standby 0 powernap 1 tcpkeepalive 1 networkoversleep 0 ttyskeepawake 1 \
    >/dev/null 2>&1 \
    || MANUAL+=("couldn't set standby/powernap/tcpkeepalive — compare 'pmset -g' with Lucy 3")

# No screen saver (both: idleTime 0). Display sleep is off above, but the screen
# saver is a separate per-USER switch — no sudo — and the screen lock follows it.
bold "[3d] Screen saver off"
defaults -currentHost write com.apple.screensaver idleTime -int 0 \
    || MANUAL+=("System Settings → Lock Screen → 'Start Screen Saver when inactive' → Never")

# Software updates the way both have them.
bold "[3e] Automatic updates, as on Lucy 3 and 4"
_UPD_OK=1
for _k in AutomaticDownload AutomaticallyInstallMacOSUpdates ConfigDataInstall CriticalUpdateInstall; do
    sudo defaults write /Library/Preferences/com.apple.SoftwareUpdate "$_k" -bool true \
        >/dev/null 2>&1 || _UPD_OK=0
done
[ "$_UPD_OK" = 1 ] \
    || MANUAL+=("System Settings → General → Software Update → Automatic Updates: turn all of them on")

# ----- Passwordless sudo for pmset/shutdown/reboot, so sleep and reboots can be
# driven through the queue later. Lucy 2 and Lucy 3 both refuse SSH, so a box
# with no NOPASSWD entry has NO remote path to these at all — and adding one
# afterwards needs a person back at the machine, which is the thing this script
# exists to avoid.
#
# VALIDATED BEFORE INSTALL. A malformed file in /etc/sudoers.d breaks sudo for
# every command on the machine, so it is written to a temp file, checked with
# `visudo -c`, and only then moved into place.
bold "[4b] Passwordless sudo for pmset / shutdown / reboot"
_SUDO_TMP="$(mktemp)"
printf '%s ALL=(ALL) NOPASSWD: /usr/bin/pmset, /sbin/shutdown, /sbin/reboot\n' \
    "$(whoami)" > "$_SUDO_TMP"
if sudo visudo -cf "$_SUDO_TMP" >/dev/null 2>&1; then
    sudo install -m 440 -o root -g wheel "$_SUDO_TMP" /etc/sudoers.d/lucy-nopasswd \
        || MANUAL+=("couldn't install /etc/sudoers.d/lucy-nopasswd — remote sleep/reboot won't work")
else
    MANUAL+=("sudoers snippet failed validation — NOT installed (this is the safe outcome)")
fi
rm -f "$_SUDO_TMP"

# ----- SSH (Remote Login)
bold "[4/7] Turning on SSH (Remote Login)"
sudo systemsetup -setremotelogin on >/dev/null 2>&1 || true
if ! sudo systemsetup -getremotelogin 2>/dev/null | grep -q "On"; then
    MANUAL+=("System Settings → General → Sharing → turn ON Remote Login")
fi

# ----- Screen Sharing
bold "[5/7] Turning on Screen Sharing"
sudo launchctl load -w /System/Library/LaunchDaemons/com.apple.screensharing.plist 2>/dev/null || true
if ! sudo launchctl list 2>/dev/null | grep -q screensharing; then
    MANUAL+=("System Settings → General → Sharing → turn ON Screen Sharing")
fi

# ----- Team installer (idempotent: safe if partly installed already)
bold "[6/8] Running the team installer (GitHub sign-in opens in the browser)"
curl -fsSL -o /tmp/Install-Recruiting-Report.command \
    https://github.com/raffi127-ctrl/Alphalete-Reporting-Hub/releases/download/v0.1.0/Install-Recruiting-Report.command
bash /tmp/Install-Recruiting-Report.command || {
    echo "Installer did not finish — fix what it printed, then re-run this same command."
    exit 1
}

# ----- Google Sheets sign-in (one-time; without it the Hub shows a red
# token error and the run feed is blind — Lucy 3's first launch, 2026-08-21)
if [ -f "$HOME/.config/recruiting-report/oauth-token.json" ]; then
    bold "[7/8] Google Sheets already authorized ✓"
else
    bold "[7/8] Google Sheets sign-in — a browser will open"
    echo "Sign in with the alphaletereporting@gmail.com Google account and click Allow."
    (cd "$HOME/recruiting-report" \
        && ./.venv/bin/python -m automations.recruiting_report.sheets_auth) || \
        MANUAL+=("Google sign-in didn't finish — run: cd ~/recruiting-report && ./.venv/bin/python -m automations.recruiting_report.sheets_auth")
fi

# ----- Identity + always-on agents
#
# WHY THE HOLDER IS INSTALLED HERE (Megan 2026-08-23). This step used to install
# ONLY mini-control, and the closing note waved at site sign-ins as something
# that "happens later". Lucy 3 was provisioned that way on 8/21, passed every
# check, took the Country Trackers on 8/22 — and on its debut morning ran NOTHING.
# Its day-orchestrator fired dead on time (morning_diag DRIFT=+0m) and then held
# all 5 of its reports for 4+ hours, once per pass:
#     still trying — no ownerville session yet
#     (.ownerville_storage_state.json missing) — seed the holder on the mini
# readiness.session_status() is a MACHINE-GLOBAL gate: the holder-exported
# session file must exist AND be under 20 minutes old, or EVERY report on the
# box is refused, whether or not it touches ownerville. No holder = a machine
# that looks perfectly healthy and silently does nothing. So the holder goes in
# with the poller, and the seed is a loud required step below, not a footnote.
bold "[8/8] Naming this machine '$NAME' + installing the always-on agents"
echo "$NAME" > "$HOME/recruiting-report/.machine-profile"
cd "$HOME/recruiting-report"
# mini-control        remote-control poller (how Megan's Claude reaches this box)
# mini-control-read    its READ LANE — same queue, but only the read-only actions
#                     (logtail, git_status, …), so a diagnostic never waits out a
#                     22-minute report. Without it the box still works; it just
#                     goes quiet whenever a long rerun is in front (2026-08-27).
# mini-control-text    its TEXT LANE — only the iMessage sends + the local text
#                     outbox, so a text never waits out a report (2026-10-26).
#                     Without it main sends the texts, just later.
# session-holder      keeps ownerville warm + exports the session file the
#                     readiness gate reads — WITHOUT THIS, NO REPORT EVER RUNS
# keep-awake          caffeinate -s, so launchd's 4am job isn't deferred
# orchestrator-schedule-guard  nightly 02:45 re-bootstrap so launchd can't hold
#                     a stale schedule after a git pull
# wifi-selfheal       every 2 min an internet check; after ~6 min offline it
#                     turns Wi-Fi off and on. On every Lucy since 2026-10-20 but
#                     installed by hand until Lucy 5 & 6 (2026-12-16). Leaves a
#                     wired box alone, no root.
# day-orchestrator is deliberately NOT installed here — putting a machine on the
# 4am clock is a separate "this box is live now" decision:
#     lucy rerun install_orchestrator_agent --machine "<name>"
for agent in mini-control mini-control-read mini-control-text session-holder keep-awake orchestrator-schedule-guard wifi-selfheal; do
    if ./.venv/bin/python automations/day_orchestrator/install_agent.py "$agent"; then
        echo "  $agent ✓"
    else
        MANUAL+=("$agent install failed — from ~/recruiting-report run: ./.venv/bin/python automations/day_orchestrator/install_agent.py $agent")
    fi
done

bold "══════════════════════════════════════"
bold "✅ '$NAME' base setup done."
echo ""
bold "⚠️  DON'T LEAVE YET — CONFIRM THE HOLDER ACTUALLY EXPORTED A SESSION"
echo "Installing the holder just started an ownerville login on this screen."
echo ""
echo "NOBODY HAS TO CLEAR A 'VERIFY YOU'RE HUMAN' BOX. That was true once and"
echo "has been false since 2026-09-02 — the login is typed by the code, and"
echo "Cloudflare clears itself as long as the 20-30s pre-submit pause is left"
echo "alone. See resources/lucy-login-standard.md, which is authoritative."
echo ""
echo "What you ARE checking is that a session file got written, because"
echo "readiness.session_status() is a MACHINE-GLOBAL gate: no export under 20"
echo "minutes old means this box refuses EVERY scheduled report it is ever"
echo "given — including reports that never touch ownerville — with no visible"
echo "error beyond one line per pass in the orchestrator log. That is exactly"
echo "how Lucy 3 ran nothing for four hours on its first morning (2026-08-23)."
echo ""
echo "Wait ~2 minutes, then from Megan's laptop:"
echo "    lucy diag --machine \"$NAME\"          # 'OV session: MISSING' must be gone"
echo "    lucy diag --machine \"$NAME\"          # again 6 min later — the AGE must"
echo "                                        # CYCLE, not just be present. A"
echo "                                        # one-shot export reads the same"
echo "                                        # at minute 0 and dies at minute 20."
echo "If it never appears:  lucy restart_holder --machine \"$NAME\""
echo "If that says 'could not find service' or 'Bootstrap failed: 5', the agent"
echo "is DISABLED, not missing — neither message says so, and it survives"
echo "reboots:  launchctl enable gui/\$(id -u)/com.alphalete.session-holder"
echo ""
echo "Other manual steps (one minute):"
echo "  • System Settings → Users & Groups → turn ON automatic login (not"
echo "    scripted on purpose — doing it in code would store your password)."
echo "  • System Settings → Privacy & Security → FileVault OFF, or a reboot"
echo "    never reaches the login the agents need."
for m in "${MANUAL[@]+"${MANUAL[@]}"}"; do
    echo "  • $m"
done
echo ""
echo "Then tell Megan's Claude 'done' — it verifies the rest remotely and will"
echo "confirm the seed took (\`lucy diag\` must stop saying 'OV session: MISSING',"
echo "and \`lucy rerun probe_readiness\` must report sources READY)."
echo "(AppStream/Tableau sign-ins are still guided separately, with a person here.)"
read -p "Press Enter to close."
