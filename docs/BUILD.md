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
   tests → Windows build (required) + macOS build (optional) → GitHub Release:

   | Asset | Purpose |
   |---|---|
   | `AI-AUDIO-DIRECTOR-v<X.Y.Z>-source.zip` | source archive — used by the in-app updater (always published) |
   | `AI-Audio-Director-Windows.zip` | Windows one-folder build — unzip, run `AI Audio Director.exe` (always published) |
   | `AI-Audio-Director-macOS.zip` | macOS `AI Audio Director.app` bundle — attached only when the GitHub-hosted macOS runner was available |

   The **Publish GitHub Release** job depends only on the Windows build: if the
   macOS job is queued/fails (GitHub's arm64 macOS runners often have long queues),
   the release with the source zip + Windows zip is still published. Build the
   macOS `.app` locally with `bash scripts/build_macos.sh` (section 2) — the source
   installation on your Mac still uses the published `source.zip` to auto-update.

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

## 2. Build locally on macOS

Requirements: macOS 12+, Xcode Command Line Tools (`xcode-select --install`),
Homebrew (`brew install python@3.12 ffmpeg`), internet for pip.

```bash
cd "/Users/levanquang/Documents/AI AUDIO DIRECT/AI-AUDIO-DIRECTOR"
bash scripts/build_macos.sh
```

The script creates an isolated build environment `.venv-build`, installs
`requirements.txt` + `requirements-build.txt` (PyInstaller) and runs
`packaging/AI-Audio-Director.spec`. Results:

- `dist/AI Audio Director.app` — double-click to run
- `dist/AI-Audio-Director-macOS.zip` — share/upload this

Notes:

- The app is **not code-signed**. On another Mac, right-click → **Open** the first
  time (or `xattr -dr com.apple.quarantine "AI Audio Director.app"`).
- FFmpeg is **not bundled** (`brew install ffmpeg`). If the app cannot find it
  (e.g. when started from Finder), set `/opt/homebrew/bin/ffmpeg` and
  `/opt/homebrew/bin/ffprobe` in **Settings → Paths & Data**.
- The packaged app does **not** self-update (see section 4); it opens the release
  page when a new version is found. The source installation (`python -m app.main`)
  does self-update.

---

## 3. Build on Windows

### Option A — no Windows PC needed (recommended)

Push a tag (`git tag v0.4.1 && git push origin v0.4.1`) and download
`AI-Audio-Director-Windows.zip` from the GitHub **Releases** page. The
`windows-latest` runner builds it automatically and the release is published even
if the optional macOS job does not get a runner.

### Option B — build on a Windows machine

1. Install Python 3.12 from <https://www.python.org/downloads/windows/>
   (tick *Add python.exe to PATH*) and FFmpeg: `winget install Gyan.FFmpeg`.
2. In PowerShell, inside the project folder:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
   ```

   Results: `dist\AI Audio Director\AI Audio Director.exe` and
   `dist\AI-Audio-Director-Windows.zip`.

Notes:

- Windows SmartScreen may warn about an unsigned app → *More info → Run anyway*.
- FFmpeg is not bundled: `winget install Gyan.FFmpeg`; if the app cannot find it,
  set the paths in **Settings → Paths & Data**.

---

## 4. In-app updates (GitHub Releases)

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
3. Wait for the **Release** workflow; the new release with `source.zip` +
   `AI-Audio-Director-Windows.zip` appears on GitHub (plus `macOS.zip` when the
   optional macOS runner succeeded). Apps still on an older version (source
   installation) will offer the update on their next start-up.

---

## 5. Build troubleshooting

| Symptom | Fix |
|---|---|
| PyInstaller: `ModuleNotFoundError: PySide6` | run the build script (it installs `requirements.txt` + `requirements-build.txt` into `.venv-build`) |
| macOS: “AI Audio Director” cannot be opened because the developer cannot be verified | right-click → Open, or `xattr -dr com.apple.quarantine "dist/AI Audio Director.app"` |
| macOS app: FFmpeg not found | Settings → Paths & Data → `/opt/homebrew/bin/ffmpeg`, `/opt/homebrew/bin/ffprobe` |
| Windows: “Windows protected your PC” | More info → Run anyway (unsigned build) |
| “Build macOS app (optional)” queued long / fails with “not acquired by Runner” | GitHub had no macOS runner free; the Release (source zip + Windows zip) is still published. Build locally with `bash scripts/build_macos.sh` |
| Release workflow fails at “Build macOS app” with a PyInstaller error | open the Actions log; the PyInstaller output names the missing module/plugin (fix is optional for publishing) |
| In-app update says 404 | repo is private or has no Release yet — make it public and push a `v*` tag |
| In-app update: “Không truy cập được GitHub” | no internet / firewall; try **Help → Check for Updates…** again later |
| After update the app reports a missing package | run `pip install -r requirements.txt` inside the project venv |
