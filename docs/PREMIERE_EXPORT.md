# Premiere Pro Export

`export` (CLI) / **Export Package…** (UI) writes one self-contained folder
(`<project>_Premiere_Package`, never overwriting an existing one) and,
optionally, a `.zip` archive.

## 1. Package contents

| Path | Description |
|---|---|
| `Final_Mix/<name>_final_mix.wav` | Mastered stereo mix, 48 kHz / 24-bit PCM (bit depth configurable 16/24/32). |
| `Final_Video/<name>_<res>_<N>Mbps.mp4` | Optional final video (UI option “Xuất luôn video hoàn chỉnh”): original picture re-encoded to 480p/720p/1080p/1440p/2160p with the selected 10–80 Mbps H.264 bitrate, plus the mastered mix as AAC 320 kbps 48 kHz stereo. The folder is empty when the option is off. |
| `Stems/A1_dialogue_raw.wav` | Original camera audio (dialogue bus when voice enhancement is off; reference otherwise). |
| `Stems/A2_voice_processed.wav` | Voice-enhanced dialogue bus (when voice enhancement is on). |
| `Stems/A3_music.wav`, `A4_sfx.wav`, `A5_ambient.wav`, `A6_cinematic.wav` | Per-track stems (only tracks with content). |
| `Stems/Dialogue_active_mix.wav` | Sum of the audible dialogue tracks (A1 or A2, respecting mute/solo). |
| `Assets/NN_<original name>` | Copies of the source audio assets used in the design, including SFX synthesised by code (`sfx_<recipe>_<seed>.wav`, licence “Tự tổng hợp bằng code”) — your originals are untouched. |
| `Timeline/<name>_premiere_timeline.xml` | FCP7 XML (xmeml v4) sequence: original video + one audio track per stem, all aligned at 00:00:00:00. |
| `Automation/A1…A6_volume_automation.csv` | Informational volume-automation points per track (`time_seconds,gain_db`, header comments with track gain/mute/solo). |
| `Automation/ducking_settings.json` | Ducking parameters (music/ambient/SFX/cinematic dB, threshold, attack, release). |
| `Reports/sound_design_report.md` / `.json` | Full report: scenes, design plan per track with reasons, voice chain + before/after metrics, loudness summary, QC, asset licensing. |
| `Reports/qc_report.md`, `clips.csv`, `loudness_report.json`, `assets_licensing.json` | QC details, clip table, loudness/stem measurements, licence/attribution per copied asset. |
| `README_EXPORT.md`, `export_manifest.json` | Human-readable guide + machine-readable manifest (files, roles, sizes, loudness, QC). |

## 2. What is baked into which file

- **Stems**: clip gain, fades, crossfades/loops, pitch/pan, track automation and
  dialogue **ducking** are applied (post-fader), **pre-mastering**.
- **Final mix**: the audible stems summed, then mastering (high-pass, loudness
  gain to target, true-peak limiter loop) — the delivery master.
- Therefore the XML clips sit at unity gain: summing the stems in Premiere
  reproduces the pre-master mix; the final mix is the mastered reference.

## 3. Importing into Adobe Premiere Pro

1. Unzip / keep the folder structure intact.
2. **File → Import…** → choose `Timeline/<name>_premiere_timeline.xml`.
3. Premiere creates a sequence with the original video on V1 and one audio
   track per stem (track names match A1…A6).
4. If media is offline after moving the package, relink to `Stems/…` and the
   original video file.
5. Use `Final_Mix/<name>_final_mix.wav` as the master for direct delivery.

The XML uses the video's frame rate (timebase + NTSC flag detected from
23.976/29.97/59.94 vs integer rates), the video's width/height, and absolute
`file://localhost/...` path URLs for the original video and every stem. All
clip items span the full sequence duration (start 0, end = video duration in
frames).

## 4. Interchange format investigation (FCP XML vs FCPXML vs UXP)

- **Adobe Premiere Pro imports FCP7 XML (`xmeml` v4)** — "Final Cut Pro XML".
  This is the format used here; it is text-based, well understood and widely
  supported by other NLEs/tools as well.
- **FCPXML (`.fcpxml`) is a Final Cut Pro X format** and is **not** imported by
  Premiere. Do not rename it to `.xml` and expect it to work.
- **Other interchange options** Premiere supports: EDL (limited, no multitrack
  audio in one file), AAF (complex binary; no pure-Python writer here), and
  direct project files (not an interchange format). OTIO could be added later
  if OpenTimelineIO is installed.
- **Automation/effects through XML**: Premiere's FCP7 XML importer does not
  reliably round-trip third-party audio effects or keyframed level automation
  (the xmeml `audiolevels` parameter is inconsistently honoured). That is why
  automation and ducking are **baked into the stems** and the CSV documents the
  curves for manual recreation if you want to adjust them in Premiere.
- **UXP**: Adobe's UXP is the modern extensibility platform for Premiere Pro
  panels. A signed UXP panel could in principle build the timeline and apply
  keyframes through Premiere's scripting API. That requires a separate plugin
  project, a manifest and Adobe signing/distribution — deliberately out of
  scope for this file-based exporter. The package layout (one stem per track,
  aligned at zero) is designed so a future UXP panel could simply import them.

## 5. Verification status

- Automated tests parse the generated XML, check root `xmeml` version 4,
  video/audio track counts, full-length clip items, and that every `pathurl`
  resolves to an existing file. Sample-rate/bit-depth of the WAVs are verified
  with the standard `wave` module and `ffprobe`.
- **Not yet verified:** importing the XML into an actual Adobe Premiere Pro
  installation. Please report any import issue with the Premiere version and
  the generated XML.

## 6. Tips

- Keep the package folder together when moving it; relink only if you move
  individual files.
- The XML references the original video by absolute path — if you move the
  video, Premiere will ask to relink it.
- If you only need the final master, export with `--no-assets --no-xml`
  (CLI) / untick the options in the Export dialog.
