# Digonto Sync

Your files on all your computers – kept on **your own home server**, not in someone else's cloud.

One folder, **DigontoSync**, stays the same on this computer and the Digonto home server, and through the server on all
your other computers. At home it syncs over the home network, away over **Digonto VPN**.

- Set up in one step: the app takes the server's certificate and Sync settings, starts the sync engine in the
  background (also after restarts) and connects the folder. Then press **Approve** once in the server's Sync panel.
- Status at a glance: up to date / syncing x % / waiting for the server, files and size, home or VPN connection.
- Latest changes (double-click opens the file), pause / resume, sync now.
- Private mode: no public discovery or relays, no usage reports.

| System | Sync engine |
|---|---|
| DigontoOS / Debian / Ubuntu | the Debian package `syncthing` (installed with the app) |
| Windows 10/11, macOS 13+ | the official Syncthing release, downloaded once and checked with its SHA-256 list |

Computers set up earlier with `curl http://SERVER/sync | bash` use the same folders and settings – the app takes them over.

Part of the [Digonto](https://digonto.dev) programs – free and open source (AGPL-3.0-or-later). Sync engine: [Syncthing](https://syncthing.net) (MPL-2.0).


## What is in this repo
- the desktop app (Linux, Windows, macOS – Intel/AMD and ARM): `digonto_sync.py`, `synckit/`
- the Android app: `android/` (Kotlin; the Syncthing engine is added by the release workflow)
- `hub/` – your own Digonto Sync hub on a Linux, Windows or Mac computer: see [hub/README.md](hub/README.md)

The sync engine is [Syncthing](https://syncthing.net) (MPL-2.0).
