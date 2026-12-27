"""Tests for quality control checks, reports and the Premiere-ready export package."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

import numpy as np

import helpers
from app.audio import io, mixer
from app.core.models import STATUS_APPROVED, AudioClip
from app.engines import sound_designer
from app.engines.quality_control import QCReport, run_quality_control
from app.exporters import premiere
from app.exporters import report as report_mod
from app.exporters import video_export


class ExportQCTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmpdir = Path(cls.tmp.name)
        cls.project, cls.cfg, cls.lib, cls.files = helpers.make_analysed_project(cls.tmpdir)
        cls.project.design = sound_designer.generate_sound_design(cls.project, cls.lib, preset_id="youtube_education", mode="auto")
        cls.render = mixer.render_project(cls.project, cls.cfg)
        cls.qc = run_quality_control(cls.project, cls.render, cls.cfg)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    # ------------------------------------------------------------------ QC
    def test_qc_clean_render_passes(self):
        self.assertEqual(self.qc.status, "PASS", [i.to_dict() for i in self.qc.issues])
        self.assertEqual(self.qc.errors, [])
        stats = self.qc.stats
        self.assertAlmostEqual(stats["integrated_lufs"], -14.0, delta=0.4)
        self.assertEqual(stats["clips_approved"], len(self.project.design.clips))
        self.assertEqual(stats["dialogue_masking_frames"], 0)
        self.assertIsInstance(self.qc.to_dict(), dict)

    def test_qc_flags_structural_problems(self):
        project = copy.deepcopy(self.project)
        bad = AudioClip(track="A4", asset_id="zz", source_path=str(self.tmpdir / "missing.wav"), name="missing", start=0.5, duration=1.0, fade_in=0.8, fade_out=0.8, status=STATUS_APPROVED)
        late = AudioClip(track="A4", asset_id="late", source_path=str(self.files["whoosh_fast"]), name="late", start=project.video.duration + 5.0, duration=1.0, status=STATUS_APPROVED)
        project.design.clips += [bad, late]
        qc = run_quality_control(project, None, self.cfg)
        codes = {(i.severity, i.code) for i in qc.issues}
        self.assertIn(("error", "missing_asset"), codes)
        self.assertIn(("error", "invalid_timestamp"), codes)
        self.assertIn(("warning", "invalid_fade"), codes)
        self.assertEqual(qc.status, "FAIL")
        self.assertTrue(qc.errors)

    def test_qc_flags_overlap_and_abrupt_transitions(self):
        project = copy.deepcopy(self.project)
        a = AudioClip(track="A4", asset_id="a", source_path=str(self.files["whoosh_fast"]), name="a", start=1.0, duration=1.0, fade_in=0.0, fade_out=0.0, status=STATUS_APPROVED)
        b = AudioClip(track="A4", asset_id="b", source_path=str(self.files["impact_deep"]), name="b", start=1.5, duration=1.0, fade_in=0.0, fade_out=0.0, status=STATUS_APPROVED)
        c = AudioClip(track="A3", asset_id="c", source_path=str(self.files["cinematic_epic_90bpm"]), name="c", start=0.5, duration=2.0, fade_in=0.0, fade_out=0.0, role="music", status=STATUS_APPROVED)
        project.design.clips += [a, b, c]
        codes = {i.code for i in run_quality_control(project, None, self.cfg).issues}
        self.assertIn("overlap_no_crossfade", codes)
        self.assertIn("abrupt_transition", codes)

    def test_qc_short_loop_detection(self):
        project = copy.deepcopy(self.project)
        short_loop = AudioClip(track="A5", asset_id="x", source_path=str(self.files["whoosh_fast"]), name="short loop", start=0.0, duration=3.0, loop=True, role="ambient", status=STATUS_APPROVED)
        project.design.clips = [c for c in project.design.clips if c.track != "A5"] + [short_loop]
        issues = run_quality_control(project, None, self.cfg).issues
        codes = {i.code for i in issues}
        self.assertIn("unnatural_loop", codes)
        # a very short clip flagged as loop produces the short_loop info as well
        short_loop.duration = 0.4
        codes2 = {i.code for i in run_quality_control(project, None, self.cfg).issues}
        self.assertIn("short_loop", codes2)

    def test_qc_render_derived_checks_with_fake_render(self):
        project = copy.deepcopy(self.project)
        sr = 48000
        n = int(project.video.duration * sr)
        fake = SimpleNamespace(
            sample_rate=sr,
            duration=project.video.duration + 1.0,
            loudness={"integrated_lufs": -9.0, "true_peak_db": 0.2, "sample_peak_db": 0.0},
            active_stems={
                "A1": np.full((n, 2), 0.05, dtype=np.float32),
                "A3": np.full((n, 2), 0.2, dtype=np.float32),
            },
            track_roles={"A1": "dialogue", "A3": "music"},
        )
        qc = run_quality_control(project, fake, self.cfg)
        codes = {i.code for i in qc.issues}
        for expected in ("clipping", "excessive_peak", "loudness_off_target", "av_sync", "dialogue_masking"):
            self.assertIn(expected, codes)
        self.assertEqual(qc.status, "FAIL")
        # silent mix + pending recommendations (Director mode leftovers)
        silent = SimpleNamespace(sample_rate=sr, duration=project.video.duration, loudness={"integrated_lufs": None, "true_peak_db": None, "sample_peak_db": None}, active_stems={}, track_roles={})
        for clip in project.design.clips:
            if clip.role not in ("dialogue", "dialogue_processed"):
                clip.status = "proposed"
                break
        codes2 = {i.code for i in run_quality_control(project, silent, self.cfg).issues}
        self.assertIn("silent_mix", codes2)
        self.assertIn("pending_recommendations", codes2)

    def test_no_design_project(self):
        from app.core.models import Project
        project = Project(name="empty")
        qc = run_quality_control(project, None, self.cfg)
        self.assertIn("no_design", {i.code for i in qc.issues})
        self.assertIn("missing_media", {i.code for i in qc.issues})

    # -------------------------------------------------------------- export
    def test_export_package_structure_and_xml(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            manifest = premiere.export_package(self.project, self.render, out, premiere.ExportOptions(include_zip=True), self.qc, self.cfg, self.lib)
            package = Path(manifest.package_dir)
            self.assertTrue(package.is_dir())
            self.assertTrue(manifest.zip_path and Path(manifest.zip_path).is_file())
            with zipfile.ZipFile(manifest.zip_path) as archive:
                names = archive.namelist()
            self.assertTrue(any("final_mix.wav" in name for name in names))
            self.assertTrue(any(name.endswith("premiere_timeline.xml") for name in names))

            final = package / "Final_Mix" / "Unit Test_final_mix.wav"
            self.assertTrue(final.is_file())
            info = io.wav_info(final)
            self.assertEqual((info["channels"], info["sample_rate"], info["sample_width"]), (2, 48000, 3))
            mix_data, sr, _ = io.read_wav(final)
            self.assertAlmostEqual(len(mix_data) / float(sr), self.project.video.duration, delta=0.05)

            stems = sorted(p.name for p in (package / "Stems").glob("*.wav"))
            for expected in ("A1_dialogue_raw.wav", "A2_voice_processed.wav", "A3_music.wav", "A4_sfx.wav", "A5_ambient.wav", "Dialogue_active_mix.wav"):
                self.assertIn(expected, stems)

            xml_path = next((package / "Timeline").glob("*.xml"))
            root = ET.parse(xml_path).getroot()
            self.assertEqual(root.tag, "xmeml")
            seq = root.find("sequence")
            self.assertEqual(len(seq.findall("media/video/track")), 1)
            audio_tracks = seq.findall("media/audio/track")
            self.assertEqual(len(audio_tracks), len([s for s in stems if s.startswith("A")]))
            duration_frames = seq.find("duration").text
            for track in audio_tracks:
                pathurl = track.find("clipitem/file/pathurl").text
                local = unquote(pathurl.replace("file://localhost", ""))
                self.assertTrue(Path(local).is_file(), local)
                self.assertEqual(track.find("clipitem/start").text, "0")
                self.assertEqual(track.find("clipitem/end").text, duration_frames)
                self.assertEqual(track.find("clipitem/in").text, "0")
            self.assertIn("video", seq.find("media/video/track/clipitem/file/pathurl").text)

            for rel in (
                "README_EXPORT.md", "export_manifest.json", "Reports/sound_design_report.md", "Reports/qc_report.md",
                "Reports/clips.csv", "Reports/loudness_report.json", "Reports/assets_licensing.json",
                "Reports/sound_design_report.json", "Automation/A3_volume_automation.csv", "Automation/ducking_settings.json",
            ):
                self.assertTrue((package / rel).is_file(), rel)
            report_md = (package / "Reports" / "sound_design_report.md").read_text(encoding="utf-8")
            for snippet in ("Báo cáo thiết kế âm thanh", "Phân tích video", "Kế hoạch thiết kế âm thanh", "Tổng hợp loudness", "Kiểm tra chất lượng (QC)", "Âm thanh & bản quyền", "Nhạc cho cảnh"):
                self.assertIn(snippet, report_md)
            manifest_data = json.loads((package / "export_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest_data["qc"]["status"], self.qc.status)
            self.assertGreater(manifest_data["counts"]["assets_copied"], 0)
            self.assertEqual(len(list((package / "Assets").iterdir())), manifest_data["counts"]["assets_copied"])
            summary = manifest.summary()
            self.assertIn("package_dir", summary)
            # original assets are copied, not moved
            self.assertTrue(all(Path(f).is_file() for f in self.files.values()))

            # a second export must never overwrite the first package
            manifest2 = premiere.export_package(
                self.project, self.render, out,
                premiere.ExportOptions(include_stems=False, include_assets=False, include_premiere_xml=False, include_reports=False),
                None, self.cfg, self.lib,
            )
            self.assertNotEqual(manifest2.package_dir, manifest.package_dir)
            self.assertTrue(Path(manifest2.package_dir).name.endswith("_2"))

    def test_video_export_helpers(self):
        self.assertEqual(video_export.normalize_resolution("1080p"), "1080p")
        self.assertEqual(video_export.normalize_resolution("2160"), "2160p")
        self.assertEqual(video_export.normalize_resolution("480"), "480p")
        self.assertEqual(video_export.normalize_resolution("bogus"), video_export.DEFAULT_RESOLUTION)
        self.assertEqual(list(video_export.VIDEO_RESOLUTIONS), ["480p", "720p", "1080p", "1440p", "2160p"])
        self.assertEqual(video_export.clamp_bitrate(2), 10.0)
        self.assertEqual(video_export.clamp_bitrate(500), 80.0)
        self.assertEqual(video_export.clamp_bitrate("abc"), video_export.DEFAULT_BITRATE_MBPS)
        self.assertAlmostEqual(video_export.estimate_size_mb(60, 20), 60 * 20.32 / 8, places=3)
        self.assertEqual(video_export.video_export_filename("My Film", "720p", 25), "My Film_720p_25Mbps.mp4")
        self.assertEqual(video_export.video_export_filename("My Film", "2160", 80), "My Film_2160p_80Mbps.mp4")
        with self.assertRaises(video_export.VideoExportError):
            video_export.export_final_video(self.tmpdir / "nope.mp4", self.tmpdir / "nope.wav", self.tmpdir / "out.mp4")

    def test_export_package_with_final_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            options = premiere.ExportOptions(
                include_stems=False, include_assets=False, include_premiere_xml=False,
                include_reports=True, include_zip=False, run_qc=False,
                export_video=True, video_resolution="480p", video_bitrate_mbps=10,
            )
            manifest = premiere.export_package(self.project, self.render, out, options, None, self.cfg, self.lib)
            package = Path(manifest.package_dir)
            videos = sorted((package / "Final_Video").glob("*.mp4"))
            self.assertEqual(len(videos), 1, [v.name for v in videos])
            self.assertIn("480p", videos[0].name)
            self.assertIn("10Mbps", videos[0].name)
            info = io.probe_media(videos[0], self.cfg.ffprobe)
            vstream = next(s for s in info["streams"] if s["codec_type"] == "video")
            astream = next(s for s in info["streams"] if s["codec_type"] == "audio")
            self.assertEqual(int(vstream["height"]), 480)
            self.assertEqual(int(vstream["width"]) % 2, 0)
            self.assertEqual(vstream["codec_name"], "h264")
            self.assertEqual(vstream["pix_fmt"], "yuv420p")
            self.assertEqual(astream["codec_name"], "aac")
            self.assertEqual(int(astream["sample_rate"]), 48000)
            self.assertEqual(int(astream["channels"]), 2)
            self.assertAlmostEqual(float(info["format"]["duration"]), self.project.video.duration, delta=0.4)
            self.assertEqual(manifest.counts["final_video"]["resolution"], "480p")
            self.assertEqual(manifest.counts["final_video"]["bitrate_mbps"], 10.0)
            self.assertEqual(manifest.counts["final_video"]["height"], 480)
            self.assertGreater(manifest.counts["final_video"]["size_bytes"], 0)
            self.assertTrue(any(f["role"] == "final_video" and f["path"].startswith("Final_Video/") for f in manifest.files))
            manifest_data = json.loads((package / "export_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest_data["counts"]["final_video"]["resolution"], "480p")
            readme = (package / "README_EXPORT.md").read_text(encoding="utf-8")
            self.assertIn("Final_Video/", readme)
            self.assertIn("480p", readme)

    def test_export_package_without_video_has_empty_final_video_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            options = premiere.ExportOptions(
                include_stems=False, include_assets=False, include_premiere_xml=False,
                include_reports=False, include_zip=False, run_qc=False,
            )
            manifest = premiere.export_package(self.project, self.render, out, options, None, self.cfg, self.lib)
            package = Path(manifest.package_dir)
            self.assertEqual(list((package / "Final_Video").glob("*")), [])
            self.assertNotIn("final_video", manifest.counts)
            readme = (package / "README_EXPORT.md").read_text(encoding="utf-8")
            self.assertNotIn("Final_Video/", readme)

    def test_xml_builder_escapes_and_rates(self):
        project = copy.deepcopy(self.project)
        xml = premiere.build_xmeml(project, [], 'T & <title>')
        root = ET.fromstring(xml)
        self.assertEqual(root.find("sequence/name").text, "T & <title>")
        self.assertEqual(root.find("sequence/media/video/track/clipitem/name").text, Path(project.video.path).name)
        rate = root.find("sequence/rate")
        self.assertEqual(rate.find("timebase").text, "12")
        self.assertEqual(rate.find("ntsc").text, "FALSE")
        self.assertEqual(premiere._rate_xml_parts(29.97), (30, True))
        self.assertEqual(premiere._rate_xml_parts(23.976), (24, True))
        self.assertEqual(premiere._rate_xml_parts(25.0), (25, False))

    def test_report_helpers(self):
        csv_text = report_mod.build_clips_csv(self.project.design)
        self.assertTrue(csv_text.startswith("track,role,status,start_s"))
        self.assertIn("Enhanced dialogue", csv_text)
        md = report_mod.build_sound_design_report(self.project, None, None)
        self.assertIn("Chưa chạy QC", md)
        qc_md = report_mod.build_qc_report(self.qc)
        self.assertIn("Báo cáo kiểm tra chất lượng (QC)", qc_md)
        self.assertIn(self.qc.status, qc_md)
        data = report_mod.build_report_json(self.project, self.render, self.qc)
        self.assertEqual(data["qc"]["status"], self.qc.status)
        self.assertIsInstance(report_mod.build_clips_csv(None), str)


if __name__ == "__main__":
    unittest.main()
