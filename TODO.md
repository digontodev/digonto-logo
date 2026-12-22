# To do - Digonto Sync

Updated 22 Dec 2026. Tick items off (`- [x]`) or remove them when done.

- [x] Hub installers: hub/install.sh (Linux), hub/install-mac.sh (macOS), hub/install.ps1 + install.cmd (Windows) - 2.2.0
- [ ] Test the hub installers on a real Mac, Windows PC and a Debian/Ubuntu box
- [x] Clients ask for the hub's LAN or VPN address, then wait for approval in the hub panel (desktop + Android; certificate from :80 or :8091)
- [ ] Remove Razaur's home addresses from the default server list once hubs can be found on the network (mDNS)
- [ ] Android signing: add GitHub secrets ANDROID_KEYSTORE_B64 / ANDROID_KEYSTORE_PASSWORD / ANDROID_KEY_ALIAS / ANDROID_KEY_PASSWORD
- [ ] Test the APK on the Galaxy A21s against the home server
- [ ] iOS app (later)
- [ ] Archive digontodev/digonto-sync-mobile on GitHub (Settings > Archive)
- [ ] Night Sky theme: check every area the app paints itself (not style sheets) and use the theme colours (frame SOLID/FIELD/LINE, theme_colour())
- [ ] Test on a real Mac (Apple chip + Intel) and Windows (x64 + ARM) after each release; DigontoOS for the theme switch
