# Roadmap & status

Version **0.1.0**. This page maps the original 11-stage plan to the current
repository and lists what is verified, what is implemented but not yet
runtime-verified, and what is deliberately left for later.

## Stage status

| Stage | Scope | Status | Evidence / notes |
|---|---|---|---|
| 1 | Video import & playback | Engine ✅ · UI 🖥 unverified | `video/probe.py` tested; UI preview (`QMediaPlayer` + `QVideoWidget`) implemented, never run on a real display. |
| 2 | Scene detection & AI video analysis | ✅ verified (offline) · 🔌 live AI mock-tested | OpenCV cuts/motion/thumbnails, heuristic classification, caching; vision provider client tested with mocked HTTP only. |
| 3 | Transcript & emotional analysis | ✅ verified (logic) · 🔌 STT live unverified | Sentence split, key statements, heuristic emotions, LLM pass application + cache (fake client); real Whisper API / faster-whisper not exercised. |
| 4 | Music selection & placement | ✅ verified | Director + library search + 7 presets + regenerate + Director mode. |
| 5 | Sound effect selection & placement | ✅ verified | Candidates, budget, spacing, cinematic layers; all 7 presets QC PASS. |
| 6 | Ambient sound design | ✅ verified | Environment mapping, loops, crossfades. |
| 7 | Voice enhancement | ✅ verified (chain + preview API) | Hum/denoise/EQ/compressor/de-ess/normalise tests; UI before/after buttons unverified. |
| 8 | Audio mixing & mastering | ✅ verified | LUFS/true-peak vs FFmpeg, ducking, solo/mute, 7-preset matrix. |
| 9 | Multitrack timeline | Model ✅ · UI 🖥 unverified | `timeline/engine.py` + undo tested; `TimelineWidget` drag/trim/paint implemented, not run. |
| 10 | Premiere Pro export | ✅ package verified · ⚠️ Premiere import not verified | Final mix, stems, assets, FCP7 XML (parsed, paths checked), CSV, reports, zip. |
| 11 | Automated testing & GitHub docs | ✅ done | 88 tests, CI workflow, README/docs/LICENSE/CHANGELOG/CONTRIBUTING. |

Legend: ✅ verified by automated tests and/or real CLI runs in the Linux
sandbox · 🖥 implemented, runtime verification pending on Windows/macOS · 🔌
optional provider, mock-tested only · ⚠️ needs manual verification.

## Known limitations (0.1.0)

- **Desktop UI not yet run** on a real Qt display (PySide6 unavailable in the
  development sandbox). First-run smoke test on Windows/macOS is the top
  priority; expect small fixes.
- **Live AI providers** untested against real endpoints.
- **Premiere import** of the generated XML untested in Adobe Premiere Pro.
- **Voice**: echo/reverb reduction not implemented; no speaker diarization
  (transcripts default to "Speaker 1").
- **Library search** is lexical-semantic (synonyms, metadata) — no embeddings.
- **Music analysis** is limited to duration, loudness, energy, spectral
  centroid and BPM estimate; no structural segmentation (intro/verse/chorus).
- **Heuristics** (environment/emotion/dialogue presence) are colour/motion/
  speech-band based and labelled `heuristic`; accuracy on real footage is not
  benchmarked.
- **Long videos** are processed in RAM (float32 stems); no streaming.
- **macOS**: shortcut labels use `Ctrl` rather than `Cmd`; Homebrew FFmpeg may
  need to be configured in Settings when launching from Finder.

## Next steps (priority order)

1. First real run of the desktop app on Windows and macOS: fix runtime issues,
   add screenshots to `docs/images/`.
2. Live verification of the AI provider paths with a real key / local Ollama /
   faster-whisper; document recommended models.
3. Import the exported XML into Adobe Premiere Pro (several versions), fix any
   xmeml incompatibilities; document results here.
4. Optional spec gaps: de-reverb, speaker diarization, embedding-based search,
   musical structure analysis.
5. Robustness: streaming/memory optimisation for long videos, heuristic
   calibration on real footage, pytest in CI (currently unittest), macOS
   `Cmd` shortcuts.
6. Later ideas: UXP panel for Premiere, batch processing, additional
   exporters (OTIO/AAF), subtitle export.
