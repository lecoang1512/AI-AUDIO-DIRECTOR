"""Multitrack mixer, ducking engine, mastering chain and stem renderer.

Timeline:
  A1 Main Dialogue   A2 Voice Processing   A3 Background Music
  A4 Sound Effects   A5 Ambient Sound      A6 Cinematic Layers

Render flow
-----------
1. Every approved + enabled clip is decoded (FFmpeg), trimmed, looped (equal
   power crossfade), pitch-shifted if requested, faded and gained.
2. Clips are summed per track; track gain automation is applied.
3. Dialogue tracks (A1/A2 audible) form the dialogue bus used as the ducking
   key.  Music / ambient / cinematic stems are ducked while dialogue is active.
4. Audible stems (respecting mute/solo) sum to the pre-master mix.
5. Mastering: high-pass -> loudness normalisation -> true-peak limiter loop.

Stems are post-fader/post-automation/post-ducking, pre-mastering.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional, Sequence

import numpy as np

from app.audio import dsp, io, loudness, pitch as pitch_mod, voice_enhancer
from app.core.models import (
    STATUS_APPROVED,
    SOURCE_KIND_ASSET,
    SOURCE_KIND_SYNTH,
    SOURCE_KIND_VIDEO_AUDIO,
    SOURCE_KIND_VIDEO_AUDIO_PROCESSED,
    AudioClip,
    Project,
    SoundDesign,
    TrackInfo,
    find_track,
    to_dict,
)
from app.core.util import file_fingerprint, run_with_progress, sha256_text

PROCESSED_DIALOGUE_SOURCE = SOURCE_KIND_VIDEO_AUDIO_PROCESSED
DUCKED_ROLES = ("music", "ambient", "cinematic", "sfx")

# ---- per-track stem cache --------------------------------------------------
# Editing one clip (or toggling M/S on the timeline) triggers a preview re-render.
# Track stems are pure functions of (track settings, clips on the track, source
# files, voice settings, video) so unchanged tracks are reused from this bounded
# in-memory LRU cache instead of being decoded and re-rendered every time.
_STEM_CACHE: "OrderedDict[str, tuple[np.ndarray, dict]]" = OrderedDict()
_STEM_CACHE_BUDGET_BYTES = 192 * 1024 * 1024
_stem_cache_bytes = 0


def clear_stem_cache() -> None:
    """Drop all cached track stems (used by tests and when memory should be freed)."""
    global _stem_cache_bytes
    _STEM_CACHE.clear()
    _stem_cache_bytes = 0


def _stem_cache_get(key: str) -> Optional[tuple[np.ndarray, dict]]:
    item = _STEM_CACHE.get(key)
    if item is not None:
        _STEM_CACHE.move_to_end(key)
    return item


def _stem_cache_put(key: str, audio: np.ndarray, stats: dict) -> None:
    global _stem_cache_bytes
    nbytes = int(audio.nbytes)
    if nbytes <= 0 or nbytes > _STEM_CACHE_BUDGET_BYTES // 2:
        return
    if key in _STEM_CACHE:
        _stem_cache_bytes -= int(_STEM_CACHE.pop(key)[0].nbytes)
    _STEM_CACHE[key] = (audio.copy(), dict(stats))
    _stem_cache_bytes += nbytes
    while _stem_cache_bytes > _STEM_CACHE_BUDGET_BYTES and _STEM_CACHE:
        _, (old_audio, _stats) = _STEM_CACHE.popitem(last=False)
        _stem_cache_bytes -= int(old_audio.nbytes)


class RenderError(RuntimeError):
    pass


@dataclass
class RenderResult:
    sample_rate: int
    duration: float
    stems: dict[str, np.ndarray] = field(default_factory=dict)
    active_stems: dict[str, np.ndarray] = field(default_factory=dict)
    mix: np.ndarray = field(default_factory=lambda: np.zeros((0, 2), dtype=np.float32))
    loudness: dict = field(default_factory=dict)
    pre_master_loudness: dict = field(default_factory=dict)
    stem_loudness: dict[str, dict] = field(default_factory=dict)
    master_gain_db: float = 0.0
    limiter_iterations: int = 0
    warnings: list[str] = field(default_factory=list)
    render_seconds: float = 0.0
    processed_dialogue_report: Optional[dict] = None
    track_roles: dict[str, str] = field(default_factory=dict)

    def summary(self) -> dict:
        """Small JSON-serialisable summary (no audio arrays)."""
        return {
            "sample_rate": self.sample_rate,
            "duration": round(self.duration, 3),
            "loudness": self.loudness,
            "pre_master_loudness": self.pre_master_loudness,
            "stem_loudness": self.stem_loudness,
            "master_gain_db": round(self.master_gain_db, 2),
            "limiter_iterations": self.limiter_iterations,
            "warnings": list(self.warnings),
            "render_seconds": round(self.render_seconds, 2),
            "processed_dialogue": self.processed_dialogue_report,
            "stems": sorted(self.stems.keys()),
            "active_stems": sorted(self.active_stems.keys()),
            "track_roles": dict(self.track_roles),
        }


class AudioRenderer:
    def __init__(self, project: Project, config: Any = None, progress=None):
        self.project = project
        self.config = config
        self.progress = progress
        design = project.design
        if design is None:
            raise RenderError("No sound design found. Run 'Generate Sound Design' first.")
        if project.video is None or not project.video.path:
            raise RenderError("No video imported in this project.")
        self.design: SoundDesign = design
        self.sr = int(design.master.sample_rate or 48000)
        self.duration = float(project.video.duration or 0.0)
        self.n = max(1, int(round(self.duration * self.sr)))
        self.ffmpeg = getattr(config, "ffmpeg", "ffmpeg") if config else "ffmpeg"
        self._decode_cache: dict[str, np.ndarray] = {}
        self._processed_dialogue: Optional[np.ndarray] = None
        self.processed_dialogue_report: Optional[dict] = None
        self.warnings: list[str] = []

    # -------------------------------------------------------------- sources
    def _decode(self, path: str | Path, video_audio: bool = False) -> np.ndarray:
        key = f"{'va' if video_audio else 'f'}:{path}"
        if key not in self._decode_cache:
            try:
                audio = io.decode_audio(path, sr=self.sr, channels=2, ffmpeg=self.ffmpeg)
            except io.AudioIOError as exc:
                raise RenderError(str(exc)) from exc
            self._decode_cache[key] = audio
        return self._decode_cache[key]

    @staticmethod
    def _fit_length(audio: np.ndarray, n: int) -> np.ndarray:
        if len(audio) >= n:
            return audio[:n]
        return np.pad(audio, ((0, n - len(audio)), (0, 0)))

    def get_processed_dialogue(self) -> np.ndarray:
        if self._processed_dialogue is not None:
            return self._processed_dialogue
        video = self.project.video
        raw = self._fit_length(self._decode(video.path, video_audio=True), self.n)
        cache_file: Optional[Path] = None
        cache_dir = getattr(self.config, "cache_dir", None) if self.config else None
        if cache_dir:
            # Key the cache by the *content* fingerprint of the video file, not just its
            # path: replacing/editing a file at the same path with the same duration must
            # never reuse a stale processed-dialogue cache entry.
            try:
                fingerprint = file_fingerprint(video.path)
            except OSError:
                fingerprint = f"{video.path}:{video.duration}"
            key = sha256_text("voice-chain-v2", fingerprint, video.duration, to_dict(self.design.voice))[:32]
            cache_file = Path(cache_dir) / "voice" / f"processed_{key}.npy"
            if cache_file.is_file():
                try:
                    cached = np.load(cache_file)
                    if cached.shape == raw.shape:
                        self._processed_dialogue = cached.astype(np.float32)
                        self.processed_dialogue_report = {"cached": True}
                        return self._processed_dialogue
                except (OSError, ValueError):
                    pass
        processed, report = voice_enhancer.process_dialogue(raw, self.sr, self.design.voice)
        self._processed_dialogue = processed.astype(np.float32)
        self.processed_dialogue_report = report
        if cache_file is not None:
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                np.save(cache_file, self._processed_dialogue)
            except OSError:
                pass
        return self._processed_dialogue

    def _load_clip_source(self, clip: AudioClip) -> np.ndarray:
        if clip.source_kind == SOURCE_KIND_VIDEO_AUDIO_PROCESSED:
            return self.get_processed_dialogue()
        if clip.source_kind == SOURCE_KIND_VIDEO_AUDIO:
            return self._fit_length(self._decode(self.project.video.path, video_audio=True), self.n)
        if not clip.source_path or not Path(clip.source_path).is_file():
            raise RenderError(f"Missing audio asset for clip '{clip.name or clip.id}': {clip.source_path}")
        return self._decode(clip.source_path)

    # ---------------------------------------------------------------- clips
    def render_clip(self, clip: AudioClip) -> np.ndarray:
        """Render one clip to its own duration (trim/loop/pitch/pan/fade/gain)."""
        src = self._load_clip_source(clip)
        start_s = max(0, int(round(clip.in_point * self.sr)))
        want = max(1, int(round(clip.duration * self.sr)))
        if clip.loop:
            base = src[start_s:] if 0 < start_s < len(src) else src
            audio = dsp.loop_fill(base, want, int(round(max(0.0, clip.loop_crossfade) * self.sr)))
        else:
            segment = src[start_s:start_s + want]
            if len(segment) < want:
                segment = np.pad(segment, ((0, want - len(segment)), (0, 0)))
            audio = segment.astype(np.float32, copy=True)
        if len(audio) < want:  # looped source shorter than requested after loop_fill edge cases
            audio = np.pad(audio, ((0, want - len(audio)), (0, 0)))
        audio = audio[:want].copy()
        if abs(clip.pitch_semitones) > 1e-3:
            audio = pitch_mod.pitch_shift(audio, self.sr, clip.pitch_semitones)
        if abs(clip.pan) > 1e-4:
            audio = dsp.apply_pan(audio, clip.pan)
        audio = dsp.apply_fades(audio, self.sr, clip.fade_in, clip.fade_out, clip.fade_curve)
        gain = float(dsp.db_to_lin(clip.gain_db))
        return (audio * gain).astype(np.float32)

    def render_track(self, track: TrackInfo, approved: Sequence[AudioClip]) -> np.ndarray:
        buf = np.zeros((self.n, 2), dtype=np.float32)
        for clip in approved:
            if clip.track != track.id:
                continue
            audio = self.render_clip(clip)
            start = int(round(clip.start * self.sr))
            if start >= self.n:
                continue
            if start < 0:
                audio = audio[-start:]
                start = 0
            end = min(self.n, start + len(audio))
            if end > start:
                buf[start:end] += audio[: end - start]
        points = [(p.time, p.gain_db) for p in track.automation]
        return dsp.apply_gain_automation(buf, self.sr, points, track.gain_db)

    def _approved_clips(self) -> list[AudioClip]:
        return [c for c in self.design.clips if c.enabled and c.status == STATUS_APPROVED]

    def _stem_cache_key(self, track: TrackInfo, approved: Sequence[AudioClip]) -> str:
        """Content key for a track stem: same settings+clips+files → same stem."""
        video = self.project.video
        try:
            vstat = Path(video.path).stat()
            video_info = [str(video.path), int(vstat.st_size), int(vstat.st_mtime_ns)]
        except OSError:
            video_info = [str(video.path), 0, 0]
        clips: list[list[Any]] = []
        for clip in approved:
            if clip.track != track.id:
                continue
            src_stat = None
            if clip.source_path:
                try:
                    cstat = Path(clip.source_path).stat()
                    src_stat = [int(cstat.st_size), int(cstat.st_mtime_ns)]
                except OSError:
                    src_stat = None
            clips.append([
                clip.id, clip.asset_id, clip.source_path, src_stat, clip.source_kind,
                clip.start, clip.duration, clip.in_point, clip.gain_db,
                clip.fade_in, clip.fade_out, clip.fade_curve, clip.pitch_semitones,
                clip.pan, clip.loop, clip.loop_crossfade,
            ])
        payload = {
            "sr": self.sr, "n": self.n, "video": video_info,
            "voice": to_dict(self.design.voice),
            "track": [track.id, track.role, track.gain_db, [[p.time, p.gain_db] for p in track.automation]],
            "clips": clips,
        }
        return sha256_text("stem-v1", payload)

    def _validate_sources(self, approved: Sequence[AudioClip]) -> None:
        missing = [
            f"{c.name or c.id} ({c.source_path})"
            for c in approved
            if c.source_kind in (SOURCE_KIND_ASSET, SOURCE_KIND_SYNTH) and (not c.source_path or not Path(c.source_path).is_file())
        ]
        if missing:
            raise RenderError("Missing audio assets: " + ", ".join(missing[:6]))
        needs_video_audio = any(
            c.source_kind in (SOURCE_KIND_VIDEO_AUDIO, SOURCE_KIND_VIDEO_AUDIO_PROCESSED) for c in approved
        )
        if needs_video_audio and not Path(self.project.video.path).is_file():
            raise RenderError(f"Original video file not found: {self.project.video.path}")

    # ------------------------------------------------------------ mastering
    def _limit_to_ceiling(self, signal: np.ndarray, ceiling_db: float) -> tuple[np.ndarray, int]:
        ceiling = float(ceiling_db)
        out = signal
        iterations = 0
        for iterations in range(1, 8):
            out = dsp.limiter(out, self.sr, ceiling_db=ceiling)
            tp = loudness.true_peak_db(out, self.sr)
            excess = tp - ceiling_db
            if excess <= 0.0:
                break
            ceiling -= excess + 0.03
        return out, iterations

    def master(self, mix: np.ndarray) -> tuple[np.ndarray, float, int]:
        master = self.design.master
        out = mix.astype(np.float32, copy=True)
        if master.highpass_hz and master.highpass_hz > 0:
            out = dsp.freq_filter(out, self.sr, dsp.hp_response(float(master.highpass_hz), 2, self.sr))
        if not np.any(out):
            return out, 0.0, 0
        gain_db = 0.0
        if master.target_lufs is not None:
            current = loudness.integrated_lufs(out, self.sr)
            if np.isfinite(current):
                gain_db = float(np.clip(float(master.target_lufs) - current, -24.0, 24.0))
                out = (out * float(dsp.db_to_lin(gain_db))).astype(np.float32)
        iterations = 0
        if master.limiter and master.true_peak_db is not None:
            out, iterations = self._limit_to_ceiling(out, float(master.true_peak_db))
            # One refinement pass: limiting lowers loudness; nudge pre-gain up if we
            # fell short of the target, keeping true peak under control.
            if master.target_lufs is not None:
                for _ in range(2):
                    measured = loudness.integrated_lufs(out, self.sr)
                    if not np.isfinite(measured):
                        break
                    delta = float(master.target_lufs) - measured
                    if abs(delta) < 0.3:
                        break
                    if delta > 0:
                        trial = (out * float(dsp.db_to_lin(delta))).astype(np.float32)
                        trial, _ = self._limit_to_ceiling(trial, float(master.true_peak_db))
                        gain_db += delta
                        out = trial
                    else:
                        out = (out * float(dsp.db_to_lin(delta))).astype(np.float32)
                        gain_db += delta
                        break
        return out, gain_db, iterations

    # --------------------------------------------------------------- render
    def render(self) -> RenderResult:
        t0 = time.time()
        design = self.design
        self.n = max(1, int(round(float(self.project.video.duration) * self.sr)))
        approved = self._approved_clips()
        run_with_progress(self.progress, 3, "Checking audio sources…")
        self._validate_sources(approved)

        stems: dict[str, np.ndarray] = {}
        stem_loudness: dict[str, dict] = {}
        tracks = design.tracks
        for i, track in enumerate(tracks):
            run_with_progress(self.progress, 8 + int(57 * i / max(1, len(tracks))), f"Rendering {track.name}…")
            track_clips = [c for c in approved if c.track == track.id]
            if not track_clips:  # nothing on this track → no stem at all
                continue
            cache_key = self._stem_cache_key(track, track_clips)
            cached = _stem_cache_get(cache_key)
            if cached is not None:
                buf, stats = cached[0], dict(cached[1])
                if np.any(buf):
                    stems[track.id] = buf
                    stem_loudness[track.id] = stats
                continue
            buf = self.render_track(track, approved)
            if np.any(buf):
                stems[track.id] = buf
                stats = loudness.measure(buf, self.sr, with_true_peak=False)
                stem_loudness[track.id] = stats
                _stem_cache_put(cache_key, buf, stats)

        run_with_progress(self.progress, 68, "Ducking and balancing…")
        solo_ids = {t.id for t in tracks if t.solo}
        audible = [t for t in tracks if t.id in stems and not t.muted and (not solo_ids or t.id in solo_ids)]
        audible_ids = {t.id for t in audible}

        dialogue_roles = {"dialogue", "voice"}
        dialogue_bus: Optional[np.ndarray] = None
        for track in tracks:
            if track.id in audible_ids and track.role in dialogue_roles:
                dialogue_bus = stems[track.id].copy() if dialogue_bus is None else dialogue_bus + stems[track.id]

        duck = design.ducking
        duck_map = {"music": duck.music_db, "ambient": duck.ambient_db, "cinematic": duck.cinematic_db, "sfx": duck.sfx_db}
        if duck.enabled and dialogue_bus is not None:
            for track in tracks:
                if track.id not in stems or track.role not in DUCKED_ROLES:
                    continue
                duck_db = float(duck_map.get(track.role, 0.0))
                if duck_db >= 0:
                    continue
                curve = dsp.duck_gain_curve(
                    dialogue_bus, self.sr, self.n, duck_db,
                    threshold_db=float(duck.threshold_db), attack=float(duck.attack), release=float(duck.release),
                )
                if float(np.min(curve)) < 0.999:
                    stems[track.id] = (stems[track.id] * curve[:, None]).astype(np.float32)
                    stem_loudness[track.id] = loudness.measure(stems[track.id], self.sr, with_true_peak=False)

        pre = np.zeros((self.n, 2), dtype=np.float32)
        for track in tracks:
            if track.id in audible_ids:
                pre += stems[track.id]
        pre_loudness = loudness.measure(pre, self.sr, with_true_peak=True)

        run_with_progress(self.progress, 82, "Mastering final mix…")
        mix, gain_db, iterations = self.master(pre)
        mix = mix[: self.n].astype(np.float32)
        final_loudness = loudness.measure(mix, self.sr, with_true_peak=True)

        result = RenderResult(
            sample_rate=self.sr,
            duration=self.duration,
            stems=stems,
            active_stems={tid: stems[tid] for tid in audible_ids if tid in stems},
            mix=mix,
            loudness=final_loudness,
            pre_master_loudness=pre_loudness,
            stem_loudness=stem_loudness,
            master_gain_db=gain_db,
            limiter_iterations=iterations,
            warnings=list(self.warnings),
            render_seconds=time.time() - t0,
            processed_dialogue_report=self.processed_dialogue_report,
            track_roles={t.id: t.role for t in tracks},
        )
        run_with_progress(self.progress, 100, "Render complete")
        return result

    # ------------------------------------------------------ single previews
    def render_track_preview(self, track_id: str) -> np.ndarray:
        track = find_track(self.design, track_id)
        if track is None:
            raise RenderError(f"Unknown track: {track_id}")
        approved = self._approved_clips()
        buf = self.render_track(track, approved)
        duck = self.design.ducking
        duck_map = {"music": duck.music_db, "ambient": duck.ambient_db, "cinematic": duck.cinematic_db, "sfx": duck.sfx_db}
        if duck.enabled and track.role in DUCKED_ROLES and duck_map.get(track.role, 0.0) < 0:
            dialogue_bus: Optional[np.ndarray] = None
            for other in self.design.tracks:
                if other.role in ("dialogue", "voice") and other.id != track_id:
                    d = self.render_track(other, approved)
                    dialogue_bus = d if dialogue_bus is None else dialogue_bus + d
            if dialogue_bus is not None:
                curve = dsp.duck_gain_curve(
                    dialogue_bus, self.sr, self.n, float(duck_map[track.role]),
                    threshold_db=float(duck.threshold_db), attack=float(duck.attack), release=float(duck.release),
                )
                buf = (buf * curve[:, None]).astype(np.float32)
        return buf


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def render_project(project: Project, config: Any = None, progress=None) -> RenderResult:
    return AudioRenderer(project, config, progress).render()


def render_clip_audio(project: Project, config: Any, clip: AudioClip) -> np.ndarray:
    return AudioRenderer(project, config).render_clip(clip)


def render_track_audio(project: Project, config: Any, track_id: str) -> np.ndarray:
    return AudioRenderer(project, config).render_track_preview(track_id)
