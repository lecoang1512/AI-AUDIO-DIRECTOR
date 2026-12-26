"""Sound design, QC and loudness reports (Markdown / CSV / JSON)."""

from __future__ import annotations

import csv
import io as _io
from typing import Any, Optional

from app.core.models import TRACK_ORDER, Project, SoundDesign, to_dict
from app.core.presets import get_design_preset, get_mastering_preset
from app.core.util import format_clock, now_iso
from app.version import APP_NAME, __version__


def _esc(text: Any) -> str:
    return str(text if text is not None else "").replace("|", "\\|").replace("\n", " ").strip()


def _fmt_num(value: Any, digits: int = 1, suffix: str = "") -> str:
    if value is None:
        return "–"
    try:
        return f"{float(value):.{digits}f}{suffix}"
    except (TypeError, ValueError):
        return str(value)


def _fmt_lufs(stats: Optional[dict]) -> str:
    if not stats:
        return "–"
    value = stats.get("integrated_lufs")
    return f"{value:.1f} LUFS" if value is not None else "silent"


def build_clips_csv(design: Optional[SoundDesign]) -> str:
    buffer = _io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([
        "track", "role", "status", "start_s", "end_s", "duration_s", "asset", "source_path",
        "gain_db", "fade_in_s", "fade_out_s", "loop", "pitch_semitones", "intensity", "reason",
    ])
    if design is not None:
        order = {tid: i for i, tid in enumerate(TRACK_ORDER)}
        for clip in sorted(design.clips, key=lambda c: (order.get(c.track, 99), c.start)):
            writer.writerow([
                clip.track, clip.role, clip.status, f"{clip.start:.3f}", f"{clip.end:.3f}", f"{clip.duration:.3f}",
                clip.name, clip.source_path, f"{clip.gain_db:.1f}", f"{clip.fade_in:.3f}", f"{clip.fade_out:.3f}",
                int(bool(clip.loop)), f"{clip.pitch_semitones:.1f}", f"{clip.intensity:.2f}", clip.reason,
            ])
    return buffer.getvalue()


def build_sound_design_report(
    project: Project,
    render: Any = None,
    qc: Any = None,
    library: Any = None,
) -> str:
    design = project.design
    video = project.video
    analysis = project.analysis
    lines: list[str] = [
        f"# Sound Design Report — {_esc(project.name)}",
        "",
        f"*Generated {now_iso()} · {APP_NAME} v{__version__}*",
        "",
    ]

    # ------------------------------------------------------------- video
    lines += ["## 1. Video", ""]
    if video is not None:
        lines += [
            "| Field | Value |",
            "|---|---|",
            f"| File | `{_esc(video.path)}` |",
            f"| Duration | {format_clock(video.duration)} ({video.duration:.2f} s) |",
            f"| Resolution | {video.width}×{video.height} @ {video.fps:.2f} fps |",
            f"| Codecs | video `{_esc(video.video_codec or '–')}`, audio `{_esc(video.audio_codec or 'none')}` |",
            f"| Audio stream | {'yes' if video.has_audio else 'no'} ({video.sample_rate} Hz, {video.channels} ch) |",
            "",
        ]
    else:
        lines += ["No video imported.", ""]

    # ---------------------------------------------------------- analysis
    lines += ["## 2. AI video analysis", ""]
    if analysis is not None:
        info = analysis.provider_info or {}
        lines += [
            f"- Analysis mode: **{info.get('mode', 'heuristic')}** — vision: `{info.get('vision', 'none')}`, "
            f"language model: `{info.get('llm', 'none')}`, cached result: `{info.get('cached', False)}`",
            f"- Analyzer version: {analysis.analyzer_version or '–'}",
        ]
        stt = info.get("stt") or {}
        if stt:
            note = stt.get("note") or ""
            lines.append(f"- Speech-to-text: `{stt.get('provider', 'none')}` {('— ' + _esc(note)) if note else ''}")
        if analysis.summary:
            lines += ["", f"**Summary:** {analysis.summary}"]
        if analysis.emotional_arc:
            lines += ["", f"**Emotional arc:** {analysis.emotional_arc}"]
        lines += ["", "### Scenes", "", "| # | Start | End | Environment | Emotion | Mood | Energy | Importance | Dialogue | Description |", "|---|---|---|---|---|---|---|---|---|---|"]
        for scene in analysis.scenes:
            lines.append(
                f"| {scene.index + 1} | {scene.start:.2f}s | {scene.end:.2f}s | {_esc(scene.environment)} | {_esc(scene.emotion)} | "
                f"{_esc(scene.mood)} | {scene.energy:.2f} | {scene.importance:.2f} | "
                f"{'yes' if scene.dialogue_present else 'no'} ({scene.dialogue_density:.0%}) | {_esc(scene.description)[:220]} |"
            )
        lines.append("")
        if analysis.key_moments:
            lines += ["### Key moments", "", "| Time | End | Type | Importance | Description |", "|---|---|---|---|---|"]
            for moment in analysis.key_moments[:20]:
                lines.append(
                    f"| {float(moment.get('time', 0.0)):.2f}s | {float(moment.get('end', 0.0)):.2f}s | {_esc(moment.get('type', ''))} | "
                    f"{_fmt_num(moment.get('importance'), 2)} | {_esc(moment.get('description', ''))[:180]} |"
                )
            lines.append("")
        if analysis.transcript:
            lines += [f"### Transcript ({len(analysis.transcript)} segment(s), speakers: {', '.join(analysis.speakers) or 'n/a'})", "", "| Start | End | Speaker | Key | Text |", "|---|---|---|---|---|"]
            for seg in analysis.transcript[:25]:
                lines.append(f"| {seg.start:.2f}s | {seg.end:.2f}s | {_esc(seg.speaker)} | {'★' if seg.is_key_statement else ''} | {_esc(seg.text)[:200]} |")
            if len(analysis.transcript) > 25:
                lines += ["", f"*…and {len(analysis.transcript) - 25} more segment(s) in the project file.*"]
            lines.append("")
        else:
            lines += ["*No transcript available (speech-to-text provider not configured, or no speech detected).*", ""]
    else:
        lines += ["No analysis available.", ""]

    # ------------------------------------------------------------- design
    lines += ["## 3. Sound design plan", ""]
    if design is not None:
        preset = get_design_preset(design.preset_id)
        approved_n = sum(1 for c in design.clips if c.status == "approved")
        proposed_n = sum(1 for c in design.clips if c.status == "proposed")
        rejected_n = sum(1 for c in design.clips if c.status == "rejected")
        lines += [
            f"- Preset: **{preset.get('name', design.preset_id)}** (`{design.preset_id}`) — {_esc(preset.get('description', ''))}",
            f"- Mode: **{design.mode}**",
            f"- Clips: {len(design.clips)} total — {approved_n} approved, {proposed_n} proposed, {rejected_n} rejected",
        ]
        if design.stats.get("generated_at"):
            lines.append(f"- Generated: {design.stats.get('generated_at')}")
        lines.append("")
        if design.notes:
            lines += ["**Director notes**", ""] + [f"- {_esc(note)}" for note in design.notes] + [""]
        order = {tid: i for i, tid in enumerate(TRACK_ORDER)}
        for track in sorted(design.tracks, key=lambda t: order.get(t.id, 99)):
            clips = sorted([c for c in design.clips if c.track == track.id], key=lambda c: c.start)
            if not clips:
                continue
            flags = []
            if track.muted:
                flags.append("muted")
            if track.solo:
                flags.append("solo")
            if abs(track.gain_db) > 0.01:
                flags.append(f"{track.gain_db:+.1f} dB")
            lines += [f"### {track.name}" + (f" ({', '.join(flags)})" if flags else ""), "",
                      "| Start | End | Sound | Gain | Fade in/out | Loop | Status | Why |", "|---|---|---|---|---|---|---|---|"]
            for clip in clips:
                fades = f"{clip.fade_in:.2f}/{clip.fade_out:.2f} s"
                lines.append(
                    f"| {clip.start:.2f}s | {clip.end:.2f}s | {_esc(clip.name)} | {clip.gain_db:+.1f} dB | {fades} | "
                    f"{'yes' if clip.loop else 'no'} | {clip.status} | {_esc(clip.reason)[:200]} |"
                )
            lines.append("")
    else:
        lines += ["No sound design has been generated yet.", ""]

    # ------------------------------------------------------------- voice
    lines += ["## 4. Voice enhancement", ""]
    if design is not None:
        voice = design.voice
        if voice.enabled:
            lines += [
                f"- Profile: **{voice.profile}** — denoise {voice.denoise_strength:.2f}, hum removal {'on' if voice.hum_removal else 'off'}, "
                f"EQ presence {voice.presence_db:+.1f} dB / low-mid {voice.lowmid_cut_db:+.1f} dB, compressor ratio {voice.comp_ratio:.1f} "
                f"@ {voice.comp_threshold_db:.0f} dB, de-esser {voice.deess_strength:.2f}, target {voice.normalize_lufs} LUFS",
                "",
            ]
        else:
            lines += ["- Voice enhancement is **disabled** — the original camera audio is used as the dialogue bus.", ""]
        rep = getattr(render, "processed_dialogue_report", None) if render is not None else None
        if rep:
            lines += ["| Metric | Before | After |", "|---|---|---|",
                      f"| Integrated loudness | {_fmt_num(rep.get('loudness_before_lufs'), 2, ' LUFS')} | {_fmt_num(rep.get('loudness_after_lufs'), 2, ' LUFS')} |",
                      f"| Noise floor (quietest 10% frames) | {_fmt_num(rep.get('noise_floor_before_db'), 2, ' dBFS')} | {_fmt_num(rep.get('noise_floor_after_db'), 2, ' dBFS')} |",
                      "",
                      f"- Hum detected: {rep.get('hum_detected_hz') or 'none'}; clipping events detected in source: {rep.get('clipping_events', 0)}; "
                      f"normalisation gain applied: {_fmt_num(rep.get('gain_applied_db'), 2, ' dB')}; processing time: {_fmt_num(rep.get('processing_seconds'), 2, ' s')}",
                      ""]
    else:
        lines += ["–", ""]

    # ------------------------------------------------------ mixing/master
    lines += ["## 5. Mixing and mastering", ""]
    if design is not None:
        duck = design.ducking
        master = design.master
        lines += [
            f"- Ducking: {'enabled' if duck.enabled else 'disabled'} — music {duck.music_db:+.1f} dB, ambient {duck.ambient_db:+.1f} dB, "
            f"cinematic {duck.cinematic_db:+.1f} dB while dialogue is above {duck.threshold_db:.0f} dBFS "
            f"(attack {duck.attack:.2f}s, release {duck.release:.2f}s)",
            f"- Mastering: preset `{master.preset}` — target {master.target_lufs} LUFS, true peak ceiling {master.true_peak_db} dBTP, "
            f"high-pass {master.highpass_hz:.0f} Hz, limiter {'on' if master.limiter else 'off'}, {master.sample_rate} Hz / {master.bit_depth}-bit",
            "",
        ]
    if render is not None:
        l = render.loudness or {}
        pre = render.pre_master_loudness or {}
        lines += [
            "### Loudness summary", "",
            "| Metric | Pre-master | Final mix |", "|---|---|---|",
            f"| Integrated loudness | {_fmt_lufs(pre)} | {_fmt_lufs(l)} |",
            f"| Short-term max | {_fmt_num(pre.get('short_term_max_lufs'), 1, ' LUFS')} | {_fmt_num(l.get('short_term_max_lufs'), 1, ' LUFS')} |",
            f"| Loudness range (LRA) | {_fmt_num(pre.get('loudness_range_lu'), 1, ' LU')} | {_fmt_num(l.get('loudness_range_lu'), 1, ' LU')} |",
            f"| True peak | {_fmt_num(pre.get('true_peak_db'), 2, ' dBTP')} | {_fmt_num(l.get('true_peak_db'), 2, ' dBTP')} |",
            f"| Sample peak | {_fmt_num(pre.get('sample_peak_db'), 2, ' dBFS')} | {_fmt_num(l.get('sample_peak_db'), 2, ' dBFS')} |",
            "",
            f"- Master gain applied: {render.master_gain_db:+.2f} dB; limiter iterations: {render.limiter_iterations}; render time: {render.render_seconds:.2f} s",
            "",
        ]
        if render.stem_loudness:
            lines += ["### Stems (post-fader, post-automation/ducking, pre-mastering)", "", "| Track | Integrated | Peak (sample) |", "|---|---|---|"]
            for track_id in TRACK_ORDER:
                if track_id in render.stem_loudness:
                    st = render.stem_loudness[track_id]
                    lines.append(f"| {track_id} | {_fmt_lufs(st)} | {_fmt_num(st.get('sample_peak_db'), 2, ' dBFS')} |")
            lines.append("")
        if render.warnings:
            lines += ["**Render warnings**", ""] + [f"- {_esc(w)}" for w in render.warnings] + [""]

    # ---------------------------------------------------------------- QC
    lines += ["## 6. Quality control", ""]
    if qc is not None:
        lines += [f"**Status: {qc.status}** — {len(qc.errors)} error(s), {len(qc.warnings)} warning(s)", ""]
        if qc.issues:
            lines += ["| Severity | Code | Time | Message | Suggestion |", "|---|---|---|---|---|"]
            for issue in qc.issues:
                t = f"{issue.time:.2f}s" if issue.time is not None else ""
                lines.append(f"| {issue.severity} | {issue.code} | {t} | {_esc(issue.message)} | {_esc(issue.suggestion)} |")
            lines.append("")
        else:
            lines += ["No issues found.", ""]
    else:
        lines += ["QC has not been run yet (run Render Preview or Export).", ""]

    # ------------------------------------------------------------ licensing
    lines += ["## 7. Audio assets and licensing", ""]
    seen: dict[str, dict] = {}
    if design is not None:
        for clip in design.clips:
            if clip.asset_id and clip.asset_id not in seen:
                asset = None
                if library is not None:
                    try:
                        asset = library.get(clip.asset_id)
                    except Exception:
                        asset = None
                seen[clip.asset_id] = {
                    "name": clip.name, "path": clip.source_path,
                    "license": getattr(asset, "license", "") or "not recorded",
                    "attribution": getattr(asset, "attribution", "") or "not recorded",
                }
    if seen:
        lines += ["| Asset | License | Attribution | Path |", "|---|---|---|---|"]
        for item in sorted(seen.values(), key=lambda x: x["name"].lower()):
            lines.append(f"| {_esc(item['name'])} | {_esc(item['license'])} | {_esc(item['attribution'])} | `{_esc(item['path'])}` |")
        lines.append("")
    else:
        lines += ["No library assets used.", ""]

    lines += ["---", f"*{APP_NAME} v{__version__} — report generated automatically. Verify levels and licensing before publishing.*", ""]
    return "\n".join(lines)


def build_qc_report(qc: Any) -> str:
    lines = [
        "# Quality Control Report",
        "",
        f"*Generated {now_iso()} · {APP_NAME} v{__version__}*",
        "",
        f"## Status: {qc.status}",
        "",
        f"- Errors: {len(qc.errors)}",
        f"- Warnings: {len(qc.warnings)}",
        f"- Total issues: {len(qc.issues)}",
        "",
    ]
    stats = qc.stats or {}
    if stats:
        lines += ["## Stats", "", "| Key | Value |", "|---|---|"]
        for key, value in stats.items():
            lines.append(f"| {key} | {_esc(value)} |")
        lines.append("")
    if qc.issues:
        lines += ["## Issues", "", "| Severity | Code | Time | Message | Suggestion |", "|---|---|---|---|---|"]
        for issue in qc.issues:
            t = f"{issue.time:.2f}s" if issue.time is not None else ""
            lines.append(f"| {issue.severity} | {issue.code} | {t} | {_esc(issue.message)} | {_esc(issue.suggestion)} |")
        lines.append("")
    else:
        lines += ["No issues found.", ""]
    return "\n".join(lines)


def build_report_json(project: Project, render: Any = None, qc: Any = None) -> dict:
    return {
        "generated_at": now_iso(),
        "app_version": __version__,
        "project": {"name": project.name, "id": project.id, "video": to_dict(project.video) if project.video else None},
        "design": to_dict(project.design) if project.design else None,
        "analysis_summary": {
            "summary": project.analysis.summary if project.analysis else "",
            "emotional_arc": project.analysis.emotional_arc if project.analysis else "",
            "scenes": len(project.analysis.scenes) if project.analysis else 0,
            "provider_info": project.analysis.provider_info if project.analysis else {},
        },
        "render": render.summary() if render is not None else None,
        "qc": qc.to_dict() if qc is not None else None,
    }
