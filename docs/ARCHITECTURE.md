# Architecture

AI Audio Director is a modular Python application. Every engine works on one
shared project data structure (`app/core/models.py`), which is serialised to a
single human-readable JSON project file (`*.aadproj`). The desktop UI
(PySide6) and the CLI are thin layers on top of `ProjectManager`.

See [`images/architecture.svg`](images/architecture.svg) for the diagram.

## 1. Data flow

```
VIDEO ──► VideoAnalyzer ──► AnalysisResult (scenes, transcript, emotions, key moments, hints)
                │                       │
                ▼                       ▼
        cache/analysis, cache/ai_*   SoundDesigner  ◄── presets (assets/presets/*.json)
                                            │        ◄── AudioLibrary (SQLite, user assets)
                                            ▼
                                     SoundDesign (6 tracks, clips, ducking, voice, mastering)
                                            │
                                            ▼
                     AudioRenderer (mixer) ─► stems + pre-master mix + mastered final mix
                                            │
                                            ▼
                   QualityControl ─► Premiere package (final mix, stems, assets, XML, CSV, reports)
```

## 2. Modules

| Package | Responsibility | Key files |
|---|---|---|
| `app/core` | Shared dataclasses + JSON (de)serialisation; env/local config; file cache; preset loader; undo stack; `ProjectManager` orchestrating everything; CLI-independent | `models.py`, `config.py`, `cache.py`, `presets.py`, `undo.py`, `project_manager.py`, `util.py` |
| `app/video` | ffprobe → `VideoInfo`; OpenCV scene-cut detection + motion curve in one pass; frame sampling/thumbnails; local colour/motion features + heuristic environment classifier | `probe.py`, `scene_detector.py`, `features.py` |
| `app/ai` | OpenAI-compatible HTTP client (chat JSON with `response_format` fallback, multipart audio transcription), robust JSON extraction, prompts | `client.py`, `prompts.py` |
| `app/audio` | Pure-NumPy DSP (FFT-domain filters, STFT/ISTFT, limiter, fades, loop fill, automation, ducking curve); BS.1770-4 loudness + EBU 3342 LRA + 4× oversampled true peak; FFmpeg decoding + PCM WAV I/O; phase-vocoder pitch shift; voice enhancement chain; asset feature analysis + taxonomy; SQLite library; multitrack mixer/mastering | `dsp.py`, `loudness.py`, `io.py`, `pitch.py`, `voice_enhancer.py`, `asset_analysis.py`, `taxonomy.py`, `library.py`, `mixer.py` |
| `app/engines` | Video understanding orchestration; speech/transcript analysis; emotion heuristics; music director; SFX selector; ambient designer; sound-design orchestration + regeneration + settings; quality control | `video_analyzer.py`, `transcript_analyzer.py`, `emotion_analyzer.py`, `music_director.py`, `sfx_selector.py`, `ambient_designer.py`, `sound_designer.py`, `quality_control.py` |
| `app/timeline` | Timeline model operations (add/remove/duplicate/split clip, clamp, edits, track flags/automation, time↔frame/sample helpers) | `engine.py` |
| `app/exporters` | Premiere-ready package (final mix, stems, assets, xmeml FCP7 XML, automation CSV, ducking JSON, manifest, zip) and Markdown/JSON/CSV reports | `premiere.py`, `report.py` |
| `app/ui` | PySide6 desktop interface: theme, main window, left/center/bottom/right panels, video preview, waveform, timeline widget, dialogs, worker thread, audio preview | `theme.py`, `main_window.py`, `panels/*`, `widgets/*`, `dialogs/*` |
| `app/cli.py` | Headless command line (`doctor`, `analyze`, `design`, `approve`, `render`, `qc`, `export`, `pipeline`, `library-*`, `presets`) | `cli.py` |

## 3. Shared data model (`app/core/models.py`)

- **Project** — `video: VideoInfo`, `analysis: AnalysisResult | None`,
  `design: SoundDesign | None`, `exports`, timestamps, schema version.
- **VideoInfo** — path, duration, fps, width/height, codecs, audio stream info.
- **AnalysisResult** — `scenes: [Scene]`, `transcript: [TranscriptSegment]`,
  `speakers`, `summary`, `emotional_arc`, `key_moments`, `music_hints`,
  `sfx_hints`, `motion_curve`, `provider_info` (which providers were used,
  cached flag, AI errors).
- **Scene** — start/end (seconds) + start/end frame, description, location,
  environment, indoor, people/objects/actions/vehicles/nature/machines/events,
  emotion + confidence, mood, energy, importance, dialogue presence/density,
  `music_needed`, `sfx_moments`, features, thumbnail, `source`
  (`heuristic` | `ai-vision`).
- **SoundDesign** — `preset_id`, `mode` (`auto` | `director`),
  `tracks: [TrackInfo]` (6 fixed tracks with gain, mute, solo, automation),
  `clips: [AudioClip]`, `ducking: DuckingSettings`, `master: MasteringSettings`,
  `voice: VoiceSettings`, `notes`, `stats`.
- **AudioClip** — track, asset_id/source_path, name, `start`, `duration`,
  `in_point`, `gain_db`, `fade_in`, `fade_out`, `fade_curve`, `pitch_semitones`,
  `pan`, `loop`, `loop_crossfade`, `intensity`, `reason`, `role`,
  `sfx_category`, `source_kind` (`asset` | `video_audio` |
  `video_audio_processed`), `status` (`approved` | `proposed` | `rejected`),
  `enabled`, `locked`.

Tracks: **A1** Main Dialogue · **A2** Voice Processing · **A3** Background
Music · **A4** Sound Effects · **A5** Ambient Sound · **A6** Cinematic Layers.

## 4. Video understanding engine

`VideoAnalyzer.analyze(video, progress)`:

1. **Cache check** — key = analyzer version + video content fingerprint +
   provider identities (vision/LLM/STT). A hit returns the stored
   `AnalysisResult` with `provider_info.cached = true`.
2. **Scene detection + motion curve** (`scene_detector.analyze_visuals`) —
   one sequential OpenCV pass sampling ~4 frames/s: HSV histogram
   (Bhattacharyya) + normalised pixel difference → hard cuts (merged within
   `min_scene_seconds`), plus a 0..1 motion curve.
3. **Audio profile** — 16 kHz mono decode → 50 ms RMS + speech-band energy
   ratio → speech-activity heuristic per scene.
4. **Speech-to-text** (optional) — OpenAI-compatible Whisper API (audio
   extracted to 16 kHz WAV) or local `faster-whisper`; results cached.
   `refine_transcript` splits long segments into sentences, scores emphasis /
   key statements and lists speakers (currently a single default speaker).
5. **Per scene** — sample 3 frames (15/50/85 %), save thumbnail, compute local
   features (brightness, saturation, colourfulness, green/blue/warm/grey/dark
   ratios, edge density), aggregate; if a vision provider is configured call it
   with the JPEG frames + transcript text (per-scene cache keyed by frame hash
   + model); otherwise use offline heuristics (environment guess + description
   explicitly labelled as heuristic, emotion from text cues + colour/motion).
6. **LLM arc pass** (optional) — one call with scene summaries + transcript →
   summary, emotional arc, per-scene emotion/mood/importance/music_needed,
   key moments, music hints, SFX hints; cached by video hash + model.
7. **Finalise** — heuristic key moments/summary fallback, provider info.

Cost controls: frame sampling (3 frames/scene, resized JPEG), per-scene and
per-arc caches, whole-analysis cache, vision provider disabled after the first
error to avoid repeated failing calls.

## 5. Sound design engines

- **Music director** (`plan_music`) — per scene: skip when `music_needed` is
  false; moods = LLM hint mood + emotion→mood mapping (+ AI-vision mood);
  `library.search(kind="music", moods, energy_target)`; scene intensity scales
  with preset, hint intensity and scene importance; picks unused assets,
  longer assets for long scenes; places on A3 spanning the scene with equal
  power fade in/out (crossfades between scenes), `loop=True` with crossfade
  when the asset is shorter; gain from preset intensity; reason string.
- **SFX selector** (`plan_sfx`) — candidate sources scored: AI vision
  `sfx_moments`, LLM `sfx_hints`, scene transitions (whoosh placed with lead),
  motion peaks (density ≥ 0.5 presets), comedic accents for funny scenes,
  cinematic impact + riser on key moments (A6 when `cinematic_enabled`,
  skipped over dialogue at opening/ending). Budget = `max_sfx_per_minute`
  (minimum 3 for cinematic presets), 0.7 s spacing, per-category library
  search, asset reuse penalised; skips when no asset matches.
- **Ambient designer** (`plan_ambient`) — environment→keywords map, library
  search, looped A5 clip per scene with crossfading fades, gain from preset.
- **Voice** — preset selects a voice profile (`assets/presets/voice_presets.json`);
  `sync_dialogue_clips` keeps A1 raw (muted when enhancement is on) and A2
  processed (`source_kind = video_audio_processed`).
- **Orchestration** (`sound_designer.generate_sound_design`) — builds base
  design (tracks, dialogue clips, ducking, mastering, voice) + director clips;
  `mode="auto"` approves everything, `mode="director"` marks generated clips
  `proposed`. `regenerate_range(project, library, t0, t1, tracks, variant)`
  re-plans only the clips intersecting the range on the chosen tracks, rotating
  library candidates with `variant`. `apply_design_settings` updates preset,
  mode, voice, mastering and keeps dialogue clips in sync.

## 6. Audio engine details

- **DSP** — filters are frequency responses sampled on a 2×block FFT grid and
  applied by overlap-add convolution of the truncated impulse response
  (Butterworth HP/LP, RBJ peaking/shelf/notch, arbitrary combinations).
  STFT: periodic Hann, 1024/512, window-normalised ISTFT. Limiter: stereo-linked
  look-ahead peak limiter with O(n) sliding-min + causal moving average (guarantees
  |output| ≤ ceiling). Loop fill: equal-power crossfaded tiling.
- **Loudness** — ITU-R BS.1770-4 K-weighting (coefficients derived for any
  sample rate, verified against the 48 kHz reference values), 400 ms blocks /
  100 ms hop, −70 LUFS absolute gate and −10 LU relative gate; LRA per EBU
  Tech 3342 (3 s blocks, 1 s hop, −20 LU gate); true peak by 4× polyphase
  windowed-sinc oversampling (FFT convolution, boundaries zero-padded and
  excluded from measurement).
- **Voice chain** — clipping count → high-pass + detected 50/60 Hz notch
  (+2nd/3rd harmonics) → chunked STFT spectral noise reduction (noise profile
  = mean magnitude of quietest ~8 % frames) + de-esser (4.5–11 kHz energy
  share) → peaking EQ (low-mid cut, presence) → RMS-envelope compressor →
  dialogue-bus LUFS normalisation + safety limiter. Report with before/after
  loudness, noise floor, hum, clipping.
- **Pitch** — phase-vocoder time-stretch (`hs = round(hop × ratio)`) followed by
  linear resampling to the original length.
- **Mixer** (`AudioRenderer`) — decodes each source once (FFmpeg → float32
  stereo at master sample rate), trims/loops, pitch, pan, fades, clip gain,
  sums per track, applies track automation + gain; dialogue bus (audible
  A1/A2) keys the ducking curve for A3/A4/A5/A6 (`music_db`, `sfx_db`,
  `ambient_db`, `cinematic_db`, threshold, attack, release); audible stems
  (mute/solo) sum to the pre-master mix; mastering = high-pass → LUFS gain →
  true-peak limiter loop (re-limit with reduced ceiling until dBTP ≤ target)
  with up to two loudness refinement passes. Stems are post-fader /
  post-automation / post-ducking, pre-mastering.
- **Processed-dialogue cache** — `cache/voice/processed_<key>.npy`, key =
  SHA-256("voice-chain-v2", video content fingerprint, duration, voice
  settings).

## 7. Library & search

SQLite (`assets` table) with id, path, name, kind, category, duration, bpm,
mood, energy, tags JSON, sample rate/channels/bit depth, loudness, loopable,
licence, attribution, source, created_at, fingerprint, notes. Indexing decodes
up to 45 s and estimates loudness, energy (RMS + onset density), spectral
centroid and BPM (spectral-flux autocorrelation folded into 70–180 BPM, music
only), infers category/mood from filename tokens + taxonomy, defaults
`loopable` to true for ambience. Search score = weighted token matches on
name/tags/category/mood (with synonym expansion and joined bigrams), mood
matches, energy-target proximity, loopable bonus, duration penalties; assets
with zero score are dropped when criteria are given.

## 8. Presets

- `assets/presets/sound_design_presets.json` — 7 presets (music/sfx/ambient/
  cinematic enabled flags, intensities, voice_profile, transition_seconds,
  music_duck_db, ambient_duck_db, cinematic_duck_db, sfx_duck_db,
  max_sfx_per_minute, mastering_preset).
- `assets/presets/mastering_presets.json` — youtube, social_media, broadcast,
  podcast, cinema (target LUFS, true peak, sample rate, bit depth, high-pass,
  limiter).
- `assets/presets/voice_presets.json` — clean, natural, podcast, broadcast,
  cinematic, social, none.

## 9. Quality control (`engines/quality_control.py`)

Structural: missing video/asset, invalid timestamps, clip beyond timeline,
invalid fades, overlapping clips without crossfade, abrupt transitions on
music/ambient/cinematic clips, short/unnatural loops (asset < 0.6 s, loop seam
RMS difference > 15 dB), pending Director recommendations. Render-based:
A/V duration mismatch, silent mix, sample-peak clipping, true-peak excess,
loudness > 1.5 LU off target, dialogue masking (100 ms frames where sustained
dialogue is within 6 dB of the combined beds). Severity `error` makes the
status `FAIL`; `warning` → `PASS WITH WARNINGS`; otherwise `PASS`.

## 10. Caching

`CacheManager` stores JSON/text/binary files under `<AAD_HOME>/cache/`:
`analysis/` (whole analysis), `ai_scene/` (per-scene vision), `ai_arc/` (LLM
pass), `transcript/`, `stt_audio/` (16 kHz WAV for transcription), `thumbs/`
(scene thumbnails), `voice/` (processed dialogue `.npy`), `preview/` (rendered
preview mixes/videos, old ones cleaned up best-effort). Delete the folder to
reset; nothing in the cache is required.

## 11. Accuracy & determinism

- Video references: frames via `time_to_frame(seconds, fps)`; audio:
  `time_to_samples(seconds, sample_rate)`.
- All internal audio is float32 stereo at the master sample rate (48 kHz
  default); WAV export supports 16/24/32-bit PCM.
- Design generation is deterministic for a given analysis, library and variant
  (library results are sorted; `variant` rotates candidates on regeneration).
- `python -m app.cli doctor` prints the environment (FFmpeg, packages,
  providers, library stats).

## 12. Extension points

- New preset → JSON only.
- New AI provider → add a client next to `OpenAICompatibleClient`, register in
  config/analyzer; keep calls cached.
- New director rule → `app/engines/*` + tests in `tests/test_design.py`.
- New QC check → `quality_control.py` + tests in `tests/test_export_qc.py`.
- New exporter → `app/exporters/`, reuse `RenderResult` stems/mix.
