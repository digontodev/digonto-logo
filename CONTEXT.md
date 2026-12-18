# CONTEXT – Digonto Logo

> Read this first. It says what this repo is and the rules for working in it.
> Status, version and open work are in [PROJECT_NOTES.md](PROJECT_NOTES.md).

## What it is
**Digonto Logo** – Make a complete logo and brand: ideas, customizing, SVG/PNG/PDF/EPS/AI, favicon, social images and a brand guide.

One of the Digonto (দিগন্ত) programs by Razaur (GitHub org **digontodev**, site digonto.dev).
Free and open source (AGPL-3.0-or-later), works fully offline: no account, no tracking, no self-update over the internet.
It is a default app of **DigontoOS** (our Debian 13 + GNOME desktop) and also runs on Windows 10/11, macOS 13+ (Intel and M chip) and Ubuntu 24.04+ / Debian 13+.

## Tech
- Python 3.12 + PySide6 (Qt 6). Entry point: `digonto_logo.py`.
- Import check used by the builder: `import PySide6.QtWidgets, PySide6.QtSvg; import logokit.compose, logokit.kit`
- Debian packages the .deb depends on: libxcb-cursor0
- Package name on Linux: `digonto-logo` (desktop id = package name, WM class `digonto-logo`).

## Structure
- `digonto_logo.py` (2054 lines) **(entry point)** – Digonto Logo - a complete logo and brand creator. Type your business, pick an idea, make it yours, export the whole brand kit.
- `digonto_ui.py` (1469 lines) – shared Digonto look (colours, glass, buttons, gear) – same file in every app
- `digonto_frame.py` (2032 lines) – frameless glass window: round macOS-style buttons, move/resize/snap, top-bar menus, `_GlassPopups`
- `logokit/` – package:
  - `__init__.py` (1 lines)
  - `compose.py` (616 lines) – Spec (a plain dict) -> Scene. Layouts: horizontal, stacked, twoline, wordmark, emblem, stamp, symbol.
  - `custom.py` (418 lines) – Your own symbol: an SVG file (its shapes are kept as vectors) or a PNG/JPG picture (traced into a one-color vector shape).
  - `data/`
  - `export.py` (183 lines) – Scene -> SVG, PNG, PDF, EPS, AI (PDF compatible), ICO, ICNS. Everything is vector outlines, no fonts needed.
  - `fetch_fonts.py` (107 lines) – Fetch the open-source fonts of Digonto Logo from the Google Fonts collection (https://github.com/google/fonts).
  - `generate.py` (344 lines) – Symbols that are made for each name, so no one else picks the same one from a list.
  - `icons.py` (136 lines) – Icon library: 16,000+ open-source icons as filled outlines in a 256 x 256 box.
  - `ideas.py` (330 lines) – The idea maker: a short brief (name, what you do, style) -> many different, well-formed logo specs.
  - `kit.py` (415 lines) – Brand kit: every logo file a business needs, favicons, social images and a brand-guide PDF.
  - `library.py` (1632 lines) – Digonto mark library: 200+ original symbols in a 100 x 100 box, grouped by category.
  - `marks.py` (335 lines) – Containers (badge shapes) and original abstract marks, all drawn in a 100 x 100 box.
  - `more.py` (354 lines) – More logo shapes: extra badge containers and 30 extra marks (all original, drawn in a 100 x 100 box).
  - `namefx.py` (169 lines) – Design of the name text: slant, width, bend (text on a curve), outline styles, cut letters, shadows and gradient.
  - `palettes.py` (117 lines) – Hand-picked color palettes. primary / secondary / text (dark) / bg (light), plus mood tags used by the idea maker.
  - `scene.py` (155 lines) – A logo is a scene: a list of vector items (path + fill/stroke). One scene -> SVG / PDF / EPS / PNG / ICO.
  - `textkit.py` (170 lines) – Fonts and text as vector outlines. The bundled open-source fonts are loaded into Qt; text comes out as paths,
- `assets/` – icons (`<slug>-256.png` etc.), `screenshots/` for the Digonto Store (max 4, < 1 MB)
- `packaging/build.py` – PyInstaller + .deb/.dmg/Inno Setup builder (arch-aware); `launcher.py` – start wrapper
- `digonto-app.json` – the app's manifest: name, **version**, entry, shipped files, import check, apt deps, desktop categories/keywords
- `requirements*.txt` – pinned versions with SHA-256 hashes (`pip install --require-hashes`)
- `.github/workflows/release.yml` – builds and publishes; `dco.yml` – checks Signed-off-by

## Run from source
```
python3 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.txt
python digonto_logo.py
```

## Build and release
- `.github/workflows/release.yml` builds on 5 runners: `ubuntu-24.04` (amd64 .deb), `ubuntu-24.04-arm` (arm64 .deb),
  `windows-latest` (Inno Setup .exe), `macos-15-intel` and `macos-15` (.dmg).
- Publish: push a tag `vX.Y.Z`, or **Actions → Release → Run workflow** with *publish* ticked (version is read from `digonto-app.json`).
- Fixed asset names (stable links for digonto.dev): `digonto-logo-windows.exe`, `digonto-logo-macos-mchip.dmg`, `digonto-logo-macos-intel.dmg`,
  `digonto-logo-linux.deb`, `digonto-logo-linux-arm64.deb`.
- To ship a change: raise `version` in `digonto-app.json` (and the version in the code if it has one), commit, release.
  The version must always go **up**.

## How it reaches DigontoOS
`digontodev/digonto-os-update` lists this repo in `apps.list`. Every hour it takes the newest (non-pre-)release's
Linux .debs (amd64 + arm64), signs them into the apt repo, and PCs get them with `sudo apt update && sudo apt upgrade`
(or Settings → Updates). The Digonto Store page is built from `digonto-app.json` + `assets/digonto-logo-256.png` + `assets/screenshots/`.
The .deb must install on plain Debian 13 using Debian packages only.

## Rules (keep them)
- **The icon comes from `digontodev/digonto-brand`.** Change it there, then run `tools/sync-brand.sh` (copies the
  app pack into `assets/`). Every release runs it too when the organisation secret `BRAND_TOKEN` is set.
- **Offline, always.** No sending user data anywhere, no phone-home, no self-updates.
- **Light.** Few dependencies (stdlib + what is in requirements.txt, pinned with hashes); no idle timers or polling;
  animations only when visible. DigontoOS must run well on old PCs and save battery.
- **Look: Digonto Dusk** – night #1D1548 → plum #7B2A74 → rose #D8456A; on/selected/main buttons plum→rose;
  soft white glass hover; close dot rose #E8577E. Glass frame, solid work areas; transparency 94 % by default
  (range 94–100, `glass_opacity` in settings.json). Selectable themes on the OS: Night Sky, Ocean, Sunset.
- Round macOS-style window buttons; 4 px glass rim (2 px on small windows); menus and dialogs in our glass.
- Settings button = white Digonto gear with a round hole; gradient only on the main action button.
- `digonto_ui.py` / `digonto_frame.py` are shared by all apps: change them the same way everywhere
  (master copy: digonto-ssh). Keep the arm64 entry when copying `release.yml`.
- Simple English in the interface. Works on Windows, macOS and Linux.
- Commits signed off (`git commit -s`, DCO check). See CONTRIBUTING.md.
