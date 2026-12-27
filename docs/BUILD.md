# Build, Release & In-App Updates

How to publish the project on GitHub, build installable desktop apps for Windows
and macOS (locally or with GitHub Actions), and let the macOS source installation
update itself from GitHub Releases.

Everything here is plain Python + PyInstaller — no paid services.

---

## 1. Put the project on GitHub (once)

1. Create an account at <https://github.com> if you do not have one.
2. Create an **empty public repository** named `AI-AUDIO-DIRECTOR`
   (no README, no .gitignore — the project already has them).
   Public is required for the in-app update check (it reads the public Releases API
   without a token).
3. From the project folder, push the code and the first release tag:

   ```bash
   cd "/Users/levanquang/Documents/AI AUDIO DIRECT/AI-AUDIO-DIRECTOR"   # macOS example
   git remote add origin https://github.com/<your-username>/AI-AUDIO-DIRECTOR.git
   git push -u origin main
   git tag v0.4.0
   git push origin v0.4.0
   ```

   Pushing the tag starts the **Release** workflow (`.github/workflows/release.yml`):
   tests → Windows build (required, incl. the Inno Setup installer) + macOS build
   (optional) → GitHub Release:

   | Asset | Purpose |
   |---|---|
   | `AI-AUDIO-DIRECTOR-v<X.Y.Z>-source.zip` | source archive — used by the in-app updater (always published) |
   | `AI-Audio-Director-Setup-<X.Y.Z>.exe` | Windows installer (Inno Setup) — double-click to install (always published) |
   | `AI-Audio-Director-Windows.zip` | Windows portable one-folder build — unzip, run `AI Audio Director.exe` (always published) |
   | `AI-Audio-Director-macOS.dmg` | macOS disk image — open it and drag **AI Audio Director** into **Applications** (attached only when the GitHub-hosted macOS runner was available) |
   | `AI-Audio-Director-macOS.zip` | same `AI Audio Director.app` as a zip (optional, when the macOS runner was available) |

   The **Publish GitHub Release** job depends only on the Windows build: if the
   macOS job is queued/fails (GitHub's arm64 macOS runners often have long queues),
   the release with the source zip + Windows installer/zip is still published. Build
   the macOS `.app` locally with `bash scripts/build_macos.sh` (section 3) — the
   source installation on your Mac still uses the published `source.zip` to
   auto-update.

   Watch the run under the repository's **Actions** tab; the result appears under
   **Releases**.

> If you do not have a git repository yet (e.g. you only have the source zip), run
> `git init -b main`, `git add -A`, `git commit -m "AI Audio Director v0.4.0"` first,
> then add the remote and push. `.gitignore` keeps `.venv`, `.env`, demo media,
> exports and caches out of git.
>
> Authentication: GitHub no longer accepts account passwords over HTTPS. Use the
> GitHub CLI (`brew install gh` → `gh auth login` → `gh repo create <you>/AI-AUDIO-DIRECTOR --public --source=. --remote=origin --push`)
> or a Personal Access Token as the password.

---

## 2. Install on macOS — run from source (recommended)

This is the installation that **updates itself** from GitHub Releases (section 5).

Requirements: macOS 12+ (Apple Silicon or Intel), Homebrew, `python@3.12`, `ffmpeg`.

1. Install the prerequisites (once; skip what is already installed):

   ```bash
   brew install python@3.12 ffmpeg
   ```

   Check: `/opt/homebrew/bin/python3.12 --version` → `Python 3.12.x` and
   `ffmpeg -version` prints a version.

2. Get the project folder (skip if `~/Documents/AI-AUDIO-DIRECTOR` already exists):

   ```bash
   cd ~/Documents
   git clone https://github.com/lecoang1512/AI-AUDIO-DIRECTOR.git
   cd AI-AUDIO-DIRECTOR
   ```

3. Create the virtual environment and install dependencies (once, takes a few
   minutes, needs internet):

   ```bash
   cd /Users/levanquang/Documents/AI-AUDIO-DIRECTOR
   /opt/homebrew/bin/python3.12 -m venv .venv
   source .venv/bin/activate
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

4. Run the app:

   ```bash
   cd /Users/levanquang/Documents/AI-AUDIO-DIRECTOR
   .venv/bin/python -m app.main
   ```

   Or double-click `scripts/run_macos.command` in Finder — it runs the same
   command inside `.venv`. (First time after copying from a zip, if Finder says it
   cannot be opened: `chmod +x scripts/run_macos.command`.)

5. First-run settings — **Settings → Paths & Data**:
   - `ffmpeg` → `/opt/homebrew/bin/ffmpeg`, `ffprobe` → `/opt/homebrew/bin/ffprobe`
     (needed when the app is started from Finder)
   - **GitHub repo** → `lecoang1512/AI-AUDIO-DIRECTOR`
   - tick **Tự kiểm tra cập nhật khi mở app**

Updating later: **Help → Check for Updates…** (or automatic at start-up). The app
downloads `AI-AUDIO-DIRECTOR-v<X.Y.Z>-source.zip` from the latest GitHub Release,
copies it over the project folder (`.venv`, `.env`, `.git` are never touched),
runs `pip install -r requirements.txt`, then restarts itself. Publish a new
version by bumping `app/version.py` and pushing a tag (section 5).

---

## 3. Build the .app locally on macOS (optional)

Requirements: macOS 12+, Xcode Command Line Tools (`xcode-select --install`),
Homebrew (`brew install python@3.12 ffmpeg`), internet for pip.

```bash
cd /Users/levanquang/Documents/AI-AUDIO-DIRECTOR
bash scripts/build_macos.sh
```

The script creates an isolated build environment `.venv-build`, installs
`requirements.txt` + `requirements-build.txt` (PyInstaller) and runs
`packaging/AI-Audio-Director.spec` (the `.app` gets `assets/icons/app_icon.icns`
as its Finder/Dock icon and the bundle name **AI Audio Director**). Results:

- `dist/AI Audio Director.app` — double-click to run (self-contained: Python is
  bundled inside, no `.venv` or system Python needed)
- `dist/AI-Audio-Director-macOS.dmg` — **installer**: double-click it, drag
  **AI Audio Director** onto the **Applications** shortcut, eject, then open the
  app from Applications (or Spotlight)
- `dist/AI-Audio-Director-macOS.zip` — the same `.app` zipped (share/upload)

Install from the DMG (what the user does):

1. Double-click `AI-Audio-Director-macOS.dmg`.
2. In the window that opens, drag **AI Audio Director** into **Applications**.
3. Eject the disk image (⏏ in Finder sidebar), then open **Applications → AI Audio
   Director**.
4. If macOS says the app cannot be verified (it is not code-signed): right-click
   the app → **Open** → **Open**, or run `xattr -dr com.apple.quarantine
   "/Applications/AI Audio Director.app"`.

Notes:

- The app is **not code-signed**. On another Mac, right-click → **Open** the first
  time (or `xattr -dr com.apple.quarantine "/Applications/AI Audio Director.app"`).
- FFmpeg is **not bundled** (`brew install ffmpeg`). If the app cannot find it
  (e.g. when started from Finder), set `/opt/homebrew/bin/ffmpeg` and
  `/opt/homebrew/bin/ffprobe` in **Settings → Paths & Data**.
- The packaged app does **not** self-update (see section 5); it opens the release
  page when a new version is found. The source installation (`python -m app.main`,
  section 2) does self-update. To update the `.app`: `git pull` in the project
  folder, then run `bash scripts/build_macos.sh` again and reinstall from the new
  DMG.

---

## 4. Build / install on Windows

### Option A — download the installer from GitHub Releases (no Windows PC needed)

Push a tag (`git tag v0.4.2 && git push origin v0.4.2`) and download
**`AI-Audio-Director-Setup-<version>.exe`** from the GitHub **Releases** page.
The `windows-latest` runner builds it automatically (Inno Setup) and the release
is published even if the optional macOS job does not get a runner.

On Windows: double-click the `.exe` → follow the wizard (installs for the current
user in `%LOCALAPPDATA%\Programs\AI Audio Director`, no admin rights needed) →
Start-Menu shortcut **AI Audio Director** (optional desktop shortcut) → uninstall
via *Settings → Apps*.

`AI-Audio-Director-Windows.zip` (portable, same release) still works without an
installer: unzip, run `AI Audio Director.exe`.

### Option B — build on a Windows machine

1. Install Python 3.12 from <https://www.python.org/downloads/windows/>
   (tick *Add python.exe to PATH*) and FFmpeg: `winget install Gyan.FFmpeg`.
   For the installer also install Inno Setup 6: `winget install JRSoftware.InnoSetup`.
2. In PowerShell, inside the project folder:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
   ```

   Results: `dist\AI Audio Director\AI Audio Director.exe`,
   `dist\AI-Audio-Director-Windows.zip`, and — when Inno Setup is installed —
   `dist\AI-Audio-Director-Setup-<version>.exe` (built by
   `scripts\build_windows_installer.ps1`, called automatically at the end).

Notes:

- Windows SmartScreen may warn about an unsigned app → *More info → Run anyway*.
- FFmpeg is not bundled: `winget install Gyan.FFmpeg`; if the app cannot find it,
  set the paths in **Settings → Paths & Data**.
- On Windows the install is *per-user* (no UAC prompt). If you want a
  machine-wide install, edit `packaging\windows_installer.iss`
  (`PrivilegesRequired=admin`) and rebuild.

---

## 5. In-app updates (GitHub Releases)

The desktop app (v0.4.0+) has **Help → Check for Updates…** and an optional silent
check at start-up (Settings → *Paths & Data* → **Cập nhật từ GitHub**):

| Setting | Meaning |
|---|---|
| `GitHub repo` | `owner/AI-AUDIO-DIRECTOR` (a GitHub URL or `git@github.com:…` is also accepted) |
| `Tự kiểm tra cập nhật khi mở app` | silent check ~2.5 s after the window opens (ignored when offline) |

Environment variables `AAD_UPDATE_REPO` / `AAD_AUTO_CHECK_UPDATES` override the
local config (see `.env.example`).

### How a source installation updates itself

1. On start-up (or via the menu) the app requests
   `https://api.github.com/repos/<repo>/releases/latest` and compares
   `tag_name` with its own `app/version.py`.
2. If the release is newer, a dialog asks **“Cập nhật ngay”** (with the release
   notes).
3. The app downloads the asset `AI-AUDIO-DIRECTOR-v<X.Y.Z>-source.zip`, validates
   every path (zip-slip protection), skips `.git`, `.venv`, `.env` / `.env.*`
   (except `.env.example`) and copies the remaining files over the project folder.
4. `pip install -r requirements.txt` is run with the same interpreter (best effort)
   so new dependencies are picked up.
5. The app restarts itself (`python -m app.main`).

Never touched by an update: `~/.ai_audio_director` (config, library, cache,
projects, logs), `.venv`, `.env`, your media files, exports and any other file that
is not part of the release archive.

### Packaged app (.app / .exe)

A PyInstaller bundle cannot replace itself safely: when a newer release exists the
app shows a dialog and opens the release page so you can download the right
installer. (The macOS machine that runs from source is the one that auto-updates.)

### Releasing a new version

1. Edit `app/version.py` (`__version__ = "0.5.0"`), `pyproject.toml`, add a
   `CHANGELOG.md` entry, commit.
2. `git tag v0.5.0 && git push origin v0.5.0`.
3. Wait for the **Release** workflow; the new release with `source.zip`,
   `AI-Audio-Director-Setup-<X.Y.Z>.exe` and `AI-Audio-Director-Windows.zip`
   appears on GitHub (plus `macOS.dmg` / `macOS.zip` when the optional macOS
   runner succeeded). Apps still on an older version (source installation) will
   offer the update on their next start-up.

---

## 6. Build troubleshooting

| Symptom | Fix |
|---|---|
| PyInstaller: `ModuleNotFoundError: PySide6` | run the build script (it installs `requirements.txt` + `requirements-build.txt` into `.venv-build`) |
| macOS: “AI Audio Director” cannot be opened because the developer cannot be verified | right-click → Open, or `xattr -dr com.apple.quarantine "/Applications/AI Audio Director.app"` |
| macOS DMG: app icon missing / generic icon | regenerate icons with `python scripts/make_icons.py` (needs ImageMagick + Pillow) and rebuild — `assets/icons/app_icon.icns` must exist before running `scripts/build_macos.sh` |
| Preview: “Không giải mã được hình video — vẫn phát được âm thanh”, analysis shows 1 scene | since v0.4.4 the app automatically falls back to FFmpeg frame decoding; if both decoders fail, open **Help → Chẩn đoán giải mã video…** (report saved to `<AAD_HOME>/logs/diagnostics.txt`) and set ffmpeg/ffprobe in **Settings → Paths & Data** |
| macOS app: FFmpeg not found | Settings → Paths & Data → `/opt/homebrew/bin/ffmpeg`, `/opt/homebrew/bin/ffprobe` |
| macOS: double-clicking `scripts/run_macos.command` opens Terminal but nothing starts | run `chmod +x scripts/run_macos.command`, and make sure `.venv` exists (section 2, step 3) |
| Windows: “Windows protected your PC” | More info → Run anyway (unsigned build/installer) |
| Windows installer: “Không tìm thấy Inno Setup 6 (ISCC.exe)” | `winget install JRSoftware.InnoSetup`, reopen PowerShell, run `scripts\build_windows_installer.ps1` again |
| Windows installer build fails during the Release workflow | the job is optional (`continue-on-error`): the release still publishes `AI-Audio-Director-Windows.zip` (portable); check the “Build Windows installer (.exe)” step log |
| “Build macOS app (optional)” queued long / fails with “not acquired by Runner” | GitHub had no macOS runner free; the Release (source zip + Windows installer/zip) is still published. Build locally with `bash scripts/build_macos.sh` |
| Release workflow fails at “Build macOS app” with a PyInstaller error | open the Actions log; the PyInstaller output names the missing module/plugin (fix is optional for publishing) |
| In-app update says 404 | repo is private or has no Release yet — make it public and push a `v*` tag |
| In-app update: “Không truy cập được GitHub” | no internet / firewall; try **Help → Check for Updates…** again later |
| After update the app reports a missing package | run `pip install -r requirements.txt` inside the project venv |
