"""End-to-end CLI pipeline test using real subprocesses, FFmpeg and a synthetic video."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import helpers

ROOT = helpers.ROOT


class PipelineCliTests(unittest.TestCase):
    def test_full_pipeline_via_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            home = tmpdir / "home"
            cfg = helpers.AppConfig(home_dir=home)
            cfg.ensure_dirs()
            helpers.make_library(tmpdir, cfg)  # writes home/library.sqlite with test assets
            video = helpers.make_video(tmpdir / "demo.mp4", scene_seconds=2.0, fps=12)
            out_dir = tmpdir / "exports"
            env = dict(
                os.environ,
                AAD_HOME=str(home),
                PYTHONPATH=str(ROOT),
                AAD_VISION_PROVIDER="none",
                AAD_LLM_PROVIDER="none",
                AAD_STT_PROVIDER="none",
            )

            def run(*args: str, timeout: int = 240) -> subprocess.CompletedProcess:
                return subprocess.run(
                    [sys.executable, "-m", "app.cli", *args], cwd=str(ROOT), env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout,
                )

            res = run("doctor")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("FFmpeg", res.stdout)
            self.assertIn("Library: 14 assets", res.stdout)

            res = run("library-search", "whoosh")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("whoosh_fast", res.stdout)

            res = run("presets", "--what", "all")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("cinematic", res.stdout)
            self.assertIn("broadcast", res.stdout)

            res = run("pipeline", str(video), "--out", str(out_dir), "--preset", "youtube_education", "--zip", "--quiet")
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertIn("Export complete", res.stdout)
            self.assertIn("QC status: PASS", res.stdout)

            project_file = out_dir / "demo.aadproj"
            self.assertTrue(project_file.is_file())
            package = next(p for p in out_dir.glob("demo_Premiere_Package*") if p.is_dir())
            self.assertTrue((package / "Final_Mix" / "demo_final_mix.wav").is_file())
            self.assertTrue((package / "Timeline" / "demo_premiere_timeline.xml").is_file())
            self.assertTrue((package / "Stems" / "A3_music.wav").is_file())
            self.assertTrue(any(out_dir.glob("*.zip")))
            manifest = json.loads((package / "export_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["qc"]["status"], "PASS")
            self.assertAlmostEqual(manifest["loudness"]["final_mix"]["integrated_lufs"], -14.0, delta=0.5)
            self.assertLessEqual(manifest["loudness"]["final_mix"]["true_peak_db"], -1.0 + 0.05)
            self.assertIn("Báo cáo thiết kế âm thanh", (package / "Reports" / "sound_design_report.md").read_text(encoding="utf-8"))

            # saved project can be reused by other CLI commands
            mix_out = tmpdir / "mix.wav"
            res = run("render", str(project_file), "--out", str(mix_out), "--quiet")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(mix_out.is_file())
            self.assertIn("LUFS integrated", res.stdout)

            res = run("qc", str(project_file), "--quiet")
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn("QC status: PASS", res.stdout)

            res = run("design", str(project_file), "--preset", "cinematic", "--mode", "director", "--quiet")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("mode=director", res.stdout)
            self.assertIn("proposed", res.stdout)
            self.assertIn("approve", res.stdout)

            # unapproved Director-mode clips are not rendered: export warns but still produces a dialogue-only package
            res = run("export", str(project_file), "--out", str(tmpdir / "exports2"), "--quiet")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Export package:", res.stdout)
            self.assertIn("will NOT be rendered", res.stdout)

            # approve every recommendation, then export again -> complete package with clean QC
            res = run("approve", str(project_file), "--all")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("proposed=0", res.stdout)
            res = run("export", str(project_file), "--out", str(tmpdir / "exports3"), "--quiet")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertRegex(res.stdout, r"\| QC: PASS( WITH WARNINGS)? \|")

            # unknown clip ids produce a warning but do not fail
            res = run("approve", str(project_file), "--approve", "does-not-exist")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("unknown clip id", res.stderr.lower())

            # pipeline in Director mode without --approve-all stops before export and explains what to do
            res = run("pipeline", str(video), "--out", str(tmpdir / "exports_director"), "--preset", "cinematic", "--mode", "director", "--quiet")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("awaiting review", res.stdout)
            self.assertFalse(list((tmpdir / "exports_director").glob("*_Premiere_Package")))
            res = run("pipeline", str(video), "--out", str(tmpdir / "exports_director_all"), "--preset", "cinematic", "--mode", "director", "--approve-all", "--quiet")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Export complete", res.stdout)

            res = run("library-index", str(tmpdir / "assets"), "--kind", "sfx", "--quiet")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("added=0", res.stdout)

            res = run("library-set", "missing-id", "--mood", "calm")
            self.assertEqual(res.returncode, 2)


if __name__ == "__main__":
    unittest.main()
