# Contributing to AI Audio Director

Thanks for your interest in improving AI Audio Director! This document
explains how to set up a development environment, the project conventions and
what a good pull request looks like.

## Development setup

```bash
# 1. Clone your fork
git clone https://github.com/<you>/AI-AUDIO-DIRECTOR.git
cd AI-AUDIO-DIRECTOR

# 2. Create a virtual environment (Python 3.10 - 3.12)
python -m venv .venv
# Windows:  .venv\Scripts\activate
source .venv/bin/activate

# 3. Install runtime + dev dependencies (FFmpeg must be installed separately)
pip install -r requirements.txt -r requirements-dev.txt

# 4. Optional: run the demo pipeline
python scripts/generate_demo_assets.py --out demo_library --index
python scripts/generate_demo_video.py --out demo.mp4
python -m app.cli pipeline demo.mp4 --out exports --preset cinematic
```

Run the desktop app with `python -m app.main` and the CLI with `python -m app.cli --help`.

## Running the tests

```bash
python -m unittest discover -s tests -v      # no PySide6 needed (headless)
# or, if pytest is installed:
pytest
```

The suite generates its own synthetic media with FFmpeg/OpenCV and needs no
network access or API keys. Please keep it that way: new features should come
with tests that run offline.

## Project layout

| Path | Purpose |
|---|---|
| `app/core/` | Shared data model, config, cache, presets, undo, `ProjectManager` |
| `app/audio/` | DSP, loudness, voice chain, pitch, I/O, library, mixer |
| `app/video/` | ffprobe, scene detection, frame sampling, local features |
| `app/ai/` | OpenAI-compatible client and prompts (optional providers) |
| `app/engines/` | Analysis, directors (music/SFX/ambient), QC |
| `app/timeline/` | Timeline model operations |
| `app/exporters/` | Premiere package, reports |
| `app/ui/` | PySide6 desktop interface (panels, widgets, dialogs) |
| `assets/presets/` | JSON presets (sound design, mastering, voice) |
| `scripts/` | Demo generators |
| `tests/` | Automated tests (`tests/helpers.py` builds synthetic media) |
| `docs/` | Architecture, usage, AI providers, export, troubleshooting, roadmap |

## Design rules

1. **Shared data model** – every engine reads/writes the dataclasses in
   `app/core/models.py`; keep them JSON-serialisable.
2. **No hidden network calls** – AI features are opt-in providers; the core
   pipeline must keep working fully offline.
3. **Never download or bundle copyrighted media**; only user-imported assets
   and procedurally generated CC0 demo assets are allowed.
4. **Honest status** – if something is implemented but not verified on a real
   platform, say so in docs/CHANGELOG instead of claiming it works.
5. **Pure NumPy/FFmpeg audio core** – avoid adding heavy hard dependencies;
   optional integrations must import lazily and degrade gracefully.
6. **Time accuracy** – video references use frames (`time_to_frame`), audio
   processing uses samples (`time_to_samples`).

## Adding things

- **A preset**: edit `assets/presets/sound_design_presets.json` (fields are
  documented in `docs/USAGE.md`); no code change needed.
- **An AI provider**: implement the same request shape in `app/ai/client.py`
  or add a provider class next to `OpenAICompatibleClient`, wire it in
  `app/core/config.py` and `app/engines/video_analyzer.py` /
  `transcript_analyzer.py`. Cache calls with `CacheManager`.
- **A sound-design rule**: add it to the relevant director in
  `app/engines/` and cover it in `tests/test_design.py`.
- **A QC check**: add it in `app/engines/quality_control.py` and test both the
  clean case and a deliberately broken case in `tests/test_export_qc.py`.

## Commits and pull requests

- Use meaningful, imperative commit messages (Conventional Commits style is
  appreciated: `feat(engine): ...`, `fix(mixer): ...`, `docs: ...`).
- Keep pull requests focused; update `CHANGELOG.md` and docs when behaviour
  changes.
- Make sure `python -m unittest discover -s tests` passes and all Python files
  compile (`python -m compileall -q app scripts tests`).
- **Never commit** `.env` files, API keys, private footage, copyrighted audio,
  rendered exports, caches or virtual environments (`.gitignore` covers them).
- Do not force-push shared branches or rewrite public history.

## Reporting issues

Please include: OS + Python version, FFmpeg version (`ffmpeg -version`),
the command or UI steps, the traceback/log (`~/.ai_audio_director/logs/app.log`
for the GUI), and whether AI providers were configured.
