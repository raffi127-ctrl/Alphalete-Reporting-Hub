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
# ONLY the dedicated Lucy Onboarding copy (~/lucy-onboarding). A full Hub
# copy (~/recruiting-report on a team machine) is left alone: it updates with
# the rest of the Hub, and a pull at the wrong moment there would land in the
# middle of a report run.
#
# Run again any time: it replaces itself.  To stop it:
#   launchctl bootout gui/$(id -u)/com.alphalete.lucy-onboarding-update
#   rm ~/Library/LaunchAgents/com.alphalete.lucy-onboarding-update.plist
set -e

E="$(cd "$(dirname "$0")" && pwd)"
G="$(command -v git)"
R="$("$G" -C "$E" rev-parse --show-toplevel)"

if [ -d "$R/automations" ]; then
  echo "This is a full Hub copy ($R) -- it updates with the Hub. Nothing set up."
  exit 0
fi

L="com.alphalete.lucy-onboarding-update"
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
