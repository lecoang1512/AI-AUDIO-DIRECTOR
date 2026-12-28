"""Báo cáo thiết kế âm thanh, QC và loudness (Markdown / CSV / JSON) — nội dung tiếng Việt.

Tên file và khoá JSON giữ tiếng Anh để ổn định; phần chữ hiển thị cho người dùng là tiếng Việt.
"""

from __future__ import annotations

import csv
import io as _io
from typing import Any, Optional

from app.core.labels_vi import (
    ROLE_VI,
    emotion_vi,
    env_vi,
    moment_type_vi,
    mood_vi,
    qc_status_vi,
    role_vi,
    severity_vi,
    status_vi,
    track_vi,
)
from app.core.models import SOURCE_KIND_SYNTH, TRACK_ORDER, Project, SoundDesign, to_dict
from app.core.presets import get_design_preset
from app.core.util import format_clock, now_iso
from app.version import APP_NAME, __version__

_DIALOGUE_ROLES = ("dialogue", "dialogue_processed")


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
    return f"{value:.1f} LUFS" if value is not None else "im lặng"


def build_clips_csv(design: Optional[SoundDesign]) -> str:
    """CSV kỹ thuật (tiêu đề cột giữ tiếng Anh để dễ xử lý bằng công cụ khác)."""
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
        f"# Báo cáo thiết kế âm thanh — {_esc(project.name)}",
        "",
        f"*Tạo lúc {now_iso()} · {APP_NAME} v{__version__}*",
        "",
    ]

    # ------------------------------------------------------------- video
    lines += ["## 1. Video", ""]
    if video is not None:
        lines += [
            "| Trường | Giá trị |",
            "|---|---|",
            f"| File | `{_esc(video.path)}` |",
            f"| Thời lượng | {format_clock(video.duration)} ({video.duration:.2f} giây) |",
            f"| Độ phân giải | {video.width}×{video.height} @ {video.fps:.2f} fps |",
            f"| Codec | video `{_esc(video.video_codec or '–')}`, audio `{_esc(video.audio_codec or 'không có')}` |",
            f"| Track âm thanh | {'có' if video.has_audio else 'không'} ({video.sample_rate} Hz, {video.channels} kênh) |",
            "",
        ]
    else:
        lines += ["Chưa nhập video.", ""]

    # ---------------------------------------------------------- analysis
    lines += ["## 2. Phân tích video (AI)", ""]
    if analysis is not None:
        info = analysis.provider_info or {}
        mode_vi = "AI (mô hình thị giác/ngôn ngữ)" if info.get("mode") == "ai" else "heuristic cục bộ (offline)"
        lines += [
            f"- Chế độ phân tích: **{mode_vi}** — vision: `{info.get('vision', 'none')}`, "
            f"language model: `{info.get('llm', 'none')}`, dùng cache: `{'có' if info.get('cached') else 'không'}`",
            f"- Phiên bản bộ phân tích: {analysis.analyzer_version or '–'}",
        ]
        stt = info.get("stt") or {}
        if stt:
            note = stt.get("note") or ""
            lines.append(f"- Nhận dạng giọng nói (STT): `{stt.get('provider', 'none')}` {('— ' + _esc(note)) if note else ''}")
        if analysis.summary:
            lines += ["", f"**Tóm tắt:** {analysis.summary}"]
        if analysis.emotional_arc:
            arc = " → ".join(emotion_vi(part.strip()) for part in str(analysis.emotional_arc).split("→"))
            lines += ["", f"**Cung bậc cảm xúc:** {arc}"]
        lines += [
            "", "### Cảnh", "",
            "| # | Bắt đầu | Kết thúc | Bối cảnh | Cảm xúc | Tâm trạng | Năng lượng | Độ quan trọng | Hội thoại | Mô tả |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
        for scene in analysis.scenes:
            lines.append(
                f"| {scene.index + 1} | {scene.start:.2f}s | {scene.end:.2f}s | {_esc(env_vi(scene.environment))} | "
                f"{_esc(emotion_vi(scene.emotion))} | {_esc(mood_vi(scene.mood) or '–')} | {scene.energy:.2f} | "
                f"{scene.importance:.2f} | {'có' if scene.dialogue_present else 'không'} ({scene.dialogue_density:.0%}) | "
                f"{_esc(scene.description)[:240]} |"
            )
        lines.append("")
        if analysis.key_moments:
            lines += ["### Khoảnh khắc quan trọng", "", "| Thời điểm | Kết thúc | Loại | Độ quan trọng | Mô tả |", "|---|---|---|---|---|"]
            for moment in analysis.key_moments[:20]:
                lines.append(
                    f"| {float(moment.get('time', 0.0)):.2f}s | {float(moment.get('end', 0.0)):.2f}s | "
                    f"{_esc(moment_type_vi(moment.get('type', '')))} | {_fmt_num(moment.get('importance'), 2)} | "
                    f"{_esc(moment.get('description', ''))[:180]} |"
                )
            lines.append("")
        if analysis.transcript:
            speakers = ", ".join(analysis.speakers) or "không rõ"
            lines += [f"### Lời thoại ({len(analysis.transcript)} đoạn, người nói: {speakers})", "", "| Bắt đầu | Kết thúc | Người nói | Câu quan trọng | Nội dung |", "|---|---|---|---|---|"]
            for seg in analysis.transcript[:25]:
                lines.append(f"| {seg.start:.2f}s | {seg.end:.2f}s | {_esc(seg.speaker)} | {'★' if seg.is_key_statement else ''} | {_esc(seg.text)[:200]} |")
            if len(analysis.transcript) > 25:
                lines += ["", f"*…và {len(analysis.transcript) - 25} đoạn khác trong file project.*"]
            lines.append("")
        else:
            lines += ["*Chưa có lời thoại (chưa cấu hình STT hoặc video không có giọng nói).*", ""]
    else:
        lines += ["Chưa có dữ liệu phân tích.", ""]

    # ------------------------------------------------------------- design
    lines += ["## 3. Kế hoạch thiết kế âm thanh", ""]
    if design is not None:
        preset = get_design_preset(design.preset_id)
        approved_n = sum(1 for c in design.clips if c.status == "approved")
        proposed_n = sum(1 for c in design.clips if c.status == "proposed")
        rejected_n = sum(1 for c in design.clips if c.status == "rejected")
        mode_label = "Tự động (Auto)" if design.mode == "auto" else "Director (duyệt đề xuất)"
        lines += [
            f"- Preset: **{preset.get('name', design.preset_id)}** (`{design.preset_id}`) — {_esc(preset.get('description', ''))}",
            f"- Chế độ: **{mode_label}**",
            f"- Clip: {len(design.clips)} tổng — {approved_n} đã duyệt, {proposed_n} chờ duyệt, {rejected_n} bị loại",
        ]
        stats = design.stats or {}
        if stats.get("dialogue_enabled") is False:
            lines.append("- Âm thanh gốc của video: **đang TẮT** (không có giọng nói trong bản mix)")
        elif design.voice.enabled:
            lines.append("- Âm thanh gốc của video: **bật**, có tăng cường giọng nói bằng AI (track A2)")
        elif video is not None and video.has_audio:
            lines.append("- Âm thanh gốc của video: **bật**, dùng giọng gốc chưa xử lý (track A1)")
        gain = float(stats.get("dialogue_gain_db", 0.0) or 0.0)
        if abs(gain) > 0.01:
            lines.append(f"- Âm lượng giọng nói (âm thanh gốc): {gain:+.1f} dB")
        if stats.get("generated_at"):
            lines.append(f"- Tạo lúc: {stats.get('generated_at')}")
        lines.append("")
        if design.notes:
            lines += ["**Ghi chú của đạo diễn âm thanh**", ""] + [f"- {_esc(note)}" for note in design.notes] + [""]
        order = {tid: i for i, tid in enumerate(TRACK_ORDER)}
        for track in sorted(design.tracks, key=lambda t: order.get(t.id, 99)):
            clips = sorted([c for c in design.clips if c.track == track.id], key=lambda c: c.start)
            if not clips:
                continue
            flags = []
            if track.muted:
                flags.append("đang tắt (muted)")
            if track.solo:
                flags.append("solo")
            if abs(track.gain_db) > 0.01:
                flags.append(f"{track.gain_db:+.1f} dB")
            lines += [
                f"### {track_vi(track.id)}" + (f" ({', '.join(flags)})" if flags else ""), "",
                "| Bắt đầu | Kết thúc | Âm thanh | Âm lượng | Fade vào/ra | Lặp | Trạng thái | Lý do |",
                "|---|---|---|---|---|---|---|---|",
            ]
            for clip in clips:
                fades = f"{clip.fade_in:.2f}/{clip.fade_out:.2f} s"
                lines.append(
                    f"| {clip.start:.2f}s | {clip.end:.2f}s | {_esc(clip.name)} | {clip.gain_db:+.1f} dB | {fades} | "
                    f"{'có' if clip.loop else 'không'} | {status_vi(clip.status)} | {_esc(clip.reason)[:220]} |"
                )
            lines.append("")
    else:
        lines += ["Chưa tạo thiết kế âm thanh.", ""]

    # ------------------------------------------------------------- voice
    lines += ["## 4. Tăng cường giọng nói", ""]
    if design is not None:
        voice = design.voice
        stats = design.stats or {}
        if stats.get("dialogue_enabled") is False:
            lines += ["- Âm thanh gốc của video đang **tắt** — giọng nói không được đưa vào bản mix.", ""]
        elif voice.enabled:
            lines += [
                f"- Hồ sơ: **{voice.profile}** — khử ồn {voice.denoise_strength:.2f}, khử ù {'bật' if voice.hum_removal else 'tắt'}, "
                f"EQ presence {voice.presence_db:+.1f} dB / low-mid {voice.lowmid_cut_db:+.1f} dB, nén tỉ lệ {voice.comp_ratio:.1f} "
                f"@ {voice.comp_threshold_db:.0f} dB, de-esser {voice.deess_strength:.2f}, mục tiêu {voice.normalize_lufs} LUFS",
                "",
            ]
        else:
            lines += ["- Tăng cường giọng nói đang **tắt** — dùng giọng gốc (âm thanh camera) làm bus hội thoại.", ""]
        rep = getattr(render, "processed_dialogue_report", None) if render is not None else None
        if rep:
            lines += [
                "| Chỉ số | Trước | Sau |", "|---|---|---|",
                f"| Loudness tổng hợp | {_fmt_num(rep.get('loudness_before_lufs'), 2, ' LUFS')} | {_fmt_num(rep.get('loudness_after_lufs'), 2, ' LUFS')} |",
                f"| Nền ồn (10% khung yên nhất) | {_fmt_num(rep.get('noise_floor_before_db'), 2, ' dBFS')} | {_fmt_num(rep.get('noise_floor_after_db'), 2, ' dBFS')} |",
                "",
                f"- Phát hiện ù điện: {rep.get('hum_detected_hz') or 'không'} Hz; số lần nguồn bị vỡ tiếng (clipping): {rep.get('clipping_events', 0)}; "
                f"gain chuẩn hoá: {_fmt_num(rep.get('gain_applied_db'), 2, ' dB')}; thời gian xử lý: {_fmt_num(rep.get('processing_seconds'), 2, ' giây')}",
                "",
            ]
    else:
        lines += ["–", ""]

    # ------------------------------------------------------ mixing/master
    lines += ["## 5. Trộn & làm chủ âm thanh (mixing & mastering)", ""]
    if design is not None:
        duck = design.ducking
        master = design.master
        lines += [
            f"- Ducking (tự hạ nền khi có giọng): {'bật' if duck.enabled else 'tắt'} — nhạc {duck.music_db:+.1f} dB, môi trường {duck.ambient_db:+.1f} dB, "
            f"hiệu ứng {duck.sfx_db:+.1f} dB, lớp điện ảnh {duck.cinematic_db:+.1f} dB khi giọng nói trên {duck.threshold_db:.0f} dBFS "
            f"(attack {duck.attack:.2f}s, release {duck.release:.2f}s)",
            f"- Mastering: preset `{master.preset}` — mục tiêu {master.target_lufs} LUFS, trần true-peak {master.true_peak_db} dBTP, "
            f"high-pass {master.highpass_hz:.0f} Hz, limiter {'bật' if master.limiter else 'tắt'}, {master.sample_rate} Hz / {master.bit_depth}-bit",
            "",
        ]
    if render is not None:
        loud = render.loudness or {}
        pre = render.pre_master_loudness or {}
        lines += [
            "### Tổng hợp loudness", "",
            "| Chỉ số | Trước mastering | Bản mix cuối |", "|---|---|---|",
            f"| Loudness tổng hợp (integrated) | {_fmt_lufs(pre)} | {_fmt_lufs(loud)} |",
            f"| Đỉnh ngắn hạn (short-term max) | {_fmt_num(pre.get('short_term_max_lufs'), 1, ' LUFS')} | {_fmt_num(loud.get('short_term_max_lufs'), 1, ' LUFS')} |",
            f"| Dải loudness (LRA) | {_fmt_num(pre.get('loudness_range_lu'), 1, ' LU')} | {_fmt_num(loud.get('loudness_range_lu'), 1, ' LU')} |",
            f"| True peak | {_fmt_num(pre.get('true_peak_db'), 2, ' dBTP')} | {_fmt_num(loud.get('true_peak_db'), 2, ' dBTP')} |",
            f"| Đỉnh mẫu (sample peak) | {_fmt_num(pre.get('sample_peak_db'), 2, ' dBFS')} | {_fmt_num(loud.get('sample_peak_db'), 2, ' dBFS')} |",
            "",
            f"- Gain mastering đã áp dụng: {render.master_gain_db:+.2f} dB; số vòng limiter: {render.limiter_iterations}; thời gian render: {render.render_seconds:.2f} giây",
            "",
        ]
        if render.stem_loudness:
            lines += ["### Các stem (sau fader/automation/ducking, trước mastering)", "", "| Track | Loudness tổng hợp | Đỉnh mẫu |", "|---|---|---|"]
            for track_id in TRACK_ORDER:
                if track_id in render.stem_loudness:
                    st = render.stem_loudness[track_id]
                    lines.append(f"| {track_vi(track_id)} | {_fmt_lufs(st)} | {_fmt_num(st.get('sample_peak_db'), 2, ' dBFS')} |")
            lines.append("")
        if render.warnings:
            lines += ["**Cảnh báo khi render**", ""] + [f"- {_esc(w)}" for w in render.warnings] + [""]

    # ---------------------------------------------------------------- QC
    lines += ["## 6. Kiểm tra chất lượng (QC)", ""]
    if qc is not None:
        lines += [f"**Kết quả: {qc_status_vi(qc.status)} ({qc.status})** — {len(qc.errors)} lỗi, {len(qc.warnings)} cảnh báo", ""]
        if qc.issues:
            lines += ["| Mức độ | Mã | Thời điểm | Nội dung | Gợi ý |", "|---|---|---|---|---|"]
            for issue in qc.issues:
                t = f"{issue.time:.2f}s" if issue.time is not None else ""
                lines.append(f"| {severity_vi(issue.severity)} | {issue.code} | {t} | {_esc(issue.message)} | {_esc(issue.suggestion)} |")
            lines.append("")
        else:
            lines += ["Không phát hiện vấn đề nào.", ""]
    else:
        lines += ["Chưa chạy QC (hãy bấm Render Preview hoặc Export).", ""]

    # ------------------------------------------------------------ licensing
    lines += ["## 7. Âm thanh & bản quyền", ""]
    seen: dict[str, dict] = {}
    if design is not None:
        for clip in design.clips:
            if clip.source_kind == SOURCE_KIND_SYNTH and clip.source_path:
                key = "synth:" + clip.source_path
                if key not in seen:
                    seen[key] = {
                        "name": clip.name, "path": clip.source_path,
                        "license": "Tự tổng hợp bằng code — không dùng tác phẩm bên thứ ba",
                        "attribution": "AI Audio Director",
                    }
            elif clip.asset_id and clip.asset_id not in seen:
                asset = None
                if library is not None:
                    try:
                        asset = library.get(clip.asset_id)
                    except Exception:
                        asset = None
                seen[clip.asset_id] = {
                    "name": clip.name, "path": clip.source_path,
                    "license": getattr(asset, "license", "") or "chưa ghi",
                    "attribution": getattr(asset, "attribution", "") or "chưa ghi",
                }
    if seen:
        lines += ["| Âm thanh | Giấy phép | Ghi nguồn | Đường dẫn |", "|---|---|---|---|"]
        for item in sorted(seen.values(), key=lambda x: x["name"].lower()):
            lines.append(f"| {_esc(item['name'])} | {_esc(item['license'])} | {_esc(item['attribution'])} | `{_esc(item['path'])}` |")
        lines.append("")
    else:
        lines += ["Không dùng asset nào từ thư viện.", ""]

    lines += ["---", f"*{APP_NAME} v{__version__} — báo cáo được tạo tự động. Hãy kiểm tra lại âm lượng và bản quyền trước khi xuất bản.*", ""]
    return "\n".join(lines)


def build_qc_report(qc: Any) -> str:
    lines = [
        "# Báo cáo kiểm tra chất lượng (QC)",
        "",
        f"*Tạo lúc {now_iso()} · {APP_NAME} v{__version__}*",
        "",
        f"## Trạng thái: {qc_status_vi(qc.status)} ({qc.status})",
        "",
        f"- Lỗi: {len(qc.errors)}",
        f"- Cảnh báo: {len(qc.warnings)}",
        f"- Tổng số vấn đề: {len(qc.issues)}",
        "",
    ]
    stats = qc.stats or {}
    if stats:
        lines += ["## Thông số", "", "| Khoá | Giá trị |", "|---|---|"]
        for key, value in stats.items():
            lines.append(f"| {key} | {_esc(value)} |")
        lines.append("")
    if qc.issues:
        lines += ["## Vấn đề", "", "| Mức độ | Mã | Thời điểm | Nội dung | Gợi ý |", "|---|---|---|---|---|"]
        for issue in qc.issues:
            t = f"{issue.time:.2f}s" if issue.time is not None else ""
            lines.append(f"| {severity_vi(issue.severity)} | {issue.code} | {t} | {_esc(issue.message)} | {_esc(issue.suggestion)} |")
        lines.append("")
    else:
        lines += ["Không phát hiện vấn đề nào.", ""]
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
