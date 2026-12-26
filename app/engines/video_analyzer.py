"""AI video understanding engine.

Orchestrates: scene detection + motion curve -> audio profile -> speech
recognition (optional provider) -> per-scene frame sampling + vision AI (or
offline colour/motion heuristics) -> emotion analysis -> optional LLM emotional
arc pass -> cached :class:`AnalysisResult`.

Caching: the whole analysis is cached by video content fingerprint + provider
identities; individual vision calls are cached by frame hashes + model so
re-running never pays twice for unchanged material.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.ai import prompts
from app.ai.client import AIProviderError, OpenAICompatibleClient, image_data_uri
from app.audio import io
from app.core.config import AppConfig
from app.core.labels_vi import env_vi
from app.core.models import (
    AnalysisResult,
    Scene,
    TranscriptSegment,
    VideoInfo,
    from_dict,
    to_dict,
)
from app.core.util import clamp, file_fingerprint, now_iso, run_with_progress, sha256_text
from app.engines import emotion_analyzer, transcript_analyzer
from app.video import features as feat
from app.video import scene_detector

ANALYZER_VERSION = "1.2"


def _num(value: Any, default: Optional[float] = None) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if np.isfinite(number) else default


def _clean_str(value: Any, limit: int = 160) -> str:
    if value is None:
        return ""
    return str(value).strip()[:limit]


def _clean_list(value: Any, max_items: int = 8, limit: int = 70) -> list[str]:
    out: list[str] = []
    if isinstance(value, (list, tuple)):
        for item in value:
            if item is None:
                continue
            text = str(item).strip()[:limit]
            if text and text not in out:
                out.append(text)
            if len(out) >= max_items:
                break
    elif isinstance(value, str) and value.strip():
        out.append(value.strip()[:limit])
    return out


class VideoAnalyzer:
    def __init__(self, config: AppConfig, cache: Any, use_ai: bool = True):
        self.config = config
        self.cache = cache
        self.use_ai = use_ai
        self.progress = None
        self.ai_errors: list[str] = []
        self.vision_disabled = False
        self.llm_disabled = False

    # ----------------------------------------------------------------- entry
    def analyze(self, video: VideoInfo, progress=None) -> AnalysisResult:
        self.progress = progress
        self.ai_errors = []
        self.vision_disabled = False
        self.llm_disabled = False
        video_path = Path(video.path)
        if not video_path.is_file():
            raise FileNotFoundError(f"Video file not found: {video.path}")
        fp = file_fingerprint(video_path)
        vision = self.config.vision
        llm = self.config.llm
        stt = self.config.stt
        use_vision = bool(self.use_ai and vision.is_available())
        use_llm = bool(self.use_ai and llm.is_available())
        use_stt = bool(self.use_ai and stt.is_available())
        signature = [
            "analysis-v2", ANALYZER_VERSION, fp, self.use_ai,
            vision.identity() if use_vision else "none",
            llm.identity() if use_llm else "none",
            stt.identity() if use_stt else "none",
        ]
        cached = self.cache.get_json("analysis", signature)
        if cached is not None:
            try:
                result = from_dict(AnalysisResult, cached)
                if result.scenes:
                    result.provider_info["cached"] = True
                    run_with_progress(progress, 100, "Loaded cached analysis")
                    return result
            except Exception:
                pass
        result = self._analyze_uncached(video, fp)
        self.cache.put_json("analysis", signature, to_dict(result))
        return result

    # ------------------------------------------------------------ main flow
    def _analyze_uncached(self, video: VideoInfo, fp: str) -> AnalysisResult:
        progress = self.progress
        duration = float(video.duration or 0.0)
        if duration <= 0:
            raise ValueError("Video has no duration; cannot analyse.")

        run_with_progress(progress, 3, "Detecting scenes and visual motion…")
        try:
            cuts, motion_curve = scene_detector.analyze_visuals(
                video.path, video,
                progress=lambda pct, msg: run_with_progress(self.progress, 3 + int(pct * 0.12), msg),
            )
        except scene_detector.SceneDetectionError as exc:
            self.ai_errors.append(f"Scene detection fallback: {exc}")
            cuts = [scene_detector.SceneCut(0.0, duration, 0, int(round(duration * (video.fps or 25.0))))]
            motion_curve = []

        run_with_progress(progress, 18, "Analysing audio track…")
        profile = self._audio_profile(video) if video.has_audio else None

        run_with_progress(progress, 24, "Transcribing dialogue…")
        if self.use_ai:
            segments, stt_info = transcript_analyzer.transcribe_video(
                video, self.config, self.cache,
                progress=lambda pct, msg: run_with_progress(self.progress, 24 + int(pct * 0.16), msg),
            )
            segments, speakers = transcript_analyzer.refine_transcript(segments, duration)
        else:
            segments, speakers = [], []
            stt_info = {"provider": "disabled", "note": "AI features disabled for this run."}

        vision_client: Optional[OpenAICompatibleClient] = None
        llm_client: Optional[OpenAICompatibleClient] = None
        if self.use_ai and self.config.vision.is_available():
            try:
                vision_client = OpenAICompatibleClient(self.config.vision)
            except AIProviderError as exc:
                self.ai_errors.append(str(exc))
        if self.use_ai and self.config.llm.is_available():
            try:
                llm_client = OpenAICompatibleClient(self.config.llm)
            except AIProviderError as exc:
                self.ai_errors.append(str(exc))

        thumbs_dir = self.cache.subdir("thumbs") / fp[:16]
        scenes: list[Scene] = []
        count = len(cuts)
        for i, cut in enumerate(cuts):
            run_with_progress(progress, 40 + int(40 * i / max(1, count)), f"Analysing scene {i + 1}/{count}…")
            scenes.append(self._analyze_scene(
                video, i, cut, segments, motion_curve, profile, vision_client, thumbs_dir,
            ))

        result = AnalysisResult(
            video_hash=fp, analyzed_at=now_iso(), analyzer_version=ANALYZER_VERSION,
            duration=round(duration, 3), scenes=scenes, transcript=segments, speakers=speakers,
            provider_info={}, motion_curve=motion_curve,
        )

        if llm_client is not None and not self.llm_disabled and (scenes or segments):
            run_with_progress(progress, 82, "Designing the emotional arc with the language model…")
            self._apply_llm_pass(llm_client, result)

        if not result.key_moments:
            result.key_moments = self._heuristic_key_moments(result)
        if not result.summary:
            result.summary = self._heuristic_summary(result, profile)
        if not result.emotional_arc:
            result.emotional_arc = " → ".join(self._compress_emotions([s.emotion for s in result.scenes])) or "neutral"
        result.environment_summary = "; ".join(f"Scene {s.index + 1}: {s.environment}" for s in result.scenes)

        ai_vision_active = vision_client is not None and not self.vision_disabled
        ai_llm_active = llm_client is not None and not self.llm_disabled
        mode = "ai" if (ai_vision_active or ai_llm_active) else "heuristic"
        result.provider_info = {
            "mode": mode,
            "use_ai": self.use_ai,
            "vision": self.config.vision.identity() if ai_vision_active else "none",
            "llm": self.config.llm.identity() if ai_llm_active else "none",
            "stt": stt_info,
            "cached": False,
            "ai_errors": list(self.ai_errors[:8]),
        }
        run_with_progress(progress, 99, "Finalising analysis…")
        return result

    # --------------------------------------------------------- audio profile
    def _audio_profile(self, video: VideoInfo) -> Optional[dict]:
        try:
            audio = io.decode_audio(
                video.path, sr=16000, channels=1,
                ffmpeg=getattr(self.config, "ffmpeg", "ffmpeg"),
            )[:, 0]
        except io.AudioIOError:
            return None
        if len(audio) < 1024:
            return None
        sr, n_fft, hop = 16000, 512, 256
        frames = np.lib.stride_tricks.sliding_window_view(audio, n_fft)[::hop].astype(np.float32)
        if len(frames) == 0:
            return None
        rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
        window = np.hanning(n_fft + 1)[:-1].astype(np.float32)
        spec = np.abs(np.fft.rfft(frames * window[None, :], axis=1)) ** 2
        freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
        band = (freqs >= 250.0) & (freqs <= 3400.0)
        band_ratio = spec[:, band].sum(axis=1) / (spec.sum(axis=1) + 1e-12)
        times = (np.arange(len(rms)) * hop + n_fft / 2.0) / sr
        speech = (rms > 10 ** (-45.0 / 20.0)) & (band_ratio > 0.35)
        return {"t": times.astype(np.float32), "rms": rms.astype(np.float32), "speech": speech}

    @staticmethod
    def _scene_audio_stats(profile: Optional[dict], t0: float, t1: float) -> dict:
        if not profile:
            return {"speech_ratio": 0.0, "rms_db": -120.0}
        mask = (profile["t"] >= t0) & (profile["t"] < t1)
        if not np.any(mask):
            return {"speech_ratio": 0.0, "rms_db": -120.0}
        speech_ratio = float(np.mean(profile["speech"][mask]))
        rms_mean = float(np.sqrt(np.mean(profile["rms"][mask] ** 2)))
        return {"speech_ratio": round(speech_ratio, 3), "rms_db": round(float(20.0 * np.log10(max(rms_mean, 1e-9))), 2)}

    # --------------------------------------------------------------- scene
    def _analyze_scene(
        self,
        video: VideoInfo,
        index: int,
        cut: scene_detector.SceneCut,
        segments: list[TranscriptSegment],
        motion_curve: list[dict],
        profile: Optional[dict],
        vision_client: Optional[OpenAICompatibleClient],
        thumbs_dir: Path,
    ) -> Scene:
        length = max(0.05, cut.end - cut.start)
        scene = Scene(
            index=index, start=cut.start, end=cut.end, start_frame=cut.start_frame, end_frame=cut.end_frame,
            transitions=["cut"] if index > 0 else ["opening"],
        )
        scene_text = transcript_analyzer.transcript_text_for_range(segments, cut.start, cut.end)
        overlap = transcript_analyzer.transcript_overlap_seconds(segments, cut.start, cut.end)
        stats = self._scene_audio_stats(profile, cut.start, cut.end)
        transcript_density = min(1.0, overlap / length)
        density = transcript_density if segments else min(1.0, stats["speech_ratio"] * 0.8)
        scene.dialogue_density = round(density, 3)
        scene.dialogue_present = bool(density > 0.15 or stats["speech_ratio"] > 0.5)

        n_samples = 3 if length >= 1.5 else 1
        fractions = (0.15, 0.5, 0.85) if n_samples == 3 else (0.5,)
        times = [min(cut.end - 0.02, max(cut.start, cut.start + length * f)) for f in fractions]
        try:
            grabbed = scene_detector.grab_frames(video.path, times, fps=video.fps or 25.0)
        except scene_detector.SceneDetectionError:
            grabbed = []
        frames = [frame for _, frame in grabbed if frame is not None]
        feats = feat.aggregate_features([feat.frame_features(frame) for frame in frames])
        scene.features = feat.summarize_features(feats)
        scene.motion = round(feat.mean_motion(motion_curve, cut.start, cut.end), 4)
        if frames:
            thumb_path = thumbs_dir / f"scene_{index:03d}.jpg"
            if scene_detector.save_thumbnail(frames[len(frames) // 2], thumb_path):
                scene.thumbnail = str(thumb_path)

        environment, confidence, reason = feat.classify_environment(feats)
        audio_energy = clamp((stats["rms_db"] + 42.0) / 36.0, 0.0, 1.0) if profile else 0.0
        scene.energy = round(clamp(0.6 * scene.motion + 0.4 * audio_energy, 0.0, 1.0), 3)
        key_in_scene = any(
            seg.is_key_statement and seg.start < cut.end and seg.end > cut.start for seg in segments
        )
        heuristic_importance = clamp(
            0.35 + 0.3 * scene.energy + 0.15 * (1.0 if scene.dialogue_present else 0.0)
            + 0.15 * (1.0 if key_in_scene else 0.0) + (0.05 if index == 0 else 0.0),
            0.05, 0.95,
        )

        vision_data = None
        if vision_client is not None and not self.vision_disabled and frames:
            jpegs = []
            for frame in frames[:3]:
                try:
                    jpegs.append(scene_detector.frame_jpeg_bytes(frame))
                except scene_detector.SceneDetectionError:
                    pass
            if jpegs:
                vision_data = self._vision_call(
                    vision_client, index, cut.start, cut.end, jpegs, scene_text,
                    f"likely {environment} ({reason})",
                )

        if vision_data:
            self._apply_vision(scene, vision_data, cut.start, cut.end)
            scene.source = "ai-vision"
            if scene.importance <= 0.0:
                scene.importance = round(heuristic_importance, 3)
        else:
            scene.environment = environment
            scene.emotion_confidence = confidence
            scene.description = feat.heuristic_description(environment, confidence, reason, feats, scene.motion)
            emotion, econf, mood = emotion_analyzer.heuristic_emotion(feats, scene_text, stats["speech_ratio"], scene.motion)
            scene.emotion, scene.emotion_confidence, scene.mood = emotion, econf, mood
            scene.importance = round(heuristic_importance, 3)
            scene.source = "heuristic"
        scene.emotion = emotion_analyzer.normalize_emotion(scene.emotion, default="neutral")
        if not scene.mood:
            scene.mood = emotion_analyzer.moods_for_emotion(scene.emotion)[0]
        return scene

    # ------------------------------------------------------------ vision AI
    def _vision_call(
        self,
        client: OpenAICompatibleClient,
        index: int,
        start: float,
        end: float,
        jpegs: list[bytes],
        scene_text: str,
        heuristic_note: str,
    ) -> Optional[dict]:
        frame_digest = hashlib.sha256(b"".join(jpegs)).hexdigest()
        key = ["scene-vision-v1", client.settings.identity(), frame_digest, round(start, 1), round(end, 1), scene_text[:160]]
        cached = self.cache.get_json("ai_scene", key)
        if cached is not None:
            return cached
        content: list[dict] = [{"type": "text", "text": prompts.scene_analysis_prompt(index, start, end, scene_text, heuristic_note)}]
        for jpg in jpegs:
            content.append({"type": "image_url", "image_url": {"url": image_data_uri(jpg)}})
        messages = [
            {"role": "system", "content": prompts.SCENE_ANALYSIS_SYSTEM},
            {"role": "user", "content": content},
        ]
        try:
            data = client.chat_json(messages, max_tokens=900, temperature=0.2)
        except AIProviderError as exc:
            self.ai_errors.append(f"Vision provider error: {exc}")
            self.vision_disabled = True  # do not retry (and pay) for every remaining scene
            return None
        self.cache.put_json("ai_scene", key, data)
        return data

    def _apply_vision(self, scene: Scene, data: dict, start: float, end: float) -> None:
        scene.description = _clean_str(data.get("description"), 400) or scene.description
        scene.location = _clean_str(data.get("location"), 80)
        env = _clean_str(data.get("environment"), 30).lower()
        scene.environment = env if env in prompts.ENVIRONMENTS else "unknown"
        indoor = data.get("indoor")
        scene.indoor = indoor if isinstance(indoor, bool) else None
        for name in ("people", "objects", "actions", "vehicles", "nature", "machines", "events"):
            setattr(scene, name, _clean_list(data.get(name)))
        scene.emotion = emotion_analyzer.normalize_emotion(data.get("emotion"), default=scene.emotion or "neutral")
        mood = emotion_analyzer.normalize_mood(data.get("mood"))
        if mood:
            scene.mood = mood
        energy = _num(data.get("energy"))
        if energy is not None:
            scene.energy = round(clamp(energy, 0.0, 1.0), 3)
        importance = _num(data.get("importance"))
        if importance is not None:
            scene.importance = round(clamp(importance, 0.0, 1.0), 3)
        if isinstance(data.get("music_needed"), bool):
            scene.music_needed = data["music_needed"]
        moments: list[dict] = []
        for item in data.get("sfx_moments") or []:
            if not isinstance(item, dict):
                continue
            t = _num(item.get("time"))
            if t is None or t < start - 1.0 or t > end + 1.0:
                continue
            moments.append({
                "time": round(clamp(t, 0.0, end), 2),
                "category": _clean_str(item.get("category"), 30).lower(),
                "keywords": _clean_list(item.get("keywords"), 5, 40),
                "intensity": round(clamp(_num(item.get("intensity"), 0.5) or 0.5, 0.0, 0.9), 2),
                "reason": _clean_str(item.get("reason"), 160),
            })
            if len(moments) >= 4:
                break
        scene.sfx_moments = moments
        scene.notes = _clean_str(data.get("notes"), 200)
        scene.emotion_confidence = 0.85

    # --------------------------------------------------------------- LLM pass
    def _apply_llm_pass(self, client: OpenAICompatibleClient, result: AnalysisResult) -> None:
        scenes_text = "\n".join(
            f"[{s.index}] {s.start:.1f}-{s.end:.1f}s | env={s.environment} | emotion={s.emotion} | "
            f"desc={s.description[:180]} | actions={', '.join(s.actions[:5])} | objects={', '.join(s.objects[:5])} | "
            f"events={', '.join(s.events[:5])} | dialogue={s.dialogue_density:.2f}"
            for s in result.scenes
        )
        transcript_text = "\n".join(f"[{seg.start:.1f}-{seg.end:.1f}] {seg.text}" for seg in result.transcript[:120])
        content_key = result.video_hash or sha256_text(scenes_text, transcript_text, round(result.duration, 1))
        key = ["llm-arc-v1", client.settings.identity(), content_key, round(result.duration, 1)]
        data = self.cache.get_json("ai_arc", key)
        if data is None:
            messages = [
                {"role": "system", "content": prompts.EMOTION_SYSTEM},
                {"role": "user", "content": prompts.emotion_pass_prompt(scenes_text, transcript_text, result.duration)},
            ]
            try:
                data = client.chat_json(messages, max_tokens=1600, temperature=0.3)
            except AIProviderError as exc:
                self.ai_errors.append(f"Language model error: {exc}")
                self.llm_disabled = True
                return
            self.cache.put_json("ai_arc", key, data)

        if isinstance(data.get("summary"), str) and data["summary"].strip():
            result.summary = data["summary"].strip()[:900]
        if isinstance(data.get("emotional_arc"), str) and data["emotional_arc"].strip():
            result.emotional_arc = data["emotional_arc"].strip()[:300]
        by_index = {s.index: s for s in result.scenes}
        for item in data.get("scenes") or []:
            if not isinstance(item, dict):
                continue
            idx = _num(item.get("index"))
            scene = by_index.get(int(idx)) if idx is not None else None
            if scene is None:
                continue
            scene.emotion = emotion_analyzer.normalize_emotion(item.get("emotion"), default=scene.emotion)
            mood = emotion_analyzer.normalize_mood(item.get("mood"))
            if mood:
                scene.mood = mood
            importance = _num(item.get("importance"))
            if importance is not None:
                scene.importance = round(clamp(importance, 0.0, 1.0), 3)
            if isinstance(item.get("music_needed"), bool):
                scene.music_needed = item["music_needed"]
            note = _clean_str(item.get("notes"), 220)
            if note:
                scene.notes = note
        moments: list[dict] = []
        for item in data.get("key_moments") or []:
            if not isinstance(item, dict):
                continue
            t = _num(item.get("time"))
            if t is None:
                continue
            t = clamp(t, 0.0, result.duration)
            e = clamp(_num(item.get("end"), t + 1.0) or (t + 1.0), t, result.duration)
            moments.append({
                "time": round(t, 2), "end": round(e, 2),
                "type": _clean_str(item.get("type"), 30) or "moment",
                "description": _clean_str(item.get("description"), 160),
                "importance": round(clamp(_num(item.get("importance"), 0.6) or 0.6, 0.0, 1.0), 2),
            })
        if moments:
            result.key_moments = moments[:20]
        music_hints: list[dict] = []
        for item in data.get("music_hints") or []:
            if not isinstance(item, dict):
                continue
            st, en = _num(item.get("start")), _num(item.get("end"))
            if st is None or en is None or en <= st:
                continue
            music_hints.append({
                "start": round(clamp(st, 0.0, result.duration), 2), "end": round(clamp(en, 0.0, result.duration), 2),
                "mood": emotion_analyzer.normalize_mood(item.get("mood")) or "documentary",
                "intensity": round(clamp(_num(item.get("intensity"), 0.5) or 0.5, 0.0, 1.0), 2),
                "note": _clean_str(item.get("note"), 160),
            })
        result.music_hints = music_hints[:12]
        sfx_hints: list[dict] = []
        for item in data.get("sfx_hints") or []:
            if not isinstance(item, dict):
                continue
            t = _num(item.get("time"))
            if t is None:
                continue
            sfx_hints.append({
                "time": round(clamp(t, 0.0, result.duration), 2),
                "category": _clean_str(item.get("category"), 30).lower(),
                "keywords": _clean_list(item.get("keywords"), 5, 40),
                "intensity": round(clamp(_num(item.get("intensity"), 0.6) or 0.6, 0.0, 1.0), 2),
                "reason": _clean_str(item.get("reason"), 160),
            })
        result.sfx_hints = sfx_hints[:20]

    # ------------------------------------------------------- heuristic extras
    @staticmethod
    def _heuristic_key_moments(result: AnalysisResult) -> list[dict]:
        moments: list[dict] = []
        for scene in result.scenes:
            if scene.importance >= 0.6:
                moments.append({
                    "time": round(scene.start, 2), "end": round(scene.end, 2),
                    "type": "transition" if scene.index > 0 else "opening",
                    "description": scene.description[:140],
                    "importance": round(scene.importance, 2),
                })
        for seg in result.transcript:
            if seg.is_key_statement:
                moments.append({
                    "time": round(seg.start, 2), "end": round(seg.end, 2), "type": "statement",
                    "description": seg.text[:140], "importance": round(0.5 + 0.5 * seg.emphasis, 2),
                })
        moments.sort(key=lambda m: m["time"])
        return moments[:20]

    @staticmethod
    def _heuristic_summary(result: AnalysisResult, profile: Optional[dict]) -> str:
        environments = sorted({env_vi(s.environment) for s in result.scenes if s.environment})
        dialogue_bits = []
        if result.transcript:
            dialogue_bits.append(f"lời thoại {len(result.transcript)} đoạn/câu")
        if profile is not None and len(profile["speech"]):
            ratio = float(np.mean(profile["speech"]))
            if ratio > 0.05:
                dialogue_bits.append(f"âm thanh dạng giọng nói ở ~{ratio:.0%} khung hình")
        dialogue = ", ".join(dialogue_bits) if dialogue_bits else "không phát hiện giọng nói"
        return (
            f"{len(result.scenes)} cảnh trong {result.duration:.1f} giây. "
            f"Bối cảnh (theo heuristic hoặc AI): {', '.join(environments) or 'chưa rõ'}. Lời thoại: {dialogue}. "
            "Phân tích đang dùng heuristic cục bộ — kết nối nhà cung cấp AI trong Settings để hiểu cảnh tốt hơn."
        )

    @staticmethod
    def _compress_emotions(emotions: list[str]) -> list[str]:
        out: list[str] = []
        for emotion in emotions:
            if not out or out[-1] != emotion:
                out.append(emotion)
        return out
