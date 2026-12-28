"""Tests for the music director, SFX selector, ambient designer, sound designer orchestration and project manager."""

from __future__ import annotations

import copy
import math
import tempfile
import unittest
from pathlib import Path

import helpers
from app.audio.library import AudioLibrary
from app.core.config import AppConfig
from app.core.models import (
    SOURCE_KIND_ASSET,
    SOURCE_KIND_SYNTH,
    SOURCE_KIND_VIDEO_AUDIO,
    AudioClip,
    find_clip,
    find_track,
)
from app.core.presets import design_preset_ids
from app.core.project_manager import ProjectError, ProjectManager
from app.engines import sound_designer


class DesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.tmpdir = Path(cls.tmp.name)
        cls.project, cls.cfg, cls.lib, cls.files = helpers.make_analysed_project(cls.tmpdir)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _copy(self):
        project = copy.deepcopy(self.project)
        project.design = None
        return project

    def test_all_presets_generate_valid_designs(self):
        for preset_id in design_preset_ids():
            project = self._copy()
            design = sound_designer.generate_sound_design(project, self.lib, preset_id=preset_id, mode="auto")
            self.assertEqual(design.preset_id, preset_id)
            self.assertTrue(all(c.status == "approved" for c in design.clips))
            tracks = {c.track for c in design.clips}
            self.assertIn("A2", tracks, preset_id)  # voice processing active for every preset
            self.assertIn("A3", tracks, preset_id)  # music
            self.assertIn("A5", tracks, preset_id)  # ambience matches forest/city/office
            self.assertEqual(design.stats["music_clips"], 3)
            self.assertEqual(design.stats["ambient_clips"], 3)
            for clip in design.clips:
                self.assertGreater(clip.duration, 0.0)
                self.assertGreaterEqual(clip.start, 0.0)
                if clip.source_kind in (SOURCE_KIND_ASSET, SOURCE_KIND_SYNTH):
                    self.assertTrue(Path(clip.source_path).is_file())
                    self.assertTrue(clip.reason, preset_id)
            self.assertIsNotNone(design.master.target_lufs)

    def test_sfx_budget_and_ambience_mapping(self):
        project = self._copy()
        design = sound_designer.generate_sound_design(project, self.lib, preset_id="cinematic", mode="auto")
        sfx = [c for c in design.clips if c.track in ("A4", "A6")]
        duration = project.video.duration
        from app.engines.sfx_selector import SFX_BUDGET_MULTIPLIER, SFX_MIN_GAP_SECONDS

        budget = max(5, math.ceil(duration / 60.0 * 3.5 * SFX_BUDGET_MULTIPLIER))
        self.assertLessEqual(len(sfx), budget)
        self.assertTrue(all(c.reason for c in sfx))
        # every SFX is synthesised by code — even though the library has SFX assets
        self.assertTrue(all(c.source_kind == SOURCE_KIND_SYNTH for c in sfx), [c.name for c in sfx])
        self.assertTrue(all(c.asset_id is None for c in sfx))
        self.assertTrue(all(Path(c.source_path).is_file() for c in sfx))
        self.assertTrue(all(Path(c.source_path).parent == self.cfg.home_dir / "generated" / "sfx" for c in sfx))
        self.assertEqual(design.stats["synth_sfx_clips"], len(sfx))
        starts = sorted(c.start for c in sfx)
        for a, b in zip(starts, starts[1:]):
            self.assertGreaterEqual(b - a, SFX_MIN_GAP_SECONDS - 1e-6)
        amb = [c for c in design.clips if c.track == "A5"]
        self.assertEqual(len(amb), 3)
        envs = [s.environment for s in project.analysis.scenes]
        self.assertEqual(envs, ["forest", "city", "office"])
        self.assertEqual([c.name for c in amb], ["forest_ambience_birds", "city_traffic_ambience", "office_roomtone_ambience"])
        self.assertTrue(all(c.loop for c in amb))
        self.assertTrue(all(c.fade_in > 0 and c.fade_out > 0 for c in amb))

    def test_music_respects_silence_hint(self):
        project = self._copy()
        project.analysis.scenes[1].music_needed = False
        design = sound_designer.generate_sound_design(project, self.lib, preset_id="documentary", mode="auto")
        starts = [round(c.start, 2) for c in design.clips if c.track == "A3"]
        self.assertNotIn(round(project.analysis.scenes[1].start, 2), starts)
        self.assertTrue(any("im lặng" in note for note in design.notes))

    def test_director_mode_and_decisions(self):
        project = self._copy()
        design = sound_designer.generate_sound_design(project, self.lib, preset_id="cinematic", mode="director")
        proposed = [c for c in design.clips if c.status == "proposed"]
        dialogue = [c for c in design.clips if c.role in ("dialogue", "dialogue_processed")]
        self.assertTrue(proposed)
        self.assertEqual(len(dialogue), 2)
        self.assertTrue(all(c.status == "approved" for c in dialogue))
        reject_id, approve_id = proposed[0].id, proposed[1].id
        changed = sound_designer.apply_director_decisions(design, {reject_id: False, approve_id: True, dialogue[0].id: False})
        self.assertEqual(changed, 2)
        self.assertEqual(find_clip(design, reject_id).status, "rejected")
        self.assertEqual(find_clip(design, approve_id).status, "approved")
        self.assertEqual(find_clip(design, dialogue[0].id).status, "approved")  # dialogue decisions ignored
        remaining = len(proposed) - 2
        approved_count = sound_designer.approve_all_proposed(design)
        self.assertEqual(approved_count, remaining)
        self.assertTrue(all(c.status != "proposed" for c in design.clips))

    def test_regenerate_range_targets_only_selected_track_and_scene(self):
        project = self._copy()
        design = sound_designer.generate_sound_design(project, self.lib, preset_id="commercial", mode="auto")
        project.design = design
        scene = project.analysis.scenes[1]
        before_ids = {c.id for c in design.clips}
        untouched = {c.id: (c.track, c.asset_id, round(c.start, 3)) for c in design.clips if not (c.track == "A3" and abs(c.start - scene.start) < 0.01)}
        sound_designer.regenerate_range(project, self.lib, scene.start, scene.end, tracks=["A3"], variant=1)
        after_ids = {c.id for c in design.clips}
        self.assertTrue(any(cid not in after_ids for cid in before_ids))
        for clip in design.clips:
            if clip.id in untouched:
                self.assertEqual((clip.track, clip.asset_id, round(clip.start, 3)), untouched[clip.id])
        new_music = [c for c in design.clips if c.track == "A3" and abs(c.start - scene.start) < 0.01]
        self.assertEqual(len(new_music), 1)
        self.assertEqual(len([c for c in design.clips if c.track == "A3"]), 3)
        self.assertEqual(design.stats.get("last_regenerated_tracks"), ["A3"])

    def test_empty_library_synthesises_sfx_and_keeps_notes(self):
        empty_lib = AudioLibrary(self.tmpdir / "empty_library.sqlite", self.cfg)
        project = self._copy()
        design = sound_designer.generate_sound_design(project, empty_lib, preset_id="youtube_education", mode="auto")
        tracks = {c.track for c in design.clips}
        self.assertEqual(tracks, {"A1", "A2", "A4"})  # SFX no longer depend on the library
        sfx = [c for c in design.clips if c.track == "A4"]
        self.assertTrue(sfx)
        self.assertTrue(all(c.source_kind == SOURCE_KIND_SYNTH for c in sfx))
        self.assertTrue(all(c.asset_id is None for c in sfx))
        self.assertTrue(all(Path(c.source_path).is_file() for c in sfx))
        self.assertTrue(all(Path(c.source_path).parent == self.cfg.home_dir / "generated" / "sfx" for c in sfx))
        self.assertTrue(all("tự tổng hợp" in c.name.lower() for c in sfx))
        self.assertTrue(all("tổng hợp" in c.reason.lower() for c in sfx))
        self.assertEqual(design.stats["synth_sfx_clips"], len(sfx))
        joined = " ".join(design.notes).lower()
        self.assertIn("nhạc", joined)
        self.assertIn("ambient", joined)
        self.assertIn("tổng hợp", joined)
        # deterministic: generating again reuses the same WAV files
        files_before = {c.source_path for c in sfx}
        design_again = sound_designer.generate_sound_design(self._copy(), empty_lib, preset_id="youtube_education", mode="auto")
        self.assertEqual({c.source_path for c in design_again.clips if c.track == "A4"}, files_before)
        # a roll of a different preset with more SFX budget never depends on the library either
        cinematic = sound_designer.generate_sound_design(self._copy(), empty_lib, preset_id="cinematic", mode="auto")
        self.assertTrue(all(c.source_kind == SOURCE_KIND_SYNTH for c in cinematic.clips if c.track in ("A4", "A6")))
        self.assertTrue(all(Path(c.source_path).is_file() for c in cinematic.clips if c.track == "A4"))
        # explicit API opt-out: no SFX are produced and a note explains why
        from app.core.presets import get_design_preset
        from app.engines import sfx_selector

        none_clips, none_notes = sfx_selector.plan_sfx(
            project.analysis, get_design_preset("youtube_education"), empty_lib,
            float(project.video.duration), allow_synth=False,
        )
        self.assertEqual(none_clips, [])
        self.assertTrue(any("tổng hợp" in n.lower() for n in none_notes))

    def test_sfx_never_come_from_library(self):
        """Even when the library has SFX assets, every A4/A6 SFX is synthesised by code."""
        project = self._copy()
        design = sound_designer.generate_sound_design(project, self.lib, preset_id="social_media", mode="auto")
        sfx = [c for c in design.clips if c.track in ("A4", "A6")]
        self.assertTrue(sfx)
        self.assertTrue(all(c.source_kind == SOURCE_KIND_SYNTH for c in sfx))
        library_dir = str(self.tmpdir / "assets")
        self.assertTrue(all(library_dir not in c.source_path for c in sfx))
        self.assertIn("không dùng thư viện", " ".join(design.notes).lower())
        self.assertEqual(design.stats["synth_sfx_clips"], len(sfx))

    def test_synth_sfx_clips_render_and_export(self):
        import json

        from app.audio import mixer
        from app.engines.quality_control import run_quality_control
        from app.exporters import premiere

        empty_cfg = AppConfig(home_dir=self.tmpdir / "home_synth")
        empty_cfg.ensure_dirs()
        empty_lib = AudioLibrary(empty_cfg.library_db, empty_cfg)
        project = self._copy()
        project.design = sound_designer.generate_sound_design(project, empty_lib, preset_id="cinematic", mode="auto")
        sfx = [c for c in project.design.clips if c.source_kind == SOURCE_KIND_SYNTH]
        self.assertTrue(sfx, "cinematic preset should synthesise SFX without any library asset")
        render = mixer.render_project(project, empty_cfg)
        self.assertIn("A4", render.active_stems)
        qc = run_quality_control(project, render, empty_cfg)
        self.assertEqual(qc.status, "PASS", [i.to_dict() for i in qc.issues])
        with tempfile.TemporaryDirectory() as out_tmp:
            manifest = premiere.export_package(
                project, render, out_tmp,
                premiere.ExportOptions(
                    include_stems=False, include_assets=True, include_premiere_xml=False,
                    include_reports=True, include_zip=False, run_qc=False,
                ),
                qc, empty_cfg, empty_lib,
            )
            package = Path(manifest.package_dir)
            copied = sorted((package / "Assets").glob("*sfx_*.wav"))
            self.assertEqual(len(copied), len({c.source_path for c in sfx}))
            licensing = json.loads((package / "Reports" / "assets_licensing.json").read_text(encoding="utf-8"))
            self.assertTrue(licensing)
            self.assertTrue(all("tổng hợp bằng code" in item["license"].lower() for item in licensing.values()), licensing)
            report_md = (package / "Reports" / "sound_design_report.md").read_text(encoding="utf-8").lower()
            self.assertIn("tổng hợp bằng code", report_md)
            self.assertIn("tự tổng hợp", report_md)

    def test_apply_design_settings(self):
        project = self._copy()
        design = sound_designer.generate_sound_design(project, self.lib, preset_id="youtube_education", mode="auto")
        project.design = design
        sound_designer.apply_design_settings(project, {"voice_enabled": False, "mastering_preset": "broadcast", "target_lufs": -20.0})
        roles = {c.track: c for c in design.clips if c.role in ("dialogue", "dialogue_processed")}
        self.assertNotIn("A2", roles)
        self.assertIn("A1", roles)
        self.assertFalse(find_track(design, "A1").muted)
        self.assertEqual(design.master.preset, "broadcast")
        self.assertEqual(design.master.target_lufs, -20.0)
        self.assertEqual(design.master.true_peak_db, -2.0)
        sound_designer.apply_design_settings(project, {"voice_enabled": True, "voice_profile": "podcast"})
        roles = {c.track: c for c in design.clips if c.role in ("dialogue", "dialogue_processed")}
        self.assertIn("A2", roles)
        self.assertTrue(find_track(design, "A1").muted)
        self.assertEqual(design.voice.profile, "podcast")
        sound_designer.apply_design_settings(project, {"preset_id": "cinematic"})
        self.assertEqual(design.preset_id, "cinematic")
        self.assertEqual(design.master.preset, "cinema")
        self.assertEqual(design.ducking.cinematic_db, -4.0)

    def test_dialogue_settings_control_original_video_audio(self):
        from app.audio import mixer

        project = self._copy()
        project.design = sound_designer.generate_sound_design(project, self.lib, preset_id="youtube_education", mode="auto")
        # default: voice enhancement on -> A1 (raw) muted, A2 (processed) active
        self.assertTrue(find_track(project.design, "A1").muted)
        self.assertFalse(find_track(project.design, "A2").muted)
        self.assertTrue(project.design.stats["dialogue_enabled"])
        # voice off + -6 dB: raw original audio A1 is used with the gain applied
        sound_designer.apply_dialogue_settings(project, voice_enabled=False, dialogue_gain_db=-6.0)
        self.assertEqual(find_track(project.design, "A1").gain_db, -6.0)
        self.assertFalse(find_track(project.design, "A1").muted)
        self.assertTrue(find_track(project.design, "A2").muted)
        roles = [c.track for c in project.design.clips if c.role in ("dialogue", "dialogue_processed")]
        self.assertEqual(roles, ["A1"])
        # switch original video audio off completely: both dialogue tracks muted and excluded from the mix
        sound_designer.apply_dialogue_settings(project, dialogue_enabled=False, voice_enabled=True, dialogue_gain_db=3.0)
        self.assertTrue(find_track(project.design, "A1").muted)
        self.assertTrue(find_track(project.design, "A2").muted)
        self.assertEqual(find_track(project.design, "A2").gain_db, 3.0)
        self.assertFalse(project.design.stats["dialogue_enabled"])
        self.assertEqual(project.design.stats["dialogue_gain_db"], 3.0)
        res = mixer.render_project(project, self.cfg)
        self.assertIn("A1", res.stems)
        self.assertIn("A2", res.stems)
        self.assertNotIn("A1", res.active_stems)
        self.assertNotIn("A2", res.active_stems)
        self.assertIsNotNone(res.loudness["integrated_lufs"])
        # turn it back on (voice enhancement still on): processed dialogue A2 becomes active, gain kept
        sound_designer.apply_dialogue_settings(project, dialogue_enabled=True)
        self.assertTrue(find_track(project.design, "A1").muted)
        self.assertFalse(find_track(project.design, "A2").muted)
        self.assertTrue(project.design.stats["dialogue_enabled"])
        self.assertEqual(find_track(project.design, "A2").gain_db, 3.0)

    def test_mute_dialogue_group_removes_original_voice_from_mix(self):
        """Nút M ở A1/A2 (nhóm tiếng gốc video): tắt cả hai dòng thì mix không còn giọng gốc."""
        from app.audio import mixer

        project = self._copy()
        project.design = sound_designer.generate_sound_design(project, self.lib, preset_id="youtube_education", mode="auto")
        # default after Generate: A1 (raw original) is muted, A2 (processed) is the audible voice
        self.assertTrue(find_track(project.design, "A1").muted)
        self.assertFalse(find_track(project.design, "A2").muted)
        res = mixer.render_project(project, self.cfg)
        self.assertNotIn("A1", res.active_stems)
        self.assertIn("A2", res.active_stems)
        # pressing M on A1 or A2 when the voice is on → dialogue_enabled False → BOTH muted
        sound_designer.apply_dialogue_settings(project, dialogue_enabled=False)
        self.assertTrue(find_track(project.design, "A1").muted)
        self.assertTrue(find_track(project.design, "A2").muted)
        res_off = mixer.render_project(project, self.cfg)
        self.assertNotIn("A1", res_off.active_stems)
        self.assertNotIn("A2", res_off.active_stems)
        # music/SFX/ambient stay in the mix, without the original video voice
        self.assertTrue(set(res_off.active_stems) >= {"A3", "A4", "A5"}, sorted(res_off.active_stems))
        # pressing M again → voice back on: only the enhanced A2 is audible, raw A1 stays muted
        sound_designer.apply_dialogue_settings(project, dialogue_enabled=True)
        self.assertTrue(find_track(project.design, "A1").muted)
        self.assertFalse(find_track(project.design, "A2").muted)
        res_on = mixer.render_project(project, self.cfg)
        self.assertIn("A2", res_on.active_stems)
        self.assertNotIn("A1", res_on.active_stems)

    def test_base_design_without_audio_has_no_dialogue_clips(self):
        project = self._copy()
        project.video.has_audio = False
        design = sound_designer.build_base_design(project, "podcast", "auto")
        self.assertEqual([c for c in design.clips if c.role in ("dialogue", "dialogue_processed")], [])
        self.assertEqual([t.id for t in design.tracks], ["A1", "A2", "A3", "A4", "A5", "A6"])


class ProjectManagerFlowTests(unittest.TestCase):
    def test_manager_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            cfg = AppConfig(home_dir=tmpdir / "home")
            cfg.ensure_dirs()
            lib, _ = helpers.make_library(tmpdir, cfg)
            mgr = ProjectManager(cfg, lib)
            video = helpers.make_video(tmpdir / "flow.mp4", scene_seconds=2.0)
            mgr.new_project("Flow")
            info = mgr.import_video(video)
            self.assertTrue(info.has_audio)
            self.assertEqual(mgr.project.name, "Flow")
            analysis = mgr.analyze_video(use_ai=False)
            self.assertEqual(len(analysis.scenes), 3)
            design = mgr.generate_design(preset_id="youtube_education", mode="auto")
            self.assertTrue(design.clips)
            # original-audio settings survive a later Generate
            mgr.update_design_settings({"dialogue_enabled": False, "dialogue_gain_db": -3.0})
            self.assertFalse(mgr.project.design.stats["dialogue_enabled"])
            self.assertEqual(find_track(mgr.project.design, "A2").gain_db, -3.0)
            mgr.generate_design(preset_id="youtube_education", mode="auto")
            self.assertFalse(mgr.project.design.stats["dialogue_enabled"])
            self.assertEqual(mgr.project.design.stats["dialogue_gain_db"], -3.0)
            self.assertTrue(find_track(mgr.project.design, "A2").muted)
            # manual add / replace asset
            music_assets = lib.list_assets(kind="music")
            clip = mgr.add_asset_to_timeline(music_assets[0].id, at_time=0.5)
            self.assertEqual((clip.track, clip.role), ("A3", "music"))
            self.assertAlmostEqual(clip.start, 0.5)
            replaced = mgr.replace_clip_asset(clip.id, music_assets[1].id)
            self.assertEqual(replaced.asset_id, music_assets[1].id)
            # save / open roundtrip
            path = mgr.save_project(tmpdir / "flow.aadproj")
            self.assertTrue(path.is_file())
            self.assertFalse(mgr.dirty)
            mgr2 = ProjectManager(cfg, lib)
            mgr2.open_project(path)
            self.assertEqual(len(mgr2.project.design.clips), len(mgr.project.design.clips))
            self.assertEqual(mgr2.project.analysis.scenes[0].environment, analysis.scenes[0].environment)
            self.assertEqual(mgr2.file_path, path)
            with self.assertRaises(ProjectError):
                mgr2.open_project(tmpdir / "nope.aadproj")
            # previews
            track_preview = mgr2.preview_track_audio("A3")
            self.assertTrue(Path(track_preview["path"]).is_file())
            self.assertEqual(len(track_preview["peaks"]), 1000)
            self.assertEqual(track_preview["label"], "A3 Background Music")
            clip_preview = mgr2.preview_clip_audio(clip.id)
            self.assertTrue(Path(clip_preview["path"]).is_file())
            before = mgr2.preview_voice_audio(False, max_seconds=1.5)
            after = mgr2.preview_voice_audio(True, max_seconds=1.5)
            self.assertIn("loudness", before)
            self.assertFalse(before["processed"])
            self.assertTrue(after["processed"])
            self.assertTrue(Path(after["path"]).is_file())
            self.assertTrue(after["report"]["enabled"])
            # "Nghe giọng gốc" bắt đầu từ playhead: start_seconds cắt đúng đoạn audio
            self.assertAlmostEqual(before["start_seconds"], 0.0, delta=0.01)
            late = mgr2.preview_voice_audio(False, max_seconds=1.0, start_seconds=3.0)
            self.assertAlmostEqual(late["start_seconds"], 3.0, delta=0.05)
            self.assertAlmostEqual(late["duration"], 1.0, delta=0.15)
            self.assertNotEqual(Path(late["path"]).read_bytes(), Path(before["path"]).read_bytes())
            clamped = mgr2.preview_voice_audio(False, max_seconds=1.0, start_seconds=999.0)
            self.assertGreater(clamped["duration"], 0.0)
            self.assertLess(clamped["duration"], 1.0)
            # "Nghe giọng đã xử lý" / "giọng gốc" cho biết dòng nào đang được dùng trong mix
            mgr2.update_design_settings({"dialogue_enabled": True, "voice_enabled": True})
            after_on = mgr2.preview_voice_audio(True, max_seconds=1.0)
            self.assertTrue(after_on["used_in_mix"])
            before_on = mgr2.preview_voice_audio(False, max_seconds=1.0)
            self.assertFalse(before_on["used_in_mix"])
            # "Nghe giọng đã xử lý" vẫn chạy chuỗi xử lý khi ô tăng cường giọng đang TẮT
            from app.engines.sound_designer import apply_dialogue_settings
            apply_dialogue_settings(mgr2.project, voice_enabled=False)
            after_off = mgr2.preview_voice_audio(True, max_seconds=1.0)
            self.assertTrue(after_off["report"]["enabled"])
            self.assertFalse(after_off["voice_enabled"])
            self.assertFalse(after_off["used_in_mix"])
            before_off = mgr2.preview_voice_audio(False, max_seconds=1.0)
            self.assertTrue(before_off["used_in_mix"])
            self.assertAlmostEqual(after_off["loudness"]["integrated_lufs"], -16.0, delta=1.5)
            apply_dialogue_settings(mgr2.project, voice_enabled=True)
            # in-app preview: cached WAV of the original video audio (Qt never decodes the video)
            source_wav = mgr2.preview_source_audio()
            self.assertTrue(source_wav and Path(source_wav).is_file())
            self.assertEqual(mgr2.preview_source_audio(), source_wav)  # served from cache
            self.assertEqual(Path(source_wav).suffix, ".wav")
            # preview video mux
            preview = mgr2.render_preview_video()
            self.assertFalse(preview["audio_only"])
            self.assertTrue(Path(preview["path"]).is_file())
            self.assertTrue(Path(preview["audio_path"]).is_file())
            self.assertTrue(Path(preview["video_path"]).is_file())
            self.assertAlmostEqual(preview["duration"], 6.0, delta=0.1)
            self.assertLessEqual(preview["loudness"]["true_peak_db"], -1.0 + 0.05)
            self.assertEqual(len(preview["peaks"]), 1000)
            # regenerate via manager
            before_ids = {c.id for c in mgr2.project.design.clips}
            mgr2.regenerate_range(0.0, 2.0, tracks=["A3"], variant=2)
            self.assertTrue(mgr2.dirty)
            self.assertTrue(any(c.id not in before_ids for c in mgr2.project.design.clips))

    def test_manager_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig(home_dir=Path(tmp) / "home")
            cfg.ensure_dirs()
            mgr = ProjectManager(cfg)
            with self.assertRaises(ProjectError):
                mgr.analyze_video()
            with self.assertRaises(ProjectError):
                mgr.generate_design()
            with self.assertRaises(ProjectError):
                mgr.save_project()
            with self.assertRaises(ProjectError):
                mgr.import_video(Path(tmp) / "missing.mp4")


if __name__ == "__main__":
    unittest.main()
