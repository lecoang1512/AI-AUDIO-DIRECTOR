"""Tests for video probing, scene detection, heuristics, transcript analysis and caching."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import helpers
from app.core.cache import CacheManager
from app.core.config import AppConfig
from app.core.models import AnalysisResult, Scene, TranscriptSegment
from app.engines import transcript_analyzer
from app.engines.video_analyzer import VideoAnalyzer
from app.video import features as feat
from app.video import scene_detector
from app.video.probe import VideoProbeError, probe_video


class FrameReaderTests(unittest.TestCase):
    """FrameReader is the Qt-free frame source of the in-app video preview."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmpdir = Path(cls.tmp.name)
        cls.video = helpers.make_video(cls.tmpdir / "reader.mp4", scene_seconds=2.0, fps=12, width=320, height=180)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_seek_and_sequential_reads(self):
        import numpy as np
        from app.video.frame_reader import FrameReader

        reader = FrameReader(self.video)
        self.assertTrue(reader.open())
        self.assertTrue(reader.is_open)
        self.assertAlmostEqual(reader.fps, 12.0, delta=0.1)
        self.assertGreater(reader.frame_count, 50)
        self.assertAlmostEqual(reader.duration, 6.0, delta=0.3)

        f0 = reader.frame_at_time(0.0)
        self.assertIsNotNone(f0)
        self.assertEqual(f0.shape, (180, 320, 3))
        self.assertEqual(f0.dtype, np.uint8)
        f2 = reader.frame_at_time(2.0)
        self.assertIsNotNone(f2)
        self.assertGreater(float(np.abs(f2.astype(np.int32) - f0.astype(np.int32)).mean()), 0.0)

        # sequential playback returns new frames only when time advances
        self.assertIsNotNone(reader.frame_for_time(2.2))
        self.assertIsNone(reader.frame_for_time(2.2))
        # going backwards re-seeks
        self.assertIsNotNone(reader.frame_for_time(0.5))
        # jumping far ahead still returns a frame (reads are bounded per call)
        self.assertIsNotNone(reader.frame_for_time(5.5))

        reader.close()
        self.assertFalse(reader.is_open)
        self.assertIsNone(reader.frame_at_time(1.0))
        self.assertFalse(FrameReader(self.tmpdir / "missing.mp4").open())

    def test_frame_reader_downscales_to_max_width(self):
        from app.video.frame_reader import FrameReader, open_video_reader

        reader = FrameReader(self.video, max_width=160)
        self.assertTrue(reader.open())
        frame = reader.frame_at_time(0.0)
        self.assertIsNotNone(frame)
        self.assertEqual(frame.shape, (90, 160, 3))  # aspect ratio kept, even height
        seq = reader.frame_for_time(1.0)
        if seq is not None:
            self.assertEqual(seq.shape, (90, 160, 3))
        reader.close()
        # default FrameReader keeps full resolution (analysis code relies on it)
        full = FrameReader(self.video)
        self.assertTrue(full.open())
        self.assertEqual(full.frame_at_time(0.0).shape, (180, 320, 3))
        full.close()
        # open_video_reader forwards max_width to the OpenCV reader (preview uses 960)
        preview = open_video_reader(self.video, max_width=160)
        self.assertIsNotNone(preview)
        self.assertEqual(preview.frame_at_time(0.0).shape, (90, 160, 3))
        preview.close()


class FFmpegFallbackTests(unittest.TestCase):
    """FFmpeg-pipe decoder + numpy image helpers used when OpenCV video decoding fails."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmpdir = Path(cls.tmp.name)
        cls.video = helpers.make_video(cls.tmpdir / "fallback.mp4", scene_seconds=3.0, fps=12, width=320, height=180)
        cls.info = probe_video(cls.video, AppConfig(home_dir=cls.tmpdir / "home"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_ffmpeg_frame_reader(self):
        import numpy as np
        from app.video.ffmpeg_frames import FFmpegFrameReader

        reader = FFmpegFrameReader(self.video, ffmpeg="ffmpeg", ffprobe="ffprobe", max_width=160)
        self.assertTrue(reader.open())
        self.assertTrue(reader.is_open)
        self.assertAlmostEqual(reader.fps, 12.0, delta=0.2)
        self.assertAlmostEqual(reader.duration, 9.0, delta=0.3)

        f0 = reader.frame_at_time(0.0)
        self.assertIsNotNone(f0)
        self.assertEqual(f0.shape, (90, 160, 3))
        self.assertEqual(f0.dtype, np.uint8)
        f5 = reader.frame_at_time(5.0)
        self.assertIsNotNone(f5)
        self.assertGreater(float(np.abs(f5.astype(np.int32) - f0.astype(np.int32)).mean()), 0.0)

        # sequential playback advances the pipe; going backwards re-seeks
        self.assertIsNotNone(reader.frame_for_time(5.2))
        self.assertIsNotNone(reader.frame_for_time(0.5))
        reader.close()
        self.assertFalse(reader.is_open)
        self.assertIsNone(reader.frame_at_time(1.0))
        self.assertFalse(FFmpegFrameReader(self.tmpdir / "missing.mp4").open())

    def test_open_video_reader_falls_back_to_ffmpeg(self):
        from unittest import mock
        from app.video import frame_reader
        from app.video.ffmpeg_frames import FFmpegFrameReader

        with mock.patch.object(frame_reader.FrameReader, "open", return_value=False):
            reader = frame_reader.open_video_reader(self.video, ffmpeg="ffmpeg", ffprobe="ffprobe")
        self.assertIsInstance(reader, FFmpegFrameReader)
        self.assertIsNotNone(reader.frame_at_time(0.0))
        reader.close()

    def test_scene_detection_fallback_without_opencv(self):
        from unittest import mock

        with mock.patch.object(scene_detector, "_require_cv2", side_effect=scene_detector.SceneDetectionError("no cv2")):
            cuts, motion = scene_detector.analyze_visuals(self.video, self.info)
        self.assertEqual(len(cuts), 3)
        self.assertAlmostEqual(cuts[0].start, 0.0, delta=0.05)
        self.assertAlmostEqual(cuts[1].start, 3.0, delta=0.5)
        self.assertAlmostEqual(cuts[2].end, 9.0, delta=0.2)
        self.assertGreater(len(motion), 10)
        self.assertTrue(all(0.0 <= p["v"] <= 1.0 for p in motion))

    def test_grab_frames_and_jpeg_fallback_without_opencv(self):
        from unittest import mock

        with mock.patch.object(scene_detector, "_require_cv2", side_effect=scene_detector.SceneDetectionError("no cv2")):
            frames = scene_detector.grab_frames(self.video, [0.5, 4.0, 7.0], fps=self.info.fps, max_width=160)
            self.assertEqual(len(frames), 3)
            self.assertTrue(all(frame is not None for _, frame in frames))
            self.assertTrue(all(frame.shape[0] <= 90 and frame.shape[1] <= 160 for _, frame in frames))
            jpeg = scene_detector.frame_jpeg_bytes(frames[0][1])
            self.assertEqual(jpeg[:2], b"\xff\xd8")
            thumb = self.tmpdir / "thumb_fallback.jpg"
            self.assertTrue(scene_detector.save_thumbnail(frames[0][1], thumb))
            self.assertTrue(thumb.is_file())

    def test_features_fallback_without_opencv(self):
        import numpy as np
        from unittest import mock

        frame = np.zeros((90, 160, 3), dtype=np.uint8)
        frame[..., 1] = 180  # green (BGR)
        with mock.patch.object(feat, "_require_cv2", side_effect=ImportError("no cv2")):
            features = feat.frame_features(frame)
        self.assertIn("green_ratio", features)
        self.assertGreater(features["green_ratio"], 0.5)
        self.assertIn("edge_density", features)

    def test_imgproc_matches_opencv_ranges(self):
        import numpy as np
        from app.video import imgproc

        red = np.zeros((2, 2, 3), dtype=np.uint8)
        red[..., 2] = 255
        green = np.zeros((2, 2, 3), dtype=np.uint8)
        green[..., 1] = 255
        blue = np.zeros((2, 2, 3), dtype=np.uint8)
        blue[..., 0] = 255
        hsv = imgproc.bgr_to_hsv(np.stack([red, green, blue], axis=0))
        self.assertAlmostEqual(float(hsv[0, 0, 0, 0]), 0.0, delta=1.0)
        self.assertAlmostEqual(float(hsv[1, 0, 0, 0]), 60.0, delta=1.0)
        self.assertAlmostEqual(float(hsv[2, 0, 0, 0]), 120.0, delta=1.0)
        self.assertEqual(float(hsv[0, 0, 0, 1]), 255.0)
        hist = imgproc.hs_histogram(hsv)
        self.assertEqual(hist.shape, (24 * 12,))
        self.assertAlmostEqual(float(hist.sum()), 1.0, delta=1e-3)


class VideoAnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmpdir = Path(cls.tmp.name)
        cls.video = helpers.make_video(cls.tmpdir / "demo.mp4", scene_seconds=3.0, fps=12, width=320, height=180)
        cls.config = AppConfig(home_dir=cls.tmpdir / "home")
        cls.config.ensure_dirs()
        cls.cache = CacheManager(cls.config.cache_dir)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_probe_video(self):
        info = probe_video(self.video, self.config)
        self.assertAlmostEqual(info.duration, 9.0, delta=0.3)
        self.assertEqual(info.fps, 12.0)
        self.assertEqual((info.width, info.height), (320, 180))
        self.assertTrue(info.has_video)
        self.assertTrue(info.has_audio)
        self.assertEqual(info.video_codec, "h264")
        self.assertEqual(info.audio_codec, "aac")
        self.assertGreater(info.frame_count, 90)
        with self.assertRaises(VideoProbeError):
            probe_video(self.tmpdir / "missing.mp4", self.config)
        bad = self.tmpdir / "bad.mp4"
        bad.write_text("not a video")
        with self.assertRaises(VideoProbeError):
            probe_video(bad, self.config)

    def test_scene_detection_and_frames(self):
        info = probe_video(self.video, self.config)
        cuts, motion = scene_detector.analyze_visuals(self.video, info)
        self.assertEqual(len(cuts), 3)
        self.assertAlmostEqual(cuts[0].start, 0.0, delta=0.05)
        self.assertAlmostEqual(cuts[1].start, 3.0, delta=0.45)
        self.assertAlmostEqual(cuts[1].end, 6.0, delta=0.45)
        self.assertAlmostEqual(cuts[2].end, 9.0, delta=0.1)
        self.assertGreater(len(motion), 10)
        self.assertTrue(all(0.0 <= p["v"] <= 1.0 for p in motion))
        frames = scene_detector.grab_frames(self.video, [0.5, 4.0, 7.0], fps=info.fps)
        self.assertEqual(len(frames), 3)
        self.assertTrue(all(frame is not None for _, frame in frames))
        jpeg = scene_detector.frame_jpeg_bytes(frames[0][1])
        self.assertEqual(jpeg[:2], b"\xff\xd8")
        thumb = self.tmpdir / "thumb.jpg"
        self.assertTrue(scene_detector.save_thumbnail(frames[0][1], thumb))
        self.assertTrue(thumb.is_file())

    def test_heuristic_environment_classifier(self):
        self.assertEqual(feat.classify_environment({"green_ratio": 0.4, "brightness": 0.5})[0], "forest")
        self.assertEqual(feat.classify_environment({
            "gray_ratio": 0.5, "brightness": 0.45, "green_ratio": 0.0, "blue_ratio": 0.0,
            "dark_ratio": 0.0, "warm_ratio": 0.0, "saturation": 0.1,
        })[0], "city")
        self.assertEqual(feat.classify_environment({
            "brightness": 0.9, "saturation": 0.05, "gray_ratio": 0.8, "dark_ratio": 0.0,
            "warm_ratio": 0.0, "green_ratio": 0.0, "blue_ratio": 0.0,
        })[0], "office")
        self.assertEqual(feat.classify_environment({"dark_ratio": 0.7, "brightness": 0.1})[0], "night")
        self.assertEqual(feat.classify_environment({})[0], "unknown")

    def test_analyzer_heuristic_mode_and_cache(self):
        info = probe_video(self.video, self.config)
        cfg = AppConfig(home_dir=self.tmpdir / "home_analyzer")
        cfg.ensure_dirs()
        result = VideoAnalyzer(cfg, CacheManager(cfg.cache_dir), use_ai=True).analyze(info)
        self.assertEqual(result.provider_info["mode"], "heuristic")
        self.assertEqual(len(result.scenes), 3)
        self.assertEqual([s.environment for s in result.scenes], ["forest", "city", "office"])
        for scene in result.scenes:
            self.assertEqual(scene.source, "heuristic")
            self.assertTrue(Path(scene.thumbnail).is_file())
            self.assertTrue(scene.description)
            self.assertIn(scene.emotion, ("happy", "sad", "exciting", "suspenseful", "dramatic", "funny", "inspirational", "calm", "tense", "neutral"))
            self.assertGreater(scene.importance, 0.0)
            self.assertLessEqual(scene.importance, 1.0)
            self.assertTrue(scene.dialogue_present)
        self.assertTrue(result.motion_curve)
        self.assertTrue(result.summary)
        self.assertTrue(result.emotional_arc)
        self.assertIn("stt", result.provider_info)
        again = VideoAnalyzer(cfg, CacheManager(cfg.cache_dir), use_ai=True).analyze(info)
        self.assertTrue(again.provider_info.get("cached"))
        offline = VideoAnalyzer(cfg, CacheManager(cfg.cache_dir), use_ai=False).analyze(info)
        self.assertFalse(offline.provider_info.get("cached", False))
        self.assertEqual(offline.provider_info["use_ai"], False)

    def test_transcript_refinement_and_key_statements(self):
        segments = [
            TranscriptSegment(start=0.0, end=6.0, text="This is a simple sentence. The important thing is to remember the key result! Thanks for watching."),
            TranscriptSegment(start=6.0, end=8.0, text="ok"),
        ]
        refined, speakers = transcript_analyzer.refine_transcript(segments, 10.0)
        self.assertGreaterEqual(len(refined), 3)
        self.assertEqual(speakers, ["Speaker 1"])
        key_segments = [s for s in refined if s.is_key_statement]
        self.assertTrue(key_segments)
        self.assertIn("important", key_segments[0].text)
        self.assertEqual([s.index for s in refined], list(range(len(refined))))
        self.assertTrue(all(0.0 <= s.emphasis <= 1.0 for s in refined))
        self.assertFalse(transcript_analyzer.score_segment("haha")[1])
        self.assertTrue(transcript_analyzer.score_segment("The most important result is 42! Remember this.")[1])
        self.assertEqual(transcript_analyzer.transcript_overlap_seconds(refined, 0.0, 100.0), sum(s.end - s.start for s in refined))

    def test_vision_data_application_sanitises(self):
        scene = Scene(index=0, start=0.0, end=5.0, environment="unknown", emotion="neutral", importance=0.0)
        analyzer = VideoAnalyzer(self.config, self.cache, use_ai=False)
        analyzer._apply_vision(scene, {
            "description": "A man opens a door in a cafe. " * 20,
            "location": "cafe",
            "environment": "restaurant",
            "indoor": True,
            "people": ["man", 3, None],
            "objects": ["door", "door"],
            "actions": ["opens door"],
            "vehicles": "car",
            "machines": [],
            "nature": [],
            "events": ["door opens"],
            "emotion": "calm",
            "mood": "funny",
            "energy": 2.5,
            "importance": -1,
            "music_needed": False,
            "sfx_moments": [
                {"time": 3.0, "category": "real_world", "keywords": ["door", "creak"], "intensity": 0.7, "reason": "door opens"},
                {"time": 100.0, "keywords": ["x"]},
                "bad",
            ],
            "notes": "n",
        }, 0.0, 5.0)
        self.assertEqual(scene.environment, "restaurant")
        self.assertTrue(scene.indoor)
        self.assertEqual(scene.people, ["man", "3"])
        self.assertEqual(scene.objects, ["door"])
        self.assertEqual(scene.vehicles, ["car"])
        self.assertEqual(scene.emotion, "calm")
        self.assertEqual(scene.mood, "comedy")
        self.assertEqual(scene.energy, 1.0)
        self.assertEqual(scene.importance, 0.0)
        self.assertFalse(scene.music_needed)
        self.assertEqual(len(scene.sfx_moments), 1)
        self.assertEqual(scene.sfx_moments[0]["keywords"], ["door", "creak"])
        self.assertLessEqual(len(scene.description), 400)

    def test_silent_video_analysis(self):
        silent = helpers.make_video(self.tmpdir / "silent.mp4", with_audio=False, scene_seconds=2.0)
        info = probe_video(silent, self.config)
        self.assertFalse(info.has_audio)
        cfg = AppConfig(home_dir=self.tmpdir / "home_silent")
        cfg.ensure_dirs()
        result = VideoAnalyzer(cfg, CacheManager(cfg.cache_dir), use_ai=False).analyze(info)
        self.assertTrue(all(not s.dialogue_present for s in result.scenes))
        self.assertEqual(result.transcript, [])

    def test_heuristic_key_moments(self):
        result = AnalysisResult(duration=10.0, scenes=[
            Scene(index=0, start=0.0, end=5.0, importance=0.8, description="forest", environment="forest"),
            Scene(index=1, start=5.0, end=10.0, importance=0.3, description="office", environment="office"),
        ], transcript=[TranscriptSegment(start=6.0, end=8.0, text="The key point is 7!", is_key_statement=True, emphasis=0.8)])
        moments = VideoAnalyzer._heuristic_key_moments(result)
        types = [m["type"] for m in moments]
        self.assertIn("opening", types)
        self.assertIn("statement", types)
        self.assertEqual(sorted(round(m["time"]) for m in moments), [0, 6])


if __name__ == "__main__":
    unittest.main()
