#!/bin/bash
# =============================================================================
#  Digonto Sync hub - install on macOS 13+ (Apple chip or Intel). Run in Terminal as your normal user:
#     curl -fsSL https://github.com/digontodev/digonto-sync/releases/latest/download/install-mac.sh | bash
#  Remove (your synced files stay):   ... | bash -s remove
#  The hub starts when you log in and keeps running in the background. Keep the Mac awake (System Settings >
#  Energy: "Prevent automatic sleeping") if other devices should sync with it all the time.
# =============================================================================
set -euo pipefail
REPO="digontodev/digonto-sync"
APP="$HOME/Library/Application Support/Digonto Sync Hub/app"
DATA="$HOME/Library/Application Support/Digonto Sync Hub"
AGENT="$HOME/Library/LaunchAgents/dev.digonto.sync-hub.plist"
say(){ printf '\033[1;35m==>\033[0m %s\n' "$*"; }
die(){ printf '\033[31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
[ "$(uname -s)" = Darwin ] || die "this is the macOS installer (Linux: install.sh, Windows: install.cmd)"
[ "$(id -u)" != 0 ] || die "run it as your normal user, without sudo"

if [ "${1:-}" = remove ]; then
  launchctl unload "$AGENT" 2>/dev/null || true
  rm -f "$AGENT"; rm -rf "$APP"
  say "Removed the hub. Your files are still in ~/DigontoSync, its settings in $DATA."
  exit 0
fi

case "$(uname -m)" in arm64) A=arm64;; x86_64) A=x86_64;; *) die "unknown Mac type $(uname -m)";; esac
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
say "Digonto Sync hub for $A Macs (newest release)"
curl -fsSL "https://github.com/$REPO/releases/latest/download/digonto-sync-hub-macos-$A.zip" -o "$T/hub.zip"
curl -fsSL "https://github.com/$REPO/releases/latest/download/digonto-sync-hub-macos-$A.zip.sha256" -o "$T/hub.sha"
[ "$(shasum -a 256 "$T/hub.zip" | cut -d' ' -f1)" = "$(cut -d' ' -f1 "$T/hub.sha")" ] || die "download damaged (checksum)"

say "The sync engine (Syncthing, official release, checked)"
V=$(curl -fsSL "https://api.github.com/repos/syncthing/syncthing/releases/latest" | sed -n 's/.*"tag_name": *"v\([0-9.]*\)".*/\1/p' | head -1)
[ -n "$V" ] || die "could not find the newest Syncthing version (internet?)"
Z="syncthing-macos-universal-v$V.zip"
curl -fsSL "https://github.com/syncthing/syncthing/releases/download/v$V/$Z" -o "$T/st.zip"
curl -fsSL "https://github.com/syncthing/syncthing/releases/download/v$V/sha256sum.txt.asc" -o "$T/sums"
[ "$(shasum -a 256 "$T/st.zip" | cut -d' ' -f1)" = "$(grep " $Z\$" "$T/sums" | cut -d' ' -f1)" ] || die "Syncthing download damaged (checksum)"

launchctl unload "$AGENT" 2>/dev/null || true
rm -rf "$APP"; mkdir -p "$APP/engine" "$DATA"
(cd "$T" && unzip -q hub.zip && unzip -q st.zip)
cp -R "$T/digonto-sync-hub/." "$APP/"
cp "$T/syncthing-macos-universal-v$V/syncthing" "$APP/engine/syncthing"
chmod +x "$APP/engine/syncthing" "$APP/digonto-sync-hub"
xattr -dr com.apple.quarantine "$APP" 2>/dev/null || true

mkdir -p "$(dirname "$AGENT")"
cat > "$AGENT" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>dev.digonto.sync-hub</string>
  <key>ProgramArguments</key><array><string>$APP/digonto-sync-hub</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ProcessType</key><string>Background</string>
  <key>StandardOutPath</key><string>$DATA/hub-console.log</string>
  <key>StandardErrorPath</key><string>$DATA/hub-console.log</string>
</dict></plist>
PL
launchctl load "$AGENT"
say "Starting …"
for _ in $(seq 1 60); do [ -s "$DATA/hub.names" ] && break; sleep 1; done
sleep 2
IP=$(grep -v '^127\.' "$DATA/hub.names" 2>/dev/null | head -1 || true)
[ -n "$IP" ] || IP=$(ipconfig getifaddr en0 2>/dev/null || echo "<this Mac's address>")
CODE=$(cat "$DATA/setup-code.txt" 2>/dev/null || true)
echo
say "Digonto Sync hub is running."
echo "   Panel:        https://$IP:8090   (your browser warns once: the hub uses its own certificate)"
[ -n "$CODE" ] && echo "   Setup code:   $CODE   (make your admin account in the panel)"
echo "   Synced folder: ~/DigontoSync"
echo "   Add devices:  install the Digonto Sync app (Windows, Mac, Linux, Android) and type $IP"
echo "   If macOS asks whether digonto-sync-hub / syncthing may accept incoming connections: Allow."
