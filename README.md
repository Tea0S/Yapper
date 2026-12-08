# Yapper
## What is it?
Windows-first desktop dictation: **Whisper** (via [faster-whisper](https://github.com/SYSTRAN/faster-whisper)) in a local Python sidecar, optional **self-hosted** [Yapper Node](yapper-node/main.py) on your LAN/VPN, plus dictionary/corrections and YAML **tone** presets applied in the Rust app.

[![Image](https://cdn.discordapp.com/attachments/742092148526153822/1489848243796971570/yapper_hRLig2QTeT.png?ex=69d1e8cd&is=69d0974d&hm=0a8bce6bac1a9661db4b2bf11748e16656a01845d640d64144ceff0c62af5918&animated=true)](https://cdn.discordapp.com/attachments/742092148526153822/1489848243796971570/yapper_hRLig2QTeT.png?ex=69d1e8cd&is=69d0974d&hm=0a8bce6bac1a9661db4b2bf11748e16656a01845d640d64144ceff0c62af5918&animated=true)

## Why?
Initial release of a new project called **Yapper**. This is local, ai driven dictation powered off Whisper, or Nvidia's Parakeet. While Whisper should run on CPU if you have an Nvidia GPU, your experience will be infinitely better with one!

It supports key bind dictation right into your text box or google doc, audio file transcription of recorded files, custom dictionaries and phrases all in a simple packaged interface. 

**Why?** Well simply, I rely on dictation every single day as someone with awful hands. I usually rely on my iPhone for this because for years, Apple's dictation was simply the best. But that always stopped me from being able to use it on my PC, where the only accurate options cost 100's of dollars and inaccessible. In the age of AI, you would think this would be more accessible with so many open source models, but the software that has cropped up around this space is either a paid subscription or lacks features that the older software has like dictionaries. 

I wanted to change that, at least for myself. And If I'm going to build it, I might as well release it. This is an inital version that I have been using for a few days — if you also need dictation at your PC please give it a whirl and let me know what you think!

Support the development of Yapper.

[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/M4M21WSC82)

## Still in Progress
- Remote server transcription still needs to be tested

## Prerequisites

- [Rust](https://rustup.rs/) and [Node.js](https://nodejs.org/) (for Tauri 2 + SvelteKit)
- **Windows:** [Microsoft C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) (Desktop development with C++ / MSVC) — required to compile the Tauri/Rust backend.
- For **local dev without a bundled runtime:** Python 3.10+ on `PATH` / `py` launcher, with:

```bash
# Windows / Linux, or macOS if you only need the CPU (CTranslate2) path:
pip install -r sidecar/requirements.txt

# macOS Apple Silicon — includes mlx-whisper for the default Metal Whisper path:
pip install -r sidecar/requirements-macos.txt
```

Release installers that include **no separate Python install** use `src-tauri/resources/python-runtime/` (gitignored): on Windows run `npm run pack:release`; on macOS (Apple Silicon) run `npm run bundle:python:mac` then `npm run tauri build` (see **macOS app (packaged)** below).

### Parakeet and Cohere (optional)

The **Parakeet** and **Cohere Transcribe** engines use [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) INT8 ONNX models via `sidecar/requirements.txt` (`sherpa-onnx>=2.0.3`). They run on **CPU or GPU** (CUDA via ONNX Runtime when available). Models download automatically on first use from the [sherpa-onnx asr-models release](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models).

- **Parakeet** — fast local dictation (v3 default; optional **Ultra** same footprint / better accuracy, **Redux** smaller for CPU).
- **Cohere Transcribe** — ~2B INT8 accuracy tier (~2.5 GB on disk, 14 languages). Set the spoken language in Settings; this pack does not auto-detect.

**Background dictation** processes completed phrases while you speak and finishes the remaining audio on release. Settings includes speed/readiness presets and adaptive microphone detection; Home includes recent recordings, retry, corrections and a device benchmark. See [1.3 dictation improvements and validation](DICTATION-1.3.md).

**Live dictation** (Settings → Experimental) streams a HUD preview via **Moonshine Voice** (`moonshine-voice>=0.1.6`) or **Sherpa Parakeet Unified streaming** when background processing is disabled; the pasted transcript on release still comes from the batch Whisper/Parakeet/Cohere engine. Dictionary terms can bias Moonshine live preview via keyterms.

The in-app **Install GPU libraries for Whisper** action only adds libraries for faster-whisper (CTranslate2); Parakeet/Cohere ONNX use ONNX Runtime from the `sherpa-onnx` wheel.

### `program not found` / `cargo metadata` failed

Tauri needs **`cargo`** on your `PATH`. Install Rust with [rustup](https://rustup.rs/) or, on Windows:

```powershell
winget install Rustlang.Rustup --accept-package-agreements --accept-source-agreements
```

Then **close and reopen** your terminal (or sign out/in) so `PATH` picks up `%USERPROFILE%\.cargo\bin`. Confirm:

```powershell
cargo --version
```

If it still fails, run `cargo` by full path once to verify the install: `& "$env:USERPROFILE\.cargo\bin\cargo.exe" --version`.

## Run (development)

```bash
npm install
npm run tauri dev
```

Set `YAPPER_SIDECAR` to an absolute path to `sidecar/server.py` if auto-detection fails.

### Port 1420 already in use

The dev server uses **localhost:1420** (see `vite.config.js` and `src-tauri/tauri.conf.json`). If a previous `npm run dev` / `tauri dev` left **Node** listening, the next run fails with `Port 1420 is already in use` even though an older **Yapper.exe** window may still be open.

1. Close extra Yapper dev windows, then free the port (Windows):

   ```powershell
   npm run kill:dev-port
   ```

2. Start again: `npm run tauri dev`.

If you change the port, set **`VITE_DEV_PORT`** and update **`build.devUrl`** in `src-tauri/tauri.conf.json` to the same value.

## Remote inference (optional)

On a GPU machine on your network:

```bash
pip install -r yapper-node/requirements.txt
pip install -r sidecar/requirements.txt
set YAPPER_TOKEN=your-secret
python yapper-node/main.py --host 0.0.0.0 --port 8765 --token %YAPPER_TOKEN%
```

In **Settings**, choose *Remote Yapper Node*, set the WebSocket URL and token. Prefer Tailscale/WireGuard; do not expose the node to the public internet without TLS and stronger auth.

If you use **Parakeet** or **Cohere Transcribe** against a remote node, that machine needs the same `sherpa-onnx` sidecar dependencies (`pip install -r sidecar/requirements.txt`).

Protocol: [docs/protocol.md](docs/protocol.md).

## Linux (later)

Tauri and `cpal` build on Linux; global shortcuts and paste-to-focused-window need X11/Wayland-specific follow-up. Start with `npm run tauri build` on a Linux host after installing distro Tauri prerequisites.

## macOS app (packaged)

**Apple Silicon (arm64) only** for the bundled-Python flow below; Intel Macs are out of scope.

To ship a `.app` / `.dmg` **without** relying on Homebrew or a separate Python install, bundle a standalone CPython into `src-tauri/resources/python-runtime/` (same resource slot as on Windows), then build:

```bash
npm run bundle:python:mac
npm run tauri build
```

`bundle:python:mac` downloads an **aarch64** [python-build-standalone](https://github.com/astral-sh/python-build-standalone) build, runs `pip install` using `scripts/python-runtime-requirements-macos.txt` (sidecar + **mlx-whisper** + Yapper Node), and leaves the tree ready for Tauri’s `resources/**/*` bundle step. Release artifacts land under `src-tauri/target/release/bundle/` (for example `macos/*.app` and a `.dmg` when enabled).

For day-to-day dev you can still use a project venv and `YAPPER_PYTHON` instead of running this script every time.

### macOS Gatekeeper (“damaged” DMG)

Unsigned DMGs from GitHub often trigger **“Yapper is damaged and can’t be opened.”** That’s Gatekeeper quarantine, not a corrupt file. After dragging the app to Applications:

```bash
xattr -cr /Applications/Yapper.app
```

Optional Apple Developer ID signing + notarization is wired in CI when these secrets exist: `APPLE_CERTIFICATE`, `APPLE_CERTIFICATE_PASSWORD`, `APPLE_API_KEY`, `APPLE_API_ISSUER`, `APPLE_API_KEY_PATH_CONTENT` (and optionally `APPLE_SIGNING_IDENTITY`). See [Tauri macOS signing](https://v2.tauri.app/distribute/sign/macos/). Without them, releases still build; use `xattr` above.

### GitHub Release + auto-updater

Merging a **version bump** to `main` runs [`.github/workflows/release.yml`](.github/workflows/release.yml): it builds Windows + macOS installers, writes signed `latest.json`, creates tag `v{version}`, and publishes a GitHub Release. Installed apps poll `plugins.updater.endpoints` in `tauri.conf.json` (`…/releases/latest/download/latest.json`).

- Bump `package.json`, lockfile version fields, `src-tauri/Cargo.toml`, `Cargo.lock` (Yapper entry), and `tauri.conf.json` together (see `AGENTS.md`).
- Required secret: `TAURI_SIGNING_PRIVATE_KEY`.
- To retry a failed build without bumping again: **Actions → Release → Run workflow** and enable **force**.
- Manual tag push (`v*`) also triggers a release.
- CI ships the **NSIS** Windows installer (what the updater uses). A full local `tauri build` with `targets: "all"` still produces MSI as well.

### Updater signing (local packs)

Plain `npm run tauri build` does **not** produce signed updater artifacts and does **not** need `TAURI_SIGNING_PRIVATE_KEY`. To build with `createUpdaterArtifacts` locally, place the minisign secret at `src-tauri/.tauri/updater.key` (gitignored), then:

- **macOS:** `npm run pack:mac` or `npm run pack:release:mac` (runs `scripts/pack-with-updater-signing.sh`, which merges `src-tauri/tauri.updater-release.conf.json`).
- **Windows:** existing `npm run pack` / `pack:release` (PowerShell script loads the same key file and uses the same merge).

## Windows installer (packaged app)

```bash
npm run pack:release
```

Runs `scripts/bundle-windows-python-runtime.ps1` (one-time download: embeddable Python + `pip install` for sidecar and Yapper Node), then `tauri build`. Installers land in `src-tauri/target/release/bundle/` (typically **NSIS** `.exe` and **MSI**). NSIS defaults to **per-user** install (no admin).

For a quick build **without** embedding Python (dev machine only), use `npm run pack` and keep system Python + `pip install -r sidecar/requirements.txt`.

**End users of a `pack:release` build:** no Python install required for local dictation or in-app Yapper Node. The first Whisper model still downloads to the app cache on use (can be large). **Visual C++ Redistributable** is usually already present on Windows; install it if import errors mention missing `VCRUNTIME`.
