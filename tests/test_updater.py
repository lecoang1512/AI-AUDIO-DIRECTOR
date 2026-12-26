"""Tests for the in-app GitHub updater (version compare, release parsing, safe zip apply)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (sets sys.path)
from app.core import updater
from app.core.config import AppConfig


@contextmanager
def _clean_aad_env(**values: str):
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


def _release_payload(tag: str = "v0.9.0", assets: list | None = None) -> dict:
    return {
        "tag_name": tag,
        "name": f"AI Audio Director {tag}",
        "body": "Release notes",
        "html_url": f"https://github.com/me/AI-AUDIO-DIRECTOR/releases/tag/{tag}",
        "published_at": "2026-12-27T00:00:00Z",
        "assets": assets if assets is not None else [
            {"name": f"AI-AUDIO-DIRECTOR-{tag}-source.zip", "browser_download_url": "https://example.test/source.zip"},
            {"name": "AI-Audio-Director-Windows.zip", "browser_download_url": "https://example.test/win.zip"},
            {"name": "AI-Audio-Director-macOS.zip", "browser_download_url": "https://example.test/mac.zip"},
        ],
    }


class VersionTests(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(updater.parse_version("v0.3.0"), (0, 3, 0))
        self.assertEqual(updater.parse_version("0.4"), (0, 4))
        self.assertEqual(updater.parse_version("release 1.2.3-beta"), (1, 2, 3))
        self.assertEqual(updater.parse_version(""), ())

    def test_is_newer(self):
        self.assertTrue(updater.is_newer("v0.4.0", "0.3.0"))
        self.assertTrue(updater.is_newer("0.10.0", "0.9.9"))
        self.assertTrue(updater.is_newer("0.3.1", "0.3.0"))
        self.assertFalse(updater.is_newer("0.3.0", "0.3.0"))
        self.assertFalse(updater.is_newer("v0.2.9", "0.3.0"))
        self.assertFalse(updater.is_newer("0.3", "0.3.0"))  # 0.3 == 0.3.0
        self.assertFalse(updater.is_newer("", "0.3.0"))
        self.assertFalse(updater.is_newer("abc", "0.3.0"))


class RepoTests(unittest.TestCase):
    def test_normalize_repo(self):
        self.assertEqual(updater.normalize_repo("me/AI-AUDIO-DIRECTOR"), "me/AI-AUDIO-DIRECTOR")
        self.assertEqual(updater.normalize_repo("https://github.com/me/AI-AUDIO-DIRECTOR"), "me/AI-AUDIO-DIRECTOR")
        self.assertEqual(updater.normalize_repo("https://github.com/me/AI-AUDIO-DIRECTOR/"), "me/AI-AUDIO-DIRECTOR")
        self.assertEqual(updater.normalize_repo("git@github.com:me/AI-AUDIO-DIRECTOR.git"), "me/AI-AUDIO-DIRECTOR")
        self.assertEqual(updater.normalize_repo("not a repo"), "")
        self.assertEqual(updater.normalize_repo(""), "")

    def test_is_repo_configured(self):
        self.assertTrue(updater.is_repo_configured("me/AI-AUDIO-DIRECTOR"))
        self.assertFalse(updater.is_repo_configured(""))
        self.assertFalse(updater.is_repo_configured("your-username/AI-AUDIO-DIRECTOR"))
        self.assertFalse(updater.is_repo_configured("owner/AI-AUDIO-DIRECTOR"))
        self.assertFalse(updater.is_repo_configured("just-a-name"))


class ReleaseTests(unittest.TestCase):
    def test_fetch_latest_release_and_asset_selection(self):
        payload = _release_payload("v0.9.0")
        with mock.patch.object(updater, "_http_get_json", return_value=payload) as fake:
            release = updater.fetch_latest_release("me/AI-AUDIO-DIRECTOR")
        fake.assert_called_once()
        self.assertIn("/repos/me/AI-AUDIO-DIRECTOR/releases/latest", fake.call_args[0][0])
        self.assertEqual(release.version, "0.9.0")
        self.assertEqual(release.tag, "v0.9.0")
        self.assertEqual(release.notes, "Release notes")
        self.assertEqual(release.source_zip_url(), "https://example.test/source.zip")
        self.assertIn("releases/tag/v0.9.0", release.html_url)

    def test_source_zip_url_missing(self):
        release = updater.ReleaseInfo(version="0.9.0", assets=[{"name": "other.zip", "browser_download_url": "u"}])
        self.assertIsNone(release.source_zip_url())

    def test_check_for_update(self):
        with mock.patch.object(updater, "_http_get_json", return_value=_release_payload("v0.9.0")):
            release = updater.check_for_update("me/AI-AUDIO-DIRECTOR", current="0.3.0")
        self.assertIsNotNone(release)
        self.assertEqual(release.version, "0.9.0")
        with mock.patch.object(updater, "_http_get_json", return_value=_release_payload("v0.3.0")):
            self.assertIsNone(updater.check_for_update("me/AI-AUDIO-DIRECTOR", current="0.3.0"))
        with mock.patch.object(updater, "_http_get_json", return_value=_release_payload("v0.2.9")):
            self.assertIsNone(updater.check_for_update("me/AI-AUDIO-DIRECTOR", current="0.3.0"))

    def test_check_requires_repo(self):
        with self.assertRaises(updater.UpdateError):
            updater.check_for_update("", current="0.3.0")
        with self.assertRaises(updater.UpdateError):
            updater.check_for_update("your-username/AI-AUDIO-DIRECTOR", current="0.3.0")


class ApplyZipTests(unittest.TestCase):
    def _make_app(self, root: Path) -> Path:
        (root / "app").mkdir(parents=True, exist_ok=True)
        (root / "app" / "version.py").write_text('__version__ = "0.3.0"\n', encoding="utf-8")
        (root / ".env").write_text("AAD_LLM_API_KEY=secret\n", encoding="utf-8")
        (root / "requirements.txt").write_text("numpy\n", encoding="utf-8")
        return root

    def _zip(self, path: Path, files: dict[str, str]) -> Path:
        with zipfile.ZipFile(path, "w") as zf:
            for name, content in files.items():
                zf.writestr(name, content)
        return path

    def test_apply_source_zip_with_prefix_skips_env_and_venv(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            root = self._make_app(tmpdir / "project")
            zip_path = self._zip(tmpdir / "update.zip", {
                "AI-AUDIO-DIRECTOR/app/version.py": '__version__ = "0.4.0"\n',
                "AI-AUDIO-DIRECTOR/app/new_module.py": "x = 1\n",
                "AI-AUDIO-DIRECTOR/README.md": "new readme\n",
                "AI-AUDIO-DIRECTOR/.env": "SHOULD_NOT_OVERWRITE=1\n",
                "AI-AUDIO-DIRECTOR/.env.example": "AAD_EXAMPLE=1\n",
                "AI-AUDIO-DIRECTOR/.venv/pyvenv.cfg": "bad\n",
            })
            written = updater.apply_source_zip(zip_path, root)
            self.assertEqual(written, 4)  # version, new_module, README, .env.example
            self.assertIn('"0.4.0"', (root / "app" / "version.py").read_text(encoding="utf-8"))
            self.assertTrue((root / "app" / "new_module.py").is_file())
            self.assertEqual((root / "README.md").read_text(encoding="utf-8"), "new readme\n")
            # .env (secrets) and .venv are never touched by an update
            self.assertEqual((root / ".env").read_text(encoding="utf-8"), "AAD_LLM_API_KEY=secret\n")
            self.assertEqual((root / ".env.example").read_text(encoding="utf-8"), "AAD_EXAMPLE=1\n")
            self.assertFalse((root / ".venv" / "pyvenv.cfg").exists())
            # files that are not in the package are preserved
            self.assertEqual((root / "requirements.txt").read_text(encoding="utf-8"), "numpy\n")

    def test_apply_source_zip_without_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            root = self._make_app(tmpdir / "project")
            zip_path = self._zip(tmpdir / "update.zip", {
                "app/version.py": '__version__ = "0.4.0"\n',
                "assets/presets/sound_design_presets.json": "{}",
            })
            written = updater.apply_source_zip(zip_path, root)
            self.assertEqual(written, 2)
            self.assertIn('"0.4.0"', (root / "app" / "version.py").read_text(encoding="utf-8"))
            self.assertTrue((root / "assets" / "presets" / "sound_design_presets.json").is_file())

    def test_apply_rejects_path_traversal_and_bad_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            root = self._make_app(tmpdir / "project")
            evil = self._zip(tmpdir / "evil.zip", {"../evil.txt": "boom"})
            with self.assertRaises(updater.UpdateError):
                updater.apply_source_zip(evil, root)
            self.assertFalse((tmpdir / "evil.txt").exists())
            evil2 = self._zip(tmpdir / "evil2.zip", {"AI-AUDIO-DIRECTOR/../../evil.txt": "boom"})
            with self.assertRaises(updater.UpdateError):
                updater.apply_source_zip(evil2, root)
            self.assertFalse((tmpdir / "evil.txt").exists())
            bad = tmpdir / "bad.zip"
            bad.write_text("not a zip", encoding="utf-8")
            with self.assertRaises(updater.UpdateError):
                updater.apply_source_zip(bad, root)
            # target must look like a project folder (contains app/)
            empty = tmpdir / "not_a_project"
            empty.mkdir()
            with self.assertRaises(updater.UpdateError):
                updater.apply_source_zip(self._zip(tmpdir / "ok.zip", {"README.md": "x"}), empty)

    def test_download_and_apply_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmpdir = Path(tmp)
            root = self._make_app(tmpdir / "project")

            def fake_download(url: str, dest, timeout: float = 120.0):
                self.assertEqual(url, "https://example.test/source.zip")
                dest = Path(dest)
                with zipfile.ZipFile(dest, "w") as zf:
                    zf.writestr("AI-AUDIO-DIRECTOR/app/version.py", '__version__ = "0.9.0"\n')
                return dest

            release = updater.ReleaseInfo(version="0.9.0", assets=[
                {"name": "AI-AUDIO-DIRECTOR-v0.9.0-source.zip", "browser_download_url": "https://example.test/source.zip"},
            ])
            with mock.patch.object(updater, "download_file", side_effect=fake_download), \
                    mock.patch.object(updater, "pip_install_requirements", return_value=True) as pip_mock:
                result = updater.download_and_apply_update(release, root)
            pip_mock.assert_called_once()
            self.assertEqual(result["version"], "0.9.0")
            self.assertEqual(result["files_written"], 1)
            self.assertTrue(result["dependencies_ok"])
            self.assertIn('"0.9.0"', (root / "app" / "version.py").read_text(encoding="utf-8"))

            # release without a source zip → clear error
            with self.assertRaises(updater.UpdateError):
                updater.download_and_apply_update(updater.ReleaseInfo(version="1.0.0", assets=[]), root)


class UpdateConfigTests(unittest.TestCase):
    def test_update_settings_from_env_and_local_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "home"
            home.mkdir()
            with _clean_aad_env(AAD_HOME=str(home)):
                cfg = AppConfig.load(load_dotenv_files=False)
                self.assertEqual(cfg.update_repo, "")
                self.assertTrue(cfg.auto_check_updates)
                cfg.update_repo = "me/AI-AUDIO-DIRECTOR"
                cfg.auto_check_updates = False
                saved = cfg.save_local()
                data = json.loads(saved.read_text(encoding="utf-8"))
                self.assertEqual(data["update_repo"], "me/AI-AUDIO-DIRECTOR")
                self.assertFalse(data["auto_check_updates"])
                cfg2 = AppConfig.load(load_dotenv_files=False)
                self.assertEqual(cfg2.update_repo, "me/AI-AUDIO-DIRECTOR")
                self.assertFalse(cfg2.auto_check_updates)
            with _clean_aad_env(AAD_HOME=str(home), AAD_UPDATE_REPO="other/AI-AUDIO-DIRECTOR", AAD_AUTO_CHECK_UPDATES="1"):
                cfg3 = AppConfig.load(load_dotenv_files=False)
                self.assertEqual(cfg3.update_repo, "other/AI-AUDIO-DIRECTOR")
                self.assertTrue(cfg3.auto_check_updates)


if __name__ == "__main__":
    unittest.main()
