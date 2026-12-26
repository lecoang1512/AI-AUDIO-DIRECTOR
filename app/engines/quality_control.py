"""Quality control checks run before preview/export.

Checks: missing media, invalid timestamps, overlaps without crossfade, abrupt
transitions, short/unnatural loops, clipping, excessive loudness, dialogue
masking, A/V sync and silent mixes.  Each issue carries a severity, a machine
readable code, an optional timestamp and a suggestion.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.audio import io
from app.core.models import (
    SOURCE_KIND_ASSET,
    SOURCE_KIND_VIDEO_AUDIO,
    SOURCE_KIND_VIDEO_AUDIO_PROCESSED,
    Project,
    active_clips,
)

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
DIALOGUE_ROLES = ("dialogue", "voice")
BED_ROLES = ("music", "ambient", "sfx", "cinematic")


@dataclass
class QCIssue:
    severity: str
    code: str
    message: str
    time: Optional[float] = None
    suggestion: str = ""

    def to_dict(self) -> dict:
        return {
            "severity": self.severity, "code": self.code, "message": self.message,
            "time": round(self.time, 2) if self.time is not None else None,
            "suggestion": self.suggestion,
        }


@dataclass
class QCReport:
    issues: list[QCIssue] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    @property
    def errors(self) -> list[QCIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[QCIssue]:
        return [i for i in self.issues if i.severity == "warning"]

    @property
    def status(self) -> str:
        if self.errors:
            return "FAIL"
        if self.warnings:
            return "PASS WITH WARNINGS"
        return "PASS"

    def to_dict(self) -> dict:
        return {
            "status": self.status,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "issues": [i.to_dict() for i in self.issues],
            "stats": self.stats,
        }


def _dialogue_masking(render: Any) -> tuple[Optional[float], Optional[float], int]:
    """Return (first_time, worst_bed_minus_dialogue_db, masking_frames)."""
    sr = int(render.sample_rate)
    roles = getattr(render, "track_roles", {}) or {}
    dialogue = None
    bed = None
    for track_id, arr in render.active_stems.items():
        role = roles.get(track_id, "")
        if role in DIALOGUE_ROLES:
            dialogue = arr if dialogue is None else dialogue + arr
        elif role in BED_ROLES:
            bed = arr if bed is None else bed + arr
    if dialogue is None or bed is None or len(dialogue) == 0:
        return None, None, 0
    hop = int(0.1 * sr)
    frames = min(len(dialogue), len(bed)) // hop
    if frames < 1:
        return None, None, 0
    d = dialogue[: frames * hop].reshape(frames, hop, -1).astype(np.float64)
    b = bed[: frames * hop].reshape(frames, hop, -1).astype(np.float64)
    d_db = 20.0 * np.log10(np.maximum(np.sqrt(np.mean(d * d, axis=(1, 2))), 1e-9))
    b_db = 20.0 * np.log10(np.maximum(np.sqrt(np.mean(b * b, axis=(1, 2))), 1e-9))
    active = d_db > -40.0
    if not np.any(active):
        return None, None, 0
    # Ignore onset/offset ramp frames: only judge frames where dialogue is within
    # 6 dB of its typical level for this render (sustained speech).
    speech_level = float(np.median(d_db[active]))
    strong = active & (d_db > speech_level - 6.0)
    if not np.any(strong):
        cutoff = float(np.percentile(d_db[active], 60.0))
        strong = active & (d_db >= cutoff)
    diff = b_db - d_db
    masking = strong & (diff > -6.0) & (b_db > -55.0)
    count = int(np.sum(masking))
    worst = float(np.max(diff[strong]))
    first = float(np.argmax(masking) * hop / sr) if count else None
    return first, worst, count


def _loop_seam_issue(path: str, ffmpeg: str = "ffmpeg") -> Optional[float]:
    """RMS difference (dB) between first and last 50 ms of a loop asset."""
    try:
        audio = io.decode_audio(path, sr=48000, channels=1, ffmpeg=ffmpeg)
    except io.AudioIOError:
        return None
    if len(audio) < 4800:
        return None
    tail = audio[-2400:, 0] if len(audio) > 2400 else audio[:, 0]
    head = audio[:2400, 0]
    rms_head = float(np.sqrt(np.mean(head.astype(np.float64) ** 2)))
    rms_tail = float(np.sqrt(np.mean(tail.astype(np.float64) ** 2)))
    if rms_head < 1e-6 or rms_tail < 1e-6:
        return None
    return abs(20.0 * np.log10(rms_head / max(rms_tail, 1e-9)))


def run_quality_control(project: Project, render: Any = None, config: Any = None) -> QCReport:
    issues: list[QCIssue] = []
    design = project.design
    video = project.video
    duration = float(video.duration) if video else 0.0
    ffmpeg = getattr(config, "ffmpeg", "ffmpeg") if config else "ffmpeg"

    if video is None or not video.path:
        issues.append(QCIssue("error", "missing_media", "No video has been imported into the project.", suggestion="Import a video file."))
    elif not Path(video.path).is_file():
        issues.append(QCIssue("error", "missing_media", f"Original video file is missing: {video.path}", suggestion="Restore the file or re-import the video."))
    if design is None:
        issues.append(QCIssue("warning", "no_design", "No sound design exists yet.", suggestion="Run Generate Sound Design."))
        report = QCReport(issues=issues, stats={"duration": round(duration, 2), "clips": 0})
        report.issues.sort(key=lambda i: (SEVERITY_ORDER.get(i.severity, 9), i.time or 0.0))
        return report

    approved = active_clips(design)
    approved_ids = {c.id for c in approved}
    proposed = [c for c in design.clips if c.status == "proposed"]
    if proposed:
        issues.append(QCIssue(
            "info", "pending_recommendations",
            f"{len(proposed)} recommendation(s) in Director mode are still awaiting a decision and will NOT be rendered.",
            suggestion="Review the Recommendations tab and approve/reject proposed clips.",
        ))

    # Missing assets / media
    for clip in design.clips:
        if clip.id not in approved_ids:
            continue
        if clip.source_kind == SOURCE_KIND_ASSET and (not clip.source_path or not Path(clip.source_path).is_file()):
            issues.append(QCIssue(
                "error", "missing_asset", f"Audio asset missing for clip '{clip.name or clip.id}': {clip.source_path}",
                time=clip.start, suggestion="Relink/replace the asset in the clip properties or re-import it into the library.",
            ))
        elif clip.source_kind in (SOURCE_KIND_VIDEO_AUDIO, SOURCE_KIND_VIDEO_AUDIO_PROCESSED) and (video is None or not Path(video.path).is_file()):
            issues.append(QCIssue("error", "missing_media", "Dialogue clip references the original video, which is missing.", time=clip.start))

    # Timestamps / fades
    for clip in approved:
        label = f"'{clip.name or clip.id}' ({clip.track})"
        if clip.start < -1e-3:
            issues.append(QCIssue("error", "invalid_timestamp", f"Clip {label} starts before 0s ({clip.start:.2f}s).", time=0.0))
        if clip.duration <= 0.01:
            issues.append(QCIssue("error", "invalid_timestamp", f"Clip {label} has an invalid duration ({clip.duration:.3f}s).", time=clip.start))
        if clip.in_point < -1e-4:
            issues.append(QCIssue("error", "invalid_timestamp", f"Clip {label} has a negative in-point.", time=clip.start))
        if duration and clip.start >= duration - 0.01:
            issues.append(QCIssue("error", "invalid_timestamp", f"Clip {label} starts at/after the end of the video ({clip.start:.2f}s ≥ {duration:.2f}s).", time=clip.start))
        elif duration and clip.end > duration + 0.05:
            issues.append(QCIssue("warning", "exceeds_timeline", f"Clip {label} extends past the end of the video by {clip.end - duration:.2f}s and will be truncated.", time=clip.start))
        if clip.fade_in < 0 or clip.fade_out < 0:
            issues.append(QCIssue("warning", "invalid_fade", f"Clip {label} has a negative fade time.", time=clip.start))
        elif clip.fade_in + clip.fade_out > clip.duration + 0.01:
            issues.append(QCIssue("warning", "invalid_fade", f"Clip {label} fades are longer than the clip; they will be scaled down at render.", time=clip.start))

    # Overlaps without crossfade (same track)
    by_track: dict[str, list] = {}
    for clip in approved:
        by_track.setdefault(clip.track, []).append(clip)
    for track_id, clips in by_track.items():
        ordered = sorted(clips, key=lambda c: c.start)
        for prev, cur in zip(ordered, ordered[1:]):
            overlap = prev.end - cur.start
            if overlap <= 0.02:
                continue
            covered = min(prev.fade_out, cur.fade_in) >= overlap * 0.85
            if not covered:
                issues.append(QCIssue(
                    "warning", "overlap_no_crossfade",
                    f"Overlapping clips on {track_id} between {cur.start:.2f}s and {min(prev.end, cur.end):.2f}s without a matching crossfade ({prev.name} → {cur.name}).",
                    time=cur.start, suggestion="Add fade-out/fade-in covering the overlap or move one clip.",
                ))

    # Abrupt transitions on generated beds/effects
    for clip in approved:
        if clip.role not in ("music", "ambient", "cinematic") or clip.duration < 0.4:
            continue
        if clip.fade_in <= 1e-4 and clip.start > 0.05:
            issues.append(QCIssue(
                "warning", "abrupt_transition", f"{clip.name} ({clip.track}) starts abruptly at {clip.start:.2f}s with no fade-in.",
                time=clip.start, suggestion="Add a short fade-in (e.g. 0.05–1.0 s) to avoid a click/pop.",
            ))
        if clip.fade_out <= 1e-4 and duration and clip.end < duration - 0.05:
            issues.append(QCIssue(
                "warning", "abrupt_transition", f"{clip.name} ({clip.track}) ends abruptly at {clip.end:.2f}s with no fade-out.",
                time=clip.end, suggestion="Add a short fade-out.",
            ))

    # Loop sanity
    checked_loops: set[str] = set()
    for clip in approved:
        if not clip.loop:
            continue
        if clip.duration < 0.5 and clip.role in ("music", "ambient"):
            issues.append(QCIssue("info", "short_loop", f"Looped clip {clip.name} on {clip.track} is very short ({clip.duration:.2f}s).", time=clip.start))
        if clip.source_kind == SOURCE_KIND_ASSET and clip.source_path and Path(clip.source_path).is_file() and clip.source_path not in checked_loops and len(checked_loops) < 8:
            checked_loops.add(clip.source_path)
            try:
                info = io.probe_audio(clip.source_path, getattr(config, "ffprobe", "ffprobe") if config else "ffprobe")
                src_duration = float(info.get("duration") or 0.0)
            except io.AudioIOError:
                src_duration = 0.0
            if 0 < src_duration < 0.6:
                issues.append(QCIssue("warning", "unnatural_loop", f"Looped asset '{clip.name}' is shorter than 0.6s - the loop will sound unnatural.", time=clip.start, suggestion="Use a longer ambience loop or disable looping."))
            elif src_duration >= 3.0:
                seam = _loop_seam_issue(clip.source_path, ffmpeg)
                if seam is not None and seam > 15.0:
                    issues.append(QCIssue(
                        "warning", "unnatural_loop",
                        f"Loop seam of '{clip.name}' may click: head/tail RMS differ by {seam:.1f} dB.",
                        time=clip.start, suggestion="Trim the loop at a quiet point or use the crossfade loop option (already enabled for looped clips).",
                    ))

    # Render-derived checks
    stats: dict[str, Any] = {
        "duration": round(duration, 2),
        "clips_total": len(design.clips),
        "clips_approved": len(approved),
        "clips_proposed": len(proposed),
    }
    if render is not None:
        stats.update({
            "integrated_lufs": render.loudness.get("integrated_lufs"),
            "true_peak_db": render.loudness.get("true_peak_db"),
            "target_lufs": design.master.target_lufs,
            "true_peak_target_db": design.master.true_peak_db,
        })
        if abs(float(render.duration) - duration) > 0.05:
            issues.append(QCIssue("error", "av_sync", f"Rendered audio duration ({render.duration:.3f}s) differs from the video duration ({duration:.3f}s).", suggestion="Re-render; if it persists check the video duration metadata."))
        loud = render.loudness
        master = design.master
        if loud.get("integrated_lufs") is None:
            issues.append(QCIssue("warning", "silent_mix", "The final mix is silent (no audible clips, or all tracks muted/soloed away).", suggestion="Check track mute/solo states and clip statuses."))
        if loud.get("sample_peak_db") is not None and loud["sample_peak_db"] > -0.01:
            issues.append(QCIssue("error", "clipping", f"Final mix sample peak is {loud['sample_peak_db']:.2f} dBFS - clipping risk.", suggestion="Lower the target loudness or enable the true-peak limiter."))
        if master.true_peak_db is not None and loud.get("true_peak_db") is not None and loud["true_peak_db"] > master.true_peak_db + 0.15:
            issues.append(QCIssue("warning", "excessive_peak", f"True peak {loud['true_peak_db']:.2f} dBTP exceeds the {master.true_peak_db:.2f} dBTP target.", suggestion="Enable the limiter or raise headroom."))
        if master.target_lufs is not None and loud.get("integrated_lufs") is not None and abs(loud["integrated_lufs"] - master.target_lufs) > 1.5:
            issues.append(QCIssue("warning", "loudness_off_target", f"Integrated loudness {loud['integrated_lufs']:.1f} LUFS is more than 1.5 LU away from the {master.target_lufs:.1f} LUFS target.", suggestion="Heavy limiting may be preventing the target - lower the target or reduce source peaks."))
        first, worst, count = _dialogue_masking(render)
        stats["dialogue_masking_frames"] = count
        if count > 0:
            issues.append(QCIssue(
                "warning", "dialogue_masking",
                f"Background beds are within 6 dB of dialogue in {count} frame(s) (first at {first:.1f}s, worst bed-vs-dialogue {worst:+.1f} dB).",
                time=first, suggestion="Lower music/SFX levels or increase ducking depth for this preset.",
            ))

    issues.sort(key=lambda i: (SEVERITY_ORDER.get(i.severity, 9), i.time if i.time is not None else -1.0))
    return QCReport(issues=issues, stats=stats)
