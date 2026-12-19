# CONTEXT – Digonto Sync

> Read this first. It says what this repo is and the rules for working in it.
> Status, version and open work are in [PROJECT_NOTES.md](PROJECT_NOTES.md).

## What it is
**Digonto Sync** – the desktop app for Digonto Sync: keeps the DigontoSync folder the same on this computer and the
Digonto home server (Syncthing hub + "Digonto Sync panel" on https://SERVER:8090, set up by `digonto-server-setup.sh`).
One of the Digonto (দিগন্ত) programs by Razaur (GitHub org **digontodev**). AGPL-3.0-or-later. In the Digonto Store / DigontoOS.

**History:** this repo was `digonto-logo` (Digonto Logo 1.x, now inside Digonto Vector). It was renamed on 19 Dec 2026;
Digonto Sync starts at **2.0.0** so its releases are always newer than the old Logo ones.

## Tech
- Python 3.12 + PySide6. Window: `digonto_sync.py`. Engine part: `synckit/core.py` (standard library only).
- Same setup as the server's `client.sh`: engine home `~/.config/digonto-sync` (Windows `%APPDATA%\Digonto\Sync`,
  macOS `~/Library/Application Support/Digonto/Sync`), API key in `<home>/apikey`, engine page 127.0.0.1:8384,
  folder id `digonto-sync`, server device name `digonto-home`.
- Join: `http://SERVER/digonto-ca.crt` → `https://SERVER:8090/get/client.sh` (checked with that CA) → SERVER_ID, LAN, VPN.
- Background: Linux systemd user units `digonto-sync.service` + `digonto-sync-netwatch.timer` (home LAN ↔ VPN address),
  macOS LaunchAgents `dev.digonto.sync(.netwatch)`, Windows HKCU Run key `DigontoSync`.
- Debian packages the .deb depends on: libxcb-cursor0, syncthing, curl.

## Rules (keep them)
- The icon comes from `digontodev/digonto-brand` (`source/services/digonto-sync.svg`).
- Private mode always: no global discovery, no relays, no NAT traversal, no usage reports, no auto-upgrade.
- Talks only to the user's own server (and, on Windows/macOS, once to GitHub for the engine, checked by SHA-256).
- Never delete the user's files: "Stop syncing" only stops the engine.
