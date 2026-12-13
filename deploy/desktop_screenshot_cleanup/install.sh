#!/bin/bash
# Nightly 8pm Desktop screenshot cleanup for Carlos's laptop and the Mac mini only
# (Carlos 2026-12-13). Never install it on a Lucy.
#
# Moves every macOS screenshot on ~/Desktop ("Screenshot ...", "Screen Shot ...")
# into the Trash, so anything can still be put back for 30 days. Runs as a
# background launchd agent at low priority: no window, no sound, no focus change.
#
#   install:    bash install.sh
#   run now:    launchctl kickstart gui/$(id -u)/com.carlos.desktop-screenshot-cleanup
#   log:        ~/Library/Logs/desktop-screenshot-cleanup.log
#   uninstall:  bash install.sh --uninstall
set -euo pipefail

LABEL=com.carlos.desktop-screenshot-cleanup
BIN="$HOME/.local/bin/desktop-screenshot-cleanup.sh"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/desktop-screenshot-cleanup.log"

launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
if [ "${1:-}" = "--uninstall" ]; then
  rm -f "$PLIST" "$BIN"
  rm -rf "$HOME/Applications/Desktop Screenshot Cleanup.app"
  echo "uninstalled $LABEL"
  exit 0
fi

mkdir -p "$(dirname "$BIN")" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"

cat > "$BIN" <<'SCRIPT'
#!/bin/bash
shopt -s nullglob nocaseglob
trash="$HOME/.Trash"
moved=0
for f in "$HOME"/Desktop/Screenshot* "$HOME"/Desktop/"Screen Shot"*; do
  [ -f "$f" ] || continue
  name=$(basename "$f")
  dest="$trash/$name"
  [ -e "$dest" ] && dest="$trash/${name%.*} $(date +%s%N).${name##*.}"
  mv "$f" "$dest" && moved=$((moved + 1))
done
echo "$(date '+%Y-%m-%d %H:%M:%S') moved $moved screenshot(s) to Trash"
SCRIPT
chmod +x "$BIN"

# macOS blocks background jobs from reading ~/Desktop. A small hidden app
# (no Dock icon, no window) can be granted Desktop access once ("Allow").
APP="$HOME/Applications/Desktop Screenshot Cleanup.app"
rm -rf "$APP"
mkdir -p "$HOME/Applications"
osacompile -o "$APP" -e "do shell script quoted form of \"$BIN\" & \" >> \" & quoted form of \"$LOG\" & \" 2>&1\""
/usr/libexec/PlistBuddy -c "Add :LSUIElement bool true" "$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier $LABEL" "$APP/Contents/Info.plist" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string $LABEL" "$APP/Contents/Info.plist"
codesign --force --deep -s - "$APP" >/dev/null 2>&1 || true

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>/usr/bin/open</string><string>-g</string><string>-j</string><string>$APP</string></array>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>20</integer><key>Minute</key><integer>0</integer></dict>
  <key>ProcessType</key><string>Background</string>
  <key>LowPriorityIO</key><true/>
  <key>Nice</key><integer>10</integer>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
PLIST

launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed $LABEL: every night at 8:00pm, log at $LOG"
echo "first run: launchctl kickstart gui/$(id -u)/$LABEL  -> click Allow on the Desktop-access prompt once"
