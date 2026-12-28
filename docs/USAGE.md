# Usage Guide

This guide covers the desktop workflow, the full CLI reference, presets,
editing, regeneration and the export outputs.

> Reminder: the CLI and the engine are verified headless; the PySide6 desktop
> UI is implemented but needs its first real run on your Windows/macOS machine
> (see the Verification status section in the README).

> **UI note (v0.2.0):** the desktop UI was simplified — the timeline is now a read-only
> overview (click a clip to select it), editing is done in the clip table + right panel,
> original video audio has its own control group, and scene/plan/report texts are Vietnamese.
> Director mode, section regenerate and undo exist only in the engine/CLI. The GUI section
> below describes the 0.1.0 layout; see CHANGELOG.md for the exact v0.2 changes.
>
> **UI note (v0.3.0):** the timeline is interactive again in a simple way — drag a clip
> body to move it, drag its left/right edge to shorten/extend it (A1–A6); the video
> preview shows OpenCV-decoded frames with WAV audio (OpenCV + Qt audio only); every
> preview can be stopped (■ Dừng phát); the properties panel fits its width.
>
> **UI note (v0.4.7):** the app opens on a **start page** listing saved/recent
> projects (recent ones first, then the other `.aadproj` files in
> `~/.ai_audio_director/projects`). Click **＋ Dự án mới** or open a project
> (double-click / **Mở dự án đã chọn** / **Mở dự án khác…**) to enter the editor;
> the **Trang dự án** toolbar button returns to the start page (it asks to save
> unsaved changes). In **Export Package…** you can tick “Xuất luôn video hoàn
> chỉnh”, choose 480p / 720p / 1080p / 1440p / 2160p (4K) and drag the bitrate
> slider from 10 to 80 Mbps.
>
> **UI note (v0.5.0):** **every SFX is synthesised by code from the context** —
> the Audio Library is no longer searched for SFX (it is still used for music A3
> and ambience A5). Recipes: whoosh/swipe/riser, impact/boom/hit,
> pop/click/boing/chime/glitch, thud, suspense/swell. Clips on A4/A6 are named
> “<recipe> (tự tổng hợp)”, cached in `~/.ai_audio_director/generated/sfx/` and
> copied to `Assets/` on export. SFX placement is denser (emotion changes,
> transcript emphasis, motion peaks, ×2 budget, rhythm-fill accents) and never
> overlaps on the same track. Preview after edits swaps only the mix WAV (no
> video reload); stem caching makes re-renders much faster; you can press & drag
> the playhead anywhere on the timeline.

## 1. Desktop application

Start: `python -m app.main` (optionally pass a `.aadproj` file to open it).

### Layout

| Area | Contents |
|---|---|
| **Left panel** | Video info + **Import Video…**, **Analyze Video**, **Generate Sound Design**; library tabs **Music / SFX / Ambient** with search box, asset list (double-click = add at playhead), **Import…**, **Index folder…**, **Add to timeline**, **▶ preview**. |
| **Centre panel** | Video preview (play/pause/stop, scrub, timecode, mode label); tabs: **Scenes** (thumbnail, start/end, environment, emotion, mood, importance, description — click a row to seek), **Recommendations** (tick/untick clips, Approve All, Reject All, Apply Decisions), **Report** (Design Report / QC Report, Markdown). |
| **Bottom panel** | Multitrack **timeline** (A1–A6), track preview combo + **Preview Track**, zoom slider, horizontal scrollbar, **waveform strip** of the rendered mix / previewed track with playhead. |
| **Right panel** | **Clip** properties: start, duration, source in-point, volume, fade in/out, intensity, pitch (semitones), loop; Apply Changes, Preview Clip, Replace Asset…, Delete, Regenerate Section. **Sound Design**: preset, mode (Auto/Director), mastering preset, target loudness, true-peak ceiling, voice enhancement checkbox, Apply Settings to Design, Voice: Before / After. |
| **Status bar** | Task progress bar, status messages, provider indicators (Vision / LLM / STT configured or off). |

### Workflow

1. **Import Video…** (`Ctrl+I`). The original video loads in the preview; the
   project takes the video's file name.
2. **Analyze Video** (`F5`). Runs scene detection, visual analysis, speech
   recognition (if configured), emotion analysis, caching. Results fill the
   *Scenes* tab and the *Report* tab. Without AI providers the analysis mode is
   `heuristic` (offline).
3. Choose **Preset** and **Mode** in the right panel, then **Generate Sound
   Design** (`F6`). Every SFX is synthesised by code from the context (see the
   v0.5.0 note above); the library is used only for music and ambience.
   - *Auto mode*: all generated clips are approved.
   - *Director mode*: generated clips are `proposed` (dashed border + `?` on the
     timeline). Open the **Recommendations** tab, tick what you want and press
     **Apply Decisions** (unticked proposed clips become `rejected` and are not
     rendered).
4. **Render Preview** (`F7`). Renders the mix, runs quality control, muxes a
   preview MP4 (original video + mixed audio, AAC), plays it in the preview,
   fills the waveform strip and switches the Report tab to the QC report.
5. **Export Package…** (`Ctrl+E`). Choose the output folder and what to
   include (stems, copied assets, Premiere XML, reports, zip, QC). Tick
   **“Xuất luôn video hoàn chỉnh”** to also encode the final MP4 (original
   picture + mastered mix): pick a resolution (480p / 720p / 1080p / 1440p /
   2160p 4K) and drag the bitrate slider (10–80 Mbps, default 1080p · 12 Mbps);
   the dialog shows the estimated file size. The result is written to
   `Final_Video/<name>_<res>_<N>Mbps.mp4` (H.264 + AAC 320 kbps, 48 kHz).
   A new `<project>_Premiere_Package` folder is always created; existing
   packages are never overwritten.

### Timeline controls

- **Select**: click a clip (properties appear in the right panel).
- **Move**: drag a clip horizontally (clamped to the video duration).
- **Trim**: drag the left/right edge (left trim also adjusts the source
  in-point).
- **Zoom**: `Ctrl` + mouse wheel, or the Zoom slider. **Scroll**: mouse wheel or
  scrollbar.
- **Seek**: press & drag anywhere on the timeline (ruler, playhead line, clips
  or empty area); clicking a scene row or the preview slider also seeks.
- **Mute / Solo**: the **M** / **S** buttons in each track header. **M** on **A1 or
  A2** mutes/unmutes the video's original voice as a group (both tracks) — a red
  **M** means the track is off; **S** plays only that track. After Generate (and
  when reopening a project with a design) the preview shows frames silently until
  the mix is rendered, then Play plays the mix WAV, never the original camera audio.
- **Context menu** (right-click a clip): Preview clip · Split at playhead ·
  Duplicate · Replace asset… · Delete clip. `Delete` key removes the selected
  clip; double-click previews it.
- Every edit is undoable with `Ctrl+Z` (`Ctrl+Y` redo).
- **Fade curves** are drawn on clips as diagonal lines; looped clips show `↻`.

### Regenerate a section

Select a clip (or move the playhead into a scene) and press **Regenerate
Section**: the scene (or clip range) is re-planned for the selected clip's
track (or all generated tracks when nothing is selected) with the next library
candidates (`variant`), leaving other tracks/scenes untouched. In Director
mode the regenerated clips are `proposed` again.

### Shortcuts

| Action | Shortcut |
|---|---|
| New / Open / Save / Save As | `Ctrl+N` / `Ctrl+O` / `Ctrl+S` / `Ctrl+Shift+S` |
| Import Video | `Ctrl+I` |
| Analyze Video | `F5` |
| Generate Sound Design | `F6` |
| Render Preview | `F7` |
| Export Package | `Ctrl+E` |
| Undo / Redo | `Ctrl+Z` / `Ctrl+Y` |
| Settings | `Ctrl+,` |
| Quit | `Ctrl+Q` |

*(On macOS Qt maps `Ctrl` to the Control key; Command-key shortcuts can be
added in a future polish pass.)*

### Settings dialog

- **AI Providers** — Vision, Language Model, Speech-to-Text: provider
  (`None` / `OpenAI-compatible API`, plus `faster-whisper` for STT), base URL,
  model, API key, live status label. `faster-whisper` model size/device/compute
  type.
- **Paths & Data** — FFmpeg/FFprobe executables; read-only paths of the library
  database, cache directory and local config file.
- Save writes the local config file (`~/.ai_audio_director/config.json`,
  owner-only permissions on POSIX). Environment variables override it.

### Voice preview

**Voice: Before** plays the first 30 s of the original camera audio; **Voice:
After** runs the voice-enhancement chain with the current profile and plays
the result. The status bar shows loudness and noise-floor changes.

---

## 2. Command line interface

Run `python -m app.cli --help` or `python -m app.cli <command> --help`.

| Command | Purpose |
|---|---|
| `doctor` | Print FFmpeg, Python packages, AI provider status, library stats. |
| `analyze VIDEO [--project FILE] [--no-ai]` | Analyse a video; optionally save a project. |
| `design PROJECT [--preset ID] [--mode auto\|director] [--no-analyze] [--no-ai]` | Generate the sound design (auto-analyses if the project has no analysis). Prints clip ids; Director mode reminds you to approve. |
| `approve PROJECT [--all] [--approve ID1,ID2] [--reject ID3]` | Apply Director-mode decisions. `--all` approves every proposed clip. |
| `render PROJECT --out mix.wav [--bit-depth 16\|24\|32]` | Render the mastered final mix. |
| `qc PROJECT [--json] [--no-render]` | Run quality control (exit code 2 if there are errors). |
| `export PROJECT --out DIR [--zip] [--no-stems] [--no-assets] [--no-xml] [--no-qc]` | Export the Premiere-ready package. Warns when proposed clips would be skipped. |
| `pipeline VIDEO --out DIR [--preset ID] [--mode auto\|director] [--approve-all] [--zip] [--no-ai] [--name NAME]` | One-shot analyze → design → export; saves `<name>.aadproj`. In Director mode it stops after design unless `--approve-all`. |
| `library-index FOLDER --kind music\|sfx\|ambient [--category C] [--tags a,b] [--license L] [--attribution A] [--no-recursive] [--loopable/--no-loopable] [--no-analyze]` | Index a folder into the library. |
| `library-list [--kind K]` | List indexed assets. |
| `library-search QUERY… [--kind K] [--moods a,b] [--energy 0..1] [--limit N]` | Search assets. |
| `library-set ASSET_ID [--name] [--category] [--mood] [--tags] [--energy] [--loopable/--no-loopable] [--license] [--attribution]` | Update asset metadata. |
| `presets [--what design\|mastering\|voice\|all]` | List presets. |

Global: `--version`, `--help`. Most pipeline commands accept `--quiet` to hide
progress lines. Exit codes: `0` success, `2` handled error (message on stderr).

### Examples

```bash
# Director-mode workflow from the terminal
python -m app.cli design demo.aadproj --preset cinematic --mode director
#   ... prints clip ids like: A4 cl_1a2b3c4d5e6f  3.44– 5.04s proposed ...
python -m app.cli approve demo.aadproj --reject cl_1a2b3c4d5e6f
python -m app.cli approve demo.aadproj --all
python -m app.cli export demo.aadproj --out exports --zip

# Director pipeline accepting everything automatically
python -m app.cli pipeline demo.mp4 --out exports --preset documentary --mode director --approve-all
```

---

## 3. Presets

### Sound design presets (`assets/presets/sound_design_presets.json`)

| id | Name | Music | SFX | Ambience | Cinematic layers | Voice | Transition | Max SFX/min | Mastering |
|---|---|---|---|---|---|---|---|---|---|
| `youtube_education` | YouTube Education | 0.45 | 0.20 | 0.25 | off | clean | 0.6 s | 1.5 | youtube |
| `documentary` | Documentary | 0.55 | 0.30 | 0.70 | off | natural | 1.2 s | 2.0 | youtube |
| `podcast` | Podcast | 0.25 | 0.10 | 0.15 | off | podcast | 1.0 s | 0.5 | podcast |
| `commercial` | Commercial | 0.75 | 0.60 | 0.35 | on | broadcast | 0.4 s | 4.0 | broadcast |
| `cinematic` | Cinematic | 0.90 | 0.70 | 0.80 | on | cinematic | 2.0 s | 3.5 | cinema |
| `social_media` | Social Media | 0.80 | 0.80 | 0.30 | on | social | 0.3 s | 5.0 | social_media |
| `minimalist` | Minimalist | 0.20 | 0.05 | 0.20 | off | natural | 1.5 s | 0.5 | youtube |

Ducking defaults: music −9…−16 dB (preset `music_duck_db`), ambience −5…−8 dB,
SFX −4 dB, cinematic layers −4 dB (cinematic/social) / −3 dB (commercial) / 0 dB
otherwise, while dialogue RMS is above −45 dBFS (attack 0.08 s, release 0.35 s).
SFX budget per video = `ceil(duration_minutes × max_sfx_per_minute)` with a
minimum of 3 for cinematic presets, 1 otherwise; minimum 0.7 s between effects.

### Mastering presets (`assets/presets/mastering_presets.json`)

| id | Target | True peak | Notes |
|---|---|---|---|
| `youtube` | −14 LUFS | −1 dBTP | optional starting point for online video — not a blind rule |
| `social_media` | −14 LUFS | −1 dBTP | phone-first delivery |
| `broadcast` | −23 LUFS | −2 dBTP | EBU R128 |
| `podcast` | −16 LUFS | −1.5 dBTP | speech-focused |
| `cinema` | −18 LUFS | −2 dBTP | wider dynamics |

All values can be overridden per project (right panel / `apply_design_settings`).

### Voice profiles (`assets/presets/voice_presets.json`)

`clean` (YouTube Education), `natural` (Documentary/Minimalist), `podcast`,
`broadcast` (Commercial), `cinematic`, `social` (Social Media), `none`.
Each profile sets denoise strength, hum removal, EQ presence/low-mid cut,
compressor ratio/threshold, de-esser strength, dialogue-bus target LUFS and
high-pass frequency.

---

## 4. Outputs

| Path | What |
|---|---|
| `*.aadproj` | Project file (JSON): video info, analysis, design, export history. |
| `~/.ai_audio_director/library.sqlite` | Audio library (metadata, tags, licence). |
| `~/.ai_audio_director/cache/` | Analysis, AI, transcript, thumbnails, processed-dialogue and preview caches (safe to delete). |
| `~/.ai_audio_director/logs/app.log` | Desktop application log. |
| `~/.ai_audio_director/generated/sfx/` | SFX WAVs synthesised by code from context (48 kHz stereo 24-bit); safe to keep, regenerated if deleted and SFX are generated again. |
| `<out>/<name>_Premiere_Package/` | Export package (see `docs/PREMIERE_EXPORT.md`). |

The export package contains: `Final_Mix/<name>_final_mix.wav`,
`Final_Video/<name>_<res>_<N>Mbps.mp4` (only when “Xuất luôn video hoàn chỉnh”
is ticked; otherwise the folder is empty),
`Stems/A1_dialogue_raw.wav`, `A2_voice_processed.wav`, `A3_music.wav`,
`A4_sfx.wav`, `A5_ambient.wav`, `A6_cinematic.wav` (when present),
`Dialogue_active_mix.wav`, `Assets/…`, `Timeline/<name>_premiere_timeline.xml`,
`Automation/*.csv` + `ducking_settings.json`, `Reports/sound_design_report.md`
+ `.json`, `qc_report.md`, `clips.csv`, `loudness_report.json`,
`assets_licensing.json`, `README_EXPORT.md`, `export_manifest.json`.

---

## 5. Quality control interpretation

| Code | Severity | Meaning |
|---|---|---|
| `missing_media`, `missing_asset` | error | referenced video/audio file not found |
| `invalid_timestamp`, `invalid_fade`, `exceeds_timeline` | error/warning | clip timing problems |
| `overlap_no_crossfade` | warning | overlapping clips on one track without matching fades |
| `abrupt_transition` | warning | music/ambient/cinematic clip starts/ends with no fade |
| `short_loop`, `unnatural_loop` | info/warning | loop too short or loop seam mismatch > 15 dB |
| `pending_recommendations` | info | Director-mode clips awaiting approval (not rendered) |
| `av_sync` | error | rendered duration differs from video duration |
| `silent_mix`, `clipping`, `excessive_peak`, `loudness_off_target` | warning/error | mastering problems |
| `dialogue_masking` | warning | beds within 6 dB of sustained dialogue |

`PASS` = no errors/warnings; `PASS WITH WARNINGS`; `FAIL` = at least one error.
