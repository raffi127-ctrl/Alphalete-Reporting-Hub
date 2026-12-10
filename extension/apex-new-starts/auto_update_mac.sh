#!/bin/sh
# Keeps this computer's Lucy Onboarding folder current BY ITSELF.
#
# Megan, 2026-12-10: "we need to make it where any updates automatically go
# on without the user having to update". Run once (the install command does);
# after that a quiet `git pull` every 5 minutes brings every fix down, and the
# extension reloads itself onto it (the end of background.js). Nobody clicks
# anything.
#
# Opens nothing: a LaunchAgent running git in the background. macOS may say
# "Background item added" once -- that is this.
#
# WHICH COPY. The dedicated Lucy Onboarding copy (~/lucy-onboarding), and a
# full Hub copy (~/recruiting-report) on a computer people just USE -- the
# office iMac, 2026-12-10, where the first version of this skipped the Hub
# copy and nothing would ever have updated it. A computer that runs Lucy's
# scheduled reports (any com.alphalete.* LaunchAgent) is left alone: it has
# its own updates, and a pull at the wrong moment there would land in the
# middle of a report run.
#
# `pull --ff-only` never overwrites anyone's work: a copy with its own
# commits, or local edits in the way, simply isn't pulled (the log says so).
#
# Run again any time: it replaces itself.  To stop it:
#   launchctl bootout gui/$(id -u)/com.alphalete.lucy-onboarding-update
#   rm ~/Library/LaunchAgents/com.alphalete.lucy-onboarding-update.plist
set -e

E="$(cd "$(dirname "$0")" && pwd)"
G="$(command -v git)"
R="$("$G" -C "$E" rev-parse --show-toplevel)"

L="com.alphalete.lucy-onboarding-update"

if [ -d "$R/automations" ]; then
  for f in "$HOME"/Library/LaunchAgents/com.alphalete.*.plist; do
    [ -e "$f" ] || continue
    [ "$(basename "$f")" = "$L.plist" ] && continue
    echo "This computer runs Lucy's scheduled reports ($(basename "$f" .plist)) -- its Hub copy updates with them. Nothing set up."
    exit 0
  done
fi

P="$HOME/Library/LaunchAgents/$L.plist"
LOG="$HOME/Library/Logs/lucy-onboarding-update.log"
mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"

# The git this was run with, by full path: launchd has no PATH, and on a Mac
# without Apple's developer tools /usr/bin/git would pop an install box every
# 5 minutes instead of pulling. The log keeps the LAST run only (empty = fine),
# so it can never grow.
cat > "$P" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$L</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/sh</string>
    <string>-c</string>
    <string>"\$0" -C "\$1" pull --ff-only -q &gt; "\$2" 2&gt;&amp;1</string>
    <string>$G</string>
    <string>$R</string>
    <string>$LOG</string>
  </array>
  <key>StartInterval</key><integer>300</integer>
  <key>RunAtLoad</key><true/>
  <key>ProcessType</key><string>Background</string>
</dict>
</plist>
EOF

launchctl bootout "gui/$(id -u)/$L" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$P"
echo "Lucy Onboarding now updates itself on this computer (every 5 minutes)."
