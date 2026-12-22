#!/bin/bash
# =============================================================================
#  Digonto Sync - client setup for Linux (Debian/Ubuntu) and macOS
#  Run as your normal user (NOT root):
#     curl -fsSL http://<hub-IP>:8091/sync | bash  (or http://<server-IP>/sync on a Digonto home server)
#  Creates ~/DigontoSync and keeps it in sync with your Digonto Sync hub.
#  Only talks to the home hub (home LAN or WireGuard VPN). No cloud, no relays.
#  Re-run any time: it is safe and only fixes/updates the settings.
# =============================================================================
set -euo pipefail
SERVER_ID="__SERVER_ID__"
SERVER_ADDRS="__SERVER_ADDRS__"
SERVER_LAN="__SERVER_LAN__"     # home address of digonto-home
SERVER_VPN="__SERVER_VPN__"     # VPN address of digonto-home
SYNC_DIR="$HOME/DigontoSync"
ST_HOME="$HOME/.config/digonto-sync"
GUI="127.0.0.1:8384"
OS=$(uname -s)

say(){ printf '\033[32m==> %s\033[0m\n' "$*"; }
die(){ printf '\033[31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
[ "$(id -u)" != 0 ] || die "run this as your normal user, not root (it asks for sudo when needed)"
case "$SERVER_ID" in *__*) die "download this script from the Digonto Sync panel";; esac
CA="$ST_HOME/digonto-ca.crt"; mkdir -p "$ST_HOME"
[ -s "$CA" ] || for h in $SERVER_LAN $SERVER_VPN; do
  curl -fsS --max-time 5 "http://$h/digonto-ca.crt" -o "$CA" && break      # Digonto home server (port 80)
  curl -fsS --max-time 5 "http://$h:8091/digonto-ca.crt" -o "$CA" && break # Digonto Sync hub (port 8091)
done
[ -s "$CA" ] || die "could not get the Digonto CA from the server (at home or on the VPN?)"

# ---------------------------------------------------------------- 1. install engine
ST_BIN=$(command -v syncthing || true)
if [ -z "$ST_BIN" ]; then
  say "Installing the sync engine (Syncthing)"
  if [ "$OS" = Linux ]; then
    command -v apt-get >/dev/null || die "no apt-get - install the 'syncthing' package yourself and re-run"
    sudo apt-get update -qq && sudo apt-get install -y syncthing
    ST_BIN=$(command -v syncthing)
  elif [ "$OS" = Darwin ]; then
    if command -v brew >/dev/null; then
      brew install syncthing; ST_BIN=$(command -v syncthing)
    else
      mkdir -p "$HOME/.local/digonto-sync"
      URL=$(curl -fsSL https://api.github.com/repos/syncthing/syncthing/releases/latest \
            | grep -o '"browser_download_url": *"[^"]*macos-universal[^"]*\.zip"' | head -1 | sed 's/.*"\(https[^"]*\)"/\1/')
      [ -n "$URL" ] || die "could not find the macOS download - install Homebrew and re-run"
      curl -fL "$URL" -o /tmp/syncthing.zip
      rm -rf /tmp/st-unzip; mkdir /tmp/st-unzip; unzip -q /tmp/syncthing.zip -d /tmp/st-unzip
      cp /tmp/st-unzip/*/syncthing "$HOME/.local/digonto-sync/syncthing"
      chmod +x "$HOME/.local/digonto-sync/syncthing"
      xattr -d com.apple.quarantine "$HOME/.local/digonto-sync/syncthing" 2>/dev/null || true
      ST_BIN="$HOME/.local/digonto-sync/syncthing"
      rm -rf /tmp/syncthing.zip /tmp/st-unzip
    fi
  else die "unsupported system $OS"; fi
fi
say "Engine: $("$ST_BIN" --version | head -1)"

# ---------------------------------------------------------------- 2. API key + service
mkdir -p "$ST_HOME"
[ -f "$ST_HOME/apikey" ] || { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 32 > "$ST_HOME/apikey" || true; }
chmod 600 "$ST_HOME/apikey"
KEY=$(cat "$ST_HOME/apikey")
[ ${#KEY} -eq 32 ] || die "could not create API key"

if [ "$OS" = Linux ]; then
  systemctl --user disable --now syncthing.service 2>/dev/null || true
  mkdir -p "$HOME/.config/systemd/user"
  cat > "$HOME/.config/systemd/user/digonto-sync.service" <<EOF
[Unit]
Description=Digonto Sync (Syncthing engine)
After=network-online.target
[Service]
Environment=STNOUPGRADE=1
ExecStart=$ST_BIN serve --no-browser --home=$ST_HOME --gui-address=$GUI --gui-apikey=$KEY
Restart=on-failure
RestartSec=5
[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable digonto-sync.service >/dev/null
  systemctl --user restart digonto-sync.service
  if [ "$(cat /proc/sys/fs/inotify/max_user_watches 2>/dev/null || echo 0)" -lt 524288 ]; then
    echo "fs.inotify.max_user_watches=524288" | sudo tee /etc/sysctl.d/90-digonto-sync.conf >/dev/null
    sudo sysctl -q -p /etc/sysctl.d/90-digonto-sync.conf || true
  fi
else
  brew services stop syncthing >/dev/null 2>&1 || true
  PL="$HOME/Library/LaunchAgents/dev.digonto.sync.plist"
  mkdir -p "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
  cat > "$PL" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
 <key>Label</key><string>dev.digonto.sync</string>
 <key>ProgramArguments</key><array>
  <string>$ST_BIN</string><string>serve</string><string>--no-browser</string>
  <string>--home=$ST_HOME</string><string>--gui-address=$GUI</string><string>--gui-apikey=$KEY</string>
 </array>
 <key>EnvironmentVariables</key><dict><key>STNOUPGRADE</key><string>1</string></dict>
 <key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>ProcessType</key><string>Background</string>
 <key>StandardOutPath</key><string>$HOME/Library/Logs/digonto-sync.log</string>
 <key>StandardErrorPath</key><string>$HOME/Library/Logs/digonto-sync.log</string>
</dict></plist>
EOF
  launchctl bootout "gui/$(id -u)/dev.digonto.sync" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PL"
fi

# ---------------------------------------------------------------- 3. configure via API
api(){ curl -fsS -H "X-API-Key: $KEY" -H "Content-Type: application/json" -X "$1" "http://$GUI$2" ${3:+-d "$3"}; }
say "Waiting for the engine to start"
for i in $(seq 1 60); do api GET /rest/system/ping >/dev/null 2>&1 && break; sleep 1; [ "$i" = 60 ] && die "engine did not start"; done
MY_ID=$(curl -fsS -D - -o /dev/null -H "X-API-Key: $KEY" "http://$GUI/rest/system/ping" | tr -d '\r' | awk -F': ' 'tolower($1)=="x-syncthing-id"{print $2}')
NAME=$(hostname -s 2>/dev/null || hostname)

say "Private mode: only the home hub, no public discovery or relays"
api PATCH /rest/config/options '{"globalAnnounceEnabled":false,"relaysEnabled":false,"natEnabled":false,"localAnnounceEnabled":true,"urAccepted":-1,"crashReportingEnabled":false,"autoUpgradeIntervalH":0,"startBrowser":false}' >/dev/null
api DELETE /rest/config/folders/default >/dev/null 2>&1 || true
api PATCH /rest/config/defaults/folder "{\"path\":\"$HOME\",\"fsWatcherEnabled\":true}" >/dev/null
api PUT /rest/config/defaults/ignores '{"lines":["(?d).DS_Store","(?d)._*","(?d)Thumbs.db","(?d)desktop.ini",".Trash-*","(?d).~lock.*#","~$*"]}' >/dev/null 2>&1 || true
api PATCH "/rest/config/devices/$MY_ID" "{\"name\":\"$NAME\"}" >/dev/null 2>&1 || true

AJSON=$(printf '"%s",' $SERVER_ADDRS "dynamic"); AJSON="[${AJSON%,}]"
api POST /rest/config/devices "{\"deviceID\":\"$SERVER_ID\",\"name\":\"digonto-home\",\"addresses\":$AJSON,\"autoAcceptFolders\":true,\"compression\":\"metadata\"}" >/dev/null

mkdir -p "$SYNC_DIR"
if api GET /rest/config/folders/digonto-sync >/dev/null 2>&1; then
  api PATCH /rest/config/folders/digonto-sync "{\"path\":\"$SYNC_DIR\",\"label\":\"DigontoSync\"}" >/dev/null
else
  api POST /rest/config/folders "{\"id\":\"digonto-sync\",\"label\":\"DigontoSync\",\"path\":\"$SYNC_DIR\",\"type\":\"sendreceive\",\"fsWatcherEnabled\":true,\"rescanIntervalS\":3600,\"devices\":[{\"deviceID\":\"$SERVER_ID\"},{\"deviceID\":\"$MY_ID\"}]}" >/dev/null
fi
# old hub (other device ID) from before the move -> remove it from the folder
for old in $(api GET /rest/config/devices 2>/dev/null | python3 -c 'import json,sys
for d in json.load(sys.stdin):
    if d.get("name")=="digonto-home": print(d["deviceID"])' 2>/dev/null); do
  [ "$old" = "$SERVER_ID" ] || api DELETE "/rest/config/devices/$old" >/dev/null 2>&1 || true
done
if [ ! -s "$SYNC_DIR/.stglobalignore" ]; then
  TMPI=$(mktemp)
  for a in $SERVER_ADDRS; do h=${a#tcp://}; h=${h%:22000}
    curl -fsS --max-time 5 --cacert "$CA" "https://$h:8090/get/stglobalignore" -o "$TMPI" 2>/dev/null && [ -s "$TMPI" ] && { cp "$TMPI" "$SYNC_DIR/.stglobalignore"; break; }
  done
  rm -f "$TMPI"
fi
if [ -s "$SYNC_DIR/.stglobalignore" ]; then
  api POST "/rest/db/ignores?folder=digonto-sync" '{"ignore":["#include .stglobalignore"]}' >/dev/null || true
else
  api POST "/rest/db/ignores?folder=digonto-sync" '{"ignore":["(?d).DS_Store","(?d)._*","(?d)Thumbs.db","(?d)desktop.ini",".Trash-*","(?d).~lock.*#","~$*"]}' >/dev/null || true
fi

# ---------------------------------------------------------------- 4. home = LAN, away = VPN
mkdir -p "$ST_HOME"
{ echo "#!/bin/bash"; echo "SID=$SERVER_ID"; echo "LAN=$SERVER_LAN"; echo "VPN=$SERVER_VPN"
  echo "KEY=\$(cat \"$ST_HOME/apikey\")"; echo "GUI=$GUI"; echo "STATE=\"$ST_HOME/netwatch.last\""; echo "CA=\"$CA\""; } > "$ST_HOME/netwatch.sh"
cat >> "$ST_HOME/netwatch.sh" <<'NW_EOF'
api(){ curl -fsS --max-time 10 -H "X-API-Key: $KEY" -H "Content-Type: application/json" -X "$1" "http://$GUI$2" ${3:+-d "$3"}; }
api GET /rest/system/ping >/dev/null 2>&1 || exit 0
if curl -fsS --connect-timeout 2 --max-time 4 --cacert "$CA" "https://$LAN:8090/get/stglobalignore" 2>/dev/null | grep -q "Digonto Sync"; then
  WANT=$LAN; WHERE=home
else
  WANT=$VPN; WHERE=away
fi
if [ "$(cat "$STATE" 2>/dev/null)" != "$WANT" ]; then
  api PATCH "/rest/config/devices/$SID" "{\"addresses\":[\"tcp://$WANT:22000\"]}" >/dev/null && echo "$WANT" > "$STATE"
  echo "$(date '+%F %T') $WHERE -> server address $WANT"
fi
if [ "$WHERE" = home ] && api GET /rest/system/connections 2>/dev/null | tr -d ' \n' | grep -q "\"address\":\"$VPN:"; then
  echo "$(date '+%F %T') at home but connected via VPN -> reconnecting over LAN"
  api PATCH "/rest/config/devices/$SID" '{"paused":true}' >/dev/null; sleep 2
  api PATCH "/rest/config/devices/$SID" '{"paused":false}' >/dev/null
fi
exit 0
NW_EOF
rm -f "$ST_HOME/netwatch.last"   # new hub -> pick the address again
chmod 700 "$ST_HOME/netwatch.sh"
if [ "$OS" = Linux ]; then
  cat > "$HOME/.config/systemd/user/digonto-sync-netwatch.service" <<EOF
[Unit]
Description=Digonto Sync: home LAN or VPN
[Service]
Type=oneshot
ExecStart=/bin/bash $ST_HOME/netwatch.sh
EOF
  cat > "$HOME/.config/systemd/user/digonto-sync-netwatch.timer" <<EOF
[Unit]
Description=Digonto Sync: check home LAN or VPN every minute
[Timer]
OnBootSec=30
OnUnitActiveSec=60
[Install]
WantedBy=timers.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now digonto-sync-netwatch.timer >/dev/null
else
  NPL="$HOME/Library/LaunchAgents/dev.digonto.sync.netwatch.plist"
  cat > "$NPL" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
 <key>Label</key><string>dev.digonto.sync.netwatch</string>
 <key>ProgramArguments</key><array><string>/bin/bash</string><string>$ST_HOME/netwatch.sh</string></array>
 <key>StartInterval</key><integer>60</integer><key>RunAtLoad</key><true/>
 <key>StandardOutPath</key><string>$HOME/Library/Logs/digonto-sync.log</string>
 <key>StandardErrorPath</key><string>$HOME/Library/Logs/digonto-sync.log</string>
</dict></plist>
EOF
  launchctl bootout "gui/$(id -u)/dev.digonto.sync.netwatch" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$NPL"
fi
bash "$ST_HOME/netwatch.sh" || true

cat <<EOF

$(say "Done on this computer")
  This device:  $NAME
  Device ID:    $MY_ID
  Sync folder:  $SYNC_DIR

  NEXT: open the Digonto Sync panel and click "Approve" for "$NAME".
        Syncing starts within about a minute.
  Local engine page (this computer only): http://$GUI
  At home it syncs over $SERVER_LAN, away over the VPN ($SERVER_VPN) - checked every minute.
EOF
