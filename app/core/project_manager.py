"""High-level project manager shared by the desktop UI and the CLI."""

from __future__ import annotations

import hashlib
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.audio import dsp, io, loudness as loudness_mod, mixer, voice_enhancer
from app.audio.library import AudioLibrary, LibraryError
from app.core.cache import CacheManager
from app.core.config import AppConfig
from app.core.models import (
    STATUS_APPROVED,
    SOURCE_KIND_ASSET,
    AnalysisResult,
    AudioClip,
    Project,
    SoundDesign,
    VideoInfo,
    find_clip,
    from_dict,
    to_dict,
)
from app.core.presets import voice_settings_from_profile
from app.core.util import atomic_write_json, now_iso, read_json, run_with_progress
from app.engines import sound_designer
from app.engines.quality_control import QCReport, run_quality_control
from app.exporters import premiere as premiere_mod
from app.exporters.report import (
    build_qc_report,
    build_report_json,
    build_sound_design_report,
)
from app.timeline.engine import add_clip, clamp_clip, remove_clip
from app.version import PROJECT_FILE_EXTENSION, __version__
from app.video.probe import VideoProbeError, probe_video


class ProjectError(RuntimeError):
    pass


class ProjectManager:
    def __init__(self, config: Optional[AppConfig] = None, library: Optional[AudioLibrary] = None):
        self.config = config or AppConfig.load()
        self.config.ensure_dirs()
        self.cache = CacheManager(self.config.cache_dir)
        self.library = library or AudioLibrary(self.config.library_db, self.config)
        self.project: Project = self._blank_project()
        self.file_path: Optional[Path] = None
        self.dirty = False
        self._regen_counter = 0
        self.last_qc: Optional[QCReport] = None

    # ------------------------------------------------------------- lifecycle
    @staticmethod
    def _blank_project(name: str = "Untitled Project") -> Project:
        project = Project(name=name or "Untitled Project")
        project.app_version = __version__
        return project

    def new_project(self, name: str = "Untitled Project") -> Project:
        self.project = self._blank_project(name)
        self.file_path = None
        self.dirty = False
        self._regen_counter = 0
        return self.project

    def open_project(self, path: Path | str) -> Project:
        path = Path(path)
        if not path.is_file():
            raise ProjectError(f"Project file not found: {path}")
        data = read_json(path)
        if not isinstance(data, dict) or "video" not in data and "name" not in data:
            raise ProjectError(f"Not a valid AI Audio Director project file: {path}")
        try:
            project = from_dict(Project, data)
        except Exception as exc:
            raise ProjectError(f"Could not load project: {exc}") from exc
        self.project = project
        self.file_path = path
        self.dirty = False
        self._regen_counter = 0
        return project

    def save_project(self, path: Optional[Path | str] = None) -> Path:
        target = Path(path) if path else self.file_path
        if target is None:
            raise ProjectError("No project file path has been set.")
        if target.suffix.lower() != f".{PROJECT_FILE_EXTENSION}":
            target = target.with_suffix(f".{PROJECT_FILE_EXTENSION}")
        self.project.updated_at = now_iso()
        self.project.app_version = __version__
        atomic_write_json(target, to_dict(self.project))
        self.file_path = target
        self.dirty = False
        return target

    # ------------------------------------------------------------ video/lifecycle
    def import_video(self, path: Path | str) -> VideoInfo:
        try:
            info = probe_video(path, self.config)
        except VideoProbeError as exc:
            raise ProjectError(str(exc)) from exc
        self.project.video = info
        self.project.analysis = None
        self.project.design = None
        if not self.project.name or self.project.name == "Untitled Project":
            self.project.name = Path(path).stem
        self.dirty = True
        return info

    # ---------------------------------------------------------------- analysis
    def analyze_video(self, use_ai: bool = True, progress=None) -> AnalysisResult:
        if self.project.video is None:
            raise ProjectError("Import a video first.")
        from app.engines.video_analyzer import VideoAnalyzer

        analyzer = VideoAnalyzer(self.config, self.cache, use_ai=use_ai)
        result = analyzer.analyze(self.project.video, progress=progress)
        self.project.analysis = result
        self.dirty = True
        return result

    # ------------------------------------------------------------------ design
    def ensure_base_design(self, preset_id: Optional[str] = None, mode: Optional[str] = None) -> SoundDesign:
        if self.project.video is None:
            raise ProjectError("Import a video first.")
        if self.project.design is None:
            self.project.design = sound_designer.build_base_design(self.project, preset_id, mode or "auto")
            self.dirty = True
        return self.project.design

    def generate_design(self, preset_id: Optional[str] = None, mode: str = "auto", variant: int = 0, progress=None) -> SoundDesign:
        if self.project.video is None:
            raise ProjectError("Import a video first.")
        if self.project.analysis is None or not self.project.analysis.scenes:
            raise ProjectError("Run 'Analyze Video' before generating a sound design.")
        prev_stats = dict(self.project.design.stats) if self.project.design is not None else {}
        design = sound_designer.generate_sound_design(self.project, self.library, preset_id, mode, variant, progress)
        self.project.design = design
        # Giữ lại thiết lập âm thanh gốc của video (bật/tắt, âm lượng giọng) qua các lần Generate
        sound_designer.apply_dialogue_settings(
            self.project,
            dialogue_enabled=prev_stats.get("dialogue_enabled", True),
            dialogue_gain_db=prev_stats.get("dialogue_gain_db", 0.0),
        )
        self.dirty = True
        return self.project.design

    def regenerate_range(self, t0: float, t1: float, tracks=None, variant: Optional[int] = None) -> SoundDesign:
        if self.project.design is None:
            raise ProjectError("There is no sound design to regenerate.")
        if self.project.analysis is None:
            raise ProjectError("Video analysis is required to regenerate sections.")
        if variant is None:
            self._regen_counter += 1
            variant = self._regen_counter
        design = sound_designer.regenerate_range(self.project, self.library, t0, t1, tracks, variant)
        self.project.design = design
        self.dirty = True
        return design

    def apply_director_decisions(self, decisions: dict[str, bool]) -> int:
        if self.project.design is None:
            return 0
        changed = sound_designer.apply_director_decisions(self.project.design, decisions)
        if changed:
            self.dirty = True
        return changed

    def approve_all_proposed(self) -> int:
        if self.project.design is None:
            return 0
        changed = sound_designer.approve_all_proposed(self.project.design)
        if changed:
            self.dirty = True
        return changed

    def update_design_settings(self, changes: dict[str, Any]) -> SoundDesign:
        if self.project.design is None:
            raise ProjectError("There is no sound design yet.")
        design = sound_designer.apply_design_settings(self.project, changes)
        self.dirty = True
        return design

    # ----------------------------------------------------- manual clip editing
    def add_asset_to_timeline(self, asset_id: str, at_time: float = 0.0) -> AudioClip:
        asset = self.library.get(asset_id)
        if asset is None:
            raise ProjectError("Asset not found in the library.")
        design = self.ensure_base_design()
        duration = float(self.project.video.duration) if self.project.video else 0.0
        start = max(0.0, min(float(at_time), max(0.0, duration - 0.1))) if duration else max(0.0, float(at_time))
        track = {"music": "A3", "sfx": "A4", "ambient": "A5"}.get(asset.kind, "A4")
        asset_duration = float(asset.duration or 1.0)
        clip_duration = min(asset_duration, duration - start) if duration else asset_duration
        role = {"A3": "music", "A4": "sfx", "A5": "ambient"}[track]
        clip = AudioClip(
            track=track, asset_id=asset.id, source_path=asset.path, name=asset.name,
            start=round(start, 3), duration=round(max(0.05, clip_duration), 3),
            gain_db=-6.0 if track in ("A3", "A5") else -3.0,
            fade_in=min(0.3 if track != "A4" else 0.01, max(0.05, clip_duration) * 0.25),
            fade_out=min(0.5 if track != "A4" else 0.05, max(0.05, clip_duration) * 0.35),
            loop=asset.kind == "ambient", loop_crossfade=0.4,
            reason="Manually added from the library.", role=role,
            sfx_category=asset.category if asset.kind == "sfx" else "",
            status=STATUS_APPROVED,
        )
        clamp_clip(clip, duration or None)
        add_clip(design, clip)
        self.dirty = True
        return clip

    def replace_clip_asset(self, clip_id: str, new_asset_id: str) -> Optional[AudioClip]:
        design = self.project.design
        if design is None:
            return None
        clip = find_clip(design, clip_id)
        asset = self.library.get(new_asset_id)
        if clip is None or asset is None:
            return None
        clip.asset_id = asset.id
        clip.source_path = asset.path
        clip.name = asset.name
        clip.source_kind = SOURCE_KIND_ASSET
        if clip.source_kind == SOURCE_KIND_ASSET:
            clip.in_point = 0.0
            if not clip.loop and asset.duration:
                clip.duration = min(clip.duration, float(asset.duration))
        self.dirty = True
        return clip

    # ------------------------------------------------------------------ render
    def render(self, progress=None) -> mixer.RenderResult:
        if self.project.design is None:
            raise ProjectError("Generate a sound design first.")
        return mixer.AudioRenderer(self.project, self.config, progress).render()

    def run_qc(self, render: Optional[mixer.RenderResult] = None, progress=None) -> QCReport:
        if self.project.design is None:
            return run_quality_control(self.project, None, self.config)
        result = render if render is not None else self.render(progress)
        report = run_quality_control(self.project, result, self.config)
        self.last_qc = report
        return report

    def build_report(self, render: Optional[mixer.RenderResult] = None, qc: Optional[QCReport] = None) -> str:
        return build_sound_design_report(self.project, render, qc, self.library)

    def build_qc_markdown(self, qc: Optional[QCReport]) -> str:
        return build_qc_report(qc) if qc is not None else "QC has not been run yet."

    def build_report_json(self, render: Optional[mixer.RenderResult] = None, qc: Optional[QCReport] = None) -> dict:
        return build_report_json(self.project, render, qc)

    # ---------------------------------------------------------- export/package
    def export_package(
        self,
        out_dir: Path | str,
        options: Optional[Any] = None,
        render: Optional[mixer.RenderResult] = None,
        qc: Optional[QCReport] = None,
        progress=None,
    ) -> premiere_mod.ExportManifest:
        if self.project.design is None:
            raise ProjectError("Generate a sound design first.")
        if isinstance(options, dict):
            allowed = premiere_mod.ExportOptions.__dataclass_fields__.keys()
            opts = premiere_mod.ExportOptions(**{k: v for k, v in options.items() if k in allowed})
        else:
            opts = options or premiere_mod.ExportOptions()
        result = render if render is not None else self.render(progress)
        qc_report = qc
        if qc_report is None and opts.run_qc:
            qc_report = run_quality_control(self.project, result, self.config)
        self.last_qc = qc_report
        manifest = premiere_mod.export_package(
            self.project, result, out_dir, opts, qc_report, self.config, self.library, progress,
        )
        self.project.exports.append({**manifest.summary(), "options": opts.to_dict()})
        self.dirty = True
        return manifest

    # ------------------------------------------------------------ previews/UI
    def _preview_dir(self) -> Path:
        folder = Path(self.config.cache_dir) / "preview"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def preview_clip_audio(self, clip_id: str, out_wav: Optional[Path | str] = None) -> dict:
        design = self.project.design
        clip = find_clip(design, clip_id)
        if design is None or clip is None:
            raise ProjectError("Clip not found.")
        sr = int(design.master.sample_rate)
        audio = mixer.render_clip_audio(self.project, self.config, clip)
        out = Path(out_wav) if out_wav else self._preview_dir() / f"clip_{clip_id}_{int(time.time() * 1000)}.wav"
        io.write_wav(out, audio, sr, 24)
        return {
            "path": str(out), "duration": len(audio) / float(sr),
            "loudness": loudness_mod.measure(audio, sr, with_true_peak=False),
            "peaks": dsp.envelope_peaks(audio, 800),
        }

    def preview_track_audio(self, track_id: str, out_wav: Optional[Path | str] = None) -> dict:
        design = self.project.design
        if design is None:
            raise ProjectError("Generate a sound design first.")
        sr = int(design.master.sample_rate)
        audio = mixer.render_track_audio(self.project, self.config, track_id)
        out = Path(out_wav) if out_wav else self._preview_dir() / f"track_{track_id}_{int(time.time() * 1000)}.wav"
        io.write_wav(out, audio, sr, 24)
        name = next((t.name for t in design.tracks if t.id == track_id), track_id)
        return {
            "path": str(out), "duration": len(audio) / float(sr), "label": name,
            "loudness": loudness_mod.measure(audio, sr, with_true_peak=False),
            "peaks": dsp.envelope_peaks(audio, 1000),
        }

    def preview_voice_audio(
        self,
        processed: bool,
        out_wav: Optional[Path | str] = None,
        max_seconds: float = 30.0,
        start_seconds: float = 0.0,
    ) -> dict:
        video = self.project.video
        if video is None or not video.has_audio:
            raise ProjectError("The video has no audio stream.")
        sr = 48000
        raw = io.decode_audio(video.path, sr=sr, channels=2, ffmpeg=self.config.ffmpeg)
        total = len(raw) / float(sr)
        start = max(0.0, float(start_seconds or 0.0))
        if total > 0:
            start = min(start, max(0.0, total - 0.05))
        start_idx = int(round(start * sr))
        end_idx = int(min(len(raw), start_idx + max(1.0, max_seconds) * sr))
        raw = raw[start_idx:end_idx]
        if raw.size == 0:
            raise ProjectError("Không có âm thanh tại vị trí đang chọn.")
        design = self.project.design
        if processed:
            # Luôn nghe thử chuỗi xử lý giọng (kể cả khi ô "Tăng cường giọng nói
            # bằng AI" đang tắt) để so sánh được giọng gốc với giọng đã xử lý.
            if design is not None:
                settings = replace(design.voice, enabled=True)
            else:
                settings = voice_settings_from_profile("clean", enabled=True)
            audio, report = voice_enhancer.process_dialogue(raw, sr, settings)
        else:
            audio, report = raw, {"enabled": False, "note": "Original camera audio (before voice enhancement)."}
        out = Path(out_wav) if out_wav else self._preview_dir() / f"voice_{'after' if processed else 'before'}_{int(time.time() * 1000)}.wav"
        io.write_wav(out, audio, sr, 24)
        dialogue_enabled = bool((design.stats or {}).get("dialogue_enabled", True)) if design is not None else True
        voice_enabled = bool(design.voice.enabled) if design is not None else False
        used_in_mix = bool(
            (processed and voice_enabled and dialogue_enabled)
            or ((not processed) and (not voice_enabled) and dialogue_enabled)
        )
        return {
            "path": str(out), "duration": len(audio) / float(sr),
            "start_seconds": round(start, 3),
            "loudness": loudness_mod.measure(audio, sr, with_true_peak=False), "report": report,
            "processed": bool(processed),
            "voice_enabled": voice_enabled,
            "dialogue_enabled": dialogue_enabled,
            "used_in_mix": used_in_mix,
            "label": "Enhanced voice" if processed else "Original dialogue",
        }

    def preview_source_audio(self) -> Optional[str]:
        """Return a cached WAV of the video's original audio for the in-app preview player.

        The UI preview never lets Qt Multimedia decode the video: frames come from
        OpenCV and sound comes from this plain WAV (48 kHz, 16-bit stereo), which is
        rebuilt automatically when the video file changes.
        """
        video = self.project.video
        if video is None or not video.has_audio or not video.path:
            return None
        video_path = Path(video.path)
        if not video_path.is_file():
            return None
        folder = self._preview_dir() / "source_audio"
        folder.mkdir(parents=True, exist_ok=True)
        try:
            stat = video_path.stat()
            key = hashlib.sha1(f"{video_path}|{stat.st_size}|{int(stat.st_mtime)}".encode("utf-8")).hexdigest()[:16]
        except OSError:
            key = hashlib.sha1(str(video_path).encode("utf-8")).hexdigest()[:16]
        out = folder / f"{key}.wav"
        if out.is_file() and out.stat().st_size > 44:
            return str(out)
        if io.extract_audio_wav(video_path, out, ffmpeg=self.config.ffmpeg):
            return str(out)
        return None

    def render_preview_video(self, progress=None, mux: bool = True) -> dict:
        """Render the mix for preview (WAV + peaks + QC); optionally mux an MP4.

        The in-app player uses the WAV + OpenCV frames, so the automatic preview
        after an edit skips the MP4 mux (``mux=False``) — copying/re-encoding the
        whole video on every edit was the slow part of the preview refresh.
        """
        design = self.project.design
        video = self.project.video
        if design is None or video is None:
            raise ProjectError("Generate a sound design first.")
        result = self.render(progress)
        out_dir = self._preview_dir()
        stamp = int(time.time() * 1000)
        wav_path = out_dir / f"preview_{stamp}.wav"
        io.write_wav(wav_path, result.mix, result.sample_rate, 16)
        qc = run_quality_control(self.project, result, self.config)
        self.last_qc = qc
        info = {
            "path": str(wav_path), "audio_only": True, "duration": result.duration,
            "audio_path": str(wav_path), "video_path": str(video.path),
            "loudness": result.loudness, "peaks": dsp.envelope_peaks(result.mix, 1000),
            "render_summary": result.summary(), "qc": qc, "qc_markdown": build_qc_report(qc),
        }
        mp4_path = out_dir / f"preview_{stamp}.mp4"
        if mux:
            run_with_progress(progress, 96, "Muxing preview video…")
            if io.mux_video_audio(video.path, wav_path, mp4_path, self.config.ffmpeg, duration=result.duration):
                info.update({"path": str(mp4_path), "audio_only": False})
        # best-effort cleanup of older previews (ignore files in use)
        for old in out_dir.glob("preview_*"):
            if old.name not in (wav_path.name, mp4_path.name):
                try:
                    old.unlink()
                except OSError:
                    pass
        return info
