"""Tests for the procedural SFX synthesiser (app/audio/sfx_synth.py)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import numpy as np

import helpers  # noqa: F401  (sets sys.path)
from app.audio import io, sfx_synth


class SfxSynthTests(unittest.TestCase):
    def test_choose_recipe_by_context(self):
        cases = [
            ("transitions", ["whoosh", "transition"], "whoosh"),
            ("transitions", ["riser", "rise", "build"], "riser"),
            ("transitions", ["swipe", "swoosh"], "swipe"),
            ("impacts", ["impact", "boom", "cinematic"], "boom"),
            ("impacts", ["impact", "hit"], "hit"),
            ("impacts", ["impact"], "impact"),
            ("ui", ["pop", "comedy", "boing"], "boing"),
            ("ui", ["notification", "bell"], "chime"),
            ("ui", ["click", "button"], "click"),
            ("ui", ["glitch", "digital"], "glitch"),
            ("ui", ["pop"], "pop"),
            ("real_world", ["footsteps"], "thud"),
            ("emotional", ["suspense", "tension"], "suspense"),
            ("emotional", ["surprise", "accent"], "swell"),
            ("unknown-category", [], "whoosh"),
        ]
        for category, keywords, expected in cases:
            self.assertEqual(sfx_synth.choose_recipe(category, keywords), expected, (category, keywords))
        # every recipe label exists and every recipe has a duration range
        for recipe in sfx_synth.RECIPE_DURATIONS:
            self.assertTrue(sfx_synth.RECIPE_LABELS.get(recipe), recipe)

    def test_seed_for_is_stable(self):
        a = sfx_synth.seed_for(["whoosh", "transitions", "12.50", 0])
        b = sfx_synth.seed_for(["whoosh", "transitions", "12.50", 0])
        c = sfx_synth.seed_for(["whoosh", "transitions", "12.60", 0])
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertGreaterEqual(a, 0)
        self.assertLessEqual(a, 0xFFFFFFFF)

    def test_every_recipe_renders_clean_stereo(self):
        sr = sfx_synth.SR_DEFAULT
        for recipe, (lo, hi) in sfx_synth.RECIPE_DURATIONS.items():
            with self.subTest(recipe=recipe):
                audio = sfx_synth.render_sfx(recipe, seed=1001, intensity=0.6)
                self.assertEqual(audio.ndim, 2)
                self.assertEqual(audio.shape[1], 2)
                self.assertEqual(audio.dtype, np.float32)
                duration = len(audio) / float(sr)
                self.assertGreaterEqual(duration, min(lo, 0.05) - 1e-6, recipe)
                self.assertLessEqual(duration, hi + 1e-6, recipe)
                self.assertTrue(np.isfinite(audio).all(), recipe)
                self.assertFalse(np.isnan(audio).any(), recipe)
                peak = float(np.max(np.abs(audio)))
                self.assertAlmostEqual(peak, 10 ** (-3.0 / 20.0), delta=0.01, msg=recipe)
                rms = float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))
                self.assertGreater(rms, 10 ** (-40.0 / 20.0), f"{recipe} is silent")
                # no DC offset and silent edges (no clicks)
                self.assertLess(float(np.max(np.abs(audio.mean(axis=0)))), 0.01, recipe)
                self.assertLess(float(np.max(np.abs(audio[0]))), 0.05, recipe)
                self.assertLess(float(np.max(np.abs(audio[-1]))), 0.05, recipe)

    def test_recipe_character_matches_its_family(self):
        def centroid(audio):
            mono = audio.mean(axis=1).astype(np.float64)
            spec = np.abs(np.fft.rfft(mono))
            freqs = np.fft.rfftfreq(len(mono), 1.0 / sfx_synth.SR_DEFAULT)
            return float((spec * freqs).sum() / max(spec.sum(), 1e-9))

        low_impact = sfx_synth.render_sfx("boom", seed=3)
        high_click = sfx_synth.render_sfx("click", seed=3)
        self.assertLess(centroid(low_impact), 1500.0)
        self.assertGreater(centroid(high_click), 1500.0)
        short_pop = sfx_synth.render_sfx("pop", seed=3)
        long_boom = sfx_synth.render_sfx("boom", seed=3)
        self.assertLess(len(short_pop), len(long_boom))

    def test_deterministic_and_varied(self):
        a = sfx_synth.render_sfx("whoosh", seed=42, intensity=0.5)
        b = sfx_synth.render_sfx("whoosh", seed=42, intensity=0.5)
        c = sfx_synth.render_sfx("whoosh", seed=43, intensity=0.5)
        self.assertTrue(np.array_equal(a, b))
        self.assertFalse(np.array_equal(a, c))

    def test_duration_override_and_unknown_recipe(self):
        audio = sfx_synth.render_sfx("riser", seed=5, duration=0.8)
        self.assertAlmostEqual(len(audio) / 48000.0, 0.8, delta=0.01)
        # unknown names fall back to a valid recipe instead of crashing
        fallback = sfx_synth.render_sfx("does-not-exist", seed=5)
        self.assertEqual(fallback.shape[1], 2)
        self.assertTrue(np.isfinite(fallback).all())

    def test_ensure_sfx_file_writes_and_reuses_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "generated" / "sfx"
            path, duration = sfx_synth.ensure_sfx_file(folder, "impact", 777, intensity=0.7)
            self.assertTrue(path.is_file())
            self.assertEqual(path.name, "sfx_impact_00000309.wav")
            self.assertAlmostEqual(duration, sfx_synth.RECIPE_DURATIONS["impact"][1], delta=0.6)
            info = io.wav_info(path)
            self.assertEqual((info["channels"], info["sample_width"], info["sample_rate"]), (2, 3, 48000))
            self.assertAlmostEqual(info["duration"], duration, places=3)
            mtime = path.stat().st_mtime_ns
            path2, duration2 = sfx_synth.ensure_sfx_file(folder, "impact", 777, intensity=0.7)
            self.assertEqual(path2, path)
            self.assertEqual(duration2, duration)
            self.assertEqual(path2.stat().st_mtime_ns, mtime)  # reused, not regenerated
            # a corrupt/empty cached file is regenerated
            path.write_bytes(b"")
            path3, duration3 = sfx_synth.ensure_sfx_file(folder, "impact", 777, intensity=0.7)
            self.assertEqual(path3, path)
            self.assertGreater(path3.stat().st_size, 1000)
            self.assertGreater(duration3, 0.1)

    def test_synth_dir_resolution(self):
        self.assertEqual(sfx_synth.synth_dir_for("/home/u/.ai_audio_director"), Path("/home/u/.ai_audio_director/generated/sfx"))
        self.assertEqual(sfx_synth.synth_dir_for(None, "/x/home"), Path("/x/home/generated/sfx"))
        self.assertTrue(str(sfx_synth.synth_dir_for()).endswith("generated/sfx"))


if __name__ == "__main__":
    unittest.main()
