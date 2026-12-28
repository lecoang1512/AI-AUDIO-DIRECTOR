"""Tests for the audio engine: DSP primitives, loudness, I/O, pitch and voice enhancement."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

import helpers
from app.audio import dsp, io, loudness, pitch, voice_enhancer
from app.core.models import VoiceSettings

SR = 48000


def sine(freq: float, dur: float, amp: float = 0.5, sr: int = SR) -> np.ndarray:
    t = np.arange(int(round(dur * sr))) / sr
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


class DSPTests(unittest.TestCase):
    def test_filters_attenuate_and_pass(self):
        low = sine(30, 1.0, 0.5)
        mid = sine(1000, 1.0, 0.5)
        hp = dsp.hp_response(100, 2, SR)
        self.assertLess(dsp.rms_db(dsp.freq_filter(low, SR, hp)), dsp.rms_db(low) - 15.0)
        self.assertAlmostEqual(dsp.rms_db(dsp.freq_filter(mid, SR, hp)), dsp.rms_db(mid), delta=0.2)
        notch = dsp.notch_response(60, 25, SR)
        n60 = sine(60, 1.0, 0.5)
        self.assertLess(dsp.rms_db(dsp.freq_filter(n60, SR, notch)), dsp.rms_db(n60) - 8.0)
        self.assertAlmostEqual(dsp.rms_db(dsp.freq_filter(mid, SR, notch)), dsp.rms_db(mid), delta=0.2)
        boost = dsp.peak_response(3000, 6.0, 1.0, SR)
        hi = sine(3000, 1.0, 0.2)
        gained = dsp.rms_db(dsp.freq_filter(hi, SR, boost)) - dsp.rms_db(hi)
        self.assertGreater(gained, 4.0)
        self.assertLess(gained, 8.0)

    def test_stft_istft_roundtrip(self):
        sig = np.random.default_rng(0).standard_normal(SR).astype(np.float32) * 0.1
        for n_fft, hop in ((1024, 512), (1024, 256)):
            reconstructed = dsp.istft(dsp.stft(sig, n_fft, hop), n_fft, hop, length=len(sig))
            err = float(np.max(np.abs(reconstructed[: len(sig)] - sig)))
            self.assertLess(err, 1e-3, msg=f"n_fft={n_fft} hop={hop}")

    def test_limiter_ceiling_and_smoothness(self):
        loud = (sine(440, 1.0, 0.2) * 30.0).astype(np.float32)  # peak ~ +15 dBFS
        limited = dsp.limiter(loud, SR, ceiling_db=-1.0)
        self.assertLessEqual(dsp.sample_peak_db(limited), -1.0 + 1e-3)
        self.assertGreater(dsp.sample_peak_db(limited), -1.5)
        # small signal is untouched
        small = sine(440, 0.5, 0.1)
        np.testing.assert_allclose(dsp.limiter(small, SR, -1.0), small, atol=1e-6)

    def test_fades_and_automation(self):
        x = np.ones((SR, 2), dtype=np.float32) * 0.5
        faded = dsp.apply_fades(x, SR, 0.1, 0.2, "linear")
        self.assertAlmostEqual(float(faded[0, 0]), 0.0, places=5)
        self.assertAlmostEqual(float(faded[-1, 0]), 0.0, places=5)
        self.assertAlmostEqual(float(faded[SR // 2, 0]), 0.5, places=5)
        ep = dsp.fade_curve(101, "equal_power", True)
        self.assertAlmostEqual(float(ep[0]), 0.0, places=5)
        self.assertAlmostEqual(float(ep[-1]), 1.0, places=5)
        self.assertAlmostEqual(float(ep[50]), float(np.sin(np.pi / 4)), places=4)
        auto = dsp.apply_gain_automation(x, SR, [(0.0, 0.0), (1.0, -6.0)], 0.0)
        # at t = 0.25 s the automation interpolates to -1.5 dB
        self.assertAlmostEqual(dsp.rms_db(auto[SR // 4 : SR // 4 + 100]), dsp.rms_db(x[:100]) - 1.5, delta=0.05)
        self.assertAlmostEqual(dsp.rms_db(auto[-1000:]), dsp.rms_db(x[:1000]) - 5.8, delta=0.4)
        boosted = dsp.apply_gain_automation(x, SR, [], 3.0)
        self.assertAlmostEqual(dsp.rms_db(boosted[:100]), dsp.rms_db(x[:100]) + 3.0, delta=0.01)

    def test_loop_fill(self):
        rng = np.random.default_rng(1)
        src = (rng.standard_normal((SR // 2, 2)) * 0.1).astype(np.float32)
        looped = dsp.loop_fill(src, SR * 3, int(0.25 * SR))
        self.assertEqual(len(looped), SR * 3)
        window = SR // 20
        levels = [dsp.rms_db(looped[i : i + window]) for i in range(0, len(looped) - window, window)]
        self.assertLess(max(levels) - min(levels), 2.0)
        short = dsp.loop_fill(src, 1000, 0)
        self.assertEqual(len(short), 1000)
        np.testing.assert_allclose(short, src[:1000], atol=1e-6)

    def test_moving_average_and_sliding_min(self):
        x = np.array([5.0, 1.0, 4.0, 2.0, 3.0, 0.5, 6.0])
        avg = dsp.moving_average(x, 3, mode="center")
        self.assertAlmostEqual(avg[3], (4.0 + 2.0 + 3.0) / 3)
        smin = dsp.sliding_min_forward(x, 3)
        for i in range(len(x)):
            self.assertAlmostEqual(smin[i], float(np.min(x[i : i + 3])))
        self.assertTrue(np.all(smin <= x + 1e-12))

    def test_envelope_peaks(self):
        x = sine(100, 1.0, 0.5)[:, None]
        peaks = dsp.envelope_peaks(x, 200)
        self.assertEqual(len(peaks), 200)
        self.assertAlmostEqual(float(peaks.max()), 1.0, places=5)
        self.assertTrue(np.all(peaks >= 0.0))

    def test_duck_gain_curve(self):
        dur = 3.0
        dialogue = np.zeros((int(dur * SR), 2), dtype=np.float32)
        dialogue[int(1.0 * SR) : int(1.6 * SR)] = 0.3
        curve = dsp.duck_gain_curve(dialogue, SR, len(dialogue), -12.0)
        self.assertEqual(len(curve), len(dialogue))
        self.assertAlmostEqual(float(curve[int(0.2 * SR)]), 1.0, places=3)
        ducked = float(curve[int(1.3 * SR)])
        self.assertAlmostEqual(20 * np.log10(ducked), -12.0, delta=1.0)
        # recovers after dialogue ends
        self.assertGreater(float(curve[int(2.9 * SR)]), 0.9)
        self.assertTrue(np.all(dsp.duck_gain_curve(None, SR, 1000, -12.0) == 1.0))

    def test_binary_closing_fills_gaps(self):
        mask = np.array([False, True, True, False, True, True, False, False])
        closed = dsp.binary_closing(mask, 1)
        self.assertTrue(closed[3])
        self.assertFalse(closed[0])
        self.assertFalse(closed[7])


class LoudnessTests(unittest.TestCase):
    def test_k_weighting_coefficients_48k(self):
        b1, a1, b2, a2 = loudness.k_weighting_coeffs(48000)
        np.testing.assert_allclose(b1, [1.53512485958697, -2.69169618940638, 1.19839281085285], atol=1e-6)
        np.testing.assert_allclose(a1, [1.0, -1.69065929318241, 0.73248077421585], atol=1e-6)
        np.testing.assert_allclose(b2, [0.99502993, -1.99005985, 0.99502993], atol=1e-6)
        np.testing.assert_allclose(a2, [1.0, -1.99004745483398, 0.99007225036621], atol=1e-6)

    def test_ebu_calibration_tone(self):
        # EBU Tech 3341 test signal: stereo 1 kHz sine, -23 dBFS peak -> -23.0 LUFS
        x = sine(1000, 10.0, 10 ** (-23 / 20))
        stereo = np.stack([x, x], axis=1)
        self.assertAlmostEqual(loudness.integrated_lufs(stereo, SR), -23.0, delta=0.15)
        mono = loudness.integrated_lufs(x[:, None], SR)
        self.assertAlmostEqual(mono, -26.0, delta=0.15)  # 3 LU lower than stereo

    def test_silence_is_minus_infinity(self):
        self.assertEqual(loudness.integrated_lufs(np.zeros((SR, 2), dtype=np.float32), SR), float("-inf"))
        self.assertEqual(loudness.integrated_lufs(np.zeros((0, 2), dtype=np.float32), SR), float("-inf"))
        self.assertEqual(loudness.measure(np.zeros((SR, 2), dtype=np.float32), SR)["integrated_lufs"], None)

    def test_measure_matches_individual_functions(self):
        rng = np.random.default_rng(7)
        t = np.arange(SR * 6) / SR
        left = 0.25 * np.sin(2 * np.pi * 220 * t) + 0.05 * rng.standard_normal(len(t))
        right = 0.2 * np.sin(2 * np.pi * 330 * t) + 0.05 * rng.standard_normal(len(t))
        stereo = np.stack([left, right], axis=1).astype(np.float32)
        report = loudness.measure(stereo, SR)
        # measure() shares the K-weighting / prefix-energy across the three readings:
        # it must still agree with the standalone functions.
        self.assertAlmostEqual(report["integrated_lufs"], loudness.integrated_lufs(stereo, SR), places=2)
        self.assertAlmostEqual(report["short_term_max_lufs"], loudness.short_term_max_lufs(stereo, SR), places=2)
        self.assertAlmostEqual(report["loudness_range_lu"], loudness.loudness_range(stereo, SR), places=2)
        # very short signals (< one 400 ms block) still produce a loudness value
        tiny = stereo[: SR // 20]
        tiny_report = loudness.measure(tiny, SR)
        self.assertIsNotNone(tiny_report["integrated_lufs"])
        self.assertAlmostEqual(tiny_report["integrated_lufs"], loudness.integrated_lufs(tiny, SR), places=2)

    def test_true_peak_intersample(self):
        t = np.arange(SR) / SR
        # 12 kHz sine at 45° phase: samples miss the peaks (sample peak -9 dBFS, true peak -6 dBTP)
        raw = (0.5 * np.cos(2 * np.pi * 12000 * t + np.pi / 4)).astype(np.float32)
        faded = dsp.apply_fades(raw, SR, 0.01, 0.01)
        self.assertAlmostEqual(float(dsp.sample_peak_db(faded)), -9.03, delta=0.05)
        self.assertAlmostEqual(loudness.true_peak_db(faded[:, None], SR), -6.02, delta=0.1)

    def test_compare_with_ffmpeg_ebur128(self):
        if not io.ffmpeg_available("ffmpeg"):
            self.skipTest("FFmpeg not available")
        rng = np.random.default_rng(3)
        t = np.arange(SR * 6) / SR
        signal = (
            0.2 * np.sin(2 * np.pi * 220 * t) + 0.1 * np.sin(2 * np.pi * 660 * t)
            + 0.05 * rng.standard_normal(len(t))
        ).astype(np.float32)
        signal *= np.where((t % 2.0) < 1.0, 1.0, 0.3).astype(np.float32)  # dynamic sections
        stereo = np.stack([signal, signal * 0.8], axis=1)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.wav"
            io.write_wav(path, stereo, SR, 24)
            proc = subprocess.run(
                ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            )
        ff = loudness.parse_ffmpeg_ebur128(proc.stderr)
        self.assertIn("integrated_lufs", ff)
        ours = loudness.measure(stereo, SR)
        self.assertAlmostEqual(ours["integrated_lufs"], ff["integrated_lufs"], delta=0.3)
        self.assertAlmostEqual(ours["loudness_range_lu"], ff["loudness_range_lu"], delta=0.6)
        self.assertAlmostEqual(ours["true_peak_db"], ff["true_peak_db"], delta=0.4)

    def test_measure_keys(self):
        stereo = np.stack([sine(440, 2.0, 0.3)] * 2, axis=1)
        report = loudness.measure(stereo, SR)
        for key in ("integrated_lufs", "short_term_max_lufs", "loudness_range_lu", "true_peak_db", "sample_peak_db", "crest_factor_db", "duration", "channels"):
            self.assertIn(key, report)
        self.assertEqual(report["channels"], 2)
        self.assertGreater(report["integrated_lufs"], -20.0)


class IOAndPitchTests(unittest.TestCase):
    def test_wav_roundtrip_all_bit_depths(self):
        x = np.stack([sine(440, 0.5, 0.8), sine(880, 0.5, 0.4)], axis=1)
        with tempfile.TemporaryDirectory() as tmp:
            for bits, tol in ((16, 1e-3), (24, 1e-5), (32, 1e-5)):
                path = Path(tmp) / f"t{bits}.wav"
                io.write_wav(path, x, SR, bits)
                data, sr, ch = io.read_wav(path)
                self.assertEqual((sr, ch), (SR, 2))
                self.assertEqual(len(data), len(x))
                self.assertLess(float(np.max(np.abs(data - x))), tol, msg=f"bit depth {bits}")
                info = io.wav_info(path)
                self.assertEqual(info["sample_width"], bits // 8)

    def test_decode_and_probe(self):
        if not io.ffmpeg_available("ffmpeg"):
            self.skipTest("FFmpeg not available")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tone.wav"
            x = np.stack([sine(440, 1.0, 0.5)] * 2, axis=1)
            io.write_wav(path, x, SR, 24)
            decoded = io.decode_audio(path, sr=SR, channels=2)
            self.assertEqual(decoded.shape, (SR, 2))
            self.assertAlmostEqual(float(np.max(np.abs(decoded))), 0.5, delta=0.01)
            mono = io.decode_audio(path, sr=16000, channels=1)
            self.assertEqual(mono.shape, (16000, 1))
            meta = io.probe_audio(path)
            self.assertAlmostEqual(meta["duration"], 1.0, delta=0.02)
            self.assertEqual(meta["sample_rate"], SR)
            self.assertEqual(meta["channels"], 2)
            with self.assertRaises(io.AudioIOError):
                io.decode_audio(Path(tmp) / "missing.wav")
            bad = Path(tmp) / "bad.wav"
            bad.write_text("not audio")
            with self.assertRaises(io.AudioIOError):
                io.probe_audio(bad)

    def test_pitch_shift_accuracy(self):
        for semitones in (12, -12, 7):
            y = pitch.pitch_shift(sine(440, 1.0, 0.4), SR, semitones)
            self.assertEqual(len(y), SR)
            spectrum = np.abs(np.fft.rfft(y * np.hanning(len(y))))
            freqs = np.fft.rfftfreq(len(y), 1 / SR)
            peak = float(freqs[int(np.argmax(spectrum))])
            expected = 440.0 * 2 ** (semitones / 12)
            self.assertAlmostEqual(peak, expected, delta=expected * 0.01)
        unchanged = sine(440, 0.2)
        np.testing.assert_allclose(pitch.pitch_shift(unchanged, SR, 0.0), unchanged)


class VoiceEnhancerTests(unittest.TestCase):
    @staticmethod
    def _noisy_voice() -> np.ndarray:
        rng = np.random.default_rng(0)
        n = SR * 6
        t = np.arange(n) / SR
        saw = np.zeros(n)
        for k in range(1, 25):
            saw += (1.0 / k) * np.sin(2 * np.pi * 160 * k * t)
        saw = saw / np.max(np.abs(saw))
        envelope = np.zeros(n)
        for start in (0.3, 1.6, 2.9, 4.2):
            a = int(start * SR)
            b = a + int(0.9 * SR)
            envelope[a:b] = np.maximum(envelope[a:b], np.hanning(b - a) ** 0.5)
        voice = 0.35 * saw * envelope
        hum = 0.03 * np.sin(2 * np.pi * 50 * t)
        noise = 0.02 * rng.standard_normal(n)
        x = (voice + hum + noise).astype(np.float32)
        return np.stack([x, x * 0.95], axis=1)

    def test_chain_reduces_noise_hum_and_normalises(self):
        x = self._noisy_voice()
        settings = VoiceSettings(enabled=True, profile="podcast", denoise_strength=0.7, normalize_lufs=-16.0)
        out, report = voice_enhancer.process_dialogue(x, SR, settings)
        self.assertEqual(out.shape, x.shape)
        self.assertTrue(np.all(np.isfinite(out)))
        self.assertEqual(report["hum_detected_hz"], 50)
        self.assertEqual(report["clipping_events"], 0)
        self.assertAlmostEqual(report["loudness_after_lufs"], -16.0, delta=0.5)
        gap = slice(0, int(0.2 * SR))
        self.assertGreater(dsp.rms_db(x[gap]) - dsp.rms_db(out[gap]), 5.0)  # noise floor down > 5 dB
        # 50 Hz hum energy heavily reduced
        def hum_mag(sig):
            spec = np.abs(np.fft.rfft(dsp.to_mono(sig)[: SR * 4] * np.hanning(SR * 4)))
            idx = int(np.argmin(np.abs(np.fft.rfftfreq(SR * 4, 1 / SR) - 50)))
            return float(spec[idx])
        self.assertLess(hum_mag(out), hum_mag(x) * 0.1)
        # voice band preserved (not gated away)
        voice_region = slice(int(1.6 * SR), int(2.5 * SR))
        self.assertGreater(dsp.rms_db(out[voice_region]), dsp.rms_db(x[voice_region]) - 8.0)
        self.assertLessEqual(dsp.sample_peak_db(out), -0.4)

    def test_disabled_returns_input_and_clipping_detection(self):
        x = self._noisy_voice()
        x[1000:1100] = 1.0  # clipped run
        out, report = voice_enhancer.process_dialogue(x, SR, VoiceSettings(enabled=False))
        np.testing.assert_allclose(out, x)
        self.assertEqual(report["clipping_events"], 1)
        self.assertFalse(report["enabled"])

    def test_long_input_is_segmented(self):
        x = self._noisy_voice()
        longer = np.concatenate([x, x], axis=0)
        settings = VoiceSettings(enabled=True, denoise_strength=0.5)
        old = voice_enhancer.SEGMENT_SECONDS
        try:
            voice_enhancer.SEGMENT_SECONDS = 2.0  # force the chunked codepath
            out, report = voice_enhancer.process_dialogue(longer, SR, settings)
        finally:
            voice_enhancer.SEGMENT_SECONDS = old
        self.assertEqual(out.shape, longer.shape)
        self.assertTrue(np.all(np.isfinite(out)))
        # chunk boundaries must not contain clicks (no huge sample-to-sample jumps)
        diffs = np.abs(np.diff(out[:, 0]))
        self.assertLess(float(np.max(diffs)), 0.5)


if __name__ == "__main__":
    unittest.main()
