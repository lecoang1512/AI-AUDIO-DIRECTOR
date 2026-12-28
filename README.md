# AI Audio Director

**Intelligent AI Video Sound Design Studio** — an AI-assisted desktop application
(Windows · macOS · Linux) that watches a video, understands its scenes, dialogue
and emotions, and automatically designs, mixes, masters and exports the complete
audio experience: background music, sound effects, ambience, enhanced dialogue,
cinematic layers and a Premiere-ready package.

> **Version 0.5.0 — alpha.** The engine, CLI, exporters and automated tests are
> verified headless (Linux); the desktop UI has been run on macOS 14.7.1
> (v0.2.1–v0.5.0). The GitHub Release workflow ran for the first time on v0.4.0
> (tests ✅, Windows build ✅, macOS runner unavailable → v0.4.1 made the macOS job
> optional; v0.4.2 added the Inno Setup `.exe` installer; v0.4.3 added the macOS
> `.dmg` and the app icon `.icns`/`.ico`; v0.4.4 fixed video-frame decoding in the
> packaged app with an FFmpeg fallback; v0.4.5 adds focus-scoped Space/J/K/L
> shortcuts, draggable playhead and voice preview from the playhead; v0.4.6 adds
> per-track M/S toggles, automatic mix re-render after design changes and a voice
> A/B report; v0.4.7 adds final-video export (480p–4K, bitrate slider 10–80 Mbps)
> and a start page listing saved projects; v0.4.8 adds code-synthesised SFX so
> sound effects never depend on the library; v0.4.9 fixes M on A1/A2 (mutes/unmutes the
> video's original voice as one group) and stops previewing the original audio before
> the mix is rendered; v0.5.0 makes SFX 100% code-synthesised and denser (the
> library is no longer searched for SFX), speeds up preview re-renders (stem cache,
> faster loudness/true-peak, no preview MP4 mux) and smooths playback/scrubbing
> (downscaled preview frames, drag the playhead anywhere, coalesced seeks)). Windows UI
> run and the local PyInstaller builds (`.app`/`.dmg`/`.exe`) have not been
> verified yet — see [Verification status](#verification-status). Nothing is
> downloaded except GitHub release archives for the optional in-app updater; you
> always work with your own licensed audio library.


> **v0.2.0 — simplified desktop UI + Vietnamese scene/report content.** The GUI now covers
> the core automatic workflow (Import Video → Analyze Video → Generate Sound Design →
> Render Preview → Export Package) with a simple click-to-select timeline overview, a clip
> table, right-panel editing and new **original video audio** controls (dialogue on/off,
> AI voice enhancement on/off, dialogue volume, original vs enhanced voice preview).
> Scene descriptions, the sound plan, all reports and QC messages are in Vietnamese
> (buttons/CLI stay English). Director mode, `approve`, regenerate and the other engine
> features remain available through the CLI. Details: [CHANGELOG.md](CHANGELOG.md).

> **v0.3.0 — first macOS GUI fixes.** The video preview now decodes frames with OpenCV
> and plays the soundtrack as WAV (no Qt video decoding → no VideoToolbox log spam on
> 4K H.264/HEVC). Timeline clips can be dragged (move) and trimmed/extended from their
> edges for A1–A6. All previews (voice / clip / library asset) can be stopped with
> **■ Dừng phát** or by clicking the same button again; the timeline playhead follows
> preview playback and clicking the ruler seeks the preview. The properties panel is
> fixed to the panel width (nothing cut off). Details: [CHANGELOG.md](CHANGELOG.md).

> **v0.4.0 — GitHub packaging + in-app updates.** PyInstaller spec and build scripts
> for macOS (`scripts/build_macos.sh`) and Windows (`scripts/build_windows.ps1`), a
> GitHub Actions **Release** workflow (push a `v*` tag → tests, Windows zip, macOS
> `.app` zip, source zip + GitHub Release) and an in-app updater: **Help → Check for
> Updates…** (plus an optional silent check at start-up) downloads the release's
> `AI-AUDIO-DIRECTOR-v…-source.zip`, updates the source installation and restarts.
> Step-by-step: [docs/BUILD.md](docs/BUILD.md).

> **v0.4.1 — CI fix:** the **Publish GitHub Release** job now depends only on the
> Windows build; the macOS build job is optional (`continue-on-error`) and its
> asset is attached only if it ran. A missing macOS runner never blocks a release —
> the source zip (used by the in-app updater) and the Windows zip are always
> published. Build the macOS `.app` locally with `scripts/build_macos.sh`.

> **v0.4.2 — Windows installer + macOS launcher.** The Release workflow now also
> builds `AI-Audio-Director-Setup-<version>.exe` with Inno Setup 6 (per-user
> install, Start-Menu + optional desktop shortcut, uninstaller). New
> `scripts/run_macos.command` starts the macOS source installation by
> double-clicking it in Finder. Detailed setup: [docs/BUILD.md](docs/BUILD.md)
> (sections 2–4).

> **v0.4.3 — macOS DMG + app icon.** `scripts/build_macos.sh` now also produces
> `dist/AI-Audio-Director-macOS.dmg` (open → drag **AI Audio Director** into
> **Applications**). The `.app` gets `assets/icons/app_icon.icns` (Finder/Dock
> icon) and the Windows `.exe`/installer get `assets/icons/app_icon.ico`; both are
> generated from `assets/icons/app_icon.svg` by `python scripts/make_icons.py`.

> **v0.4.4 — video frames decode in the packaged app.** In the v0.4.3 `.app`,
> OpenCV's video decoder could not open files (preview: “Không giải mã được hình
> video”, analysis fell back to one scene). Now `open_video_reader()` and the
> scene detector / frame sampler fall back to an **FFmpeg pipe decoder**
> (`app/video/ffmpeg_frames.py`) + numpy image statistics (`app/video/imgproc.py`)
> whenever OpenCV videoio is unavailable, and the PyInstaller spec bundles all
> `cv2` binaries explicitly. New **Help → Chẩn đoán giải mã video…** reports which
> backend works.

> **v0.4.5 — playback controls & focus-aware shortcuts.** Clicking the timeline or
> the preview moves keyboard focus there (clicking outside the Audio Library search
> box leaves the search box). **Space** play/pause · **J** rewind (hold to rewind
> continuously) · **K** pause · **L** 2× playback speed — only active when focus is
> not in a text field. The playhead can be **dragged** on the timeline ruler or
> directly on the playhead line. “Nghe giọng gốc / Nghe giọng đã xử lý” now start
> at the current playhead (30 s from there). Timeline playhead, preview time and
> video frames stay in sync on play, pause, seek and 2× speed.

> **v0.4.6 — per-track M/S + automatic mix preview.** Timeline rows A1–A6 now have
> **M** (mute) and **S** (solo) buttons; after Generate Sound Design and after every
> design change the app re-renders the mix preview automatically, so Play plays the
> mix (music/SFX/ambience/voice) instead of the original camera audio. The
> Properties panel shows a voice A/B report (LUFS, noise floor, hum, which track A1
> or A2 the mix uses) after “Nghe giọng gốc / Nghe giọng đã xử lý”.

> **v0.4.7 — start page + final-video export.** The app now opens on a simple
> **start page**: create a new project or open a saved one (recent projects are
> listed first, then the other `.aadproj` files in `~/.ai_audio_director/projects`).
> The editor is only entered after a project is created or opened; the
> **Trang dự án** button returns to it. In **Export** you can tick “Xuất luôn video
> hoàn chỉnh”, pick **480p / 720p / 1080p / 1440p / 2160p (4K)** and drag the
> **bitrate slider 10–80 Mbps** — the app encodes `Final_Video/<name>_<res>_<N>Mbps.mp4`
> (H.264 + AAC 320 kbps) from the original picture and the mastered mix.

> **v0.4.8 — SFX synthesised by code from context.** When the SFX library has no
> matching asset for a moment (scene transition, impact, UI/pop accent, suspense…)
> the SFX designer now **synthesises the sound itself** with numpy (14 recipes:
> whoosh/swipe/riser, impact/boom/hit, pop/click/boing/chime/glitch, thud,
> suspense/swell) — offline, deterministic, no third-party samples. WAVs are
> written once to `~/.ai_audio_director/generated/sfx/`, copied into the export
> package `Assets/` and labelled as code-generated in the licensing report;
> (since v0.5.0 the library is not searched for SFX at all — SFX are always
> synthesised by code).

> **v0.4.9 — mute the original voice properly.** **M** on A1 *or* A2 now mutes/unmutes
> the video's original voice as one group (both A1 and A2): after Generate, A1 is
> already muted (A2 is the enhanced voice), so pressing M on A1 used to *unmute* the raw
> original voice — now one M press silences the voice completely, one more brings it
> back (A2, or A1 without voice enhancement). The Properties checkbox “Dùng tiếng gốc
> của video” stays in sync. After Generate and when reopening a saved project the
> preview no longer loads the original camera audio: frames are shown silently while
> the mix renders, then Play plays the mix WAV (honouring M/S).

> **v0.5.0 — all SFX synthesised by code, faster & smoother editing preview.**
> The SFX designer no longer searches the Audio Library: every SFX on A4/A6 is
> **synthesised by code from the context** (whoosh/swipe/riser, impact/boom/hit,
> pop/click/boing/chime/glitch, thud, suspense/swell) and placed **denser** —
> emotion/mood changes, transcript emphasis and new dialogue segments, lower
> motion-peak threshold, ×2 budget, 0.5 s minimum gap and gentle rhythm-fill
> accents for medium/high-density presets (the library is still used for music
> A3 and ambience A5). Preview re-renders after an edit are several times faster:
> unchanged track stems are cached (M/S toggles re-render nothing; editing one
> clip re-renders only its track), K-weighting is computed once per signal,
> true-peak uses fast polyphase convolution, and the auto preview skips the MP4
> mux. The preview swaps only the mix WAV (the video reader stays open — no
> reload flash), frames are decoded and downscaled to ≤960 px (smooth 4K
> playback), and you can **press & drag the playhead anywhere on the timeline**
> (ruler, playhead line, clips or empty area) with coalesced seeking.

---

## Highlights

- 🎬 **Video understanding** — scene detection, motion curve, frame sampling,
  optional AI vision / LLM / speech recognition, offline colour/motion/speech
  heuristics, timestamped scene analysis report and content-addressed caching.
- 🎵 **AI Music Director** — mood/energy matching against your library,
  crossfades, looped beds, dialogue ducking, silence-aware skipping.
- 💥 **AI Sound Effect Designer** — transitions, impacts, UI/motion, real-world
  actions and emotional accents with a per-preset density budget and a reason
  for every placement; **every SFX is synthesised by code from the context**
  (whoosh, swipe, riser, impact/boom/hit, pop, click, boing, chime, glitch,
  thud, suspense, swell — no library lookup, no external samples) and placed
  densely: scene transitions, emotion changes, motion peaks, transcript
  emphasis, cinematic key moments plus gentle rhythm-fill accents.
- 🌲 **AI Ambient Designer** — environment-aware ambience loops (forest, city,
  office, restaurant, beach, factory, rain, night, wind…) with crossfades.
- 🎙 **Voice enhancement** — clipping detection, high-pass, 50/60 Hz hum notch,
  spectral noise reduction, de-esser, EQ, compressor, dialogue loudness
  normalisation and safety limiter, with a before/after report and preview.
- 🎚 **6-track mixing & mastering** — A1 dialogue, A2 voice processing,
  A3 music, A4 SFX, A5 ambience, A6 cinematic layers; dialogue-first ducking,
  BS.1770-4 loudness, EBU LRA, 4× true-peak limiter, configurable presets
  (YouTube, Social Media, Broadcast/EBU R128, Podcast, Cinema).
- 🧪 **Quality control** — missing media, timestamps, overlaps, abrupt
  transitions, loop seams, clipping, loudness, dialogue masking, A/V sync.
- 📦 **Premiere-ready export** — mastered final mix, stems, source assets,
  FCP7 XML (xmeml) timeline, automation CSV, reports, manifest and zip;
  optional **final MP4 video** (original picture + mastered mix, 480p–4K,
  10–80 Mbps H.264/AAC).
- 🏠 **Start page** — saved/recent projects list, New Project / Open Project;
  the editor opens once a project is created or opened.
- ⚡ **Fast, smooth editing preview** — per-track stem cache, fast loudness /
  true-peak measurement, no preview MP4 mux; the mix WAV is swapped in place
  while the video keeps playing; press & drag the playhead anywhere on the
  timeline.
- 🖥 **Desktop UI (PySide6)** — project/library panel, video preview, scene
  analysis, Director-mode recommendations, report viewer, multitrack timeline
  (drag, trim, fades, mute/solo, zoom, context menu), clip properties,
  mastering/voice settings, undo/redo, settings and export dialogs.
- ⌨️ **Headless CLI** — the whole pipeline (`analyze → design → approve →
  render → qc → export`) in scripts and CI.

---

## Screenshots

The desktop UI is implemented in `app/ui/` but **screenshots will be added after
the first real run on Windows/macOS** (the development sandbox had no Qt
display). The architecture diagram below is real and part of this repository:

![Architecture](docs/images/architecture.svg)

*(When you run the app, please contribute screenshots to `docs/images/` — see
[CONTRIBUTING.md](CONTRIBUTING.md).)*

---

## Requirements

| Component | Version | Notes |
|---|---|---|
| Python | 3.10 – 3.12 | 64-bit recommended |
| FFmpeg + FFprobe | 4.4+ (6.x recommended) | must be on `PATH` or configured in Settings |
| NumPy | ≥ 1.26, < 3 | core DSP / loudness |
| OpenCV (`opencv-python`) | ≥ 4.8 | scene detection, frame sampling |
| PySide6 | ≥ 6.6, < 7 | desktop UI only (the CLI and tests work without it) |
| faster-whisper | ≥ 1.0 | *optional* — local speech-to-text (`requirements-optional.txt`) |

No SciPy / librosa / SoundFile dependency is required: the audio engine is pure
NumPy + FFmpeg + the standard library `wave` module.

---

## Installation

### Windows (primary target)

```powershell
# 1) Install Python 3.10-3.12 (python.org) and FFmpeg
winget install Gyan.FFmpeg            # or: choco install ffmpeg
#    New terminals must find: ffmpeg -version

# 2) Get the code and install dependencies
git clone https://github.com/your-username/AI-AUDIO-DIRECTOR.git
cd AI-AUDIO-DIRECTOR
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 3) Run the desktop app
python -m app.main
```

### macOS

```bash
brew install ffmpeg python@3.12
git clone https://github.com/your-username/AI-AUDIO-DIRECTOR.git
cd AI-AUDIO-DIRECTOR
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m app.main
```

If you launch the app from Finder (not Terminal) and it cannot find FFmpeg,
open **Settings → Paths & Data** and set `/opt/homebrew/bin/ffmpeg` and
`/opt/homebrew/bin/ffprobe` (or run from Terminal).

### Linux

```bash
sudo apt-get install ffmpeg python3-venv
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m app.main
```

Optional extras: `pip install -r requirements-optional.txt` (local
`faster-whisper`). Development / tests: `pip install -r requirements-dev.txt`.
AI providers are configured via `.env` (copy `.env.example`) or **Settings →
AI Providers** — see [docs/AI_PROVIDERS.md](docs/AI_PROVIDERS.md).

---

## Quick start

### Desktop app

1. **Import Video…** (Ctrl+I) — pick your video.
2. **Analyze Video** (F5) — scenes, visuals, dialogue, emotions.
3. **Generate Sound Design** (F6) — choose a preset + Auto/Director mode in the
   right panel first. In Director mode review the *Recommendations* tab and
   press **Apply Decisions**.
4. **Render Preview** (F7) — renders the mix, runs QC, plays it with the video
   and fills the waveform + Report tab.
5. **Export Package…** (Ctrl+E) — Premiere-ready folder (+ optional zip).

Timeline: click to select, drag to move, drag the edges to trim, `Ctrl`+wheel
to zoom, wheel to scroll, **M**/**S** in track headers to mute/solo,
right-click a clip for *Preview / Split at playhead / Duplicate / Replace /
Delete*, double-click to preview a clip. `Ctrl+Z` / `Ctrl+Y` undo/redo.

### Demo in 4 commands (no private footage needed)

```bash
python scripts/generate_demo_assets.py --out demo_library --index   # CC0 procedural library
python scripts/generate_demo_video.py --out demo.mp4                # synthetic 3-scene video
python -m app.cli pipeline demo.mp4 --out exports --preset cinematic --zip
python -m app.main exports/demo.aadproj                             # open the result in the GUI
```

### Headless CLI

```bash
python -m app.cli doctor
python -m app.cli library-index "D:/Audio/Music" --kind music --tags "calm,piano" --license "CC-BY 4.0"
python -m app.cli library-search "forest birds" --kind ambient
python -m app.cli analyze demo.mp4 --project demo.aadproj
python -m app.cli design demo.aadproj --preset cinematic --mode director
python -m app.cli approve demo.aadproj --all          # or --approve ID1,ID2 --reject ID3
python -m app.cli render demo.aadproj --out mix.wav
python -m app.cli qc demo.aadproj
python -m app.cli export demo.aadproj --out exports --zip
```

Full CLI reference, presets and timeline details: [docs/USAGE.md](docs/USAGE.md).

### Build a desktop app / publish a release

- **macOS (run from source, auto-updates):** section 2 of [docs/BUILD.md](docs/BUILD.md); double-click `scripts/run_macos.command`
- **macOS (`.app` + `.dmg`):** `bash scripts/build_macos.sh` → `dist/AI Audio Director.app`,
  `dist/AI-Audio-Director-macOS.dmg` (drag to Applications) and `dist/AI-Audio-Director-macOS.zip`
- **Windows:** `powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1` →
  `dist\AI-Audio-Director-Windows.zip` and (with Inno Setup 6) `dist\AI-Audio-Director-Setup-<version>.exe`
- **Both automatically:** push a tag (`git tag v0.5.0 && git push origin v0.5.0`) —
  the GitHub Actions *Release* workflow tests, builds the Windows portable zip +
  Inno Setup installer and publishes a GitHub Release with
  `AI-AUDIO-DIRECTOR-v<X.Y.Z>-source.zip`, `AI-Audio-Director-Setup-<X.Y.Z>.exe`
  and `AI-Audio-Director-Windows.zip`. The macOS build job is optional: its
  `AI-Audio-Director-macOS.dmg` / `.zip` are attached only when a macOS runner was
  available, and never block the release.
- **In-app updates:** set the GitHub repo in **Settings → Paths & Data → Cập nhật
  từ GitHub** (`owner/AI-AUDIO-DIRECTOR`); the app then offers new releases on
  start-up (**Help → Check for Updates…**) and updates the source installation by
  itself. Full guide: [docs/BUILD.md](docs/BUILD.md).

---

## Sound design presets

| Preset | Music | SFX density | Ambience | Voice profile | Mastering |
|---|---|---|---|---|---|
| YouTube Education | 0.45 | 0.20 | 0.25 | clean | YouTube (−14 LUFS / −1 dBTP) |
| Documentary | 0.55 | 0.30 | 0.70 | natural | YouTube |
| Podcast | 0.25 | 0.10 | 0.15 | podcast | Podcast (−16 LUFS / −1.5 dBTP) |
| Commercial | 0.75 | 0.60 | 0.35 | broadcast | Broadcast EBU R128 (−23 LUFS / −2 dBTP) |
| Cinematic | 0.90 | 0.70 | 0.80 | cinematic | Cinema (−18 LUFS / −2 dBTP) |
| Social Media | 0.80 | 0.80 | 0.30 | social | Social (−14 LUFS / −1 dBTP) |
| Minimalist | 0.20 | 0.05 | 0.20 | natural | YouTube |

Presets are plain JSON in [`assets/presets/`](assets/presets) — edit or add your
own without touching code. Mastering targets are starting points, not a rule:
you can change target loudness and true-peak ceiling per project.

**Auto mode** approves every AI recommendation; **Director mode** marks
generated clips as `proposed` (shown with `?` on the timeline and listed in the
*Recommendations* tab / CLI `approve`) and only renders what you approve.

---

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design. In short:

```
app/core      shared project model, config, cache, presets, undo, ProjectManager
app/video     ffprobe, OpenCV scene detection + motion curve, frame sampling, heuristics
app/ai        optional OpenAI-compatible client (vision / LLM / STT) + prompts
app/audio     pure-NumPy DSP, BS.1770 loudness, voice chain, pitch, I/O, library, mixer
app/engines   video analyzer, transcript/emotion, music director, SFX selector,
              ambient designer, sound designer orchestration, quality control
app/timeline  clip/track operations (move, trim, split, duplicate, automation)
app/exporters Premiere package (final mix, stems, FCP7 XML, CSV, reports, manifest, zip)
app/ui        PySide6 desktop interface (panels, widgets, dialogs, workers)
app/cli.py    headless command line interface
```

Everything is stored in one JSON project file (`*.aadproj`). Video timing is
frame-accurate, audio processing is sample-accurate at 48 kHz.

---

## AI providers (optional)

The core pipeline works **fully offline**. For richer understanding connect any
OpenAI-compatible endpoint (OpenAI, Ollama, vLLM, LM Studio, OpenRouter…) for
vision, language-model and speech-to-text, or local `faster-whisper`. Keys are
never hard-coded: use `.env`/environment variables or the local config file
written by Settings. Caching (analysis, per-scene vision calls, LLM arc,
transcripts) keeps costs down. Details: [docs/AI_PROVIDERS.md](docs/AI_PROVIDERS.md).

---

## Audio library & licensing

Import your own music, SFX and ambience (files or folders). The library indexes
filename, category, duration, BPM estimate, energy, mood, loudness, format,
tags, licence and attribution in a local SQLite database
(`~/.ai_audio_director/library.sqlite`) and offers lexical-semantic search with
synonym expansion. **No music is ever downloaded**; licence/attribution fields
are preserved in the reports and `assets_licensing.json`.

---

## Premiere Pro export

`export` produces `Final_Mix/`, `Stems/` (A1 raw dialogue, A2 voice-processed,
A3 music, A4 SFX, A5 ambient, A6 cinematic + combined dialogue), `Assets/`,
`Timeline/<name>_premiere_timeline.xml` (FCP7 XML / xmeml v4 — the format Adobe
Premiere Pro imports via *File → Import*), `Automation/` CSV + ducking JSON,
`Reports/` and `README_EXPORT.md`. Gain, fades, automation and ducking are
baked into the stems; the final mix adds mastering gain + true-peak limiting.
Details, limitations and the UXP investigation: [docs/PREMIERE_EXPORT.md](docs/PREMIERE_EXPORT.md).

---

## Verification status

| Area | Status | Evidence |
|---|---|---|
| Audio engine (DSP, loudness, pitch, voice, library, mixer, mastering) | ✅ verified | 60+ unit/integration tests; LUFS/LRA/true-peak compared with FFmpeg `ebur128`; 7-preset render/QC matrix passes |
| Video analysis (offline heuristics) | ✅ verified on synthetic media | scene cuts exact on test videos, forest/city/office classification, caching, silent videos |
| Sound design engines + Director flow + regenerate | ✅ verified | tests + CLI runs |
| QC + Premiere package export | ✅ verified (structure) | package inspected: WAV 48 kHz/24-bit, stems, XML parses, referenced paths exist, zip |
| CLI end-to-end | ✅ verified | subprocess test: pipeline, render, qc, design, approve, export |
| AI providers (live API calls) | 🔌 mock-tested only | HTTP layer unit-tested with a fake server; real endpoints not called in CI |
| PySide6 desktop UI | 🖥 basic workflow **verified on macOS 14.7.1** (v0.2.1–v0.3.0, 4K H.264 footage); Windows UI run not yet verified | bugs found on the first real run were fixed (see CHANGELOG 0.2.1–0.3.0); backend calls used by the UI are tested headless |
| PyInstaller builds + GitHub Release workflow | ⚙️ first GitHub Actions run on v0.4.0: Tests ✅, Windows build ✅ (119 MB artifact), macOS job ❌ (no runner assigned) — macOS job made optional in v0.4.1 so release publishes without it; v0.4.2 adds the Inno Setup Windows installer; v0.4.3 adds the macOS `.dmg` + `.icns`/`.ico` icons; v0.4.4 adds FFmpeg frame-decoder fallbacks (6 tests) for packaged builds | `scripts/build_macos.sh`, `scripts/build_windows.ps1`, `scripts/build_windows_installer.ps1`, `scripts/make_icons.py`, `packaging/AI-Audio-Director.spec`, `packaging/windows_installer.iss`, `.github/workflows/release.yml`; see [docs/BUILD.md](docs/BUILD.md) |
| In-app updater (`app/core/updater.py`) | ✅ logic verified headless (13 tests); live GitHub round-trip not run in the sandbox | version compare, release parsing, zip-slip-safe apply, `.env`/`.venv` protection, config |
| Importing the XML into Adobe Premiere Pro | ⚠️ not verified in an automated test | follow [docs/PREMIERE_EXPORT.md](docs/PREMIERE_EXPORT.md) and report issues |

Automated tests: **130 tests** (`python -m unittest discover -s tests`), CI runs
them on Ubuntu with Python 3.10 and 3.12 (`.github/workflows/ci.yml`).

---

## Troubleshooting

Common fixes (FFmpeg not found, macOS Homebrew PATH, Qt Multimedia, API errors,
slow renders, Premiere relinking, cache reset…) are collected in
[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md). Quick checks:

```bash
python -m app.cli doctor        # FFmpeg, packages, providers, library
ffmpeg -version
```

Logs for the desktop app: `~/.ai_audio_director/logs/app.log`.

---

## Known limitations & roadmap

- UI runtime verification on Windows/macOS is the next milestone; screenshots
  will be added then.
- Not implemented: echo/reverb reduction, speaker diarization, embedding-based
  semantic search, musical structure segmentation.
- Heuristic (offline) scene/emotion analysis is colour/motion/speech-activity
  based and clearly labelled `heuristic`; use an AI vision model for reliable
  people/objects/actions.
- Long videos are processed in RAM (stems are float32 arrays); very long
  footage may need plenty of memory.
- See [docs/ROADMAP.md](docs/ROADMAP.md) for the stage-by-stage status.

## Contributing

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). Please never
commit `.env` files, API keys, private footage, copyrighted music, rendered
exports or caches.

## License & version

- License: [MIT](LICENSE) © 2026 AI Audio Director contributors.
- Demo assets generated by `scripts/generate_demo_assets.py`: CC0 1.0.
- Version: **0.5.0** — see [CHANGELOG.md](CHANGELOG.md).
