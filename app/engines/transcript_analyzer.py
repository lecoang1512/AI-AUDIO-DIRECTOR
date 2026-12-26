"""Speech recognition (optional providers) and transcript analysis."""

from __future__ import annotations

import re
from typing import Any

from app.ai.client import AIProviderError, OpenAICompatibleClient
from app.audio import io
from app.core.models import TranscriptSegment, VideoInfo, from_dict, to_dict
from app.core.util import clamp, file_fingerprint, run_with_progress

_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+")

KEY_WORDS = {
    "important", "remember", "key", "must", "never", "always", "conclusion", "finally",
    "secret", "best", "biggest", "first", "last", "discover", "learn", "result",
    "because", "however", "therefore", "actually", "really", "critical", "essential",
    "most", "the point", "in short", "here's", "look", "imagine",
}


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_RE.split(str(text or "").strip()) if p.strip()]
    return parts or ([str(text).strip()] if str(text).strip() else [])


def score_segment(text: str) -> tuple[float, bool]:
    """Heuristic emphasis / key-statement score in 0..1."""
    raw = str(text or "").strip()
    if not raw:
        return 0.0, False
    low = raw.lower()
    words = raw.split()
    score = 0.0
    if any(k in low for k in KEY_WORDS):
        score += 0.3
    if "!" in raw:
        score += 0.15
    if 6 <= len(words) <= 30:
        score += 0.15
    if re.search(r"\d", raw):
        score += 0.1
    if any(w.isupper() and len(w) > 2 for w in words):
        score += 0.05
    score = float(clamp(score, 0.0, 1.0))
    return round(score, 3), score >= 0.4


def refine_transcript(segments: list[TranscriptSegment], duration: float) -> tuple[list[TranscriptSegment], list[str]]:
    """Split long segments into sentences, score emphasis and list speakers."""
    refined: list[TranscriptSegment] = []
    for seg in segments:
        sentences = split_sentences(seg.text)
        if len(sentences) >= 2 and (seg.end - seg.start) >= 4.0:
            total_chars = sum(len(s) for s in sentences) or 1
            t = seg.start
            span = seg.end - seg.start
            for sentence in sentences:
                frac = len(sentence) / float(total_chars)
                length = span * frac
                refined.append(TranscriptSegment(
                    start=round(t, 2), end=round(min(seg.end, t + length), 2), text=sentence,
                    speaker=seg.speaker or "Speaker 1", confidence=seg.confidence,
                ))
                t += length
        else:
            refined.append(TranscriptSegment(
                start=seg.start, end=seg.end, text=seg.text.strip(), speaker=seg.speaker or "Speaker 1",
                confidence=seg.confidence,
            ))
    refined.sort(key=lambda s: s.start)
    speakers: list[str] = []
    for i, seg in enumerate(refined):
        seg.index = i
        if duration and seg.end > duration:
            seg.end = duration
        if seg.end <= seg.start:
            seg.end = seg.start + 0.1
        seg.emphasis, seg.is_key_statement = score_segment(seg.text)
        if seg.speaker not in speakers:
            speakers.append(seg.speaker)
    return refined, speakers


def transcribe_video(video: VideoInfo, config: Any, cache: Any, progress=None) -> tuple[list[TranscriptSegment], dict]:
    """Transcribe speech with the configured provider. Never raises: returns notes."""
    stt = config.stt
    info: dict = {"provider": stt.provider, "model": stt.model or "", "available": stt.is_available(), "note": ""}
    if not stt.is_available() or not video.has_audio:
        info["note"] = "Chưa cấu hình nhận dạng giọng nói (STT) — bỏ qua lời thoại." if video.has_audio else "Video không có âm thanh."
        return [], info
    fp = file_fingerprint(video.path)
    key = ["transcript-v1", fp, stt.identity()]
    cached = cache.get_json("transcript", key)
    if cached is not None:
        segments = [from_dict(TranscriptSegment, s) for s in cached.get("segments", [])]
        info["cached"] = True
        info["note"] = cached.get("note", "")
        return segments, info

    raw: list[dict] = []
    note = ""
    try:
        if stt.provider == "openai_compatible":
            client = OpenAICompatibleClient(stt)
            wav = cache.file_path("stt_audio", [fp], "wav")
            if not wav.is_file():
                run_with_progress(progress, 25, "Extracting audio for speech recognition…")
                io.extract_audio_for_stt(video.path, wav, getattr(config, "ffmpeg", "ffmpeg"))
            response = client.transcribe(wav, stt.model)
            raw = list(response.get("segments") or [])
            if not raw and response.get("text"):
                raw = [{"start": 0.0, "end": video.duration, "text": response["text"]}]
        elif stt.provider == "faster_whisper":
            try:
                from faster_whisper import WhisperModel  # type: ignore
            except ImportError:
                info["note"] = "Chưa cài faster-whisper. Chạy: pip install -r requirements-optional.txt"
                return [], info
            model_name = stt.model or getattr(config, "whisper_model", "small") or "small"
            device = getattr(config, "whisper_device", "auto") or "auto"
            run_with_progress(progress, 25, f"Loading faster-whisper model '{model_name}' (first run may download it)…")
            model = WhisperModel(model_name, device=device, compute_type=getattr(config, "whisper_compute_type", "int8") or "int8")
            seg_iter, meta = model.transcribe(video.path, vad_filter=True, beam_size=5)
            for s in seg_iter:
                raw.append({
                    "start": float(s.start), "end": float(s.end), "text": (s.text or "").strip(),
                    "confidence": float(getattr(s, "avg_logprob", 0.0) or 0.0),
                })
            info["language"] = str(getattr(meta, "language", "") or "")
        else:
            info["note"] = f"Nhà cung cấp STT không hỗ trợ: {stt.provider}"
            return [], info
    except AIProviderError as exc:
        info["note"] = f"Nhận dạng giọng nói thất bại: {exc}"
        return [], info
    except Exception as exc:  # pragma: no cover - provider/runtime specific
        info["note"] = f"Lỗi nhận dạng giọng nói: {type(exc).__name__}: {exc}"
        return [], info

    segments: list[TranscriptSegment] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        start = max(0.0, float(item.get("start", 0.0) or 0.0))
        end = float(item.get("end", 0.0) or 0.0)
        if video.duration:
            end = min(video.duration, end) if end > 0 else min(video.duration, start + 1.0)
        if end <= start:
            end = start + 1.0
        conf = item.get("confidence")
        conf_f = float(conf) if isinstance(conf, (int, float)) else 1.0
        if conf_f < 0:  # whisper avg_logprob → rough confidence
            conf_f = float(clamp(1.0 + conf_f, 0.0, 1.0))
        segments.append(TranscriptSegment(start=round(start, 2), end=round(end, 2), text=text, confidence=round(conf_f, 3)))
    cache.put_json("transcript", key, {"segments": [to_dict(s) for s in segments], "note": note})
    return segments, info


def transcript_text_for_range(segments: list[TranscriptSegment], t0: float, t1: float) -> str:
    parts = [seg.text for seg in segments if seg.start < t1 and seg.end > t0]
    return " ".join(parts).strip()


def transcript_overlap_seconds(segments: list[TranscriptSegment], t0: float, t1: float) -> float:
    total = 0.0
    for seg in segments:
        a = max(t0, seg.start)
        b = min(t1, seg.end)
        if b > a:
            total += b - a
    return total
