# PROJECT NOTES – Digonto Sync

## Status
- **2.2.0 (22 Dec 2026)** – public hub: `hub/digonto_sync_hub.py` (engine + own CA + panel :8090 + join on :8091,
  first-run admin account with a setup code), installers for Linux (python + apt syncthing, systemd), macOS (one
  program + official Syncthing, LaunchAgent) and Windows (one program + official Syncthing, task at sign-in,
  firewall). Tested here: setup, join, approval, files both ways; packed program starts. Clients also take the
  certificate from :8091.
- **2.1.0 (22 Dec 2026)** – ONE repo: the Android app moved in from digonto-sync-mobile (`android/`). One Release run builds
  Linux (x64 + ARM .deb), Windows (x64 + ARM .exe), macOS (Apple chip + Intel .dmg) and the Android APK
  (`digonto-sync-android.apk`, Syncthing linux-arm64 bundled as libsyncthing.so, checked by SHA-256).
  Windows on ARM now downloads the ARM engine also when the app runs emulated.
  APK signing: GitHub secrets ANDROID_KEYSTORE_B64 / ANDROID_KEYSTORE_PASSWORD / ANDROID_KEY_ALIAS / ANDROID_KEY_PASSWORD
  if set, else the shared debug key in android/keystore (so updates install over each other).
- **2.0.0 (19 Dec 2026)** – first Digonto Sync release (repo renamed from digonto-logo): join the home server in one
  step, background engine, status, latest changes, pause / resume, sync now, stop on this computer.
- Tested here against a real Syncthing engine and a stand-in home server (join, approve, file synced, pause).
  Not tested on real Windows / macOS yet.

## Next
- Step 2 of claude/digonto-sync-public-plan.md: `hub/` – standalone hub installers (Linux sh, Windows PowerShell, Mac)
  with the web panel on :8090, first-run admin setup; then the default server list (now Razaur's addresses) goes.
- Archive digonto-sync-mobile once the APK from this repo works on the phone.
- DigontoOS Settings → Digonto Cloud: "Open Digonto Sync" instead of "Coming soon".
- Choose more folders (Pictures, Documents) later, if wanted.
