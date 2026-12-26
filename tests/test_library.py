"""Tests for the SQLite audio library, metadata inference and search."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import helpers
from app.audio.library import AudioLibrary, LibraryError
from app.core.config import AppConfig


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tmpdir = Path(self.tmp.name)
        self.cfg = AppConfig(home_dir=self.tmpdir / "home")
        self.cfg.ensure_dirs()
        self.lib = AudioLibrary(self.cfg.library_db, self.cfg)
        self.files = helpers.make_library_assets(self.tmpdir / "assets")

    def tearDown(self):
        self.tmp.cleanup()

    def populate(self):
        for name, path in self.files.items():
            if "ambience" in name or "roomtone" in name:
                kind = "ambient"
            elif "bpm" in name:
                kind = "music"
            else:
                kind = "sfx"
            self.lib.add_asset(path, kind=kind, loopable=kind in ("ambient", "music"))

    def test_add_infers_metadata_and_preserves_license(self):
        whoosh = self.lib.add_asset(self.files["whoosh_fast"], kind="sfx", license="CC0", attribution="Tester")
        self.assertEqual(whoosh.kind, "sfx")
        self.assertEqual(whoosh.category, "transitions")
        self.assertAlmostEqual(whoosh.duration, 0.5, delta=0.02)
        self.assertGreater(whoosh.loudness_lufs, -60.0)
        self.assertIn("whoosh", whoosh.tags)
        self.assertFalse(whoosh.loopable)
        self.assertEqual(whoosh.license, "CC0")
        self.assertEqual(whoosh.attribution, "Tester")
        self.assertGreater(whoosh.energy, 0.0)

        amb = self.lib.add_asset(self.files["forest_ambience_birds"], kind="ambient")
        self.assertEqual(amb.category, "forest")
        self.assertTrue(amb.loopable)
        self.assertAlmostEqual(amb.duration, 4.0, delta=0.05)

        music = self.lib.add_asset(self.files["cinematic_epic_90bpm"], kind="music", loopable=True)
        self.assertEqual(music.category, "cinematic")
        self.assertEqual(music.mood, "cinematic")
        self.assertTrue(music.loopable)
        self.assertFalse(self.lib.add_asset(self.files["emotional_piano_72bpm"], kind="music").loopable)  # songs are not assumed loopable

        energetic = self.lib.add_asset(self.files["energetic_drive_128bpm"], kind="music")
        self.assertEqual(energetic.category, "energetic")
        self.assertIsNotNone(energetic.bpm)
        self.assertGreater(energetic.bpm, 60.0)
        self.assertLess(energetic.bpm, 200.0)

    def test_merge_existing_and_update(self):
        first = self.lib.add_asset(self.files["whoosh_fast"], kind="sfx", tags=["Custom"])
        second = self.lib.add_asset(self.files["whoosh_fast"], kind="sfx", tags=["Extra tag"], license="CC-BY 4.0", attribution="me")
        self.assertEqual(first.id, second.id)
        self.assertIn("extra tag", second.tags)
        self.assertIn("custom", second.tags)
        self.assertEqual(second.license, "CC-BY 4.0")
        self.assertEqual(len(self.lib.list_assets(kind="sfx")), 1)
        skipped = self.lib.add_asset(self.files["whoosh_fast"], kind="sfx", tags=["ignored"], merge_existing=False)
        self.assertNotIn("ignored", skipped.tags)
        updated = self.lib.update(first.id, mood="energetic", loopable=True, energy=0.9, tags=["a", "b", "A"])
        self.assertEqual(updated.mood, "energetic")
        self.assertTrue(updated.loopable)
        self.assertEqual(updated.tags, ["a", "b"])
        self.assertIsNone(self.lib.update("missing-id", mood="x"))
        self.assertTrue(self.lib.remove(first.id))
        self.assertIsNone(self.lib.get(first.id))
        self.assertFalse(self.lib.remove(first.id))

    def test_index_folder_with_errors_and_skips(self):
        music_dir = self.tmpdir / "music_folder"
        music_dir.mkdir()
        for stem in ("cinematic_epic_90bpm", "comedy_quirky_120bpm"):
            (music_dir / f"{stem}.wav").write_bytes(self.files[stem].read_bytes())
        (music_dir / "broken.wav").write_text("this is not audio")
        (music_dir / "notes.txt").write_text("ignored")
        result = self.lib.index_folder(music_dir, kind="music", tags=["folder-tag"], license="CC0")
        self.assertEqual(result["total"], 3)
        self.assertEqual(result["added"], 2)
        self.assertEqual(len(result["errors"]), 1)
        self.assertIn("broken.wav", result["errors"][0])
        again = self.lib.index_folder(music_dir, kind="music")
        self.assertEqual(again["added"], 0)
        self.assertEqual(again["skipped"], 2)
        assets = self.lib.list_assets(kind="music")
        self.assertEqual(len(assets), 2)
        self.assertIn("folder-tag", assets[0].tags)
        stats = self.lib.stats()
        self.assertEqual(stats["total"], 2)
        self.assertEqual(stats["by_kind"]["music"], 2)

    def test_search_ranking_and_filters(self):
        self.populate()
        top = self.lib.search(kind="sfx", query="whoosh transition")
        self.assertTrue(top)
        self.assertEqual(top[0].asset.name, "whoosh_fast")
        impacts = self.lib.search(kind="sfx", category="impacts")
        self.assertEqual([h.asset.name for h in impacts], ["impact_deep"])
        ambient = self.lib.search(kind="ambient", query="forest birds")
        self.assertEqual(ambient[0].asset.name, "forest_ambience_birds")
        music = self.lib.search(kind="music", moods=["cinematic"])
        self.assertEqual(music[0].asset.name, "cinematic_epic_90bpm")
        # energy target ranks higher-energy assets first
        ranked = self.lib.search(kind="music", energy_target=1.0)
        self.assertEqual(len(ranked), 5)
        energies = [h.asset.energy for h in ranked]
        self.assertEqual(energies, sorted(energies, reverse=True))
        # unrelated query returns nothing; empty criteria lists everything of the kind
        self.assertEqual(self.lib.search(kind="sfx", query="zzzz-unrelated-token"), [])
        self.assertEqual(len(self.lib.search(kind="music")), 5)
        self.assertEqual(len(self.lib.search(kind="music", limit=2)), 2)
        # loopable bonus
        hits = self.lib.search(kind="ambient", query="roomtone")
        self.assertEqual(hits[0].asset.name, "office_roomtone_ambience")

    def test_errors(self):
        with self.assertRaises(LibraryError):
            self.lib.add_asset(self.tmpdir / "nope.wav", kind="sfx")
        with self.assertRaises(LibraryError):
            self.lib.add_asset(self.files["whoosh_fast"], kind="podcast")
        bad = self.tmpdir / "bad.wav"
        bad.write_text("nope")
        with self.assertRaises(LibraryError):
            self.lib.add_asset(bad, kind="sfx")
        self.assertIsNone(self.lib.get("does-not-exist"))
        self.assertEqual(self.lib.search(kind="sfx", query="whoosh"), [])


if __name__ == "__main__":
    unittest.main()
