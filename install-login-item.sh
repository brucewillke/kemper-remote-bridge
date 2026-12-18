#!/bin/sh
# Start the bridge automatically at login (macOS).
#
# Builds a small windowless app that runs the bridge and a LaunchAgent that
# starts it at login and restarts it if it exits. The app exists so macOS has
# a named program to attach its "Local Network" permission to: a bare Python
# started in the background is refused with "No route to host" even when
# Python is allowed in System Settings.
#
# usage: ./install-login-item.sh            install and start
#        ./install-login-item.sh uninstall  stop and remove
set -e

LABEL=local.kemper-remote-bridge
HERE=$(cd "$(dirname "$0")" && pwd)
APP="$HOME/Applications/Kemper Remote Bridge.app"
AGENT="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/kemper-remote-bridge.log"
DOMAIN="gui/$(id -u)"

launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true

if [ "$1" = uninstall ]; then
    rm -rf "$APP" "$AGENT"
    echo "removed"
    exit 0
fi

[ -x "$HERE/.venv/bin/python" ] || { echo "create the virtualenv first (see README)"; exit 1; }

mkdir -p "$HOME/Applications" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
rm -rf "$APP"
osacompile -o "$APP" -e "do shell script \"cd '$HERE' && PYTHONUNBUFFERED=1 exec ./.venv/bin/python bridge.py >> '$LOG' 2>&1\""
PLIST="$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string $LABEL" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :LSUIElement bool true" "$PLIST" 2>/dev/null ||
    /usr/libexec/PlistBuddy -c "Set :LSUIElement true" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :NSLocalNetworkUsageDescription string 'Talks to the Kemper Profiler Remote on your network.'" "$PLIST" 2>/dev/null || true
codesign --force --deep -s - "$APP"

cat > "$AGENT" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>$LABEL</string>
    <key>ProgramArguments</key>
    <array>
        <string>$APP/Contents/MacOS/applet</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>ThrottleInterval</key>
    <integer>10</integer>
</dict>
</plist>
EOF

launchctl bootstrap "$DOMAIN" "$AGENT"
echo "installed and started. Log: $LOG"
echo "When macOS asks whether \"Kemper Remote Bridge\" may find devices on your"
echo "local network, click Allow (or switch it on under System Settings >"
echo "Privacy & Security > Local Network). The Remote connects within ~10 s after."
