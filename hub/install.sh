#!/bin/bash
# =============================================================================
#  Digonto Sync hub - install on Linux (Debian 12+ / Ubuntu 22.04+, Intel/AMD or ARM)
#     curl -fsSL https://github.com/digontodev/digonto-sync/releases/latest/download/install.sh | sudo bash
#  Remove (your synced files stay):   ... | sudo bash -s remove
#
#  Your own sync server: one folder (DigontoSync) the same on all your devices, only in your own network
#  (home LAN or your VPN). Panel: https://<this computer>:8090 · devices join with this computer's address.
# =============================================================================
set -euo pipefail
REPO="digontodev/digonto-sync"
DIR=/opt/digonto-sync-hub
DATA=/var/lib/digonto-sync-hub
SYNC=/srv/digonto-sync
SVC=digonto-sync-hub
USR=digonto-sync
say(){ printf '\033[1;35m==>\033[0m %s\n' "$*"; }
die(){ printf '\033[31mERROR: %s\033[0m\n' "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "run it with sudo"

if [ "${1:-}" = remove ]; then
  systemctl disable --now "$SVC" 2>/dev/null || true
  rm -f "/etc/systemd/system/$SVC.service"; systemctl daemon-reload
  rm -rf "$DIR"
  say "Removed the hub. Your files are still in $SYNC, its settings in $DATA (delete them yourself if you want)."
  exit 0
fi

command -v apt-get >/dev/null || die "this installer needs Debian or Ubuntu (apt). Other Linux: install syncthing, python3 and python3-cryptography, then run hub/digonto_sync_hub.py"
say "Packages: the sync engine (Syncthing), Python, certificates"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq syncthing python3 python3-cryptography curl ca-certificates >/dev/null

say "Digonto Sync hub (newest release)"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
curl -fsSL "https://github.com/$REPO/releases/latest/download/digonto-sync-hub.tar.gz" -o "$T/hub.tgz"
curl -fsSL "https://github.com/$REPO/releases/latest/download/digonto-sync-hub.tar.gz.sha256" -o "$T/hub.sha"
(cd "$T" && echo "$(cut -d' ' -f1 hub.sha)  hub.tgz" | sha256sum -c --quiet) || die "download damaged (checksum)"
rm -rf "$DIR"; mkdir -p "$DIR"; tar xzf "$T/hub.tgz" -C "$DIR" --strip-components=1

id "$USR" >/dev/null 2>&1 || useradd -r -M -d "$DATA" -s /usr/sbin/nologin "$USR"
mkdir -p "$DATA" "$SYNC"; chown -R "$USR:$USR" "$DATA" "$SYNC"
echo "fs.inotify.max_user_watches=524288" > /etc/sysctl.d/90-digonto-sync.conf; sysctl -q -p /etc/sysctl.d/90-digonto-sync.conf || true
cat > "/etc/systemd/system/$SVC.service" <<UNIT
[Unit]
Description=Digonto Sync hub (panel :8090, devices join on :8091, sync on :22000)
After=network-online.target
Wants=network-online.target
[Service]
User=$USR
Group=$USR
Environment=DIGONTO_HUB_HOME=$DATA HOME=$SYNC
ExecStart=/usr/bin/python3 $DIR/digonto_sync_hub.py
Restart=always
RestartSec=5
UMask=0002
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$DATA $SYNC
PrivateTmp=yes
[Install]
WantedBy=multi-user.target
UNIT
# the synced folder: $SYNC/DigontoSync
python3 - "$DATA" "$SYNC" <<'PY'
import json, os, sys
d, s = sys.argv[1], sys.argv[2]
p = os.path.join(d, "hub.json")
c = json.load(open(p)) if os.path.exists(p) else {}
c.setdefault("folder", os.path.join(s, "DigontoSync")); c.setdefault("camera", os.path.join(s, "PhoneCamera"))
json.dump(c, open(p, "w"), indent=2)
PY
chown "$USR:$USR" "$DATA/hub.json"; chmod 600 "$DATA/hub.json"
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  for pt in 8090/tcp 8091/tcp 22000/tcp 22000/udp 21027/udp; do ufw allow "$pt" >/dev/null; done
fi
systemctl daemon-reload; systemctl enable --now "$SVC" >/dev/null 2>&1; systemctl restart "$SVC"
say "Starting …"
for _ in $(seq 1 40); do [ -s "$DATA/hub.names" ] && break; sleep 1; done
sleep 2
IP=$(head -1 "$DATA/hub.names" 2>/dev/null | grep -v '^127\.' || hostname -I | awk '{print $1}')
CODE=$(cat "$DATA/setup-code.txt" 2>/dev/null || true)
echo
say "Digonto Sync hub is running."
echo "   Panel:        https://$IP:8090   (your browser warns once: the hub uses its own certificate)"
[ -n "$CODE" ] && echo "   Setup code:   $CODE   (make your admin account in the panel)"
echo "   Synced folder: $SYNC/DigontoSync"
echo "   Add devices:  install the Digonto Sync app (Windows, Mac, Linux, Android) and type $IP"
echo "                 Linux/Mac terminal: curl -fsSL http://$IP:8091/sync | bash"
echo "   Then approve each device in the panel."
