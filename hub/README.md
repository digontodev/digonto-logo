# Digonto Sync hub

Your own sync server. One folder, **DigontoSync**, stays the same on all your computers and phones –
only inside your own network (home LAN) or your VPN. Nothing goes through anyone else's cloud.

## Install the hub (on the computer that stays on at home)
| System | How |
|---|---|
| Linux (Debian 12+, Ubuntu 22.04+; Intel/AMD or ARM) | `curl -fsSL https://github.com/digontodev/digonto-sync/releases/latest/download/install.sh \| sudo bash` |
| macOS 13+ (Apple chip or Intel) | `curl -fsSL https://github.com/digontodev/digonto-sync/releases/latest/download/install-mac.sh \| bash` |
| Windows 10/11 (Intel/AMD or ARM) | download **install.cmd** from the [Releases page](https://github.com/digontodev/digonto-sync/releases/latest) and double-click it |

The installer prints the panel address and a **setup code**. Open the panel (`https://<hub address>:8090`), make
your admin account with the code. Your browser warns once: the hub makes its own certificate.

To remove the hub (your files stay): add `remove` – `... | sudo bash -s remove`, `... | bash -s remove`, `install.cmd remove`.

## Add your devices
1. Install the **Digonto Sync** app (Windows, Mac, Linux, Android – Releases page).
2. Type the hub's address – at home its LAN address (e.g. `192.168.1.10`), away the VPN address.
3. Approve the device in the hub's panel. Syncing starts.

Linux / Mac without the app: `curl -fsSL http://<hub address>:8091/sync | bash`

## What it runs
- the sync engine [Syncthing](https://syncthing.net) (MPL-2.0) in private mode: no public discovery, no relays;
- the panel on **:8090** (HTTPS): approve devices, conflicts, old versions (kept 30 days), recent changes;
- **:8091** (HTTP): the hub's certificate and the Linux/Mac setup script – that is how devices join;
- sync traffic on **:22000**.

On the Digonto home server, Digonto Sync is part of `digonto-server-setup.sh`; this hub is the same thing for
everybody else.
