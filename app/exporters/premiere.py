"""Premiere Pro-ready package exporter.

Deliverables in one folder (optionally zipped):

* ``Final_Mix/<name>_final_mix.wav``      - mastered stereo mix (24-bit PCM)
* ``Stems/``                               - per-track stems (post-fader / post-
  automation / post-ducking, pre-mastering), sample-aligned at 00:00:00:00
* ``Assets/``                              - copies of the source audio assets
* ``Timeline/<name>_premiere_timeline.xml``- FCP7 XML (xmeml v4), which Adobe
  Premiere Pro imports via *File > Import* ("Final Cut Pro XML")
* ``Automation/``                          - informational volume automation CSV
  per track + ducking settings JSON
* ``Reports/``                             - sound design + QC + loudness reports
* ``README_EXPORT.md``, ``export_manifest.json``

Why stems + XML instead of XML-only automation?
Premiere's FCP7 XML importer does not reliably round-trip third-party audio
effects or keyframed level automation, and FCPXML (``.fcpxml``) is a Final Cut
Pro format that Premiere does not import.  Stems therefore carry all gain,
fade and ducking automation baked in, the XML rebuilds the aligned multitrack
timeline, and the CSV documents the automation for manual recreation.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape as xml_escape

from app.audio import io
from app.core.models import (
    SOURCE_KIND_ASSET,
    SOURCE_KIND_SYNTH,
    STATUS_APPROVED,
    TRACK_NAMES,
    TRACK_ORDER,
    Project,
    active_clips,
    to_dict,
)
from app.core.util import now_iso, run_with_progress, safe_filename
from app.exporters import report as report_mod
from app.exporters import video_export
from app.version import APP_NAME, __version__

STEM_FILENAMES = {
    "A1": "A1_dialogue_raw",
    "A2": "A2_voice_processed",
    "A3": "A3_music",
    "A4": "A4_sfx",
    "A5": "A5_ambient",
    "A6": "A6_cinematic",
}


@dataclass
class ExportOptions:
    include_stems: bool = True
    include_assets: bool = True
    include_premiere_xml: bool = True
    include_reports: bool = True
    include_zip: bool = False
    run_qc: bool = True
    bit_depth: Optional[int] = None
    export_video: bool = False          # also encode the final video (original picture + mastered mix)
    video_resolution: str = "1080p"     # 480p | 720p | 1080p | 1440p | 2160p (4K)
    video_bitrate_mbps: float = 12.0    # 10–80 Mbps

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ExportManifest:
    package_dir: str = ""
    created_at: str = ""
    app_version: str = ""
    files: list[dict] = field(default_factory=list)
    zip_path: Optional[str] = None
    loudness: dict = field(default_factory=dict)
    qc: Optional[dict] = None
    counts: dict = field(default_factory=dict)

    def add(self, path: Path, role: str, package_root: Path) -> None:
        try:
            rel = str(Path(path).relative_to(package_root)).replace("\\", "/")
        except ValueError:
            rel = str(path)
        self.files.append({"path": rel, "role": role, "size_bytes": int(Path(path).stat().st_size) if Path(path).exists() else 0})

    def to_dict(self) -> dict:
        return {
            "app": APP_NAME, "app_version": self.app_version, "created_at": self.created_at,
            "package_dir": self.package_dir, "zip_path": self.zip_path, "files": self.files,
            "loudness": self.loudness, "qc": self.qc, "counts": self.counts,
        }

    def summary(self) -> dict:
        return {
            "package_dir": self.package_dir, "zip_path": self.zip_path, "created_at": self.created_at,
            "files": len(self.files), "counts": self.counts,
            "loudness": (self.loudness or {}).get("final_mix"),
            "qc_status": (self.qc or {}).get("status") if self.qc else None,
        }


# ---------------------------------------------------------------------------
# FCP7 XML (xmeml v4) builder
# ---------------------------------------------------------------------------

def _rate_xml_parts(fps: float) -> tuple[int, bool]:
    fps = float(fps or 25.0)
    candidates = [
        (24, 23.976), (30, 29.97), (60, 59.94), (50, 50.0), (25, 25.0), (24, 24.0),
        (30, 30.0), (60, 60.0), (48, 48.0), (15, 15.0), (12, 12.0),
    ]
    for base, value in candidates:
        if abs(fps - value) < 0.03:
            return base, abs(value - base) > 0.01
    return max(1, int(round(fps))), False


def _rate_xml(fps: float) -> str:
    base, ntsc = _rate_xml_parts(fps)
    return f"<rate><timebase>{base}</timebase><ntsc>{'TRUE' if ntsc else 'FALSE'}</ntsc></rate>"


def _pathurl(path: str) -> str:
    """file://localhost/... URL as expected by Premiere's FCP7 XML importer."""
    uri = Path(path).expanduser().resolve().as_uri()
    if uri.startswith("file:///"):
        uri = "file://localhost/" + uri[len("file:///"):]
    return xml_escape(uri)


def build_xmeml(project: Project, stem_entries: list[dict], title: str) -> str:
    """Build a Premiere-importable FCP7 XML sequence.

    ``stem_entries``: ``[{"track": "A3", "name": "A3 Background Music", "path": "/abs/stem.wav"}]``
    """
    video = project.video
    if video is None:
        raise ValueError("A video is required to build the timeline XML")
    fps = float(video.fps or 25.0)
    frames = max(1, int(round(float(video.duration) * fps)))
    rate = _rate_xml(fps)
    width = int(video.width or 1920)
    height = int(video.height or 1080)
    video_name = xml_escape(Path(video.path).name)
    lines: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        "<!DOCTYPE xmeml>",
        '<xmeml version="4">',
        '  <sequence id="sequence-1">',
        f"    <name>{xml_escape(title)}</name>",
        f"    <duration>{frames}</duration>",
        f"    {rate}",
        f"    <timecode>{rate}<string>00:00:00:00</string><frame>0</frame><displayformat>NDF</displayformat></timecode>",
        "    <media>",
        "      <video>",
        "        <format>",
        "          <samplecharacteristics>",
        f"            {rate}",
        f"            <width>{width}</width>",
        f"            <height>{height}</height>",
        "            <anamorphic>FALSE</anamorphic>",
        "            <pixelaspectratio>square</pixelaspectratio>",
        "            <fielddominance>none</fielddominance>",
        "          </samplecharacteristics>",
        "        </format>",
        "        <track>",
        '          <clipitem id="clipitem-video-1">',
        f"            <name>{video_name}</name>",
        f"            <duration>{frames}</duration>",
        f"            {rate}",
        f"            <start>0</start><end>{frames}</end><in>0</in><out>{frames}</out>",
        '            <file id="file-video-1">',
        f"              <name>{video_name}</name>",
        f"              <pathurl>{_pathurl(video.path)}</pathurl>",
        f"              {rate}",
        f"              <duration>{frames}</duration>",
        f"              <media><video><samplecharacteristics><width>{width}</width><height>{height}</height></samplecharacteristics></video></media>",
        "            </file>",
        "            <sourcetrack><mediatype>video</mediatype><trackindex>1</trackindex></sourcetrack>",
        "          </clipitem>",
        "          <enabled>TRUE</enabled><locked>FALSE</locked>",
        "        </track>",
        "      </video>",
        "      <audio>",
        "        <numOutputChannels>2</numOutputChannels>",
        "        <format><samplecharacteristics><depth>24</depth><samplerate>48000</samplerate></samplecharacteristics></format>",
        "        <outputs><group><index>1</index><numchannels>2</numchannels><downmix>0</downmix>"
        "<channel><index>1</index></channel><channel><index>2</index></channel></group></outputs>",
    ]
    for idx, entry in enumerate(stem_entries, start=1):
        path = Path(entry["path"])
        name = xml_escape(str(entry.get("name") or path.stem))
        lines += [
            "        <track>",
            f"          <name>{name}</name>",
            f'          <clipitem id="clipitem-audio-{idx}">',
            f"            <name>{name}</name>",
            f"            <duration>{frames}</duration>",
            f"            {rate}",
            f"            <start>0</start><end>{frames}</end><in>0</in><out>{frames}</out>",
            f'            <file id="file-audio-{idx}">',
            f"              <name>{xml_escape(path.name)}</name>",
            f"              <pathurl>{_pathurl(str(path))}</pathurl>",
            f"              {rate}",
            f"              <duration>{frames}</duration>",
            "              <media><audio><samplecharacteristics><depth>24</depth><samplerate>48000</samplerate>"
            "</samplecharacteristics><channelcount>2</channelcount></audio></media>",
            "            </file>",
            "            <sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack>",
            "          </clipitem>",
            "          <enabled>TRUE</enabled><locked>FALSE</locked>",
            "        </track>",
        ]
    lines += ["      </audio>", "    </media>", "  </sequence>", "</xmeml>", ""]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Package export
# ---------------------------------------------------------------------------

def _unique_dir(base: Path) -> Path:
    if not base.exists():
        return base
    index = 2
    while (base.parent / f"{base.name}_{index}").exists():
        index += 1
    return base.parent / f"{base.name}_{index}"


def _export_readme(project: Project, manifest: ExportManifest) -> str:
    counts = manifest.counts
    video_info = counts.get("final_video") or {}
    video_row = ""
    if video_info:
        video_row = (
            f"| `Final_Video/` | Final video with the mastered mix: {video_info.get('resolution', '')}, "
            f"{video_info.get('bitrate_mbps', '')} Mbps (H.264 + AAC, MP4) |\n"
        )
    return f"""# Premiere Export Package — {project.name}

Generated {manifest.created_at} by {APP_NAME} v{manifest.app_version}.

## Contents

| Folder / file | What it is |
|---|---|
| `Final_Mix/` | Mastered stereo mix ({manifest.loudness.get('final_mix', {}).get('integrated_lufs', 'n/a')} LUFS, true peak {manifest.loudness.get('final_mix', {}).get('true_peak_db', 'n/a')} dBTP) |
{video_row}| `Stems/` | {counts.get('stems', 0)} sample-aligned stems: dialogue (raw + voice-processed), music, SFX, ambient, cinematic. Stems include clip gain, fades, automation and ducking (post-fader) but not mastering gain/limiter. |
| `Assets/` | {counts.get('assets_copied', 0)} copied source audio assets (your originals are untouched) |
| `Timeline/` | `*_premiere_timeline.xml` — FCP7 XML (xmeml v4) sequence referencing the original video plus all stems aligned at 00:00:00:00 |
| `Automation/` | Informational volume automation CSV per track and `ducking_settings.json` |
| `Reports/` | Sound design report, QC report, loudness JSON, clips CSV, licensing info |

## Importing into Adobe Premiere Pro

1. Unzip the package (if archived) and keep the folder structure intact.
2. In Premiere: **File > Import…** and choose `Timeline/<name>_premiere_timeline.xml`.
3. Premiere builds a sequence containing the original picture and one audio track per stem.
4. If Premiere asks to locate media after moving the package, relink the files in `Stems/` and the original video.
5. The final master is `Final_Mix/<name>_final_mix.wav` — drop it on a master track or use it for direct delivery.

## Important notes about Premiere interchange

* Premiere Pro imports **FCP7 XML (xmeml)**; FCPXML (`.fcpxml`) is a Final Cut Pro format and is
  **not** imported by Premiere. This package therefore uses xmeml.
* Third-party audio effects and keyframed level automation do **not** round-trip reliably through
  FCP7 XML. For that reason automation and ducking are **baked into the stems** and the XML clips sit
  at unity gain; `Automation/*.csv` documents the curves for manual recreation if you want to tweak them.
* The XML references the original video file by absolute path. If you move the project, relink it.
* A UXP panel could automate the Premiere timeline directly through the Premiere UXP API, but that
  requires a separate signed UXP plugin; this exporter intentionally stays file-based and portable.
"""


def export_package(
    project: Project,
    render: Any,
    out_dir: Path | str,
    options: Optional[ExportOptions] = None,
    qc_report: Any = None,
    config: Any = None,
    library: Any = None,
    progress=None,
) -> ExportManifest:
    if project.design is None:
        raise ValueError("No sound design to export.")
    options = options or ExportOptions()
    out_dir = Path(out_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    project_name = safe_filename(project.name, "project")
    package = _unique_dir(out_dir / f"{project_name}_Premiere_Package")
    for sub in ("Final_Mix", "Final_Video", "Stems", "Assets", "Timeline", "Automation", "Reports"):
        (package / sub).mkdir(parents=True, exist_ok=True)

    manifest = ExportManifest(package_dir=str(package), created_at=now_iso(), app_version=__version__)
    design = project.design
    master = design.master
    bit_depth = int(options.bit_depth or master.bit_depth or 24)
    sr = int(render.sample_rate)

    # 1) final mix --------------------------------------------------------
    run_with_progress(progress, 5, "Writing final mix…")
    final_path = package / "Final_Mix" / f"{project_name}_final_mix.wav"
    io.write_wav(final_path, render.mix, sr, bit_depth)
    manifest.add(final_path, "final_mix", package)
    manifest.loudness = {
        "final_mix": render.loudness, "pre_master": render.pre_master_loudness, "stems": render.stem_loudness,
        "settings": {
            "preset": master.preset, "target_lufs": master.target_lufs, "true_peak_db": master.true_peak_db,
            "sample_rate": sr, "bit_depth": bit_depth, "master_gain_db": round(render.master_gain_db, 2),
            "limiter_iterations": render.limiter_iterations,
        },
    }

    # 1b) final video (optional): original picture + mastered mix ------------
    if options.export_video:
        video = project.video
        if video is None or not video.path or not Path(video.path).is_file():
            raise video_export.VideoExportError("Không tìm thấy video gốc để xuất video hoàn chỉnh.")
        res = video_export.normalize_resolution(options.video_resolution)
        mbps = video_export.clamp_bitrate(options.video_bitrate_mbps)
        out_video = package / "Final_Video" / video_export.video_export_filename(project_name, res, mbps)
        info = video_export.export_final_video(
            video.path, final_path, out_video,
            resolution=res, bitrate_mbps=mbps,
            ffmpeg=getattr(config, "ffmpeg", "ffmpeg") if config is not None else "ffmpeg",
            duration=render.duration,
            progress=progress, progress_range=(10, 18),
        )
        manifest.add(Path(info["path"]), "final_video", package)
        manifest.counts["final_video"] = {
            "resolution": info["resolution"], "bitrate_mbps": info["bitrate_mbps"],
            "height": info["height"], "size_bytes": info["size_bytes"],
        }

    # 2) stems --------------------------------------------------------------
    stem_entries: list[dict] = []
    if options.include_stems:
        run_with_progress(progress, 15, "Writing stems…")
        for track_id in TRACK_ORDER:
            if track_id not in render.stems:
                continue
            path = package / "Stems" / f"{STEM_FILENAMES.get(track_id, track_id)}.wav"
            io.write_wav(path, render.stems[track_id], sr, bit_depth)
            manifest.add(path, f"stem_{track_id}", package)
            stem_entries.append({"track": track_id, "name": TRACK_NAMES.get(track_id, track_id), "path": str(path)})
        dialogue = None
        roles = getattr(render, "track_roles", {}) or {}
        for track_id, arr in render.active_stems.items():
            if roles.get(track_id) in ("dialogue", "voice"):
                dialogue = arr if dialogue is None else dialogue + arr
        if dialogue is not None:
            path = package / "Stems" / "Dialogue_active_mix.wav"
            io.write_wav(path, dialogue, sr, bit_depth)
            manifest.add(path, "stem_dialogue_combined", package)

    # 3) assets, automation -------------------------------------------------
    used_meta: dict[str, dict] = {}
    if options.include_assets:
        run_with_progress(progress, 35, "Copying source assets and automation…")
        used: dict[str, str] = {}
        synth_sources: set[str] = set()
        for clip in active_clips(design):
            if clip.source_kind in (SOURCE_KIND_ASSET, SOURCE_KIND_SYNTH) and clip.source_path and Path(clip.source_path).is_file():
                used.setdefault(clip.source_path, clip.name)
                if clip.source_kind == SOURCE_KIND_SYNTH:
                    synth_sources.add(clip.source_path)
        for index, (src, display_name) in enumerate(sorted(used.items()), start=1):
            suffix = Path(src).suffix.lower() or ".wav"
            dest = package / "Assets" / f"{index:02d}_{safe_filename(Path(src).stem, f'asset_{index}')}{suffix}"
            shutil.copy2(src, dest)
            manifest.add(dest, "asset", package)
            asset = None
            if library is not None and src not in synth_sources:
                try:
                    asset = library.get_by_path(src)
                except Exception:
                    asset = None
            if src in synth_sources:
                license_text, attribution_text = "Tự tổng hợp bằng code (AI Audio Director) — không dùng tác phẩm bên thứ ba", "AI Audio Director"
            else:
                license_text = getattr(asset, "license", "") or ""
                attribution_text = getattr(asset, "attribution", "") or ""
            used_meta[src] = {
                "file": dest.name, "name": display_name,
                "license": license_text, "attribution": attribution_text,
                "original_path": src,
            }
        manifest.counts["assets_copied"] = len(used)
        for track in design.tracks:
            rows = [(p.time, p.gain_db) for p in sorted(track.automation, key=lambda p: p.time)]
            lines = [
                "# AI Audio Director volume automation (informational - stems already include automation)",
                f"# track: {track.id} {track.name}",
                f"# track_gain_db: {track.gain_db:.2f}",
                f"# muted: {int(track.muted)}  solo: {int(track.solo)}",
                "time_seconds,gain_db",
            ]
            if rows:
                lines += [f"{t:.3f},{g:.2f}" for t, g in rows]
            else:
                lines.append(f"0.000,{track.gain_db:.2f}")
            path = package / "Automation" / f"{track.id}_volume_automation.csv"
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            manifest.add(path, "automation", package)
        duck_path = package / "Automation" / "ducking_settings.json"
        duck_path.write_text(json.dumps(to_dict(design.ducking), indent=2), encoding="utf-8")
        manifest.add(duck_path, "ducking_settings", package)

    # 4) Premiere XML -------------------------------------------------------
    if options.include_premiere_xml:
        run_with_progress(progress, 50, "Writing Premiere timeline XML…")
        entries = stem_entries
        if not entries and options.include_stems:
            # XML needs audio references; point at stems on disk (they were written above)
            for track_id in TRACK_ORDER:
                candidate = package / "Stems" / f"{STEM_FILENAMES.get(track_id, track_id)}.wav"
                if candidate.is_file():
                    entries.append({"track": track_id, "name": TRACK_NAMES.get(track_id, track_id), "path": str(candidate)})
        xml_text = build_xmeml(project, entries, f"{project.name} - AAD Mix")
        xml_path = package / "Timeline" / f"{project_name}_premiere_timeline.xml"
        xml_path.write_text(xml_text, encoding="utf-8")
        manifest.add(xml_path, "premiere_xml", package)

    # 5) reports ------------------------------------------------------------
    run_with_progress(progress, 62, "Writing reports…")
    if qc_report is not None:
        manifest.qc = qc_report.to_dict()
    if options.include_reports:
        reports = package / "Reports"
        md = report_mod.build_sound_design_report(project, render, qc_report, library)
        (reports / "sound_design_report.md").write_text(md, encoding="utf-8")
        manifest.add(reports / "sound_design_report.md", "report", package)
        if qc_report is not None:
            (reports / "qc_report.md").write_text(report_mod.build_qc_report(qc_report), encoding="utf-8")
            manifest.add(reports / "qc_report.md", "qc_report", package)
        (reports / "sound_design_report.json").write_text(
            json.dumps(report_mod.build_report_json(project, render, qc_report), indent=2, ensure_ascii=False), encoding="utf-8")
        manifest.add(reports / "sound_design_report.json", "report_json", package)
        (reports / "clips.csv").write_text(report_mod.build_clips_csv(design), encoding="utf-8")
        manifest.add(reports / "clips.csv", "clips_csv", package)
        (reports / "loudness_report.json").write_text(json.dumps(manifest.loudness, indent=2), encoding="utf-8")
        manifest.add(reports / "loudness_report.json", "loudness_report", package)
        if used_meta:
            (reports / "assets_licensing.json").write_text(json.dumps(used_meta, indent=2, ensure_ascii=False), encoding="utf-8")
            manifest.add(reports / "assets_licensing.json", "licensing", package)

    # 6) readme + manifest + zip --------------------------------------------
    manifest.counts.update({"stems": len(stem_entries)})
    readme = package / "README_EXPORT.md"
    readme.write_text(_export_readme(project, manifest), encoding="utf-8")
    manifest.add(readme, "readme", package)
    manifest.counts["files_total"] = len(manifest.files) + 1
    manifest_path = package / "export_manifest.json"
    manifest_path.write_text(json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")

    if options.include_zip:
        run_with_progress(progress, 85, "Creating zip archive…")
        manifest.zip_path = shutil.make_archive(str(out_dir / package.name), "zip", root_dir=str(package))

    run_with_progress(progress, 100, "Export package complete")
    return manifest
