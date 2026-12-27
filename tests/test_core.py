"""Tests for the shared data model, config, cache, presets, undo, timeline ops and AI helpers."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (sets sys.path)
from app.ai.client import AIProviderError, OpenAICompatibleClient, parse_json_loose
from app.audio import taxonomy
from app.core.cache import CacheManager
from app.core.config import AppConfig, ProviderSettings, mask_secret
from app.core.recent import collect_projects, project_summary, remember_project
from app.core.models import (
    AnalysisResult,
    AudioClip,
    DuckingSettings,
    MasteringSettings,
    Project,
    Scene,
    SoundDesign,
    VideoInfo,
    VoiceSettings,
    default_tracks,
    find_clip,
    find_track,
    from_dict,
    to_dict,
)
from app.core.presets import (
    design_preset_ids,
    get_design_preset,
    get_mastering_preset,
    load_mastering_presets,
    mastering_settings_from_preset,
    voice_settings_from_profile,
)
from app.core.undo import UndoManager
from app.engines import emotion_analyzer
from app.engines.video_analyzer import VideoAnalyzer
from app.timeline import engine as timeline


@contextmanager
def clean_aad_env(**values: str):
    saved = {k: v for k, v in os.environ.items() if k.startswith("AAD_")}
    for key in list(saved):
        os.environ.pop(key, None)
    os.environ.update(values)
    try:
        yield
    finally:
        for key in [k for k in os.environ if k.startswith("AAD_")]:
            os.environ.pop(key, None)
        os.environ.update(saved)


class ModelTests(unittest.TestCase):
    def test_roundtrip_project(self):
        project = Project(name="Demo")
        project.video = VideoInfo(path="/tmp/x.mp4", duration=12.5, fps=24.0, width=640, height=360, has_audio=True)
        project.analysis = AnalysisResult(
            duration=12.5,
            scenes=[Scene(index=0, start=0.0, end=4.0, environment="forest", emotion="calm", mood="minimal", objects=["tree"], energy=0.3, importance=0.6)],
            transcript=[],
            summary="sum",
        )
        design = SoundDesign(
            preset_id="cinematic", mode="director", tracks=default_tracks(),
            clips=[AudioClip(track="A3", asset_id="as_1", source_path="/tmp/a.wav", name="Music", start=1.0, duration=3.0, gain_db=-12.0, fade_in=0.5, fade_out=0.5, loop=True, reason="test", status="proposed")],
            ducking=DuckingSettings(music_db=-10.0), master=MasteringSettings(target_lufs=-16.0), voice=VoiceSettings(profile="podcast"),
        )
        design.tracks[0].muted = True
        design.tracks[2].automation = [timeline.AutomationPoint(time=0.0, gain_db=0.0)] if hasattr(timeline, "AutomationPoint") else []
        project.design = design
        data = json.loads(json.dumps(to_dict(project)))
        restored = from_dict(Project, data)
        self.assertEqual(to_dict(restored), to_dict(project))
        self.assertIsInstance(restored.design, SoundDesign)
        self.assertIsInstance(restored.design.clips[0], AudioClip)
        self.assertEqual(restored.design.clips[0].status, "proposed")
        self.assertTrue(restored.design.tracks[0].muted)
        self.assertIsInstance(restored.analysis.scenes[0], Scene)
        self.assertEqual(restored.design.voice.profile, "podcast")

    def test_from_dict_tolerates_missing_and_extra_fields(self):
        data = to_dict(Project(name="X"))
        data["design"] = {"preset_id": "minimalist", "unknown_field": 123}
        project = from_dict(Project, data)
        self.assertEqual(project.design.preset_id, "minimalist")
        self.assertEqual(len(project.design.tracks), 6)


class PresetTests(unittest.TestCase):
    def test_design_presets(self):
        ids = design_preset_ids()
        self.assertEqual(len(ids), 7)
        for expected in ("youtube_education", "documentary", "podcast", "commercial", "cinematic", "social_media", "minimalist"):
            self.assertIn(expected, ids)
        cinematic = get_design_preset("cinematic")
        self.assertTrue(cinematic["cinematic_enabled"])
        self.assertGreater(cinematic["music_intensity"], get_design_preset("minimalist")["music_intensity"])
        self.assertEqual(get_design_preset("does-not-exist")["id"], ids[0])

    def test_mastering_presets(self):
        presets = load_mastering_presets()
        for expected in ("youtube", "social_media", "broadcast", "podcast", "cinema"):
            self.assertIn(expected, presets)
        self.assertEqual(get_mastering_preset("youtube")["target_lufs"], -14.0)
        self.assertEqual(get_mastering_preset("youtube")["true_peak_db"], -1.0)
        self.assertEqual(get_mastering_preset("broadcast")["target_lufs"], -23.0)
        settings = mastering_settings_from_preset("broadcast")
        self.assertEqual(settings.target_lufs, -23.0)
        self.assertEqual(settings.preset, "broadcast")

    def test_voice_profiles(self):
        clean = voice_settings_from_profile("clean")
        self.assertTrue(clean.enabled)
        self.assertEqual(clean.normalize_lufs, -16.0)
        none = voice_settings_from_profile("none")
        self.assertFalse(none.enabled)
        unknown = voice_settings_from_profile("nope")
        self.assertEqual(unknown.profile, "clean")


class ConfigTests(unittest.TestCase):
    def test_env_overrides_and_local_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            with clean_aad_env(
                AAD_HOME=str(Path(tmp) / "home"),
                AAD_LLM_PROVIDER="openai_compatible",
                AAD_LLM_MODEL="test-model",
                AAD_LLM_BASE_URL="http://localhost:9999/v1",
                AAD_LLM_API_KEY="sk-test-secret",
                AAD_VISION_PROVIDER="none",
                AAD_STT_PROVIDER="openai_compatible",
            ):
                cfg = AppConfig.load(load_dotenv_files=False)
                self.assertTrue(cfg.llm.is_available())
                self.assertEqual(cfg.llm.base_url, "http://localhost:9999/v1")
                self.assertEqual(cfg.llm.model, "test-model")
                self.assertFalse(cfg.vision.is_available())
                self.assertEqual(cfg.stt.base_url, "https://api.openai.com/v1")
                self.assertEqual(cfg.stt.model, "whisper-1")
                self.assertEqual(cfg.cache_dir, Path(tmp) / "home" / "cache")
                self.assertNotIn("sk-test-secret", cfg.llm.identity())
                # Save to local config (owner-only permissions) and verify contents
                saved = cfg.save_local()
                self.assertTrue(saved.is_file())
                data = json.loads(saved.read_text(encoding="utf-8"))
                self.assertEqual(data["llm"]["model"], "test-model")
                self.assertEqual(data["llm"]["api_key"], "sk-test-secret")
                if os.name == "posix":
                    self.assertEqual(saved.stat().st_mode & 0o777, 0o600)

    def test_local_config_used_without_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            (home / "config.json").write_text(json.dumps({
                "vision": {"provider": "openai_compatible", "base_url": "http://vision.local/v1", "model": "vl", "api_key": "k"},
                "llm": {"provider": "none"},
                "ffmpeg": "/opt/ffmpeg",
            }), encoding="utf-8")
            with clean_aad_env(AAD_HOME=str(home)):
                cfg = AppConfig.load(load_dotenv_files=False)
                self.assertTrue(cfg.vision.is_available())
                self.assertEqual(cfg.vision.model, "vl")
                self.assertEqual(cfg.ffmpeg, "/opt/ffmpeg")

    def test_mask_secret(self):
        self.assertEqual(mask_secret(""), "")
        self.assertTrue(mask_secret("sk-abcdef1234").endswith("1234"))
        self.assertNotIn("abcdef", mask_secret("sk-abcdef1234"))

    def test_provider_availability(self):
        self.assertFalse(ProviderSettings().is_available())
        self.assertTrue(ProviderSettings(provider="faster_whisper").is_available())
        self.assertFalse(ProviderSettings(provider="openai_compatible", model="m").is_available())
        self.assertTrue(ProviderSettings(provider="openai_compatible", base_url="http://x/v1", model="m").is_available())


class CacheAndUndoTests(unittest.TestCase):
    def test_cache_json_text_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = CacheManager(tmp)
            self.assertIsNone(cache.get_json("ns", ["a", 1]))
            cache.put_json("ns", ["a", 1], {"value": 42})
            self.assertEqual(cache.get_json("ns", ["a", 1]), {"value": 42})
            self.assertIsNone(cache.get_json("ns", ["a", 2]))
            path = cache.put_text("txt", "key", "hello")
            self.assertEqual(cache.get_text("txt", "key"), "hello")
            self.assertTrue(path.is_file())
            counts = cache.stats()
            self.assertEqual(counts.get("ns"), 1)
            cache.clear("ns")
            self.assertIsNone(cache.get_json("ns", ["a", 1]))

    def test_undo_manager(self):
        undo = UndoManager(capacity=3)
        self.assertFalse(undo.can_undo)
        self.assertFalse(undo.push("noop", "same", "same"))
        for i in range(4):
            self.assertTrue(undo.push(f"edit {i}", f"before{i}", f"after{i}"))
        self.assertEqual(len(undo), 3)
        label, state = undo.undo()
        self.assertEqual((label, state), ("edit 3", "before3"))
        self.assertEqual(undo.undo_label(), "edit 2")
        label, state = undo.redo()
        self.assertEqual((label, state), ("edit 3", "after3"))
        undo.undo(); undo.undo(); undo.undo()
        self.assertFalse(undo.can_undo)
        self.assertTrue(undo.can_redo)


class TimelineTests(unittest.TestCase):
    def _design(self):
        design = SoundDesign(tracks=default_tracks())
        design.clips.append(AudioClip(id="c1", track="A4", name="whoosh", start=2.0, duration=1.0, gain_db=-6.0))
        return design

    def test_apply_changes_clamps(self):
        design = self._design()
        clip = timeline.apply_clip_changes(design, "c1", {
            "start": -5.0, "duration": 2.0, "fade_in": 3.0, "fade_out": 3.0, "gain_db": 99.0, "pitch_semitones": 100.0, "intensity": 5.0,
        }, timeline_duration=20.0)
        self.assertEqual(clip.start, 0.0)
        self.assertEqual(clip.gain_db, 12.0)
        self.assertEqual(clip.pitch_semitones, 24.0)
        self.assertEqual(clip.intensity, 1.0)
        self.assertAlmostEqual(clip.fade_in + clip.fade_out, clip.duration, places=4)
        self.assertIsNone(timeline.apply_clip_changes(design, "missing", {"gain_db": 0}))

    def test_duration_clamped_to_timeline(self):
        design = self._design()
        clip = timeline.apply_clip_changes(design, "c1", {"start": 19.5, "duration": 5.0}, timeline_duration=20.0)
        self.assertAlmostEqual(clip.start, 19.5)
        self.assertAlmostEqual(clip.duration, 0.5, places=4)

    def test_split_duplicate_remove(self):
        design = self._design()
        result = timeline.split_clip(design, "c1", 2.4)
        self.assertIsNotNone(result)
        left, right = result
        self.assertAlmostEqual(left.duration, 0.4)
        self.assertAlmostEqual(right.start, 2.4)
        self.assertAlmostEqual(right.duration, 0.6)
        self.assertAlmostEqual(right.in_point, 0.4)
        self.assertNotEqual(left.id, right.id)
        self.assertIsNone(timeline.split_clip(design, "c1", 2.0))  # too close to the edge
        copy = timeline.duplicate_clip(design, right.id, 1.0)
        self.assertAlmostEqual(copy.start, 3.4)
        self.assertEqual(len(design.clips), 3)
        self.assertTrue(timeline.remove_clip(design, copy.id))
        self.assertIsNone(find_clip(design, copy.id))

    def test_track_flags_and_automation(self):
        design = self._design()
        track = timeline.set_track_flags(design, "A3", muted=True, solo=True, gain_db=-3.0)
        self.assertTrue(track.muted and track.solo)
        self.assertEqual(track.gain_db, -3.0)
        track = timeline.set_track_automation(design, "A3", [(1.0, -6.0), (0.0, 0.0), (2.0, -12.0)])
        self.assertEqual([p.time for p in track.automation], [0.0, 1.0, 2.0])
        self.assertIsNone(find_track(design, "A9"))

    def test_ensure_tracks_restores_missing(self):
        design = SoundDesign(tracks=[t for t in default_tracks() if t.id != "A4"])
        timeline.ensure_tracks(design)
        self.assertEqual([t.id for t in design.tracks], ["A1", "A2", "A3", "A4", "A5", "A6"])

    def test_overlap_detection(self):
        design = self._design()
        other = AudioClip(id="c2", track="A4", start=2.5, duration=1.0)
        self.assertEqual([c.id for c in timeline.overlaps_in_track(design, other)], ["c1"])
        far = AudioClip(id="c3", track="A3", start=2.5, duration=1.0)
        self.assertEqual(timeline.overlaps_in_track(design, far), [])

    def test_compute_drag_edit_move_and_trim(self):
        # move: shifts the whole clip, clamped to [0, timeline - duration]
        edit = timeline.compute_drag_edit("move", 2.0, 1.0, 0.0, 1.5, timeline_duration=20.0)
        self.assertEqual(edit, {"start": 3.5, "duration": 1.0, "in_point": 0.0})
        self.assertEqual(timeline.compute_drag_edit("move", 2.0, 1.0, 0.0, -10.0, 20.0)["start"], 0.0)
        self.assertEqual(timeline.compute_drag_edit("move", 2.0, 1.0, 0.0, 30.0, 20.0)["start"], 19.0)
        # trim right: shorten / extend the tail, never below MIN_CLIP_DURATION or timeline end
        edit = timeline.compute_drag_edit("trim_r", 2.0, 1.0, 0.0, 2.0, timeline_duration=20.0)
        self.assertEqual(edit, {"start": 2.0, "duration": 3.0, "in_point": 0.0})
        self.assertAlmostEqual(timeline.compute_drag_edit("trim_r", 2.0, 1.0, 0.0, -5.0, 20.0)["duration"], timeline.MIN_CLIP_DURATION)
        self.assertAlmostEqual(timeline.compute_drag_edit("trim_r", 19.5, 0.5, 0.0, 5.0, 20.0)["duration"], 0.5)
        # trim left: cuts the head and advances in_point so the audio stays aligned
        edit = timeline.compute_drag_edit("trim_l", 2.0, 4.0, 1.0, 1.0, timeline_duration=20.0)
        self.assertEqual(edit, {"start": 3.0, "duration": 3.0, "in_point": 2.0})
        # extending before the start of the source stops when in_point reaches 0
        edit = timeline.compute_drag_edit("trim_l", 2.0, 4.0, 1.0, -5.0, timeline_duration=20.0)
        self.assertEqual(edit, {"start": 1.0, "duration": 5.0, "in_point": 0.0})
        # cannot trim the head past the tail
        edit = timeline.compute_drag_edit("trim_l", 2.0, 1.0, 0.5, 100.0, timeline_duration=20.0)
        self.assertAlmostEqual(edit["duration"], timeline.MIN_CLIP_DURATION)
        self.assertAlmostEqual(edit["start"] + edit["duration"], 3.0)
        # result feeds directly into apply_clip_changes
        design = self._design()
        clip = timeline.apply_clip_changes(design, "c1", timeline.compute_drag_edit("trim_l", 2.0, 1.0, 0.0, 0.4, 20.0), 20.0)
        self.assertAlmostEqual(clip.start, 2.4)
        self.assertAlmostEqual(clip.duration, 0.6)
        self.assertAlmostEqual(clip.in_point, 0.4)

    def test_time_conversions(self):
        self.assertEqual(timeline.time_to_samples(1.5, 48000), 72000)
        self.assertEqual(timeline.time_to_frame(2.0, 24.0), 48)


class TaxonomyTests(unittest.TestCase):
    def test_tokenize_and_synonyms(self):
        tokens = taxonomy.tokenize("forest_birds-ambience.wav")
        self.assertIn("forest", tokens)
        self.assertIn("birds", tokens)
        self.assertIn("birdsambience", tokens)
        expanded = taxonomy.expand_tokens(["whoosh"])
        self.assertIn("swoosh", expanded)

    def test_category_inference(self):
        self.assertEqual(taxonomy.infer_sfx_category(taxonomy.tokenize("whoosh_fast")), "transitions")
        self.assertEqual(taxonomy.infer_sfx_category(taxonomy.tokenize("riser_tonal")), "transitions")
        self.assertEqual(taxonomy.infer_sfx_category(taxonomy.tokenize("impact_deep")), "impacts")
        self.assertEqual(taxonomy.infer_sfx_category(taxonomy.tokenize("car_engine_passby")), "real_world")
        self.assertEqual(taxonomy.infer_sfx_category(taxonomy.tokenize("suspense_sting")), "emotional")
        self.assertEqual(taxonomy.infer_sfx_category(taxonomy.tokenize("pop_ui")), "ui")
        self.assertEqual(taxonomy.infer_sfx_category(taxonomy.tokenize("mystery_blob")), "uncategorized")
        self.assertEqual(taxonomy.infer_music_category(taxonomy.tokenize("cinematic_epic_90bpm")), "cinematic")
        self.assertEqual(taxonomy.infer_music_category(taxonomy.tokenize("comedy_quirky_120bpm")), "comedy")
        self.assertEqual(taxonomy.infer_mood(taxonomy.tokenize("calm_ambient")), "calm")
        self.assertEqual(taxonomy.infer_environment(taxonomy.tokenize("forest_ambience_birds")), "forest")


class AIHelperTests(unittest.TestCase):
    def test_parse_json_loose(self):
        self.assertEqual(parse_json_loose('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(parse_json_loose('Sure! Here is the plan: {"b": [1, 2]} done'), {"b": [1, 2]})
        with self.assertRaises(AIProviderError):
            parse_json_loose("no json here")

    def test_client_chat_and_transcribe_with_mock(self):
        settings = ProviderSettings(provider="openai_compatible", base_url="http://fake.local/v1", model="fake-model", api_key="k-123")
        client = OpenAICompatibleClient(settings)
        calls = []

        class FakeResponse:
            def __init__(self, payload):
                self.payload = payload

            def read(self):
                return json.dumps(self.payload).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def fake_urlopen(request, timeout=None):
            calls.append(request)
            if request.full_url.endswith("/chat/completions"):
                body = json.loads(request.data.decode("utf-8"))
                self.assertIn("response_format", body)
                return FakeResponse({"choices": [{"message": {"content": '{"answer": "ok"}'}}]})
            if request.full_url.endswith("/audio/transcriptions"):
                return FakeResponse({"text": "hello world", "segments": [{"start": 0.0, "end": 1.0, "text": "hello world"}]})
            raise AssertionError("unexpected URL " + request.full_url)

        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "a.wav"
            wav.write_bytes(b"RIFF0000WAVE")
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                result = client.chat_json([{"role": "user", "content": "hi"}])
                self.assertEqual(result, {"answer": "ok"})
                transcription = client.transcribe(wav, "whisper-x")
                self.assertEqual(transcription["text"], "hello world")
        self.assertEqual(calls[0].get_header("Authorization"), "Bearer k-123")
        self.assertIn(b'name="model"', calls[1].data)
        self.assertIn(b'filename="a.wav"', calls[1].data)
        self.assertIn(b"whisper-x", calls[1].data)

    def test_heuristic_emotion(self):
        features = {"brightness": 0.6, "saturation": 0.4}
        self.assertEqual(emotion_analyzer.heuristic_emotion(features, "This is absolutely amazing! I love it", 0.5, 0.5)[0], "exciting")
        self.assertEqual(emotion_analyzer.heuristic_emotion(features, "haha that is hilarious, what a joke", 0.5, 0.2)[0], "funny")
        self.assertEqual(emotion_analyzer.heuristic_emotion(features, "We must be careful, danger is near", 0.5, 0.2)[0], "tense")
        self.assertEqual(emotion_analyzer.heuristic_emotion({}, "", 0.0, 0.0)[0], "neutral")
        self.assertEqual(emotion_analyzer.normalize_emotion("SUSPENSE"), "suspenseful")
        self.assertEqual(emotion_analyzer.normalize_mood("Funny"), "comedy")

    def test_llm_pass_applies_and_caches(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig(home_dir=tmp)
            cache = CacheManager(cfg.cache_dir)
            analyzer = VideoAnalyzer(cfg, cache, use_ai=False)
            result = AnalysisResult(duration=10.0, video_hash="video-abc", scenes=[
                Scene(index=0, start=0.0, end=5.0, environment="forest", emotion="calm", importance=0.4),
                Scene(index=1, start=5.0, end=10.0, environment="city", emotion="calm", importance=0.4),
            ])
            payload = {
                "summary": "A journey.", "emotional_arc": "calm → tense",
                "scenes": [
                    {"index": 0, "emotion": "exciting", "mood": "energetic", "importance": 0.9, "music_needed": True, "notes": "pump it"},
                    {"index": 1, "emotion": "tense", "mood": "suspense", "importance": 0.7, "music_needed": False, "notes": "hold back"},
                ],
                "key_moments": [{"time": 99, "end": 120, "type": "reveal", "description": "boom", "importance": 0.85}],
                "music_hints": [{"start": 0, "end": 4, "mood": "energetic", "intensity": 0.8, "note": "drive"}],
                "sfx_hints": [{"time": 1.5, "category": "impacts", "keywords": ["impact"], "intensity": 0.8, "reason": "hit"}],
            }

            class FakeClient:
                settings = ProviderSettings(provider="openai_compatible", base_url="http://x/v1", model="m")
                calls = 0

                def chat_json(self, messages, max_tokens=0, temperature=0.0):
                    FakeClient.calls += 1
                    return payload

            analyzer._apply_llm_pass(FakeClient(), result)
            self.assertEqual(FakeClient.calls, 1)
            self.assertEqual(result.summary, "A journey.")
            self.assertEqual(result.scenes[0].emotion, "exciting")
            self.assertEqual(result.scenes[0].mood, "energetic")
            self.assertEqual(result.scenes[0].importance, 0.9)
            self.assertEqual(result.scenes[1].emotion, "tense")
            self.assertFalse(result.scenes[1].music_needed)
            self.assertEqual(result.key_moments[0]["time"], 10.0)  # clamped to duration
            self.assertEqual(result.music_hints[0]["mood"], "energetic")
            self.assertEqual(result.sfx_hints[0]["keywords"], ["impact"])
            # Second call is served from cache
            analyzer._apply_llm_pass(FakeClient(), result)
            self.assertEqual(FakeClient.calls, 1)


class RecentProjectsTests(unittest.TestCase):
    def _write_project(self, folder: Path, filename: str, name: str = "", video: str = "", mtime: float | None = None) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / filename
        payload = {"name": name, "video": {"path": video}}
        path.write_text(json.dumps(payload), encoding="utf-8")
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    def test_remember_project_dedups_and_limits(self):
        paths = [f"/tmp/p{i}.aadproj" for i in range(5)]
        recent: list[str] = []
        for item in paths:
            recent = remember_project(recent, item, limit=3)
        self.assertEqual(recent, [paths[4], paths[3], paths[2]])
        # re-opening an existing entry moves it to the front without duplicating
        recent = remember_project(recent, paths[3], limit=3)
        self.assertEqual(recent, [paths[3], paths[4], paths[2]])
        self.assertEqual(len(recent), 3)
        self.assertEqual(remember_project(None, paths[0], limit=3), [str(Path(paths[0]).resolve())])

    def test_project_summary_and_collect_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            projects_dir = root / "projects"
            p1 = self._write_project(projects_dir, "one.aadproj", name="Phim Một", video="/videos/mot.mp4", mtime=1_700_000_000)
            p2 = self._write_project(projects_dir, "two.aadproj", name="", video="", mtime=1_700_100_000)
            p3 = self._write_project(projects_dir, "three.aadproj", name="Phim Ba", video="/videos/ba.mp4", mtime=1_700_200_000)
            outside = self._write_project(root / "elsewhere", "outside.aadproj", name="Ngoài", mtime=1_700_300_000)
            broken = projects_dir / "broken.aadproj"
            broken.write_text("{not json", encoding="utf-8")
            os.utime(broken, (1_600_000_000, 1_600_000_000))

            summary = project_summary(p1)
            self.assertEqual(summary["name"], "Phim Một")
            self.assertEqual(summary["video"], "mot.mp4")
            self.assertEqual(summary["path"], str(p1.resolve()))
            self.assertRegex(summary["modified"], r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}$")
            self.assertEqual(project_summary(p2)["name"], "two")  # falls back to the file stem
            self.assertEqual(project_summary(p2)["video"], "")
            self.assertIsNone(project_summary(root / "missing.aadproj"))
            self.assertEqual(project_summary(broken)["name"], "broken")  # unreadable JSON still listed

            entries = collect_projects([str(outside), str(p1), str(root / "gone.aadproj"), str(outside)], projects_dir, "aadproj")
            names = [e["name"] for e in entries]
            self.assertEqual(names[:2], ["Ngoài", "Phim Một"])  # recent order preserved, duplicates/missing skipped
            self.assertTrue(entries[0]["recent"])
            self.assertTrue(entries[1]["recent"])
            rest = entries[2:]
            self.assertTrue(all(not e["recent"] for e in rest))
            self.assertEqual(names[2:], ["Phim Ba", "two", "broken"])  # remaining saved projects newest first
            self.assertEqual(len(collect_projects([str(outside)], projects_dir, "aadproj", limit=2)), 2)

    def test_recent_projects_persist_in_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            project_path = Path(tmp) / "p.aadproj"
            project_path.write_text("{}", encoding="utf-8")
            cfg = AppConfig(home_dir=home)
            cfg.recent_projects = remember_project(cfg.recent_projects, project_path)
            cfg.save_local()
            with mock.patch.dict(os.environ, {"AAD_HOME": str(home)}):
                loaded = AppConfig.load(load_dotenv_files=False)
            self.assertEqual(loaded.recent_projects, [str(project_path.resolve())])
            # a corrupt value in config.json must not crash loading
            data = json.loads((home / "config.json").read_text(encoding="utf-8"))
            data["recent_projects"] = "not-a-list"
            (home / "config.json").write_text(json.dumps(data), encoding="utf-8")
            with mock.patch.dict(os.environ, {"AAD_HOME": str(home)}):
                loaded2 = AppConfig.load(load_dotenv_files=False)
            self.assertEqual(loaded2.recent_projects, [])

if __name__ == "__main__":
    unittest.main()
