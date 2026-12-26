# Troubleshooting

First stop: `python -m app.cli doctor` — it prints FFmpeg status, installed
packages, AI provider status and library stats.

## FFmpeg / FFprobe

| Symptom | Fix |
|---|---|
| `Executable not found: ffmpeg` or "FFmpeg: MISSING" in `doctor` | Install FFmpeg and make sure `ffmpeg -version` works in a new terminal. Windows: `winget install Gyan.FFmpeg` (or download from ffmpeg.org and add `bin` to PATH). macOS: `brew install ffmpeg`. Linux: `sudo apt-get install ffmpeg`. |
| Works in Terminal, not when launching the GUI from Finder/dock (macOS) | GUI apps don't inherit the shell PATH. Open **Settings → Paths & Data** and set `/opt/homebrew/bin/ffmpeg` and `/opt/homebrew/bin/ffprobe`, or set `AAD_FFMPEG` / `AAD_FFPROBE`. |
| FFmpeg installed in a custom folder (Windows) | Set `AAD_FFMPEG=C:\ffmpeg\bin\ffmpeg.exe` and `AAD_FFPROBE=C:\ffmpeg\bin\ffprobe.exe` (or use Settings). |

## Python / packages

| Symptom | Fix |
|---|---|
| `No module named 'PySide6'` when running `python -m app.main` | `pip install -r requirements.txt` in the activated virtual environment. Use Python 3.10–3.12 (64-bit). |
| `No module named 'cv2'` | `pip install -r requirements.txt` (opencv-python). On a headless server use `opencv-python-headless` and only the CLI/tests. |
| `python -m app.main` says PySide6 is required | You are probably in the wrong environment (system Python vs `.venv`). Activate the venv first. |
| pip cannot build PySide6 / OpenCV on an old macOS | PySide6 ≥ 6.6 needs macOS 11+; use a newer Python/macOS or pin an older PySide6 in `requirements.txt`. |

## Desktop UI

| Symptom | Fix |
|---|---|
| Video preview area shows "Video preview needs Qt Multimedia" | QtMultimedia/QtMultimediaWidgets could not be imported (rare, broken PySide6 install). Reinstall PySide6; analysis/design/export still work via the CLI. |
| Preview video has no sound | Check the system output device; the preview player volume is fixed at 90 %. Click in the preview to unmute if muted in the OS mixer. |
| A long task seems frozen | Progress is shown in the status bar; analysis, rendering and export run in a background thread. Buttons are disabled until the task finishes. |
| App won't close | A background task is running; wait for it to finish. |
| Where are the logs? | `~/.ai_audio_director/logs/app.log` (Windows: `C:\Users\<you>\.ai_audio_director\logs\app.log`). |

## AI providers

| Symptom | Fix |
|---|---|
| "Vision provider error: HTTP 401…" in the report's provider info | Wrong/missing API key or base URL. Fix it in Settings or `.env`; the analysis falls back to heuristics automatically. |
| HTTP 400 mentioning `response_format` | Handled automatically (retried without `response_format`); if it still fails, the server/model may not support JSON mode — try another model. |
| `faster-whisper is not installed` | `pip install -r requirements-optional.txt`. First transcription downloads the model (needs internet). |
| Analysis still says `mode: heuristic` | No provider is configured/available. Check `python -m app.cli doctor` → "AI providers". |
| Re-running analysis is instant and says cached | Results are cached by video fingerprint + provider settings. Delete `~/.ai_audio_director/cache/analysis` (or the whole `cache` folder) to force a fresh run. |

## Audio / rendering

| Symptom | Fix |
|---|---|
| QC `loudness_off_target` warning | Heavy limiting or a very dynamic mix can keep the integrated loudness away from the target. Lower the target, raise the true-peak ceiling, or reduce peaks in the source. |
| QC `dialogue_masking` warning | Beds are within 6 dB of sustained dialogue. Lower music/SFX/ambient levels or deepen the ducking (preset JSON `music_duck_db`, `sfx_duck_db`, `ambient_duck_db`). |
| QC `missing_asset` error | A library file was moved/deleted. Replace the clip's asset in the right panel (or re-index the folder), or undo the clip. |
| Director mode export is mostly silent / only dialogue | Proposed clips are not rendered. Approve them first: UI *Recommendations → Apply Decisions*, or `python -m app.cli approve project.aadproj --all`. |
| Render is slow / memory heavy on long videos | The engine keeps stems as float32 arrays in RAM (roughly 45 MB per minute per stereo track). Close other apps; split very long videos or use a machine with more RAM. |
| Stale voice processing after replacing a video file | Fixed in 0.1.0 (cache keyed by video content). If you upgraded from an older checkout, delete `~/.ai_audio_director/cache/voice`. |
| Replaced video but analysis didn't change | Analysis is cached by the file's content fingerprint (size + first/last 4 MB). If you edited the middle of a large file and kept size/ends identical, delete `~/.ai_audio_director/cache/analysis`. |

## Library

| Symptom | Fix |
|---|---|
| Search returns nothing | Check the kind tab (Music/SFX/Ambient) and that files were indexed (`library-list`). Queries are matched against filename, tags, category and mood with synonym expansion. |
| Wrong category/mood/BPM for an asset | Auto-inference is heuristic. Override with `library-set <id> --category … --mood … --tags …` (or re-import with tags). |
| "No music assets in the library" note in the report | Import your own licensed music into the Music tab / `library-index FOLDER --kind music`. |
| Reset the library | Close the app and delete `~/.ai_audio_director/library.sqlite`, then re-index. |

## Premiere export

| Symptom | Fix |
|---|---|
| Premiere asks to locate media after import | The XML references absolute paths. Relink to `Stems/*.wav` and the original video, or keep the package folder in place. |
| Volume automation not in the timeline | Expected: automation is baked into the stems (FCP7 XML automation transfer is unreliable). Use `Automation/*.csv` for manual recreation. |
| "File format not supported" when importing | Make sure you import the `.xml` (FCP7 xmeml), not an `.fcpxml` file. |

## Tests / CI

| Symptom | Fix |
|---|---|
| Tests fail at video creation | OpenCV's `VideoWriter` (mp4v) or FFmpeg is missing. Install FFmpeg; use a full `opencv-python` / `opencv-python-headless` build with FFmpeg support. |
| `ModuleNotFoundError: helpers` | Run from the repository root: `python -m unittest discover -s tests` (or `pytest` from the root). |
