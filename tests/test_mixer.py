"""Tests for the multitrack mixer, ducking, mastering and clip rendering."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

import helpers
from app.audio import dsp, io, mixer
from app.core.config import AppConfig
from app.core.models import (
    SOURCE_KIND_VIDEO_AUDIO,
    SOURCE_KIND_VIDEO_AUDIO_PROCESSED,
    AudioClip,
    DuckingSettings,
    MasteringSettings,
    Project,
    SoundDesign,
    VideoInfo,
    VoiceSettings,
    default_tracks,
)

SR = 48000


class MixerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self.tmp.name)
        self.cfg = AppConfig(home_dir=self.tmpdir / "home")
        self.cfg.ensure_dirs()
        self.lib, self.files = helpers.make_library(self.tmpdir, self.cfg)
        t = np.arange(SR * 4) / SR
        dialogue = np.zeros(SR * 4, dtype=np.float32)
        for start in (0.5, 2.5):
            a = int(start * SR)
            b = a + int(0.8 * SR)
            dialogue[a:b] = (0.3 * np.sin(2 * np.pi * 180 * t[: b - a]) * np.hanning(b - a)).astype(np.float32)
        self.dialogue_path = self.tmpdir / "dialogue.wav"
        io.write_wav(self.dialogue_path, np.stack([dialogue, dialogue * 0.95], axis=1), SR, 24)
        self.project = Project(name="MixerTest")
        self.project.video = VideoInfo(path=str(self.dialogue_path), duration=4.0, has_audio=True, fps=24, width=320, height=180)
        self.project.design = self._design()

    def tearDown(self):
        self.tmp.cleanup()

    def _asset(self, name: str):
        for asset in self.lib.list_assets():
            if asset.name == name:
                return asset
        raise AssertionError(f"asset not found: {name}")

    def _design(self, voice_enabled=False, ducking=True, target=-14.0, tp=-1.0) -> SoundDesign:
        tracks = default_tracks()
        design = SoundDesign(
            tracks=tracks,
            voice=VoiceSettings(enabled=voice_enabled, denoise_strength=0.5),
            master=MasteringSettings(target_lufs=target, true_peak_db=tp, limiter=True, sample_rate=SR, bit_depth=24),
            ducking=DuckingSettings(enabled=ducking, music_db=-12.0, ambient_db=-6.0, sfx_db=-4.0, cinematic_db=0.0),
        )
        music = self._asset("cinematic_epic_90bpm")
        ambience = self._asset("forest_ambience_birds")
        whoosh = self._asset("whoosh_fast")
        design.clips = [AudioClip(track="A1", source_kind=SOURCE_KIND_VIDEO_AUDIO, source_path=str(self.dialogue_path), name="Original dialogue", start=0.0, duration=4.0, role="dialogue")]
        if voice_enabled:
            tracks[0].muted = True
            design.clips.append(AudioClip(track="A2", source_kind=SOURCE_KIND_VIDEO_AUDIO_PROCESSED, source_path=str(self.dialogue_path), name="Enhanced dialogue", start=0.0, duration=4.0, role="dialogue_processed"))
        design.clips += [
            AudioClip(track="A3", asset_id=music.id, source_path=music.path, name=music.name, start=0.0, duration=4.0, in_point=0.5, gain_db=-8.0, fade_in=0.3, fade_out=0.3, role="music", loop=True, loop_crossfade=0.3),
            AudioClip(track="A5", asset_id=ambience.id, source_path=ambience.path, name=ambience.name, start=0.0, duration=4.0, gain_db=-16.0, fade_in=0.2, fade_out=0.2, role="ambient", loop=True, loop_crossfade=0.2),
            AudioClip(track="A4", asset_id=whoosh.id, source_path=whoosh.path, name=whoosh.name, start=1.9, duration=0.5, gain_db=-8.0, fade_in=0.01, fade_out=0.1, role="sfx"),
        ]
        return design

    # ------------------------------------------------------------------ tests
    def test_render_mastering_and_stems(self):
        result = mixer.render_project(self.project, self.cfg)
        self.assertEqual(result.sample_rate, SR)
        self.assertEqual(len(result.mix), SR * 4)
        self.assertAlmostEqual(result.loudness["integrated_lufs"], -14.0, delta=0.3)
        self.assertLessEqual(result.loudness["true_peak_db"], -1.0 + 0.05)
        self.assertEqual(set(result.stems.keys()), {"A1", "A3", "A4", "A5"})
        self.assertEqual(set(result.active_stems.keys()), {"A1", "A3", "A4", "A5"})
        for arr in result.stems.values():
            self.assertTrue(np.all(np.isfinite(arr)))
            self.assertEqual(len(arr), SR * 4)
        # pre-master + master gain ≈ target
        self.assertAlmostEqual(result.pre_master_loudness["integrated_lufs"] + result.master_gain_db, -14.0, delta=1.5)
        self.assertGreaterEqual(result.limiter_iterations, 1)
        summary = result.summary()
        self.assertIn("loudness", summary)
        self.assertEqual(summary["sample_rate"], SR)

    def test_ducking_lowers_beds_during_dialogue(self):
        ducked = mixer.render_project(self.project, self.cfg)
        self.project.design.ducking.enabled = False
        plain = mixer.render_project(self.project, self.cfg)
        speech = slice(int(0.7 * SR), int(1.2 * SR))
        diff_music = dsp.rms_db(ducked.stems["A3"][speech]) - dsp.rms_db(plain.stems["A3"][speech])
        self.assertLess(diff_music, -8.0)
        self.assertGreater(diff_music, -14.0)
        # SFX bed also ducked (dialogue-first mixing) - whoosh clip overlaps 1.9-2.4, before speech at 2.5
        self.assertIn("A4", ducked.stems)
        # recovers in the gap between bursts (release 0.35 s)
        gap = slice(int(1.65 * SR), int(1.8 * SR))
        self.assertAlmostEqual(dsp.rms_db(ducked.stems["A3"][gap]), dsp.rms_db(plain.stems["A3"][gap]), delta=2.0)

    def test_voice_pipeline_and_active_tracks(self):
        self.project.design = self._design(voice_enabled=True)
        result = mixer.render_project(self.project, self.cfg)
        self.assertIn("A1", result.stems)  # raw dialogue still rendered for stem export
        self.assertIn("A2", result.stems)
        self.assertNotIn("A1", result.active_stems)
        self.assertIn("A2", result.active_stems)
        self.assertIsNotNone(result.processed_dialogue_report)
        self.assertAlmostEqual(result.processed_dialogue_report["loudness_after_lufs"], -16.0, delta=0.6)

    def test_solo_mute_and_silent_mix(self):
        for track in self.project.design.tracks:
            if track.id == "A3":
                track.solo = True
        result = mixer.render_project(self.project, self.cfg)
        self.assertEqual(list(result.active_stems.keys()), ["A3"])
        self.assertTrue(np.all(np.isfinite(result.mix)))
        for track in self.project.design.tracks:
            track.solo = False
            track.muted = True
        silent = mixer.render_project(self.project, self.cfg)
        self.assertEqual(silent.active_stems, {})
        self.assertIsNone(silent.loudness["integrated_lufs"])

    def test_stem_cache_reuses_unchanged_tracks(self):
        """Editing preview: unchanged track stems are reused; only the edited track re-renders."""
        from app.core.models import find_track

        def counting(renderer, calls):
            original = renderer.render_track

            def spy(track, approved):
                calls.append(track.id)
                return original(track, approved)

            renderer.render_track = spy
            return renderer

        mixer.clear_stem_cache()
        try:
            calls: list[str] = []
            base = counting(mixer.AudioRenderer(self.project, self.cfg), calls).render()
            self.assertTrue(calls)  # cold cache renders every track with content
            self.assertIn("A3", base.active_stems)

            # only a mute changes → no track needs re-rendering at all
            find_track(self.project.design, "A3").muted = True
            calls.clear()
            muted = counting(mixer.AudioRenderer(self.project, self.cfg), calls).render()
            self.assertEqual(calls, [])
            self.assertNotIn("A3", muted.active_stems)
            self.assertIn("A4", muted.active_stems)
            self.assertTrue(np.allclose(muted.stems["A3"], base.stems["A3"]))

            # editing one clip on A4 → only the A4 stem is re-rendered
            find_track(self.project.design, "A3").muted = False
            clip = next(c for c in self.project.design.clips if c.track == "A4")
            clip.gain_db -= 3.0
            calls.clear()
            edited = counting(mixer.AudioRenderer(self.project, self.cfg), calls).render()
            self.assertEqual(calls, ["A4"])
            self.assertTrue(np.allclose(edited.stems["A3"], base.stems["A3"]))
            self.assertFalse(np.allclose(edited.stems["A4"], base.stems["A4"]))

            # the cached result is identical to a fresh (uncached) render
            mixer.clear_stem_cache()
            fresh = mixer.render_project(self.project, self.cfg)
            self.assertTrue(np.allclose(edited.mix, fresh.mix, atol=1e-5))
            self.assertEqual(edited.loudness, fresh.loudness)
        finally:
            mixer.clear_stem_cache()

    def test_pending_and_rejected_clips_are_not_rendered(self):
        self.project.design.clips[-1].status = "proposed"
        result = mixer.render_project(self.project, self.cfg)
        self.assertNotIn("A4", result.stems)
        self.project.design.clips[-1].status = "approved"
        self.project.design.clips[-1].enabled = False
        result = mixer.render_project(self.project, self.cfg)
        self.assertNotIn("A4", result.stems)

    def test_missing_asset_raises_render_error(self):
        self.project.design.clips.append(AudioClip(track="A4", asset_id="x", source_path=str(self.tmpdir / "missing.wav"), name="missing", start=0.0, duration=1.0, status="approved"))
        with self.assertRaises(mixer.RenderError):
            mixer.render_project(self.project, self.cfg)

    def test_clip_pitch_and_fades(self):
        tone_path = self.tmpdir / "tone440.wav"
        io.write_wav(tone_path, np.stack([helpers.tone(440, 2.0, 0.4)] * 2, axis=1), SR, 24)
        clip = AudioClip(track="A4", source_path=str(tone_path), name="tone", start=0.0, duration=2.0, gain_db=0.0, pitch_semitones=12.0, role="sfx")
        renderer = mixer.AudioRenderer(self.project, self.cfg)
        audio = renderer.render_clip(clip)
        self.assertEqual(len(audio), SR * 2)
        spectrum = np.abs(np.fft.rfft(audio[:, 0] * np.hanning(len(audio))))
        freqs = np.fft.rfftfreq(len(audio), 1 / SR)
        peak = float(freqs[int(np.argmax(spectrum))])
        self.assertAlmostEqual(peak, 880.0, delta=12.0)
        clip.pitch_semitones = 0.0
        clip.fade_in = 0.5
        clip.gain_db = -6.0
        audio = renderer.render_clip(clip)
        self.assertLess(dsp.rms_db(audio[: int(0.02 * SR)]), dsp.rms_db(audio[SR: SR + int(0.2 * SR)]) - 25.0)

    def test_track_preview_and_errors(self):
        buf = mixer.render_track_audio(self.project, self.cfg, "A3")
        self.assertEqual(len(buf), SR * 4)
        self.assertTrue(np.any(buf))
        self.assertTrue(np.any(mixer.render_track_audio(self.project, self.cfg, "A4")))
        with self.assertRaises(mixer.RenderError):
            mixer.render_track_audio(self.project, self.cfg, "A9")

    def test_limiter_off_and_custom_ceiling(self):
        self.project.design.master = MasteringSettings(target_lufs=-30.0, true_peak_db=-1.0, limiter=False, sample_rate=SR, bit_depth=24)
        result = mixer.render_project(self.project, self.cfg)
        self.assertAlmostEqual(result.loudness["integrated_lufs"], -30.0, delta=0.3)
        self.assertEqual(result.limiter_iterations, 0)
        self.project.design.master = MasteringSettings(target_lufs=-12.0, true_peak_db=-3.0, limiter=True, sample_rate=SR, bit_depth=24)
        result = mixer.render_project(self.project, self.cfg)
        self.assertLessEqual(result.loudness["true_peak_db"], -3.0 + 0.05)


    def test_processed_dialogue_cache_invalidates_when_video_content_changes(self):
        """Regression: replacing the video file (same path & duration) must not reuse a stale voice cache."""
        import copy

        voice_path = self.tmpdir / "voice_cache_video.wav"
        tone = helpers.tone(180, 4.0, 0.3)
        io.write_wav(voice_path, np.stack([tone, tone], axis=1), SR, 24)
        project = copy.deepcopy(self.project)
        project.video = VideoInfo(path=str(voice_path), duration=4.0, has_audio=True, fps=24, width=320, height=180)
        tracks = default_tracks()
        tracks[0].muted = True
        project.design = SoundDesign(
            tracks=tracks, voice=VoiceSettings(enabled=True, normalize_lufs=-16.0),
            master=MasteringSettings(target_lufs=-14.0, true_peak_db=-1.0, sample_rate=SR, bit_depth=24),
        )
        project.design.clips = [AudioClip(
            track="A2", source_kind=SOURCE_KIND_VIDEO_AUDIO_PROCESSED, source_path=str(voice_path),
            name="Enhanced dialogue", start=0.0, duration=4.0, role="dialogue_processed",
        )]
        first = mixer.render_project(project, self.cfg)
        self.assertGreater(dsp.rms_db(first.stems["A2"]), -60.0)
        # Overwrite the "video" with silence at the same path and duration
        io.write_wav(voice_path, np.zeros((SR * 4, 2), dtype=np.float32), SR, 24)
        second = mixer.render_project(project, self.cfg)
        self.assertFalse((second.processed_dialogue_report or {}).get("cached", False))
        second_stem = second.stems.get("A2")
        self.assertTrue(second_stem is None or dsp.rms_db(second_stem) < -80.0)  # silent input -> silent/absent stem

if __name__ == "__main__":
    unittest.main()
